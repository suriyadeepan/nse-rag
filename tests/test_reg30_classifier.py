"""F09.4 tests: Reg 30 classifier, PAIL client (mocked), manifest audit.

No network, no PAIL, no API keys: httpx transport is faked and the
classifier is stubbed, per the CI-safe plan (P004).
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import httpx
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from nse_rag.manifest import Manifest
from nse_rag.reg30_classifier import (
    PailReg30Classifier,
    Reg30Category,
    Reg30Decision,
    Reg30Output,
    StubClassifier,
    apply_disposition,
    build_classifier_input,
    classify_record,
    parse_output,
    run_classification,
    unwrap_mcp_text,
)
from nse_rag.schema import DocType, DocumentMetadata, IngestStatus, SourceSystem

ISIN = "INE002A01018"


def rec(**overrides) -> DocumentMetadata:
    base = {
        "doc_id":"nse:1",
        "doc_type":DocType.REG30_EVENT,
        "source_system":SourceSystem.NSE,
        "title":"Trading Window",
        "filing_date":"2026-12-24",
        "symbol":"RELIANCE",
        "isin":ISIN,
        "category":"closure of trading window",
        "source_url":"https://nsearchives.nseindia.in/corporate/x.pdf",
    }
    base.update(overrides)
    return DocumentMetadata(**base)


RAW = {
    "desc": "Trading Window",
    "attchmntText": "closure of trading window",
    "voiceSummary": "The trading window is closed until results are declared.",
}


def out(decision="DROP", category="trading_window", confidence=0.95) -> Reg30Output:
    return Reg30Output(
        decision=decision,
        category=category,
        materiality="LOW",
        reason="routine",
        confidence=confidence,
    )


def queued_manifest(tmp_path, *records):
    manifest = Manifest(tmp_path / "m.sqlite3")
    manifest.upsert_discovered(list(records))
    for record in records:
        manifest.mark_status(record.doc_id, IngestStatus.QUEUED_DOWNLOAD)
    return manifest


# --- input building + failure-closed paths (R002/R003) ----------------------


def test_build_input_uses_raw_meta_and_hashes_stably():
    inp = build_classifier_input(rec(), RAW)
    assert inp.sufficient and inp.category == "closure of trading window"
    assert "voice_summary" in inp.evidence_fields
    assert inp.voice_summary and "trading window is closed" in inp.voice_summary
    assert inp.input_sha256 == build_classifier_input(rec(), RAW).input_sha256
    assert len(inp.input_sha256) == 64


def test_thin_evidence_reviews_without_call():
    def boom(_inp):
        raise AssertionError("classifier must not be called on thin evidence")

    got = classify_record(rec(title="Update", category=None), {}, StubClassifier(boom))
    assert got.decision is Reg30Decision.REVIEW
    assert got.category is Reg30Category.UNCERTAIN
    assert got.reason == "insufficient_evidence"


def test_classifier_exception_reviews_never_drops():
    def boom(_inp):
        raise RuntimeError("pail down")

    got = classify_record(rec(), RAW, StubClassifier(boom))
    assert got.decision is Reg30Decision.REVIEW


def test_low_confidence_reviews():
    got = classify_record(
        rec(), RAW, StubClassifier(lambda _i: out("KEEP", "material_order_win", 0.4))
    )
    assert got.decision is Reg30Decision.REVIEW
    assert got.reason.startswith("low_confidence")


@pytest.mark.parametrize(
    "bad",
    [
        "not json",
        '{"decision": "KEEP"}',
        '{"decision": "MAYBE", "category": "other", "materiality": "LOW", "reason": "x", "confidence": 0.9}',
        '{"decision": "KEEP", "category": "nope", "materiality": "LOW", "reason": "x", "confidence": 0.9}',
        '{"decision": "KEEP", "category": "other", "materiality": "LOW", "reason": "x", "confidence": 1.5}',
        '{"decision": "KEEP", "category": "other", "materiality": "LOW", "reason": "x", "confidence": 0.9, "extra": 1}',
    ],
)
def test_parse_output_rejects_malformed(bad):
    with pytest.raises(ValueError):
        parse_output(bad)


def test_parse_output_tolerates_fences_but_still_validates():
    fenced = (
        "```json\n"
        + '{"decision": "DROP", "category": "other", "materiality": "LOW", "reason": "x", "confidence": 0.9}'
        + "\n```"
    )
    assert parse_output(fenced).decision is Reg30Decision.DROP
    prose = (
        "Here is the result: "
        + '{"decision": "KEEP", "category": "other", "materiality": "LOW", "reason": "x", "confidence": 0.9}'
    )
    assert parse_output(prose).decision is Reg30Decision.KEEP
    with pytest.raises(ValueError):  # strict schema still applies inside fences
        parse_output("```json\n" + '{"decision": "KEEP"}' + "\n```")


# --- PAIL client: tutorial unwrap + mocked transport (R006/A016.3) ----------


def mcp_body(content: str) -> str:
    inner = json.dumps({"content": content, "reasoning_content": ""})
    payload = {
        "jsonrpc": "2.0",
        "id": 1,
        "result": {"content": [{"type": "text", "text": inner}]},
    }
    return "data: " + json.dumps(payload) + "\n\n"


def test_unwrap_parses_structured_content_only():
    body = mcp_body('{"decision": "DROP"}')
    assert unwrap_mcp_text(body) == '{"decision": "DROP"}'  # not the echoed prompt
    plain = mcp_body('{"llama_swap_models": []}')
    assert (
        unwrap_mcp_text(plain) == '{"llama_swap_models": []}'
    )  # model_list passthrough


def test_pail_client_sends_thinking_off_and_parses():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen.update(json.loads(request.content.decode()))
        seen["auth"] = request.headers.get("Authorization")
        good = (
            '{"decision": "DROP", "category": "trading_window", '
            '"materiality": "LOW", "reason": "window closure", "confidence": 0.9}'
        )
        return httpx.Response(200, text=mcp_body(good))

    client = httpx.Client(transport=httpx.MockTransport(handler))
    classifier = PailReg30Classifier(api_key="test-key", client=client, retry_sleep_s=0)
    got = classifier.classify(build_classifier_input(rec(), RAW))
    assert got.decision is Reg30Decision.DROP
    args = seen["params"]["arguments"]
    assert args["thinking"] == "off" and args["temperature"] == 0.0
    assert args["model"] == "gemma-4-e4b-it-ud-q4_k_xl"
    assert seen["auth"] == "Bearer test-key"


def test_pail_client_retries_once_then_reviews():
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        raise httpx.ConnectError("refused", request=request)

    client = httpx.Client(transport=httpx.MockTransport(handler))
    classifier = PailReg30Classifier(api_key="k", client=client, retry_sleep_s=0)
    got = classify_record(rec(), RAW, classifier)
    assert got.decision is Reg30Decision.REVIEW
    assert calls["n"] == 2  # one retry, per tutorial


# --- pipeline transitions + audit (R001/R004/R005) --------------------------


def test_run_keep_drop_review_transitions_and_audit(tmp_path):
    manifest = queued_manifest(
        tmp_path,
        rec(doc_id="nse:keep", title="Bagging of orders from ..."),
        rec(doc_id="nse:drop"),
        rec(doc_id="nse:review", title="Outcome of board meeting"),
        rec(doc_id="nse:other", doc_type=DocType.FINANCIAL_RESULT, title="Results"),
    )
    decisions = {
        "nse:keep": out("KEEP", "material_order_win", 0.9),
        "nse:drop": out("DROP", "trading_window", 0.9),
        "nse:review": out("KEEP", "other", 0.2),  # low confidence -> REVIEW
    }
    manifest.upsert_discovered([], raw_meta=None)
    counts = run_classification(manifest, StubClassifier(lambda i: decisions[i.doc_id]))
    assert counts == {"keep": 1, "drop": 1, "review": 1}
    assert manifest.get("nse:keep")["status"] == "queued_download"
    assert manifest.get("nse:keep")["filter_reason"] == "reg30_keep:material_order_win"
    dropped = manifest.get("nse:drop")
    assert dropped["status"] == "skipped_noise"
    assert dropped["filter_reason"] == "reg30_drop:trading_window"
    assert manifest.get("nse:review")["status"] == "needs_review"
    assert manifest.get("nse:other")["status"] == "queued_download"  # untouched
    assert manifest.classifications_for("nse:other") == []
    audit = manifest.latest_classification("nse:drop")
    assert audit["decision"] == "DROP" and audit["model"] == "stub"
    assert audit["input_sha256"] and audit["created_at"]
    manifest.close()


def test_run_is_idempotent_and_indexed_rows_untouched(tmp_path):
    manifest = queued_manifest(
        tmp_path, rec(), rec(doc_id="nse:done", title="Done deal")
    )
    manifest.mark_status("nse:done", IngestStatus.INDEXED)
    stub = StubClassifier(lambda _i: out())
    assert run_classification(manifest, stub) == {"drop": 1}
    # second run: dropped row no longer queued; indexed row never touched
    assert run_classification(manifest, stub) == {}
    assert manifest.get("nse:done")["status"] == "indexed"
    assert len(manifest.classifications_for("nse:1")) == 1
    manifest.close()


def test_force_reclassifies_queued_rows(tmp_path):
    manifest = queued_manifest(tmp_path, rec())
    stub = StubClassifier(lambda _i: out())
    run_classification(manifest, stub)
    manifest.mark_status("nse:1", IngestStatus.QUEUED_DOWNLOAD, filter_reason=None)
    counts = run_classification(manifest, stub, force=True)
    assert counts == {"drop_already": 0} or counts.get("drop") == 1
    assert len(manifest.classifications_for("nse:1")) == 2  # append-only history
    manifest.close()


def test_disposition_promote_and_drop(tmp_path):
    manifest = queued_manifest(tmp_path, rec())
    run_classification(
        manifest, StubClassifier(lambda _i: out("REVIEW", "uncertain", 0.5))
    )
    assert manifest.get("nse:1")["status"] == "needs_review"
    assert (
        apply_disposition(manifest, "nse:1", "promote") is IngestStatus.QUEUED_DOWNLOAD
    )
    manifest.mark_status("nse:1", IngestStatus.NEEDS_REVIEW)
    assert apply_disposition(manifest, "nse:1", "drop") is IngestStatus.SKIPPED_NOISE
    with pytest.raises(ValueError):
        apply_disposition(manifest, "nse:1", "promote")  # no longer needs_review
    manifest.close()


def test_end_to_end_downloader_picks_only_keep(tmp_path):
    import download_queued as dq

    from nse_rag.triage import TriageConfig

    manifest = queued_manifest(
        tmp_path,
        rec(doc_id="nse:keep", title="Order win worth crores"),
        rec(doc_id="nse:drop"),
    )
    decisions = {
        "nse:keep": out("KEEP", "material_order_win", 0.95),
        "nse:drop": out("DROP", "trading_window", 0.95),
    }
    run_classification(manifest, StubClassifier(lambda i: decisions[i.doc_id]))
    queued = manifest.records_by_status(IngestStatus.QUEUED_DOWNLOAD)
    assert [r.doc_id for r in queued] == ["nse:keep"]  # DROP/REVIEW excluded

    class Resp:
        status_code = 200

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def iter_bytes(self):
            yield b"%PDF-1.7 " + b"x" * 6000

        def raise_for_status(self):
            pass

    class Client:
        def stream(self, method, url):
            return Resp()

    config = TriageConfig.from_file(
        Path(__file__).resolve().parents[1] / "config" / "tier1_filters.json"
    )
    status = dq.download_one(
        Client(),
        queued[0],
        manifest,
        tmp_path / "raw",
        config,
        sleep=lambda s: None,
        pace_seconds=0,
    )
    assert status == "downloaded"
    assert manifest.get("nse:keep")["status"] == "downloaded"
    assert manifest.get("nse:drop")["status"] == "skipped_noise"  # never downloaded
    manifest.close()


# --- F09.6 ambiguous-only selection + stats --------------------------------

from nse_rag.reg30_classifier import is_ambiguous_reg30
from nse_rag.triage import TriageConfig

CONFIG = TriageConfig.from_file(Path(__file__).resolve().parents[1] / "config" / "tier1_filters.json")


def test_ambiguous_selector_hard_keep_vs_gray_area():
    hard_keep = rec(title="Appointment of CFO", category="Material event intimation")
    assert is_ambiguous_reg30(hard_keep, CONFIG) is False
    gray = rec(title="Appointment", category="X Ltd has informed the Exchange regarding appointment")
    assert is_ambiguous_reg30(gray, CONFIG) is True
    generic = rec(title="Outcome of Board Meeting", category="Outcome of Board Meeting held on 1 Jan")
    assert is_ambiguous_reg30(generic, CONFIG) is True  # generic bucket beats mapping


def test_run_ambiguous_only_skips_hard_keeps(tmp_path):
    manifest = queued_manifest(
        tmp_path,
        rec(doc_id="nse:hard", title="Appointment of CFO", category="Material event intimation"),
        rec(doc_id="nse:gray", title="Appointment", category="X Ltd has informed the Exchange"),
    )
    counts = run_classification(manifest, StubClassifier(lambda _i: out("DROP")), ambiguous_only=True, triage_config=CONFIG)
    assert counts.get("skipped_hard_keep") == 1
    assert manifest.classifications_for("nse:hard") == []
    assert manifest.get("nse:hard")["status"] == "queued_download"
    assert len(manifest.classifications_for("nse:gray")) == 1
    manifest.close()


def test_run_stats_collect_latency_and_errors(tmp_path):
    manifest = queued_manifest(tmp_path, rec())

    def boom(_inp):
        raise RuntimeError("PAIL down")

    stats: dict = {}
    run_classification(manifest, StubClassifier(boom), stats=stats)
    assert stats["errors"] == 1
    assert stats["latency_ms_total"] >= 0 and "latency_ms_max" in stats
    assert manifest.get("nse:1")["status"] == "needs_review"  # fail closed
    manifest.close()


def test_needs_review_rows_are_not_download_eligible(tmp_path):
    # download_queued.main downloads records_by_status(QUEUED_DOWNLOAD) only;
    # classifier REVIEW rows (needs_review) must stay out of that set.
    manifest = queued_manifest(tmp_path, rec(doc_id="nse:q"), rec(doc_id="nse:r"))
    manifest.mark_status("nse:r", IngestStatus.NEEDS_REVIEW, filter_reason="reg30_review:uncertain")
    eligible = {r.doc_id for r in manifest.records_by_status(IngestStatus.QUEUED_DOWNLOAD)}
    assert eligible == {"nse:q"}
    manifest.close()
