"""Scoped downloader (F09.3 core, extended F10.2).

Downloads manifest records in `queued_download` status only, and in F10.2
only inside an explicit scope (--start/--end or --doc-ids file). Official
hosts only (BSE/NSE + Tier2/3 hosts); >=2s pacing per host (sequential);
<=3 retries on 429/5xx; 401/403 fail fast (one pass, no hammering); BSE
AttachLive 404 falls back to AttachHis. Validates %PDF- magic and size
bounds, SHA-256, byte-identical duplicates become skipped_dup.

Landing pages (html/unknown links): fetch the page, prefer exactly one
official-host PDF link on it; otherwise save the page HTML itself as the
content file (successful download, status=downloaded, .html path). Saved
HTML is verified after download before it counts as downloaded (F10.2 5b).
Resumable: completed rows are never re-fetched (only queued rows selected).
"""

from __future__ import annotations

import argparse
import hashlib
import html as html_mod
import json
import random
import re
import sys
import time
from datetime import date
from pathlib import Path
from urllib.parse import urljoin, urlparse

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from nse_rag.manifest import Manifest, file_sha256  # noqa: E402
from nse_rag.schema import DocumentMetadata, IngestStatus  # noqa: E402
from nse_rag.triage import TriageConfig, default_config_path  # noqa: E402

ALLOWED_HOST_SUFFIXES = (
    "bseindia.com", "nseindia.com", "nseindia.in", "archives.nseindia.com",
    "crisilratings.com", "indiaratings.co.in", "careratings.com",
    "sebi.gov.in", "icra.in",
)
USER_AGENT = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 Chrome/120 Safari/537.36"
PDF_MAGIC = b"%PDF-"
HTML_MIN_WORDS = 50
HTML_ERROR_SIGNATURES = (
    "page not found", "access denied", "captcha", "403 forbidden",
    "404 not found", "this page does not exist",
)
_SUFFIX_TOKENS = {"limited", "ltd", "private", "pvt", "public", "the", "and", "company", "co"}
_GENERIC_NAMES = {"sebi", "circular", "order", "orders", "master", "ipo", "documents", "document"}
INDRA_API = "https://www.indiaratings.co.in/pressReleases/GetPressreleaseData?pressReleaseId={}"
INDRA_CONTENT_FIELDS = (
    "pressReleaseTitle", "effectiveDate", "overviewHTML", "overview",
    "detailedRationaleOfRatingAction", "listOfKeyRatingDrivers", "keyRatingDrivers",
    "ratingSensitivities", "liquidity", "companyProfile", "currentRatings",
    "ratingHistory", "keyFinancialsIndicators", "solicitationDisclosures",
    "anyOtherInformation", "racDisclosure", "disclaimer", "descriptionAboutIndiaRating",
)


def host_allowed(url: str | None) -> bool:
    if not url:
        return False
    host = (urlparse(url).hostname or "").casefold()
    return any(host == suffix or host.endswith("." + suffix) for suffix in ALLOWED_HOST_SUFFIXES)


def bse_his_fallback(url: str) -> str | None:
    if "/AttachLive/" in url:
        return url.replace("/AttachLive/", "/AttachHis/")
    return None


def is_pdf_url(url: str | None) -> bool:
    if not url:
        return False
    return urlparse(url).path.casefold().endswith(".pdf")


def is_direct_pdf(rec: DocumentMetadata) -> bool:
    return rec.url_kind == "pdf" or is_pdf_url(rec.source_url)


def target_path(rec: DocumentMetadata, root: Path, ext: str = ".pdf") -> Path:
    ym = rec.filing_date.strftime("%Y-%m") if rec.filing_date else "undated"
    safe_doc_id = re.sub(r"[^A-Za-z0-9._-]", "-", rec.doc_id)
    return root / rec.doc_type.value / ym / f"{safe_doc_id}{ext}"


