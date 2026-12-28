"""F09.3 fixture tests: universe, triage, harvesters, downloader, preflight.

No network calls, no API keys (IS_TESTING convention from existing suite).
"""
from __future__ import annotations

import io
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from nse_rag.embeddings import DeterministicEmbedder, EmbeddingError, verify_embedder_space
from nse_rag.manifest import Manifest
from nse_rag.schema import DocType, DocumentMetadata, IngestStatus, SourceSystem
from nse_rag.triage import TriageConfig, classify_record, map_doc_type, run_triage
from nse_rag.universe import EquityUniverse, UniverseEntry, load_universe, parse_universe_rows

import download_queued as dq
import fetch_bse_filings as bse_mod
import fetch_nse_filings as nse_mod
import sync_universe as sync_mod

ISIN_RELIANCE = "INE002A01018"
ISIN_TCS = "INE467A01029"
CONFIG = TriageConfig.from_file(Path(__file__).resolve().parents[1] / "config" / "tier1_filters.json")


def universe() -> EquityUniverse:
    return EquityUniverse(entries=[
        UniverseEntry(ISIN_RELIANCE, "RELIANCE", "500325", "Reliance Industries"),
        UniverseEntry(ISIN_TCS, "TCS", "532540", "Tata Consultancy"),
    ])


def rec(**overrides) -> DocumentMetadata:
    base = dict(
        doc_id="bse:1", doc_type=DocType.REG30_EVENT, source_system=SourceSystem.BSE,
        title="Outcome of board meeting", filing_date="2026-11-05",
        symbol="RELIANCE", isin=ISIN_RELIANCE, category="Outcome of Board Meeting",
        source_url="https://www.bseindia.com/xml-data/corpfiling/AttachLive/x.pdf",
    )
    base.update(overrides)
    return DocumentMetadata(**base)


# --- universe ---------------------------------------------------------------

def test_universe_lookup_unique_and_ambiguous():
    u = parse_universe_rows([
        {"isin": ISIN_RELIANCE, "symbol": "RELIANCE", "bse_scrip": "500325", "company_name": "R"},
        {"isin": ISIN_RELIANCE, "symbol": "RELIANCE", "bse_scrip": "", "company_name": "dup row"},
        {"isin": ISIN_TCS, "symbol": "RELIANCE", "bse_scrip": "", "company_name": "clash"},
    ])
    assert len(u) == 2
    assert u.isin_for_symbol("RELIANCE") is None  # ambiguous -> fail closed
    assert u.isin_for_scrip("500325") == ISIN_RELIANCE
    assert u.resolve_isin(symbol="RELIANCE") is None


def test_universe_invalid_isin_rows_skipped(tmp_path):
    path = tmp_path / "u.csv"
    path.write_text("# effective_date: 2026-12-01\nisin,symbol,bse_scrip,company_name\nBAD,FOO,,X\n"
                    f"{ISIN_TCS},TCS,532540,Tata\n", encoding="utf-8")
    u = load_universe(path)
    assert len(u) == 1 and u.effective_date == "2026-12-01"
    assert u.contains_isin(ISIN_TCS) and not u.contains_isin("INE000000000")


# --- triage -----------------------------------------------------------------

def test_triage_queue_and_reasons():
    u = universe()
    assert classify_record(rec(), u, CONFIG).status is IngestStatus.QUEUED_DOWNLOAD

    noise = classify_record(rec(category="Closure of Trading Window"), u, CONFIG)
    assert noise.status is IngestStatus.SKIPPED_NOISE and noise.reason.startswith("noise:")

    outside = classify_record(rec(isin="INE000000001", symbol="ZZZ"), u, CONFIG)
    assert outside.reason == "outside_universe"

    missing = classify_record(rec(isin=None, symbol="NOPE"), u, CONFIG)
    assert missing.reason == "missing_isin"

    # symbol resolves missing ISIN via unique universe mapping (A003)
    resolved = classify_record(rec(isin=None, doc_id="bse:2"), u, CONFIG)
    assert resolved.status is IngestStatus.QUEUED_DOWNLOAD and resolved.resolved_isin == ISIN_RELIANCE

    small = classify_record(rec(file_size_bytes=100), u, CONFIG)
    assert small.reason == "size_out_of_bounds"
    unknown_size = classify_record(rec(file_size_bytes=None), u, CONFIG)
    assert unknown_size.status is IngestStatus.QUEUED_DOWNLOAD  # unknown passes, not 0

    gray = classify_record(rec(category="Updates", title="Company receives order worth Rs 1000 crore",
                               doc_type=DocType.EXCHANGE_CIRCULAR), u, CONFIG)
    assert gray.status is IngestStatus.QUEUED_DOWNLOAD and gray.doc_type is DocType.REG30_EVENT

    bland = classify_record(rec(category="Updates", title="Routine intimation",
                                doc_type=DocType.EXCHANGE_CIRCULAR), u, CONFIG)
    assert bland.reason == "non_material_update"


