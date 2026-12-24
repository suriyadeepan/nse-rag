"""Shared pre-fusion metadata filters (F09.2 R006).

Validated with the same rules as F09.1 canonical schema (ISIN regex,
symbol upper-casing, DocType enum, ISO dates). Omitted fields mean
unfiltered; missing filing_date never matches a date-bounded filter.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timezone

from qdrant_client import models

from nse_rag.schema import ISIN_RE, DocType


def _norm_date(value: object, field: str) -> date | None:
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = str(value).strip()
    try:
        return date.fromisoformat(text)
    except ValueError:
        raise ValueError(f"invalid {field} date: {value!r} (expected ISO YYYY-MM-DD)") from None


@dataclass(frozen=True)
class QueryFilter:
    symbol: str | None = None
    isin: str | None = None
    doc_type: str | None = None
    from_date: date | None = None
    to_date: date | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "symbol", (self.symbol.strip().upper() or None) if self.symbol else None)
        if self.isin:
            isin = self.isin.strip().upper()
            if not ISIN_RE.match(isin):
                raise ValueError(f"invalid ISIN: {self.isin!r}")
            object.__setattr__(self, "isin", isin)
        if self.doc_type:
            value = self.doc_type.value if isinstance(self.doc_type, DocType) else str(self.doc_type).strip()
            if value not in {d.value for d in DocType}:
                raise ValueError(f"invalid doc_type: {self.doc_type!r}")
            object.__setattr__(self, "doc_type", value)
        object.__setattr__(self, "from_date", _norm_date(self.from_date, "from_date"))
        object.__setattr__(self, "to_date", _norm_date(self.to_date, "to_date"))
        if self.from_date and self.to_date and self.from_date > self.to_date:
            raise ValueError("from_date must be on or before to_date")

    @property
    def is_empty(self) -> bool:
        return self.symbol is None and self.isin is None and self.doc_type is None and self.from_date is None and self.to_date is None

    def to_qdrant_filter(self) -> models.Filter | None:
        """Translate to a Qdrant filter applied identically to both fusion prefetches."""
        if self.is_empty:
            return None
        must: list[models.Condition] = []
        for field_name, value in (("symbol", self.symbol), ("isin", self.isin), ("doc_type", self.doc_type)):
            if value is not None:
                must.append(models.FieldCondition(key=field_name, match=models.MatchValue(value=value)))
        if self.from_date is not None or self.to_date is not None:
            must.append(models.FieldCondition(
                key="filing_date",
                range=models.DatetimeRange(
                    gte=datetime.combine(self.from_date, time.min, tzinfo=timezone.utc) if self.from_date else None,
                    lte=datetime.combine(self.to_date, time.max, tzinfo=timezone.utc) if self.to_date else None,
                ),
            ))
        return models.Filter(must=must) if must else None
