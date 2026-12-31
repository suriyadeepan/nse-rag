"""Thin FastAPI query service over the existing retrieval pipeline .

Reuses ``open_qdrant_indexes``, ``retrieve`` and ``answer_from_passages``;
no retrieval/answer logic lives here. Queries are serialized behind one
lock because reranking must stay sequential (existing rate-limit pacing).
"""

from __future__ import annotations

import hashlib
import hmac
import os
import sys
import threading
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Callable, Literal

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, field_validator

from nse_rag.answer import answer_from_passages
from nse_rag.filters import QueryFilter
from nse_rag.index_store import DEFAULT_INDEX_DIR, open_qdrant_indexes
from nse_rag.retrieval import RetrievalSettings, retrieve

QueryMode = Literal["dense", "hybrid", "hybrid-rerank"]


class FiltersIn(BaseModel):
    symbol: str | None = None
    isin: str | None = None
    doc_type: str | None = None
    from_date: str | None = None
    to_date: str | None = None


class IngestPoint(BaseModel):
    id: str
    vector: list[float]
    sparse: dict | None = None
    payload: dict = {}


class ManualUploadIn(BaseModel):
    filename: str
    content_base64: str


class IngestRequest(BaseModel):
    points: list[IngestPoint]


class QueryRequest(BaseModel):
    question: str
    mode: QueryMode = "hybrid"
    candidate_top_k: int = 30
    top_k: int = 5
    filters: FiltersIn | None = None

    @field_validator("question")
    @classmethod
    def _question_not_empty(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("question must not be empty")
        return value.strip()


class ReferenceOut(BaseModel):
    source_id: str
    circular_id: str
    title: str | None = None
    date: str | None = None
    page_number: int
    passage: str
    source_url: str | None = None


class ClaimOut(BaseModel):
    claim: str
    status: str
    references: list[ReferenceOut]


class QueryResponse(BaseModel):
    answer: str
    insufficient_evidence: bool
    references: list[ReferenceOut]
    claims: list[ClaimOut]
    validation_note: str


INDEX_HTML = """<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<title>NSE RAG Query</title>
<style>
body{font-family:system-ui,sans-serif;max-width:56rem;margin:2rem auto;padding:0 1rem}
textarea{width:100%;min-height:5rem} button{min-height:44px;min-width:44px}
.ref{border-left:3px solid #888;margin:.75rem 0;padding:.25rem .75rem}
.status-Supported{color:#137333}.status-Unsupported{color:#b3261e}.status-Needs-review{color:#b06000}
</style></head><body>
<h1>NSE Circular RAG</h1>
<form id="q"><label for="question">Question</label>
<textarea id="question" required></textarea>
<label for="mode">Retrieval mode</label>
<select id="mode"><option value="dense">dense</option><option value="hybrid" selected>hybrid</option><option value="hybrid-rerank">hybrid-rerank</option></select>
<button type="submit">Ask</button></form>
<div id="result" aria-live="polite"></div>
<script>
const esc=s=>{const d=document.createElement('div');d.textContent=s;return d.innerHTML};
function refHtml(r){return '<div class="ref"><b>['+esc(r.circular_id)+']</b> '+(r.title?esc(r.title)+' ':'')+(r.date?esc(r.date)+' ':'')+'| PDF page '+r.page_number+'<p>'+esc(r.passage)+'</p></div>'}
document.getElementById('q').addEventListener('submit',async e=>{
 e.preventDefault();const out=document.getElementById('result');out.textContent='Searching…';
 try{
  const resp=await fetch('/api/query',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({question:document.getElementById('question').value,mode:document.getElementById('mode').value})});
  const data=await resp.json(); if(!resp.ok) throw new Error(data.detail||resp.status);
  let html='<h2>'+esc(data.answer)+'</h2>';
  html+=data.references.map(refHtml).join('');
  if(data.claims&&data.claims.length){html+='<h3>Claim checks</h3>'+data.claims.map(c=>'<p><span class="status-'+esc(c.status.replaceAll(' ','-'))+'">['+esc(c.status)+']</span> '+esc(c.claim)+'</p>'+c.references.map(refHtml).join('')).join('')+'<p><i>'+esc(data.validation_note)+'</i></p>'}
  out.innerHTML=html;
 }catch(err){out.textContent='Error: '+err.message}
});
</script></body></html>"""


def _ref_out(ref: Any) -> ReferenceOut:
    return ReferenceOut(
        source_id=ref.source_id,
        circular_id=ref.circular_id,
        title=ref.title,
        date=ref.date,
        page_number=ref.page_number,
        passage=ref.passage,
        source_url=getattr(ref, "source_url", None),
    )



_MANUAL_SYNC_LOCK = threading.Lock()


def _sync_manual_inbox(index_dir: Path) -> None:
    """Auto-update the queue when the page/API is loaded: import any browser
    downloads dropped into data/manual-inbox/ and remove pending download
    jobs whose source URL is corrupt. Best-effort: never breaks page load."""
    with _MANUAL_SYNC_LOCK:
        try:
            from nse_rag.manual_queue import (
                DOWNLOAD_CATEGORIES_FOR_SWEEP,
                ManualQueue,
                is_corrupt_url,
            )

            manifest_path = index_dir / "manifest.sqlite3"
            if not manifest_path.exists():
                return
            inbox = index_dir.parent / "manual-inbox"
            has_files = inbox.is_dir() and any(
                f.is_file() and f.suffix.lower() in (".pdf", ".html", ".htm") for f in inbox.iterdir())
            if has_files:
                import importlib.util

                script = Path(__file__).resolve().parents[2] / "scripts" / "manual_inbox_import_f106.py"
                spec = importlib.util.spec_from_file_location("manual_inbox_import_f106", script)
                mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)
                from nse_rag.triage import TriageConfig

                summary = mod.run(manifest_path, inbox, Path("data/raw"), TriageConfig.from_file(
                    Path(__file__).resolve().parents[2] / "config" / "tier1_filters.json"), sweep=True)
                for line in summary["imported"] + summary["failed"] + summary["removed_corrupt_url"]:
                    print(f"manual-inbox: {line}", file=sys.stderr)
                return
            with ManualQueue(manifest_path) as queue:
                for job in queue.list():
                    if job["status"] == "PENDING" and job.get("category") in DOWNLOAD_CATEGORIES_FOR_SWEEP \
                            and is_corrupt_url(job.get("source_url")):
                        queue.remove(job["job_id"], f"corrupt_url_removed: {job.get('source_url')}")
        except Exception as error:  # noqa: BLE001 - page must still load
            print(f"manual inbox sync skipped: {type(error).__name__}", file=sys.stderr)


