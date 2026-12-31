import hashlib
import sqlite3
from types import SimpleNamespace

from fastapi.testclient import TestClient

from nse_rag.api import create_app
from nse_rag.manual_queue import ManualQueue, category_for_reason

TOKEN = "test-token"
DIGEST = hashlib.sha256(TOKEN.encode()).hexdigest()


def _manifest(tmp_path):
    path = tmp_path / "manifest.sqlite3"
    con = sqlite3.connect(path)
    con.execute(
        "CREATE TABLE documents (doc_id TEXT, title TEXT, company_name TEXT, "
        "filing_date TEXT, source_url TEXT, source_system TEXT, error_message TEXT, "
        "raw_meta_json TEXT, status TEXT)"
    )
    con.execute("INSERT INTO documents VALUES ('doc1','Tata rating','Tata','2026-12-15',"
                "'https://example.com/a','crisil','html_error_page','{}','failed')")
    con.commit(); con.close()
    return path


def test_create_idempotent_and_steps(tmp_path):
    with ManualQueue(_manifest(tmp_path)) as q:
        a = q.create(doc_id="doc1", category="crisil_browser_import", reason="html_error_page",
                     source_url="https://example.com/a")
        b = q.create(doc_id="doc1", category="crisil_browser_import", reason="again")
        assert a["job_id"] == b["job_id"]
        assert a["status"] == "PENDING"
        assert a["steps"] and "Chrome" in " ".join(a["steps"])
        assert a["retry_command"].endswith(a["job_id"])
        assert q.retry(a["job_id"])["retry_count"] == 1
        assert q.resolve(a["job_id"])["status"] == "RESOLVED"
        assert [j["job_id"] for j in q.retry_ready()] == [a["job_id"]]
        assert q.get(a["job_id"])["status"] == "RETRY"
        assert q.complete(a["job_id"])["status"] == "COMPLETED"


def test_category_mapping():
    assert category_for_reason("html_error_page", "crisil") == "crisil_browser_import"
    assert category_for_reason("http 403") == "http_blocked"
    assert category_for_reason("html_thin_content") == "thin_or_empty_html"
    assert category_for_reason("whatever") == "download_failed"


class FakeStore:
    collection = "f104_chunks_768"
    dim = 768
    def __init__(self): self.points = []
    def upsert_points(self, points):
        for p in points:
            assert len(p["vector"]) == 768
        self.points += points
        return len(points)
    def count(self, collection=None): return len(self.points)


def _client(tmp_path, monkeypatch):
    store = FakeStore()
    idx = SimpleNamespace(store=store, embedder=None, collection="f104_chunks_768")
    app = create_app(indexes=idx, api_key_sha256=DIGEST)
    # point create_app at tmp manifest dir
    app.state  # noqa
    return TestClient(app, raise_server_exceptions=False), store


def test_ingest_auth_and_dim(tmp_path):
    client, _store = _client(tmp_path, None)
    good = {"points": [{"id": "11111111-1111-5111-8111-111111111111", "vector": [0.0] * 768, "payload": {"doc_id": "d1"}}]}
    assert client.post("/api/ingest", json=good).status_code == 401
    r = client.post("/api/ingest", json=good, headers={"Authorization": f"Bearer {TOKEN}"})
    assert r.status_code == 200 and r.json()["upserted"] == 1
    bad = {"points": [{"id": "p2", "vector": [0.0] * 768, "payload": {}}]}
    r = client.post("/api/ingest", json=bad, headers={"Authorization": f"Bearer {TOKEN}"})
    assert r.status_code == 400


def test_man_job_queue_page_gated_and_rendered(tmp_path, monkeypatch):
    manifest = _manifest(tmp_path)
    with ManualQueue(manifest) as q:
        q.create(doc_id="doc1", category="crisil_browser_import", reason="html_error_page",
                 title="Filet", company="Tata", filing_date="2026-12-15",
                 source_url="https://example.com/a")
    store = FakeStore()
    idx = SimpleNamespace(store=store, embedder=None, collection="f104_chunks_768")
    app = create_app(index_dir=tmp_path, indexes=idx, api_key_sha256=DIGEST)
    client = TestClient(app, raise_server_exceptions=False)
    assert client.get("/man-job-queue").status_code == 404  # off by default
    monkeypatch.setenv("NSE_MANUAL_QUEUE_PAGE", "1")
    r = client.get("/man-job-queue")
    assert r.status_code == 200
    assert "Tata" in r.text and "Chrome" in r.text and "queue retry" in r.text
    assert "https://example.com/a" in r.text
    j = client.get("/api/manual-jobs").json()
    assert j["jobs"][0]["doc_id"] == "doc1"


def test_week_range():
    import importlib.util
    spec = importlib.util.spec_from_file_location("ingest106", "scripts/ingest_range_f106.py")
    mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)
    assert mod.week_range("2026-W51") == ("2026-12-14", "2026-12-20")


