"""F10.7 T006: retrieval eval both arms + warm latency. Raw -> eval/f107-retrieval.jsonl + summary json."""
import json, sys, time
sys.path.insert(0, 'src'); sys.path.insert(0, 'scripts')
from pathlib import Path
import numpy as np
from qdrant_client import QdrantClient
from f107_eval_common import load_eval, Uint8Quantizer, recall_at_k, reciprocal_rank, ndcg_at_k
from nse_rag.embeddings import PailEmbedder

CACHE = Path("data/f107_cache")
eval_data = load_eval(); items = eval_data["evaluation_set"]
meta = json.loads((CACHE / "embed_meta.json").read_text()); q = Uint8Quantizer(meta["scale"])
emb = PailEmbedder()
queries = [it["query"] for it in items]
qvecs = emb.embed(queries)
np.save(CACHE / "query_vectors.npy", np.asarray(qvecs, dtype=np.float32))
client = QdrantClient(url='http://127.0.0.1:6333')

def kendall_tau(a, b):
    common = [x for x in a if x in b]
    if len(common) < 3: return None
    pa = {x: i for i, x in enumerate(a)}; pb = {x: i for i, x in enumerate(b)}
    conc = disc = 0
    for i in range(len(common)):
        for j in range(i+1, len(common)):
            sa = pa[common[i]] - pa[common[j]]; sb = pb[common[i]] - pb[common[j]]
            if sa * sb > 0: conc += 1
            elif sa * sb < 0: disc += 1
    return (conc - disc) / (conc + disc) if conc + disc else None

def search(arm, vec, limit=10):
    return client.query_points(arm, query=vec, limit=limit, with_payload=True).points

# warmup + latency (3 repeats, all queries)
lat = {}
for arm, qfn in [("f107_fp32", lambda v: v), ("f107_uint8", q.quantize_query)]:
    ts = []
    for rep in range(3):
        for v in qvecs:
            t0 = time.perf_counter(); search(arm, qfn(v)); ts.append((time.perf_counter()-t0)*1000)
    lat[arm] = {"p50_ms": round(float(np.percentile(ts, 50)), 2), "p95_ms": round(float(np.percentile(ts, 95)), 2), "n": len(ts)}
    print(arm, lat[arm], flush=True)

rows = []
for idx, it in enumerate(items):
    gold = {g["chunk_sha256"] for g in it.get("ground_truth_chunks", [])}
    row = {"id": it["id"], "category": it.get("category"), "requires_multi_hop": it.get("requires_multi_hop", False),
           "expected_abstention": it.get("expected_abstention", False), "gold_shas": sorted(gold), "arms": {}}
    for arm, qfn in [("f107_fp32", lambda v: v), ("f107_uint8", q.quantize_query)]:
        pts = search(arm, qfn(qvecs[idx]))
        shas = [p.payload["sha16"] for p in pts]
        row["arms"][arm] = {
            "sha16_ranking": shas,
            "passages_top5": [{"sha16": p.payload["sha16"], "source_file": p.payload["source_file"],
                               "chunk_index": p.payload["chunk_index"], "text": p.payload["text"], "score": p.score} for p in pts[:5]],
            "recall@1": recall_at_k(shas, gold, 1), "recall@3": recall_at_k(shas, gold, 3),
            "recall@5": recall_at_k(shas, gold, 5), "recall@10": recall_at_k(shas, gold, 10),
            "mrr@10": reciprocal_rank(shas, gold, 10), "ndcg@10": ndcg_at_k(shas, gold, 10),
            "all_gold@10": bool(gold) and set(shas[:10]) >= gold,
        }
    row["kendall_tau_top10"] = kendall_tau(row["arms"]["f107_fp32"]["sha16_ranking"], row["arms"]["f107_uint8"]["sha16_ranking"])
    rows.append(row)

def agg(sub, arm, key):
    vals = [r["arms"][arm][key] for r in sub if r["gold_shas"]]
    return round(sum(vals)/len(vals), 4) if vals else None

summary = {"latency": lat, "arms": {}, "per_category": {}, "multi_hop_all_gold@10": {}}
for arm in summary["arms"].keys() if False else ["f107_fp32", "f107_uint8"]:
    summary["arms"][arm] = {k: agg(rows, arm, k) for k in ["recall@1", "recall@3", "recall@5", "recall@10", "mrr@10", "ndcg@10"]}
    mh = [r for r in rows if r["requires_multi_hop"] and r["gold_shas"]]
    summary["multi_hop_all_gold@10"][arm] = round(sum(r["arms"][arm]["all_gold@10"] for r in mh)/len(mh), 4) if mh else None
taus = [r["kendall_tau_top10"] for r in rows if r["kendall_tau_top10"] is not None]
summary["kendall_tau_top10_mean"] = round(sum(taus)/len(taus), 4) if taus else None
for cat in sorted({r["category"] for r in rows}):
    sub = [r for r in rows if r["category"] == cat]
    summary["per_category"][cat] = {"n": len(sub), "recall@10": {a: agg(sub, a, "recall@10") for a in ["f107_fp32", "f107_uint8"]},
                                    "mrr@10": {a: agg(sub, a, "mrr@10") for a in ["f107_fp32", "f107_uint8"]}}

out = Path("eval/f107-retrieval.jsonl")
with out.open("w") as f:
    for r in rows: f.write(json.dumps(r) + "\n")
Path("eval/f107-retrieval-summary.json").write_text(json.dumps(summary, indent=2))
print(json.dumps(summary, indent=2))
