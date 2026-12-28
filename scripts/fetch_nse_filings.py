"""NSE metadata harvest (F09.3 Stage 1): announcements + RSS + results.

Metadata only — never downloads PDFs. Run AFTER the BSE harvester (A002:
F09.1 first-seen dedup then prefers BSE copies). Jan–Feb 2025 financial
results gap is accepted and reported, not worked around (A004).
"""

from __future__ import annotations

import argparse
import json
import random
import sys
import time
import xml.etree.ElementTree as ET
from datetime import date, datetime, timedelta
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
    for fmt in ("%d-%m-%Y", "%d-%b-%Y", "%Y-%m-%d", "%d-%b-%Y %H:%M:%S", "%d-%m-%Y %H:%M:%S", "%Y-%m-%d %H:%M:%S"):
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
    raw = _first(row, "isin", "ISIN", "sm_isin")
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
            company_name=_first(row, "companyName", "CompanyName", "name", "sm_name"),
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


def seed_cookies(client) -> None:
    """Re-seed NSE session cookies; failure is tolerated (next call retries)."""
    try:
        client.get(NSE_SEED_PAGE, timeout=30)
    except Exception:
        pass


def _status_of(error, response=None) -> int | None:
    if response is not None and getattr(response, "status_code", None) is not None:
        return response.status_code
    status = getattr(error, "status_code", None) or getattr(getattr(error, "response", None), "status_code", None)
    return status


def jittered_delay(seconds: float, *, jitter: float = 0.10, rng=random) -> float:
    """Pacing delay with +/-10% randomness so requests look less robotic."""
    if seconds <= 0:
        return 0.0
    return seconds * rng.uniform(1.0 - jitter, 1.0 + jitter)


def _get_json(client, url, params, *, sleep, pace_seconds, refresh_cookies=None):
    last_error = None
    attempt = 0
    auth_refreshes = 0
    while attempt < 4:
        response = None
        try:
            response = client.get(url, params=params)
            if response.status_code in (401, 403):
                if refresh_cookies is not None and auth_refreshes < 2:
                    auth_refreshes += 1
                    refresh_cookies()
                    continue
                raise RuntimeError(f"HTTP {response.status_code}")
            if response.status_code in (429, 500, 502, 503, 504):
                raise RuntimeError(f"HTTP {response.status_code}")
            response.raise_for_status()
            sleep(jittered_delay(pace_seconds))
            return response.json()
        except Exception as error:
            last_error = error
            if _status_of(error, response) in (401, 403) and refresh_cookies is not None and auth_refreshes < 2:
                auth_refreshes += 1
                refresh_cookies()
                continue
            if attempt < 3:
                sleep(jittered_delay(float(2 ** attempt)))
            attempt += 1
    raise RuntimeError(f"GET {url} failed: {last_error}")


def fetch_announcements(client, from_date: date, to_date: date, config: TriageConfig, *, sleep=time.sleep, pace_seconds: float = 2.5, refresh_cookies=None):
    payload = _get_json(client, NSE_ANNOUNCEMENTS, {
        "index": "equities",
        "from_date": from_date.strftime("%d-%m-%Y"),
        "to_date": to_date.strftime("%d-%m-%Y"),
    }, sleep=sleep, pace_seconds=pace_seconds, refresh_cookies=refresh_cookies)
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


def fetch_rss(client, config: TriageConfig, *, sleep=time.sleep, pace_seconds: float = 2.5):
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


def fetch_results(client, config: TriageConfig, *, sleep=time.sleep, pace_seconds: float = 2.5, refresh_cookies=None):
    """Quarterly results metadata; Jan-Feb 2025 gap accepted (A004)."""
    payload = _get_json(client, NSE_RESULTS, {"index": "equities", "period": "Quarterly"}, sleep=sleep, pace_seconds=pace_seconds, refresh_cookies=refresh_cookies)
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


def daterange_chunks(from_date: date, to_date: date, *, chunk_days: int = 7):
    """Split [from_date, to_date] into consecutive windows of chunk_days days."""
    if chunk_days < 1:
        raise ValueError("chunk_days must be >= 1")
    current = from_date
    while current <= to_date:
        end = min(current + timedelta(days=chunk_days - 1), to_date)
        yield current, end
        current = end + timedelta(days=1)


def build_windows(from_date: date, to_date: date, *, chunk_days: int | None, order: str = "asc"):
    if order not in ("asc", "desc"):
        raise ValueError(f"unknown order: {order!r}")
    if chunk_days is None:
        windows = [(from_date, to_date)]
    else:
        windows = list(daterange_chunks(from_date, to_date, chunk_days=chunk_days))
    return list(reversed(windows)) if order == "desc" else windows


