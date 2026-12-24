"""Equity universe reference data (F09.3 A001).

Local, versioned CSV snapshot of the NSE securities-available-for-trading
list (EQUITY_L): isin, symbol, bse_scrip, company_name. Symbol/scrip lookups
resolve an ISIN only when the mapping is unique — ambiguous mappings return
None (fail closed, A003); company names are never used for guessing.
"""

from __future__ import annotations

import csv
from dataclasses import dataclass, field
from pathlib import Path

from nse_rag.schema import ISIN_RE

UNIVERSE_COLUMNS = ("isin", "symbol", "bse_scrip", "company_name")


@dataclass(frozen=True)
class UniverseEntry:
    isin: str
    symbol: str
    bse_scrip: str | None
    company_name: str | None


@dataclass
class EquityUniverse:
    entries: list[UniverseEntry] = field(default_factory=list)
    effective_date: str | None = None
    _by_isin: dict[str, UniverseEntry] = field(default_factory=dict, repr=False)
    _by_symbol: dict[str, str | None] = field(default_factory=dict, repr=False)
    _by_scrip: dict[str, str | None] = field(default_factory=dict, repr=False)

    def __post_init__(self) -> None:
        for entry in self.entries:
            self._by_isin[entry.isin] = entry
            self._index(self._by_symbol, entry.symbol, entry.isin)
            if entry.bse_scrip:
                self._index(self._by_scrip, entry.bse_scrip, entry.isin)

    @staticmethod
    def _index(index: dict[str, str | None], key: str, isin: str) -> None:
        if key in index and index[key] != isin:
            index[key] = None  # ambiguous mapping -> fail closed
        else:
            index[key] = isin

    def __len__(self) -> int:
        return len(self.entries)

    def contains_isin(self, isin: str | None) -> bool:
        return bool(isin) and isin.upper() in self._by_isin

    def isin_for_symbol(self, symbol: str | None) -> str | None:
        return self._by_symbol.get(symbol.upper()) if symbol else None

    def isin_for_scrip(self, scrip: str | None) -> str | None:
        return self._by_scrip.get(str(scrip).strip()) if scrip else None

    def resolve_isin(self, *, isin=None, symbol=None, scrip=None) -> str | None:
        """Verified ISIN resolution: valid given ISIN, else unique lookup."""
        if isin and ISIN_RE.match(isin.strip().upper()):
            return isin.strip().upper()
        return self.isin_for_symbol(symbol) or self.isin_for_scrip(scrip)


def parse_universe_rows(rows) -> EquityUniverse:
    entries: list[UniverseEntry] = []
    seen: set[str] = set()
    for raw in rows:
        row = {(k or "").strip().lower(): (v or "").strip() for k, v in raw.items() if k}
        isin = row.get("isin", "").upper()
        symbol = row.get("symbol", "").upper()
        if not ISIN_RE.match(isin) or not symbol or isin in seen:
            continue
        seen.add(isin)
        entries.append(UniverseEntry(
            isin=isin,
            symbol=symbol,
            bse_scrip=row.get("bse_scrip") or None,
            company_name=row.get("company_name") or None,
        ))
    return EquityUniverse(entries=entries)


def load_universe(path: Path) -> EquityUniverse:
    effective_date: str | None = None
    with open(path, newline="", encoding="utf-8") as handle:
        lines = []
        for line in handle:
            if line.startswith("#"):
                if "effective_date" in line:
                    effective_date = line.split(":", 1)[-1].strip().lstrip("#").strip() or effective_date
                continue
            lines.append(line)
    universe = parse_universe_rows(csv.DictReader(lines))
    universe.effective_date = effective_date
    return universe
