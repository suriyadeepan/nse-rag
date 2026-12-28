"""F09.1 schema validation + legacy adapter tests."""

import pytest
from pydantic import ValidationError

from nse_rag.schema import (
    DocType,
    DocumentMetadata,
    IngestStatus,
    SourceSystem,
    from_legacy_circular_json,
)


def _meta(**kw):
    base = dict(doc_id="nse:1", doc_type="exchange_circular", source_system="nse", title="T")
    base.update(kw)
    return DocumentMetadata(**base)


def test_all_enum_values():
    assert len(DocType) == 13
    assert len(SourceSystem) == 8
    assert len(IngestStatus) == 9  # + needs_review (F09.4 A016.1)
    assert DocType.EXCHANGE_CIRCULAR.value == "exchange_circular"


def test_isin_normalized_and_validated():
    assert _meta(isin="ine336h01023").isin == "INE336H01023"
    with pytest.raises(ValidationError):
        _meta(isin="XX123")
    assert _meta(isin="  ").isin is None


def test_symbol_and_date_normalization():
    m = _meta(symbol=" gayaproj ", filing_date="2026-04-01")
    assert m.symbol == "GAYAPROJ"
    assert m.filing_date.isoformat() == "2026-04-01"
    assert _meta(filing_date="31 DEC 25").filing_date.isoformat() == "2025-12-31"
    assert _meta(filing_date="not a date").filing_date is None
    assert _meta(filing_date=None).filing_date is None


def test_extra_ignored_and_blank_rejected():
    m = DocumentMetadata(doc_id="nse:1", doc_type="exchange_circular", source_system="nse", title="T", page=9, bogus=1)
    assert not hasattr(m, "page")
    with pytest.raises(ValidationError):
        _meta(title="  ")


def test_dedup_key_stable_and_title_sensitive():
    a = _meta(isin="INE336H01023", filing_date="2026-04-01", title="Revocation  of Suspension")
    b = _meta(doc_id="bse:9", isin="INE336H01023", filing_date="2026-04-01", title="revocation of suspension")
    assert a.dedup_key == b.dedup_key
    assert a.dedup_key.startswith("INE336H01023|2026-04-01|exchange_circular|")
    assert _meta(title="Other").dedup_key != a.dedup_key


def test_legacy_adapter_drops_page_and_maps_fields(tmp_path):
    pdf = tmp_path / "abc123.pdf"
    raw = {
        "circular_id": "abc123",
        "title": "Some Circular",
        "date": "01 APR 26",
        "category": "trading",
        "source": "NSE",
        "page": 7,
        "link": "https://example.invalid/x",
        "stocks": ["GAYAPROJ"],
    }
    m = from_legacy_circular_json(raw, pdf)
    assert m.doc_id == "exchangecirculars:abc123"
    assert m.doc_type == DocType.EXCHANGE_CIRCULAR
    assert m.source_system == SourceSystem.EXCHANGECIRCULARS
    assert m.legacy_circular_id == "abc123"
    assert m.filing_date.isoformat() == "2026-04-01"
    assert m.symbol == "GAYAPROJ"
    assert m.local_path == str(pdf)
    assert not hasattr(m, "page")
    assert "7" not in m.dedup_key
