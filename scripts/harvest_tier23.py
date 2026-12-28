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
import re
import shutil
import sys
import time
from datetime import date
from pathlib import Path
from urllib.parse import quote, unquote

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import requests

from nse_rag.manifest import Manifest
from nse_rag.schema import DocType, SourceSystem
from nse_rag.tier23_harvest import (
    append_checkpoint,
    disposition_for,
    extract_links,
    jittered_delay,
    load_checkpoint,
    norm_text,
    parse_annual_report_row,
    parse_icra_fragment,
    parse_offer_row,
    parse_rating_row,
    parse_sebi_listing_fragment,
    parse_sebi_listing_row,
    parse_sebi_order_row,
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
    "nse_annual_api": ("https://www.nseindia.com/api/annual-reports?index=cm&symbol=SBIN", SourceSystem.NSE, DocType.ANNUAL_REPORT),
    "nse_annual_page": ("https://www.nseindia.com/companies-listing/corporate-filings-annual-reports", SourceSystem.NSE, DocType.ANNUAL_REPORT),
    "bse_annual": ("https://www.bseindia.com/corporates/historicalannualreport", SourceSystem.BSE, DocType.ANNUAL_REPORT),
    "sebi_orders": ("https://www.sebi.gov.in/enforcement/orders.html", SourceSystem.SEBI, DocType.SEBI_ORDER),
    "sebi_circulars": ("https://www.sebi.gov.in/legal/master-circulars.html", SourceSystem.SEBI, DocType.SEBI_CIRCULAR),
    "sebi_buyback": ("https://www.sebi.gov.in/sebiweb/home/HomeAction.do?doListing=yes&sid=3&ssid=22&smid=18&src=HomeAction", SourceSystem.SEBI, DocType.IPO_OFFER_DOC),
    "sebi_drhp": ("https://www.sebi.gov.in/sebiweb/home/HomeAction.do?doListing=yes&sid=3&ssid=15&smid=10&src=HomeAction", SourceSystem.SEBI, DocType.IPO_OFFER_DOC),
    "sebi_rhp": ("https://www.sebi.gov.in/sebiweb/home/HomeAction.do?doListing=yes&sid=3&ssid=15&smid=11&src=HomeAction", SourceSystem.SEBI, DocType.IPO_OFFER_DOC),
    "sebi_final_offer": ("https://www.sebi.gov.in/sebiweb/home/HomeAction.do?doListing=yes&sid=3&ssid=15&smid=12&src=HomeAction", SourceSystem.SEBI, DocType.IPO_OFFER_DOC),
    "sebi_other_docs": ("https://www.sebi.gov.in/sebiweb/home/HomeAction.do?doListing=yes&sid=3&ssid=15&smid=78&src=HomeAction", SourceSystem.SEBI, DocType.SPECIAL_SITUATION),
    "sebi_master_circular": ("https://www.sebi.gov.in/sebiweb/home/HomeAction.do?doListing=yes&sid=1&ssid=6&smid=0&src=HomeAction", SourceSystem.SEBI, DocType.SEBI_CIRCULAR),
    "sebi_circular": ("https://www.sebi.gov.in/sebiweb/home/HomeAction.do?doListing=yes&sid=1&ssid=7&smid=0&src=HomeAction", SourceSystem.SEBI, DocType.SEBI_CIRCULAR),
    "bse_qip": ("https://beta.bseindia.com/corporates/qip.aspx", SourceSystem.BSE, DocType.SPECIAL_SITUATION),
    "bse_soa": ("https://beta.bseindia.com/corporates/soa.aspx", SourceSystem.BSE, DocType.SPECIAL_SITUATION),
}


def load_universe_isins(csv_path: Path) -> set[str]:
    import csv
    isins = set()
    if csv_path.exists():
        lines = [l for l in csv_path.open(encoding="utf-8", errors="ignore") if not l.startswith("#")]
        for row in csv.DictReader(lines):
            for key in ("ISIN", "isin"):
                if row.get(key):
                    isins.add(str(row[key]).strip().upper())
    return isins


def load_universe_map(csv_path: Path) -> dict:
    """Normalized company_name -> (symbol, isin), plus the ISIN set."""
    import csv as _csv
    isins: set[str] = set()
    by_name: dict[str, tuple[str, str]] = {}
    if csv_path.exists():
        for row in _csv.DictReader([l for l in csv_path.open(encoding="utf-8", errors="ignore") if not l.startswith("#")]):
            isin = str(row.get("isin") or "").strip().upper()
            symbol = str(row.get("symbol") or "").strip().upper()
            name = norm_text(row.get("company_name") or "")
            if isin:
                isins.add(isin)
            if name and isin:
                by_name[name] = (symbol, isin)
    return {"isins": isins, "by_name": by_name}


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
    """All ASP.NET hidden fields + the Comp search box / submit button when present.

    Live-verified 2026-12-28: postback without Comp/submit fields is silently
    ignored by beta.bseindia.com (page 1 re-rendered); with them Page$N works,
    and Page$N can be posted directly from page 1's viewstate (enables resume
    without walking the chain)."""
    import re as _re
    fields = {}
    for m in _re.finditer(r'name="(__[^"]+)"[^>]*value="([^"]*)"', html):
        fields[m.group(1)] = m.group(2)
    for extra in ("Comp", "submit"):
        if f'name="{extra}"' in html:
            fields[extra] = "" if extra == "Comp" else "Submit"
    return fields


def _bse_post_page(session, url, html, page_no, *, sleep=time.sleep):
    fields = _aspnet_form(html)
    if "__VIEWSTATE" not in fields:
        raise RuntimeError("no __VIEWSTATE in listing page")
    fields.update({
        "__EVENTTARGET": "ctl00$ContentPlaceHolder1$gvData",
        "__EVENTARGUMENT": f"Page${page_no}",
    })
    resp = session.post(url, data=fields, headers={"Referer": url}, timeout=30)
    resp.raise_for_status()
    sleep(jittered_delay(2.5))
    return resp.text


