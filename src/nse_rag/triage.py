"""Deterministic pre-download triage (F09.3 Stage 2).

Reads manifest metadata only — never touches the network or PDFs. Every
record leaves triage either queued_download or skipped_* with a recorded
filter_reason. Rules live in config/tier1_filters.json (A003 fail-closed:
unknown reported size passes; known out-of-bounds sizes are excluded).
"""

from __future__ import annotations

import argparse
import json
from dataclasses import dataclass
from pathlib import Path

from nse_rag.manifest import Manifest
from nse_rag.schema import DocType, DocumentMetadata, IngestStatus
from nse_rag.universe import EquityUniverse, load_universe

TIER1_DOC_TYPES = (
    DocType.TRANSCRIPT,
    DocType.INVESTOR_PRESENTATION,
    DocType.FINANCIAL_RESULT,
    DocType.REG30_EVENT,
)


@dataclass(frozen=True)
class TriageConfig:
    min_file_size_bytes: int = 5_120
    max_file_size_bytes: int = 52_428_800
    doc_type_categories: dict[str, tuple[str, ...]] = ()
    doc_type_keywords: dict[str, tuple[str, ...]] = ()
    noise_categories: tuple[str, ...] = ()
    materiality_keywords: tuple[str, ...] = ()

    @classmethod
    def from_file(cls, path: Path) -> "TriageConfig":
        data = json.loads(path.read_text(encoding="utf-8"))

        def as_map(value) -> dict[str, tuple[str, ...]]:
            return {k: tuple(v) for k, v in (value or {}).items()}

        return cls(
            min_file_size_bytes=int(data.get("min_file_size_bytes", 5_120)),
            max_file_size_bytes=int(data.get("max_file_size_bytes", 52_428_800)),
            doc_type_categories=as_map(data.get("doc_type_categories")),
            doc_type_keywords=as_map(data.get("doc_type_keywords")),
            noise_categories=tuple(data.get("noise_categories", ())),
            materiality_keywords=tuple(data.get("materiality_keywords", ())),
        )


def default_config_path() -> Path:
    return Path(__file__).resolve().parents[2] / "config" / "tier1_filters.json"


def _normalize(text: str) -> str:
    return " ".join(text.casefold().split())


def _matches(text: str, needles) -> str | None:
    haystack = _normalize(text)
    for needle in needles:
        if _normalize(needle) in haystack:
            return needle
    return None


def map_doc_type(category: str | None, title: str | None, config: TriageConfig) -> DocType | None:
    """Explicit category first, then title keywords; None = unmapped."""
    if category:
        for doc_type, needles in config.doc_type_categories.items():
            if _matches(category, needles):
                return DocType(doc_type)
    if title:
        for doc_type, needles in config.doc_type_keywords.items():
            if _matches(title, needles):
                return DocType(doc_type)
    return None


@dataclass(frozen=True)
class TriageDecision:
    status: IngestStatus
    reason: str | None
    doc_type: DocType | None = None
    resolved_isin: str | None = None


def classify_record(rec: DocumentMetadata, universe: EquityUniverse, config: TriageConfig) -> TriageDecision:
    category = rec.category or rec.title or ""
    # 1. Universe gate (A003: verified ISIN resolution only, never name guessing)
    resolved_isin = universe.resolve_isin(isin=rec.isin, symbol=rec.symbol)
    if not resolved_isin:
        return TriageDecision(IngestStatus.SKIPPED_NOISE, "missing_isin")
    if not universe.contains_isin(resolved_isin):
        return TriageDecision(IngestStatus.SKIPPED_NOISE, "outside_universe", resolved_isin=resolved_isin)
    # 2. Hard-drop noise
    noise_hit = _matches(category, config.noise_categories) or _matches(rec.title or "", config.noise_categories)
    if noise_hit:
        return TriageDecision(IngestStatus.SKIPPED_NOISE, f"noise:{noise_hit}", resolved_isin=resolved_isin)
    # 3. Size bounds — only when upstream reports a size (unknown passes, A003)
    if rec.file_size_bytes is not None and not (config.min_file_size_bytes <= rec.file_size_bytes <= config.max_file_size_bytes):
        return TriageDecision(IngestStatus.SKIPPED_NOISE, "size_out_of_bounds", resolved_isin=resolved_isin)
    # 4. Tier 1 mapping
    doc_type = map_doc_type(rec.category, rec.title, config)
    if doc_type is not None:
        return TriageDecision(IngestStatus.QUEUED_DOWNLOAD, None, doc_type, resolved_isin)
    # 5. Gray area: generic updates need a materiality keyword -> reg30_event
    if _matches(category + " " + (rec.title or ""), config.materiality_keywords):
        return TriageDecision(IngestStatus.QUEUED_DOWNLOAD, None, DocType.REG30_EVENT, resolved_isin)
    # F09.6: no bypass for a stored Tier 1 doc_type. Unmapped rows (incl.
    # legacy rows defaulted to reg30_event at harvest) must earn their place
    # via a materiality keyword above, else they are noise.
    return TriageDecision(IngestStatus.SKIPPED_NOISE, "non_material_update", DocType.UNKNOWN, resolved_isin)


def run_triage(manifest: Manifest, universe: EquityUniverse, config: TriageConfig) -> dict[str, int]:
    counts: dict[str, int] = {}
    for rec in manifest.records_by_status(IngestStatus.DISCOVERED):
        decision = classify_record(rec, universe, config)
        if decision.resolved_isin != rec.isin or (decision.doc_type and decision.doc_type != rec.doc_type):
            manifest.update_metadata(rec.doc_id, isin=decision.resolved_isin or rec.isin, doc_type=decision.doc_type or rec.doc_type)
        manifest.mark_status(rec.doc_id, decision.status, filter_reason=decision.reason)
        key = decision.status.value
        counts[key] = counts.get(key, 0) + 1
    return counts


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="nse_rag.triage", description="Deterministic Tier 1 triage (no downloads)")
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--universe", type=Path, required=True)
    parser.add_argument("--config", type=Path, default=default_config_path())
    args = parser.parse_args(argv)
    universe = load_universe(args.universe)
    config = TriageConfig.from_file(args.config)
    with Manifest(args.manifest) as manifest:
        counts = run_triage(manifest, universe, config)
    print("triage counts:", counts)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
