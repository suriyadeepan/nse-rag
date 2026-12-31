"""F10.2 offline tests: scoped download, landing pages, HTML verification.

Stubbed HTTP only. No network, no credentials.
"""
from __future__ import annotations

import sys
from datetime import date
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from nse_rag.manifest import Manifest
from nse_rag.schema import DocType, DocumentMetadata, IngestStatus, SourceSystem
from nse_rag.triage import TriageConfig

import download_queued as dq

CONFIG = TriageConfig.from_file(Path(__file__).resolve().parents[1] / "config" / "tier1_filters.json")
PDF_BYTES = b"%PDF-1.4\n" + b"x" * 6000
GOOD_WORDS = " ".join(["rating"] * 60)


def make_rec(**overrides):
    base = {
        "doc_id": "crisil:1", "doc_type": DocType.CREDIT_RATING, "source_system": SourceSystem.CRISIL,
        "title": "Acme Limited: Rating Watch", "filing_date": "2026-12-24",
        "company_name": "Acme Limited", "category": "Credit Rating",
        "source_url": "https://www.crisilratings.com/detail/1", "url_kind": "html",
    }
    base.update(overrides)
    return DocumentMetadata(**base)


def good_page(company="Acme Limited", extra=""):
    body = f"<html><head><title>{company} rating</title></head><body><h1>{company}</h1><p>{GOOD_WORDS} {extra}</p></body></html>"
    return body.encode()


class FakeStreamResponse:
    def __init__(self, data: bytes, status=200):
        self._data = data
        self.status_code = status

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def iter_bytes(self):
        yield self._data

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")


class FakeClient:
    def __init__(self, mapping, statuses=None):
        self.mapping = mapping
        self.statuses = statuses or {}
        self.requests = []

    def stream(self, method, url):
        self.requests.append(url)
        return FakeStreamResponse(self.mapping.get(url, b""), status=self.statuses.get(url, 200))


def queued_manifest(tmp_path, record):
    manifest = Manifest(tmp_path / "m.sqlite3")
    manifest.upsert_discovered([record])
    manifest.mark_status(record.doc_id, IngestStatus.QUEUED_DOWNLOAD, filter_reason="keep:f102")
    return manifest


def run_one(tmp_path, record, client):
    manifest = queued_manifest(tmp_path, record)
    status = dq.download_one(client, record, manifest, tmp_path / "raw", CONFIG, sleep=lambda s: None, pace_seconds=0)
    return manifest, status


# --- hosts -------------------------------------------------------------------

def test_tier23_official_hosts_allowed():
    for url in [
        "https://www.crisilratings.com/en/home/x.html",
        "https://www.indiaratings.co.in/pressrelease/x",
        "https://www.careratings.com/ratings/x",
        "https://www.sebi.gov.in/sebiweb/home/x.html",
        "https://www.icra.in/Rating/RatingDetails?Id=1",
        "https://nsearchives.nseindia.com/x.pdf",
    ]:
        assert dq.host_allowed(url), url
    assert not dq.host_allowed("https://crisilratings.com.evil.example.com/x.html")
    assert not dq.host_allowed("https://evil.example.com/x.pdf")
    assert not dq.host_allowed(None)


def test_non_official_host_failed_not_fetched(tmp_path):
    record = make_rec(doc_id="evil:1", source_url="https://evil.example.com/x.pdf", url_kind="pdf")
    client = FakeClient({record.source_url: PDF_BYTES})
    manifest, status = run_one(tmp_path, record, client)
    assert status == "failed"
    assert client.requests == []
    manifest.close()


# --- scope -------------------------------------------------------------------

def test_select_records_scope_required_and_filters():
    keep = make_rec(doc_id="a", filing_date="2026-12-24")
    old = make_rec(doc_id="b", filing_date="2026-01-01")
    undated = make_rec(doc_id="c", filing_date=None)
    with pytest.raises(ValueError):
        dq.select_records([keep])
    got = dq.select_records([keep, old, undated], start=date(2026, 12, 21), end=date(2026, 12, 29))
    assert [r.doc_id for r in got] == ["a"]
    got2 = dq.select_records([keep, old], doc_ids=["b", "missing"])
    assert [r.doc_id for r in got2] == ["b"]