def stream_download(client, url: str, dest_tmp: Path, *, sleep, pace_seconds: float) -> int:
    """Bytes written. Retries 429/5xx up to 3 times; 404/401/403 raise at once."""
    last_error: Exception | None = None
    for attempt in range(4):
        try:
            with client.stream("GET", url) as response:
                if response.status_code in (401, 403, 404):
                    raise RuntimeError(f"HTTP {response.status_code}")
                if response.status_code in (429, 500, 502, 503, 504):
                    raise RuntimeError(f"HTTP {response.status_code}")
                response.raise_for_status()
                nbytes = 0
                with open(dest_tmp, "wb") as handle:
                    for chunk in response.iter_bytes():
                        handle.write(chunk)
                        nbytes += len(chunk)
            sleep(pace_seconds)
            return nbytes
        except RuntimeError as error:
            last_error = error
            if str(error) in ("HTTP 404", "HTTP 401", "HTTP 403"):
                raise
            if attempt < 3:
                sleep(2 ** attempt)
        except Exception as error:
            last_error = error
            if attempt < 3:
                sleep(2 ** attempt)
    raise RuntimeError(f"download failed: {last_error}")


def extract_pdf_links(page_html: str, base_url: str) -> list[str]:
    """Unique official-host .pdf links found on a landing page, in order."""
    found: list[str] = []
    candidates = list(re.findall(r"""href\s*=\s*["']([^"']+)["']""", page_html, flags=re.IGNORECASE))
    # SEBI final-offer pages embed the PDF in an iframe viewer, not an <a href>:
    # <iframe src='.../web/?file=https://www.sebi.gov.in/sebi_data/attachdocs/...pdf'>
    candidates += re.findall(r"""(?:src|file)\s*=\s*["']?(https?://[^"'<> ]+\.pdf)""", page_html, flags=re.IGNORECASE)
    for href in candidates:
        resolved = urljoin(base_url, html_mod.unescape(href.strip()))
        if is_pdf_url(resolved) and host_allowed(resolved) and resolved not in found:
            found.append(resolved)
    return found


def html_to_text(raw: bytes) -> str:
    text = raw.decode("utf-8", errors="replace")
    text = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", " ", text)
    text = re.sub(r"(?s)<[^>]+>", " ", text)
    return " ".join(html_mod.unescape(text).split())


def _norm_name(name: str | None) -> str:
    if not name:
        return ""
    text = re.sub(r"[^a-z0-9 ]", " ", name.casefold().replace("&", " and "))
    tokens = [t for t in text.split() if t not in _SUFFIX_TOKENS]
    return " ".join(tokens).strip()


def _expected_names(rec: DocumentMetadata) -> list[str]:
    candidates = []
    if rec.company_name:
        candidates.append(rec.company_name)
    title = rec.title or ""
    for sep in (" - ", " – ", ":", "|"):
        if sep in title:
            candidates.append(title.split(sep, 1)[0])
            break
    names = []
    for cand in candidates:
        norm = _norm_name(cand)
        if len(norm) >= 4 and norm not in _GENERIC_NAMES and norm not in names:
            names.append(norm)
    return names


