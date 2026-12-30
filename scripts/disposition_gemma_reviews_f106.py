"""F10.6: agent disposition of Gemma REVIEW rows BY METADATA, before download.

filter_week_f101 marks Gemma REVIEW rows needs_review. Downloading all of
them just to drop most unread is wasteful (demonstrated live, week of
2026-12-07: 283 of 480 REVIEW rows are titled only "General Updates" /
"Updates"). So the agent judges from metadata first -- title, category,
company -- with recorded reasons:

- DROP (skipped_noise, agent_meta_drop:<category>): generic_press_release
  rows whose title is generic-only (e.g. "General Updates", <=3 words),
  and routine_admin rows. No download happens.
- PROMOTE (queued_download, agent_meta_keep:<original reason>): material
  categories (credit_rating_action, regulatory_enforcement, mna_deal,
  ballot_or_meeting, other, and any generic_press_release with a real
  title). These then flow through download -> content filter -> agent
  text disposition exactly like Gemma KEEP rows; CRISIL rows among them
  are caught by the title lane before any download attempt.

Fail-closed note: rows marked f101_review:pail_unavailable (Gemma server
down, nothing actually judged) are NOT touched here -- fix PAIL and
re-run filter_week instead of bulk-promoting unjudged rows.
"""
from __future__ import annotations

import argparse
import re
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, "src")

from nse_rag.manifest import Manifest  # noqa: E402
from nse_rag.schema import IngestStatus  # noqa: E402

GENERIC_TITLES = {
    "general updates", "general update", "updates", "update", "information",
    "disclosure", "general information", "intimation", "announcement",
}
DROP_CATEGORIES = {"routine_admin"}
KNOWN_CATEGORIES = {
    "generic_press_release", "credit_rating_action", "ballot_or_meeting",
    "regulatory_enforcement", "mna_deal", "routine_admin", "other",
    "financial_result", "order_win", "fundraising", "dividend",
}


def disposition(title: str | None, filter_reason: str | None, company: str | None = None) -> str:
    """Return 'drop' or 'promote' for one Gemma REVIEW row (pure, tested)."""
    reason = filter_reason or ""
    parts = reason.split(":")
    category = ""
    for part in parts:
        if part in KNOWN_CATEGORIES:
            category = part
            break
    if category in DROP_CATEGORIES:
        return "drop"
    if category == "generic_press_release":
        clean = re.sub(r"[^a-z ]", " ", (title or "").lower()).strip()
        words = clean.split()
        # Title is only a generic label ("General Updates"), or only the
        # company name repeated (no announcement text in metadata at all:
        # 283+ such rows in the 2026-12-07 week) -> nothing to judge, drop.
        if " ".join(words[:3]) in GENERIC_TITLES or len(words) <= 2:
            return "drop"
        company_clean = re.sub(r"[^a-z ]", " ", (company or "").lower()).strip()
        if company_clean and clean == company_clean:
            return "drop"
    return "promote"


def select_reviews(manifest: Path, start: str, end: str) -> list[dict]:
    con = sqlite3.connect(f"file:{manifest}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    rows = [dict(r) for r in con.execute(
        "SELECT doc_id, title, company_name, filter_reason FROM documents "
        "WHERE filing_date>=? AND filing_date<=? AND "
        "((status='needs_review' AND filter_reason LIKE 'f101_gemma_review%') "
        " OR (status='queued_download' AND filter_reason LIKE 'agent_meta_keep:%generic%'))",
        (start, end))]
    con.close()
    return rows


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--manifest", type=Path, default=Path("data/index/manifest.sqlite3"))
    ap.add_argument("--start", required=True)
    ap.add_argument("--end", required=True)
    args = ap.parse_args()
    rows = select_reviews(args.manifest, args.start, args.end)
    dropped = promoted = 0
    with Manifest(args.manifest) as manifest:
        for row in rows:
            original = row.get("filter_reason") or "f101_gemma_review"
            category = next((x for x in original.split(":") if x in KNOWN_CATEGORIES), "review")
            if disposition(row.get("title"), original, row.get("company_name")) == "drop":
                manifest.mark_status(row["doc_id"], IngestStatus.SKIPPED_NOISE,
                                     filter_reason="agent_meta_drop:" + category)
                dropped += 1
            else:
                manifest.mark_status(row["doc_id"], IngestStatus.QUEUED_DOWNLOAD,
                                     filter_reason="agent_meta_keep:" + original)
                promoted += 1
    print(f"agent metadata disposition of Gemma REVIEW rows: "
          f"dropped={dropped} promoted_to_download={promoted} ({args.start}..{args.end})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
