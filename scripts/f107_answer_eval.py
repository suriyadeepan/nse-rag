"""F10.7 T007/T008: answer eval. Usage: uv run python scripts/f107_answer_eval.py granite|muse
Resumable JSONL eval/f107-answers-{phase}.jsonl keyed by (id, arm). Top-5 passages per arm."""
import argparse, json, sys, time
sys.path.insert(0, 'src'); sys.path.insert(0, 'scripts')
from pathlib import Path
from f107_eval_common import load_eval
from nse_rag.answer import answer_from_passages, _default_llm, _CompletionText
from llama_index.core.schema import NodeWithScore, TextNode

ap = argparse.ArgumentParser(); ap.add_argument("phase", choices=["granite", "muse"]); args = ap.parse_args()
items = {it["id"]: it for it in load_eval()["evaluation_set"]}
rows = [json.loads(l) for l in Path("eval/f107-retrieval.jsonl").read_text().splitlines() if l.strip()]

if args.phase == "muse":
    llm = _default_llm()
else:
    from nse_rag.reg30_classifier import PailReg30Classifier
    client = PailReg30Classifier(model="granite-4.1-8b-ud-q4_k_xl", timeout=900, max_tokens=1024)
    class GraniteLLM:
        def complete(self, prompt):
            txt = client.call_tool("llm_infer", {"model": "granite-4.1-8b-ud-q4_k_xl",
                "system": "Answer only from the given evidence. Follow the user instructions exactly.",
                "prompt": str(prompt), "temperature": 0.0, "max_tokens": 1024, "thinking": "off"})
            return _CompletionText(txt)
    llm = GraniteLLM()

out_path = Path(f"eval/f107-answers-{args.phase}.jsonl"); out_path.touch(exist_ok=True)
done = set()
for l in out_path.read_text().splitlines():
    if l.strip():
        r = json.loads(l); done.add((r["id"], r["arm"]))
print(f"phase={args.phase} already_done={len(done)}", flush=True)
with out_path.open("a") as f:
    for row in rows:
        for arm in ["f107_fp32", "f107_uint8"]:
            if (row["id"], arm) in done: continue
            passages = row["arms"][arm]["passages_top5"]
            nodes = [NodeWithScore(node=TextNode(text=p["text"], metadata={
                "circular_id": p["source_file"], "page_number": int(p["chunk_index"]) + 1}),
                score=float(p["score"] or 0)) for p in passages]
            t0 = time.time(); err = None
            try:
                ans = answer_from_passages(items[row["id"]]["query"], nodes, llm=llm)
                rec = {"answer": ans.answer, "insufficient_evidence": ans.insufficient_evidence,
                       "cited": [s.source_id for s in ans.references]}
            except Exception as e:
                err = f"{type(e).__name__}"; rec = {"answer": "", "insufficient_evidence": True, "cited": []}
            rec.update({"id": row["id"], "arm": arm, "phase": args.phase, "latency_s": round(time.time()-t0, 2), "error": err})
            f.write(json.dumps(rec) + "\n"); f.flush()
            print(rec["id"], arm, f'{rec["latency_s"]}s', "abstain" if rec["insufficient_evidence"] else "answered", err or "", flush=True)
print("DONE", args.phase)
