"""F09.4 T007: evaluate Reg 30 classifier(s) on the labelled sample.

Mock-free live path calls PAIL (A016.3); ``--stub`` mode is deterministic
for tests. Metrics are agreement with AGENT labels (A016.2 override of the
spec's human-labelled set) - the report always carries that caveat.
Latency is client wall-clock per record; memory is client peak RSS plus
the server-side approx VRAM from ``model_list`` when available.
"""

from __future__ import annotations

import argparse
import json
import resource
import statistics
import sys
import time
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from nse_rag.reg30_classifier import (
    DEFAULT_CONFIDENCE_THRESHOLD,
    PailReg30Classifier,
    Reg30Classifier,
    classify_record,
)
from nse_rag.schema import DocType, DocumentMetadata, SourceSystem

CAVEAT = (
    "Labels are agent-authored blind to classifier output (A016.2 "
    "operator override), NOT independent human gold. Metrics are "
    "agreement with agent labels."
)


def row_to_record(row: dict) -> tuple[DocumentMetadata, dict]:
    rec = DocumentMetadata(
        doc_id=row["doc_id"],
        doc_type=DocType.REG30_EVENT,
        source_system=SourceSystem.NSE,
        title=row["title"],
        category=row.get("category"),
        symbol=row.get("symbol"),
        company_name=row.get("company_name"),
        filing_date=row.get("filing_date"),
    )
    raw = {
        "desc": row.get("description"),
        "attchmntText": row.get("announcement_text"),
        "voiceSummary": row.get("voice_summary"),
        "sm_name": row.get("company_name"),
        "symbol": row.get("symbol"),
    }
    return rec, raw


def evaluate(
    rows: list[dict],
    classifier: Reg30Classifier,
    *,
    confidence_threshold: float = DEFAULT_CONFIDENCE_THRESHOLD,
    results_path: Path | None = None,
) -> dict:
    # Streaming per-row writes: a killed run must not lose all results
    # held in memory (2026-12-28 granite bug, docs/016-reg30-granite-eval-bug.md).
    results, latencies = [], []
    sink = results_path.open("a", encoding="utf-8") if results_path else None
    try:
        for row in rows:
            rec, raw = row_to_record(row)
            start = time.perf_counter()
            outcome = classify_record(
                rec, raw, classifier, confidence_threshold=confidence_threshold
            )
            latencies.append(time.perf_counter() - start)
            record = {
                "doc_id": row["doc_id"],
                "label": row["label"],
                "predicted": outcome.decision.value,
                "category": outcome.category.value,
                "confidence": outcome.confidence,
                "reason": outcome.reason,
                "latency_s": round(latencies[-1], 3),
            }
            results.append(record)
            if sink is not None:
                sink.write(
                    json.dumps(
                        {"model": classifier.model_name, **record}, ensure_ascii=False
                    )
                    + "\n"
                )
                sink.flush()
    finally:
        if sink is not None:
            sink.close()
    metrics = compute_metrics(results)
    metrics["model"] = classifier.model_name
    metrics["n"] = len(results)
    metrics["latency_s"] = {
        "median": round(statistics.median(latencies), 3) if latencies else None,
        "p95": round(sorted(latencies)[int(0.95 * (len(latencies) - 1))], 3)
        if latencies
        else None,
        "total": round(sum(latencies), 1),
    }
    rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    metrics["client_peak_rss_mb"] = round(
        rss / (1024 * 1024) if sys.platform == "darwin" else rss / 1024, 1
    )
    metrics["label_caveat"] = CAVEAT
    return {"metrics": metrics, "results": results}


def compute_metrics(results: list[dict]) -> dict:
    confusion = Counter((r["label"], r["predicted"]) for r in results)
    tp = confusion[("KEEP", "KEEP")]
    fp = sum(
        v for (lab, pred), v in confusion.items() if pred == "KEEP" and lab != "KEEP"
    )
    fn_drop = confusion[("KEEP", "DROP")]  # dangerous: material silently dropped
    fn_review = confusion[("KEEP", "REVIEW")]  # safe: parked for operator
    fn = fn_drop + fn_review
    drop_total = sum(v for (lab, _p), v in confusion.items() if lab == "DROP")
    drop_correct = confusion[("DROP", "DROP")]
    n = len(results) or 1
    return {
        "confusion": {
            f"{lab}->{pred}": v for (lab, pred), v in sorted(confusion.items())
        },
        "keep_precision": round(tp / (tp + fp), 4) if (tp + fp) else None,
        "keep_recall": round(tp / (tp + fn), 4) if (tp + fn) else None,
        "keep_false_negative_rate": round(fn / (tp + fn), 4) if (tp + fn) else None,
        "keep_dropped_rate": round(fn_drop / (tp + fn), 4) if (tp + fn) else None,
        "keep_review_rate": round(fn_review / (tp + fn), 4) if (tp + fn) else None,
        "drop_accuracy": round(drop_correct / drop_total, 4) if drop_total else None,
        "review_rate": round(sum(r["predicted"] == "REVIEW" for r in results) / n, 4),
    }


def model_vram_hint(models: list[str]) -> dict:
    try:
        listing = json.loads(PailReg30Classifier(retry_sleep_s=0).list_models())
        by_id = {m["id"]: m for m in listing.get("llama_swap_models", [])}
        return {
            name: {
                "approx_vram_gb": by_id[name].get("approx_vram_gb"),
                "fits_vram": by_id[name].get("fits_vram"),
            }
            for name in models
            if name in by_id
        }
    except Exception:  # noqa: BLE001 - hint only; eval proceeds without it
        return {}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="evaluate_reg30_classifier")
    parser.add_argument(
        "--sample", type=Path, default=Path("data/eval/reg30_sample.jsonl")
    )
    parser.add_argument(
        "--models",
        default="gemma-4-e4b-it-ud-q4_k_xl",
        help="comma-separated PAIL model ids",
    )
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--out", type=Path, default=Path("data/eval/reg30_report.json"))
    parser.add_argument("--results-out", type=Path, default=None)
    args = parser.parse_args(argv)
    rows = [
        json.loads(line)
        for line in args.sample.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    rows = [r for r in rows if r.get("label")]
    if args.limit:
        rows = rows[: args.limit]
    model_names = [m.strip() for m in args.models.split(",") if m.strip()]
    report = {"caveat": CAVEAT, "vram_hint": model_vram_hint(model_names), "models": {}}
    all_results = {}
    for name in model_names:
        print("evaluating", name, "on", len(rows), "rows", flush=True)
        classifier = PailReg30Classifier(model=name)
        outcome = evaluate(rows, classifier, results_path=args.results_out)
        report["models"][name] = outcome["metrics"]
        all_results[name] = outcome["results"]
        print(json.dumps(outcome["metrics"], indent=1), flush=True)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, indent=1), encoding="utf-8")
    if args.results_out:
        with args.results_out.open("w", encoding="utf-8") as fh:
            for name, res in all_results.items():
                for row in res:
                    fh.write(
                        json.dumps({"model": name, **row}, ensure_ascii=False) + "\n"
                    )
    print("wrote", args.out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
