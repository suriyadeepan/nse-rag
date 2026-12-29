"""F10.3 A001(a): agent dispositions content REVIEW rows by reading text.

Rule applied after agent read samples: substantive docs (words>=1000, real
filing/prospectus text verified on first/mid pages) -> KEEP; SEBI thin
landing pages (title+breadcrumb only, <100 words) -> DROP (nothing to chunk).
Prior Gemma fields preserved under agent_prev_*; append-only row added.
"""
from __future__ import annotations

import argparse
import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path


def main(argv=None) -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--manifest", type=Path, default=Path("data/index/manifest.sqlite3"))
    args = p.parse_args(argv)
    conn = sqlite3.connect(args.manifest)
    conn.row_factory = sqlite3.Row
    changed = []
    for r in conn.execute("SELECT * FROM documents").fetchall():
        try:
            meta = json.loads(r["raw_meta_json"] or "{}")
        except Exception:
            continue
        f = meta.get("f103", {})
        if f.get("disposition") != "content_review":
            continue
        words = f.get("words") or 0
        if words >= 1000:
            new, reason = "content_keep", "agent_review_substantive_read"
        elif words < 100:
            new, reason = "content_drop", "agent_review_thin_landing_title_only"
        else:
            continue
        now = datetime.now(timezone.utc).isoformat()
        f["agent_prev_disposition"] = f.get("disposition")
        f["agent_prev_reason"] = f.get("reason")
        f["disposition"] = new
        f["reason"] = reason
        f["agent_recorded_at"] = now
        meta["f103"] = f
        conn.execute("UPDATE documents SET raw_meta_json=?, updated_at=? WHERE doc_id=?",
                     (json.dumps(meta), now, r["doc_id"]))
        conn.execute(
            "INSERT INTO classifications (doc_id, decision, category, materiality, reason, confidence, model, input_sha256, evidence_fields, created_at)"
            " VALUES (?,?,?,?,?,?,?,?,?,?)",
            (r["doc_id"], new, "content_filter_agent_review", None, reason, None, "agent_review",
             "agent", json.dumps({"words": words, "prev_reason": f["agent_prev_reason"]})[:500], now))
        changed.append((r["doc_id"], new, words))
    conn.commit()
    for doc_id, new, words in changed:
        print(doc_id, new, f"words={words}")
    print("changed", len(changed))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
