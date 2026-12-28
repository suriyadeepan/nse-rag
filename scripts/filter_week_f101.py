"""F10.1 weekly three-tier metadata filter. Dry-run by default.

--apply writes decisions to the manifest. On the real manifest it requires
the backup file `manifest.sqlite3.bak-f101-pre-triage` beside it first.
Gemma (PAIL) runs only on GEMMA-bucket rows, fail-closed to REVIEW.
"""

from __future__ import annotations

import argparse
import json
import sqlite3
import time
from collections import Counter
from datetime import date
from pathlib import Path

from nse_rag.manifest import Manifest
from nse_rag.metadata_filter import (
    DROP,
    GEMMA,
    KEEP,
    CompanyIndex,
    decide,
    supersession_pairs,
)
from nse_rag.reg30_classifier import (
    DEFAULT_PAIL_MODEL,
    PailReg30Classifier,
    Reg30Decision,
    build_classifier_input,
    classify_record,
)
from nse_rag.schema import DocumentMetadata, IngestStatus
from nse_rag.triage import TriageConfig, default_config_path
from nse_rag.universe import load_universe

BACKUP_NAME = "manifest.sqlite3.bak-f101-pre-triage"


def eligible_sql(start: str, end: str) -> tuple[str, tuple]:
    query = (
        "SELECT * FROM documents WHERE filing_date >= ? AND filing_date <= ? AND ("
        " (COALESCE(tier,'tier1')='tier1' AND status='queued_download') OR"
        " (tier='tier2' AND status IN ('discovered','needs_review')) OR"
        " (tier='tier3' AND status='discovered')) ORDER BY filing_date, doc_id"
    )
    return (query,
        (start, end),
    )