def verify_html_file(path: Path, rec: DocumentMetadata, *, expected_sha: str | None = None, expected_size: int | None = None) -> dict:
    """Re-read saved HTML from disk and verify it holds the document (F10.2 5b)."""
    raw = path.read_bytes()
    sha = hashlib.sha256(raw).hexdigest()
    size = len(raw)
    result: dict = {
        "ok": False, "reason": None, "sha256": sha, "size": size,
        "content_words": 0, "content_chars": 0, "identity": "unverified",
    }
    if expected_sha is not None and sha != expected_sha:
        result["reason"] = "html_sha_mismatch"
        return result
    if expected_size is not None and size != expected_size:
        result["reason"] = "html_size_mismatch"
        return result
    text = raw.decode("utf-8", errors="replace")
    if text and text.count("\ufffd") / max(len(text), 1) > 0.05:
        result["reason"] = "html_bad_encoding"
        return result
    plain = html_to_text(raw)
    words = plain.split()
    result["content_words"] = len(words)
    result["content_chars"] = len(plain)
    lowered = plain.casefold()
    title_match = re.search(r"(?is)<title[^>]*>(.*?)</title>", text)
    title_text = re.sub(r"<[^>]+>", " ", title_match.group(1)).casefold() if title_match else ""
    if any(sig in lowered or sig in title_text for sig in HTML_ERROR_SIGNATURES) or title_text.strip().startswith("404"):
        result["reason"] = "html_error_page"
        return result
    if len(words) < HTML_MIN_WORDS:
        result["reason"] = "html_thin_content"
        return result
    norm_text = _norm_name(plain)
    expected = _expected_names(rec)
    if any(name in norm_text for name in expected):
        result["identity"] = "verified"
    elif expected:
        if _norm_name(rec.company_name) and _norm_name(rec.company_name) in expected:
            result["reason"] = "html_wrong_document"
            return result
        title_tokens = {t for t in _norm_name(rec.title).split() if len(t) >= 4 and t not in _GENERIC_NAMES}
        text_tokens = set(norm_text.split())
        overlap = len(title_tokens & text_tokens)
        if title_tokens and overlap * 2 >= len(title_tokens):
            result["identity"] = "unverified"
        else:
            result["reason"] = "html_wrong_document"
            return result
    result["ok"] = True
    return result


def pdf_identity_ok(pdf_path: Path, rec: DocumentMetadata) -> bool:
    """Smoke check: a landing-resolved PDF must be about this document.

    Catches sitewide generic PDFs linked from every detail page (found in
    the F10.2 live probe: CRISIL pages link one generic SEBI-classification
    PDF). Unreadable PDFs pass here (magic/size already checked); readable
    PDFs with a clear expected-name mismatch fail.
    """
    expected = _expected_names(rec)
    if not expected:
        return True
    try:
        import fitz  # PyMuPDF, already used by scripts/check_pilot_text.py
        doc = fitz.open(pdf_path)
        text = ""
        for page in list(doc)[:5]:
            text += page.get_text() + " "
        doc.close()
    except Exception:
        return True
    if not text.strip():
        return True
    readable = sum(c.isalnum() or c.isspace() for c in text) / max(len(text), 1)
    if readable < 0.5:
        return True  # garbled/scanned text layer: cannot judge identity
    norm_text = _norm_name(text)
    if any(name in norm_text for name in expected):
        return True
    if _norm_name(rec.company_name):
        return False
    title_tokens = {tok for tok in _norm_name(rec.title).split() if len(tok) >= 4 and tok not in _GENERIC_NAMES}
    overlap = len(title_tokens & set(norm_text.split()))
    return bool(title_tokens) and overlap * 2 >= len(title_tokens)


def indra_api_url(rec: DocumentMetadata) -> str | None:
    if "indiaratings.co.in" not in (rec.source_url or ""):
        return None
    match = re.search(r"/pressrelease/(\d+)", rec.source_url)
    return INDRA_API.format(match.group(1)) if match else None


def indra_html_from_api(payload_bytes: bytes) -> str | None:
    """Compose the press-release HTML document from the official detail API."""
    try:
        rows = json.loads(payload_bytes.decode("utf-8", errors="replace"))
    except Exception:
        return None
    if not isinstance(rows, list) or not rows or not isinstance(rows[0], dict):
        return None
    row = rows[0]
    parts = []
    for field in INDRA_CONTENT_FIELDS:
        value = row.get(field)
        if value and str(value).strip():
            parts.append(str(value))
    if not parts:
        return None
    title = html_mod.escape(str(row.get("pressReleaseTitle") or "India Ratings press release"))
    return ("<!DOCTYPE html><html><head><meta charset='utf-8'><title>" + title +
            "</title></head><body>" + "".join(parts) + "</body></html>")


