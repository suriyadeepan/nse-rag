"""NSE metadata harvest (F09.3 Stage 1): announcements + RSS + results.

Metadata only — never downloads PDFs. Run AFTER the BSE harvester (A002:
F09.1 first-seen dedup then prefers BSE copies). Jan–Feb 2025 financial
results gap is accepted and reported, not worked around (A004).
"""

from __future__ import annotations

import argparse
import sys
import time
import xml.etree.ElementTree as ET
from datetime import date, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from nse_rag.manifest import Manifest  # noqa: E402
from nse_rag.schema import DocType, DocumentMetadata, SourceSystem  # noqa: E402
from nse_rag.triage import TriageConfig, default_config_path, map_doc_type  # noqa: E402

NSE_ANNOUNCEMENTS = "https://www.nseindia.com/api/corporate-announcements"
NSE_RESULTS = "https://www.nseindia.com/api/corporates-financial-results"
NSE_RSS = "https://archives.nseindia.com/content/RSS/Online_announcements.xml"
NSE_SEED_PAGE = "https://www.nseindia.in/companies-listing/corporate-filings-announcements"
USER_AGENT = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 Chrome/120 Safari/537.36"
RESULTS_GAP_NOTE = "NSE financial-results coverage gap accepted for Jan-Feb 2025 (A004); announcements RSS still covers the period."


def _first(row: dict, *keys):
    for key in keys:
        value = row.get(key)
        if value not in (None, ""):
            return value
    return None