def harvest_bse_listing(session, manifest, source_name, url, universe_isins, *, checkpoint_dir=CHECKPOINTS, apply=True, sleep=time.sleep):
    """Full ASP.NET GridView listing crawl (BSE QIP / Schemes of Arrangement), checkpointed per page.

    Pages are posted directly by number (Page$N from any page's viewstate);
    crawl ends when a page yields no new PDF URLs (GridView clamps out-of-range
    pages to the last page). Checkpoint lines store the page's PDF URLs so a
    resumed run can skip completed pages without refetching them."""
    prefix = "bse-qip" if source_name == "bse_qip" else "bse-soa"
    checkpoint = checkpoint_dir / f"{prefix}.jsonl"
    done: dict[str, dict] = {}
    if checkpoint.exists():
        for line in checkpoint.read_text(encoding="utf-8").splitlines():
            if line.strip():
                row = json.loads(line)
                done[row["key"]] = row
    summary = {"pages_done": 0, "records": 0, "inserted": 0, "duplicates": 0, "failed_pages": []}
    seen_urls: set[str] = set()
    html = _get(session, url, sleep=sleep).text
    current_page = 1  # page `html` belongs to; GridView pager windows limit direct jumps
    page_no = 1
    while page_no <= 500:
        key = f"{prefix}:p{page_no}"
        if f"{prefix}:end" in done:
            break  # terminal page already proven on a previous run; pages are contiguous from 1
        if key in done:
            seen_urls.update(done[key].get("urls") or [])
            summary["pages_done"] += 1
            page_no += 1
            continue
        if page_no == 1:
            page_html = html
        else:
            window = sorted({int(m) for m in re.findall(r"Page\$(\d+)", html)})
            if window and page_no not in window:
                if page_no == current_page + 1 and max(window) < page_no:
                    append_checkpoint(checkpoint, f"{prefix}:end", last_page=current_page)
                    break  # current page is the last page (pager offers nothing beyond it)
                hop = max(window) if page_no > max(window) else min(window)
                try:
                    html = _bse_post_page(session, url, html, hop, sleep=sleep)
                except Exception as exc:  # noqa: BLE001
                    summary["failed_pages"].append({"page": hop, "error": str(exc)})
                    print(f"{prefix} FAILED hop p{hop}: {exc}", flush=True)
                    return summary
                current_page = hop
                continue  # re-evaluate target page against the new pager window (hop page itself is checkpointed or will be targeted next if incomplete and < page_no handled by window check)
            try:
                page_html = _bse_post_page(session, url, html, page_no, sleep=sleep)
            except requests.exceptions.HTTPError as exc:
                if exc.response is not None and exc.response.status_code == 404 and page_no == current_page + 1:
                    append_checkpoint(checkpoint, f"{prefix}:end", last_page=current_page)
                    break  # beyond-last-page postback -> 404 (verified live on bse_qip p25)
                summary["failed_pages"].append({"page": page_no, "error": str(exc)})
                print(f"{prefix} FAILED p{page_no}: {exc}", flush=True)
                return summary
            except Exception as exc:  # noqa: BLE001
                summary["failed_pages"].append({"page": page_no, "error": str(exc)})
                print(f"{prefix} FAILED p{page_no}: {exc}", flush=True)
                return summary
        html = page_html
        current_page = page_no
        links = extract_links(page_html, url)
        pdf_urls = sorted({l["url"] for l in links if l["url"].casefold().split("?")[0].endswith(".pdf")})
        if not pdf_urls:
            break
        if set(pdf_urls) <= seen_urls:
            append_checkpoint(checkpoint, f"{prefix}:end", last_page=page_no - 1)
            break
        records, dispositions = records_from_listing(source_name, links, universe_isins)
        stats = manifest.upsert_discovered(records) if (apply and manifest is not None) else None
        if stats:
            summary["inserted"] += stats.inserted
            summary["duplicates"] += stats.duplicates
            for doc_id, (status, reason) in dispositions.items():
                try:
                    manifest.mark_status(doc_id, status, filter_reason=reason)
                except KeyError:
                    pass
        summary["records"] += len(records)
        summary["pages_done"] += 1
        append_checkpoint(checkpoint, key, fetched=len(links), kept=len(records),
                          inserted=stats.inserted if stats else 0,
                          duplicates=stats.duplicates if stats else 0, urls=pdf_urls)
        seen_urls.update(pdf_urls)
        page_no += 1
    print(f"{prefix}: pages={summary['pages_done']} records={summary['records']} inserted={summary['inserted']} duplicates={summary['duplicates']} failed={summary['failed_pages']}", flush=True)
    return summary


# SEBI enforcement orders (F09.8): server-rendered listing + POST pager.
# API discovered 2026-12-28 in /js/entry.js searchFormNewsList():
#   POST https://www.sebi.gov.in/sebiweb/ajax/home/getnewslistinfo.jsp
#   params: nextValue, next=n, doDirect=<0-based page>, sid=2, ssid=9, smid=<cat>
# Response: HTML fragments split by #@#, hidden totalpage, 25 rows/page.
SEBI_API = "https://www.sebi.gov.in/sebiweb/ajax/home/getnewslistinfo.jsp"
SEBI_CATEGORIES = {
    1: "Orders of SAT",
    2: "Orders of Chairperson/Members",
    3: "Settlement Orders passed by the Board",
    146: "Settlement Orders passed by the Tribunal or Court",
    4: "Orders of AA under the RTI Act",
    5: "Orders of Corporatisation / Demutualisation Scheme",
    6: "Orders of AO",
    7: "Orders of Courts",
    77: "Orders Of Special Courts",
    133: "Orders of ED / CGM (Quasi-Judicial Authorities)",
    138: "Orders under Regulation 30A of the SEBI (Intermediaries) Regulations, 2008",
}
SEBI_PRE_BACKUP = Path("data/index/manifest.sqlite3.bak-f098-pre-sebi-orders")


def sebi_fetch_page(session, smid: int, page_index: int, *, sleep=time.sleep, date_from=None, date_to=None, sid=2, ssid=9):
    data = {
        "nextValue": str(page_index), "next": "n", "search": "",
        "fromDate": date_from.strftime("%d-%m-%Y") if date_from else "",
        "toDate": date_to.strftime("%d-%m-%Y") if date_to else "",
        "fromYear": "", "toYear": "",
        "deptId": "", "sid": str(sid), "ssid": str(ssid), "smid": str(smid),
        "ssidhidden": str(ssid), "intmid": "-1", "sText": "", "ssText": "", "smText": "",
        "doDirect": str(page_index),
    }
    last = None
    for attempt in range(4):
        try:
            resp = session.post(SEBI_API, data=data, timeout=30, headers={
                "Referer": f"https://www.sebi.gov.in/sebiweb/home/HomeAction.do?doListing=yes&sid={sid}&ssid={ssid}&smid={smid}&src=HomeAction",
                "Origin": "https://www.sebi.gov.in",
                "Content-Type": "application/x-www-form-urlencoded",
            })
            if resp.status_code in (429, 500, 502, 503, 504):
                raise RuntimeError(f"HTTP {resp.status_code}")
            resp.raise_for_status()
            sleep(jittered_delay(2.5))
            return resp.text
        except Exception as exc:  # noqa: BLE001
            last = exc
            if attempt < 3:
                sleep(jittered_delay(float(2**attempt), jitter=0.0))
    raise RuntimeError(f"SEBI page sid={sid} ssid={ssid} smid={smid} p={page_index} failed: {last}")


