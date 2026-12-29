"""F10.2 download audit: every in-scope row gets an auditable end state."""
from __future__ import annotations

import argparse
import json
import sqlite3
import statistics
import sys
from collections import Counter, defaultdict
from datetime import date
from pathlib import Path
from urllib.parse import urlparse


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Audit F10.2 downloads")
    parser.add_argument("--manifest", type=Path, default=Path("data/index/manifest.sqlite3"))
    parser.add_argument("--start", type=date.fromisoformat, default=date(2026, 12, 21))
    parser.add_argument("--end", type=date.fromisoformat, default=date.today())
    parser.add_argument("--out-dir", type=Path, default=Path("eval"))
    parser.add_argument("--baseline", type=Path, default=Path("data/index/manifest.sqlite3.bak-f102-pre-download"),
                        help="pre-download backup defining the F10.1 KEEP set (dup rows lose their keep reason)")
    args = parser.parse_args(argv)
    conn = sqlite3.connect(args.manifest)
    conn.row_factory = sqlite3.Row
    rows = conn.execute(
        "SELECT * FROM documents WHERE filing_date >= ? AND filing_date <= ? ORDER BY tier, doc_type, doc_id",
        (args.start.isoformat(), args.end.isoformat()),
    ).fetchall()
    review_rows = [r for r in rows if r["status"] == "needs_review"]
    eligible_statuses = {"downloaded", "failed", "skipped_dup", "queued_download"}
    eligible = [r for r in rows if r["status"] in eligible_statuses and (r["filter_reason"] or "").startswith(("f101_keep", "f101_gemma_keep", "keep:")) or r["status"] == "queued_download"]
    # F10.1 KEEP set = rows F10.1 marked keep (filter_reason) now in an end state, plus any still queued in week.
    def _is_keep(r):
        reason = r["filter_reason"] or ""
        if reason.startswith(("f101_keep", "f101_gemma_keep")):
            return True
        # dup rows: download overwrites filter_reason with dup_of:<id> (their
        # F10.1 keep reason also lives in raw history); identify via download meta.
        if reason.startswith("dup_of:") and r["status"] == "skipped_dup":
            return True  # F10.2 dup of a week keep row (range-scoped audit)
        return False

    keep_rows = [r for r in rows if _is_keep(r)]
    if args.baseline.exists():
        base = sqlite3.connect(args.baseline)
        base.row_factory = sqlite3.Row
        keep_ids = {
            r["doc_id"] for r in base.execute(
                "SELECT doc_id FROM documents WHERE status='queued_download' AND filing_date >= ? AND filing_date <= ?",
                (args.start.isoformat(), args.end.isoformat()),
            )
        }
        by_id = {r["doc_id"]: r for r in rows}
        keep_rows = [by_id[d] for d in sorted(keep_ids) if d in by_id]
        base.close()
    by_group = defaultdict(Counter)
    failed = []
    html_words = []
    html_stats = defaultdict(Counter)
    bytes_total = 0
    unresolved = []
    for r in keep_rows:
        meta = {}
        try:
            meta = json.loads(r["raw_meta_json"] or "{}")
        except Exception:
            pass
        host = urlparse(r["source_url"] or "").hostname or ""
        key = f"{r['tier'] or 'tier1'}|{r['doc_type']}|{host}"
        by_group[key]["eligible"] += 1
        is_html = (r["local_path"] or "").endswith(".html")
        if r["status"] == "downloaded":
            by_group[key]["downloaded_html" if is_html else "downloaded"] += 1
            bytes_total += r["file_size_bytes"] or meta.get("file_size_bytes") or 0
            if meta.get("download_kind") == "html" and meta.get("content_words"):
                html_words.append(meta["content_words"])
                html_stats[host]["verified" if meta.get("html_identity") == "verified" else "identity_unverified"] += 1
        elif r["status"] == "skipped_dup":
            by_group[key]["skipped_dup"] += 1
        elif r["status"] == "failed":
            reason = (r["error_message"] or "unknown").split(":")[0]
            by_group[key][f"failed:{reason}"] += 1
            failed.append({"doc_id": r["doc_id"], "reason": r["error_message"], "url": r["source_url"]})
            if meta.get("download_kind") == "html_failed":
                html_stats[host][meta.get("html_verify_reason") or "html_failed"] += 1
        else:
            by_group[key]["still_queued"] += 1
            unresolved.append(r["doc_id"])
        if meta.get("ambiguous_pdf_links"):
            by_group[key]["ambiguous_pdf_links"] += 1
    f001 = conn.execute("SELECT COUNT(*) FROM documents WHERE status='indexed'").fetchone()[0]
    audit = {
        "start": args.start.isoformat(), "end": args.end.isoformat(),
        "eligible_keep": len(keep_rows),
        "groups": {k: dict(v) for k, v in sorted(by_group.items())},
        "totals": dict(Counter(
            ("downloaded_html" if (r["local_path"] or "").endswith(".html") else r["status"])
            for r in keep_rows
        )),
        "html_words": {
            "count": len(html_words),
            "min": min(html_words) if html_words else None,
            "median": statistics.median(html_words) if html_words else None,
        },
        "html_by_host": {k: dict(v) for k, v in sorted(html_stats.items())},
        "total_bytes_downloaded": bytes_total,
        "failed_retry_list": failed,
        "still_queued": unresolved,
        "review_in_range": len(review_rows),
        "f001_indexed": f001,
    }
    args.out_dir.mkdir(parents=True, exist_ok=True)
    (args.out_dir / "f10.2-download-audit.json").write_text(json.dumps(audit, indent=2), encoding="utf-8")
    lines = [
        "# F10.2 Download Audit",
        "",
        f"Range: {args.start}..{args.end}. Eligible F10.1 KEEP rows: {audit['eligible_keep']}.",
        f"F001 indexed unchanged check: {audit['f001_indexed']} (expected 7548).",
        f"REVIEW rows in range (not downloaded, A001=a): {audit['review_in_range']}.",
        f"Total bytes downloaded: {bytes_total}.",
        f"HTML words: count={audit['html_words']['count']} min={audit['html_words']['min']} median={audit['html_words']['median']}.",
        "",
        "## Totals",
        "",
    ]
    for k, v in sorted(audit["totals"].items()):
        lines.append(f"- {k}: {v}")
    lines += ["", "## By tier | type | host", ""]
    for k, v in sorted(by_group.items()):
        lines.append(f"- {k}: " + ", ".join(f"{kk}={vv}" for kk, vv in sorted(v.items())))
    lines += ["", "## HTML verification by host", ""]
    for k, v in sorted(html_stats.items()):
        lines.append(f"- {k}: " + ", ".join(f"{kk}={vv}" for kk, vv in sorted(v.items())))
    lines += ["", "## Failed (retry list)", ""]
    for f in failed:
        lines.append(f"- {f['doc_id']}: {f['reason']}")
    if unresolved:
        lines += ["", "## Still queued (incomplete!)", ""] + [f"- {d}" for d in unresolved]
    while lines and not lines[-1]:
        lines.pop()
    (args.out_dir / "f10.2-download-audit.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(json.dumps(audit["totals"], indent=2))
    print(f"eligible={len(keep_rows)} failed={len(failed)} still_queued={len(unresolved)} f001={audit['f001_indexed']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
