"""Gate B system benchmark: Qdrant+current embedding model vs F002 baselines.

Reuses evaluate_rag query loading/metrics/Cohere pacing. Settings follow
F09.2 A004 (candidate_top_k=30, top_k=5). Also records per-mode latency
p50 (Gate B requires hybrid p50 <= 0.521s) and writes eval/f09.2-parity-report.md.
Inventory guard: Qdrant points must equal the migrated corpus count
reported by the migration (default expectation 36,853).
"""

from __future__ import annotations

import argparse
import json
import statistics
import time
from pathlib import Path

import evaluate_rag
from nse_rag.index_store import open_qdrant_indexes
from nse_rag.retrieval import RetrievalMode, RetrievalSettings, retrieve

BASELINES = {
    "dense": {"recall_at_5": 0.4375, "mrr": 0.4063},
    "hybrid": {"recall_at_5": 0.7083, "mrr": 0.5708},
    "hybrid-rerank": {"recall_at_5": 0.7292, "mrr": 0.7153},
}
HYBRID_P50_LIMIT_S = 0.521
EXPECTED_POINTS = 36853


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--eval-file", type=Path, default=evaluate_rag.EVAL_FILE)
    parser.add_argument("--output", type=Path, default=Path("eval/f09.2-parity-report.md"))
    parser.add_argument("--expected-points", type=int, default=EXPECTED_POINTS)
    parser.add_argument("--skip-empty-check", action="store_true", help="for subset/smoke runs only")
    args = parser.parse_args()

    evaluate_rag.SETTINGS = RetrievalSettings(candidate_top_k=30, top_k=5)
    indexes = open_qdrant_indexes()
    points = indexes.store.count(indexes.collection)
    if not args.skip_empty_check and points != args.expected_points:
        raise SystemExit(f"inventory guard failed: qdrant points={points} != expected {args.expected_points}; refusing benchmark")

    latencies: dict[str, list[float]] = {m.value: [] for m in RetrievalMode}

    def timed_retrieve(query, idx, *, mode, settings):
        t0 = time.monotonic()
        result = retrieve(query, idx, mode=mode, settings=settings)
        latencies[RetrievalMode(mode).value].append(time.monotonic() - t0)
        return result

    queries = evaluate_rag.load_queries(args.eval_file)
    results = evaluate_rag.evaluate_queries(queries, indexes, retrieve_fn=timed_retrieve)
    p50 = {m: round(statistics.median(v), 4) if v else None for m, v in latencies.items()}

    lines = [
        "# F09.2 Gate B Parity Report",
        "",
        f"- Points in Qdrant: {points}",
        f"- Queries: {results['query_count']} (eval file: `{args.eval_file}`)",
        "- System under test: Qdrant + embedding server model (see journal for which model was live), k=30/top_k=5",
        "",
        "| Mode | Recall@5 | Baseline | MRR | Baseline | p50s | Verdict |",
        "|---|---:|---:|---:|---:|---:|---|",
    ]
    all_pass = True
    for mode, base in BASELINES.items():
        got = results["metrics"][mode]
        recall = got.get("recall_at_5", got.get("recall@5"))
        mrr = got.get("mrr")
        ok = recall >= base["recall_at_5"] and mrr >= base["mrr"]
        if mode == "hybrid" and p50[mode] is not None and p50[mode] > HYBRID_P50_LIMIT_S:
            ok = False
        all_pass = all_pass and bool(ok)
        lines.append(f"| {mode} | {recall} | {base['recall_at_5']} | {mrr} | {base['mrr']} | {p50[mode]} | {'PASS' if ok else 'FAIL'} |")
    lines += ["", f"**Gate B overall: {'PASS' if all_pass else 'FAIL'}**", ""]
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text("\n".join(lines) + "\n", encoding="utf-8")
    raw_out = args.output.with_suffix(".json")
    raw_out.write_text(json.dumps({"results": results, "p50_s": p50, "points": points}, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print("\n".join(lines))
    print(f"raw: {raw_out}")
    return 0 if all_pass else 1


if __name__ == "__main__":
    raise SystemExit(main())
