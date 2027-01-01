"""F10.7 T009: judge both answer phases with fixed muse-ember-1.1. Resumable JSONL eval/f107-judged.jsonl."""
import json, re, sys
sys.path.insert(0, 'src'); sys.path.insert(0, 'scripts')
from pathlib import Path
from f107_eval_common import load_eval
from nse_rag.answer import _default_llm

items = {it["id"]: it for it in load_eval()["evaluation_set"]}
retrieval = {json.loads(l)["id"]: json.loads(l) for l in Path("eval/f107-retrieval.jsonl").read_text().splitlines() if l.strip()}
judge = _default_llm()
NUM = re.compile(r"-?\d{1,3}(?:,\d{3})*(?:\.\d+)?|-?\d+(?:\.\d+)?")

def numbers(text):
    out = set()
    for m in NUM.findall(text or ""):
        v = m.replace(",", "").rstrip(".")
        try: out.add(round(float(v), 4))
        except ValueError: pass
    return out

def parse_json(text):
    m = re.search(r"\{.*\}", text, re.S)
    return json.loads(m.group(0)) if m else {}

out_path = Path("eval/f107-judged.jsonl"); out_path.touch(exist_ok=True)
done = {(json.loads(l)["phase"], json.loads(l)["id"], json.loads(l)["arm"]) for l in out_path.read_text().splitlines() if l.strip()}
print("already", len(done), flush=True)
with out_path.open("a") as f:
    for phase in ["granite", "muse"]:
        for line in Path(f"eval/f107-answers-{phase}.jsonl").read_text().splitlines():
            if not line.strip(): continue
            a = json.loads(line); key = (phase, a["id"], a["arm"])
            if key in done: continue
            it = items[a["id"]]; facts = it.get("atomic_facts", [])
            passages = retrieval[a["id"]]["arms"][a["arm"]]["passages_top5"]
            ev = "\n\n".join(f"[S{i+1}] {p['text'][:1200]}" for i, p in enumerate(passages))
            prompt = f"""You are a strict evaluator. Judge the answer against the reference and evidence only.
Return ONLY JSON: {{"atomic_facts_supported":[true/false per fact, same order],"correctness":"Supported|Partial|Unsupported","faithfulness":"Supported|Partial|Unsupported"}}
- atomic_facts_supported: true only if the answer clearly states that fact.
- correctness: overall answer correctness vs the reference answer. If the answer abstains (insufficient evidence), correctness is "Unsupported" unless abstention is correct.
- faithfulness: every factual claim in the answer is supported by the cited evidence passages.

Question: {it['query']}
Reference answer: {it.get('reference_answer','')}
Atomic facts: {json.dumps(facts)}
Evidence:
{ev}
Answer: {a['answer'] or '(abstained / empty)'}"""
            judged = {}
            try:
                judged = parse_json(judge.complete(prompt).text)
            except Exception as e:
                judged = {"error": type(e).__name__}
            sup = judged.get("atomic_facts_supported") or []
            rec = {"phase": phase, "id": a["id"], "arm": a["arm"], "category": it.get("category"),
                   "expected_abstention": bool(it.get("expected_abstention")),
                   "insufficient_evidence": a["insufficient_evidence"],
                   "atomic_fact_recall": (sum(1 for x in sup if x is True) / len(facts)) if facts else None,
                   "correctness": judged.get("correctness"), "faithfulness": judged.get("faithfulness"),
                   "judge_error": judged.get("error"),
                   "numeric_present_in_answer": sorted(numbers(it.get("reference_answer", "")) & numbers(a["answer"])) if it.get("category") == "exact_fact_numeric" else None,
                   "numeric_in_reference": sorted(numbers(it.get("reference_answer", ""))) if it.get("category") == "exact_fact_numeric" else None}
            f.write(json.dumps(rec) + "\n"); f.flush()
            print(phase, a["id"], a["arm"], rec["atomic_fact_recall"], rec["correctness"], flush=True)
print("DONE")
