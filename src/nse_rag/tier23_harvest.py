"""Tier 2/3 metadata harvest helpers (F09.8).

Shared infrastructure only: pacing, checkpointing, window bisection,
URL-kind hints, portal link extraction, and pure row parsers for each
source family. No PDF downloads, no LLM calls. Patterns proven in
scripts/fetch_nse_filings.py (F09.5) are reused by default.
"""

from __future__ import annotations

import json
import random
import re
from datetime import date, datetime, timedelta
from html import unescape
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote, urljoin, urlparse

from nse_rag.schema import DocType, DocumentMetadata, IngestStatus, SourceSystem

PACE_SECONDS = 2.5
ROW_CAP_WARNING = 2000


def jittered_delay(seconds: float = PACE_SECONDS, *, jitter: float = 0.10, rng=random) -> float:
    if seconds <= 0:
        return 0.0
    return seconds * rng.uniform(1.0 - jitter, 1.0 + jitter)


def norm_text(value) -> str:
    return " ".join(str(value or "").casefold().split()).strip()


def url_kind(url: str | None) -> str:
    if not url:
        return "unknown"
    path = urlparse(url).path.rsplit("?", 1)[0].casefold()
    if path.endswith(".pdf"):
        return "pdf"
    if path.endswith(".zip"):
        return "zip"
    if path.endswith((".html", ".htm")) or path == "":
        return "html"
    return "unknown"


def parse_date_loose(value) -> date | None:
    if value is None or value == "":
        return None
    if isinstance(value, date) and not isinstance(value, datetime):
        return value
    text = " ".join(str(value).strip().split())
    for fmt in ("%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y", "%d-%b-%Y", "%d %b %Y", "%d %B %Y", "%b %d, %Y", "%B %d, %Y", "%Y-%m-%dT%H:%M:%S"):
        try:
            return datetime.strptime(text[:19], fmt).date()
        except ValueError:
            continue
    m = re.search(r"(\d{1,2})/(\d{1,2})/(\d{4})", text)
    if m:
        try:
            return date(int(m.group(3)), int(m.group(2)), int(m.group(1)))
        except ValueError:
            pass
    m = re.search(r"(\d{4})-(\d{2})-(\d{2})", text)
    if m:
        try:
            return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        except ValueError:
            return None
    m = re.search(r"(\d{1,2})[- ]([A-Za-z]{3,9})[- ](\d{4})", text)
    if m:
        for fmt in ("%d %b %Y", "%d %B %Y"):
            try:
                return datetime.strptime(m.group(0).title().replace("-", " "), fmt).date()
            except ValueError:
                continue
    return None


# --- checkpoint (JSONL, one completed window/page per line) ---------------

def load_checkpoint(path: Path | None) -> set[str]:
    done: set[str] = set()
    if path is None or not path.exists():
        return done
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            entry = json.loads(line)
            done.add(entry["key"])
        except (json.JSONDecodeError, KeyError, TypeError):
            continue
    return done


def append_checkpoint(path: Path, key: str, **fields) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    entry = {"key": key, **fields, "completed_at": datetime.now().astimezone().isoformat(timespec="seconds")}
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(entry) + "\n")


def window_key(window_from: date, window_to: date) -> str:
    return f"{window_from.isoformat()}..{window_to.isoformat()}"


def daterange_chunks(from_date: date, to_date: date, *, chunk_days: int = 7):
    current = from_date
    while current <= to_date:
        end = min(current + timedelta(days=chunk_days - 1), to_date)
        yield current, end
        current = end + timedelta(days=1)


