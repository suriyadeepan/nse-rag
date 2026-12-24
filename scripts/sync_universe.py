"""Refresh data/reference/equity_universe.csv from NSE EQUITY_L (F09.3 A001).

Series EQ/BE only. Writes an `# effective_date: <today>` header line that
nse_rag.universe.load_universe understands. bse_scrip stays blank unless a
BSE scrip master CSV (--bse-csv with scrip/symbol columns) is supplied.
"""

from __future__ import annotations

import argparse
import csv
import io
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from nse_rag.universe import UNIVERSE_COLUMNS, parse_universe_rows  # noqa: E402

EQUITY_L_URL = "https://archives.nseindia.com/content/equities/EQUITY_L.csv"  # live-smoke verified 2026-12-24 (nseindia.in path 404s)
KEEP_SERIES = {"EQ", "BE"}


def parse_equity_l(text: str) -> list[dict]:
    rows = []
    for raw in csv.DictReader(io.StringIO(text)):
        row = {(k or "").strip().upper(): (v or "").strip() for k, v in raw.items() if k}
        if row.get("SERIES", "").upper() not in KEEP_SERIES:
            continue
        rows.append({
            "isin": row.get("ISIN NUMBER", ""),
            "symbol": row.get("SYMBOL", ""),
            "bse_scrip": "",
            "company_name": row.get("NAME OF COMPANY", ""),
        })
    return rows


def merge_bse_scrip(rows: list[dict], bse_text: str) -> list[dict]:
    scrip_by_symbol: dict[str, str] = {}
    for raw in csv.DictReader(io.StringIO(bse_text)):
        row = {(k or "").strip().lower(): (v or "").strip() for k, v in raw.items() if k}
        symbol = (row.get("symbol") or row.get("scrip_name") or "").upper()
        scrip = row.get("scrip") or row.get("bse_scrip") or row.get("scrip_code") or ""
        if symbol and scrip:
            scrip_by_symbol[symbol] = scrip
    for row in rows:
        row["bse_scrip"] = scrip_by_symbol.get(row["symbol"].upper(), "")
    return rows


def write_universe(rows: list[dict], output: Path, *, effective_date: str | None = None) -> int:
    universe = parse_universe_rows(rows)
    output.parent.mkdir(parents=True, exist_ok=True)
    with open(output, "w", newline="", encoding="utf-8") as handle:
        handle.write(f"# effective_date: {effective_date or date.today().isoformat()}\n")
        writer = csv.DictWriter(handle, fieldnames=list(UNIVERSE_COLUMNS))
        writer.writeheader()
        for entry in universe.entries:
            writer.writerow({
                "isin": entry.isin, "symbol": entry.symbol,
                "bse_scrip": entry.bse_scrip or "", "company_name": entry.company_name or "",
            })
    return len(universe.entries)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Refresh the equity universe CSV from NSE EQUITY_L")
    parser.add_argument("--output", type=Path, default=Path("data/reference/equity_universe.csv"))
    parser.add_argument("--url", default=EQUITY_L_URL)
    parser.add_argument("--bse-csv", type=Path, default=None, help="optional local BSE scrip master CSV")
    args = parser.parse_args(argv)
    import httpx

    headers = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) nse-rag/0.1"}
    with httpx.Client(headers=headers, follow_redirects=True, timeout=60) as client:
        client.get("https://www.nseindia.in/", timeout=30)  # seed cookies
        response = client.get(args.url)
        response.raise_for_status()
    rows = parse_equity_l(response.text)
    if args.bse_csv:
        rows = merge_bse_scrip(rows, args.bse_csv.read_text(encoding="utf-8", errors="replace"))
    count = write_universe(rows, args.output)
    print(f"universe written: {count} entries -> {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
