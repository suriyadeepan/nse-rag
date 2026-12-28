"""Offline tests for the BSE annual browser-import script (no network)."""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import import_bse_annual_browser as imp

from nse_rag.manifest import Manifest
from nse_rag.schema import IngestStatus

SCRIP_CSV = "FinInstrmId,SctySrs,FinInstrmNm,ISIN\n500002,A,ABB INDIA LIMITED,INE117A01022\n100002,A,ABB Ltd.,INE117A01022\n533022,A,20 MICRONS LTD.,INE144J01027\n"
EQUITY_CSV = "# comment\nisin,symbol,bse_scrip,company_name\nINE117A01022,ABB,,ABB India Limited\nINE144J01027,20MICRONS,,20 Microns Limited\n"

TABLE_ROW = {
    "Scripcode": "533022", "scrip_name": "20 Microns Limited", "Year": "2024",
    "PDFDownload": "https://www.bseindia.com/xml-data/corpfiling/AttachHis/abc.pdf",
    "Fld_AuthoriseDate": "2024-07-09T14:35:01.62", "status": "New",
}


def _write(tmp_path, name, payload):
    p = tmp_path / name
    p.write_text(json.dumps(payload), encoding="utf-8")
    return p


def test_scrip_map_skips_100xxx_duplicates(tmp_path):
    scrip = tmp_path / "scrip.csv"
    scrip.write_text(SCRIP_CSV, encoding="utf-8")
    equity = tmp_path / "equity.csv"
    equity.write_text(EQUITY_CSV, encoding="utf-8")
    m = imp.build_scrip_map(scrip, equity)
    assert m["500002"] == ("ABB", "INE117A01022", "ABB India Limited")
    assert "100002" not in m and m["533022"][0] == "20MICRONS"


def test_import_batch_and_structured_shapes(tmp_path):
    scrip = tmp_path / "scrip.csv"
    scrip.write_text(SCRIP_CSV, encoding="utf-8")
    equity = tmp_path / "equity.csv"
    equity.write_text(EQUITY_CSV, encoding="utf-8")
    src = tmp_path / "src"
    src.mkdir()
    _write(src, "bse_equity_ex_nifty500_batch_01_browser_responses.json", {
        "batch": 1,
        "results": [
            {"scripcode": "533022", "http_status": 200, "body": {"Table": [TABLE_ROW]}},
            {"scripcode": "500002", "http_status": 200, "body": {"Table": [
                {**TABLE_ROW, "Scripcode": "500002", "scrip_name": "ABB Ltd.", "Year": "2025",
                 "PDFDownload": "https://www.bseindia.com/bseplus/AnnualReport/500002/x.pdf",
                 "Fld_AuthoriseDate": ""},
                {**TABLE_ROW, "Scripcode": "500002", "Year": "2019",
                 "PDFDownload": "https://www.bseindia.com/old.pdf"},
            ]}},
        ],
    })
    _write(src, "bse-nifty100-annual-reports-2020-2026.json", {
        "companies": [{"isin": "INE117A01022", "symbol": "ABB", "bse_scripcode": "500002",
                       "api_records_2020_2026": [
                           {**TABLE_ROW, "Scripcode": "500002", "Year": "2023",
                            "PDFDownload": "---", "Fld_AuthoriseDate": "2023-04-04T16:19:06.513"}]}],
    })
    rc = imp.main(["--dir", str(src), "--manifest", str(tmp_path / "m.sqlite3"),
                   "--scrip-csv", str(scrip), "--equity", str(equity)])
    assert rc == 0
    manifest = Manifest(tmp_path / "m.sqlite3")
    discovered = manifest.records_by_status(IngestStatus.DISCOVERED)
    # dated rows: 20MICRONS 2024 (with URL) + ABB 2023 (URL is "---" -> None, still dated)
    assert len(discovered) == 2
    rec = next(r for r in discovered if r.symbol == "20MICRONS")
    assert rec.symbol == "20MICRONS" and rec.isin == "INE144J01027"
    assert str(rec.filing_date) == "2024-07-09"
    assert rec.source_url.endswith("AttachHis/abc.pdf")
    review = manifest.records_by_status(IngestStatus.NEEDS_REVIEW)
    # undated ABB 2025 row only; 2019 row dropped by window guard
    assert len(review) == 1
    assert all(r.symbol == "ABB" for r in review)
    manifest.close()
    # idempotent rerun: no new rows
    rc = imp.main(["--dir", str(src), "--manifest", str(tmp_path / "m.sqlite3"),
                   "--scrip-csv", str(scrip), "--equity", str(equity)])
    assert rc == 0
    manifest = Manifest(tmp_path / "m.sqlite3")
    assert len(manifest.records_by_status(IngestStatus.DISCOVERED)) == 2
    assert len(manifest.records_by_status(IngestStatus.NEEDS_REVIEW)) == 1
    manifest.close()