def load_checkpoint(path: Path | None) -> set[tuple[str, str]]:
    done: set[tuple[str, str]] = set()
    if path is None or not path.exists():
        return done
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            entry = json.loads(line)
            done.add((entry["from"], entry["to"]))
        except (json.JSONDecodeError, KeyError, TypeError):
            continue
    return done


def append_checkpoint(path: Path, window_from: date, window_to: date, *, fetched: int, inserted: int, duplicates: int) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    entry = {
        "from": window_from.isoformat(),
        "to": window_to.isoformat(),
        "fetched": fetched,
        "inserted": inserted,
        "skipped_dup": duplicates,
        "completed_at": datetime.now().astimezone().isoformat(timespec="seconds"),
    }
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(entry) + "\n")


ROW_CAP_WARNING = 2000


def _bisect(window_from: date, window_to: date):
    total_days = (window_to - window_from).days + 1
    mid = window_from + timedelta(days=total_days // 2 - 1)
    return (window_from, mid), (mid + timedelta(days=1), window_to)


def run_harvest(client, manifest, config, from_date: date, to_date: date, *, chunk_days: int | None = None, order: str = "asc", checkpoint: Path | None = None, pace_seconds: float = 2.5, include_rss: bool = True, include_results: bool | None = None, min_chunk_days: int = 1, refresh_cookies=None, refresh_every_windows: int = 50, refresh_every_seconds: float = 600.0, row_cap_warning: int = ROW_CAP_WARNING, sleep=time.sleep, monotonic=time.monotonic) -> dict:
    """Harvest announcements window by window; checkpoint completed windows.

    Chunked mode (chunk_days set) is historical: the point-in-time RSS feed
    is skipped and the results endpoint runs only when include_results is
    explicitly True (A017.1/A017.2; default None = legacy-mode behaviour).
    Resilience (F09.5): cookies are re-seeded on 401/403 inside _get_json
    and periodically here; a window that times out / 5xx-fails / hits the
    row-cap warning is bisected down to min_chunk_days, checkpointing
    sub-windows individually and the parent only when both halves succeed.
    A window still failing at min_chunk_days is reported, not checkpointed.
    """
    historical = chunk_days is not None
    if include_results is None:
        include_results = not historical
    if refresh_cookies is None:
        refresh_cookies = lambda: seed_cookies(client)
    windows = build_windows(from_date, to_date, chunk_days=chunk_days, order=order)
    completed = load_checkpoint(checkpoint)
    totals = {"fetched": 0, "inserted": 0, "skipped_dup": 0, "windows_completed": 0, "windows_skipped": 0, "windows_failed": []}
    state = {"attempted": 0, "last_refresh": monotonic()}

    def maybe_periodic_refresh() -> None:
        due_windows = refresh_every_windows and state["attempted"] % refresh_every_windows == 0 and state["attempted"] > 0
        due_seconds = monotonic() - state["last_refresh"] >= refresh_every_seconds
        if due_windows or due_seconds:
            refresh_cookies()
            state["last_refresh"] = monotonic()

    def checkpoint_window(w_from: date, w_to: date, fetched: int, inserted: int, duplicates: int) -> None:
        if checkpoint is not None:
            append_checkpoint(checkpoint, w_from, w_to, fetched=fetched, inserted=inserted, duplicates=duplicates)
        completed.add((w_from.isoformat(), w_to.isoformat()))

    def process_window(w_from: date, w_to: date, *, top_level: bool) -> bool:
        """Fetch one window (bisecting on failure/cap). True iff fully covered."""
        key = (w_from.isoformat(), w_to.isoformat())
        if key in completed:
            if top_level:
                totals["windows_skipped"] += 1
                print(f"window {key[0]}..{key[1]}: skipped (checkpoint)")
            return True
        if top_level:
            maybe_periodic_refresh()
        state["attempted"] += 1
        splittable = historical and (w_to - w_from).days + 1 > max(min_chunk_days, 1)
        try:
            records, raw_meta = fetch_announcements(client, w_from, w_to, config, sleep=sleep, pace_seconds=pace_seconds, refresh_cookies=refresh_cookies)
        except Exception as error:
            if splittable:
                print(f"window {key[0]}..{key[1]}: failed ({error}) — bisecting")
                return bisect_window(w_from, w_to, top_level=top_level)
            totals["windows_failed"].append({"from": key[0], "to": key[1], "error": str(error)})
            print(f"window {key[0]}..{key[1]}: FAILED ({error}) — not checkpointed, will retry on resume")
            return False
        if len(records) >= row_cap_warning:
            print(f"window {key[0]}..{key[1]}: WARNING rows={len(records)} >= {row_cap_warning} (possible cap/truncation)")
            if splittable:
                return bisect_window(w_from, w_to, top_level=top_level)
        stats = manifest.upsert_discovered(records, raw_meta=raw_meta)
        totals["fetched"] += len(records)
        totals["inserted"] += stats.inserted
        totals["skipped_dup"] += stats.duplicates
        if top_level:
            totals["windows_completed"] += 1
        checkpoint_window(w_from, w_to, len(records), stats.inserted, stats.duplicates)
        print(f"window {key[0]}..{key[1]}: fetched={len(records)} inserted={stats.inserted} skipped_dup={stats.duplicates}")
        return True

    def bisect_window(w_from: date, w_to: date, *, top_level: bool) -> bool:
        (a_from, a_to), (b_from, b_to) = _bisect(w_from, w_to)
        halves = [(a_from, a_to), (b_from, b_to)]
        if order == "desc":
            halves.reverse()
        ok = True
        for h_from, h_to in halves:
            if not process_window(h_from, h_to, top_level=False):
                ok = False
        if ok:
            checkpoint_window(w_from, w_to, 0, 0, 0)
            if top_level:
                totals["windows_completed"] += 1
            print(f"window {w_from.isoformat()}..{w_to.isoformat()}: completed via bisection")
        return ok

    for w_from, w_to in windows:
        process_window(w_from, w_to, top_level=True)

    def upsert_batch(label, records, raw_meta) -> None:
        stats = manifest.upsert_discovered(records, raw_meta=raw_meta)
        totals["fetched"] += len(records); totals["inserted"] += stats.inserted; totals["skipped_dup"] += stats.duplicates
        print(f"{label}: fetched={len(records)} inserted={stats.inserted} skipped_dup={stats.duplicates}")

    if not historical and include_rss:
        records, raw_meta = fetch_rss(client, config, sleep=sleep, pace_seconds=pace_seconds)
        upsert_batch("rss", records, raw_meta)
    if include_results:
        records, raw_meta = fetch_results(client, config, sleep=sleep, pace_seconds=pace_seconds, refresh_cookies=refresh_cookies)
        print(RESULTS_GAP_NOTE)
        upsert_batch("results", records, raw_meta)
    return totals


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Harvest NSE filing metadata (no downloads)")
    parser.add_argument("--from-date", required=True)
    parser.add_argument("--to-date", required=True)
    parser.add_argument("--manifest", type=Path, default=Path("data/index/manifest.sqlite3"))
    parser.add_argument("--config", type=Path, default=default_config_path())
    parser.add_argument("--pace-seconds", type=float, default=2.5, help="delay between requests (default 2.5s = 2.0s + 25%%), with 10%% random jitter")
    parser.add_argument("--chunk-days", type=int, default=None, help="split the range into N-day windows (historical mode: RSS skipped, results only with --include-results)")
    parser.add_argument("--order", choices=["asc", "desc"], default="asc")
    parser.add_argument("--checkpoint", type=Path, default=None, help="append-only JSONL of completed windows; completed windows are skipped on re-run")
    parser.add_argument("--skip-rss", action="store_true")
    parser.add_argument("--skip-results", action="store_true")
    parser.add_argument("--include-results", action="store_true", help="in chunked mode, also fetch the (undated) results endpoint once")
    parser.add_argument("--min-chunk-days", type=int, default=1, help="smallest window adaptive bisection may split to (chunked mode)")
    args = parser.parse_args(argv)
    import httpx

    config = TriageConfig.from_file(args.config)
    from_date = date.fromisoformat(args.from_date)
    to_date = date.fromisoformat(args.to_date)
    headers = {"User-Agent": USER_AGENT}
    with httpx.Client(headers=headers, follow_redirects=True, timeout=60) as client, Manifest(args.manifest) as manifest:
        seed_cookies(client)
        totals = run_harvest(
            client, manifest, config, from_date, to_date,
            chunk_days=args.chunk_days, order=args.order, checkpoint=args.checkpoint,
            pace_seconds=args.pace_seconds,
            include_rss=not args.skip_rss,
            include_results=(args.include_results if args.chunk_days is not None else not args.skip_results),
            min_chunk_days=args.min_chunk_days,
        )
    failed = totals["windows_failed"]
    print(f"NSE harvest complete: fetched={totals['fetched']} inserted={totals['inserted']} skipped_dup={totals['skipped_dup']} windows_completed={totals['windows_completed']} windows_skipped={totals['windows_skipped']} windows_failed={len(failed)}")
    for entry in failed:
        print(f"FAILED window {entry['from']}..{entry['to']}: {entry['error']}")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