def _manual_jobs_enabled() -> bool:
    # Local demo page only (F10.6): never expose on the public EC2 app.
    return os.environ.get("NSE_MANUAL_QUEUE_PAGE") == "1"


def _read_manual_jobs(index_dir: Path) -> list[dict]:
    manifest_path = index_dir / "manifest.sqlite3"
    if not manifest_path.exists():
        return []
    from nse_rag.manual_queue import ManualQueue

    with ManualQueue(manifest_path) as queue:
        jobs = queue.list()
    order = {"PENDING": 0, "RETRY": 1, "IN_PROGRESS": 2, "RESOLVED": 3, "COMPLETED": 4}
    return sorted(jobs, key=lambda j: (order.get(j["status"], 9), j["created_at"], j["job_id"]))


def _esc(value: Any) -> str:
    import html as _html

    return _html.escape(str(value or ""))


def _filter_jobs(jobs: list[dict], category: str = "", status: str = "", source: str = "", q: str = "") -> list[dict]:
    out = list(jobs)
    if category:
        out = [j for j in out if j.get("category") == category]
    if status and status != "ALL":
        out = [j for j in out if j.get("status") == status]
    if source:
        out = [j for j in out if j.get("source") == source]
    if q:
        needle = q.casefold()
        out = [j for j in out if needle in " ".join(
            str(j.get(k) or "") for k in ("doc_id", "title", "company", "reason", "source_url")).casefold()]
    return out