def harvest_sebi_orders(session, manifest, universe_isins, *, smids=None, max_pages=None,
                        checkpoint_dir=CHECKPOINTS, apply=True, sleep=time.sleep, date_from=None, date_to=None) -> dict:
    """Exhaust SEBI enforcement-order listings page by page (checkpointed).

    Detail-page URLs are stored as source_url (html); the PDF itself is
    embedded in the detail page iframe and is resolved at download time,
    never fetched here (metadata only, F09.8 scope).
    """
    if date_from:
        ck_name = f"sebi_orders_{date_from.isoformat()}_{date_to.isoformat() if date_to else 'open'}.jsonl"
    else:
        ck_name = "sebi_orders.jsonl"
    checkpoint = checkpoint_dir / ck_name
    done = load_checkpoint(checkpoint)
    known_totals: dict[int, int] = {}
    if checkpoint.exists():
        for line in checkpoint.read_text(encoding="utf-8").splitlines():
            try:
                entry = json.loads(line)
            except Exception:  # noqa: BLE001, S112 - skip corrupt checkpoint line
                continue
            key_parts = str(entry.get("key", "")).split(":")
            if len(key_parts) >= 2 and entry.get("total_pages"):
                try:
                    known_totals[int(key_parts[1])] = int(entry["total_pages"])
                except ValueError:
                    pass
    summary = {"categories": {}, "inserted": 0, "duplicates": 0}
    if apply and manifest is not None and not SEBI_PRE_BACKUP.exists():
        shutil.copy2(manifest.path, SEBI_PRE_BACKUP)
        print(f"backup written: {SEBI_PRE_BACKUP}", flush=True)
    for smid, label in SEBI_CATEGORIES.items():
        if smids and smid not in smids:
            continue
        cat = {"label": label, "pages_done": 0, "records": 0, "failed_pages": []}
        total_pages = known_totals.get(smid)
        page = 0
        while True:
            if max_pages is not None and page >= max_pages:
                break
            key = f"sebi-orders:{smid}:p{page}"
            if key in done:
                page += 1
                if total_pages is not None and page >= total_pages:
                    break
                continue
            try:
                fragment = sebi_fetch_page(session, smid, page, sleep=sleep, date_from=date_from, date_to=date_to)
            except Exception as exc:  # noqa: BLE001 - record gap, never mark complete
                cat["failed_pages"].append({"page": page, "error": str(exc)})
                break
            rows, tp, tr = parse_sebi_listing_fragment(fragment)
            if tp:
                total_pages = tp
            cat["total_pages"] = total_pages
            cat["total_records_reported"] = tr
            if not rows and page > 0:
                append_checkpoint(checkpoint, key, fetched=0, inserted=0, duplicates=0, empty_stop=True)
                break
            records, raw, disps = [], {}, {}
            dropped_old = 0
            for row in rows:
                rec = parse_sebi_order_row(row, category_label=label)
                if rec is None:
                    continue
                if date_from is not None and rec.filing_date is not None and rec.filing_date < date_from:
                    dropped_old += 1
                    continue
                records.append(rec)
                raw[rec.doc_id] = row
                disp = disposition_for(rec, universe_isins=universe_isins)
                if disp:
                    disps[rec.doc_id] = disp
            stats = manifest.upsert_discovered(records, raw_meta=raw) if (apply and manifest is not None) else None
            if stats:
                summary["inserted"] += stats.inserted
                summary["duplicates"] += stats.duplicates
                for doc_id, (status, reason) in disps.items():
                    try:
                        manifest.mark_status(doc_id, status, filter_reason=reason)
                    except KeyError:
                        pass
            cat["dropped_pre_window"] = cat.get("dropped_pre_window", 0) + dropped_old
            append_checkpoint(checkpoint, key, fetched=len(records), dropped_pre_window=dropped_old,
                              inserted=stats.inserted if stats else 0,
                              duplicates=stats.duplicates if stats else 0,
                              total_pages=total_pages, total_records=tr)
            done.add(key)
            cat["pages_done"] += 1
            cat["records"] += len(records)
            page += 1
            if total_pages is not None and page >= total_pages:
                break
            if not rows:
                break
        summary["categories"][str(smid)] = cat
        print(f"sebi smid={smid} ({label}): pages={cat['pages_done']} records={cat['records']} total={cat.get('total_records_reported')} failed={cat['failed_pages']}", flush=True)
    return summary


# SEBI public issues + buybacks (same getnewslistinfo API, sid=3).
# Portal labels (live-verified 2026-12-28): smid=10 DRHP, 11 RHP w/ ROC,
# 12 Final Offer Docs w/ ROC, 78 Other Documents; buyback sid=3/ssid=22/smid=18.
SEBI_GENERIC_LISTINGS = {
    "sebi_drhp": {"sid": 3, "ssid": 15, "smid": 10, "label": "Draft Offer Documents filed with SEBI", "kind": "drhp", "doc_type": DocType.IPO_OFFER_DOC},
    "sebi_rhp": {"sid": 3, "ssid": 15, "smid": 11, "label": "Red Herring Documents filed with ROC", "kind": "rhp", "doc_type": DocType.IPO_OFFER_DOC},
    "sebi_final_offer": {"sid": 3, "ssid": 15, "smid": 12, "label": "Final Offer Documents filed with ROC", "kind": "final_offer", "doc_type": DocType.IPO_OFFER_DOC},
    "sebi_other_docs": {"sid": 3, "ssid": 15, "smid": 78, "label": "Other Documents", "kind": "other_doc", "doc_type": DocType.SPECIAL_SITUATION},
    "sebi_buyback": {"sid": 3, "ssid": 22, "smid": 18, "label": "Buyback Letters of Offer", "kind": "buyback", "doc_type": DocType.SPECIAL_SITUATION},
    "sebi_master_circular": {"sid": 1, "ssid": 6, "smid": 0, "label": "Master Circulars", "kind": "master_circular", "doc_type": DocType.SEBI_CIRCULAR},
    "sebi_circular": {"sid": 1, "ssid": 7, "smid": 0, "label": "Circulars", "kind": "circular", "doc_type": DocType.SEBI_CIRCULAR},
}


def harvest_sebi_generic(session, manifest, universe_isins, listing_key, cfg, *, date_from=None,
                         date_to=None, checkpoint_dir=CHECKPOINTS, apply=True, sleep=time.sleep) -> dict:
    tag = f"{date_from.isoformat()}_{date_to.isoformat()}" if date_from else "open"
    checkpoint = checkpoint_dir / f"sebi_{listing_key}_{tag}.jsonl"
    done = load_checkpoint(checkpoint)
    known_total = None
    if checkpoint.exists():
        for line in checkpoint.read_text(encoding="utf-8").splitlines():
            try:
                e = json.loads(line)
                if e.get("total_pages"):
                    known_total = int(e["total_pages"])
            except Exception:  # noqa: BLE001, S112
                continue
    cat = {"label": cfg["label"], "pages_done": 0, "records": 0, "dropped_pre_window": 0, "failed_pages": []}
    total_pages = known_total
    page = 0
    while True:
        key = f"{listing_key}:p{page}"
        if key in done:
            page += 1
            if total_pages is not None and page >= total_pages:
                break
            continue
        try:
            fragment = sebi_fetch_page(session, cfg["smid"], page, sleep=sleep,
                                       date_from=date_from, date_to=date_to,
                                       sid=cfg["sid"], ssid=cfg["ssid"])
        except Exception as exc:  # noqa: BLE001
            cat["failed_pages"].append({"page": page, "error": str(exc)})
            break
        rows, tp, tr = parse_sebi_listing_fragment(fragment)
        if tp:
            total_pages = tp
        cat["total_pages"] = total_pages
        cat["total_records_reported"] = tr
        records, raw, disps = [], {}, {}
        for row in rows:
            rec = parse_sebi_listing_row(row, kind=cfg["kind"], category_label=cfg["label"],
                                         doc_type=cfg["doc_type"], source_system=SourceSystem.SEBI)
            if rec is None:
                continue
            if date_from is not None and rec.filing_date is not None and rec.filing_date < date_from:
                cat["dropped_pre_window"] += 1
                continue
            records.append(rec)
            raw[rec.doc_id] = row
            disp = disposition_for(rec, universe_isins=universe_isins)
            if disp:
                disps[rec.doc_id] = disp
        stats = manifest.upsert_discovered(records, raw_meta=raw) if (apply and manifest is not None) else None
        if stats:
            for doc_id, (status, reason) in disps.items():
                try:
                    manifest.mark_status(doc_id, status, filter_reason=reason)
                except KeyError:
                    pass
        append_checkpoint(checkpoint, key, fetched=len(records),
                          inserted=stats.inserted if stats else 0,
                          duplicates=stats.duplicates if stats else 0,
                          total_pages=total_pages, total_records=tr)
        done.add(key)
        cat["pages_done"] += 1
        cat["records"] += len(records)
        page += 1
        if total_pages is not None and page >= total_pages:
            break
        if not rows:
            break
    print(f"{listing_key}: pages={cat['pages_done']} records={cat['records']} total={cat.get('total_records_reported')} failed={cat['failed_pages']}", flush=True)
    return cat


