"""Unified multi-source document schema (F09.1).

One typed metadata model for every source system, plus a legacy adapter for
the F001 circular JSON files. The legacy archive-listing ``page`` field is
dropped by construction and can never leak into PDF ``page_number`` citations.
"""

from __future__ import annotations

import hashlib
import re
from datetime import date, datetime
from enum import StrEnum
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator

ISIN_RE = re.compile(r"^IN[A-Z0-9]{10}$")


class DocType(StrEnum):
    EXCHANGE_CIRCULAR = "exchange_circular"
    TRANSCRIPT = "transcript"
    INVESTOR_PRESENTATION = "investor_presentation"
    FINANCIAL_RESULT = "financial_result"
    REG30_EVENT = "reg30_event"
    ANNUAL_REPORT = "annual_report"
    BRSR = "brsr"
    CREDIT_RATING = "credit_rating"
    IPO_OFFER_DOC = "ipo_offer_doc"
    SPECIAL_SITUATION = "special_situation"
    UNKNOWN = "unknown"  # F09.6 A018.1: unmapped filing, triage decides
    SEBI_CIRCULAR = "sebi_circular"
    SEBI_ORDER = "sebi_order"


class SourceSystem(StrEnum):
    EXCHANGECIRCULARS = "exchangecirculars"
    NSE = "nse"
    BSE = "bse"
    SEBI = "sebi"
    CRISIL = "crisil"
    ICRA = "icra"
    CARE = "care"
    IND_RA = "ind_ra"


class IngestStatus(StrEnum):
    DISCOVERED = "discovered"
    SKIPPED_NOISE = "skipped_noise"
    SKIPPED_DUP = "skipped_dup"
    QUEUED_DOWNLOAD = "queued_download"
    NEEDS_REVIEW = "needs_review"  # F09.4 A016.1: parked for operator disposition
    DOWNLOADED = "downloaded"
    PARSED = "parsed"
    INDEXED = "indexed"
    FAILED = "failed"


def _norm_title(title: str) -> str:
    return " ".join(title.casefold().split()).strip()


def _parse_filing_date(value: Any) -> date | None:
    if value is None or value == "":
        return None
    if isinstance(value, date) and not isinstance(value, datetime):
        return value
    text = " ".join(str(value).strip().split())
    try:
        return date.fromisoformat(text)
    except ValueError:
        pass
    for fmt in ("%d %b %Y", "%d %b %y", "%d %B %Y", "%d %B %y"):
        try:
            return datetime.strptime(text.upper(), fmt).date()
        except ValueError:
            continue
    return None


class DocumentMetadata(BaseModel):
    model_config = ConfigDict(extra="ignore")

    doc_id: str
    doc_type: DocType
    source_system: SourceSystem
    title: str
    filing_date: date | None = None
    symbol: str | None = None
    isin: str | None = None
    company_name: str | None = None
    fiscal_period: str | None = None
    category: str | None = None
    source_url: str | None = None
    local_path: str | None = None
    sha256: str | None = None
    file_size_bytes: int | None = None
    supersedes_doc_id: str | None = None
    legacy_circular_id: str | None = None
    tier: str | None = None  # F09.8: tier2/tier3, NULL for Tier 1/F001 rows
    url_kind: str | None = None  # F09.8: pdf/zip/html/unknown hint from direct URL

    @field_validator("title", "doc_id")
    @classmethod
    def _not_blank(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("must not be blank")
        return value

    @field_validator("symbol", "company_name", "fiscal_period", "category", "source_url", "local_path", "legacy_circular_id", "supersedes_doc_id", "tier", "url_kind")
    @classmethod
    def _strip_optional(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        return value or None

    @field_validator("symbol")
    @classmethod
    def _symbol_upper(cls, value: str | None) -> str | None:
        return value.upper() if value else value

    @field_validator("isin")
    @classmethod
    def _isin_normalize(cls, value: str | None) -> str | None:
        if value is None:
            return None
        normalized = value.strip().upper()
        if not normalized:
            return None
        if not ISIN_RE.match(normalized):
            raise ValueError(f"invalid ISIN: {value!r}")
        return normalized

    @field_validator("filing_date", mode="before")
    @classmethod
    def _date_parse(cls, value: Any) -> date | None:
        return _parse_filing_date(value)

    @property
    def dedup_key(self) -> str:
        title_hash = hashlib.sha256(_norm_title(self.title).encode("utf-8")).hexdigest()[:12]
        return f"{self.isin or ''}|{self.filing_date.isoformat() if self.filing_date else ''}|{self.doc_type.value}|{title_hash}"


def from_legacy_circular_json(raw: dict[str, Any], pdf_path: Path) -> DocumentMetadata:
    """Adapt one F001 metadata record. Legacy ``page`` is explicitly dropped."""
    circular_id = str(raw.get("circular_id") or Path(pdf_path).stem)
    stocks = raw.get("stocks") or []
    symbol = stocks[0] if isinstance(stocks, list) and stocks and isinstance(stocks[0], str) else None
    return DocumentMetadata(
        doc_id=f"exchangecirculars:{circular_id}",
        doc_type=DocType.EXCHANGE_CIRCULAR,
        source_system=SourceSystem.EXCHANGECIRCULARS,
        title=str(raw.get("title") or Path(pdf_path).stem),
        filing_date=_parse_filing_date(raw.get("date")),
        symbol=symbol,
        category=str(raw["category"]) if raw.get("category") else None,
        source_url=str(raw.get("link") or raw.get("document_url") or "") or None,
        local_path=str(pdf_path),
        legacy_circular_id=circular_id,
    )
