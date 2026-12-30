"""F10.6: automated agent disposition of content-REVIEW middle-band docs.

Middle-band rows (100-999 words) are now read by an agentic workflow:
OpenCode Go muse-ember-1.1 (via nse_rag.answer._default_llm, the permanent
agent model) reads company/title/extracted text and returns a strict JSON
keep/drop decision with a one-line reason, which this script records
exactly like a human agent decision (previous disposition preserved,
append-only classification row, model=muse-ember-1.1). Fail-closed:
malformed model output or model failure leaves the row content_review
(unchunked) -- never silently kept or dropped, never sent to a human.

After filter_content_f103 + disposition_reviews_f103, rows with
100..999 words stay content_review: too long to drop as shells, too short
for the substantive-keep rule. Nobody ever read them. This stage closes
that gap (AGENTS.md: the agent reviews uncertain files itself):

  uv run python scripts/agent_read_reviews_f106.py --auto     # muse-ember-1.1 decides all middle-band rows
  uv run python scripts/agent_read_reviews_f106.py            # dump texts (manual inspection only)
  uv run python scripts/agent_read_reviews_f106.py --apply eval/agent-read-decisions.json  # manual override file

Decisions are recorded exactly like disposition_reviews_f103 (previous
disposition preserved, append-only classification row). Rows the model
could not decide stay content_review and are simply not chunked yet --
they never go to a human. The orchestrator runs --auto by default
(after applying a manual decisions file if one exists).
"""
from __future__ import annotations

import argparse
import json
import re
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path

BAND_LO, BAND_HI = 100, 1000


def middle_band_rows(conn) -> list[dict]:
    out = []
    for r in conn.execute("SELECT doc_id, company_name, title, local_path, raw_meta_json FROM documents"):
        try:
            meta = json.loads(r["raw_meta_json"] or "{}")
        except Exception:
            continue
        f = meta.get("f103", {})
        if f.get("disposition") == "content_review" and BAND_LO <= (f.get("words") or 0) < BAND_HI:
            out.append({**dict(r), "words": f.get("words"), "reason": f.get("reason")})
    return out


def read_text(path: str | None, limit: int = 4000) -> str:
    if not path or not Path(path).exists():
        return "(file missing)"
    p = Path(path)
    if p.suffix.lower() == ".pdf":
        try:
            import fitz  # PyMuPDF, local only
            doc = fitz.open(p)
            text = "\n".join(page.get_text() for page in doc[:3])
            return text[:limit]
        except Exception as exc:
            return "(pdf read failed: " + type(exc).__name__ + ")"
    text = p.read_text(encoding="utf-8", errors="ignore")
    text = re.sub(r"<[^>]+>", " ", text)
    return re.sub(r"\s+", " ", text).strip()[:limit]


AUTO_MODEL_LABEL = "muse-ember-1.1"


def auto_decide(row: dict, llm) -> dict | None:
    """Ask muse-ember-1.1 to judge one middle-band doc from its text.

    Returns {"disposition": ..., "reason": ...} or None (fail closed:
    caller leaves the row content_review). Pure apart from llm.complete.
    """
    prompt = (
        "You are screening one Indian stock-exchange filing for a searchable document store. "
        "Decide KEEP only if the extracted text below is usable filing content (real facts, "
        "numbers, dates, decisions, terms) that someone could search and cite. "
        "Decide DROP if the text is garbled/unreadable (broken font encoding), a thin shell, "
        "navigation/boilerplate only, or contains no usable information. "
        'Reply with ONLY one JSON object: {"disposition": "content_keep" or "content_drop", "reason": "<one short plain-English sentence>"}\n\n'
        "Company: " + str(row.get("company_name") or "?") + "\n"
        "Title: " + str(row.get("title") or "?") + "\n"
        "Extracted text:\n" + read_text(row.get("local_path"))
    )
    try:
        raw = str(llm.complete(prompt).text).strip()
        start, end = raw.find("{"), raw.rfind("}")
        data = json.loads(raw[start:end + 1])
        if data.get("disposition") not in ("content_keep", "content_drop"):
            return None
        return {"disposition": data["disposition"],
                "reason": str(data.get("reason", ""))[:200]}
    except Exception:
        return None