# CRISIL rating rationales (F09.8): AEM JSON endpoint discovered 2026-12-28
# in ratingresultlisting clientlib JS:
#   GET /content/crisilratings/en/home/our-business/ratings/rating-rationale/_jcr_content/wrapper_100_par/ratingresultlisting.results.json?cmd=RR&start=&limit=&filters={}
# Response {"docs":[...], "numFound": N}; detail page company-factsheet.html?prId=<id>.
CRISIL_API = ("https://www.crisilratings.com/content/crisilratings/en/home/our-business/ratings/"
              "rating-rationale/_jcr_content/wrapper_100_par/ratingresultlisting.results.json")
CRISIL_DETAIL = "https://www.crisilratings.com/en/home/our-business/ratings/company-factsheet.html?prId={}"


def crisil_fetch_page(session, start: int, limit: int, *, sleep=time.sleep):
    last = None
    for attempt in range(4):
        try:
            resp = session.get(CRISIL_API, params={"cmd": "RR", "start": start, "limit": start + limit, "filters": "{}"}, timeout=30)  # CRISIL: limit = end index, verified live 2026-12-28
            if resp.status_code in (429, 500, 502, 503, 504):
                raise RuntimeError(f"HTTP {resp.status_code}")
            resp.raise_for_status()
            sleep(jittered_delay(2.5))
            return resp.json()
        except Exception as exc:  # noqa: BLE001
            last = exc
            if attempt < 3:
                sleep(jittered_delay(float(2**attempt), jitter=0.0))
    raise RuntimeError(f"CRISIL page start={start} failed: {last}")


def harvest_crisil(session, manifest, universe, *, date_from=None, checkpoint_dir=CHECKPOINTS, apply=True, sleep=time.sleep, limit=100):
    checkpoint = checkpoint_dir / "crisil_rr.jsonl"
    done = load_checkpoint(checkpoint)
    by_name, isins = universe.get("by_name", {}), universe.get("isins", set())
    summary = {"pages_done": 0, "records": 0, "inserted": 0, "duplicates": 0,
               "dropped_pre_window": 0, "failed_pages": [], "num_found": None}
    page = 0
    while True:
        key = f"crisil-rr:p{page}"
        if key in done:
            page += 1
            continue
        start = page * limit
        try:
            payload = crisil_fetch_page(session, start, limit, sleep=sleep)
        except Exception as exc:  # noqa: BLE001
            summary["failed_pages"].append({"page": page, "error": str(exc)})
            break
        docs = payload.get("docs") or []
        total = payload.get("numFound")
        summary["num_found"] = total
        records, raw, disps = [], {}, {}
        page_dates = []
        for doc in docs:
            if not isinstance(doc, dict):
                continue
            symbol, isin = by_name.get(norm_text(doc.get("companyName") or ""), (None, None))
            rec = parse_rating_row(
                {"title": doc.get("heading"), "url": CRISIL_DETAIL.format(doc.get("prId")),
                 "date": doc.get("ratingDate"), "source_id": doc.get("prId")},
                "crisil", symbol=symbol, isin=isin)
            if rec is None:
                continue
            if rec.filing_date:
                page_dates.append(rec.filing_date)
            if date_from is not None and rec.filing_date is not None and rec.filing_date < date_from:
                summary["dropped_pre_window"] += 1
                continue
            records.append(rec)
            raw[rec.doc_id] = doc
            disp = disposition_for(rec, universe_isins=isins)
            if disp:
                disps[rec.doc_id] = disp
        stats = manifest.upsert_discovered(records, raw_meta=raw) if (apply and manifest is not None) else None
        if stats:
            summary["inserted"] += stats.inserted
            summary["duplicates"] += stats.duplicates
            for doc_id, (status, reason) in disps.items():
                try:
                    manifest.mark_status(doc_id, status, filter_reason=reason)
                except KeyError:
                    pass
        summary["records"] += len(records)
        summary["pages_done"] += 1
        append_checkpoint(checkpoint, key, fetched=len(records), inserted=stats.inserted if stats else 0,
                          duplicates=stats.duplicates if stats else 0, num_found=total,
                          dropped_pre_window=summary["dropped_pre_window"])
        done.add(key)
        page += 1
        if not docs:
            break
        if total is not None and page * limit >= total:
            break
        # descending listing: a page entirely before the window ends the crawl
        if date_from is not None and page_dates and max(page_dates) < date_from:
            break
    print(f"crisil: pages={summary['pages_done']} records={summary['records']} inserted={summary['inserted']} "
          f"dropped_pre_window={summary['dropped_pre_window']} num_found={summary['num_found']} failed={summary['failed_pages']}", flush=True)
    return summary


# ICRA rating rationales (F09.8): ASP.NET POST endpoint discovered 2026-12-28
# in AllRatingRationales inline JS (getRatinalData):
#   GET  /Rating/AllRatingRationales -> __RequestVerificationToken (cookie session)
#   POST /Rating/GetAllRatingRational?page=N&type=IsESR|IsSF
#        data: token, CompanyName, FromDate/ToDate (MM/DD/YYYY), RatingCategoryName
# HTML rows: Date | Sector | title link (/Rationale/ShowRationaleReport?Id=)
#   | BankFacilities?CompanyId=&CompanyName= | PDF (/Rating/GetRationalReportFilePdf?Id=)
# 10 rows/page per list type; server-side date filter verified live
# (Jan-2020 window returns Jan-2020 dates only, ~1.2s/page).
ICRA_PAGE = "https://www.icra.in/Rating/AllRatingRationales"
ICRA_API = "https://www.icra.in/Rating/GetAllRatingRational"
ICRA_PAGE_SIZE = 10


def icra_get_token(session) -> str:
    resp = session.get(ICRA_PAGE, timeout=30)
    resp.raise_for_status()
    match = re.search(r'name="__RequestVerificationToken"[^>]*value="([^"]+)"', resp.text)
    if not match:
        raise RuntimeError("ICRA page has no __RequestVerificationToken")
    return match.group(1)


def icra_fetch_page(session, page_no: int, list_type: str, frm: date, to: date, *, sleep=time.sleep, holder=None):
    holder = holder if holder is not None else {}
    last = None
    for attempt in range(4):
        try:
            token = holder.get("token") or icra_get_token(session)
            holder["token"] = token
            resp = session.post(
                ICRA_API, params={"page": page_no, "type": list_type},
                data={"__RequestVerificationToken": token, "CompanyName": "",
                      "FromDate": frm.strftime("%m/%d/%Y"), "ToDate": to.strftime("%m/%d/%Y"),
                      "RatingCategoryName": ""},
                headers={"X-Requested-With": "XMLHttpRequest", "Referer": ICRA_PAGE}, timeout=90)
            if resp.status_code in (429, 500, 502, 503, 504):
                raise RuntimeError(f"HTTP {resp.status_code}")
            resp.raise_for_status()
            sleep(jittered_delay(2.5))
            return resp.text
        except Exception as exc:  # noqa: BLE001
            last = exc
            holder.pop("token", None)
            if attempt < 3:
                sleep(jittered_delay(float(2**attempt), jitter=0.0))
    raise RuntimeError(f"ICRA page {page_no} type={list_type} {frm}..{to} failed: {last}")


