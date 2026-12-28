"""F09.8 manifest audit: tier/source/category counts + Tier1/F001 preservation."""

from __future__ import annotations

import argparse
import json
import sqlite3
from pathlib import Path


def audit(manifest_path: Path, backup_path: Path | None) -> dict:
    conn = sqlite3.connect(str(manifest_path))
    conn.row_factory = sqlite3.Row
    out: dict = {}
    out["total"] = conn.execute("SELECT COUNT(*) FROM documents").fetchone()[0]
    out["by_status"] = dict(conn.execute("SELECT status, COUNT(*) c FROM documents GROUP BY status").fetchall())
    for label, query in [
        ("by_tier", "SELECT COALESCE(tier,'tier1/legacy') t, COUNT(*) c FROM documents GROUP BY t"),
        ("by_source", "SELECT source_system s, COUNT(*) c FROM documents GROUP BY s"),
        ("by_doc_type", "SELECT doc_type s, COUNT(*) c FROM documents GROUP BY s"),
        ("by_url_kind", "SELECT COALESCE(url_kind,'unknown') s, COUNT(*) c FROM documents GROUP BY s"),
        ("unresolved_by_reason", "SELECT filter_reason s, COUNT(*) c FROM documents WHERE status='needs_review' GROUP BY s"),
        ("by_year_tier23", "SELECT substr(filing_date,1,4) s, COUNT(*) c FROM documents WHERE tier IS NOT NULL GROUP BY s"),
    ]:
        try:
            out[label] = dict(conn.execute(query).fetchall())
        except sqlite3.Error as exc:
            out[label] = {"error": str(exc)}
    out["valid_url_pct_tier23"] = None
    row = conn.execute("SELECT COUNT(*) total, SUM(CASE WHEN source_url IS NOT NULL AND source_url<>'' THEN 1 ELSE 0 END) valid FROM documents WHERE tier IS NOT NULL").fetchone()
    if row["total"]:
        out["valid_url_pct_tier23"] = round(100.0 * (row["valid"] or 0) / row["total"], 2)
    if backup_path and backup_path.exists():
        b = sqlite3.connect(str(backup_path))
        b.row_factory = sqlite3.Row
        def counts(c):
            return {
                "total": c.execute("SELECT COUNT(*) FROM documents").fetchone()[0],
                "by_status": dict(c.execute("SELECT status, COUNT(*) FROM documents GROUP BY status").fetchall()),
            }
        before, after = counts(b), counts(conn)
        unchanged = all(after["by_status"].get(k, 0) >= v for k, v in before["by_status"].items())
        out["preservation_vs_backup"] = {"before": before, "after": after, "pre_existing_status_counts_not_decreased": unchanged}
        b.close()
    conn.close()
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--manifest", default="data/index/manifest.sqlite3")
    ap.add_argument("--backup", default="data/index/manifest.sqlite3.bak-f098-pre-harvest")
    args = ap.parse_args(argv)
    result = audit(Path(args.manifest), Path(args.backup))
    out_dir = Path("eval"); out_dir.mkdir(exist_ok=True)
    (out_dir / "f09.8-manifest-audit.json").write_text(json.dumps(result, indent=2) + "\n")
    lines = ["# F09.8 Manifest Audit", "", f"- Total rows: {result['total']}"]
    for key in ("by_tier", "by_status", "by_source", "by_doc_type", "by_url_kind", "unresolved_by_reason", "by_year_tier23"):
        lines += ["", f"## {key}"]
        for k, v in sorted((result.get(key) or {}).items(), key=lambda kv: str(kv[0])):
            lines.append(f"- {k}: {v}")
    lines += ["", f"- Valid URL % (Tier2/3): {result.get('valid_url_pct_tier23')}"]
    if "preservation_vs_backup" in result:
        lines += ["", "## Preservation vs backup", f"- Pre-existing status counts not decreased: {result['preservation_vs_backup']['pre_existing_status_counts_not_decreased']}"]
    (out_dir / "f09.8-manifest-audit.md").write_text("\n".join(lines) + "\n")
    print(json.dumps(result, indent=2)[:2000])
    print("wrote eval/f09.8-manifest-audit.md + .json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