def _finish_pdf(tmp: Path, dest: Path, rec: DocumentMetadata, manifest: Manifest, config: TriageConfig, extra_meta: dict) -> str:
    head = tmp.read_bytes()[:5] if tmp.exists() else b""
    size = tmp.stat().st_size if tmp.exists() else 0
    if head != PDF_MAGIC:
        tmp.unlink(missing_ok=True)
        manifest.mark_status(rec.doc_id, IngestStatus.FAILED, error="invalid PDF magic bytes")
        return IngestStatus.FAILED.value
    if not (config.min_file_size_bytes <= size <= config.max_file_size_bytes):
        tmp.unlink(missing_ok=True)
        manifest.mark_status(rec.doc_id, IngestStatus.FAILED, error=f"size_out_of_bounds: actual size {size} out of bounds")
        return IngestStatus.FAILED.value
    sha = file_sha256(tmp)
    dup_of = manifest.find_by_sha256(sha, exclude_doc_id=rec.doc_id)
    if dup_of:
        tmp.unlink(missing_ok=True)
        manifest.mark_status(rec.doc_id, IngestStatus.SKIPPED_DUP, filter_reason=f"dup_of:{dup_of}", sha256=sha)
        return IngestStatus.SKIPPED_DUP.value
    if rec.sha256 and rec.sha256 != sha:
        tmp.unlink(missing_ok=True)
        manifest.mark_status(rec.doc_id, IngestStatus.FAILED, error="sha256 mismatch vs manifest")
        return IngestStatus.FAILED.value
    tmp.replace(dest)
    manifest.mark_status(rec.doc_id, IngestStatus.DOWNLOADED, sha256=file_sha256(dest), error=None)
    manifest.set_local_path(rec.doc_id, str(dest))
    meta = {"download_kind": "pdf", "file_size_bytes": size}
    meta.update(extra_meta)
    manifest.append_raw_meta(rec.doc_id, meta)
    return IngestStatus.DOWNLOADED.value


def _save_html(page_tmp: Path, rec: DocumentMetadata, manifest: Manifest, root: Path, extra_meta: dict) -> str:
    """Move fetched page tmp to its .html dest, verify from disk, mark status."""
    dest = target_path(rec, root, ext=".html")
    dest.parent.mkdir(parents=True, exist_ok=True)
    save_sha = file_sha256(page_tmp)
    save_size = page_tmp.stat().st_size
    page_tmp.replace(dest)
    verdict = verify_html_file(dest, rec, expected_sha=save_sha, expected_size=save_size)
    if not verdict["ok"]:
        dest.unlink(missing_ok=True)
        manifest.mark_status(rec.doc_id, IngestStatus.FAILED, error=verdict["reason"])
        manifest.append_raw_meta(rec.doc_id, {
            "download_kind": "html_failed", "html_verify_reason": verdict["reason"],
            "content_words": verdict["content_words"], "content_chars": verdict["content_chars"],
            **extra_meta,
        })
        return IngestStatus.FAILED.value
    dup_of = manifest.find_by_sha256(verdict["sha256"], exclude_doc_id=rec.doc_id)
    if dup_of:
        dest.unlink(missing_ok=True)
        manifest.mark_status(rec.doc_id, IngestStatus.SKIPPED_DUP, filter_reason=f"dup_of:{dup_of}", sha256=verdict["sha256"])
        return IngestStatus.SKIPPED_DUP.value
    manifest.mark_status(rec.doc_id, IngestStatus.DOWNLOADED, sha256=verdict["sha256"], error=None)
    manifest.set_local_path(rec.doc_id, str(dest))
    manifest.append_raw_meta(rec.doc_id, {
        "download_kind": "html", "downloaded_html": True,
        "content_words": verdict["content_words"], "content_chars": verdict["content_chars"],
        "html_identity": verdict["identity"], "file_size_bytes": verdict["size"],
        **extra_meta,
    })
    return IngestStatus.DOWNLOADED.value


