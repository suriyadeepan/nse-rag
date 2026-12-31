"""Retry PENDING embed_failed manual-queue jobs when PAIL is up.

Probes PAIL first (fail fast with a clear message if down). Then runs the
normal chunk/embed stage over the filing-date span of the queued docs
(resumable: already-indexed docs skip). Jobs whose doc is indexed after
the run are completed; the rest stay pending for the next attempt.
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, "src")

from nse_rag.manual_queue import ManualQueue  # noqa: E402


def pending_embed_jobs(queue: ManualQueue) -> list[dict]:
    return [j for j in queue.list() if j["status"] == "PENDING" and j["category"] == "embed_failed"]


def job_span(jobs: list[dict]) -> tuple[str, str] | None:
    dates = sorted(j["filing_date"] for j in jobs if j.get("filing_date"))
    return (dates[0], dates[-1]) if dates else None


def indexed_now(manifest_path: Path, doc_id: str) -> bool:
    con = sqlite3.connect(f"file:{manifest_path}?mode=ro", uri=True)
    row = con.execute("SELECT status, raw_meta_json FROM documents WHERE doc_id=?", (doc_id,)).fetchone()
    con.close()
    if not row:
        return False
    raw = json.loads(row[1] or "{}")
    return row[0] == "indexed" or ((raw.get("f104") or {}).get("disposition") == "indexed")


def pail_up() -> bool:
    try:
        from nse_rag.embeddings import PailEmbedder, verify_embedder_space
        verify_embedder_space(PailEmbedder(), expected_model="qwen3-embedding-8b-q4_k_m", expected_dim=768)
        return True
    except Exception:
        return False


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Retry embed_failed queue jobs (PAIL must be up)")
    ap.add_argument("--manifest", type=Path, default=Path("data/index/manifest.sqlite3"))
    ap.add_argument("--ledger-out", default="eval/f106-embed-retry-ledger.json")
    ap.add_argument("--dry-run", action="store_true", help="probe PAIL + show span, embed nothing")
    args = ap.parse_args(argv)

    with ManualQueue(args.manifest) as queue:
        jobs = pending_embed_jobs(queue)
    if not jobs:
        print("no embed_failed jobs pending. RECOVERED=0")
        return 0
    span = job_span(jobs)
    if span is None:
        print("embed jobs have no filing dates; cannot scope chunk/embed stage. RECOVERED=0")
        return 2
    if not pail_up():
        print(f"PAIL is DOWN (embed probe failed). {len(jobs)} embed job(s) left pending; "
              "start PAIL, then re-run this script.", file=sys.stderr)
        return 2
    print(f"PAIL up. embed_failed jobs={len(jobs)} span={span[0]}..{span[1]}", flush=True)
    if args.dry_run:
        print("dry-run: would run chunk/embed over the span. RECOVERED=0")
        return 0
    rc = subprocess.run([sys.executable, "scripts/chunk_embed_f104.py", "--manifest", str(args.manifest),
                         "--start", span[0], "--end", span[1], "--ledger-out", args.ledger_out],
                        check=False).returncode
    recovered = 0
    with ManualQueue(args.manifest) as queue:
        for job in pending_embed_jobs(queue):
            if indexed_now(args.manifest, job["doc_id"]):
                queue.complete(job["job_id"])
                recovered += 1
                print(f"{job['doc_id']}: indexed (job completed)", flush=True)
    print(f"RECOVERED={recovered} chunk_embed_rc={rc}")
    return 0 if rc == 0 else rc


if __name__ == "__main__":
    raise SystemExit(main())
