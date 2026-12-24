"""BSE corporate-announcements metadata harvest (F09.3 Stage 1).

Metadata only — never downloads PDFs. Called BEFORE the NSE harvester so
F09.1 first-seen dedup gives BSE preference on cross-exchange duplicates
(A002). Attachment URLs point at AttachLive; the downloader falls back to
AttachHis on 404.
"""

from __future__ import annotations

import argparse
import sys
import time
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from nse_rag.manifest import Manifest  # noqa: E402
from nse_rag.schema import DocType, DocumentMetadata, SourceSystem  # noqa: E402
from nse_rag.triage import TriageConfig, default_config_path, map_doc_type  # noqa: E402

BSE_API = "https://api.bseindia.com/BseIndiaAPI/api/AnnSubCategoryGetData/w"
BSE_ATTACH_LIVE = "https://www.bseindia.com/xml-data/corpfiling/AttachLive/"
USER_AGENT = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 Chrome/120 Safari/537.36"


def _first(row: dict, *keys):
    for key in keys:
        value = row.get(key)
        if value not in (None, ""):
            return value
    return None


def parse_bse_announcement(row: dict, config: TriageConfig) -> DocumentMetadata | None:
    news_id = _first(row, "NEWSID", "NEWS_ID", "SL_NO", "ID")
    attach = _first(row, "ATTACHFILE", "ATTACH_FILE", "PDF", "FILE")
    title = _first(row, "HEADLINE", "TITLE", "NEWS_SUBJECT") or "BSE announcement"
    category = _first(row, "SUBCATNAME", "CATEGORY", "NEWSCATEGORY")
    filing = _first(row, "ANN_DT", "DT_TM", "DATE", "FILE_DT")
    isin_raw = _first(row, "ISIN", "ISIN_NUMBER")
    isin = str(isin_raw).strip().upper() if isin_raw else None
    try:
        meta = DocumentMetadata(
            doc_id=f"bse:{news_id}" if news_id else f"bse:{attach or title}",
            doc_type=map_doc_type(category, str(title), config) or DocType.REG30_EVENT,
            source_system=SourceSystem.BSE,
            title=str(title),
            filing_date=str(filing)[:10] if filing else None,
            symbol=(_first(row, "SCRIP_CD", "SYMBOL") and str(_first(row, "SCRIP_CD", "SYMBOL"))) or None,
            isin=isin,
            company_name=_first(row, "COMPANYNAME", "LONGNAME", "COMPANY_NAME"),
            category=str(category) if category else None,
            source_url=f"{BSE_ATTACH_LIVE}{attach}" if attach else _first(row, "NSURL", "URL"),
            file_size_bytes=None,
        )
    except Exception:
        return None
    return meta


def extract_rows(payload) -> list[dict]:
    if isinstance(payload, list):
        return [r for r in payload if isinstance(r, dict)]
    if isinstance(payload, dict):
        for key in ("Table", "table", "data", "Data", "results"):
            value = payload.get(key)
            if isinstance(value, list):
                return [r for r in value if isinstance(r, dict)]
    return []


def fetch_window(client, from_date: date, to_date: date, config: TriageConfig, *, sleep=time.sleep, pace_seconds: float = 2.0):
    records: list[DocumentMetadata] = []
    raw_meta: dict[str, dict] = {}
    page = 1
    while True:
        params = {
            "pageno": page, "strCat": "-1",
            "strPrevDate": from_date.strftime("%Y%m%d"), "strToDate": to_date.strftime("%Y%m%d"),
            "strSearch": "P", "strType": "C", "subcategory": "",
        }
        last_error = None
        for attempt in range(4):
            try:
                response = client.get(BSE_API, params=params)
                if response.status_code == 429 or response.status_code >= 500:
                    raise RuntimeError(f"HTTP {response.status_code}")
                response.raise_for_status()
                payload = response.json()
                break
            except Exception as error:  # bounded retries on 429/5xx/network
                last_error = error
                if attempt < 3:
                    sleep(2 ** attempt)
        else:
            raise RuntimeError(f"BSE page {page} failed: {last_error}")
        rows = extract_rows(payload)
        if not rows:
            break
        for row in rows:
            meta = parse_bse_announcement(row, config)
            if meta is not None:
                records.append(meta)
                raw_meta[meta.doc_id] = row
        if len(rows) < 1:
            break
        page += 1
        sleep(pace_seconds)
    return records, raw_meta


def daterange_chunks(from_date: date, to_date: date, *, chunk_days: int = 7):
    current = from_date
    while current <= to_date:
        end = min(current + timedelta(days=chunk_days - 1), to_date)
        yield current, end
        current = end + timedelta(days=1)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Harvest BSE announcement metadata (no downloads)")
    parser.add_argument("--from-date", required=True)
    parser.add_argument("--to-date", required=True)
    parser.add_argument("--manifest", type=Path, default=Path("data/index/manifest.sqlite3"))
    parser.add_argument("--config", type=Path, default=default_config_path())
    parser.add_argument("--pace-seconds", type=float, default=2.0)
    args = parser.parse_args(argv)
    import httpx

    config = TriageConfig.from_file(args.config)
    from_date = date.fromisoformat(args.from_date)
    to_date = date.fromisoformat(args.to_date)
    headers = {"User-Agent": USER_AGENT, "Referer": "https://www.bseindia.com/corporates/ann.html"}
    total_inserted = total_dup = 0
    with httpx.Client(headers=headers, follow_redirects=True, timeout=60) as client, Manifest(args.manifest) as manifest:
        for chunk_from, chunk_to in daterange_chunks(from_date, to_date):
            records, raw_meta = fetch_window(client, chunk_from, chunk_to, config, pace_seconds=args.pace_seconds)
            stats = manifest.upsert_discovered(records, raw_meta=raw_meta)
            total_inserted += stats.inserted
            total_dup += stats.duplicates
            print(f"{chunk_from}..{chunk_to}: fetched={len(records)} inserted={stats.inserted} skipped_dup={stats.duplicates}")
    print(f"BSE harvest complete: inserted={total_inserted} skipped_dup={total_dup}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