def download_one(client, rec: DocumentMetadata, manifest: Manifest, root: Path, config: TriageConfig, *, sleep=time.sleep, pace_seconds: float = 2.5) -> str:
    """Returns final status value for this record."""
    if not rec.source_url or not host_allowed(rec.source_url):
        manifest.mark_status(rec.doc_id, IngestStatus.FAILED, error=f"non-official or missing source_url: {rec.source_url}")
        return IngestStatus.FAILED.value
    dest_pdf = target_path(rec, root)
    dest_pdf.parent.mkdir(parents=True, exist_ok=True)
    if is_direct_pdf(rec):
        tmp = dest_pdf.with_suffix(".pdf.part")
        try:
            try:
                stream_download(client, rec.source_url, tmp, sleep=sleep, pace_seconds=pace_seconds)
            except RuntimeError as error:
                fallback = bse_his_fallback(rec.source_url) if str(error) == "HTTP 404" else None
                if not fallback:
                    raise
                stream_download(client, fallback, tmp, sleep=sleep, pace_seconds=pace_seconds)
        except Exception as error:
            tmp.unlink(missing_ok=True)
            manifest.mark_status(rec.doc_id, IngestStatus.FAILED, error=str(error)[:500])
            return IngestStatus.FAILED.value
        return _finish_pdf(tmp, dest_pdf, rec, manifest, config, {})
    # India Ratings detail pages are JS shells; content lives in the
    # official detail API (discovered in the F10.2 live probe).
    api_url = indra_api_url(rec)
    if api_url:
        page_tmp = dest_pdf.with_suffix(".html.part")
        api_tmp = dest_pdf.with_suffix(".json.part")
        try:
            stream_download(client, api_url, api_tmp, sleep=sleep, pace_seconds=pace_seconds)
            composed = indra_html_from_api(api_tmp.read_bytes()) if api_tmp.exists() else None
        except Exception:
            composed = None
        api_tmp.unlink(missing_ok=True)
        if composed:
            page_tmp.write_text(composed, encoding="utf-8")
            return _save_html(page_tmp, rec, manifest, root, {"source_api": api_url})
    # Landing page: fetch HTML, prefer exactly one official PDF link.
    page_tmp = dest_pdf.with_suffix(".html.part")
    try:
        stream_download(client, rec.source_url, page_tmp, sleep=sleep, pace_seconds=pace_seconds)
    except Exception as error:
        page_tmp.unlink(missing_ok=True)
        manifest.mark_status(rec.doc_id, IngestStatus.FAILED, error=str(error)[:500])
        return IngestStatus.FAILED.value
    # Some "landing" URLs actually serve the PDF directly (e.g. ICRA
    # GetRationalReportFilePdf): PDF bytes saved as .html fail the HTML
    # encoding check (html_bad_encoding) on every retry. Detect magic
    # bytes and finish as PDF instead.
    if page_tmp.exists() and page_tmp.read_bytes()[:5] == PDF_MAGIC:
        if not pdf_identity_ok(page_tmp, rec):
            page_tmp.unlink(missing_ok=True)
            manifest.mark_status(rec.doc_id, IngestStatus.FAILED, error="pdf_wrong_document")
            return IngestStatus.FAILED.value
        pdf_tmp = dest_pdf.with_suffix(".pdf.part")
        page_tmp.replace(pdf_tmp)
        return _finish_pdf(pdf_tmp, dest_pdf, rec, manifest, config, {"direct_pdf_at_landing_url": True})
    page_text = page_tmp.read_bytes().decode("utf-8", errors="replace") if page_tmp.exists() else ""
    links = extract_pdf_links(page_text, rec.source_url)
    if len(links) == 1:
        tmp = dest_pdf.with_suffix(".pdf.part")
        resolved_ok = False
        try:
            stream_download(client, links[0], tmp, sleep=sleep, pace_seconds=pace_seconds)
            resolved_ok = tmp.exists() and tmp.read_bytes()[:5] == PDF_MAGIC
        except Exception:
            resolved_ok = False
        if resolved_ok and not pdf_identity_ok(tmp, rec):
            resolved_ok = False  # generic/wrong PDF (probe bug): save HTML instead
        if resolved_ok:
            page_tmp.unlink(missing_ok=True)
            return _finish_pdf(tmp, dest_pdf, rec, manifest, config, {"resolved_pdf_url": links[0]})
        tmp.unlink(missing_ok=True)  # bad resolved PDF: fall back to saved HTML (spec 2.7)
        return _save_html(page_tmp, rec, manifest, root, {"resolved_pdf_url_failed": links[0]})
    extra: dict = {}
    if len(links) > 1:
        extra = {"ambiguous_pdf_links": links}
    return _save_html(page_tmp, rec, manifest, root, extra)


