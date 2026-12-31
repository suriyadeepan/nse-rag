"""F10.6 orchestrator: one command runs F10.1->F10.4 stages for a date range,
then (optionally) uploads new points to the AWS /api/ingest endpoint.

Stages are the existing proven scripts, called as subprocesses. Finished work
is skipped by those scripts (resumable). Failures in range become manual jobs.
Local-only mode (no --aws-url): chunk/embed into local Qdrant, upload skipped.
"""
from __future__ import annotations

import argparse
import json
import os
import sqlite3
import subprocess
import sys
import time
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, "src")
sys.path.insert(0, "scripts")

from nse_rag.manual_queue import ManualQueue, category_for_reason

DEFAULT_MANIFEST = Path("data/index/manifest.sqlite3")


def week_range(week: str) -> tuple[str, str]:
    monday = date.fromisocalendar(int(week[:4]), int(week[6:8]), 1)
    return monday.isoformat(), (monday + timedelta(days=6)).isoformat()


def scan_failures(manifest_path: Path, start: str, end: str) -> list[dict]:
    """Create manual jobs for FAILED download rows + failed embed rows in range."""
    con = sqlite3.connect(f"file:{manifest_path}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    cols = {r[1] for r in con.execute("PRAGMA table_info(documents)")}
    wanted = [c for c in ("doc_id", "title", "company_name", "filing_date", "source_url",
                          "source_system", "error_message", "raw_meta_json", "status") if c in cols]
    rows = [dict(r) for r in con.execute(
        f"SELECT {','.join(wanted)} FROM documents "
        "WHERE filing_date>=? AND filing_date<=?", (start, end))]
    con.close()
    created = []
    with ManualQueue(manifest_path) as queue:
        for row in rows:
            reason, category = None, None
            if "crisil" in (row.get("source_system") or "").lower() \
                    or (row.get("doc_id") or "").lower().startswith("crisil:"):
                continue  # handled by CRISIL title lane; never manual queue (any failure kind)
            if row.get("status") == "failed":
                reason = row.get("error_message") or "download_failed"
                category = category_for_reason(reason, row.get("source_system"))
            raw = json.loads(row.get("raw_meta_json") or "{}")
            f104 = raw.get("f104") or {}
            if f104.get("disposition") == "failed":
                reason = f104.get("error") or reason
                category = "embed_failed"
            uploaded = (raw.get("f106") or {}).get("disposition") == "uploaded"
            if category and not uploaded:
                created.append(queue.create(
                    doc_id=row["doc_id"], category=category,
                    reason=str(reason)[:300], title=row.get("title"),
                    company=row.get("company_name"), filing_date=row.get("filing_date"),
                    source_url=row.get("source_url")))
    return created


def run_stage(cmd: list[str]) -> int:
    print("+", " ".join(cmd), flush=True)
    return subprocess.run(cmd, check=False).returncode


def stage_commands(manifest: Path, start: str, end: str, ledger: Path) -> list[list[str]]:
    py = sys.executable
    cmds = [
        [py, "scripts/filter_week_f101.py", "--manifest", str(manifest),
         "--start", start, "--end", end, "--apply"],
        # CRISIL title lane (F10.6): no public PDF exists; keep title+date as a
        # chunk when company+rating present, else drop. Never manual queue.
        # Gemma REVIEW rows: agent disposition BY METADATA first
        # (generic-titled noise dropped without downloading; material
        # categories promoted into download -> content -> agent text review).
        [py, "scripts/disposition_gemma_reviews_f106.py", "--manifest", str(manifest),
         "--start", start, "--end", end],
        [py, "scripts/crisil_title_chunks_f106.py", "--manifest", str(manifest),
         "--start", start, "--end", end],
        # Manual inbox: browser downloads the user saved as
        # data/manual-inbox/<job_id>.pdf|html load here (checked like the
        # downloader); corrupt-URL pending jobs are removed for good.
        [py, "scripts/manual_inbox_import_f106.py", "--manifest", str(manifest)],
        [py, "scripts/download_queued.py", "--manifest", str(manifest),
         "--start", start, "--end", end],
        [py, "scripts/filter_content_f103.py", "--manifest", str(manifest),
         "--start", start, "--end", end],
        # Agent disposition of content REVIEW rows (F10.3 A001 pattern, script
        # already read-verified: >=1000 words keep, <100 words drop). Runs on
        # all content_review rows (only this range's are open normally).
        [py, "scripts/disposition_reviews_f103.py", "--manifest", str(manifest)],
        [py, "scripts/chunk_embed_f104.py", "--manifest", str(manifest),
         "--start", start, "--end", end, "--ledger-out", str(ledger)],
    ]
    # Agent-read stage for content REVIEW middle-band rows (100-999 words,
    # the ones Gemma/content rules could not settle): fully automatic --
    # muse-ember-1.1 (OpenCode Go) reads each text and decides keep/drop
    # with a reason; fail-closed rows stay unchunked, never sent to a
    # human. A manual decisions file, if present, is applied first.
    decisions = Path("eval/agent-read-decisions.json")
    if decisions.exists():
        cmds.insert(-1, [py, "scripts/agent_read_reviews_f106.py", "--manifest", str(manifest),
                         "--apply", str(decisions)])
    cmds.insert(-1, [py, "scripts/agent_read_reviews_f106.py", "--manifest", str(manifest), "--auto"])
    return cmds


def upload_new_points(manifest_path: Path, start: str, end: str, aws_url: str,
                      token: str, *, batch: int = 32) -> dict:
    # Live lesson (2026-12-30): a 256-point JSON body (~5 MB) broke the HTTPS
    # connection mid-send. Small batches + per-batch retries are the fix;
    # upserts are idempotent (UUIDv5 ids), so retrying a batch is safe.
    """Scroll local Qdrant for indexed-not-uploaded docs in range; POST batches."""
    import urllib.error
    import urllib.request

    from qdrant_client import QdrantClient, models

    from nse_rag.manifest import Manifest

    con = sqlite3.connect(f"file:{manifest_path}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    rows = [dict(r) for r in con.execute(
        "SELECT doc_id, raw_meta_json FROM documents WHERE filing_date>=? AND filing_date<=?",
        (start, end))]
    con.close()
    todo = []
    for row in rows:
        raw = json.loads(row.get("raw_meta_json") or "{}")
        if (raw.get("f104") or {}).get("disposition") == "indexed" \
                and (raw.get("f106") or {}).get("disposition") != "uploaded":
            todo.append(row["doc_id"])
    client = QdrantClient(url=os.environ.get("QDRANT_URL", "http://127.0.0.1:6333"))
    collection = os.environ.get("QDRANT_COLLECTION", "f104_chunks_768")
    points: list[dict] = []
    for doc_id in todo:
        offset = None
        while True:
            found, offset = client.scroll(
                collection_name=collection, limit=256, offset=offset, with_payload=True,
                with_vectors=True,
                scroll_filter=models.Filter(must=[models.FieldCondition(
                    key="doc_id", match=models.MatchValue(value=doc_id))]))
            for pt in found:
                vec = pt.vector or {}
                dense = vec.get("dense") if isinstance(vec, dict) else None
                sparse = vec.get("bm25") if isinstance(vec, dict) else None
                item = {"id": str(pt.id), "vector": list(dense or []), "payload": dict(pt.payload or {})}
                if sparse is not None:
                    item["sparse"] = {"indices": list(sparse.indices), "values": list(sparse.values)}
                points.append(item)
            if offset is None:
                break
    upserted = 0
    for i in range(0, len(points), batch):
        body = json.dumps({"points": points[i:i + batch]}).encode()
        last_error = None
        for attempt in range(4):
            try:
                req = urllib.request.Request(
                    aws_url.rstrip("/") + "/api/ingest", data=body, method="POST",
                    headers={"Content-Type": "application/json", "Authorization": f"Bearer {token}",
                             "User-Agent": "curl/8.7.1"})
                with urllib.request.urlopen(req, timeout=120) as resp:
                    upserted += int(json.loads(resp.read()).get("upserted", 0))
                last_error = None
                break
            except (urllib.error.URLError, TimeoutError, OSError) as error:  # broken pipe / timeout: idempotent retry
                last_error = error
                print(f"upload batch @{i} attempt {attempt + 1} failed: {error}", flush=True)
                time.sleep(3 * (attempt + 1))
        if last_error is not None:
            raise last_error
    if upserted != len(points):
        raise RuntimeError(f"upload count mismatch: sent {len(points)} upserted {upserted}")
    with Manifest(manifest_path) as manifest:
        for doc_id in todo:
            manifest.append_raw_meta(doc_id, {"f106": {
                "disposition": "uploaded", "points": sum(1 for p in points if p["payload"].get("doc_id") == doc_id),
                "recorded_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}})
    return {"docs": len(todo), "points": len(points), "upserted": upserted}


def write_audit(manifest_path: Path, start: str, end: str, out_prefix: Path, extra: dict) -> dict:
    con = sqlite3.connect(f"file:{manifest_path}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    counts = {r["status"]: r["n"] for r in con.execute(
        "SELECT status, COUNT(*) n FROM documents WHERE filing_date>=? AND filing_date<=? GROUP BY status",
        (start, end))}
    con.close()
    with ManualQueue(manifest_path) as queue:
        jobs = queue.list()
    audit = {"start": start, "end": end, "status_counts_in_range": counts,
             "manual_jobs_total": len(jobs),
             "manual_jobs_pending": sum(1 for j in jobs if j["status"] == "PENDING"),
             **extra}
    out_prefix.parent.mkdir(parents=True, exist_ok=True)
    out_prefix.with_suffix(".json").write_text(json.dumps(audit, indent=1))
    lines = [f"# F10.6 ingest audit {start}..{end}", ""]
    lines += [f"- status `{k}`: {v}" for k, v in sorted(counts.items())]
    lines += [f"- manual jobs pending: {audit['manual_jobs_pending']} of {audit['manual_jobs_total']} total",
              f"- detail: {extra}"]
    out_prefix.with_suffix(".md").write_text("\n".join(lines) + "\n")
    return audit


def cmd_status(manifest: Path) -> int:
    with ManualQueue(manifest) as queue:
        jobs = queue.list()
    con = sqlite3.connect(f"file:{manifest}?mode=ro", uri=True)
    counts = {r[0]: r[1] for r in con.execute("SELECT status, COUNT(*) FROM documents GROUP BY status")}
    con.close()
    print("documents by status:", counts)
    print(f"manual jobs: {len(jobs)} total, "
          f"{sum(1 for j in jobs if j['status'] == 'PENDING')} pending")
    for j in jobs:
        if j["status"] == "PENDING":
            print(f"  {j['job_id']} {j['category']} {j['doc_id']} :: {j['title']}")
    return 0


def cmd_queue(args) -> int:
    with ManualQueue(args.manifest) as queue:
        if args.queue_cmd == "list":
            for j in queue.list():
                print(f"{j['job_id']} [{j['status']}] {j['category']} {j['doc_id']} {j['company'] or ''} :: {j['title']}")
        elif args.queue_cmd == "show":
            job = queue.get(args.job_id)
            if not job:
                print("no such job:", args.job_id); return 1
            print(json.dumps(job, indent=1, ensure_ascii=False))
        elif args.queue_cmd == "retry":
            job = queue.retry(args.job_id)
            print("retrying (agent re-runs stage for this doc):", json.dumps(job, ensure_ascii=False) if job else None)
            if job:
                print("next: uv run python scripts/ingest_range_f106.py --start <range-start> --end <range-end>")
        elif args.queue_cmd == "retry-ready":
            print("retry-ready jobs:", [j["job_id"] for j in queue.retry_ready()])
        elif args.queue_cmd == "resolve":
            print(queue.resolve(args.job_id))
        elif args.queue_cmd == "remove":
            job = queue.remove(args.job_id, "removed_by_user: corrupt or useless source URL")
            print("removed (never comes back):", json.dumps(job, ensure_ascii=False) if job else None)
        elif args.queue_cmd == "stats":
            jobs = queue.list()
            cats: dict[str, int] = {}
            srcs: dict[str, int] = {}
            for j in jobs:
                if j["status"] == "PENDING":
                    cats[j["category"]] = cats.get(j["category"], 0) + 1
                    srcs[j.get("source") or "?"] = srcs.get(j.get("source") or "?", 0) + 1
            print(f"total={len(jobs)} pending={sum(cats.values())}")
            print("pending by category:", dict(sorted(cats.items())))
            print("pending by source:", dict(sorted(srcs.items())))
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="F10.6 weekly ingestion orchestrator")
    ap.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    ap.add_argument("--start", default=None)
    ap.add_argument("--end", default=None)
    ap.add_argument("--week", default=None, help="e.g. 2026-W51 (Mon..Sun)")
    ap.add_argument("--aws-url", default=os.environ.get("F106_AWS_URL", ""),
                    help="AWS app base URL; empty = local-only, upload skipped")
    ap.add_argument("--audit-prefix", type=Path, default=Path("eval/f106-ingest-audit"))
    sub = ap.add_subparsers(dest="cmd")
    sub.add_parser("status")
    q = sub.add_parser("queue")
    q.add_argument("queue_cmd", choices=["list", "show", "retry", "retry-ready", "resolve", "stats", "remove"])
    q.add_argument("job_id", nargs="?", default="")
    args = ap.parse_args(argv)

    if args.cmd == "status":
        return cmd_status(args.manifest)
    if args.cmd == "queue":
        return cmd_queue(args)

    start, end = (args.start, args.end)
    if args.week:
        start, end = week_range(args.week)
    if not (start and end):
        ap.error("scope required: pass --start/--end or --week (never ingest all)")
    ledger = Path("eval/f106-ledger.json")
    for cmd in stage_commands(args.manifest, start, end, ledger):
        rc = run_stage(cmd)
        if rc != 0:
            print(f"stage failed rc={rc}: {cmd[1]} — re-running the command resumes", file=sys.stderr)
            return rc
    jobs = scan_failures(args.manifest, start, end)
    extra: dict = {"manual_jobs_created": len(jobs), "upload": "skipped-local-only"}
    if args.aws_url:
        token = os.environ.get("F106_API_TOKEN", "")
        if not token:
            print("F106_API_TOKEN not set; upload skipped", file=sys.stderr)
        else:
            extra["upload"] = upload_new_points(args.manifest, start, end, args.aws_url, token)
    audit = write_audit(args.manifest, start, end, args.audit_prefix, extra)
    print(f"DONE {start}..{end} manual_pending={audit['manual_jobs_pending']} audit={args.audit_prefix}.md")
    if audit["manual_jobs_pending"]:
        print("Open http://127.0.0.1:8000/man-job-queue (server: NSE_MANUAL_QUEUE_PAGE=1 uv run python -m nse_rag.api)")
        print("Retry downloads (slow, one by one): caffeinate -dimsu uv run python scripts/retry_download_queue_f106.py")
        print("Retry embeds (needs PAIL up):       uv run python scripts/retry_embed_queue_f106.py")
        print("Queue remaining counts:             uv run python scripts/ingest_range_f106.py queue stats")
        print("Manual download option: save the browser download as data/manual-inbox/<job_id>.pdf (or .html),")
        print("  then re-run this upload script - it checks and loads the file, and removes broken-URL jobs.")
        print("Remove a bad job by hand:           uv run python scripts/ingest_range_f106.py queue remove <job_id>")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
