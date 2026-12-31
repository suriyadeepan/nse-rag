"""Manual inbox import (F10.6 follow-up): load browser downloads by hand.

Some queue jobs can only be fetched in a real browser. The user saves the
file into data/manual-inbox/ named after the job id shown on the card, e.g.

    data/manual-inbox/man-5d71499fe782.pdf      (or .html for a web page)

This stage (runs inside the upload script, can also run standalone):
  1. imports every matching file through the SAME checks as the downloader
     (PDF magic + size bounds + identity, or saved-HTML verification),
     marks the document downloaded and completes its open queue jobs;
  2. removes pending download jobs whose source URL is corrupt/truncated
     (they can never be fetched; REMOVED jobs never come back).

Imported files are moved to data/manual-inbox/done/. Files that fail checks
stay in the inbox and are reported, never silently dropped.
"""
from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import download_queued as dq

from nse_rag.manifest import Manifest
from nse_rag.manual_queue import ManualQueue, is_corrupt_url
from nse_rag.schema import IngestStatus
from nse_rag.triage import TriageConfig, default_config_path

DOWNLOAD_CATEGORIES = (
    "download_failed", "http_blocked", "thin_or_empty_html",
    "login_or_captcha", "corrupt_or_wrong_pdf", "unsupported_source",
)
DONE_STATUSES = (IngestStatus.DOWNLOADED.value, IngestStatus.SKIPPED_DUP.value)


def import_file(path: Path, job: dict, rec, manifest: Manifest, queue: ManualQueue,
                root: Path, config: TriageConfig) -> str:
    """Returns the manifest status after importing one inbox file."""
    ext = path.suffix.lower()
    dest = dq.target_path(rec, root, ext=".pdf" if ext == ".pdf" else ".html")
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name(dest.name + ".inbox-tmp")
    shutil.copyfile(path, tmp)
    extra = {"manual_inbox": True, "source_job_id": job["job_id"]}
    try:
        if ext == ".pdf":
            if tmp.read_bytes()[:5] != dq.PDF_MAGIC:
                tmp.unlink(missing_ok=True)
                return "failed:bad_pdf_magic"
            if not dq.pdf_identity_ok(tmp, rec):
                tmp.unlink(missing_ok=True)
                return "failed:wrong_document"
            return dq._finish_pdf(tmp, dest, rec, manifest, config, extra)
        if ext in (".html", ".htm"):
            return dq._save_html(tmp, rec, manifest, root, extra)
        tmp.unlink(missing_ok=True)
        return "failed:unsupported_extension"
    except Exception as error:  # noqa: BLE001 - keep inbox file, report, move on
        tmp.unlink(missing_ok=True)
        return f"failed:{type(error).__name__}"


def run(manifest_path: Path, inbox: Path, root: Path, config: TriageConfig, *, sweep: bool = True) -> dict:
    inbox.mkdir(parents=True, exist_ok=True)
    summary = {"imported": [], "failed": [], "removed_corrupt_url": [], "skipped": []}
    with Manifest(manifest_path) as manifest, ManualQueue(manifest_path) as queue:
        records = {}
        for status in (IngestStatus.QUEUED_DOWNLOAD, IngestStatus.FAILED):
            for rec in manifest.records_by_status(status):
                records.setdefault(rec.doc_id, rec)
        for path in sorted(inbox.iterdir()):
            if not path.is_file() or path.suffix.lower() not in (".pdf", ".html", ".htm"):
                continue
            job_id = path.name.split("__", 1)[0].rsplit(".", 1)[0].strip().lower()
            job = queue.get(job_id)
            if job is None:
                summary["skipped"].append(f"{path.name}: no such job")
                continue
            if job["status"] in ("COMPLETED", "REMOVED"):
                summary["skipped"].append(f"{path.name}: job already {job['status']}")
                continue
            rec = records.get(job["doc_id"])
            if rec is None:
                summary["failed"].append(f"{path.name}: document not queued/failed in manifest")
                continue
            result = import_file(path, job, rec, manifest, queue, root, config)
            if result in DONE_STATUSES:
                for open_job in queue.list():
                    if open_job["doc_id"] == job["doc_id"] and open_job["status"] not in ("COMPLETED", "REMOVED"):
                        queue.complete(open_job["job_id"])
                done_dir = inbox / "done"
                done_dir.mkdir(exist_ok=True)
                path.replace(done_dir / path.name)
                summary["imported"].append(f"{path.name} -> {job['doc_id']} ({result})")
            else:
                summary["failed"].append(f"{path.name} -> {job['doc_id']}: {result}")
        if sweep:
            for job in queue.list():
                if job["status"] == "PENDING" and job.get("category") in DOWNLOAD_CATEGORIES \
                        and is_corrupt_url(job.get("source_url")):
                    queue.remove(job["job_id"], f"corrupt_url_removed: {job.get('source_url')}")
                    summary["removed_corrupt_url"].append(f"{job['job_id']} {job['doc_id']} {job.get('source_url')}")
    return summary


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Import manual browser downloads from data/manual-inbox/ (F10.6)")
    parser.add_argument("--manifest", type=Path, default=Path("data/index/manifest.sqlite3"))
    parser.add_argument("--inbox", type=Path, default=Path("data/manual-inbox"))
    parser.add_argument("--root", type=Path, default=Path("data/raw"))
    parser.add_argument("--config", type=Path, default=default_config_path())
    parser.add_argument("--no-sweep", action="store_true", help="do not remove corrupt-URL jobs")
    args = parser.parse_args(argv)
    config = TriageConfig.from_file(args.config)
    summary = run(args.manifest, args.inbox, args.root, config, sweep=not args.no_sweep)
    for key in ("imported", "failed", "removed_corrupt_url", "skipped"):
        for line in summary[key]:
            print(f"manual-inbox {key}: {line}")
    print(f"manual-inbox done: imported={len(summary['imported'])} failed={len(summary['failed'])} "
          f"removed_corrupt_url={len(summary['removed_corrupt_url'])} skipped={len(summary['skipped'])}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
