"""Manual-inbox import (F10.6 follow-up): browser downloads saved by the
user as data/manual-inbox/<job_id>.pdf|html are checked like downloader
files, marked downloaded and their queue jobs completed; pending jobs
with corrupt/truncated URLs are removed for good. Offline only."""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from nse_rag.manifest import Manifest
from nse_rag.manual_queue import ManualQueue, is_corrupt_url
from nse_rag.schema import (
    DocType,
    DocumentMetadata,
    IngestStatus,
    SourceSystem,
)
from nse_rag.triage import TriageConfig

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


def good_page(company="Acme Limited"):
    return f"<html><head><title>{company} rating</title></head><body><h1>{company}</h1><p>{GOOD_WORDS}</p></body></html>".encode()


def _load_module():
    spec = importlib.util.spec_from_file_location(
        "manual_inbox", Path(__file__).resolve().parents[1] / "scripts" / "manual_inbox_import_f106.py")
    mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)
    return mod


def _setup(tmp_path, rec, category="download_failed", manifest_dir=None):
    manifest_path = (manifest_dir or tmp_path) / "manifest.sqlite3"
    with Manifest(manifest_path) as manifest:
        manifest.upsert_discovered([rec])
        manifest.mark_status(rec.doc_id, IngestStatus.FAILED, error="download_failed: boom")
    with ManualQueue(manifest_path) as queue:
        job = queue.create(doc_id=rec.doc_id, category=category, reason="download_failed: boom",
                           title=rec.title, company=rec.company_name,
                           filing_date=str(rec.filing_date), source_url=rec.source_url)
    return manifest_path, job


def test_corrupt_url_detection():
    assert is_corrupt_url("https://www.nseindia.in/-")
    assert is_corrupt_url("https://www.nseindia.in/")
    assert is_corrupt_url("")
    assert not is_corrupt_url("https://www.nseindia.com/corporate-filings/announcements/123")


def test_pdf_inbox_import_completes_job(tmp_path):
    mod = _load_module()
    rec = make_rec(doc_id="nse:1", source_url="https://www.nseindia.com/x/1", url_kind="pdf")
    manifest_path, job = _setup(tmp_path, rec)
    inbox = tmp_path / "manual-inbox"; inbox.mkdir()
    dropped = inbox / f"{job['job_id']}.pdf"
    dropped.write_bytes(PDF_BYTES)
    root = tmp_path / "raw"
    summary = mod.run(manifest_path, inbox, root, CONFIG)
    assert len(summary["imported"]) == 1 and not summary["failed"]
    assert not dropped.exists() and (inbox / "done" / dropped.name).exists()
    with ManualQueue(manifest_path) as queue:
        assert queue.get(job["job_id"])["status"] == "COMPLETED"
    with Manifest(manifest_path) as manifest:
        row = manifest.get(rec.doc_id)
        assert row["status"] == IngestStatus.DOWNLOADED.value
        assert Path(row["local_path"]).exists()


def test_html_inbox_import_completes_job(tmp_path):
    mod = _load_module()
    rec = make_rec(doc_id="nse:2", url_kind="html", category="thin_or_empty_html")
    manifest_path, job = _setup(tmp_path, rec, category="thin_or_empty_html")
    inbox = tmp_path / "manual-inbox"; inbox.mkdir()
    (inbox / f"{job['job_id']}.html").write_bytes(good_page())
    summary = mod.run(manifest_path, inbox, tmp_path / "raw", CONFIG)
    assert len(summary["imported"]) == 1
    with Manifest(manifest_path) as manifest:
        row = manifest.get(rec.doc_id)
        assert row["status"] == IngestStatus.DOWNLOADED.value
        assert row["local_path"].endswith(".html")


def test_bad_file_stays_and_job_stays_pending(tmp_path):
    mod = _load_module()
    rec = make_rec(doc_id="nse:3", url_kind="pdf")
    manifest_path, job = _setup(tmp_path, rec)
    inbox = tmp_path / "manual-inbox"; inbox.mkdir()
    dropped = inbox / f"{job['job_id']}.pdf"
    dropped.write_bytes(b"not a pdf at all" * 500)
    summary = mod.run(manifest_path, inbox, tmp_path / "raw", CONFIG)
    assert len(summary["failed"]) == 1 and dropped.exists()
    with ManualQueue(manifest_path) as queue:
        assert queue.get(job["job_id"])["status"] == "PENDING"


def test_corrupt_url_job_removed_and_never_recreated(tmp_path):
    mod = _load_module()
    rec = make_rec(doc_id="nse:4", source_url="https://www.nseindia.in/-")
    manifest_path, job = _setup(tmp_path, rec, category="http_blocked")
    inbox = tmp_path / "manual-inbox"
    summary = mod.run(manifest_path, inbox, tmp_path / "raw", CONFIG)
    assert len(summary["removed_corrupt_url"]) == 1
    with ManualQueue(manifest_path) as queue:
        assert queue.get(job["job_id"])["status"] == "REMOVED"
        again = queue.create(doc_id=rec.doc_id, category="http_blocked", reason="http 404",
                             source_url=rec.source_url)
        assert again["job_id"] == job["job_id"] and again["status"] == "REMOVED"


