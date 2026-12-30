"""F10.6 Script 3 helper: make 5 demo questions from a date range's NEW docs.

Picks indexed documents in the range (varied kinds: CRISIL title chunks,
exchange filings, results), turns each into a plain question, then TESTS
the question against the live cloud /api/query. Only questions with real
references survive, so every printed question is known-answerable.
Prints the 5 questions + where each answer should come from, and writes
eval/f106-demo-questions.md. Usage is via scripts/f106_3_demo.sh.
"""
from __future__ import annotations

import argparse
import json
import os
import sqlite3
import urllib.request
from pathlib import Path

MANIFEST = Path("data/index/manifest.sqlite3")


def candidates(start: str, end: str) -> list[dict]:
    con = sqlite3.connect(f"file:{MANIFEST}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    rows = [dict(r) for r in con.execute(
        "SELECT doc_id, title, company_name, filing_date, source_url, "
        "source_system, raw_meta_json FROM documents "
        "WHERE filing_date>=? AND filing_date<=?", (start, end))]
    con.close()
    out = []
    for row in rows:
        raw = json.loads(row.get("raw_meta_json") or "{}")
        f104 = raw.get("f104") or {}
        f106 = raw.get("f106") or {}
        kind = f106.get("kind") or ("doc" if f104.get("disposition") == "indexed" else None)
        if kind:
            row["kind"] = kind
            out.append(row)
    # Varied first: CRISIL titles, then one per source, then the rest.
    crisil = [r for r in out if r["kind"] == "crisil_title"]
    rest = [r for r in out if r["kind"] != "crisil_title"]
    seen_src, varied = set(), []
    for row in crisil[:1] + rest:
        src = row.get("source_system") or "?"
        if src not in seen_src:
            varied.append(row)
            seen_src.add(src)
    tail = [r for r in crisil[1:] + rest if r not in varied]
    return varied + tail


def make_question(row: dict) -> str:
    company = (row.get("company_name") or "this company").strip()
    date = row.get("filing_date") or "that week"
    if row.get("kind") == "crisil_title":
        return "What rating action did " + company + " get from Crisil around " + date + "?"
    title = (row.get("title") or "").strip()
    topic = title.split(":", 1)[-1].strip()
    words = topic.split()
    short = " ".join(words[:7])
    if short and company.lower() not in short.lower():
        return "What does the " + date + " filing by " + company + " about " + short + " say?"
    return "What did " + company + " file on " + date + ", and what are the key points?"


def ask(base_url: str, token: str, question: str) -> dict:
    body = json.dumps({"question": question}).encode()
    req = urllib.request.Request(
        base_url.rstrip("/") + "/api/query", data=body, method="POST",
        headers={"Authorization": "Bearer " + token, "Content-Type": "application/json",
                 "User-Agent": "curl/8.7.1"})
    with urllib.request.urlopen(req, timeout=60) as resp:
        return json.loads(resp.read().decode())


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--start", required=True)
    ap.add_argument("--end", required=True)
    ap.add_argument("--aws-url", default="https://15.207.74.20")
    args = ap.parse_args()
    token = os.environ.get("F106_API_TOKEN", "")
    if not token:
        print("F106_API_TOKEN not set; run script 1 (spin-up) first.")
        return 1
    picked = []
    tried = 0
    for row in candidates(args.start, args.end):
        if len(picked) >= 5 or tried >= 25:
            break
        tried += 1
        question = make_question(row)
        try:
            answer = ask(args.aws_url, token, question)
        except Exception as exc:
            print("skip (query failed):", type(exc).__name__)
            continue
        if answer.get("references") and not answer.get("insufficient_evidence"):
            picked.append((question, row, len(answer["references"])))
            print("OK  ", question)
        else:
            print("weak (no usable answer), skipping:", question)
    lines = ["# F10.6 demo questions (" + args.start + " to " + args.end + ")", "",
             "Open https://15.207.74.20/ui , paste each question, read the answer,",
             "and click the source link to confirm it opens the real document.", ""]
    for i, (question, row, nrefs) in enumerate(picked, 1):
        lines.append(str(i) + ". **" + question + "**")
        lines.append("   - From: " + (row.get("company_name") or "?") + " | "
                     + (row.get("filing_date") or "?") + " | " + (row.get("source_system") or "?")
                     + " | " + str(nrefs) + " reference(s) found")
        if row.get("source_url"):
            lines.append("   - Source: " + row["source_url"])
        lines.append("")
    text = "\n".join(lines)
    Path("eval/f106-demo-questions.md").write_text(text)
    print("")
    print(text)
    print("Questions found:", len(picked), "of 5 wanted. Saved: eval/f106-demo-questions.md")
    return 0 if picked else 1


if __name__ == "__main__":
    raise SystemExit(main())
