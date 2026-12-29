"""F10.3 offline tests: extraction, rules, Gemma (stubbed), storage."""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest

from nse_rag.content_filter import (
    DROP,
    KEEP,
    REVIEW,
    StubContentModel,
    aggregate,
    classify_with_gemma,
    crisil_core_present,
    deterministic_rules,
    extract_html,
    extract_pdf,
    make_windows,
    parse_window_output,
)
from nse_rag.manifest import Manifest


def _pdf(path: Path, text: str, pages: int = 1) -> Path:
    fitz = pytest.importorskip("fitz")
    doc = fitz.open()
    words = text.split()
    per = max(1, (len(words) + pages - 1) // pages)
    for i in range(pages):
        page = doc.new_page()
        chunk = " ".join(words[i * per:(i + 1) * per])
        page.insert_textbox(fitz.Rect(72, 72, 520, 720), chunk, fontsize=9)
    doc.save(path)
    return path


def _ext(text: str, words=None, kind="pdf"):
    from nse_rag.content_filter import ExtractedText
    return ExtractedText(text, 1, len(text.split()) if words is None else words, kind=kind)


def test_pdf_extraction_multipage(tmp_path):
    p = _pdf(tmp_path / "a.pdf", "Alpha company results total income profit reported " * 30, pages=3)
    ext = extract_pdf(p)
    assert ext.error is None and ext.pages == 3 and ext.words > 100


def test_empty_and_image_only_pdf_review(tmp_path):
    p = _pdf(tmp_path / "blank.pdf", "x")
    ext = extract_pdf(p)
    out = deterministic_rules(tier=None, doc_type="financial_result", title="T", company_name="Alpha",
                              source_url=None, kind="pdf", ext=ext)
    assert out.lane == "review"


def test_corrupt_pdf_review(tmp_path):
    p = tmp_path / "bad.pdf"
    p.write_bytes(b"not a pdf at all")
    ext = extract_pdf(p)
    assert ext.error == "extraction_failed"
    out = deterministic_rules(tier=None, doc_type="financial_result", title="T", company_name="Alpha",
                              source_url=None, kind="pdf", ext=ext)
    assert out.lane == "review"


def test_html_extraction(tmp_path):
    p = tmp_path / "a.html"
    p.write_text("<html><head><style>x{}</style><script>evil()</script></head><body><p>Real rating affirms stable outlook</p></body></html>")
    ext = extract_html(p)
    assert "Real rating affirms" in ext.text and "evil" not in ext.text and ext.words >= 5


def test_keep_lane_financial_result(tmp_path):
    text = ("Alpha Industries total income profit revenue 1,234.56 crore " * 300)
    out = deterministic_rules(tier=None, doc_type="financial_result", title="Alpha Industries results",
                              company_name="Alpha Industries Ltd", source_url=None, kind="pdf", ext=_ext(text))
    assert out.lane == "keep_lane" and out.reason == "det_keep_financial_result"


def test_keep_lane_rejects_junk_signature(tmp_path):
    text = ("Alpha Industries share certificate advertisement total income profit 100.00 crore " * 300)
    out = deterministic_rules(tier=None, doc_type="financial_result", title="Alpha", company_name="Alpha Industries",
                              source_url=None, kind="pdf", ext=_ext(text))
    assert out.lane == "gemma"


def test_keep_lane_indra_html(tmp_path):
    text = ("Alpha Industries rating affirms stable outlook analyst disclaimer " * 180)
    out = deterministic_rules(tier="tier2", doc_type="credit_rating", title="Alpha", company_name="Alpha Industries",
                              source_url="https://www.indiaratings.co.in/x", kind="html", ext=_ext(text, kind="html"))
    assert out.lane == "keep_lane"


def test_crisil_thin_core_not_dropped(tmp_path):
    text = ("Alpha Industries Crisil AA+ Stable outlook instrument long term rating " * 10) + \
           ("Skip to main content Login / Register menu home about " * 20)
    assert crisil_core_present(text, "Alpha Industries Ltd")
    out = deterministic_rules(tier="tier2", doc_type="credit_rating", title="Alpha", company_name="Alpha Industries Ltd",
                              source_url="https://www.crisilratings.com/x", kind="html", ext=_ext(text, kind="html"))
    assert out.lane != "drop"


def test_boilerplate_only_drop(tmp_path):
    text = "Skip to main content Accept all cookies Cookie settings Sign in to continue menu home footer links " * 30
    out = deterministic_rules(tier="tier2", doc_type="credit_rating", title="X", company_name="Xyz",
                              source_url="https://example.com/x", kind="html", ext=_ext(text, kind="html"))
    assert out.lane == "drop"


def test_sebi_thin_landing_review(tmp_path):
    text = "SEBI order page links filings navigation " * 12
    out = deterministic_rules(tier="tier3", doc_type="sebi_order", title="SEBI order", company_name=None,
                              source_url="https://www.sebi.gov.in/x", kind="html", ext=_ext(text, kind="html"))
    assert out.lane == "review" and out.reason == "sebi_thin_landing"


def test_gemma_stub_keep_drop_review_and_windows():
    text = "substantive company document " * 3000
    out = classify_with_gemma(StubContentModel(), tier=None, doc_type="financial_result", title="T",
                              company_name="C", source_url=None, kind="pdf", text=text)
    assert out.decision == KEEP and len(out.windows) >= 2
    out2 = classify_with_gemma(StubContentModel('{"decision":"DROP","reason":"ads","confidence":0.9}'),
                               tier=None, doc_type="x", title="T", company_name="C", source_url=None, kind="pdf", text="ads here")
    assert out2.decision == DROP


def test_gemma_malformed_and_error_fail_closed():
    out = classify_with_gemma(StubContentModel("not json at all"), tier=None, doc_type="x", title="T",
                              company_name="C", source_url=None, kind="pdf", text="some text")
    assert out.decision == REVIEW

    class Boom:
        model_name = "stub"
        def infer(self, system, prompt):
            raise RuntimeError("pail down")
    out2 = classify_with_gemma(Boom(), tier=None, doc_type="x", title="T", company_name="C",
                               source_url=None, kind="pdf", text="some text")
    assert out2.decision == REVIEW


def test_parse_and_aggregate():
    assert parse_window_output('{"decision":"KEEP","reason":"ok","confidence":0.5}')["decision"] == "KEEP"
    with pytest.raises(ValueError):
        parse_window_output('{"decision":"MAYBE"}')
    assert aggregate(["KEEP", "KEEP"]) == "KEEP"
    assert aggregate(["KEEP", "DROP"]) == "REVIEW"
    assert aggregate(["REVIEW"]) == "REVIEW"
    assert make_windows("x" * 10) == ["x" * 10]
    assert len(make_windows("y" * 50000)) == 3


def test_storage_preserves_status_and_filter_reason(tmp_path):
    import importlib.util
    spec = importlib.util.spec_from_file_location("fc", Path(__file__).parent.parent / "scripts/filter_content_f103.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    mpath = tmp_path / "m.sqlite3"
    m = Manifest(mpath)
    pdf = _pdf(tmp_path / "a.pdf", "Alpha Industries total income profit revenue 1,234.56 crore " * 300, pages=4)
    m._conn.execute(
        "INSERT INTO documents (doc_id, doc_type, source_system, status, filter_reason, company_name,"
        " filing_date, title, local_path, raw_meta_json, discovered_at, updated_at)"
        " VALUES ('d1','financial_result','nse','downloaded','f101_keep','Alpha Industries Ltd',"
        " '2026-12-25','Alpha results',?, '{}','2026-12-29','2026-12-29')", (str(pdf),))
    m._conn.commit()
    conn = sqlite3.connect(mpath)
    conn.row_factory = sqlite3.Row
    row = conn.execute("SELECT * FROM documents WHERE doc_id='d1'").fetchone()
    disp = mod.process_row(conn, row, StubContentModel(), keep_lane_enabled=True)
    conn.commit()
    after = conn.execute("SELECT * FROM documents WHERE doc_id='d1'").fetchone()
    assert disp == KEEP
    assert after["status"] == "downloaded" and after["filter_reason"] == "f101_keep"
    meta = json.loads(after["raw_meta_json"])
    assert meta["f103"]["disposition"] == KEEP and meta["f103"]["words"] > 2000
    cls = conn.execute("SELECT decision FROM classifications WHERE doc_id='d1'").fetchall()
    assert [c[0] for c in cls] == [KEEP]
    assert mod.already_done(after)