_MAN_QUEUE_TEMPLATE = Path(__file__).resolve().parents[2] / "templates" / "man-queue-template.html"


def _job_for_template(job: dict) -> dict:
    url = str(job.get("source_url") or "")
    steps = [str(s) for s in (job.get("steps") or [])]
    reason = str(job.get("reason") or "")
    return {
        "id": str(job.get("job_id") or ""),
        "title": str(job.get("title") or ""),
        "company": str(job.get("company") or ""),
        "date": str(job.get("filing_date") or ""),
        "status": str(job.get("status") or ""),
        "tries": int(job.get("retry_count") or 0),
        "category": str(job.get("category") or ""),
        "source": str(job.get("source") or ""),
        "docId": str(job.get("doc_id") or ""),
        "errorBadge": reason[:60],
        "sourceUrl": url if url.startswith(("http://", "https://")) else "#",
        "steps": steps,
        "command": str(job.get("retry_command") or ""),
        "checkedSteps": [False] * len(steps),
    }


def _manual_queue_html(jobs: list[dict], category: str = "", status: str = "PENDING",
                       source: str = "", q: str = "") -> str:
    # Page looks exactly like templates/man-queue-template.html: the template
    # file is served verbatim except real jobs, counts, filter options and the
    # initial filter state are injected. Filtering then happens in the
    # template's own JS (no server round-trip).
    import json
    import re

    page = _MAN_QUEUE_TEMPLATE.read_text()
    payload = json.dumps([_job_for_template(j) for j in jobs], ensure_ascii=False).replace("</", "<\\/")
    page, n = re.subn(r"const initialJobs = \[.*?\n    \];", "const initialJobs = " + payload + ";",
                      page, count=1, flags=re.DOTALL)
    assert n == 1, "initialJobs block not found in man-queue template"
    page = re.sub(r"const TOTAL_QUEUE_DOCS = \d+;", f"const TOTAL_QUEUE_DOCS = {len(jobs)};", page, count=1)
    pending = sum(1 for j in jobs if j.get("status") == "PENDING")
    page = re.sub(r"\d+ pending of \d+", f"{pending} pending of {len(jobs)}", page, count=1)
    page = re.sub(r"Showing \d+ jobs? \(\d+ pending in queue\)",
                  f"Showing {pending} jobs ({pending} pending in queue)", page, count=1)

    def _options(values, current, all_label):
        cur = current or "all"
        out = f'<option value="all"{" selected" if cur == "all" else ""}>{all_label}</option>'
        return out + "".join(
            f'<option value="{_esc(v)}"{" selected" if v == cur else ""}>{_esc(v)}</option>' for v in values)

    def _set_select(select_id, options_html):
        nonlocal page
        page, n = re.subn(r'(<select id="' + select_id + r'"[^>]*>).*?(</select>)',
                          lambda m: m.group(1) + options_html + m.group(2), page, count=1, flags=re.DOTALL)
        assert n == 1, f"select {select_id} not found in man-queue template"

    _set_select("categorySelect", _options(sorted({j.get("category") or "" for j in jobs} - {""}), category, "(all categories)"))
    _set_select("statusSelect", _options(sorted({j.get("status") or "" for j in jobs} - {""}), status, "(all)"))
    _set_select("sourceSelect", _options(sorted({j.get("source") or "" for j in jobs} - {""}), source, "(all)"))

    NL2 = chr(10)
    init = {"category": category or "all", "status": status or "PENDING",
            "source": source or "all", "search": q or ""}
    old_state = "category: 'all',\n        status: 'PENDING',\n        source: 'all',\n        search: ''"
    new_state = ("," + NL2).join(["category: " + json.dumps(init["category"]),
                          "        status: " + json.dumps(init["status"]),
                          "        source: " + json.dumps(init["source"]),
                          "        search: " + json.dumps(init["search"])])
    assert old_state in page, "filter state block not found in man-queue template"
    page = page.replace(old_state, new_state, 1)
    if q:
        page, n = re.subn(r'(id="searchInput"\s*\n\s*type="text")',
                          lambda m: m.group(1) + f'\n              value="{_esc(q)}"', page, count=1)
        assert n == 1, "search input not found in man-queue template"
    # embed_failed jobs get their own stat card (template only had the other three).
    page = page.replace(
        "thin_or_empty_html: pendingJobs.filter(j => j.category === 'thin_or_empty_html').length\n      };",
        "thin_or_empty_html: pendingJobs.filter(j => j.category === 'thin_or_empty_html').length,\n        embed_failed: pendingJobs.filter(j => j.category === 'embed_failed').length\n      };", 1)
    page = page.replace(
        "{ key: 'thin_or_empty_html', label: 'thin_or_empty_html', sublabel: 'Needs browser load', count: counts.thin_or_empty_html, dotColor: '#a2b0ad', isMono: true }\n      ];",
        "{ key: 'thin_or_empty_html', label: 'thin_or_empty_html', sublabel: 'Needs browser load', count: counts.thin_or_empty_html, dotColor: '#a2b0ad', isMono: true },\n        ...(counts.embed_failed ? [{ key: 'embed_failed', label: 'embed_failed', sublabel: 'PAIL embed failed', dotColor: '#c59f54', isMono: true }] : [])\n      ];", 1)
    return page