def test_steps_mention_manual_inbox(tmp_path):
    rec = make_rec()
    _, job = _setup(tmp_path, rec)
    assert "data/manual-inbox/" in " ".join(job["steps"]) and job["job_id"] in " ".join(job["steps"])


def _client(tmp_path, monkeypatch, index_dir=None):
    import hashlib
    from types import SimpleNamespace

    from fastapi.testclient import TestClient

    from nse_rag.api import create_app

    class _Store:
        collection = "f104_chunks_768"
        dim = 768
        def count(self, collection=None):
            return 0
        def upsert_points(self, points):
            return len(points)

    app = create_app(index_dir=index_dir or tmp_path,
                     indexes=SimpleNamespace(store=_Store(), embedder=None, collection="f104_chunks_768"),
                     api_key_sha256=hashlib.sha256(b"t").hexdigest())
    monkeypatch.setenv("NSE_MANUAL_QUEUE_PAGE", "1")
    return TestClient(app, raise_server_exceptions=False)


def test_ui_remove_button_endpoint_and_autosweep(tmp_path, monkeypatch):
    rec = make_rec(doc_id="nse:9", source_url="https://www.nseindia.in/-")
    manifest_path, job = _setup(tmp_path, rec, category="http_blocked")
    client = _client(tmp_path, monkeypatch)
    html = client.get("/man-job-queue").text
    assert "data-remove-job" in html  # button wired in template JS
    # auto-sweep on load removed the corrupt-URL job
    with ManualQueue(manifest_path) as queue:
        assert queue.get(job["job_id"])["status"] == "REMOVED"
    # manual remove via UI endpoint
    rec2 = make_rec(doc_id="nse:10", source_url="https://www.nseindia.com/x/10")
    _, job2 = _setup(tmp_path, rec2)
    # _setup writes its own manifest path per tmp subdir reuse: same tmp_path
    r = client.post(f"/api/manual-jobs/{job2['job_id']}/remove")
    assert r.status_code == 200 and r.json()["job"]["status"] == "REMOVED"
    assert client.post("/api/manual-jobs/man-nope/remove").status_code == 404
    jobs = client.get("/api/manual-jobs").json()["jobs"]
    assert {j["job_id"]: j["status"] for j in jobs}[job2["job_id"]] == "REMOVED"


def test_ui_file_picker_endpoint(tmp_path, monkeypatch):
    import base64

    rec = make_rec(doc_id="nse:11", source_url="https://www.nseindia.com/x/11", url_kind="pdf")
    idx = tmp_path / "index"; idx.mkdir()
    manifest_path, job = _setup(tmp_path, rec, manifest_dir=idx)
    client = _client(tmp_path, monkeypatch, index_dir=idx)
    html = client.get("/man-job-queue").text
    assert "data-upload-for" in html and "data-file-for" in html
    # wrong extension
    r = client.post(f"/api/manual-jobs/{job['job_id']}/upload-file",
                    json={"filename": "x.txt", "content_base64": base64.b64encode(PDF_BYTES).decode()})
    assert r.status_code == 400
    # bad content: saved to inbox, checks fail, job stays pending
    r = client.post(f"/api/manual-jobs/{job['job_id']}/upload-file",
                    json={"filename": "download.pdf",
                          "content_base64": base64.b64encode(b"junk" * 2000).decode()})
    assert r.status_code == 400
    assert (tmp_path / "manual-inbox" / f"{job['job_id']}.pdf").exists()
    # good PDF: loads and completes the job
    r = client.post(f"/api/manual-jobs/{job['job_id']}/upload-file",
                    json={"filename": "download.pdf",
                          "content_base64": base64.b64encode(PDF_BYTES).decode()})
    assert r.status_code == 200 and r.json()["loaded"] is True
    with ManualQueue(manifest_path) as queue:
        assert queue.get(job["job_id"])["status"] == "COMPLETED"
    # already completed: refused
    r = client.post(f"/api/manual-jobs/{job['job_id']}/upload-file",
                    json={"filename": "again.pdf",
                          "content_base64": base64.b64encode(PDF_BYTES).decode()})
    assert r.status_code == 409


def test_garbled_text_pdf_imports_not_wrong_document(tmp_path):
    # Browser-printed PDFs can have a garbled text layer (control chars).
    # That is "cannot judge identity", not "wrong document".
    mod = _load_module()
    rec = make_rec(doc_id="nse:12", url_kind="pdf")
    manifest_path, job = _setup(tmp_path, rec)
    import fitz

    doc = fitz.open(); page = doc.new_page()
    garbage = " ".join(chr(i) * 3 for i in range(1, 32))
    page.insert_text((72, 72), garbage * 40, fontsize=8)
    data = doc.tobytes(); doc.close()
    inbox = tmp_path / "manual-inbox"; inbox.mkdir()
    (inbox / f"{job['job_id']}.pdf").write_bytes(data + b"%" + b"x" * 6000)
    summary = mod.run(manifest_path, inbox, tmp_path / "raw", CONFIG)
    assert len(summary["imported"]) == 1 and not summary["failed"]
