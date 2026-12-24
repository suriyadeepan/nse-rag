import pytest

from nse_rag.filters import QueryFilter


def test_normalizes_symbol_isin_and_doc_type():
    f = QueryFilter(symbol=" infy ", isin="ine172a01021", doc_type="exchange_circular")
    assert f.symbol == "INFY"
    assert f.isin == "INE172A01021"
    assert f.doc_type == "exchange_circular"
    assert not f.is_empty


def test_empty_filter():
    assert QueryFilter().is_empty
    assert QueryFilter().to_qdrant_filter() is None


def test_invalid_isin_rejected():
    with pytest.raises(ValueError, match="ISIN"):
        QueryFilter(isin="BAD")


def test_invalid_doc_type_rejected():
    with pytest.raises(ValueError, match="doc_type"):
        QueryFilter(doc_type="nope")


def test_date_range_validation():
    f = QueryFilter(from_date="2024-01-01", to_date="2024-12-31")
    info = f.to_qdrant_filter()
    assert info is not None and len(info.must) == 1
    with pytest.raises(ValueError, match="from_date"):
        QueryFilter(from_date="2024-12-31", to_date="2024-01-01")
    with pytest.raises(ValueError, match="from_date"):
        QueryFilter(from_date="31-01-2024")