def nse_date_to_iso(value: str | None) -> str | None:
    if not value:
        return None
    text = str(value).strip()
    for fmt in ("%d-%m-%Y", "%d-%b-%Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(text, fmt).date().isoformat()
        except ValueError:
            continue
    try:  # RSS pubDate is RFC 2822, e.g. "Wed, 05 Nov 2026 10:00:00 +0530"
        from email.utils import parsedate_to_datetime
        return parsedate_to_datetime(text).date().isoformat()
    except Exception:
        return None


def _isin(row: dict):
    raw = _first(row, "isin", "ISIN")
    return str(raw).strip().upper() if raw else None


def parse_nse_announcement(row: dict, config: TriageConfig) -> DocumentMetadata | None:
    symbol = _first(row, "symbol", "Symbol")
    seq = _first(row, "seq_id", "SEQ_ID", "id", "seq_no")
    desc = _first(row, "desc", "description", "title") or "NSE announcement"
    category = _first(row, "attchmntText", "category", "subject", "desc")
    attach = _first(row, "attchmntFile", "attachment", "file")
    url = None
    if attach:
        url = str(attach) if str(attach).startswith("http") else f"https://www.nseindia.in/{str(attach).lstrip('/')}"
    doc_id = f"nse:{seq}" if seq else f"nse:{symbol}:{nse_date_to_iso(str(_first(row, 'an_dt', 'date', 'broadcastDate') or ''))}:{desc}"
    try:
        return DocumentMetadata(
            doc_id=doc_id,
            doc_type=map_doc_type(str(category) if category else None, str(desc), config) or DocType.REG30_EVENT,
            source_system=SourceSystem.NSE,
            title=str(desc),
            filing_date=nse_date_to_iso(str(_first(row, "an_dt", "date", "broadcastDate") or "")),
            symbol=str(symbol) if symbol else None,
            isin=_isin(row),
            company_name=_first(row, "companyName", "CompanyName", "name"),
            category=str(category) if category else None,
            source_url=url or _first(row, "url", "link"),
        )
    except Exception:
        return None


def parse_rss(xml_text: str) -> list[dict]:
    items = []
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError:
        return items
    for item in root.iter("item"):
        def text(tag):
            el = item.find(tag)
            return el.text.strip() if el is not None and el.text else None
        items.append({
            "title": text("title"), "link": text("link"),
            "description": text("description"), "pubDate": text("pubDate"),
        })
    return items


def parse_rss_item(item: dict, config: TriageConfig) -> DocumentMetadata | None:
    title = item.get("title") or "NSE RSS announcement"
    try:
        return DocumentMetadata(
            doc_id=f"nse-rss:{item.get('link') or title}",
            doc_type=map_doc_type(None, str(title), config) or DocType.REG30_EVENT,
            source_system=SourceSystem.NSE,
            title=str(title),
            filing_date=nse_date_to_iso(item.get("pubDate")),
            category="rss_announcement",
            source_url=item.get("link"),
        )
    except Exception:
        return None


def _get_json(client, url, params, *, sleep, pace_seconds):
    last_error = None
    for attempt in range(4):
        try:
            response = client.get(url, params=params)
            if response.status_code in (429, 500, 502, 503, 504):
                raise RuntimeError(f"HTTP {response.status_code}")
            response.raise_for_status()
            sleep(pace_seconds)
            return response.json()
        except Exception as error:
            last_error = error
            if attempt < 3:
                sleep(2 ** attempt)
    raise RuntimeError(f"GET {url} failed: {last_error}")


def fetch_announcements(client, from_date: date, to_date: date, config: TriageConfig, *, sleep=time.sleep, pace_seconds: float = 2.0):
    payload = _get_json(client, NSE_ANNOUNCEMENTS, {
        "index": "equities",
        "from_date": from_date.strftime("%d-%m-%Y"),
        "to_date": to_date.strftime("%d-%m-%Y"),
    }, sleep=sleep, pace_seconds=pace_seconds)
    rows = payload if isinstance(payload, list) else []
    records, raw_meta = [], {}
    for row in rows:
        if not isinstance(row, dict):
            continue
        meta = parse_nse_announcement(row, config)
        if meta is not None:
            records.append(meta)
            raw_meta[meta.doc_id] = row
    return records, raw_meta


def fetch_rss(client, config: TriageConfig, *, sleep=time.sleep, pace_seconds: float = 2.0):
    response = client.get(NSE_RSS)
    response.raise_for_status()
    sleep(pace_seconds)
    records, raw_meta = [], {}
    for item in parse_rss(response.text):
        meta = parse_rss_item(item, config)
        if meta is not None:
            records.append(meta)
            raw_meta[meta.doc_id] = item
    return records, raw_meta


def fetch_results(client, config: TriageConfig, *, sleep=time.sleep, pace_seconds: float = 2.0):
    """Quarterly results metadata; Jan-Feb 2025 gap accepted (A004)."""
    payload = _get_json(client, NSE_RESULTS, {"index": "equities", "period": "Quarterly"}, sleep=sleep, pace_seconds=pace_seconds)
    rows = payload if isinstance(payload, list) else []
    records, raw_meta = [], {}
    for row in rows:
        if not isinstance(row, dict):
            continue
        meta = parse_nse_announcement(row, config)
        if meta is None:
            continue
        meta = meta.model_copy(update={"doc_type": DocType.FINANCIAL_RESULT, "category": "financial results"})
        records.append(meta)
        raw_meta[meta.doc_id] = row
    return records, raw_meta


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Harvest NSE filing metadata (no downloads)")
    parser.add_argument("--from-date", required=True)
    parser.add_argument("--to-date", required=True)
    parser.add_argument("--manifest", type=Path, default=Path("data/index/manifest.sqlite3"))
    parser.add_argument("--config", type=Path, default=default_config_path())
    parser.add_argument("--pace-seconds", type=float, default=2.0)
    parser.add_argument("--skip-rss", action="store_true")
    parser.add_argument("--skip-results", action="store_true")
    args = parser.parse_args(argv)
    import httpx

    config = TriageConfig.from_file(args.config)
    from_date = date.fromisoformat(args.from_date)
    to_date = date.fromisoformat(args.to_date)
    headers = {"User-Agent": USER_AGENT}
    totals = {"inserted": 0, "skipped_dup": 0}
    with httpx.Client(headers=headers, follow_redirects=True, timeout=60) as client, Manifest(args.manifest) as manifest:
        client.get(NSE_SEED_PAGE, timeout=30)  # seed cookies (tolerated failure)
        batches = []
        batches.append(fetch_announcements(client, from_date, to_date, config, pace_seconds=args.pace_seconds))
        if not args.skip_rss:
            batches.append(fetch_rss(client, config, pace_seconds=args.pace_seconds))
        if not args.skip_results:
            batches.append(fetch_results(client, config, pace_seconds=args.pace_seconds))
            print(RESULTS_GAP_NOTE)
        for records, raw_meta in batches:
            stats = manifest.upsert_discovered(records, raw_meta=raw_meta)
            totals["inserted"] += stats.inserted
            totals["skipped_dup"] += stats.duplicates
            print(f"batch: fetched={len(records)} inserted={stats.inserted} skipped_dup={stats.duplicates}")
    print(f"NSE harvest complete: inserted={totals['inserted']} skipped_dup={totals['skipped_dup']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
