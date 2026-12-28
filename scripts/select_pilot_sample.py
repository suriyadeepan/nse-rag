"""F09.7 pilot sample selector.

Picks a reproducible stratified sample from queued Tier 1 rows:
20 transcript, 20 investor_presentation, 20 financial_result, 40 reg30_event.
Reg 30 picks mix ambiguous (sent to Gemma) and obvious hard-keep rows.
Writes the sample JSON plus doc-id list files used by the classifier
and downloader `--doc-ids` options. Seed is recorded in the output.
"""

from __future__ import annotations

import argparse
import json
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from nse_rag.manifest import Manifest  # noqa: E402
from nse_rag.reg30_classifier import is_ambiguous_reg30  # noqa: E402
from nse_rag.schema import DocType, IngestStatus  # noqa: E402
from nse_rag.triage import TriageConfig, default_config_path  # noqa: E402

QUOTAS = {
    DocType.TRANSCRIPT: 20,
    DocType.INVESTOR_PRESENTATION: 20,
    DocType.FINANCIAL_RESULT: 20,
    DocType.REG30_EVENT: 40,
}
REG30_AMBIGUOUS_QUOTA = 20


def pick(pool, n, rng):
    pool = sorted(pool, key=lambda r: r.doc_id)
    rng.shuffle(pool)
    return pool[:n]


def select_sample(records, config, seed=20261228):
    rng = random.Random(seed)
    picked = []
    for doc_type, quota in QUOTAS.items():
        pool = [r for r in records if r.doc_type is doc_type and r.source_url]
        if doc_type is DocType.REG30_EVENT:
            ambiguous = [r for r in pool if is_ambiguous_reg30(r, config)]
            obvious = [r for r in pool if not is_ambiguous_reg30(r, config)]
            chosen = pick(ambiguous, REG30_AMBIGUOUS_QUOTA, rng)
            chosen += pick(obvious, quota - len(chosen), rng)
            if len(chosen) < quota:
                rest = [r for r in pool if r not in chosen]
                chosen += pick(rest, quota - len(chosen), rng)
        else:
            chosen = pick(pool, quota, rng)
        if len(chosen) < quota:
            raise ValueError(f"not enough {doc_type.value} rows: {len(chosen)} < {quota}")
        picked.extend(chosen)
    return picked


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="F09.7 stratified 100-PDF pilot sample")
    parser.add_argument("--manifest", type=Path, default=Path("data/index/manifest.sqlite3"))
    parser.add_argument("--config", type=Path, default=default_config_path())
    parser.add_argument("--seed", type=int, default=20261228)
    parser.add_argument("--out-dir", type=Path, default=Path("eval"))
    args = parser.parse_args()
    config = TriageConfig.from_file(args.config)
    with Manifest(args.manifest) as manifest:
        records = manifest.records_by_status(IngestStatus.QUEUED_DOWNLOAD)
        selected = select_sample(records, config, seed=args.seed)
    rows = []
    for rec in selected:
        rows.append({
            "doc_id": rec.doc_id,
            "doc_type": rec.doc_type.value,
            "title": rec.title,
            "category": rec.category,
            "source_url": rec.source_url,
            "filing_date": rec.filing_date.isoformat() if rec.filing_date else None,
            "ambiguous_reg30": bool(rec.doc_type is DocType.REG30_EVENT and is_ambiguous_reg30(rec, config)),
        })
    args.out_dir.mkdir(parents=True, exist_ok=True)
    sample_path = args.out_dir / "f09.7-sample.json"
    sample_path.write_text(json.dumps({"seed": args.seed, "count": len(rows), "rows": rows}, indent=2))
    (args.out_dir / "f09.7-sample-docids.txt").write_text("\n".join(r["doc_id"] for r in rows) + "\n")
    reg30 = [r for r in rows if r["doc_type"] == "reg30_event"]
    (args.out_dir / "f09.7-reg30-docids.txt").write_text("\n".join(r["doc_id"] for r in reg30) + "\n")
    print(f"sample: {len(rows)} rows -> {sample_path}")
    for doc_type in QUOTAS:
        n = sum(1 for r in rows if r["doc_type"] == doc_type.value)
        print(f"  {doc_type.value}: {n}")
    print(f"  ambiguous reg30: {sum(1 for r in reg30 if r['ambiguous_reg30'])}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
