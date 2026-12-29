"""Import browser-fetched CRISIL factsheet pages (F10.2 follow-up).

User runs the fetch loop inside their logged-in Chrome (crisilratings.com
captcha-blocks scripted clients) and saves crisil_factsheets.json:
{companyCode: html}. This script maps each failed week CRISIL row to its
company factsheet page, verifies the heading text is present, saves the
HTML under data/raw, and marks rows downloaded / skipped_dup / failed.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import download_queued as dq  # noqa: E402
from nse_rag.manifest import Manifest, file_sha256  # noqa: E402
from nse_rag.schema import IngestStatus  # noqa: E402



def verify_factsheet(raw_html: str, rec, meta: dict) -> dict:
    """Factsheet-specific check: page must carry this row's rationale heading.

    Full CRISIL page boilerplate contains hidden login-modal text (incl.
    the word "captcha"), so the generic error-signature gate would reject
    every good page. Here the heading/company match is the real test.
    """
    raw = raw_html.encode("utf-8")
    text = dq.html_to_text(raw)
    words = len(text.split())
    result = {"ok": False, "reason": None, "content_words": words, "content_chars": len(text), "identity": "unverified"}
    if words < 50:
        result["reason"] = "html_thin_content"
        return result
    norm_text = dq._norm_name(text)
    heading = dq._norm_name(str(meta.get("heading") or rec.title))
    company = dq._norm_name(str(meta.get("companyName") or ""))
    if heading and heading in norm_text:
        result["identity"] = "verified"
    elif company and company in norm_text:
        result["identity"] = "verified"
    else:
        result["reason"] = "html_wrong_document"
        return result
    result["ok"] = True
    return result

def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Import CRISIL factsheet bundle into manifest")
    parser.add_argument("--bundle", type=Path, required=True)
    parser.add_argument("--manifest", type=Path, default=Path("data/index/manifest.sqlite3"))
    parser.add_argument("--root", type=Path, default=Path("data/raw"))
    parser.add_argument("--start", default="2026-12-21")
    parser.add_argument("--end", default="2026-12-29")
    args = parser.parse_args(argv)
    bundle = json.loads(args.bundle.read_text(encoding="utf-8"))
    counts: dict[str, int] = {}
    bad_codes = []
    with Manifest(args.manifest) as manifest:
        rows = [
            r for r in manifest.records_by_status(IngestStatus.FAILED)
            if r.source_system.value == "crisil" and r.filing_date
            and args.start <= r.filing_date.isoformat() <= args.end
        ]
        print(f"failed crisil rows in range: {len(rows)}")
        for rec in rows:
            meta = manifest.raw_meta(rec.doc_id)
            code = meta.get("companyCode")
            html = bundle.get(code or "")
            if not html or not isinstance(html, str):
                counts["no_page"] = counts.get("no_page", 0) + 1
                if code and code not in bad_codes:
                    bad_codes.append(code)
                continue
            dest = dq.target_path(rec, args.root, ext=".html")
            dest.parent.mkdir(parents=True, exist_ok=True)
            tmp = dest.with_suffix(".html.part")
            tmp.write_text(html, encoding="utf-8")
            verdict = verify_factsheet(html, rec, meta)
            if not verdict["ok"]:
                tmp.unlink(missing_ok=True)
                manifest.mark_status(rec.doc_id, IngestStatus.FAILED, error=verdict["reason"])
                counts[verdict["reason"]] = counts.get(verdict["reason"], 0) + 1
                if code not in bad_codes:
                    bad_codes.append(code)
                continue
            sha = file_sha256(tmp)
            dup_of = manifest.find_by_sha256(sha, exclude_doc_id=rec.doc_id)
            tmp.replace(dest)
            if dup_of:
                dest.unlink(missing_ok=True)
                manifest.mark_status(rec.doc_id, IngestStatus.SKIPPED_DUP, filter_reason=f"dup_of:{dup_of}", sha256=sha)
                counts["skipped_dup"] = counts.get("skipped_dup", 0) + 1
                continue
            manifest.mark_status(rec.doc_id, IngestStatus.DOWNLOADED, sha256=sha, error=None)
            manifest.set_local_path(rec.doc_id, str(dest))
            manifest.append_raw_meta(rec.doc_id, {
                "download_kind": "html", "downloaded_html": True,
                "source": "browser_factsheet_bundle", "companyCode": code,
                "content_words": verdict["content_words"], "content_chars": verdict["content_chars"],
                "html_identity": verdict["identity"], "file_size_bytes": dest.stat().st_size,
            })
            counts["downloaded_html"] = counts.get("downloaded_html", 0) + 1
            print(f"{rec.doc_id} ({code}): downloaded_html words={verdict['content_words']} identity={verdict['identity']}")
    print("counts:", counts)
    print("bad codes:", bad_codes)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
