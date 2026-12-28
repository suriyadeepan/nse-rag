"""Tier 2/3 metadata harvest + live probes (F09.8). Metadata only.

Modes:
  --probe-only     one small live hit per source, no manifest writes
  --dry-run        fetch + parse, report counts, no writes (default)
  --apply          backup check + writes to real manifest (A001 approved)
Long runs: run inside tmux. Checkpoint JSONL under
data/index/f098-checkpoints/ is the progress record, not stdout.
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
import time
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import requests

from nse_rag.manifest import Manifest
from nse_rag.schema import DocType, SourceSystem
from nse_rag.tier23_harvest import (
    disposition_for,
    extract_links,
    jittered_delay,
    parse_annual_report_row,
    parse_offer_row,
    parse_rating_row,
    parse_sebi_row,
    run_windows,
)

HEADERS = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 Chrome/120 Safari/537.36"}
BACKUP = Path("data/index/manifest.sqlite3.bak-f098-pre-harvest")
CHECKPOINTS = Path("data/index/f098-checkpoints")

SOURCES = {
    "crisil": ("https://www.crisilratings.com/en/home/our-business/ratings/rating-rationale.html", SourceSystem.CRISIL, DocType.CREDIT_RATING),
    "icra": ("https://www.icra.in/Rating/AllRatingRationales", SourceSystem.ICRA, DocType.CREDIT_RATING),
    "care": ("https://www.careratings.com/find-ratings", SourceSystem.CARE, DocType.CREDIT_RATING),
    "ind_ra": ("https://www.indiaratings.co.in/", SourceSystem.IND_RA, DocType.CREDIT_RATING),
    "nse_annual_api": ("https://www.nseindia.com/api/annual-reports?index=equities&openPeriod=Recent", SourceSystem.NSE, DocType.ANNUAL_REPORT),
    "nse_annual_page": ("https://www.nseindia.com/companies-listing/corporate-filings-annual-reports", SourceSystem.NSE, DocType.ANNUAL_REPORT),
    "bse_annual": ("https://www.bseindia.com/corporates/historicalannualreport", SourceSystem.BSE, DocType.ANNUAL_REPORT),
    "sebi_orders": ("https://www.sebi.gov.in/enforcement/orders.html", SourceSystem.SEBI, DocType.SEBI_ORDER),
    "sebi_circulars": ("https://www.sebi.gov.in/legal/master-circulars.html", SourceSystem.SEBI, DocType.SEBI_CIRCULAR),
    "sebi_rhp": ("https://www.sebi.gov.in/sebiweb/home/HomeAction.do?doListing=yes&sid=3&ssid=15&smid=12&src=HomeAction", SourceSystem.SEBI, DocType.IPO_OFFER_DOC),
    "sebi_buyback": ("https://www.sebi.gov.in/sebiweb/home/HomeAction.do?doListing=yes&sid=3&ssid=22&smid=18&src=HomeAction", SourceSystem.SEBI, DocType.IPO_OFFER_DOC),
    "bse_qip": ("https://beta.bseindia.com/corporates/qip.aspx", SourceSystem.BSE, DocType.SPECIAL_SITUATION),
    "bse_soa": ("https://beta.bseindia.com/corporates/soa.aspx", SourceSystem.BSE, DocType.SPECIAL_SITUATION),
}


def load_universe_isins(csv_path: Path) -> set[str]:
    import csv
    isins = set()
    if csv_path.exists():
        for row in csv.DictReader(csv_path.open(encoding="utf-8", errors="ignore")):
            for key in ("ISIN", "isin"):
                if row.get(key):
                    isins.add(str(row[key]).strip().upper())
    return isins


def _get(session, url, *, sleep=time.sleep, pace=2.5, refresh=None):
    last = None
    for attempt in range(4):
        try:
            resp = session.get(url, timeout=30)
            if resp.status_code in (401, 403) and refresh is not None and attempt < 2:
                refresh()
                continue
            if resp.status_code in (429, 500, 502, 503, 504):
                raise RuntimeError(f"HTTP {resp.status_code}")
            resp.raise_for_status()
            sleep(jittered_delay(pace))
            return resp
        except Exception as exc:  # noqa: BLE001
            last = exc
            if attempt < 3:
                sleep(jittered_delay(float(2**attempt), jitter=0.0))
    raise RuntimeError(f"GET {url} failed: {last}")


def probe(session, name, url, *, sleep=time.sleep) -> dict:
    try:
        resp = _get(session, url, sleep=sleep)
        text = resp.text or ""
        links = extract_links(text, url)
        pdfs = [l for l in links if l["url"].casefold().split("?")[0].endswith(".pdf")]
        return {"source": name, "url": url, "status": resp.status_code,
                "content_type": resp.headers.get("content-type", "")[:80],
                "bytes": len(resp.content), "links": len(links), "pdf_links": len(pdfs),
                "sample_links": links[:5], "json_hint": text.lstrip()[:1] in "[{"}
    except Exception as exc:  # noqa: BLE001
        return {"source": name, "url": url, "error": str(exc)}


def records_from_listing(source_name: str, links: list[dict], universe_isins: set[str]):
    records, dispositions = [], {}
    for link in links:
        if (link.get("text") or "").strip().casefold() in ("", "download"):
            link = {**link, "text": link.get("row_text") or link.get("text")}
        url = (link.get("url") or "").casefold().split("?")[0]
        if not url.endswith((".pdf", ".html", ".htm")):
            continue
        if source_name in ("crisil", "icra", "care", "ind_ra"):
            rec = parse_rating_row({"title": link.get("text"), "url": link.get("url"), "date": link.get("row_text", "")}, source_name)
        elif source_name in ("nse_annual_api", "nse_annual_page", "bse_annual"):
            rec = parse_annual_report_row({"title": link.get("text"), "url": link.get("url"), "date": link.get("row_text", "")})
        elif source_name in ("sebi_orders", "sebi_circulars"):
            rec = parse_sebi_row({"title": link.get("text"), "url": link.get("url"), "date": link.get("row_text", "")},
                                 kind="order" if source_name == "sebi_orders" else "circular")
        elif source_name in ("sebi_rhp", "sebi_buyback"):
            rec = parse_offer_row({"title": link.get("text"), "url": link.get("url"), "date": link.get("row_text", "")},
                                  kind="rhp" if source_name == "sebi_rhp" else "buyback")
        else:
            rec = parse_offer_row({"title": link.get("text"), "url": link.get("url"), "date": link.get("row_text", "")},
                                  kind="qip" if source_name == "bse_qip" else "soa",
                                  source_system=SourceSystem.BSE)
        if rec is None:
            continue
        records.append(rec)
        disp = disposition_for(rec, universe_isins=universe_isins)
        if disp:
            dispositions[rec.doc_id] = disp
    return records, dispositions


def harvest_listing(session, manifest, source_name, url, universe_isins, *, max_pages=3, apply=True):
    """Snapshot listing crawl: page 1..max_pages following ?page= style is source-specific;
    here we take the listing page itself (probe-proven shape) and record it as a snapshot."""
    resp = _get(session, url)
    links = extract_links(resp.text, url)
    records, dispositions = records_from_listing(source_name, links, universe_isins)
    return records, dispositions


def _aspnet_form(html: str) -> dict:
    import re as _re
    fields = {}
    for name in ("__VIEWSTATE", "__VIEWSTATEGENERATOR", "__EVENTVALIDATION"):
        m = _re.search(rf'name="{name}"[^>]*value="([^"]*)"', html)
        if m:
            fields[name] = m.group(1)
    return fields


def harvest_bse_paginated(session, url, *, max_pages=5):
    """BSE listing pages are ASP.NET grids: follow Page$N postbacks."""
    import re as _re
    pages = []
    resp = _get(session, url)
    html = resp.text
    pages.append(extract_links(html, url))
    for page in range(2, max_pages + 1):
        fields = _aspnet_form(html)
        if "__VIEWSTATE" not in fields:
            break
        fields.update({
            "__EVENTTARGET": "ctl00$ContentPlaceHolder1$gvData",
            "__EVENTARGUMENT": f"Page${page}",
            "__ASYNCPOST": "false",
        })
        try:
            resp2 = session.post(url, data=fields, timeout=30)
            resp2.raise_for_status()
        except Exception:  # noqa: BLE001 - stop pagination, keep pages already fetched
            break
        time.sleep(jittered_delay(2.5))
        new_html = resp2.text
        if new_html == html or len(new_html) < 100:
            break
        html = new_html
        links = extract_links(html, url)
        pages.append(links)
        if not any(_re.search(r"\.pdf", l["url"], _re.IGNORECASE) for l in links):
            break
    return pages


def weekly_annual(session, manifest, universe_isins, frm: date, to: date, checkpoint: Path, apply=True):
    """NSE annual-reports weekly-window path if API returns dated rows; else snapshot fallback."""
    def fetch_window(wf, wt):
        url = f"https://www.nseindia.com/api/annual-reports?index=equities&from_date={wf.strftime('%d-%m-%Y')}&to_date={wt.strftime('%d-%m-%Y')}"
        resp = _get(session, url)
        try:
            payload = resp.json()
        except ValueError:
            payload = []
        rows = payload if isinstance(payload, list) else payload.get("data", []) if isinstance(payload, dict) else []
        records, raw, disps = [], {}, {}
        for row in rows:
            if not isinstance(row, dict):
                continue
            rec = parse_annual_report_row(row)
            if rec is None:
                continue
            records.append(rec)
            raw[rec.doc_id] = row
            disp = disposition_for(rec, universe_isins=universe_isins)
            if disp:
                disps[rec.doc_id] = disp
        return records, raw, disps

    if not apply:
        records, _, _ = fetch_window(frm, to)
        return {"dry_run_fetched": len(records)}
    return run_windows(manifest, fetch_window, frm, to, checkpoint=checkpoint / "nse_annual_api.jsonl")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--probe-only", action="store_true")
    ap.add_argument("--apply", action="store_true", help="write to real manifest (backup required)")
    ap.add_argument("--source", choices=sorted(SOURCES) + ["all"], default="all")
    ap.add_argument("--manifest", default="data/index/manifest.sqlite3")
    ap.add_argument("--universe", default="data/reference/equity_universe.csv")
    ap.add_argument("--from-date", default="2022-01-01")
    ap.add_argument("--to-date", default="2026-12-28")
    ap.add_argument("--max-pages", type=int, default=5)
    args = ap.parse_args(argv)

    session = requests.Session()
    session.headers.update(HEADERS)
    names = sorted(SOURCES) if args.source == "all" else [args.source]

    if args.probe_only:
        results = [probe(session, n, SOURCES[n][0]) for n in names]
        out = Path("eval/f09.8-probe.json")
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")
        for r in results:
            print(r["source"], r.get("status", r.get("error")), "links=", r.get("links"), "pdfs=", r.get("pdf_links"))
        print(f"wrote {out}")
        return 0

    universe_isins = load_universe_isins(Path(args.universe))
    results = {}
    manifest = Manifest(Path(args.manifest)) if args.apply or Path(args.manifest).exists() else None
    if args.apply and not BACKUP.exists():
        src = Path(args.manifest)
        shutil.copy2(src, BACKUP)
        print(f"backup written: {BACKUP}")
    for name in names:
        url = SOURCES[name][0]
        print(f"harvest {name} ...", flush=True)
        if name == "nse_annual_api":
            summary = weekly_annual(session, manifest, universe_isins,
                                    date.fromisoformat(args.from_date), date.fromisoformat(args.to_date),
                                    CHECKPOINTS, apply=args.apply)
            results[name] = summary
            continue
        p = probe(session, name, url)
        results[name] = {"probe": p}
        if p.get("status") != 200:
            results[name]["blocked"] = True
            continue
        if name in ("bse_qip", "bse_soa"):
            all_links = [l for pg in harvest_bse_paginated(session, url, max_pages=args.max_pages) for l in pg]
        else:
            resp = _get(session, url)
            all_links = extract_links(resp.text, url)
        records, dispositions = records_from_listing(name, all_links, universe_isins)
        results[name]["records"] = len(records)
        if args.apply and manifest is not None:
            stats = manifest.upsert_discovered(records)
            for doc_id, (status, reason) in dispositions.items():
                try:
                    manifest.mark_status(doc_id, status, filter_reason=reason)
                except KeyError:
                    pass
            results[name].update({"inserted": stats.inserted, "duplicates": stats.duplicates})
        print(f"  {name}: records={len(records)} apply={args.apply}", flush=True)
    out = Path("eval/f09.8-harvest-summary.json")
    out.write_text(json.dumps(results, indent=2, default=str) + "\n", encoding="utf-8")
    print(f"wrote {out}")
    if manifest is not None:
        manifest.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
