"""Import BSE annual-report rows captured in Chrome (browser batches) into the manifest.

Sources (local JSON only, no network):
- Batch files  bse_equity_ex_nifty500_batch_*_browser_responses.json
  shape: {"results": [{"scripcode", "http_status", "body": {"Table": [...]}}]}
- Structured files from the godmode builders (NIFTY 100 / 101-500):
  shape: {"companies": [{"isin", "symbol", "bse_scripcode", "api_records_2020_2026": [...]}]}

Scrip -> (symbol, ISIN, company) comes from the BSE scrip master joined to the
equity universe by ISIN (6-digit codes only, 100xxx duplicate IDs skipped,
series "A" preferred). Filing date uses Fld_AuthoriseDate when present.
Re-runnable: upserts are idempotent by doc_id.
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from nse_rag.manifest import Manifest
from nse_rag.schema import SourceSystem
from nse_rag.tier23_harvest import disposition_for, parse_annual_report_row


def build_scrip_map(scrip_csv: Path, equity_csv: Path) -> dict[str, tuple[str, str, str]]:
    """scripcode -> (symbol, isin, company_name), joined by ISIN."""
    equity: dict[str, dict[str, str]] = {}
    with equity_csv.open(encoding="utf-8", errors="ignore") as fh:
        for row in csv.DictReader(l for l in fh if not l.startswith("#")):
            if row.get("isin"):
                equity[row["isin"].strip().upper()] = row
    by_isin: dict[str, list[dict[str, str]]] = {}
    with scrip_csv.open(newline="", encoding="utf-8-sig") as fh:
        for row in csv.DictReader(fh):
            isin = (row.get("ISIN") or "").strip().upper()
            code = (row.get("FinInstrmId") or "").strip()
            if isin and code.isdigit() and len(code) == 6 and not code.startswith("1"):
                by_isin.setdefault(isin, []).append(row)
    out: dict[str, tuple[str, str, str]] = {}
    for isin, matches in by_isin.items():
        matches.sort(key=lambda r: (r.get("SctySrs") != "A", r.get("FinInstrmId", "")))
        code = matches[0]["FinInstrmId"].strip()
        uni = equity.get(isin, {})
        out[code] = (
            (uni.get("symbol") or "").strip().upper(),
            isin,
            (uni.get("company_name") or "").strip(),
        )
    return out


def _clean_url(pdf) -> str | None:
    if not pdf or str(pdf).strip() in ("", "---"):
        return None
    url = str(pdf).strip()
    if url.startswith("/"):
        return f"https://www.bseindia.com{url}"
    return url


def _record_to_doc(item: dict, scrip: str, info: tuple[str, str, str]):
    symbol, isin, company = info
    year = str(item.get("Year") or "").strip()
    auth = str(item.get("Fld_AuthoriseDate") or "").strip()
    filing_date = auth[:10] if len(auth) >= 10 and auth[4] == "-" else None
    row = {k: v for k, v in item.items() if k not in ("PDFDownload", "Year", "Fld_AuthoriseDate")}
    row.update({
        "title": f"Annual Report {year}".strip(),
        "url": _clean_url(item.get("PDFDownload")),
        "date": filing_date,
        "symbol": symbol or None,
        "isin": isin or None,
        "company": item.get("scrip_name") or company or None,
    })
    return parse_annual_report_row(row, source_system=SourceSystem.BSE)


def load_entries(source_dir: Path) -> list[tuple[str, dict]]:
    """Yield (scripcode, raw_table_row) from every supported JSON shape in the dir."""
    entries: list[tuple[str, dict]] = []
    for path in sorted(source_dir.glob("*.json")):
        payload = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(payload, dict) and isinstance(payload.get("results"), list):
            for res in payload["results"]:
                body = res.get("body") or {}
                for item in body.get("Table") or []:
                    entries.append((str(res.get("scripcode")), item))
        elif isinstance(payload, dict) and isinstance(payload.get("companies"), list):
            for comp in payload["companies"]:
                scrip = str(comp.get("bse_scripcode") or "")
                for item in comp.get("api_records_2020_2026") or []:
                    entries.append((scrip, item))
    return entries


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--dir", type=Path, default=Path("data/raw/bse_annual_reports"))
    ap.add_argument("--manifest", type=Path, default=Path("data/index/manifest.sqlite3"))
    ap.add_argument("--scrip-csv", type=Path, default=Path.home() / "Downloads/SCRIP/BSE_EQ_SCRIP_24122026.csv")
    ap.add_argument("--equity", type=Path, default=Path("data/reference/equity_universe.csv"))
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args(argv)

    scrip_map = build_scrip_map(args.scrip_csv, args.equity)
    entries = load_entries(args.dir)
    isins = {isin for _sym, isin, _name in scrip_map.values() if isin}
    records, raw, disps = [], {}, {}
    dropped_window = dropped_no_url = unmapped = 0
    seen_scrips: set[str] = set()
    for scrip, item in entries:
        seen_scrips.add(scrip)
        try:
            year = int(str(item.get("Year") or "").strip()[:4])
        except ValueError:
            dropped_window += 1
            continue
        if not 2020 <= year <= 2026:
            dropped_window += 1
            continue
        info = scrip_map.get(scrip, ("", "", ""))
        if not info[1]:
            unmapped += 1
        rec = _record_to_doc(item, scrip, info)
        if rec is None:
            continue
        if rec.source_url is None:
            dropped_no_url += 1
        records.append(rec)
        raw[rec.doc_id] = {**item, "scripcode": scrip, "symbol": info[0] or None, "isin": info[1] or None}
        disp = disposition_for(rec, universe_isins=isins)
        if disp:
            disps[rec.doc_id] = disp
    print(f"entries={len(entries)} scrips={len(seen_scrips)} records={len(records)} "
          f"dropped_window={dropped_window} no_url_rows={dropped_no_url} unmapped_scrip_rows={unmapped}")
    if args.dry_run:
        print("dry-run: manifest not touched")
        return 0
    with Manifest(args.manifest) as manifest:
        total_inserted = total_dup = 0
        step = 2000
        for i in range(0, len(records), step):
            chunk = records[i:i + step]
            stats = manifest.upsert_discovered(chunk, raw_meta={r.doc_id: raw[r.doc_id] for r in chunk})
            total_inserted += stats.inserted
            total_dup += stats.duplicates
            for rec in chunk:
                disp = disps.get(rec.doc_id)
                if disp:
                    try:
                        manifest.mark_status(rec.doc_id, disp[0], filter_reason=disp[1])
                    except KeyError:
                        pass
            print(f"imported {min(i + step, len(records))}/{len(records)} inserted={total_inserted} duplicates={total_dup}", flush=True)
    print(f"DONE inserted={total_inserted} duplicates={total_dup}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