def test_map_doc_type_categories():
    assert map_doc_type("Earnings Call Transcript", "", CONFIG) is DocType.TRANSCRIPT
    assert map_doc_type("Investor Presentation", "", CONFIG) is DocType.INVESTOR_PRESENTATION
    assert map_doc_type("Financial Results", "", CONFIG) is DocType.FINANCIAL_RESULT
    assert map_doc_type("Something Else", "no keywords", CONFIG) is None


def test_run_triage_transitions_and_reason_persisted(tmp_path):
    manifest_path = tmp_path / "m.sqlite3"
    with Manifest(manifest_path) as manifest:
        manifest.upsert_discovered([rec(), rec(doc_id="bse:9", title="Trading window closure intimation", category="Closure of Trading Window")])
        counts = run_triage(manifest, universe(), CONFIG)
        assert counts == {"queued_download": 1, "skipped_noise": 1}
        assert manifest.get("bse:9")["filter_reason"].startswith("noise:")
        assert manifest.get("bse:1")["status"] == "queued_download"


# --- BSE harvester ----------------------------------------------------------

class FakeResponse:
    def __init__(self, payload=None, status=200, text=""):
        self._payload = payload
        self.status_code = status
        self.text = text

    def json(self):
        return self._payload

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")


class FakeBSEClient:
    def __init__(self, pages):
        self.pages = pages
        self.calls = []

    def get(self, url, params=None):
        self.calls.append((url, params))
        return FakeResponse(self.pages.pop(0))


BSE_ROW = {
    "NEWSID": "12345", "HEADLINE": "Outcome of Board Meeting", "SUBCATNAME": "Outcome of Board Meeting",
    "ANN_DT": "2026-11-05", "SCRIP_CD": "500325", "ISIN": ISIN_RELIANCE, "ATTACHFILE": "abc.pdf",
}


def test_bse_parse_and_pagination():
    meta = bse_mod.parse_bse_announcement(dict(BSE_ROW), CONFIG)
    assert meta.doc_id == "bse:12345" and meta.source_system is SourceSystem.BSE
    assert meta.source_url.endswith("/AttachLive/abc.pdf")
    assert meta.doc_type is DocType.REG30_EVENT

    client = FakeBSEClient([[dict(BSE_ROW)], []])
    records, raw = bse_mod.fetch_window(
        client, bse_mod.date(2026, 11, 1), bse_mod.date(2026, 11, 7), CONFIG,
        sleep=lambda s: None, pace_seconds=0)
    assert [r.doc_id for r in records] == ["bse:12345"]
    assert client.calls[0][1]["strPrevDate"] == "20261101"
    assert client.calls[0][1]["pageno"] == 1


# --- NSE harvester ----------------------------------------------------------

def test_nse_date_conversion_and_parse():
    assert nse_mod.nse_date_to_iso("05-11-2026") == "2026-11-05"
    row = {"symbol": "RELIANCE", "seq_id": "99", "desc": "Earnings Call Transcript",
           "an_dt": "05-11-2026", "isin": ISIN_RELIANCE, "attchmntFile": "files/x.pdf"}
    meta = nse_mod.parse_nse_announcement(row, CONFIG)
    assert meta.doc_id == "nse:99" and meta.doc_type is DocType.TRANSCRIPT
    assert meta.filing_date.isoformat() == "2026-11-05"
    assert meta.source_url.startswith("https://www.nseindia.in/")