def bucket_counts(conn, start, end):
    q = "SELECT COALESCE(tier,'tier1'), status, COUNT(*) FROM documents WHERE filing_date>=? AND filing_date<=? GROUP BY 1,2"
    return {(r[0], r[1]): r[2] for r in conn.execute(q, (start, end))}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="F10.1 week metadata filter (dry-run default)")
    ap.add_argument("--manifest", type=Path, default=Path("data/index/manifest.sqlite3"))
    ap.add_argument("--universe", type=Path, default=Path("data/reference/equity_universe.csv"))
    ap.add_argument("--config", type=Path, default=default_config_path())
    ap.add_argument("--start", default="2026-12-21")
    ap.add_argument("--end", default=date.today().isoformat())
    ap.add_argument("--apply", action="store_true", help="write decisions (needs backup for real manifest)")
    ap.add_argument("--skip-gemma", action="store_true")
    ap.add_argument("--limit-gemma", type=int, default=None)
    ap.add_argument("--audit-prefix", type=Path, default=Path("eval/f10.1-week-audit"))
    args = ap.parse_args()

    if args.apply and args.manifest.name == "manifest.sqlite3" and not (args.manifest.parent / BACKUP_NAME).exists():
        print("REFUSED: backup missing:", args.manifest.parent / BACKUP_NAME)
        return 2

    universe = load_universe(args.universe)
    index = CompanyIndex(universe)
    config = TriageConfig.from_file(args.config)
    conn = sqlite3.connect(args.manifest)
    conn.row_factory = sqlite3.Row
    before = bucket_counts(conn, args.start, args.end)
    f001_before = conn.execute("SELECT COUNT(*) FROM documents WHERE status='indexed'").fetchone()[0]
    undated = {(r[0] or "tier1"): r[1] for r in conn.execute(
        "SELECT tier, COUNT(*) FROM documents WHERE filing_date IS NULL GROUP BY 1")}
    sql, params = eligible_sql(args.start, args.end)
    rows = conn.execute(sql, params).fetchall()
    conn.close()
    print(f"eligible rows: {len(rows)}  range: {args.start}..{args.end}  apply={args.apply}")

    with Manifest(args.manifest) as manifest:
        records = []
        for row in rows:
            try:
                records.append(DocumentMetadata.model_validate(dict(row)))
            except Exception:  # noqa: BLE001, S112 - bad row skipped, count reconciles in audit
                continue

        sup = supersession_pairs(records)
        decisions = {}
        for rec in records:
            if rec.doc_id in sup:
                from nse_rag.metadata_filter import FilterDecision
                decisions[rec.doc_id] = FilterDecision(DROP, IngestStatus.SKIPPED_DUP, "superseded_by_final:" + sup[rec.doc_id])
            else:
                decisions[rec.doc_id] = decide(rec, universe, index, config)

        counts = Counter(d.bucket for d in decisions.values())
        reasons = Counter(d.reason.split(":")[0] for d in decisions.values())
        gemma_ids = [r.doc_id for r in records if decisions[r.doc_id].bucket == GEMMA]
        print("deterministic:", dict(counts))
        print("top reasons:", reasons.most_common(15))
        print("gemma queue:", len(gemma_ids), "superseded:", len(sup))

        audit = {
            "range": [args.start, args.end], "apply": args.apply,
            "eligible": len(records), "deterministic": dict(counts),
            "reasons": dict(reasons), "gemma_queue": len(gemma_ids),
            "supersession_pairs": sup, "undated_by_tier": undated,
            "before": {f"{k[0]}|{k[1]}": v for k, v in before.items()},
            "pail_preflight": {}, "gemma": {}, "gemma_stats": {},
        }

        if not args.apply:
            print("DRY-RUN (no writes). Gemma queue saved in audit JSON.")
            _write_audit(args, audit, before, f001_before, manifest, decisions, records)
            return 0

        # --- write deterministic decisions ---
        for rec in records:
            d = decisions[rec.doc_id]
            if d.bucket == GEMMA:
                continue
            if d.isin and d.isin != rec.isin:
                manifest.update_metadata(rec.doc_id, isin=d.isin, symbol=d.symbol or rec.symbol)
            elif d.symbol and d.symbol != rec.symbol:
                manifest.update_metadata(rec.doc_id, symbol=d.symbol)
            manifest.mark_status(rec.doc_id, d.status, filter_reason="f101_" + d.bucket.lower() + ":" + d.reason)
        for draft_id, final_id in sup.items():
            with sqlite3.connect(args.manifest) as c:
                c.execute("UPDATE documents SET supersedes_doc_id=? WHERE doc_id=?", (draft_id, final_id))
                c.commit()

        # --- Gemma on ambiguous only ---
        gemma_counts = Counter()
        if not args.skip_gemma and gemma_ids:
            classifier = PailReg30Classifier()
            try:
                models = classifier.list_models()
                audit["pail_preflight"] = {"model_list_ok": DEFAULT_PAIL_MODEL in models, "model": DEFAULT_PAIL_MODEL}
            except Exception as exc:  # noqa: BLE001 - fail closed: everything stays REVIEW
                audit["pail_preflight"] = {"model_list_ok": False, "error": type(exc).__name__}
                print("PAIL preflight FAILED:", type(exc).__name__, "-> all Gemma rows REVIEW")
                gemma_ids = []
                for rec in records:
                    if decisions[rec.doc_id].bucket == GEMMA:
                        manifest.mark_status(rec.doc_id, IngestStatus.NEEDS_REVIEW, filter_reason="f101_review:pail_unavailable")
                        gemma_counts["review"] += 1
            stats: dict = {}
            done = 0
            for doc_id in gemma_ids:
                if args.limit_gemma is not None and done >= args.limit_gemma:
                    break
                rec = next(r for r in records if r.doc_id == doc_id)
                raw = manifest.raw_meta(doc_id)
                inp = build_classifier_input(rec, raw)
                latest = manifest.latest_classification(doc_id)
                if latest and latest["model"] == classifier.model_name and latest["input_sha256"] == inp.input_sha256:
                    gemma_counts["skipped_already_classified"] += 1
                    continue
                t0 = time.perf_counter()
                outcome = classify_record(rec, raw, classifier)
                elapsed = (time.perf_counter() - t0) * 1000.0
                stats["latency_ms_total"] = stats.get("latency_ms_total", 0.0) + elapsed
                stats["latency_ms_max"] = max(stats.get("latency_ms_max", 0.0), elapsed)
                stats["calls"] = stats.get("calls", 0) + 1
                if outcome.reason.startswith("classifier_unavailable"):
                    stats["errors"] = stats.get("errors", 0) + 1
                manifest.record_classification(
                    doc_id, decision=outcome.decision.value, category=outcome.category.value,
                    materiality=outcome.materiality.value, reason=outcome.reason,
                    confidence=outcome.confidence, model=outcome.model,
                    input_sha256=outcome.input_sha256, evidence_fields=outcome.evidence_fields)
                if outcome.decision is Reg30Decision.KEEP:
                    status, key = IngestStatus.QUEUED_DOWNLOAD, "keep"
                elif outcome.decision is Reg30Decision.DROP:
                    status, key = IngestStatus.SKIPPED_NOISE, "drop"
                else:
                    status, key = IngestStatus.NEEDS_REVIEW, "review"
                reason = f"f101_gemma_{key}:" + outcome.category.value
                if "identity_unresolved" in decisions[doc_id].reason:
                    reason += ":identity_unresolved"
                manifest.mark_status(doc_id, status, filter_reason=reason)
                gemma_counts[key] += 1
                done += 1
                if done % 10 == 0:
                    print(f"gemma progress: {done} done", flush=True)
            audit["gemma"] = dict(gemma_counts)
            audit["gemma_stats"] = stats
            print("gemma:", dict(gemma_counts), stats)

        _write_audit(args, audit, before, f001_before, manifest, decisions, records)
    return 0


