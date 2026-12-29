"""F10.3 bulk/probe content classification. Resumable, append-only.

Writes per-doc disposition into raw_meta_json["f103"] and one append-only
classifications row per judged doc. Never touches status/filter_reason.
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import sys
import time
from collections import Counter
from datetime import date, datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from nse_rag.content_filter import (  # noqa: E402
    DROP, EXCLUDED_DUP, KEEP, REVIEW, PailContentModel, classify_with_gemma,
    deterministic_rules, estimated_chunks, extract, input_sha,
)

MAP = {"KEEP": KEEP, "DROP": DROP, "REVIEW": REVIEW}


def eligible_ids(conn, baseline_path: Path, start: str, end: str) -> list[str]:
    base = sqlite3.connect(baseline_path)
    ids = [r[0] for r in base.execute(
        "SELECT doc_id FROM documents WHERE status='queued_download' AND filing_date>=? AND filing_date<=?",
        (start, end))]
    base.close()
    return ids


def load_rows(conn, ids):
    rows = []
    for doc_id in ids:
        r = conn.execute("SELECT * FROM documents WHERE doc_id=?", (doc_id,)).fetchone()
        if r is not None:
            rows.append(r)
    return rows


def meta_of(row) -> dict:
    try:
        return json.loads(row["raw_meta_json"] or "{}")
    except Exception:
        return {}


def already_done(row) -> bool:
    return bool(meta_of(row).get("f103", {}).get("disposition"))


def record(conn, row, disposition, reason, *, model, sha, confidence, evidence, extra):
    meta = meta_of(row)
    entry = {"disposition": disposition, "reason": reason, "model": model,
             "recorded_at": datetime.now(timezone.utc).isoformat(), **extra}
    meta["f103"] = entry
    conn.execute("UPDATE documents SET raw_meta_json=?, updated_at=? WHERE doc_id=?",
                 (json.dumps(meta), entry["recorded_at"], row["doc_id"]))
    conn.execute(
        "INSERT INTO classifications (doc_id, decision, category, materiality, reason, confidence, model, input_sha256, evidence_fields, created_at)"
        " VALUES (?,?,?,?,?,?,?,?,?,?)",
        (row["doc_id"], disposition, "content_filter", None, str(reason)[:500], confidence,
         model, sha, json.dumps(evidence)[:500], entry["recorded_at"]))


def process_row(conn, row, model, keep_lane_enabled: bool) -> str:
    meta = meta_of(row)
    if row["status"] == "skipped_dup":
        record(conn, row, EXCLUDED_DUP, (row["filter_reason"] or "dup"), model="deterministic",
               sha="dup", confidence=None, evidence={"dup_of": (row["filter_reason"] or "").removeprefix("dup_of:")}, extra={})
        return EXCLUDED_DUP
    kind = "html" if (row["local_path"] or "").endswith(".html") else "pdf"
    path = Path(row["local_path"] or "")
    ext = extract(path, kind) if path.exists() else None
    if ext is None:
        record(conn, row, REVIEW, "file_missing", model="deterministic", sha="missing",
               confidence=None, evidence={}, extra={"kind": kind, "words": 0})
        return REVIEW
    rule = deterministic_rules(tier=row["tier"], doc_type=row["doc_type"], title=row["title"],
                               company_name=row["company_name"], source_url=row["source_url"],
                               kind=kind, ext=ext, keep_lane_enabled=keep_lane_enabled)
    base_extra = {"kind": kind, "words": ext.words, "pages": ext.pages,
                  "est_chunks": estimated_chunks(ext.words), "rule_lane": rule.lane, "rule_reason": rule.reason}
    sha = input_sha(ext.text, row["title"])
    if rule.lane == "keep_lane":
        record(conn, row, KEEP, rule.reason, model="deterministic", sha=sha, confidence=None,
               evidence=rule.checks, extra={**base_extra, "rule_checks": rule.checks})
        return KEEP
    if rule.lane == "drop":
        record(conn, row, DROP, rule.reason, model="deterministic", sha=sha, confidence=None,
               evidence=rule.checks, extra=base_extra)
        return DROP
    if rule.lane == "review":
        record(conn, row, REVIEW, rule.reason, model="deterministic", sha=sha, confidence=None,
               evidence=rule.checks, extra=base_extra)
        return REVIEW
    out = classify_with_gemma(model, tier=row["tier"], doc_type=row["doc_type"], title=row["title"],
                              company_name=row["company_name"], source_url=row["source_url"],
                              kind=kind, text=ext.text, model_name=getattr(model, "model_name", "gemma-4-e4b-it-ud-q4_k_xl"))
    disp = out.decision  # already content_* disposition
    confs = [w["confidence"] for w in out.windows if w["confidence"] is not None]
    record(conn, row, disp, out.reason, model=out.model, sha=sha,
           confidence=(sum(confs) / len(confs) if confs else None),
           evidence={"windows": [w["decision"] for w in out.windows]},
           extra={**base_extra, "gemma_latency_s": out.latency_s, "gemma_error": out.error,
                  "gemma_windows": out.windows})
    return disp


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="F10.3 content filter")
    p.add_argument("--manifest", type=Path, default=Path("data/index/manifest.sqlite3"))
    p.add_argument("--baseline", type=Path, default=Path("data/index/manifest.sqlite3.bak-f102-pre-download"))
    p.add_argument("--start", default="2026-12-21")
    p.add_argument("--end", default=date.today().isoformat())
    p.add_argument("--doc-ids", default="")
    p.add_argument("--limit", type=int, default=0)
    p.add_argument("--probe", type=int, default=0, help="per-group sample size (use on a manifest COPY)")
    p.add_argument("--keep-lane", choices=["on", "off"], default="on")
    p.add_argument("--delay-s", type=float, default=0.0)
    args = p.parse_args(argv)

    conn = sqlite3.connect(args.manifest)
    conn.row_factory = sqlite3.Row
    if args.doc_ids:
        ids = [d for d in args.doc_ids.split(",") if d]
    else:
        ids = eligible_ids(conn, args.baseline, args.start, args.end)
    rows = load_rows(conn, ids)
    rows = [r for r in rows if not already_done(r)]
    if args.probe:
        seen: Counter = Counter()
        picked = []
        for r in rows:
            kind = "html" if (r["local_path"] or "").endswith(".html") else "pdf"
            key = f"{r['tier'] or 'tier1'}|{r['doc_type']}|{kind}|{(urlparse(r['source_url'] or '').hostname or '')}"
            if seen[key] < args.probe:
                seen[key] += 1
                picked.append(r)
        rows = picked
    if args.limit:
        rows = rows[:args.limit]
    print(f"to_process={len(rows)} keep_lane={args.keep_lane}", flush=True)
    model = PailContentModel()
    counts: Counter = Counter()
    t0 = time.monotonic()
    for i, row in enumerate(rows, 1):
        try:
            disp = process_row(conn, row, model, keep_lane_enabled=(args.keep_lane == "on"))
        except Exception as exc:  # never lose the row
            disp = REVIEW
            print(f"ERROR {row['doc_id']}: {type(exc).__name__}: {exc}", flush=True)
            try:
                record(conn, row, REVIEW, f"processor_error:{type(exc).__name__}", model="deterministic",
                       sha="error", confidence=None, evidence={}, extra={})
            except Exception:
                pass
        counts[disp] += 1
        conn.commit()
        if i % 10 == 0 or i == len(rows):
            print(f"{i}/{len(rows)} {dict(counts)} elapsed={time.monotonic()-t0:.0f}s", flush=True)
        if args.delay_s:
            time.sleep(args.delay_s)
    conn.close()
    print("DONE", dict(counts))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