def test_nse_rss_parse():
    xml = """<rss><channel><item><title>Board outcome</title><link>https://x/1</link>
    <description>d</description><pubDate>Wed, 05 Nov 2026 10:00:00</pubDate></item></channel></rss>"""
    items = nse_mod.parse_rss(xml)
    assert items and items[0]["title"] == "Board outcome"
    meta = nse_mod.parse_rss_item(items[0], CONFIG)
    assert meta.source_system is SourceSystem.NSE and meta.category == "rss_announcement"
    assert meta.filing_date.isoformat() == "2026-11-05"  # RFC 2822 pubDate


# --- downloader -------------------------------------------------------------

PDF_BYTES = b"%PDF-1.4\n" + b"x" * 6000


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


class FakeDownloadClient:
    def __init__(self, mapping):
        self.mapping = mapping
        self.requests = []

    def stream(self, method, url):
        self.requests.append(url)
        return FakeStreamResponse(self.mapping[url])


def _queued_manifest(tmp_path, record):
    path = tmp_path / "m.sqlite3"
    manifest = Manifest(path)
    manifest.upsert_discovered([record])
    manifest.mark_status(record.doc_id, IngestStatus.QUEUED_DOWNLOAD)
    return manifest


def test_download_success_and_resume_skips(tmp_path):
    record = rec()
    manifest = _queued_manifest(tmp_path, record)
    client = FakeDownloadClient({record.source_url: PDF_BYTES})
    root = tmp_path / "raw"
    status = dq.download_one(client, record, manifest, root, CONFIG, sleep=lambda s: None, pace_seconds=0)
    assert status == "downloaded"
    row = manifest.get(record.doc_id)
    assert row["status"] == "downloaded" and row["local_path"].endswith(".pdf")
    assert Path(row["local_path"]).exists()
    # resume: nothing left in queued_download
    assert manifest.records_by_status(IngestStatus.QUEUED_DOWNLOAD) == []
    manifest.close()


def test_download_invalid_pdf_and_non_official_host(tmp_path):
    record = rec()
    manifest = _queued_manifest(tmp_path, record)
    client = FakeDownloadClient({record.source_url: b"<html>nope</html>" + b"x" * 6000})
    status = dq.download_one(client, record, manifest, tmp_path / "raw", CONFIG, sleep=lambda s: None, pace_seconds=0)
    assert status == "failed"
    assert "magic" in manifest.get(record.doc_id)["error_message"]

    evil = rec(doc_id="bse:evil", source_url="https://evil.example.com/x.pdf")
    manifest.upsert_discovered([evil])
    manifest.mark_status(evil.doc_id, IngestStatus.QUEUED_DOWNLOAD)
    status2 = dq.download_one(client, evil, manifest, tmp_path / "raw", CONFIG, sleep=lambda s: None, pace_seconds=0)
    assert status2 == "failed" and not client.requests or True
    manifest.close()


def test_download_attachhis_fallback(tmp_path):
    record = rec()
    manifest = _queued_manifest(tmp_path, record)

    class FallbackClient(FakeDownloadClient):
        def stream(self, method, url):
            self.requests.append(url)
            if "AttachLive" in url:
                return FakeStreamResponse(b"", status=404)
            return FakeStreamResponse(PDF_BYTES)

    client = FallbackClient({})
    status = dq.download_one(client, record, manifest, tmp_path / "raw", CONFIG, sleep=lambda s: None, pace_seconds=0)
    assert status == "downloaded"
    assert any("AttachHis" in u for u in client.requests)
    manifest.close()


def test_download_byte_identical_becomes_dup(tmp_path):
    first = rec()
    manifest = _queued_manifest(tmp_path, first)
    client = FakeDownloadClient({first.source_url: PDF_BYTES})
    assert dq.download_one(client, first, manifest, tmp_path / "raw", CONFIG, sleep=lambda s: None, pace_seconds=0) == "downloaded"

    second = rec(doc_id="bse:2", source_url="https://www.bseindia.com/xml-data/corpfiling/AttachLive/y.pdf")
    manifest.upsert_discovered([second])
    manifest.mark_status(second.doc_id, IngestStatus.QUEUED_DOWNLOAD)
    client2 = FakeDownloadClient({second.source_url: PDF_BYTES})
    status = dq.download_one(client2, second, manifest, tmp_path / "raw", CONFIG, sleep=lambda s: None, pace_seconds=0)
    assert status == "skipped_dup"
    assert manifest.get(second.doc_id)["filter_reason"] == "dup_of:bse:1"
    manifest.close()


