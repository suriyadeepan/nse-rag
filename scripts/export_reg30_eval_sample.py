"""F09.4 T006: stratified Reg 30 eval sample export (metadata only).

Reads queued reg30_event rows from a manifest, stratifies by normalised
title (desc cluster), and writes JSONL with blank human/agent label fields.
No PDFs are downloaded (R002). Labelling is a separate blind pass (A016.2).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import random
import sqlite3
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))


def stratified_sample(rows: list[dict], n: int, seed: int = 42) -> list[dict]:
    groups: dict[str, list[dict]] = defaultdict(list)
    for row in rows:
        key = " ".join((row["title"] or "").casefold().split()) or "(untitled)"
        groups[key].append(row)
    rng = random.Random(seed)
    picked: list[dict] = []
    # round-robin across title clusters: rare (often material) titles are
    # represented, dominant routine clusters fill the remainder
    pools = {k: rng.sample(v, len(v)) for k, v in groups.items()}
    keys = sorted(pools, key=lambda k: -len(pools[k]))
    while len(picked) < n and any(pools.values()):
        for key in keys:
            if pools[key] and len(picked) < n:
                picked.append(pools[key].pop())
    return picked


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="export_reg30_eval_sample")
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument(
        "--out", type=Path, default=Path("data/eval/reg30_sample.jsonl")
    )
    parser.add_argument("--n", type=int, default=300)
    args = parser.parse_args(argv)
    conn = sqlite3.connect("file:" + str(args.manifest) + "?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    rows = [
        dict(r)
        for r in conn.execute(
            "SELECT doc_id, title, category, symbol, filing_date, raw_meta_json "
            "FROM documents WHERE doc_type = 'reg30_event' AND status = 'queued_download' "
            "ORDER BY doc_id"
        )
    ]
    sample = stratified_sample(rows, args.n)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("w", encoding="utf-8") as fh:
        for row in sample:
            try:
                raw = json.loads(row["raw_meta_json"] or "{}")
            except json.JSONDecodeError:
                raw = {}
            fh.write(
                json.dumps(
                    {
                        "doc_id": row["doc_id"],
                        "title": row["title"],
                        "category": row["category"],
                        "symbol": row["symbol"],
                        "company_name": raw.get("sm_name"),
                        "filing_date": row["filing_date"],
                        "description": raw.get("desc"),
                        "announcement_text": raw.get("attchmntText"),
                        "voice_summary": raw.get("voiceSummary"),
                        "input_sha256": hashlib.sha256(
                            json.dumps(row, sort_keys=True, ensure_ascii=False).encode()
                        ).hexdigest(),
                        "label": None,
                        "label_note": None,
                        "label_source": "agent_blind_A016.2",
                    },
                    ensure_ascii=False,
                )
                + "\n"
            )
    print("wrote", len(sample), "of", len(rows), "queued reg30 rows ->", args.out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
