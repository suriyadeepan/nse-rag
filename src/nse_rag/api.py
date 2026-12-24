"""Thin FastAPI query service over the existing retrieval pipeline .

Reuses ``open_local_indexes``, ``retrieve`` and ``answer_from_passages``;
no retrieval/answer logic lives here. Queries are serialized behind one
lock because the shared Chroma/BM25 indexes are stateful and Cohere
reranking must stay sequential (existing rate-limit pacing).
"""

from __future__ import annotations

import hashlib
import hmac
import os
import threading
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Callable, Literal

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, field_validator

from nse_rag.answer import answer_from_passages
from nse_rag.filters import QueryFilter
from nse_rag.index_store import DEFAULT_INDEX_DIR, open_local_indexes, open_qdrant_indexes
from nse_rag.retrieval import RetrievalSettings, retrieve

QueryMode = Literal["dense", "hybrid", "hybrid-rerank"]


class FiltersIn(BaseModel):
    symbol: str | None = None
    isin: str | None = None
    doc_type: str | None = None
    from_date: str | None = None
    to_date: str | None = None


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
    )


def create_app(
    index_dir: Path | str | None = None,
    *,
    indexes: Any | None = None,
    open_indexes: Callable[..., Any] = open_local_indexes,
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
        if open_indexes is open_local_indexes and os.environ.get("NSE_INDEX_BACKEND", "").lower() == "qdrant":
            return open_qdrant_indexes(resolved_dir)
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

    return app


app = create_app()

if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host=os.environ.get("NSE_HOST", "127.0.0.1"), port=int(os.environ.get("NSE_PORT", "8000")))
