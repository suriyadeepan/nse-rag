"""F10.6 follow-up: slow retry scripts for download/embed queue jobs + UI filters."""
import importlib.util
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from nse_rag.manual_queue import ManualQueue  # noqa: E402


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _dl_retry():
    return _load("retry_dl", "scripts/retry_download_queue_f106.py")


def _embed_retry():
    return _load("retry_emb", "scripts/retry_embed_queue_f106.py")


def _job(doc_id, category="download_failed", status="PENDING", url="https://www.icra.in/x", title="T"):
    return {"doc_id": doc_id, "category": category, "status": status,
            "source_url": url, "source": doc_id.split(":")[0], "title": title,
            "company": "Acme", "reason": "html_bad_encoding"}


def test_usable_url_rejects_truncated():
    m = _dl_retry()
    assert m.usable_url("https://www.icra.in/Rating/GetRationalReportFilePdf?Id=1")
    assert not m.usable_url("https://www.nseindia.in/-")
    assert not m.usable_url("https://www.nseindia.in/")
    assert not m.usable_url(None) and not m.usable_url("")


def test_select_jobs_excludes_crisil_invalid_and_other_categories():
    m = _dl_retry()
    jobs = [_job("icra:1"), _job("crisil:2", url="https://www.crisilratings.com/x"),
            _job("nse:3", url="https://www.nseindia.in/-"),
            _job("nse:4", category="embed_failed"), _job("nse:5", status="COMPLETED"),
            _job("bse-qip:6", category="http_blocked", url="https://beta.bseindia.com/a.pdf")]
    jobs.append(_job("bse-qip:7", url="https://beta.bseindia.com/big.pdf", title="Big"))
    jobs[-1]["reason"] = "size_out_of_bounds: actual size 200000000 out of bounds"
    got = [j["doc_id"] for j in m.select_jobs(jobs)]
    assert got == ["icra:1", "bse-qip:6"]
    assert [j["doc_id"] for j in m.select_jobs(jobs, limit=1)] == ["icra:1"]


def test_normalize_tags_retags_and_closes_crisil(tmp_path):
    m = _dl_retry()
    path = tmp_path / "m.sqlite3"
    con = sqlite3.connect(path)
    con.execute("CREATE TABLE documents (doc_id TEXT, error_message TEXT, source_system TEXT, status TEXT, raw_meta_json TEXT)")
    con.execute("INSERT INTO documents VALUES ('nse:1','HTTP 403','nse','failed','{}')")
    con.execute("INSERT INTO documents VALUES ('crisil:9','html_error_page','crisil','failed','{}')")
    con.commit(); con.close()
    with ManualQueue(path) as q:
        a = q.create(doc_id="nse:1", category="download_failed", reason="HTTP 403")
        c = q.create(doc_id="crisil:9", category="download_failed", reason="html_error_page")
        retagged, closed = m.normalize_tags(q, m.doc_errors(path))
        assert retagged == 1 and closed == 1
        assert q.get(a["job_id"])["category"] == "http_blocked"
        assert q.get(a["job_id"])["reason"] == "HTTP 403"
        assert q.get(c["job_id"])["status"] == "COMPLETED"


def test_embed_retry_helpers(tmp_path):
    m = _embed_retry()
    jobs = [{"doc_id": "nse:1", "filing_date": "2026-11-16"},
            {"doc_id": "nse:2", "filing_date": "2026-11-15"}]
    assert m.job_span(jobs) == ("2026-11-15", "2026-11-16")
    path = tmp_path / "m.sqlite3"
    con = sqlite3.connect(path)
    con.execute("CREATE TABLE documents (doc_id TEXT, status TEXT, raw_meta_json TEXT)")
    con.execute("INSERT INTO documents VALUES ('nse:1','downloaded','{\"f104\": {\"disposition\": \"failed\"}}')")
    con.execute("INSERT INTO documents VALUES ('nse:2','indexed','{\"f104\": {\"disposition\": \"indexed\"}}')")
    con.commit(); con.close()
    assert not m.indexed_now(path, "nse:1") and m.indexed_now(path, "nse:2")


def test_manual_queue_ui_filters():
    from nse_rag.api import _filter_jobs, _manual_queue_html
    jobs = [
        {**_job("icra:1"), "job_id": "man-1", "retry_count": 0, "steps": [],
         "retry_command": "x", "filing_date": "2026-11-16", "source": "icra"},
        {**_job("nse:2", category="http_blocked"), "job_id": "man-2", "retry_count": 0, "steps": [],
         "retry_command": "x", "filing_date": "2026-12-01", "source": "nse", "title": "Results clarification"},
        {**_job("crisil:3"), "job_id": "man-3", "retry_count": 0, "steps": [],
         "retry_command": "x", "filing_date": "2026-12-01", "source": "crisil", "status": "COMPLETED"},
    ]
    assert [j["job_id"] for j in _filter_jobs(jobs, status="PENDING")] == ["man-1", "man-2"]
    assert [j["job_id"] for j in _filter_jobs(jobs, source="icra", status="ALL")] == ["man-1"]
    assert [j["job_id"] for j in _filter_jobs(jobs, category="http_blocked", status="ALL")] == ["man-2"]
    assert [j["job_id"] for j in _filter_jobs(jobs, q="clarification", status="ALL")] == ["man-2"]
    # Page = templates/man-queue-template.html verbatim + real jobs injected;
    # the template JS applies the initial filter state (category/source here).
    html = _manual_queue_html(jobs, "download_failed", "PENDING", "icra", "")
    assert "man-1" in html and "man-2" in html  # all jobs present, JS filters
    assert "Manual Jobs Queue" in html and 'id="jobsContainer"' in html
    assert 'category: "download_failed"' in html and 'source: "icra"' in html
    assert '"docId": "nse:2"' in html and "queue retry man-2" not in html