def _bisect(window_from: date, window_to: date):
    total = (window_to - window_from).days + 1
    mid = window_from + timedelta(days=total // 2 - 1)
    return (window_from, mid), (mid + timedelta(days=1), window_to)


def run_windows(manifest, fetch_window, from_date: date, to_date: date, *, checkpoint: Path,
                chunk_days: int = 7, min_chunk_days: int = 1, row_cap_warning: int = ROW_CAP_WARNING,
                cap_warnings: list | None = None) -> dict:
    """Run weekly windows with adaptive bisection.

    fetch_window(frm, to) -> (records, raw_meta, dispositions) where
    dispositions maps doc_id -> (IngestStatus, reason) optional post-mark.
    A window raising, or returning >= row_cap_warning rows while wider
    than min_chunk_days, is bisected. Completed sub-windows checkpoint
    individually; a window still failing at min size is reported, never
    checkpointed. Returns summary counts.
    """
    done = load_checkpoint(checkpoint)
    summary = {"windows_done": 0, "windows_skipped": 0, "windows_failed": 0, "inserted": 0, "duplicates": 0, "bisected": 0}

    def run_one(frm: date, to: date) -> bool:
        key = window_key(frm, to)
        if key in done:
            summary["windows_skipped"] += 1
            return True
        try:
            records, raw_meta, dispositions = fetch_window(frm, to)
        except Exception as exc:  # noqa: BLE001 - harvest must bisect/report, not crash
            span = (to - frm).days + 1
            if span > min_chunk_days:
                summary["bisected"] += 1
                (a, b), (c, d) = _bisect(frm, to)
                ok1, ok2 = run_one(a, b), run_one(c, d)
                if ok1 and ok2:
                    append_checkpoint(checkpoint, key, fetched=0, inserted=0, duplicates=0, bisected=True)
                    done.add(key)
                return ok1 and ok2
            append_checkpoint(checkpoint.parent / (checkpoint.name + ".failures"), key, error=str(exc))
            summary["windows_failed"] += 1
            return False
        if len(records) >= row_cap_warning and (to - frm).days + 1 > min_chunk_days:
            if cap_warnings is not None:
                cap_warnings.append({"from": frm.isoformat(), "to": to.isoformat(), "rows": len(records)})
            summary["bisected"] += 1
            (a, b), (c, d) = _bisect(frm, to)
            ok1, ok2 = run_one(a, b), run_one(c, d)
            if ok1 and ok2:
                append_checkpoint(checkpoint, key, fetched=len(records), inserted=0, duplicates=0, bisected_capped=True)
                done.add(key)
            return ok1 and ok2
        stats = manifest.upsert_discovered(records, raw_meta=raw_meta)
        for doc_id, (status, reason) in (dispositions or {}).items():
            try:
                manifest.mark_status(doc_id, status, filter_reason=reason)
            except KeyError:
                pass
        append_checkpoint(checkpoint, key, fetched=len(records), inserted=stats.inserted, duplicates=stats.duplicates)
        done.add(key)
        summary["windows_done"] += 1
        summary["inserted"] += stats.inserted
        summary["duplicates"] += stats.duplicates
        return True

    for frm, to in daterange_chunks(from_date, to_date, chunk_days=chunk_days):
        run_one(frm, to)
    return summary


# --- portal link extraction (stdlib only) ---------------------------------

class _LinkExtractor(HTMLParser):
    def __init__(self, base_url: str):
        super().__init__(convert_charrefs=True)
        self.base_url = base_url
        self.links: list[dict] = []
        self._href: str | None = None
        self._text: list[str] = []
        self._row: list[str] = []
        self._cell: list[str] | None = None

    def handle_starttag(self, tag, attrs):
        if tag == "a":
            self._href = dict(attrs).get("href")
            self._text = []
        elif tag == "tr":
            self._row = []
        elif tag in ("td", "th"):
            self._cell = []

    def handle_data(self, data):
        if self._href is not None:
            self._text.append(data)
        if self._cell is not None:
            self._cell.append(data)

    def handle_endtag(self, tag):
        if tag == "a" and self._href is not None:
            text = " ".join("".join(self._text).split())
            self.links.append({"text": text, "url": urljoin(self.base_url, self._href),
                                "row_text": " ".join(self._row)})
            self._href = None
            self._text = []
        elif tag in ("td", "th") and self._cell is not None:
            self._row.append(" ".join("".join(self._cell).split()))
            self._cell = None


def extract_links(html: str, base_url: str) -> list[dict]:
    parser = _LinkExtractor(base_url)
    try:
        parser.feed(html or "")
    except Exception:  # noqa: BLE001, S110 - partial links still returned
        pass
    return parser.links


# --- filtering / disposition ----------------------------------------------
# Returns (status, reason) or None when the record is a clean keep.
def disposition_for(rec: DocumentMetadata, *, universe_isins: set[str] | None,
                    require_universe_for: tuple[DocType, ...] = (DocType.CREDIT_RATING,)) -> tuple[IngestStatus, str] | None:
    title = norm_text(rec.title)
    category = norm_text(rec.category)
    blob = f"{title} {category}"
    if rec.doc_type is DocType.CREDIT_RATING and "issuer not cooperating" in blob:
        return IngestStatus.SKIPPED_NOISE, "inc_boilerplate"
    if rec.doc_type is DocType.CREDIT_RATING and universe_isins is not None:
        if rec.isin and rec.isin.upper() not in universe_isins:
            return IngestStatus.SKIPPED_NOISE, "unlisted_entity"
        if not rec.isin and not rec.symbol:
            return IngestStatus.NEEDS_REVIEW, "unresolved:no_universe_match"
    if rec.doc_type is DocType.BRSR and "annual report" not in blob:
        return IngestStatus.SKIPPED_NOISE, "standalone_brsr"
    if "proxy form" in blob:
        return IngestStatus.SKIPPED_NOISE, "proxy_form"
    if rec.doc_type is DocType.UNKNOWN:
        return IngestStatus.NEEDS_REVIEW, "unresolved:unmapped_doc_type"
    if not rec.filing_date:
        return IngestStatus.NEEDS_REVIEW, "unresolved:missing_date"
    return None


def _first(row: dict, *keys):
    for key in keys:
        value = row.get(key)
        if value not in (None, ""):
            return value
    return None


def _make(doc_id, doc_type, source, tier, title, *, filing_date=None, symbol=None, isin=None,
          company=None, category=None, url=None, supersedes=None):
    title = " ".join(str(title or "").split()).strip()
    if not title:
        return None
    try:
        normalized_isin = str(isin).strip().upper() if isin else None
        if normalized_isin and not re.match(r"^IN[A-Z0-9]{10}$", normalized_isin):
            normalized_isin = None
        return DocumentMetadata(
            doc_id=doc_id, doc_type=doc_type, source_system=source, tier=tier,
            title=title, filing_date=parse_date_loose(filing_date) or parse_date_loose(title),
            symbol=str(symbol).upper() if symbol else None, isin=normalized_isin,
            company_name=str(company) if company else None,
            category=str(category) if category else None,
            source_url=str(url) if url else None, url_kind=url_kind(str(url) if url else None),
            supersedes_doc_id=supersedes,
        )
    except Exception:  # noqa: BLE001 - bad rows are skipped, raw kept by caller audit
        return None


# --- parsers: raw dict row -> DocumentMetadata | None ----------------------
# Raw title/category are preserved verbatim (labels lie, F09.7).

AGENCY_SOURCE = {"crisil": SourceSystem.CRISIL, "icra": SourceSystem.ICRA, "care": SourceSystem.CARE, "ind_ra": SourceSystem.IND_RA}


def parse_rating_row(row: dict, agency: str, *, symbol=None, isin=None) -> DocumentMetadata | None:
    source = AGENCY_SOURCE.get(agency)
    if source is None:
        return None
    title = _first(row, "title", "rationale_title", "text", "name") or "Credit rating rationale"
    url = _first(row, "url", "href", "link", "pdf_url", "source_url")
    company = _first(row, "company", "company_name", "issuer", "entity")
    sid = _first(row, "source_id", "id", "secid", "rationale_id")
    doc_id = f"{agency}:{sid}" if sid else f"{agency}:{url or norm_text(str(title))[:80]}"
    return _make(doc_id, DocType.CREDIT_RATING, source, "tier2", title,
                 filing_date=_first(row, "date", "filing_date", "rating_date", "published"),
                 symbol=symbol or _first(row, "symbol"), isin=isin or _first(row, "isin", "ISIN"),
                 company=company, category=str(agency), url=url)


_ICRA_ROW_RE = re.compile(r"<tr>(.*?)</tr>", re.DOTALL)
_ICRA_ID_RE = re.compile(r"ShowRationaleReport\?Id=(\d+)")
_ICRA_PDF_RE = re.compile(r"GetRationalReportFilePdf\?Id=(\d+)")
_ICRA_FAC_RE = re.compile(r"BankFacilities\?CompanyId=(\d+)&CompanyName=([^\"&]+)")
_ICRA_DATE_RE = re.compile(r"<td[^>]*>\s*(\d{1,2} [A-Z][a-z]{2} \d{4})\s*</td>")
_ICRA_SECTOR_RE = re.compile(r"ratingCategoryName\">\s*([^<]+?)\s*</span>")
_ICRA_TITLE_RE = re.compile(r"ShowRationaleReport\?Id=\d+\"[^>]*>\s*(.*?)\s*</a>", re.DOTALL)


def parse_icra_fragment(html: str) -> list[dict]:
    """ICRA GetAllRatingRational HTML rows -> raw dicts (verified live 2026-12-28)."""
    rows = []
    for chunk in _ICRA_ROW_RE.findall(html or ""):
        id_m = _ICRA_ID_RE.search(chunk)
        if not id_m:
            continue
        title_m = _ICRA_TITLE_RE.search(chunk)
        fac_m = _ICRA_FAC_RE.search(chunk)
        date_m = _ICRA_DATE_RE.search(chunk)
        sector_m = _ICRA_SECTOR_RE.search(chunk)
        rows.append({
            "source_id": id_m.group(1),
            "date": date_m.group(1) if date_m else None,
            "sector": unescape(" ".join(sector_m.group(1).split())) if sector_m else None,
            "title": unescape(" ".join(title_m.group(1).split())) if title_m else None,
            "company": unescape(unquote(fac_m.group(2))).strip() if fac_m else None,
            "company_id": fac_m.group(1) if fac_m else None,
            "detail_url": f"https://www.icra.in/Rationale/ShowRationaleReport?Id={id_m.group(1)}",
            "pdf_url": f"https://www.icra.in/Rating/GetRationalReportFilePdf?Id={id_m.group(1)}",
        })
    return rows


def parse_annual_report_row(row: dict, *, source_system: SourceSystem = SourceSystem.NSE) -> DocumentMetadata | None:
    title = _first(row, "title", "name", "report_name")
    if not title and _first(row, "fromYr", "from_yr") and _first(row, "toYr", "to_yr"):
        title = f"Annual Report {_first(row, 'fromYr', 'from_yr')}-{_first(row, 'toYr', 'to_yr')}"
    title = title or "Annual report"
    text = norm_text(f"{title} {_first(row, 'category', '') or ''}")
    doc_type = DocType.BRSR if "brsr" in text and "annual report" not in text else DocType.ANNUAL_REPORT
    url = _first(row, "url", "href", "link", "pdf_url", "file", "fileName", "PDFDownload", "attchmntFile")
    sid = _first(row, "source_id", "id", "seq_id")
    src = source_system.value
    doc_id = f"{src}-annual:{sid}" if sid else f"{src}-annual:{url or norm_text(str(title))[:80]}"
    return _make(doc_id, doc_type, source_system, "tier2", title,
                 filing_date=_first(row, "date", "filing_date", "broadcast_dttm", "disseminationDateTime", "year", "published"),
                 symbol=_first(row, "symbol", "Symbol"), isin=_first(row, "isin", "ISIN"),
                 company=_first(row, "company", "company_name", "CompanyName", "companyName"),
                 category=str(_first(row, "category", "type") or "annual_report"), url=url)


def parse_sebi_row(row: dict, *, kind: str) -> DocumentMetadata | None:
    doc_type = DocType.SEBI_ORDER if norm_text(kind) == "order" else DocType.SEBI_CIRCULAR
    title = _first(row, "title", "text", "subject") or "SEBI document"
    url = _first(row, "url", "href", "link", "pdf_url")
    sid = _first(row, "source_id", "id", "order_id", "circular_id")
    doc_id = f"sebi-{kind}:{sid}" if sid else f"sebi-{kind}:{url or norm_text(str(title))[:80]}"
    return _make(doc_id, doc_type, SourceSystem.SEBI, "tier3", title,
                 filing_date=_first(row, "date", "filing_date", "order_date", "circular_date"),
                 company=_first(row, "company", "party", "entity"),
                 category=str(kind), url=url)


def parse_offer_row(row: dict, *, kind: str, source_system: SourceSystem = SourceSystem.SEBI) -> DocumentMetadata | None:
    """kind: rhp/drhp/final_offer/qip/soa/buyback. RHP/final supersede DRHP by caller link."""
    title = _first(row, "title", "text", "name") or f"{kind} document"
    url = _first(row, "url", "href", "link", "pdf_url")
    sid = _first(row, "source_id", "id", "doc_id_src")
    src = source_system.value
    doc_id = f"{src}-{kind}:{sid}" if sid else f"{src}-{kind}:{url or norm_text(str(title))[:80]}"
    return _make(doc_id, DocType.IPO_OFFER_DOC if kind in ("rhp", "drhp", "final_offer") else DocType.SPECIAL_SITUATION,
                 source_system, "tier3", title,
                 filing_date=_first(row, "date", "filing_date"),
                 symbol=_first(row, "symbol"), isin=_first(row, "isin", "ISIN"),
                 company=_first(row, "company", "company_name", "issuer"),
                 category=str(kind), url=url,
                 supersedes=_first(row, "supersedes_doc_id"))


def parse_link(link: dict, *, doc_type: DocType, source_system: SourceSystem, tier: str,
               sid_prefix: str, isin=None, symbol=None, company=None) -> DocumentMetadata | None:
    url = link.get("url")
    title = link.get("text") or url or "Untitled document"
    return _make(f"{sid_prefix}:{url or norm_text(title)[:80]}", doc_type, source_system, tier, title,
                 filing_date=parse_date_loose(f"{title} {url or ''}"), symbol=symbol, isin=isin,
                 company=company, category=url_kind(url), url=url)


# SEBI listing (getnewslistinfo.jsp) row parser ---------------------------
_SEBI_ROW_RE = re.compile(
    r"<td>\s*([^<]+?)\s*</td>\s*<td>\s*<a href=[\"']([^\"']+)[\"'][^>]*?(?:title=[\"']([^\"']*)[\"'])?[^>]*>((?:[^<]|<[^>]*>)*?)</a>",
    re.IGNORECASE,
)
_SEBI_TOTAL_RE = re.compile(r'name=.totalpage. value=(\d+)')
_SEBI_RECORDS_RE = re.compile(r"(\d+)\s+to\s+\d+\s+of\s+([\d,]+)\s+records")


def parse_sebi_listing_fragment(fragment: str) -> tuple[list[dict], int | None, int | None]:
    """Rows from a getnewslistinfo.jsp fragment (or listing page HTML).

    Returns (rows, total_pages, total_records). Each row:
    {date_text, url, title_attr, link_text}. Rows survive the portal's
    malformed HTML (missing </tr> seen live) because we anchor on cells.
    """
    rows = []
    for m in _SEBI_ROW_RE.finditer(fragment or ""):
        rows.append({"date_text": " ".join(m.group(1).split()),
                     "url": m.group(2), "title_attr": m.group(3) or "",
                     "link_text": " ".join(re.sub(r"<[^>]*>", " ", m.group(4)).split())})
    total_pages = None
    m = _SEBI_TOTAL_RE.search(fragment or "")
    if m:
        total_pages = int(m.group(1))
    total_records = None
    m = _SEBI_RECORDS_RE.search(fragment or "")
    if m:
        total_records = int(m.group(2).replace(",", ""))
    return rows, total_pages, total_records


def parse_sebi_order_row(row: dict, *, category_label: str) -> DocumentMetadata | None:
    """One listing row -> record. Stable id = numeric suffix of detail URL."""
    url = row.get("url") or ""
    m = re.search(r"_(\d+)\.html$", url.split("?")[0])
    sid = m.group(1) if m else None
    title = row.get("link_text") or row.get("title_attr") or "SEBI order"
    doc_id = f"sebi-order:{sid}" if sid else f"sebi-order:{url or norm_text(title)[:80]}"
    return _make(doc_id, DocType.SEBI_ORDER, SourceSystem.SEBI, "tier3", title,
                 filing_date=row.get("date_text"), category=category_label, url=url)


def parse_sebi_listing_row(row: dict, *, kind: str, category_label: str,
                           doc_type: DocType, source_system: SourceSystem) -> DocumentMetadata | None:
    """One generic SEBI listing row -> record (stable id from detail URL suffix)."""
    url = row.get("url") or ""
    m = re.search(r"_(\d+)\.html$", url.split("?")[0])
    sid = m.group(1) if m else None
    title = row.get("link_text") or row.get("title_attr") or "SEBI document"
    doc_id = f"sebi-{kind}:{sid}" if sid else f"sebi-{kind}:{url or norm_text(title)[:80]}"
    return _make(doc_id, doc_type, source_system, "tier3", title,
                 filing_date=row.get("date_text"), category=category_label, url=url)
