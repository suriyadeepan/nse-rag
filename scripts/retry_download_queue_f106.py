"""Retry PENDING download_failed/http_blocked manual-queue jobs, one by one.

Conservative on purpose: pace = 1.5x the normal downloader pace (3.75s)
with 10% jitter, browser-like headers, and per-host cookie seeding
(a homepage GET first, so sites that set session cookies behave).
Tags are normalized first (category recomputed from the document's
current error), CRISIL docs are never touched (title lane only), and
truncated/invalid URLs are skipped without fetching.
Success completes the job; failure re-tags it with the new error category.
"""
from __future__ import annotations

import argparse
import importlib.util
import random
import sqlite3
import sys
import time
from pathlib import Path
from urllib.parse import urlparse

sys.path.insert(0, "src")

from nse_rag.manual_queue import ManualQueue, category_for_reason  # noqa: E402
from nse_rag.schema import IngestStatus  # noqa: E402

RETRY_CATEGORIES = ("download_failed", "http_blocked")
BROWSER_HEADERS = {
    "User-Agent": ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                   "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Safari/537.36"),
    "Accept": "text/html,application/xhtml+xml,application/pdf,*/*;q=0.8",
    "Accept-Language": "en-IN,en;q=0.9",
}


def _load(name: str, path: str):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def usable_url(url: str | None) -> bool:
    if not url or not url.startswith(("http://", "https://")):
        return False
    path = urlparse(url).path
    return path not in ("/", "/-") and len(path) > 1  # rejects truncated manifest URLs


def is_crisil(job: dict) -> bool:
    return ((job.get("doc_id") or "").lower().startswith("crisil:")
            or (job.get("source") or "") == "crisil"
            or "crisil" in (job.get("source_url") or "").lower())


def select_jobs(jobs: list[dict], categories=RETRY_CATEGORIES, limit: int = 0) -> list[dict]:
    out = [j for j in jobs if j["status"] == "PENDING" and j["category"] in categories
           and not is_crisil(j) and usable_url(j.get("source_url"))
           and not (j.get("reason") or "").startswith("size_out_of_bounds")]
    return out[:limit] if limit else out


def doc_errors(manifest_path: Path) -> dict[str, tuple[str | None, str | None]]:
    con = sqlite3.connect(f"file:{manifest_path}?mode=ro", uri=True)
    rows = con.execute("SELECT doc_id, error_message, source_system FROM documents").fetchall()
    con.close()
    return {d: (e, s) for d, e, s in rows}


def normalize_tags(queue: ManualQueue, errors: dict, dry_run: bool = False) -> tuple[int, int]:
    """Recompute category from current doc error; close any CRISIL jobs. Returns (retagged, crisil_closed)."""
    retagged = closed = 0
    for job in queue.list():
        if is_crisil(job) and job["status"] == "PENDING":
            if not dry_run:
                queue.complete(job["job_id"])
            closed += 1
            continue
        if job["status"] != "PENDING" or job["category"] not in RETRY_CATEGORIES:
            continue
        err, src = errors.get(job["doc_id"], (None, None))
        want = category_for_reason(err or job.get("reason"), src)
        if want != job["category"] and want in RETRY_CATEGORIES + ("login_or_captcha", "thin_or_empty_html", "corrupt_or_wrong_pdf"):
            if not dry_run:
                queue.retag(job["job_id"], want, (err or job.get("reason") or "")[:300])
            retagged += 1
    return retagged, closed


def seed_cookies(client, url: str, seeded: set[str]) -> None:
    p = urlparse(url)
    key = f"{p.scheme}://{p.netloc}"
    if key in seeded:
        return
    seeded.add(key)
    try:
        client.get(key + "/", timeout=15)
    except Exception:
        pass  # cookies are best-effort; the fetch itself decides success


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Retry download_failed/http_blocked queue jobs slowly, one by one")
    ap.add_argument("--manifest", type=Path, default=Path("data/index/manifest.sqlite3"))
    ap.add_argument("--root", type=Path, default=Path("data/raw"))
    ap.add_argument("--pace-seconds", type=float, default=3.75, help="delay between fetches (default 2.5s pace x1.5)")
    ap.add_argument("--jitter-pct", type=float, default=10.0)
    ap.add_argument("--limit", type=int, default=0, help="0 = all pending retry jobs")
    ap.add_argument("--dry-run", action="store_true", help="list what would be retried, change nothing")
    args = ap.parse_args(argv)

    from nse_rag.manifest import Manifest
    from nse_rag.triage import TriageConfig, default_config_path

    dl = _load("download_queued_retry", "scripts/download_queued.py")
    jitter = args.jitter_pct / 100.0

    def paced_sleep(seconds: float) -> None:
        if seconds:
            time.sleep(seconds * random.uniform(1.0 - jitter, 1.0 + jitter))

    with ManualQueue(args.manifest) as queue:
        retagged, crisil_closed = normalize_tags(queue, doc_errors(args.manifest), args.dry_run)
        jobs = select_jobs(queue.list(), RETRY_CATEGORIES, args.limit)
        print(f"queue: retagged={retagged} crisil_closed={crisil_closed} selected={len(jobs)}"
              f" pace={args.pace_seconds}s{'+jitter' if jitter else ''} dry_run={args.dry_run}", flush=True)
        if args.dry_run:
            for j in jobs[:20]:
                print(" would retry:", j["doc_id"], j["category"], j["source_url"])
            return 0
        if not jobs:
            print("RECOVERED=0 FAILED=0 SKIPPED=0")
            return 0
        config = TriageConfig.from_file(default_config_path())
        seeded: set[str] = set()
        recovered = failed = 0
        with Manifest(args.manifest) as manifest, _httpx_client() as client:
            for job in jobs:
                doc_id = job["doc_id"]
                manifest.mark_status(doc_id, IngestStatus.QUEUED_DOWNLOAD, error=None)
                rec = next((r for r in manifest.records_by_status(IngestStatus.QUEUED_DOWNLOAD)
                            if r.doc_id == doc_id), None)
                if rec is None:
                    print(f"{doc_id}: record missing, skipped", flush=True)
                    continue
                seed_cookies(client, rec.source_url or "", seeded)
                status = dl.download_one(client, rec, manifest, args.root, config,
                                         pace_seconds=args.pace_seconds, sleep=paced_sleep)
                err, src = doc_errors(args.manifest).get(doc_id, (None, None))
                if status in ("downloaded", "skipped_dup"):
                    recovered += 1
                    for j in queue.list():
                        if j["doc_id"] == doc_id and j["status"] == "PENDING":
                            queue.complete(j["job_id"])
                    print(f"{doc_id}: {status} (job completed)", flush=True)
                else:
                    failed += 1
                    want = category_for_reason(err, src)
                    if want != "crisil_browser_import":
                        queue.retag(job["job_id"], want, (err or status)[:300])
                    print(f"{doc_id}: {status} err={err} retagged={want}", flush=True)
                paced_sleep(args.pace_seconds)
        print(f"RECOVERED={recovered} FAILED={failed} SKIPPED=0")
    return 0


def _httpx_client():
    import httpx
    return httpx.Client(headers=BROWSER_HEADERS, follow_redirects=True, timeout=120)


if __name__ == "__main__":
    raise SystemExit(main())
