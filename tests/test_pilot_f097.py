"""F09.7 pilot tools: sample quotas, doc_ids filters, text check. Offline only."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import check_pilot_text as text_mod
import select_pilot_sample as sample_mod

from nse_rag.manifest import Manifest
from nse_rag.reg30_classifier import Reg30Output, StubClassifier, run_classification
from nse_rag.schema import DocType, DocumentMetadata, IngestStatus, SourceSystem
from nse_rag.triage import TriageConfig

CONFIG = TriageConfig.from_file(Path(__file__).resolve().parents[1] / "config" / "tier1_filters.json")
ISIN = "INE002A01018"


def rec(doc_id, doc_type, title="Title", category="Cat"):
    return DocumentMetadata(
        doc_id=doc_id, doc_type=doc_type, source_system=SourceSystem.NSE,
        title=title, filing_date="2026-12-01", symbol="RELIANCE", isin=ISIN,
        category=category, source_url="https://nsearchives.nseindia.in/corporate/x.pdf",
    )


def pool():
    records = []
    for i in range(25):
        records.append(rec(f"t:{i}", DocType.TRANSCRIPT))
        records.append(rec(f"p:{i}", DocType.INVESTOR_PRESENTATION))
        records.append(rec(f"f:{i}", DocType.FINANCIAL_RESULT))
        records.append(rec(f"a:{i}", DocType.REG30_EVENT, title="Updates", category="Updates"))
        records.append(rec(f"o:{i}", DocType.REG30_EVENT, title="Appointment of CFO", category="Material event intimation"))
    return records


def test_sample_quotas_and_reg30_mix():
    picked = sample_mod.select_sample(pool(), CONFIG, seed=7)
    assert len(picked) == 100
    counts = {}
    for r in picked:
        counts[r.doc_type] = counts.get(r.doc_type, 0) + 1
    assert counts == {DocType.TRANSCRIPT: 20, DocType.INVESTOR_PRESENTATION: 20,
                      DocType.FINANCIAL_RESULT: 20, DocType.REG30_EVENT: 40}
    reg30 = [r for r in picked if r.doc_type is DocType.REG30_EVENT]
    assert sum(1 for r in reg30 if r.doc_id.startswith("a:")) == 20
    assert sum(1 for r in reg30 if r.doc_id.startswith("o:")) == 20
    # reproducible
    again = sample_mod.select_sample(pool(), CONFIG, seed=7)
    assert [r.doc_id for r in again] == [r.doc_id for r in picked]


def test_sample_raises_when_pool_short():
    import pytest
    with pytest.raises(ValueError):
        sample_mod.select_sample(pool()[:10], CONFIG, seed=7)


def test_classification_doc_ids_filter(tmp_path):
    records = [rec(f"nse:{i}", DocType.REG30_EVENT, title="Updates", category="Updates") for i in range(3)]
    with Manifest(tmp_path / "m.sqlite3") as manifest:
        manifest.upsert_discovered(records)
        for r in records:
            manifest.mark_status(r.doc_id, IngestStatus.QUEUED_DOWNLOAD)
        stub = StubClassifier(lambda inp: Reg30Output(decision="DROP", category="other", materiality="LOW", reason="x", confidence=0.95))
        counts = run_classification(manifest, stub, doc_ids={"nse:1"})
        assert counts == {"drop": 1}
        assert manifest.get("nse:0")["status"] == "queued_download"
        assert manifest.get("nse:2")["status"] == "queued_download"


def test_text_check_real_pdf(tmp_path):
    import fitz
    path = tmp_path / "x.pdf"
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((72, 72), "Hello pilot text")
    doc.save(path)
    doc.close()
    got = text_mod.check_file(path)
    assert got["ok"] is True and got["pages"] == 1 and got["text_chars"] > 0


def test_text_check_missing_file(tmp_path):
    got = text_mod.check_file(tmp_path / "nope.pdf")
    assert got["ok"] is False and got["error"]
