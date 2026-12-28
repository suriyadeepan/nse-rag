"""Selective Tier 1 PDF downloader (F09.3 Stage 3).

Downloads only manifest records in `queued_download` status. Official
BSE/NSE hosts only; >=2s pacing per host (sequential); <=3 retries on
429/5xx. BSE AttachLive 404 falls back to AttachHis. Validates %PDF- magic
and actual size bounds, computes SHA-256, byte-identical duplicates become
skipped_dup. Resumable: completed downloads are `downloaded`, never re-fetched
by re-running this script (it only selects queued records).
"""

from __future__ import annotations

import argparse
import hashlib
import random
import re
import sys
import time
from pathlib import Path
from urllib.parse import urlparse

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from nse_rag.manifest import Manifest, file_sha256  # noqa: E402
from nse_rag.schema import DocumentMetadata, IngestStatus  # noqa: E402
from nse_rag.triage import TriageConfig, default_config_path  # noqa: E402

ALLOWED_HOST_SUFFIXES = ("bseindia.com", "nseindia.com", "nseindia.in", "archives.nseindia.com")
USER_AGENT = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 Chrome/120 Safari/537.36"
PDF_MAGIC = b"%PDF-"


def host_allowed(url: str | None) -> bool:
    if not url:
        return False
    host = (urlparse(url).hostname or "").casefold()
    return any(host == suffix or host.endswith("." + suffix) for suffix in ALLOWED_HOST_SUFFIXES)


def bse_his_fallback(url: str) -> str | None:
    if "/AttachLive/" in url:
        return url.replace("/AttachLive/", "/AttachHis/")
    return None


def target_path(rec: DocumentMetadata, root: Path) -> Path:
    ym = rec.filing_date.strftime("%Y-%m") if rec.filing_date else "undated"
    safe_doc_id = re.sub(r"[^A-Za-z0-9._-]", "-", rec.doc_id)
    return root / rec.doc_type.value / ym / f"{safe_doc_id}.pdf"


def stream_download(client, url: str, dest_tmp: Path, *, sleep, pace_seconds: float) -> int:
    """Returns bytes written. Retries 429/5xx up to 3 times; 404 raises FileNotFoundError-ish RuntimeError('HTTP 404')."""
    last_error: Exception | None = None
    for attempt in range(4):
        try:
            with client.stream("GET", url) as response:
                if response.status_code == 404:
                    raise RuntimeError("HTTP 404")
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
            if str(error) == "HTTP 404":
                raise
            if attempt < 3:
                sleep(2 ** attempt)
        except Exception as error:
            last_error = error
            if attempt < 3:
                sleep(2 ** attempt)
    raise RuntimeError(f"download failed: {last_error}")


def download_one(client, rec: DocumentMetadata, manifest: Manifest, root: Path, config: TriageConfig, *, sleep=time.sleep, pace_seconds: float = 2.0) -> str:
    """Returns final status value for this record."""
    if not rec.source_url or not host_allowed(rec.source_url):
        manifest.mark_status(rec.doc_id, IngestStatus.FAILED, error=f"non-official or missing source_url: {rec.source_url}")
        return IngestStatus.FAILED.value
    dest = target_path(rec, root)
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(".pdf.part")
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
    head = tmp.read_bytes()[:5] if tmp.exists() else b""
    size = tmp.stat().st_size if tmp.exists() else 0
    if head != PDF_MAGIC:
        tmp.unlink(missing_ok=True)
        manifest.mark_status(rec.doc_id, IngestStatus.FAILED, error="invalid PDF magic bytes")
        return IngestStatus.FAILED.value
    if not (config.min_file_size_bytes <= size <= config.max_file_size_bytes):
        tmp.unlink(missing_ok=True)
        manifest.mark_status(rec.doc_id, IngestStatus.SKIPPED_NOISE, filter_reason="size_out_of_bounds", error=f"actual size {size} out of bounds")
        return IngestStatus.SKIPPED_NOISE.value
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
    return IngestStatus.DOWNLOADED.value


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Download queued Tier 1 PDFs (post-triage only)")
    parser.add_argument("--manifest", type=Path, default=Path("data/index/manifest.sqlite3"))
    parser.add_argument("--root", type=Path, default=Path("data/raw"))
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--config", type=Path, default=default_config_path())
    parser.add_argument("--pace-seconds", type=float, default=2.5)
    parser.add_argument("--jitter-pct", type=float, default=10.0)
    parser.add_argument("--doc-ids", type=Path, default=None, help="F09.7: file with one doc_id per line; download only these queued rows")
    args = parser.parse_args(argv)
    import httpx

    config = TriageConfig.from_file(args.config)
    jitter = args.jitter_pct / 100.0

    def paced_sleep(seconds: float) -> None:
        time.sleep(seconds * random.uniform(1.0 - jitter, 1.0 + jitter)) if seconds else None

    counts: dict[str, int] = {}
    with httpx.Client(headers={"User-Agent": USER_AGENT}, follow_redirects=True, timeout=120) as client, Manifest(args.manifest) as manifest:
        records = manifest.records_by_status(IngestStatus.QUEUED_DOWNLOAD)
        if args.doc_ids:
            wanted = [ln.strip() for ln in args.doc_ids.read_text().splitlines() if ln.strip() and not ln.startswith('#')]
            by_id = {r.doc_id: r for r in records}
            records = [by_id[d] for d in wanted if d in by_id]
            missing = [d for d in wanted if d not in by_id]
            if missing:
                print(f"not queued (skipped): {len(missing)} of {len(wanted)}")
        if args.limit is not None:
            records = records[: args.limit]
        for rec in records:
            status = download_one(client, rec, manifest, args.root, config, pace_seconds=args.pace_seconds, sleep=paced_sleep)
            counts[status] = counts.get(status, 0) + 1
            print(f"{rec.doc_id}: {status}")
    print("download counts:", counts)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
