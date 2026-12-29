"""F10.3 content audit -> eval/f10.3-content-audit.md/.json"""
from __future__ import annotations

import argparse
import json
import sqlite3
import statistics
from collections import Counter, defaultdict
from datetime import date
from pathlib import Path
from urllib.parse import urlparse


def main(argv=None) -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--manifest", type=Path, default=Path("data/index/manifest.sqlite3"))
    p.add_argument("--baseline", type=Path, default=Path("data/index/manifest.sqlite3.bak-f102-pre-download"))
    p.add_argument("--start", default="2026-12-21")
    p.add_argument("--end", default=date.today().isoformat())
    p.add_argument("--out-dir", type=Path, default=Path("eval"))
    args = p.parse_args(argv)
    conn = sqlite3.connect(args.manifest)
    conn.row_factory = sqlite3.Row
    base = sqlite3.connect(args.baseline)
    ids = [r[0] for r in base.execute(
        "SELECT doc_id FROM documents WHERE status='queued_download' AND filing_date>=? AND filing_date<=?",
        (args.start, args.end))]
    base.close()
    groups: dict = defaultdict(Counter)
    words_by: dict = defaultdict(list)
    reviews, latencies, errors = [], [], 0
    chunk_est = 0
    for doc_id in ids:
        r = conn.execute("SELECT * FROM documents WHERE doc_id=?", (doc_id,)).fetchone()
        if r is None:
            continue
        meta = json.loads(r["raw_meta_json"] or "{}")
        f = meta.get("f103", {})
        kind = f.get("kind") or ("html" if (r["local_path"] or "").endswith(".html") else "pdf")
        host = (urlparse(r["source_url"] or "").hostname or "")
        key = f"{r['tier'] or 'tier1'}|{r['doc_type']}|{kind}|{host}"
        groups[key]["eligible"] += 1
        disp = f.get("disposition") or "UNJUDGED"
        groups[key][disp] += 1
        if f.get("words") is not None:
            words_by[key].append(f["words"])
        if f.get("gemma_latency_s") is not None:
            latencies.append(f["gemma_latency_s"])
        if f.get("gemma_error"):
            errors += 1
        if disp == "content_keep":
            chunk_est += f.get("est_chunks", 0) or 0
        if disp == "content_review":
            reviews.append({"doc_id": doc_id, "group": key, "reason": f.get("reason"), "words": f.get("words")})
        if disp == "content_drop":
            groups[key][f"drop:{f.get('rule_reason') or f.get('reason') }"] += 1
    f001 = conn.execute("SELECT COUNT(*) FROM documents WHERE status='indexed'").fetchone()[0]
    review293 = conn.execute(
        "SELECT COUNT(*) FROM documents WHERE status='needs_review' AND filing_date>=? AND filing_date<=?",
        (args.start, args.end)).fetchone()[0]
    audit = {"start": args.start, "end": args.end, "eligible": len(ids), "f001_indexed": f001,
             "f101_review_in_window": review293, "est_chunks_keep": chunk_est,
             "gemma_calls_docs_with_latency": len(latencies),
             "gemma_latency_mean_s": (round(statistics.mean(latencies), 2) if latencies else None),
             "gemma_error_docs": errors,
             "groups": {k: dict(v) for k, v in sorted(groups.items())},
             "words": {k: {"n": len(v), "min": min(v), "median": statistics.median(v)} for k, v in sorted(words_by.items())},
             "reviews": reviews}
    out = args.out_dir
    out.mkdir(parents=True, exist_ok=True)
    (out / "f10.3-content-audit.json").write_text(json.dumps(audit, indent=1))
    lines = ["# F10.3 Content Audit", "",
             f"- Window: {args.start}..{args.end}", f"- Eligible: {len(ids)}",
             f"- F001 indexed (must be 7548): {f001}", f"- F10.1 REVIEW in window (untouched): {review293}",
             f"- Estimated chunks (KEEP only): {chunk_est}",
             f"- Gemma docs with latency: {len(latencies)}, mean {audit['gemma_latency_mean_s']}s, error docs: {errors}", "",
             "| Group (tier\\|type\\|kind\\|host) | Eligible | keep | drop | review | dup | unjudged | words median |",
             "|---|---|---|---|---|---|---|---|"]
    for k in sorted(groups):
        g = groups[k]
        med = audit["words"].get(k, {}).get("median", "")
        lines.append(f"| {k} | {g['eligible']} | {g.get('content_keep',0)} | {g.get('content_drop',0)} | {g.get('content_review',0)} | {g.get('excluded_dup',0)} | {g.get('UNJUDGED',0)} | {med} |")
    lines += ["", "## Drop reasons", ""]
    for k in sorted(groups):
        for kk, vv in sorted(groups[k].items()):
            if kk.startswith("drop:"):
                lines.append(f"- {k} :: {kk}: {vv}")
    lines += ["", f"## REVIEW rows ({len(reviews)})", ""]
    for rv in reviews:
        lines.append(f"- {rv['doc_id']} [{rv['group']}] words={rv['words']} :: {rv['reason']}")
    (out / "f10.3-content-audit.md").write_text("\n".join(lines).rstrip() + "\n")
    print(f"eligible={len(ids)} f001={f001} reviews={len(reviews)} -> eval/f10.3-content-audit.md")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