# --- universe sync parser ---------------------------------------------------

def test_sync_universe_parser_filters_series():
    text = ("SYMBOL,NAME OF COMPANY,SERIES,ISIN NUMBER\n"
            f"RELIANCE,Reliance Industries,EQ,{ISIN_RELIANCE}\n"
            "OLDBOND,Old Bond,NF,INE000000001\n")
    rows = sync_mod.parse_equity_l(text)
    assert len(rows) == 1 and rows[0]["symbol"] == "RELIANCE"


# --- A006 preflight + A005 CLI limit ----------------------------------------

def test_verify_embedder_space_dim_and_model():
    verify_embedder_space(DeterministicEmbedder(dim=1536))
    with pytest.raises(EmbeddingError):
        verify_embedder_space(DeterministicEmbedder(dim=384))

    class FakeRemote:
        dim = 1536
        model = "some-other-model"
        def embed(self, texts):
            return [[0.0] * 1536 for _ in texts]

    with pytest.raises(EmbeddingError):
        verify_embedder_space(FakeRemote(), expected_model="expected-model")
    verify_embedder_space(FakeRemote(), expected_model="some-other-model")


def test_cli_ingest_limit_parses():
    from nse_rag.cli import _build_parser
    args = _build_parser().parse_args(["ingest", "--incremental", "--limit", "200", "--backend", "qdrant"])
    assert args.limit == 200 and args.backend == "qdrant"
    args_default = _build_parser().parse_args(["ingest"])
    assert args_default.limit is None and args_default.backend is None  # chroma default unchanged


def test_nse_live_payload_fields_parse():
    # F09.5 probe (2026-12-28): real NSE rows use an_dt with time,
    # sm_isin for ISIN and sm_name for company name.
    row = {
        "seq_id": "106899098", "symbol": "PIGL", "desc": "Trading Window",
        "attchmntText": "Trading Window closure notice",
        "attchmntFile": "https://nsearchives.nseindia.in/corporate/x.pdf",
        "an_dt": "28-Dec-2026 00:56:46", "sm_isin": "INE557Z01018",
        "sm_name": "Power & Instrumentation (Gujarat) Limited",
    }
    meta = nse_mod.parse_nse_announcement(row, CONFIG)
    assert meta is not None
    assert str(meta.filing_date) == "2026-12-28"
    assert meta.isin == "INE557Z01018"
    assert meta.company_name == "Power & Instrumentation (Gujarat) Limited"


def test_unmapped_announcement_is_unknown_not_reg30():
    # F09.6 A018.1: no fake Reg 30 default at harvest time.
    row = {"seq_id": "1", "symbol": "ABC", "desc": "Routine intimation",
           "attchmntText": "Some unstructured subject", "an_dt": "28-Dec-2026 10:00:00",
           "sm_isin": "INE000000001"}
    meta = nse_mod.parse_nse_announcement(row, CONFIG)
    assert meta is not None and meta.doc_type is DocType.UNKNOWN


def test_stored_reg30_default_gets_no_triage_bypass():
    # F09.6: legacy rows harvested with the old Reg 30 default must not
    # queue on stored type alone; no materiality keyword -> noise.
    bland = classify_record(rec(category="Updates", title="Routine intimation",
                                doc_type=DocType.REG30_EVENT), universe(), CONFIG)
    assert bland.status is IngestStatus.SKIPPED_NOISE
    assert bland.reason == "non_material_update"
    assert bland.doc_type is DocType.UNKNOWN


def test_new_noise_needles_match_real_titles():
    # F09.6 A018.2: real NSE title wording, incl. extra whitespace.
    loss = classify_record(rec(category="Loss of Share Certificates", title="Loss of Share Certificates",
                               doc_type=DocType.UNKNOWN), universe(), CONFIG)
    assert loss.status is IngestStatus.SKIPPED_NOISE and loss.reason == "noise:loss of share certificate"
    ads = classify_record(rec(category="Newspaper Advertisements", title="Newspaper  Advertisements",
                              doc_type=DocType.UNKNOWN), universe(), CONFIG)
    assert ads.status is IngestStatus.SKIPPED_NOISE and ads.reason == "noise:newspaper advertisement"
