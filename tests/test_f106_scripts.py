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