def _month_windows(frm: date, to: date):
    # Monthly (not yearly) windows: server query time scales with window size
    # (measured live 2026-12-28: 2020 yearly page ~2.2s vs Dec-2026 monthly ~0.2s).
    cur = frm
    while cur <= to:
        nxt = date(cur.year + (cur.month // 12), cur.month % 12 + 1, 1)
        end = min(date.fromordinal(nxt.toordinal() - 1), to)
        yield cur, end
        cur = date.fromordinal(end.toordinal() + 1)


def harvest_icra(session, manifest, universe, *, date_from, date_to, checkpoint_dir=CHECKPOINTS, apply=True, sleep=time.sleep):
    checkpoint = checkpoint_dir / "icra_rr.jsonl"
    done = load_checkpoint(checkpoint)
    by_name, isins = universe.get("by_name", {}), universe.get("isins", set())
    summary = {"pages_done": 0, "records": 0, "inserted": 0, "duplicates": 0,
               "dropped_pre_window": 0, "dropped_post_window": 0, "failed_pages": [], "windows": {}}
    holder: dict = {}
    for list_type in ("IsESR", "IsSF"):
        for w_from, w_to in _month_windows(date_from, date_to):
            wkey = f"icra-{list_type}-{w_from.isoformat()}_{w_to.isoformat()}"
            wstats = summary["windows"].setdefault(wkey, {"pages": 0, "records": 0})
            page_no = 1
            while True:
                key = f"{wkey}:p{page_no}"
                if key in done:
                    page_no += 1
                    continue
                try:
                    html = icra_fetch_page(session, page_no, list_type, w_from, w_to, sleep=sleep, holder=holder)
                except Exception as exc:  # noqa: BLE001
                    summary["failed_pages"].append({"window": wkey, "page": page_no, "error": str(exc)})
                    print(f"icra FAILED {wkey} p{page_no}: {exc}", flush=True)
                    return summary
                rows = parse_icra_fragment(html)
                records, raw, disps = [], {}, {}
                for row in rows:
                    company = row.get("company") or (row.get("title") or "").split(":")[0].strip()
                    symbol, isin = by_name.get(norm_text(company), (None, None))
                    rec = parse_rating_row(
                        {"title": row.get("title"), "url": row.get("pdf_url"), "date": row.get("date"),
                         "source_id": row.get("source_id"), "company": company},
                        "icra", symbol=symbol, isin=isin)
                    if rec is None:
                        continue
                    if rec.filing_date is not None and rec.filing_date < date_from:
                        summary["dropped_pre_window"] += 1
                        continue
                    if rec.filing_date is not None and rec.filing_date > date_to:
                        summary["dropped_post_window"] += 1
                        continue
                    records.append(rec)
                    raw[rec.doc_id] = {**row, "list_type": list_type, "window": wkey}
                    disp = disposition_for(rec, universe_isins=isins)
                    if disp:
                        disps[rec.doc_id] = disp
                stats = manifest.upsert_discovered(records, raw_meta=raw) if (apply and manifest is not None) else None
                if stats:
                    summary["inserted"] += stats.inserted
                    summary["duplicates"] += stats.duplicates
                    for doc_id, (status, reason) in disps.items():
                        try:
                            manifest.mark_status(doc_id, status, filter_reason=reason)
                        except KeyError:
                            pass
                summary["records"] += len(records)
                summary["pages_done"] += 1
                wstats["pages"] += 1
                wstats["records"] += len(records)
                append_checkpoint(checkpoint, key, fetched=len(rows), kept=len(records),
                                  inserted=stats.inserted if stats else 0,
                                  duplicates=stats.duplicates if stats else 0)
                done.add(key)
                page_no += 1
                if len(rows) < ICRA_PAGE_SIZE:
                    break
            print(f"icra {wkey}: pages={wstats['pages']} records={wstats['records']} "
                  f"inserted={summary['inserted']} duplicates={summary['duplicates']}", flush=True)
    print(f"icra: pages={summary['pages_done']} records={summary['records']} inserted={summary['inserted']} "
          f"duplicates={summary['duplicates']} dropped_pre={summary['dropped_pre_window']} "
          f"dropped_post={summary['dropped_post_window']} failed={summary['failed_pages']}", flush=True)
    return summary


# CARE ratings (F09.8, option C — latest PR only): Next.js JSON API discovered
# 2026-12-28 in find-ratings chunk JS:
#   GET /api/content/company/listing?from=&to=&page=&limit=50 (server-capped)
#   -> {items:[{companyId, companyDisplayId, companyName, latestPr, latestPrDate,
#        latestPrPdfUrl (/uploads/CompanyFiles/PR/...), latestRatingReportPdfUrl}],
#       pagination:{total,totalPages}}
# from/to filter on latestPrDate (verified live). Full per-company PR history
# exists only on /find-ratings/<companyDisplayId> pages (17,036 companies in
# window) — deferred as option A; recorded as coverage gap in journal/audit.
CARE_LISTING_API = "https://www.careratings.com/api/content/company/listing"
CARE_PAGE_SIZE = 50


def care_fetch_page(session, frm: date, to: date, page: int, *, sleep=time.sleep, limit=CARE_PAGE_SIZE):
    last = None
    for attempt in range(4):
        try:
            resp = session.get(CARE_LISTING_API, params={
                "from": frm.isoformat(), "to": to.isoformat(), "page": page, "limit": limit}, timeout=60)
            if resp.status_code in (429, 500, 502, 503, 504):
                raise RuntimeError(f"HTTP {resp.status_code}")
            resp.raise_for_status()
            sleep(jittered_delay(2.5))
            return resp.json()
        except Exception as exc:  # noqa: BLE001
            last = exc
            if attempt < 3:
                sleep(jittered_delay(float(2**attempt), jitter=0.0))
    raise RuntimeError(f"CARE listing {frm}..{to} p{page} failed: {last}")


def harvest_care_latest(session, manifest, universe, *, date_from, date_to, checkpoint_dir=CHECKPOINTS, apply=True, sleep=time.sleep, limit=CARE_PAGE_SIZE):
    checkpoint = checkpoint_dir / "care_latest.jsonl"
    done = load_checkpoint(checkpoint)
    by_name, isins = universe.get("by_name", {}), universe.get("isins", set())
    summary = {"pages_done": 0, "records": 0, "inserted": 0, "duplicates": 0,
               "dropped_pre_window": 0, "dropped_post_window": 0, "failed_pages": [], "windows": {}}
    for w_from, w_to in _month_windows(date_from, date_to):
        wkey = f"care-{w_from.isoformat()}_{w_to.isoformat()}"
        wstats = summary["windows"].setdefault(wkey, {"pages": 0, "records": 0, "total": None})
        page = 1
        while True:
            key = f"{wkey}:p{page}"
            total_pages = wstats.get("total_pages")
            if key in done:
                page += 1
                if total_pages is not None and page > total_pages:
                    break
                continue
            try:
                payload = care_fetch_page(session, w_from, w_to, page, sleep=sleep, limit=limit)
            except Exception as exc:  # noqa: BLE001
                summary["failed_pages"].append({"window": wkey, "page": page, "error": str(exc)})
                print(f"care FAILED {wkey} p{page}: {exc}", flush=True)
                return summary
            items = payload.get("items") or []
            pagination = payload.get("pagination") or {}
            total_pages = pagination.get("totalPages")
            if total_pages is not None:
                wstats["total_pages"] = total_pages
                wstats["total"] = pagination.get("total")
            records, raw, disps = [], {}, {}
            for item in items:
                if not isinstance(item, dict):
                    continue
                pdf = item.get("latestPrPdfUrl") or item.get("latestRatingReportPdfUrl")
                url = ("https://www.careratings.com" + pdf) if pdf and pdf.startswith("/") else pdf
                sid = None
                if url:
                    sid = unquote(url.rsplit("/", 1)[-1].removesuffix(".pdf"))
                company = item.get("companyName") or item.get("latestPr")
                symbol, isin = by_name.get(norm_text(company), (None, None))
                rec = parse_rating_row(
                    {"title": item.get("latestPr") or company, "url": url,
                     "date": item.get("latestPrDate") or item.get("publishedAt"), "source_id": sid,
                     "company": company},
                    "care", symbol=symbol, isin=isin)
                if rec is None:
                    continue
                if rec.filing_date is not None and rec.filing_date < date_from:
                    summary["dropped_pre_window"] += 1
                    continue
                if rec.filing_date is not None and rec.filing_date > date_to:
                    summary["dropped_post_window"] += 1
                    continue
                records.append(rec)
                raw[rec.doc_id] = {**item, "window": wkey, "latest_only": True}
                disp = disposition_for(rec, universe_isins=isins)
                if disp:
                    disps[rec.doc_id] = disp
            stats = manifest.upsert_discovered(records, raw_meta=raw) if (apply and manifest is not None) else None
            if stats:
                summary["inserted"] += stats.inserted
                summary["duplicates"] += stats.duplicates
                for doc_id, (status, reason) in disps.items():
                    try:
                        manifest.mark_status(doc_id, status, filter_reason=reason)
                    except KeyError:
                        pass
            summary["records"] += len(records)
            summary["pages_done"] += 1
            wstats["pages"] += 1
            wstats["records"] += len(records)
            append_checkpoint(checkpoint, key, fetched=len(items), kept=len(records),
                              inserted=stats.inserted if stats else 0,
                              duplicates=stats.duplicates if stats else 0,
                              total_pages=total_pages, total=pagination.get("total"))
            done.add(key)
            page += 1
            if total_pages is not None and page > total_pages:
                break
            if not items:
                break
        print(f"care {wkey}: pages={wstats['pages']} records={wstats['records']} total={wstats['total']} "
              f"inserted={summary['inserted']} duplicates={summary['duplicates']}", flush=True)
    print(f"care: pages={summary['pages_done']} records={summary['records']} inserted={summary['inserted']} "
          f"duplicates={summary['duplicates']} dropped_pre={summary['dropped_pre_window']} "
          f"dropped_post={summary['dropped_post_window']} failed={summary['failed_pages']}", flush=True)
    return summary


# India Ratings RAC press releases (F09.8): Angular SPA; real API found in
# main bundle (raclisting component) 2026-12-28:
#   GET /pressReleases/GetListing_RAC?type=rac&year=YYYY&pageNo=N&searchText=
#   -> JSON list, 20 rows/page; each row carries totalRowsCount for the year.
# Row: pressReleaseID, issuerName, pressReleaseTitle, effectiveDate,
#   industryName, urlKey. Years 2020-2026 totals probed live: 3408/3299/3034/
#   4149/5997/6210/6377 = 32,474 rows (~1,624 pages). Detail page
#   /pressrelease/<pressReleaseID>; PDF resolved at download stage.
IND_RA_API = "https://www.indiaratings.co.in/pressReleases/GetListing_RAC"
IND_RA_PAGE_SIZE = 20


def indra_fetch_page(session, year: int, page_no: int, *, sleep=time.sleep):
    last = None
    for attempt in range(4):
        try:
            resp = session.get(IND_RA_API, params={"type": "rac", "year": year, "pageNo": page_no, "searchText": ""}, timeout=60)
            if resp.status_code in (429, 500, 502, 503, 504):
                raise RuntimeError(f"HTTP {resp.status_code}")
            resp.raise_for_status()
            sleep(jittered_delay(2.5))
            return resp.json()
        except Exception as exc:  # noqa: BLE001
            last = exc
            if attempt < 3:
                sleep(jittered_delay(float(2**attempt), jitter=0.0))
    raise RuntimeError(f"India Ratings RAC {year} p{page_no} failed: {last}")


def harvest_ind_ra(session, manifest, universe, *, date_from, date_to, checkpoint_dir=CHECKPOINTS, apply=True, sleep=time.sleep):
    checkpoint = checkpoint_dir / "ind_ra.jsonl"
    done = load_checkpoint(checkpoint)
    by_name, isins = universe.get("by_name", {}), universe.get("isins", set())
    summary = {"pages_done": 0, "records": 0, "inserted": 0, "duplicates": 0,
               "dropped_pre_window": 0, "dropped_post_window": 0, "failed_pages": [], "years": {}}
    for year in range(date_from.year, date_to.year + 1):
        ystats = summary["years"].setdefault(str(year), {"pages": 0, "records": 0, "total": None})
        page_no = 1
        while True:
            key = f"ind-ra-{year}:p{page_no}"
            total_pages = ystats.get("total_pages")
            if key in done:
                page_no += 1
                if total_pages is not None and page_no > total_pages:
                    break
                continue
            try:
                items = indra_fetch_page(session, year, page_no, sleep=sleep)
            except Exception as exc:  # noqa: BLE001
                summary["failed_pages"].append({"year": year, "page": page_no, "error": str(exc)})
                print(f"ind_ra FAILED {year} p{page_no}: {exc}", flush=True)
                return summary
            items = items if isinstance(items, list) else []
            total = None
            if items:
                try:
                    total = int(items[0].get("totalRowsCount"))
                except (TypeError, ValueError):
                    total = None
            if total is not None:
                ystats["total"] = total
                ystats["total_pages"] = -(-total // IND_RA_PAGE_SIZE)
            records, raw, disps = [], {}, {}
            for item in items:
                if not isinstance(item, dict):
                    continue
                company = item.get("issuerName")
                symbol, isin = by_name.get(norm_text(company), (None, None))
                pid = item.get("pressReleaseID")
                rec = parse_rating_row(
                    {"title": item.get("pressReleaseTitle"), "url": f"https://www.indiaratings.co.in/pressrelease/{pid}" if pid else None,
                     "date": item.get("effectiveDate"), "source_id": pid, "company": company},
                    "ind_ra", symbol=symbol, isin=isin)
                if rec is None:
                    continue
                if rec.filing_date is not None and rec.filing_date < date_from:
                    summary["dropped_pre_window"] += 1
                    continue
                if rec.filing_date is not None and rec.filing_date > date_to:
                    summary["dropped_post_window"] += 1
                    continue
                records.append(rec)
                raw[rec.doc_id] = {**item, "year": year}
                disp = disposition_for(rec, universe_isins=isins)
                if disp:
                    disps[rec.doc_id] = disp
            stats = manifest.upsert_discovered(records, raw_meta=raw) if (apply and manifest is not None) else None
            if stats:
                summary["inserted"] += stats.inserted
                summary["duplicates"] += stats.duplicates
                for doc_id, (status, reason) in disps.items():
                    try:
                        manifest.mark_status(doc_id, status, filter_reason=reason)
                    except KeyError:
                        pass
            summary["records"] += len(records)
            summary["pages_done"] += 1
            ystats["pages"] += 1
            ystats["records"] += len(records)
            append_checkpoint(checkpoint, key, fetched=len(items), kept=len(records),
                              inserted=stats.inserted if stats else 0,
                              duplicates=stats.duplicates if stats else 0, total=total)
            done.add(key)
            page_no += 1
            if not items:
                break
            if ystats.get("total_pages") is not None and page_no > ystats["total_pages"]:
                break
        print(f"ind_ra {year}: pages={ystats['pages']} records={ystats['records']} total={ystats['total']} "
              f"inserted={summary['inserted']} duplicates={summary['duplicates']}", flush=True)
    print(f"ind_ra: pages={summary['pages_done']} records={summary['records']} inserted={summary['inserted']} "
          f"duplicates={summary['duplicates']} dropped_pre={summary['dropped_pre_window']} "
          f"dropped_post={summary['dropped_post_window']} failed={summary['failed_pages']}", flush=True)
    return summary


def nse_seed(session):
    """Seed NSE session cookies (nsit); failure tolerated, next call retries."""
    try:
        session.get("https://www.nseindia.in/companies-listing/corporate-filings-announcements", timeout=30)
    except Exception:  # noqa: BLE001, S110
        pass


def nse_annual_fetch_page(session, symbol, *, sleep=time.sleep):
    """One symbol's annual-report rows: GET /api/annual-reports?index=cm&symbol=<SYM>."""
    url = f"https://www.nseindia.com/api/annual-reports?index=cm&symbol={quote(str(symbol), safe='')}"
    resp = _get(session, url, sleep=sleep, refresh=lambda: nse_seed(session))
    try:
        data = resp.json()
    except Exception:  # noqa: BLE001
        raise RuntimeError(f"annual-reports non-JSON for {symbol}: {str(resp.text)[:120]}")
    if isinstance(data, list):
        return data
    if isinstance(data, dict) and isinstance(data.get("data"), list):
        return data["data"]
    return []


def harvest_nse_annual(session, manifest, universe, *, date_from, date_to, checkpoint_dir=CHECKPOINTS, apply=True, sleep=time.sleep):
    """Per-symbol NSE annual reports (API requires index+symbol; no date/list endpoint)."""
    checkpoint = checkpoint_dir / "nse_annual.jsonl"
    done = load_checkpoint(checkpoint)
    isins = universe.get("isins", set()) if isinstance(universe, dict) else set()
    by_symbol: dict[str, str] = {}
    if isinstance(universe, dict):
        for symbol, isin in universe.get("by_name", {}).values():
            if symbol and isin and symbol not in by_symbol:
                by_symbol[symbol] = isin
    symbols = sorted(by_symbol)
    summary = {"symbols_done": 0, "records": 0, "inserted": 0, "duplicates": 0,
               "dropped_pre_window": 0, "dropped_post_window": 0, "failed_pages": []}
    if session is not None and apply:
        nse_seed(session)
        sleep(jittered_delay(2.5))
    for idx, symbol in enumerate(symbols, start=1):
        key = f"nse-annual-{symbol}"
        if key in done:
            summary["symbols_done"] += 1
            continue
        try:
            items = nse_annual_fetch_page(session, symbol, sleep=sleep)
        except Exception as exc:  # noqa: BLE001
            summary["failed_pages"].append({"symbol": symbol, "error": str(exc)})
            print(f"nse_annual FAILED {symbol}: {exc}", flush=True)
            return summary
        items = items if isinstance(items, list) else []
        records, raw, disps = [], {}, {}
        for item in items:
            if not isinstance(item, dict):
                continue
            broadcast = item.get("broadcast_dttm")
            when = broadcast if broadcast not in (None, "", "-") else item.get("disseminationDateTime")
            row = {**item, "symbol": symbol, "isin": by_symbol.get(symbol),
                   "title": item.get("title") or (f"Annual Report {item.get('fromYr')}-{item.get('toYr')}" if item.get("fromYr") else None),
                   "url": item.get("fileName") or item.get("url"), "date": when}
            rec = parse_annual_report_row(row)
            if rec is None:
                continue
            if rec.filing_date is not None and rec.filing_date < date_from:
                summary["dropped_pre_window"] += 1
                continue
            if rec.filing_date is not None and rec.filing_date > date_to:
                summary["dropped_post_window"] += 1
                continue
            records.append(rec)
            raw[rec.doc_id] = {**item, "symbol": symbol}
            disp = disposition_for(rec, universe_isins=isins)
            if disp:
                disps[rec.doc_id] = disp
        stats = manifest.upsert_discovered(records, raw_meta=raw) if (apply and manifest is not None) else None
        if stats:
            summary["inserted"] += stats.inserted
            summary["duplicates"] += stats.duplicates
            for doc_id, (status, reason) in disps.items():
                try:
                    manifest.mark_status(doc_id, status, filter_reason=reason)
                except KeyError:
                    pass
        summary["records"] += len(records)
        summary["symbols_done"] += 1
        append_checkpoint(checkpoint, key, fetched=len(items), kept=len(records),
                          inserted=stats.inserted if stats else 0,
                          duplicates=stats.duplicates if stats else 0, total=None)
        done.add(key)
        if idx % 50 == 0 or idx == len(symbols):
            print(f"nse_annual: {idx}/{len(symbols)} symbols records={summary['records']} inserted={summary['inserted']} duplicates={summary['duplicates']}", flush=True)
    print(f"nse_annual: symbols={summary['symbols_done']} records={summary['records']} inserted={summary['inserted']} duplicates={summary['duplicates']} dropped_pre={summary['dropped_pre_window']} dropped_post={summary['dropped_post_window']} failed={summary['failed_pages']}", flush=True)
    return summary


def load_scrip_map(csv_path: Path, master_csv: Path | None = None) -> dict:
    """symbol -> (bse_scrip, isin, company_name) from universe CSV, merged with optional scrip master."""
    import csv as _csv
    master: dict[str, str] = {}
    if master_csv is not None and Path(master_csv).exists():
        for row in _csv.DictReader([l for l in Path(master_csv).read_text(encoding="utf-8", errors="ignore").splitlines() if not l.startswith("#")]):
            sym = str(row.get("symbol") or row.get("scrip_name") or "").strip().upper()
            scrip = str(row.get("bse_scrip") or row.get("scrip") or row.get("scrip_code") or row.get("SC_CODE") or "").strip()
            if sym and scrip:
                master[sym] = scrip
    out: dict[str, tuple[str, str, str]] = {}
    if csv_path.exists():
        for row in _csv.DictReader([l for l in csv_path.open(encoding="utf-8", errors="ignore") if not l.startswith("#")]):
            symbol = str(row.get("symbol") or "").strip().upper()
            scrip = str(row.get("bse_scrip") or "").strip() or master.get(symbol, "")
            if symbol and scrip:
                out[symbol] = (scrip, str(row.get("isin") or "").strip().upper(), str(row.get("company_name") or ""))
    return out


def bse_seed(session):
    """Seed BSE (Akamai) cookies via the www host; failure tolerated, next call retries."""
    try:
        session.get("https://www.bseindia.com/corporates/historicalannualreport", timeout=30)
    except Exception:  # noqa: BLE001, S110
        pass


def bse_annual_fetch_page(session, scrip, *, sleep=time.sleep):
    """One scrip's annual-report rows: GET api.../histannreport/w?scripcode=<code> -> {Table:[{Year, PDFDownload}]}."""
    session.headers.update({"Referer": "https://www.bseindia.com/corporates/historicalannualreport"})
    url = f"https://api.bseindia.com/BseIndiaAPI/api/histannreport/w?scripcode={quote(str(scrip), safe='')}"
    resp = _get(session, url, sleep=sleep, refresh=lambda: bse_seed(session))
    try:
        data = resp.json()
    except Exception:  # noqa: BLE001
        raise RuntimeError(f"histannreport non-JSON for {scrip}: {str(resp.text)[:120]}")
    if isinstance(data, dict) and isinstance(data.get("Table"), list):
        return data["Table"]
    if isinstance(data, list):
        return data
    return []


def _resolve_bse_pdf(pdf):
    if not pdf or str(pdf).strip() in ("", "---"):
        return None
    pdf = str(pdf).strip()
    if pdf.startswith(("http://", "https://")):
        return pdf
    if pdf.startswith("/"):
        return f"https://www.bseindia.com{pdf}"
    return pdf


def harvest_bse_annual(session, manifest, scrip_map, *, date_from, date_to, checkpoint_dir=CHECKPOINTS, apply=True, sleep=time.sleep):
    """Per-scrip BSE annual reports (API requires scripcode; rows carry Year + PDFDownload only)."""
    checkpoint = checkpoint_dir / "bse_annual.jsonl"
    done = load_checkpoint(checkpoint)
    isins = {isin for _scrip, isin, _name in scrip_map.values() if isin}
    summary = {"scrips_done": 0, "records": 0, "inserted": 0, "duplicates": 0,
               "dropped_pre_window": 0, "dropped_post_window": 0, "failed_pages": []}
    if session is not None and apply:
        bse_seed(session)
        sleep(jittered_delay(2.5))
    symbols = sorted(scrip_map)
    for idx, symbol in enumerate(symbols, start=1):
        scrip, isin, company = scrip_map[symbol]
        key = f"bse-annual-{scrip}"
        if key in done:
            summary["scrips_done"] += 1
            continue
        try:
            items = bse_annual_fetch_page(session, scrip, sleep=sleep)
        except Exception as exc:  # noqa: BLE001
            summary["failed_pages"].append({"symbol": symbol, "scrip": scrip, "error": str(exc)})
            print(f"bse_annual FAILED {symbol} ({scrip}): {exc}", flush=True)
            return summary
        items = items if isinstance(items, list) else []
        records, raw, disps = [], {}, {}
        for item in items:
            if not isinstance(item, dict):
                continue
            year_text = str(item.get("Year") or "")
            years = [int(y) for y in re.findall(r"\d{4}", year_text)]
            if years and max(years) < date_from.year:
                summary["dropped_pre_window"] += 1
                continue
            if years and min(years) > date_to.year:
                summary["dropped_post_window"] += 1
                continue
            row = {k: v for k, v in item.items() if k != "PDFDownload"}
            row.update({"symbol": symbol, "isin": isin or None, "company": company or None,
                   "title": f"Annual Report {year_text}".strip(), "url": _resolve_bse_pdf(item.get("PDFDownload"))})
            rec = parse_annual_report_row(row, source_system=SourceSystem.BSE)
            if rec is None:
                continue
            records.append(rec)
            raw[rec.doc_id] = {**item, "symbol": symbol, "scrip": scrip}
            disp = disposition_for(rec, universe_isins=isins)
            if disp:
                disps[rec.doc_id] = disp
        stats = manifest.upsert_discovered(records, raw_meta=raw) if (apply and manifest is not None) else None
        if stats:
            summary["inserted"] += stats.inserted
            summary["duplicates"] += stats.duplicates
            for doc_id, (status, reason) in disps.items():
                try:
                    manifest.mark_status(doc_id, status, filter_reason=reason)
                except KeyError:
                    pass
        summary["records"] += len(records)
        summary["scrips_done"] += 1
        append_checkpoint(checkpoint, key, fetched=len(items), kept=len(records),
                          inserted=stats.inserted if stats else 0,
                          duplicates=stats.duplicates if stats else 0, total=None)
        done.add(key)
        if idx % 50 == 0 or idx == len(symbols):
            print(f"bse_annual: {idx}/{len(symbols)} scrips records={summary['records']} inserted={summary['inserted']} duplicates={summary['duplicates']}", flush=True)
    print(f"bse_annual: scrips={summary['scrips_done']} records={summary['records']} inserted={summary['inserted']} duplicates={summary['duplicates']} dropped_pre={summary['dropped_pre_window']} dropped_post={summary['dropped_post_window']} failed={summary['failed_pages']}", flush=True)
    return summary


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
    ap.add_argument("--bse-scrip-csv", default=None, help="optional BSE scrip master CSV (symbol,bse_scrip) for bse_annual")
    ap.add_argument("--from-date", default="2020-01-01")
    ap.add_argument("--to-date", default="2026-12-28")
    ap.add_argument("--max-pages", type=int, default=5)
    ap.add_argument("--smids", default="", help="SEBI order categories, comma list; empty = all")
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
        if name == "crisil":
            universe_map = load_universe_map(Path(args.universe))
            results[name] = harvest_crisil(
                session, manifest, universe_map,
                date_from=date.fromisoformat(args.from_date), apply=args.apply)
            continue
        if name == "icra":
            universe_map = load_universe_map(Path(args.universe))
            results[name] = harvest_icra(
                session, manifest, universe_map,
                date_from=date.fromisoformat(args.from_date), date_to=date.fromisoformat(args.to_date),
                apply=args.apply)
            continue
        if name == "care":
            universe_map = load_universe_map(Path(args.universe))
            results[name] = harvest_care_latest(
                session, manifest, universe_map,
                date_from=date.fromisoformat(args.from_date), date_to=date.fromisoformat(args.to_date),
                apply=args.apply)
            continue
        if name == "ind_ra":
            universe_map = load_universe_map(Path(args.universe))
            results[name] = harvest_ind_ra(
                session, manifest, universe_map,
                date_from=date.fromisoformat(args.from_date), date_to=date.fromisoformat(args.to_date),
                apply=args.apply)
            continue
        if name in SEBI_GENERIC_LISTINGS:
            cfg = SEBI_GENERIC_LISTINGS[name]
            if args.apply and manifest is not None and not SEBI_PRE_BACKUP.exists():
                shutil.copy2(manifest.path, SEBI_PRE_BACKUP)
                print(f"backup written: {SEBI_PRE_BACKUP}", flush=True)
            results[name] = harvest_sebi_generic(
                session, manifest, universe_isins, name, cfg,
                date_from=date.fromisoformat(args.from_date), date_to=date.fromisoformat(args.to_date),
                apply=args.apply)
            continue
        if name == "sebi_orders":
            smids = None
            if args.smids:
                smids = {int(x) for x in args.smids.split(",") if x.strip()}
            results[name] = harvest_sebi_orders(
                session, manifest, universe_isins, smids=smids,
                max_pages=(args.max_pages if args.max_pages and args.max_pages > 0 else None),
                apply=args.apply, date_from=date.fromisoformat(args.from_date), date_to=date.fromisoformat(args.to_date))
            continue
        if name == "nse_annual_api":
            universe_map = load_universe_map(Path(args.universe))
            summary = harvest_nse_annual(session, manifest, universe_map,
                                         date_from=date.fromisoformat(args.from_date), date_to=date.fromisoformat(args.to_date),
                                         apply=args.apply)
            results[name] = summary
            continue
        if name == "bse_annual":
            scrip_map = load_scrip_map(Path(args.universe), Path(args.bse_scrip_csv) if args.bse_scrip_csv else None)
            if not scrip_map:
                msg = "no BSE scrip map (universe bse_scrip blank and no --bse-scrip-csv supplied)"
                print(f"bse_annual BLOCKED: {msg}", flush=True)
                results[name] = {"blocked": msg, "examples": {"RELIANCE": "500325"}}
                continue
            summary = harvest_bse_annual(session, manifest, scrip_map,
                                         date_from=date.fromisoformat(args.from_date), date_to=date.fromisoformat(args.to_date),
                                         apply=args.apply)
            results[name] = summary
            continue
        if name in ("bse_qip", "bse_soa"):
            results[name] = harvest_bse_listing(
                session, manifest, name, url, universe_isins, apply=args.apply)
            continue
        p = probe(session, name, url)
        results[name] = {"probe": p}
        if p.get("status") != 200:
            results[name]["blocked"] = True
            continue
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