# --- landing pages -------------------------------------------------------------

def test_landing_page_one_pdf_link_downloads_pdf(tmp_path):
    record = make_rec()
    page = b'<html><body><a href="https://www.crisilratings.com/files/r.pdf">PDF</a> Acme</body></html>'
    client = FakeClient({record.source_url: page, "https://www.crisilratings.com/files/r.pdf": PDF_BYTES})
    manifest, status = run_one(tmp_path, record, client)
    assert status == "downloaded"
    row = manifest.get(record.doc_id)
    assert row["local_path"].endswith(".pdf") and Path(row["local_path"]).exists()
    assert manifest.raw_meta(record.doc_id)["resolved_pdf_url"] == "https://www.crisilratings.com/files/r.pdf"
    assert row["filter_reason"] == "keep:f102"  # F10.1 reason preserved
    manifest.close()


def test_landing_page_no_pdf_link_saves_verified_html(tmp_path):
    record = make_rec()
    client = FakeClient({record.source_url: good_page()})
    manifest, status = run_one(tmp_path, record, client)
    assert status == "downloaded"
    row = manifest.get(record.doc_id)
    assert row["local_path"].endswith(".html") and Path(row["local_path"]).exists()
    meta = manifest.raw_meta(record.doc_id)
    assert meta["download_kind"] == "html" and meta["content_words"] >= 50
    assert meta["html_identity"] == "verified"
    manifest.close()


def test_landing_page_many_pdf_links_saves_html_flagged(tmp_path):
    record = make_rec()
    page = good_page(extra='<a href="https://www.crisilratings.com/a.pdf">a</a> <a href="https://www.crisilratings.com/b.pdf">b</a>')
    client = FakeClient({record.source_url: page})
    manifest, status = run_one(tmp_path, record, client)
    assert status == "downloaded"
    meta = manifest.raw_meta(record.doc_id)
    assert len(meta["ambiguous_pdf_links"]) == 2
    assert manifest.get(record.doc_id)["local_path"].endswith(".html")
    manifest.close()


def test_landing_page_bad_resolved_pdf_falls_back_to_html(tmp_path):
    record = make_rec()
    page = good_page(extra='<a href="https://www.crisilratings.com/files/r.pdf">PDF</a>')
    client = FakeClient({record.source_url: page, "https://www.crisilratings.com/files/r.pdf": b"not a pdf " * 1000})
    manifest, status = run_one(tmp_path, record, client)
    assert status == "downloaded"
    assert manifest.get(record.doc_id)["local_path"].endswith(".html")
    manifest.close()


def test_direct_pdf_bad_magic_still_fails(tmp_path):
    record = make_rec(doc_id="care:1", source_url="https://www.careratings.com/x.pdf", url_kind="pdf")
    client = FakeClient({record.source_url: b"<html>nope</html>" + b"x" * 6000})
    manifest, status = run_one(tmp_path, record, client)
    assert status == "failed"
    assert "magic" in manifest.get(record.doc_id)["error_message"]
    manifest.close()


def test_403_fails_fast_once(tmp_path):
    record = make_rec()
    client = FakeClient({record.source_url: b""}, statuses={record.source_url: 403})
    manifest, status = run_one(tmp_path, record, client)
    assert status == "failed"
    assert client.requests.count(record.source_url) == 1
    assert "403" in manifest.get(record.doc_id)["error_message"]
    manifest.close()


# --- HTML verification (5b) ------------------------------------------------------

def test_html_thin_content_failed(tmp_path):
    record = make_rec()
    page = b"<html><body><p>Acme Limited short page</p></body></html>"
    manifest, status = run_one(tmp_path, record, FakeClient({record.source_url: page}))
    assert status == "failed"
    assert manifest.get(record.doc_id)["error_message"] == "html_thin_content"
    manifest.close()


def test_html_error_page_failed(tmp_path):
    record = make_rec()
    filler = " ".join(["word"] * 80)
    page = f"<html><head><title>404 Not Found</title></head><body><p>Page Not Found Acme {filler}</p></body></html>".encode()
    manifest, status = run_one(tmp_path, record, FakeClient({record.source_url: page}))
    assert status == "failed"
    assert manifest.get(record.doc_id)["error_message"] == "html_error_page"
    manifest.close()


