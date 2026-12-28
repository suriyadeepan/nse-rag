"""Read-only manifest audit (F09.5): stage totals, doc_type x year queued
counts, Dec-2026 slice, Reg 30 noise diagnostics, URL validity, and the
projected chunk budget. Never writes to the manifest.
"""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from pathlib import Path
from urllib.parse import urlparse

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

TIER1_DOC_TYPES = ("transcript", "investor_presentation", "financial_result", "reg30_event")
OFFICIAL_URL_SUFFIXES = ("nsearchives.nseindia.com", "archives.nseindia.com", "nsearchives.nseindia.in", "archives.nseindia.in")
DEC_2026_FROM = "2026-12-01"
DEC_2026_TO = "2026-12-28"
CHUNKS_PER_DOC = 10.1
CHUNK_CAP = 1_000_000  # F09.6 hard budget (was 2M in F09.5)


def _is_official_url(url: str | None) -> bool:
    if not url:
        return False
    host = (urlparse(url).hostname or "").casefold()
    return host.endswith(OFFICIAL_URL_SUFFIXES)


def collect_stats(manifest_path: Path) -> dict:
    conn = sqlite3.connect(f"file:{manifest_path}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    try:
        stage_totals = {row["status"]: row["n"] for row in conn.execute(
            "SELECT status, COUNT(*) AS n FROM documents GROUP BY status")}
        total = sum(stage_totals.values())
        dropped = stage_totals.get("skipped_noise", 0) + stage_totals.get("skipped_dup", 0)
        by_doc_type_year: dict[str, dict[str, int]] = {}
        for row in conn.execute(
            "SELECT doc_type, substr(filing_date, 1, 4) AS year, COUNT(*) AS n FROM documents "
            "WHERE status = 'queued_download' AND doc_type IN ({}) AND filing_date IS NOT NULL "
            "GROUP BY doc_type, year ORDER BY doc_type, year".format(",".join("?" * len(TIER1_DOC_TYPES))),
            TIER1_DOC_TYPES,
        ):
            by_doc_type_year.setdefault(row["doc_type"], {})[row["year"]] = row["n"]
        queued_total = stage_totals.get("queued_download", 0)
        dec_slice = conn.execute(
            "SELECT COUNT(*) FROM documents WHERE status = 'queued_download' "
            "AND filing_date BETWEEN ? AND ?", (DEC_2026_FROM, DEC_2026_TO)).fetchone()[0]
        # F09.6: group by normalized title (NSE desc), NOT category --
        # category carries attchmntText, the full company-specific notice,
        # which fragments one boilerplate class into per-company rows.
        top_reg30_titles = [{"title": r["title"], "n": r["n"]} for r in conn.execute(
            "SELECT COALESCE(NULLIF(TRIM(title), ''), '(none)') AS title, COUNT(*) AS n FROM documents "
            "WHERE status = 'queued_download' AND doc_type = 'reg30_event' "
            "GROUP BY LOWER(TRIM(COALESCE(title, ''))) ORDER BY n DESC LIMIT 25")]
        top_filter_reasons = [{"filter_reason": r["filter_reason"], "n": r["n"]} for r in conn.execute(
            "SELECT COALESCE(filter_reason, '(none)') AS filter_reason, COUNT(*) AS n FROM documents "
            "WHERE status IN ('skipped_noise', 'skipped_dup') GROUP BY filter_reason ORDER BY n DESC LIMIT 25")]
        queued_urls = [r["source_url"] for r in conn.execute(
            "SELECT source_url FROM documents WHERE status = 'queued_download'")]
        url_validity_by_type = {}
        for row in conn.execute(
            "SELECT doc_type, source_url FROM documents WHERE status = 'queued_download' "
            "AND doc_type IN ({})".format(",".join("?" * len(TIER1_DOC_TYPES))), TIER1_DOC_TYPES):
            bucket = url_validity_by_type.setdefault(row["doc_type"], {"total": 0, "valid_official": 0})
            bucket["total"] += 1
            if _is_official_url(row["source_url"]):
                bucket["valid_official"] += 1
        for bucket in url_validity_by_type.values():
            bucket["valid_pct"] = round(100.0 * bucket["valid_official"] / bucket["total"], 2) if bucket["total"] else 0.0
        valid_urls = sum(1 for url in queued_urls if _is_official_url(url))
        projected_chunks = queued_total * CHUNKS_PER_DOC
        return {
            "total_documents": total,
            "stage_totals": stage_totals,
            "drop_pct": round(100.0 * dropped / total, 2) if total else 0.0,
            "queued_by_doc_type_year": by_doc_type_year,
            "dec_2026_slice_queued": dec_slice,
            "top_reg30_titles": top_reg30_titles,
            "url_validity_by_doc_type": url_validity_by_type,
            "top_filter_reasons": top_filter_reasons,
            "queued_total": queued_total,
            "queued_valid_official_url": valid_urls,
            "queued_valid_url_pct": round(100.0 * valid_urls / queued_total, 2) if queued_total else 0.0,
            "projected_chunks": projected_chunks,
            "chunk_cap": CHUNK_CAP,
            "projected_chunks_pct_of_cap": round(100.0 * projected_chunks / CHUNK_CAP, 2),
            "chunks_per_doc_assumption": CHUNKS_PER_DOC,
        }
    finally:
        conn.close()


def render_markdown(stats: dict) -> str:
    lines = ["# Manifest Audit", ""]
    lines.append("## Stage totals")
    lines.append("")
    lines.append("| Status | Count |")
    lines.append("|---|---|")
    for status in sorted(stats["stage_totals"]):
        lines.append(f"| {status} | {stats['stage_totals'][status]} |")
    lines.append(f"| **Total** | **{stats['total_documents']}** |")
    lines.append(f"| Drop % (skipped_noise + skipped_dup) | {stats['drop_pct']}% |")
    lines.append("")
    lines.append("## Queued by doc_type x year")
    lines.append("")
    years = sorted({y for per_year in stats["queued_by_doc_type_year"].values() for y in per_year})
    lines.append("| doc_type | " + " | ".join(years or ["(none)"]) + " |")
    lines.append("|---|" + "---|" * max(len(years), 1))
    for doc_type in TIER1_DOC_TYPES:
        per_year = stats["queued_by_doc_type_year"].get(doc_type, {})
        cells = " | ".join(str(per_year.get(y, 0)) for y in years) or "0"
        lines.append(f"| {doc_type} | {cells} |")
    lines.append("")
    lines.append(f"December 2026 slice ({DEC_2026_FROM}..{DEC_2026_TO}, queued): **{stats['dec_2026_slice_queued']}**")
    lines.append("")
    lines.append("## Reg 30 noise diagnostics (grouped by title, not category)")
    lines.append("")
    lines.append("| Title | Count |")
    lines.append("|---|---|")
    for entry in stats["top_reg30_titles"]:
        lines.append(f"| {entry['title']} | {entry['n']} |")
    lines.append("")
    lines.append("## URL validity by doc_type")
    lines.append("")
    lines.append("| doc_type | Queued | Valid official URL | % |")
    lines.append("|---|---|---|---|")
    for doc_type in TIER1_DOC_TYPES:
        bucket = stats["url_validity_by_doc_type"].get(doc_type, {"total": 0, "valid_official": 0, "valid_pct": 0.0})
        lines.append(f"| {doc_type} | {bucket['total']} | {bucket['valid_official']} | {bucket['valid_pct']}% |")
    lines.append("")
    lines.append("## Top filter reasons (dropped)")
    lines.append("")
    lines.append("| filter_reason | Count |")
    lines.append("|---|---|")
    for entry in stats["top_filter_reasons"]:
        lines.append(f"| {entry['filter_reason']} | {entry['n']} |")
    lines.append("")
    lines.append("## URL & chunk budget")
    lines.append("")
    lines.append(f"- Queued rows: {stats['queued_total']}")
    lines.append(f"- With valid official NSE URL: {stats['queued_valid_official_url']} ({stats['queued_valid_url_pct']}%)")
    lines.append(f"- Projected chunks at {stats['chunks_per_doc_assumption']} chunks/doc: {stats['projected_chunks']:.0f} of {stats['chunk_cap']} cap ({stats['projected_chunks_pct_of_cap']}%)")
    lines.append("")
    return "\n".join(lines)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Read-only manifest audit (no writes)")
    parser.add_argument("--manifest", type=Path, default=Path("data/index/manifest.sqlite3"))
    parser.add_argument("--output", type=Path, default=None, help="write Markdown report here")
    args = parser.parse_args(argv)
    stats = collect_stats(args.manifest)
    print(json.dumps(stats, indent=2))
    if args.output is not None:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(render_markdown(stats), encoding="utf-8")
        print(f"wrote {args.output}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
