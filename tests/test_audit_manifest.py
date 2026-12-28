"""F09.5 offline tests: audit aggregations against a temp SQLite manifest."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import audit_manifest

from nse_rag.manifest import Manifest
from nse_rag.schema import DocType, DocumentMetadata, IngestStatus, SourceSystem


def rec(doc_id, doc_type=DocType.REG30_EVENT, filing_date="2026-12-10", category="Outcome of Board Meeting",
        source_url="https://nsearchives.nseindia.com/x.pdf", title="Outcome of board meeting"):
    return DocumentMetadata(
        doc_id=doc_id, doc_type=doc_type, source_system=SourceSystem.NSE, title=title,
        filing_date=filing_date, symbol="RELIANCE", isin="INE002A01018",
        category=category, source_url=source_url)


def build_manifest(path: Path) -> None:
    with Manifest(path) as manifest:
        manifest.upsert_discovered([
            rec("nse:1"),
            rec("nse:2", filing_date="2026-11-10", title="Outcome of board meeting two",
                source_url="https://evil.example.com/y.pdf"),
            rec("nse:6", filing_date="2026-12-05", title="Outcome of board meeting four",
                source_url="https://nsearchives.nseindia.in/z.pdf"),
            rec("nse:3", doc_type=DocType.TRANSCRIPT, filing_date="2025-03-01",
                category="Earnings Call Transcript", title="Transcript of concall"),
            rec("nse:4", title="Trading window closure notice", category="Trading Window"),
            rec("nse:5", filing_date="2022-01-15", title="Outcome of board meeting three"),
        ])
        manifest.mark_status("nse:1", IngestStatus.QUEUED_DOWNLOAD)
        manifest.mark_status("nse:2", IngestStatus.QUEUED_DOWNLOAD)
        manifest.mark_status("nse:3", IngestStatus.QUEUED_DOWNLOAD)
        manifest.mark_status("nse:6", IngestStatus.QUEUED_DOWNLOAD)
        # nse:4 stays discovered (noise triage happens in the real pipeline);
        # audit counts it via filter_reason=None only if dropped.
        manifest.mark_status("nse:4", IngestStatus.SKIPPED_NOISE, filter_reason="noise:trading window")
        # nse:5 stays discovered.


def test_collect_stats(tmp_path):
    db = tmp_path / "manifest.sqlite3"
    build_manifest(db)
    stats = audit_manifest.collect_stats(db)
    assert stats["total_documents"] == 6
    assert stats["stage_totals"] == {"queued_download": 4, "skipped_noise": 1, "discovered": 1}
    assert stats["drop_pct"] == 16.67
    assert stats["queued_by_doc_type_year"] == {
        "reg30_event": {"2026": 3},
        "transcript": {"2025": 1},
    }
    assert stats["dec_2026_slice_queued"] == 2
    assert {e["title"] for e in stats["top_reg30_titles"]} == {"Outcome of board meeting", "Outcome of board meeting two", "Outcome of board meeting four"}
    assert stats["url_validity_by_doc_type"]["reg30_event"] == {"total": 3, "valid_official": 2, "valid_pct": 66.67}
    assert stats["top_filter_reasons"] == [{"filter_reason": "noise:trading window", "n": 1}]
    assert stats["queued_valid_official_url"] == 3
    assert stats["queued_valid_url_pct"] == 75.0
    assert stats["projected_chunks"] == 4 * 10.1
    assert stats["projected_chunks_pct_of_cap"] == round(100.0 * 40.4 / 1_000_000, 2)


def test_render_markdown_contains_sections(tmp_path):
    db = tmp_path / "manifest.sqlite3"
    build_manifest(db)
    md = audit_manifest.render_markdown(audit_manifest.collect_stats(db))
    for needle in ["# Manifest Audit", "## Stage totals", "## Queued by doc_type x year",
                   "December 2026 slice", "## Reg 30 noise diagnostics", "Projected chunks"]:
        assert needle in md


def test_audit_is_read_only(tmp_path):
    db = tmp_path / "manifest.sqlite3"
    build_manifest(db)
    before = db.read_bytes()
    audit_manifest.collect_stats(db)
    assert db.read_bytes() == before
