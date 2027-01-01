"""F10.7 T009 (revised): deterministic scoring, NO LLM judge (operator request budget).
Atomic-fact recall = fraction of fact content-tokens present in answer (>=70% per fact).
Plus numeric exact match, abstention precision/recall, per arm/category."""
import json, re, sys
sys.path.insert(0, 'scripts')
from pathlib import Path
from f107_eval_common import load_eval
STOP = set("the a an of to in is was were are be been for on as at by from with and or his her its their he she it this that".split())
NUM = re.compile(r"-?\d{1,3}(?:,\d{3})*(?:\.\d+)?|-?\d+(?:\.\d+)?")
def tokens(text): return [w for w in re.findall(r"[a-z0-9]+", (text or "").lower()) if w not in STOP]
def numbers(text):
    out=set()
    for m in NUM.findall(text or ""):
        try: out.add(round(float(m.replace(",","").rstrip(".")),4))
        except ValueError: pass
    return out
items = {it["id"]: it for it in load_eval()["evaluation_set"]}
answers = [json.loads(l) for l in Path("eval/f107-answers-muse.jsonl").read_text().splitlines() if l.strip()]
rows = []
for a in answers:
    it = items[a["id"]]; facts = it.get("atomic_facts", []); atoks = set(tokens(a["answer"]))
    sup = []
    for f in facts:
        ft = tokens(f)
        sup.append(bool(ft) and sum(1 for w in ft if w in atoks) / len(ft) >= 0.7)
    refnums = numbers(it.get("reference_answer", "")); ansnums = numbers(a["answer"])
    rows.append({**{k: a.get(k) for k in ("id","arm","insufficient_evidence","latency_s","error")},
        "category": it.get("category"), "expected_abstention": bool(it.get("expected_abstention")),
        "atomic_fact_recall": round(sum(sup)/len(sup),4) if sup else None,
        "numeric_match": (len(refnums & ansnums)/len(refnums) if refnums else None) if it.get("category")=="exact_fact_numeric" else None})
Path("eval/f107-scored-muse.jsonl").write_text("\n".join(json.dumps(r) for r in rows) + "\n")
def agg(sub, key):
    v=[r[key] for r in sub if r.get(key) is not None]
    return round(sum(v)/len(v),4) if v else None
summary = {}
for arm in ["f107_fp32","f107_uint8"]:
    sub=[r for r in rows if r["arm"]==arm]
    exp=[r for r in sub if r["expected_abstention"]]; unexp=[r for r in sub if not r["expected_abstention"]]
    summary[arm] = {"n": len(sub), "atomic_fact_recall": agg(sub,"atomic_fact_recall"),
        "numeric_match_exact_fact": agg(sub,"numeric_match"),
        "abstention_recall": round(sum(r["insufficient_evidence"] for r in exp)/len(exp),4) if exp else None,
        "abstention_precision": round(sum(r["insufficient_evidence"] for r in sub)/max(1,sum(r["insufficient_evidence"] for r in sub)),4),
        "false_abstain_rate": round(sum(r["insufficient_evidence"] for r in unexp)/len(unexp),4) if unexp else None,
        "mean_latency_s": agg(sub,"latency_s"), "errors": sum(1 for r in sub if r["error"]),
        "per_category_fact_recall": {c: agg([r for r in sub if r["category"]==c],"atomic_fact_recall") for c in sorted({r["category"] for r in sub})}}
Path("eval/f107-scored-muse-summary.json").write_text(json.dumps(summary,indent=2))
print(json.dumps(summary,indent=2))