def test_html_wrong_company_failed(tmp_path):
    record = make_rec()
    manifest, status = run_one(tmp_path, record, FakeClient({record.source_url: good_page(company="Beta Industries")}))
    assert status == "failed"
    assert manifest.get(record.doc_id)["error_message"] == "html_wrong_document"
    manifest.close()


def test_verify_html_rereads_disk_and_checks_sha(tmp_path):
    record = make_rec()
    target = tmp_path / "page.html"
    target.write_bytes(good_page())
    verdict = dq.verify_html_file(target, record)
    assert verdict["ok"] and verdict["identity"] == "verified" and verdict["content_words"] >= 50
    tampered = dq.verify_html_file(target, record, expected_sha="0" * 64)
    assert not tampered["ok"] and tampered["reason"] == "html_sha_mismatch"


def test_indra_landing_uses_detail_api(tmp_path):
    record = make_rec(
        doc_id="ind_ra:1", source_system=SourceSystem.IND_RA,
        source_url="https://www.indiaratings.co.in/pressrelease/87734", url_kind="unknown",
        company_name="Acme Limited",
    )
    payload = (
        b'[{"pressReleaseTitle": "Acme rating", "overviewHTML": "<p>Acme Limited '
        + GOOD_WORDS.encode() + b'</p>", "keyRatingDrivers": "<p>drivers</p>"}]'
    )
    api_url = "https://www.indiaratings.co.in/pressReleases/GetPressreleaseData?pressReleaseId=87734"
    client = FakeClient({api_url: payload})
    manifest, status = run_one(tmp_path, record, client)
    assert status == "downloaded"
    assert client.requests == [api_url]  # JS shell page itself never fetched
    row = manifest.get(record.doc_id)
    assert row["local_path"].endswith(".html")
    assert manifest.raw_meta(record.doc_id)["source_api"] == api_url
    manifest.close()


def test_generic_landing_pdf_rejected_by_identity(tmp_path):
    fitz = pytest.importorskip("fitz")
    generic = tmp_path / "generic.pdf"
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((72, 72), "SEBI Industry Classification Structure generic circular text " * 5)
    doc.save(generic)
    doc.close()
    record = make_rec(company_name=None, title="ODYSSEY 2026: Crisil AA+ Series A1 PTCs")
    assert dq.pdf_identity_ok(generic, record) is False
    own = tmp_path / "own.pdf"
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((72, 72), "ODYSSEY 2026 Series A1 PTCs converted rating")
    doc.save(own)
    doc.close()
    assert dq.pdf_identity_ok(own, record) is True


def test_extract_pdf_links_finds_sebi_iframe_embed():
    page = (
        "<iframe src='../../../web/?file=https://www.sebi.gov.in/sebi_data/"
        "attachdocs/dec-2026/12345.pdf' width='100%'></iframe>"
    )
    links = dq.extract_pdf_links(page, "https://www.sebi.gov.in/filings/public-issues/dec-2026/x_106491.html")
    assert links == ["https://www.sebi.gov.in/sebi_data/attachdocs/dec-2026/12345.pdf"]


def test_landing_url_serving_pdf_saved_as_pdf_not_html(tmp_path):
    # ICRA GetRationalReportFilePdf URLs serve PDF bytes at a non-.pdf URL;
    # old path saved them as HTML and failed html_bad_encoding on every retry.
    record = make_rec(
        doc_id="icra:147386", source_system=SourceSystem.ICRA,
        title="Vodafone Idea Limited: Rating assigned", company_name="Vodafone Idea Limited",
        source_url="https://www.icra.in/Rating/GetRationalReportFilePdf?Id=147386", url_kind="html")
    client = FakeClient({record.source_url: PDF_BYTES})
    manifest, status = run_one(tmp_path, record, client)
    assert status == "downloaded"
    saved = list((tmp_path / "raw").rglob("*.pdf"))
    assert len(saved) == 1 and saved[0].read_bytes()[:5] == b"%PDF-"
    manifest.close()
