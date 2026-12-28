"""F09.6 controlled status reset for re-triage (A018.3).

Dry-run by default: prints eligible counts by prior status x doc_type and
changes nothing. With --apply, eligible Tier 1 rows move back to
`discovered` (filter_reason cleared) so offline triage can re-decide them
under the new filters.

Eligible: status IN (queued_download, skipped_noise) AND
doc_type != exchange_circular. Downloaded/indexed rows can never match
(status), F001 circulars are excluded twice over. The classifications
table (F09.4 history) is never touched.
"""

from __future__ import annotations

import argparse
import sqlite3
from pathlib import Path

ELIGIBLE = (
    "status IN ('queued_download', 'skipped_noise') "
    "AND doc_type <> 'exchange_circular'"
)


def collect_counts(conn: sqlite3.Connection) -> dict:
    counts = {}
    for prior_status, doc_type, n in conn.execute(
            f"SELECT status, doc_type, COUNT(*) FROM documents WHERE {ELIGIBLE} "
            "GROUP BY status, doc_type ORDER BY status, doc_type"):
        counts[(prior_status, doc_type)] = n
    return counts


def apply_reset(conn: sqlite3.Connection) -> dict:
    counts = collect_counts(conn)
    with conn:
        conn.execute(
            f"UPDATE documents SET status = 'discovered', filter_reason = NULL WHERE {ELIGIBLE}")
    return counts


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Reset triaged Tier 1 rows to discovered (dry-run unless --apply)")
    parser.add_argument("--manifest", type=Path, default=Path("data/index/manifest.sqlite3"))
    parser.add_argument("--apply", action="store_true", help="actually reset (needs operator approval, A018.3)")
    args = parser.parse_args(argv)
    conn = sqlite3.connect(args.manifest)
    try:
        if args.apply:
            counts = apply_reset(conn)
            mode = "APPLIED"
        else:
            counts = collect_counts(conn)
            mode = "DRY-RUN (no changes)"
    finally:
        conn.close()
    print(mode)
    total = 0
    for (prior_status, doc_type), n in sorted(counts.items()):
        print(f"{prior_status} x {doc_type}: {n}")
        total += n
    print(f"total eligible: {total}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