def test_scan_failures_creates_jobs(tmp_path):
    import importlib.util
    spec = importlib.util.spec_from_file_location("ingest106", "scripts/ingest_range_f106.py")
    mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)
    manifest = _manifest(tmp_path)
    # CRISIL rows are handled by the title lane: never manual queue (F10.6 rule).
    assert mod.scan_failures(manifest, "2026-12-14", "2026-12-20") == []
    con = sqlite3.connect(manifest)
    con.execute("UPDATE documents SET source_system='nse', error_message='html_thin_content'")
    con.commit(); con.close()
    jobs = mod.scan_failures(manifest, "2026-12-14", "2026-12-20")
    assert len(jobs) == 1 and jobs[0]["category"] == "thin_or_empty_html"
    again = mod.scan_failures(manifest, "2026-12-14", "2026-12-20")  # open job reused, not duplicated
    assert again[0]["job_id"] == jobs[0]["job_id"]
    with ManualQueue(tmp_path / "manifest.sqlite3") as q:
        assert len(q.list()) == 1


def test_orchestrator_stages_include_agent_review():
    import importlib.util
    from pathlib import Path
    spec = importlib.util.spec_from_file_location("ingest106", "scripts/ingest_range_f106.py")
    mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)
    cmds = [c[1] for c in mod.stage_commands(Path("m.sqlite3"), "2026-12-14", "2026-12-20", Path("l.json"))]
    scripts = [Path(c).name for c in cmds]
    assert scripts.index("disposition_reviews_f103.py") > scripts.index("filter_content_f103.py")
    assert scripts.index("disposition_reviews_f103.py") < scripts.index("chunk_embed_f104.py")
    assert scripts.index("crisil_title_chunks_f106.py") > scripts.index("filter_week_f101.py")
    assert scripts.index("crisil_title_chunks_f106.py") < scripts.index("download_queued.py")


def test_crisil_title_parse():
    import importlib.util
    spec = importlib.util.spec_from_file_location("crisil106", "scripts/crisil_title_chunks_f106.py")
    mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)
    company, rating = mod.parse_title(
        "Samosaran Yarns Private Limited:Ratings reaffirmed at 'Crisil BBB / Stable / Crisil A3+ '; Rated amount enhanced for Bank Debt")
    assert company == "Samosaran Yarns Private Limited" and rating
    company, rating = mod.parse_title("Rating Update : Seoyon E-HWA Summit Automotive Pune Private Limited")
    assert company == "Seoyon E-HWA Summit Automotive Pune Private Limited"
    company, rating = mod.parse_title("General Updates")
    assert company is None
    text = mod.title_chunk_text("Samosaran Yarns Private Limited", "Title X", "2026-12-15")
    assert "2026-12-15" in text and "Samosaran" in text


def test_crisil_dropped_rows_never_queued_for_download(tmp_path):
    # Regression: dropped CRISIL titles kept queued_download status, so the
    # downloader fetched non-public CRISIL URLs. Lane must mark skipped_noise,
    # and legacy dropped-but-queued rows must be re-selected for repair.
    import importlib.util
    import json as _json
    spec = importlib.util.spec_from_file_location("crisil106", "scripts/crisil_title_chunks_f106.py")
    mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)
    path = tmp_path / "manifest.sqlite3"
    con = sqlite3.connect(path)
    con.execute(
        "CREATE TABLE documents (doc_id TEXT, title TEXT, company_name TEXT, "
        "filing_date TEXT, source_url TEXT, source_system TEXT, error_message TEXT, "
        "raw_meta_json TEXT, status TEXT)")
    legacy_raw = _json.dumps({"crisil_title": {"disposition": "dropped_no_company_or_rating"}})
    con.execute("INSERT INTO documents VALUES (?,?,?,?,?,?,?,?,?)",
                ("crisil:1", "NVA Asset 1 Trust:Update for NVA Asset 1 Trust", None,
                 "2026-11-29", "https://www.crisilratings.com/x", "crisil", None, legacy_raw, "failed"))
    con.execute("INSERT INTO documents VALUES (?,?,?,?,?,?,?,?,?)",
                ("crisil:2", "Acme Ltd:Crisil BBB rating reaffirmed", None,
                 "2026-11-29", "https://www.crisilratings.com/y", "crisil", None, "{}", "queued_download"))
    con.commit(); con.close()
    sel = {r["doc_id"] for r in mod.select_crisil_rows(path, "2026-11-01", "2026-11-30")}
    assert sel == {"crisil:1", "crisil:2"}  # legacy dropped-but-failed row re-selected for repair
    company, rating = mod.parse_title("NVA Asset 1 Trust:Update for NVA Asset 1 Trust (Originator: X)")
    assert company and not rating  # no rating signal -> dropped by run(), status skipped_noise


def test_scan_failures_never_crissil_by_docid(tmp_path):
    # Even if source_system differs, a crisil:* doc must never enter the queue.
    import importlib.util
    spec = importlib.util.spec_from_file_location("ingest106", "scripts/ingest_range_f106.py")
    mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)
    manifest = _manifest(tmp_path)
    con = sqlite3.connect(manifest)
    con.execute("UPDATE documents SET doc_id='crisil:99', source_system='tier2', error_message='html_error_page'")
    con.commit(); con.close()
    assert mod.scan_failures(manifest, "2026-12-14", "2026-12-20") == []
    with ManualQueue(manifest) as q:
        assert q.list() == []