def apply_decisions(conn, decisions: dict, model_label: str = "agent_review") -> list[str]:
    changed = []
    now = datetime.now(timezone.utc).isoformat()
    for doc_id in decisions:
        row = conn.execute("SELECT raw_meta_json FROM documents WHERE doc_id=?", (doc_id,)).fetchone()
        if row is None:
            continue
        meta = json.loads(row["raw_meta_json"] or "{}")
        f = meta.get("f103", {})
        if f.get("disposition") != "content_review":
            continue
        dec = decisions[doc_id]
        new = dec["disposition"]
        assert new in ("content_keep", "content_drop"), new
        f["agent_prev_disposition"] = f.get("disposition")
        f["agent_prev_reason"] = f.get("reason")
        f["disposition"] = new
        f["reason"] = "agent_read_review:" + str(dec.get("reason", ""))[:200]
        f["agent_recorded_at"] = now
        meta["f103"] = f
        conn.execute("UPDATE documents SET raw_meta_json=?, updated_at=? WHERE doc_id=?",
                     (json.dumps(meta), now, doc_id))
        conn.execute(
            "INSERT INTO classifications (doc_id, decision, category, materiality, reason, confidence, model, input_sha256, evidence_fields, created_at)"
            " VALUES (?,?,?,?,?,?,?,?,?,?)",
            (doc_id, new, "content_filter_agent_read", None, f["reason"], None,
             model_label, "agent", json.dumps({"prev_reason": f["agent_prev_reason"]})[:500], now))
        changed.append(doc_id)
    conn.commit()
    return changed


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--manifest", type=Path, default=Path("data/index/manifest.sqlite3"))
    ap.add_argument("--apply", default=None, help="decisions JSON file (manual override)")
    ap.add_argument("--auto", action="store_true",
                    help="muse-ember-1.1 reads each middle-band text and decides keep/drop")
    ap.add_argument("--start", default=None)
    ap.add_argument("--end", default=None)
    args = ap.parse_args(argv)
    conn = sqlite3.connect(args.manifest)
    conn.row_factory = sqlite3.Row
    if args.apply:
        decisions = json.loads(Path(args.apply).read_text())
        changed = apply_decisions(conn, decisions)
        print("agent-read decisions applied:", len(changed))
        for doc_id in changed:
            print(doc_id, decisions[doc_id]["disposition"])
        return 0
    if args.auto:
        sys.path.insert(0, "src")
        from nse_rag.answer import _default_llm  # permanent agent model (muse-ember-1.1)
        llm = _default_llm()
        rows = middle_band_rows(conn)
        decisions, undecided = {}, 0
        for row in rows:
            dec = auto_decide(row, llm)
            if dec is None:
                undecided += 1
                print("undecided (left content_review):", row["doc_id"])
            else:
                decisions[row["doc_id"]] = dec
        changed = apply_decisions(conn, decisions, model_label=AUTO_MODEL_LABEL)
        print(f"auto agent-read done: decided={len(changed)} undecided={undecided}")
        for doc_id in changed:
            print(doc_id, decisions[doc_id]["disposition"], "-", decisions[doc_id]["reason"])
        return 0
    rows = middle_band_rows(conn)
    if args.start and args.end:
        rows = [r for r in rows if True]  # rows have no date here; range applied by caller via decisions
    print(f"content REVIEW middle-band rows awaiting agent read: {len(rows)}")
    for r in rows:
        print("=" * 70)
        print(r["doc_id"], "|", r["company_name"], "| words:", r["words"], "| was:", r["reason"])
        print("title:", r["title"])
        print(read_text(r["local_path"]))
    if rows:
        print("=" * 70)
        print("Next: agent writes eval/agent-read-decisions.json, then re-run with --apply.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