def _bad_uuid(value: str) -> bool:
    import uuid

    try:
        uuid.UUID(str(value))
        return False
    except ValueError:
        return True


def create_app(
    index_dir: Path | str | None = None,
    *,
    indexes: Any | None = None,
    open_indexes: Callable[..., Any] = open_qdrant_indexes,
    retrieve_fn: Callable[..., Any] = retrieve,
    answer_fn: Callable[..., Any] = answer_from_passages,
    api_key_sha256: str | None = None,
) -> FastAPI:
    resolved_dir = Path(index_dir or os.environ.get("NSE_INDEX_DIR") or DEFAULT_INDEX_DIR)
    state: dict[str, Any] = {"indexes": indexes, "error": None}
    lock = threading.Lock()
    expected_digest = (api_key_sha256 or os.environ.get("NSE_RAG_API_KEY_SHA256") or "").strip().lower()

    def require_auth(request: Request) -> None:
        # Fail closed: no configured digest means no authenticated access (F08.1 A008).
        if not expected_digest:
            raise HTTPException(status_code=401, detail="unauthorized")
        header = request.headers.get("authorization", "")
        scheme, _, token = header.partition(" ")
        if scheme.lower() != "bearer" or not token.strip():
            raise HTTPException(status_code=401, detail="unauthorized")
        supplied_digest = hashlib.sha256(token.strip().encode("utf-8")).hexdigest()
        if not hmac.compare_digest(supplied_digest, expected_digest):
            raise HTTPException(status_code=401, detail="unauthorized")

    def _open_default():
        return open_indexes(resolved_dir)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        if state["indexes"] is None:
            try:
                state["indexes"] = _open_default()
            except Exception as exc:  # fail closed: health/query report 503
                state["error"] = type(exc).__name__
        yield

    app = FastAPI(title="nse-rag", lifespan=lifespan)
    app.state.query_lock = lock

    @app.get("/health")
    def health() -> dict:
        if state["indexes"] is None:
            raise HTTPException(status_code=503, detail="indexes unavailable: " + str(state["error"]))
        idx = state["indexes"]
        if hasattr(idx, "store") and hasattr(idx, "embedder"):
            try:
                points = idx.store.count(idx.collection)
            except Exception:
                raise HTTPException(status_code=503, detail="qdrant unavailable")
            if points == 0:
                raise HTTPException(status_code=503, detail="qdrant collection empty (invalid inventory)")
            manifest_indexed = None
            manifest_path = resolved_dir / "manifest.sqlite3"
            if manifest_path.exists():
                try:
                    from nse_rag.manifest import Manifest
                    from nse_rag.schema import IngestStatus as _St
                    with Manifest(manifest_path) as manifest:
                        manifest_indexed = sum(
                            n for (dt, st), n in manifest.stats().items() if st == _St.INDEXED.value
                        )
                except Exception:
                    manifest_indexed = None
            return {
                "status": "ok", "backend": "qdrant", "node_count": points,
                "point_count": points, "manifest_indexed_documents": manifest_indexed,
                "collection": idx.collection,
            }
        return {"status": "ok", "node_count": getattr(idx, "node_count", None)}

    @app.get("/", response_class=HTMLResponse, dependencies=[Depends(require_auth)])
    def index() -> str:
        return INDEX_HTML

    @app.get("/ui", response_class=HTMLResponse)
    def ui() -> str:
        # Same page Caddy serves at /ui (infra/ec2/ui.html, from
        # templates/rag-ui-template.html). Public shell: the token is typed
        # in the page, remembered by the browser, sent only as Bearer header.
        ui_path = Path(__file__).resolve().parents[2] / "infra" / "ec2" / "ui.html"
        return ui_path.read_text()

    @app.post("/api/query", response_model=QueryResponse, dependencies=[Depends(require_auth)])
    def query(req: QueryRequest) -> QueryResponse:
        if state["indexes"] is None:
            raise HTTPException(status_code=503, detail="indexes unavailable")
        with lock:
            qfilters = None
            if req.filters is not None:
                try:
                    qfilters = QueryFilter(
                        symbol=req.filters.symbol, isin=req.filters.isin,
                        doc_type=req.filters.doc_type,
                        from_date=req.filters.from_date, to_date=req.filters.to_date,
                    )
                except ValueError as error:
                    raise HTTPException(status_code=400, detail=str(error))
            try:
                passages = retrieve_fn(
                    req.question,
                    state["indexes"],
                    mode=req.mode,
                    settings=RetrievalSettings(candidate_top_k=req.candidate_top_k, top_k=req.top_k),
                    filters=qfilters,
                )
            except TypeError:
                # backward-compat for older retrieve callables without filters kwarg
                passages = retrieve_fn(
                    req.question,
                    state["indexes"],
                    mode=req.mode,
                    settings=RetrievalSettings(candidate_top_k=req.candidate_top_k, top_k=req.top_k),
                )
            answer = answer_fn(req.question, passages)
        return QueryResponse(
            answer=answer.answer,
            insufficient_evidence=bool(answer.insufficient_evidence),
            references=[_ref_out(r) for r in answer.references],
            claims=[
                ClaimOut(
                    claim=c.claim,
                    status=c.status.value if hasattr(c.status, "value") else str(c.status),
                    references=[_ref_out(r) for r in c.references],
                )
                for c in (answer.claims or [])
            ],
            validation_note=answer.validation_note,
        )

    @app.post("/api/ingest", dependencies=[Depends(require_auth)])
    def ingest(req: IngestRequest) -> dict:
        """F10.6: authenticated batch upload into private Qdrant (loopback only)."""
        if state["indexes"] is None or not hasattr(state["indexes"], "store"):
            raise HTTPException(status_code=503, detail="indexes unavailable")
        store = state["indexes"].store
        expected_dim = int(getattr(store, "dim", 768) or 768)
        if any(len(pt.vector) != expected_dim for pt in req.points):
            raise HTTPException(status_code=400, detail=f"all vectors must be {expected_dim}-dim")
        import uuid as _uuid

        if any(_bad_uuid(pt.id) for pt in req.points):
            raise HTTPException(status_code=400, detail="all point ids must be UUIDs")
        try:
            n = store.upsert_points([pt.model_dump() for pt in req.points])
        except ValueError as error:
            raise HTTPException(status_code=400, detail=str(error))
        return {"upserted": n, "collection": getattr(store, "collection", None)}

    @app.get("/api/manual-jobs")
    def manual_jobs() -> dict:
        if not _manual_jobs_enabled():
            raise HTTPException(status_code=404, detail="manual queue page is disabled (local demo only)")
        _sync_manual_inbox(resolved_dir)
        return {"jobs": _read_manual_jobs(resolved_dir)}

    @app.post("/api/manual-jobs/{job_id}/remove")
    def manual_job_remove(job_id: str) -> dict:
        """Remove one job from the queue for good (e.g. corrupt URL). Local page only."""
        if not _manual_jobs_enabled():
            raise HTTPException(status_code=404, detail="manual queue page is disabled (local demo only)")
        from nse_rag.manual_queue import ManualQueue

        manifest_path = resolved_dir / "manifest.sqlite3"
        if not manifest_path.exists():
            raise HTTPException(status_code=404, detail="no such job")
        with ManualQueue(manifest_path) as queue:
            job = queue.remove(job_id, "removed_from_ui: corrupt or useless source URL")
        if job is None:
            raise HTTPException(status_code=404, detail="no such job")
        return {"job": job}

    @app.post("/api/manual-jobs/{job_id}/upload-file")
    def manual_job_upload(job_id: str, req: ManualUploadIn) -> dict:
        """Last-resort per-job file picker: the user picks a downloaded file
        for this one job. Saved into the manual inbox under the job id, then
        the same checked import runs and completes the job if it passes."""
        if not _manual_jobs_enabled():
            raise HTTPException(status_code=404, detail="manual queue page is disabled (local demo only)")
        ext = Path(req.filename).suffix.lower()
        if ext not in (".pdf", ".html", ".htm"):
            raise HTTPException(status_code=400, detail="only .pdf, .html or .htm files can be loaded")
        if len(req.content_base64) > 75_000_000:
            raise HTTPException(status_code=413, detail="file is over the 50 MB limit")
        import base64

        try:
            raw = base64.b64decode(req.content_base64, validate=True)
        except Exception:  # noqa: BLE001 - bad base64 from the picker
            raise HTTPException(status_code=400, detail="could not read the uploaded file") from None
        if len(raw) > 52_428_800:
            raise HTTPException(status_code=413, detail="file is over the 50 MB limit")
        from nse_rag.manual_queue import ManualQueue

        manifest_path = resolved_dir / "manifest.sqlite3"
        if not manifest_path.exists():
            raise HTTPException(status_code=404, detail="no such job")
        with ManualQueue(manifest_path) as queue:
            job = queue.get(job_id)
            if job is None:
                raise HTTPException(status_code=404, detail="no such job")
            if job["status"] in ("COMPLETED", "REMOVED"):
                raise HTTPException(status_code=409, detail=f"job is already {job['status']}")
        inbox = resolved_dir.parent / "manual-inbox"
        inbox.mkdir(parents=True, exist_ok=True)
        (inbox / f"{job_id}{ext}").write_bytes(raw)
        _sync_manual_inbox(resolved_dir)
        with ManualQueue(manifest_path) as queue:
            job = queue.get(job_id)
        if job is None or job["status"] != "COMPLETED":
            raise HTTPException(status_code=400,
                                detail="file was saved in data/manual-inbox/ but did not pass checks "
                                       "(wrong file, too small, or not the right document)")
        return {"job": job, "loaded": True}

    @app.get("/man-job-queue", response_class=HTMLResponse)
    def man_job_queue(category: str = "", status: str = "PENDING", source: str = "", q: str = "") -> str:
        if not _manual_jobs_enabled():
            raise HTTPException(status_code=404, detail="manual queue page is disabled (local demo only)")
        _sync_manual_inbox(resolved_dir)
        return _manual_queue_html(_read_manual_jobs(resolved_dir), category, status, source, q)

    return app


app = create_app()

if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host=os.environ.get("NSE_HOST", "127.0.0.1"), port=int(os.environ.get("NSE_PORT", "8000")))
