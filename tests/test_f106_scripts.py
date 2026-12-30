"""Offline tests for the F10.6 three-script flow helpers (no network)."""
import sys
from pathlib import Path

sys.path.insert(0, "scripts")

from f106_caddy_patch import patch  # noqa: E402
from f106_demo_questions import make_question  # noqa: E402

REPO_CADDYFILE = Path("infra/ec2/Caddyfile").read_text()


def test_caddyfile_template_is_already_patched():
    assert REPO_CADDYFILE.count("handle @ingest") == 1
    assert "max_size 16MB" in REPO_CADDYFILE
    assert REPO_CADDYFILE.count("max_size 64KiB") == 1
    assert patch(REPO_CADDYFILE) == REPO_CADDYFILE  # idempotent


def test_patch_unpatched_template():
    old = REPO_CADDYFILE.replace("\t@ingest path /api/ingest\n", "")
    old = (
        old.replace(
            "\thandle @ingest {\n\t\trequest_body {\n\t\t\tmax_size 16MB\n\t\t}\n"
            "\t\treverse_proxy 127.0.0.1:18001\n\t}\n\n", "")
        .replace("\t\trequest_body {\n\t\t\tmax_size 64KiB\n\t\t}\n", "")
    )
    old = old.replace("\t@ui path /ui /ui.html\n",
                      "\trequest_body {\n\t\tmax_size 64KiB\n\t}\n\n\t@ui path /ui /ui.html\n")
    patched = patch(old)
    assert patched.count("handle @ingest") == 1
    assert patched.count("max_size 64KiB") == 1
    assert patch(patched) == patched


def test_question_for_crisil_title():
    row = {"kind": "crisil_title", "company_name": "Acme Ltd", "filing_date": "2026-12-07"}
    q = make_question(row)
    assert "Acme Ltd" in q and "Crisil" in q and "2026-12-07" in q


def test_question_for_filing_uses_company_and_topic():
    row = {"kind": "doc", "company_name": "Beta Industries",
           "filing_date": "2026-12-08", "title": "Beta Industries: Board approves buyback of shares"}
    q = make_question(row)
    assert "Beta Industries" in q and "buyback" in q



def test_metadata_disposition_drops_generic_titles_without_download():
    sys.path.insert(0, "scripts")
    from disposition_gemma_reviews_f106 import disposition
    assert disposition("General Updates", "f101_gemma_review:generic_press_release:x") == "drop"
    assert disposition("Updates", "f101_gemma_review:generic_press_release") == "drop"
    assert disposition("Company wins major order worth Rs 500 crore",
                       "f101_gemma_review:generic_press_release") == "promote"
    assert disposition("Credit Rating", "f101_gemma_review:credit_rating_action") == "promote"
    assert disposition("Outcome of Board Meeting", "f101_gemma_review:ballot_or_meeting") == "promote"
    assert disposition("Change of director", "f101_gemma_review:routine_admin") == "drop"


def test_agent_read_apply_dispositions_middle_band(tmp_path):
    import json as _json
    import sqlite3 as _sq
    sys.path.insert(0, "scripts")
    from agent_read_reviews_f106 import apply_decisions, middle_band_rows
    db = tmp_path / "m.sqlite3"
    con = _sq.connect(db); con.row_factory = _sq.Row
    con.execute("CREATE TABLE documents (doc_id TEXT, company_name TEXT, title TEXT, local_path TEXT, raw_meta_json TEXT, updated_at TEXT)")
    con.execute("CREATE TABLE classifications (doc_id TEXT, decision TEXT, category TEXT, materiality TEXT, reason TEXT, confidence TEXT, model TEXT, input_sha256 TEXT, evidence_fields TEXT, created_at TEXT)")
    meta = {"f103": {"disposition": "content_review", "words": 450, "reason": "ambiguous"}}
    con.execute("INSERT INTO documents VALUES ('x1','Acme','Results approval','',?,NULL)", (_json.dumps(meta),))
    con.commit()
    assert [r["doc_id"] for r in middle_band_rows(con)] == ["x1"]
    changed = apply_decisions(con, {"x1": {"disposition": "content_keep", "reason": "has dividend rate and date"}})
    assert changed == ["x1"]
    assert middle_band_rows(con) == []
    row = con.execute("SELECT decision, model FROM classifications").fetchone()
    assert row["decision"] == "content_keep" and row["model"] == "agent_review"
    con.close()


def test_metadata_disposition_drops_company_only_titles():
    sys.path.insert(0, "scripts")
    from disposition_gemma_reviews_f106 import disposition
    assert disposition("Windermere Research & Hospital Private Limited",
                       "f101_gemma_review:generic_press_release:identity_unresolved",
                       "Windermere Research & Hospital Private Limited") == "drop"
    assert disposition("Windermere Research & Hospital Private Limited",
                       "agent_meta_keep:f101_gemma_review:generic_press_release",
                       "Windermere Research & Hospital Private Limited") == "drop"


def test_auto_decide_parses_model_json_and_fails_closed(tmp_path):
    sys.path.insert(0, "scripts")
    from agent_read_reviews_f106 import auto_decide

    class FakeResp:
        def __init__(self, text): self.text = text

    class FakeLLM:
        def __init__(self, text): self._text = text
        def complete(self, prompt): return FakeResp(self._text)

    row = {"company_name": "Acme Ltd", "title": "Dividend declaration", "local_path": None}
    ok = auto_decide(row, FakeLLM('{"disposition": "content_keep", "reason": "has dividend rate"}'))
    assert ok == {"disposition": "content_keep", "reason": "has dividend rate"}
    assert auto_decide(row, FakeLLM("not json at all")) is None
    assert auto_decide(row, FakeLLM('{"disposition": "maybe", "reason": "x"}')) is None

    class BoomLLM:
        def complete(self, prompt): raise RuntimeError("down")
    assert auto_decide(row, BoomLLM()) is None
