"""F09.6 offline tests: controlled reset eligibility and safety."""

from __future__ import annotations

import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import retriage_manifest

from nse_rag.manifest import Manifest
from nse_rag.schema import DocType, DocumentMetadata, IngestStatus, SourceSystem


def rec(doc_id, doc_type=DocType.REG30_EVENT):
    return DocumentMetadata(doc_id=doc_id, doc_type=doc_type, source_system=SourceSystem.NSE,
                            title="Outcome of board meeting", symbol="RELIANCE", isin="INE002A01018")


def build(path: Path) -> None:
    with Manifest(path) as m:
        m.upsert_discovered([rec("nse:q"), rec("nse:n"), rec("nse:d"),
                             rec("ex:1", DocType.EXCHANGE_CIRCULAR), rec("nse:idx"),
                             rec("nse:fr", DocType.FINANCIAL_RESULT)])
        m.mark_status("nse:q", IngestStatus.QUEUED_DOWNLOAD)
        m.mark_status("nse:n", IngestStatus.SKIPPED_NOISE, filter_reason="non_material_update")
        m.mark_status("nse:d", IngestStatus.DOWNLOADED)
        m.mark_status("ex:1", IngestStatus.QUEUED_DOWNLOAD)
        m.mark_status("nse:idx", IngestStatus.INDEXED)
        m.mark_status("nse:fr", IngestStatus.QUEUED_DOWNLOAD)


def statuses(path: Path) -> dict:
    conn = sqlite3.connect(path)
    try:
        return dict(conn.execute("SELECT doc_id, status FROM documents"))
    finally:
        conn.close()


def test_dry_run_counts_and_changes_nothing(tmp_path):
    db = tmp_path / "m.sqlite3"
    build(db)
    conn = sqlite3.connect(db)
    counts = retriage_manifest.collect_counts(conn)
    conn.close()
    assert counts == {("queued_download", "reg30_event"): 1}
    assert statuses(db)["nse:q"] == "queued_download"


def test_apply_resets_only_eligible(tmp_path):
    db = tmp_path / "m.sqlite3"
    build(db)
    conn = sqlite3.connect(db)
    retriage_manifest.apply_reset(conn)
    conn.close()
    after = statuses(db)
    assert after["nse:q"] == "discovered"
    assert after["nse:n"] == "skipped_noise"  # old DROP rows are never re-judged
    assert after["nse:fr"] == "queued_download"  # non-Reg30 queued rows untouched
    assert after["nse:d"] == "downloaded" and after["nse:idx"] == "indexed"
    assert after["ex:1"] == "queued_download"  # circular untouched even if queued