def _write_audit(args, audit, before, f001_before, manifest, decisions, records):
    conn = sqlite3.connect(args.manifest)
    after = bucket_counts(conn, audit["range"][0], audit["range"][1])
    f001_after = conn.execute("SELECT COUNT(*) FROM documents WHERE status='indexed'").fetchone()[0]
    avg_chunks = conn.execute("SELECT AVG(chunk_count) FROM documents WHERE chunk_count IS NOT NULL AND chunk_count>0").fetchone()[0]
    conn.close()
    audit["after"] = {f"{k[0]}|{k[1]}": v for k, v in after.items()}
    audit["f001_indexed_before"] = f001_before
    audit["f001_indexed_after"] = f001_after
    candidates = sum(1 for r in records if decisions[r.doc_id].bucket == KEEP)
    audit["deterministic_keep_candidates"] = candidates
    audit["avg_chunks_per_indexed_doc"] = avg_chunks
    audit["projected_chunks_estimate"] = round(candidates * avg_chunks) if avg_chunks else None
    Path(str(args.audit_prefix) + ".json").write_text(json.dumps(audit, indent=2, default=str))
    lines = [
        "# F10.1 Week Audit",
        "",
        f"- Range: {args.start}..{args.end} (end = today at run time)",
        f"- Apply: {args.apply}",
        f"- Eligible rows: {len(records)}",
        f"- Deterministic: {audit['deterministic']}",
        f"- PAIL preflight: {audit['pail_preflight']}",
        f"- Gemma: {audit['gemma']} stats={audit['gemma_stats']}",
        f"- Undated by tier (held out, never guessed): {audit['undated_by_tier']}",
        f"- F001 indexed before/after: {f001_before}/{f001_after}",
        f"- Deterministic KEEP candidates: {candidates}",
        f"- Projected chunks (estimate, avg {avg_chunks}): {audit['projected_chunks_estimate']} vs ~1,000,000 cap",
        f"- Supersession pairs: {audit['supersession_pairs']}",
        "- CARE note: latest-only source, full history is a deferred gap (never claimed complete).",
        "",
        "## Before (tier|status)",
    ]
    lines += [f"- {k}: {v}" for k, v in sorted(audit["before"].items())]
    lines += ["", "## After (tier|status)"]
    lines += [f"- {k}: {v}" for k, v in sorted(audit["after"].items())]
    lines += ["", "## Top filter reasons"]
    lines += [f"- {k}: {v}" for k, v in Counter(d.reason for d in decisions.values()).most_common(25)]
    Path(str(args.audit_prefix) + ".md").write_text("\n".join(lines) + "\n")
    print("audit written:", str(args.audit_prefix) + ".md/.json")


if __name__ == "__main__":
    raise SystemExit(main())