def select_records(records, *, doc_ids=None, start=None, end=None):
    """Scope filter: explicit doc_id list and/or filing_date range. Never all queued."""
    if doc_ids is None and start is None and end is None:
        raise ValueError("scope required: pass --doc-ids and/or --start/--end (never download all queued)")
    selected = list(records)
    if doc_ids:
        by_id = {r.doc_id: r for r in selected}
        selected = [by_id[d] for d in doc_ids if d in by_id]
    if start is not None or end is not None:
        selected = [
            r for r in selected
            if r.filing_date is not None
            and (start is None or r.filing_date >= start)
            and (end is None or r.filing_date <= end)
        ]
    return selected


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Download scoped queued PDFs/HTML (F10.2: --start/--end required unless --doc-ids)")
    parser.add_argument("--manifest", type=Path, default=Path("data/index/manifest.sqlite3"))
    parser.add_argument("--root", type=Path, default=Path("data/raw"))
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--config", type=Path, default=default_config_path())
    parser.add_argument("--pace-seconds", type=float, default=2.5)
    parser.add_argument("--jitter-pct", type=float, default=10.0)
    parser.add_argument("--doc-ids", type=Path, default=None, help="file with one doc_id per line; download only these queued rows")
    parser.add_argument("--start", type=date.fromisoformat, default=None, help="earliest filing_date (inclusive)")
    parser.add_argument("--end", type=date.fromisoformat, default=None, help="latest filing_date (inclusive)")
    args = parser.parse_args(argv)
    if not args.doc_ids and not args.start and not args.end:
        parser.error("scope required: pass --doc-ids and/or --start/--end (never download all queued)")
    import httpx

    config = TriageConfig.from_file(args.config)
    jitter = args.jitter_pct / 100.0

    def paced_sleep(seconds: float) -> None:
        time.sleep(seconds * random.uniform(1.0 - jitter, 1.0 + jitter)) if seconds else None

    counts: dict[str, int] = {}
    with httpx.Client(headers={"User-Agent": USER_AGENT}, follow_redirects=True, timeout=120) as client, Manifest(args.manifest) as manifest:
        records = manifest.records_by_status(IngestStatus.QUEUED_DOWNLOAD)
        wanted = None
        if args.doc_ids:
            wanted = [ln.strip() for ln in args.doc_ids.read_text().splitlines() if ln.strip() and not ln.startswith('#')]
        records = select_records(records, doc_ids=wanted, start=args.start, end=args.end)
        if wanted:
            missing = [d for d in wanted if d not in {r.doc_id for r in records}]
            print(f"not selected/queued (skipped): {len(missing)} of {len(wanted)}")
        print(f"selected: {len(records)}")
        if args.limit is not None:
            records = records[: args.limit]
        for rec in records:
            status = download_one(client, rec, manifest, args.root, config, pace_seconds=args.pace_seconds, sleep=paced_sleep)
            counts[status] = counts.get(status, 0) + 1
            print(f"{rec.doc_id}: {status}", flush=True)
    print("download counts:", counts)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
