"""F10.6 CRISIL title lane: CRISIL PDFs are not public, but the announcement
title (company + rating action) plus filing date is useful searchable text.

For each CRISIL row in range that is still queued_download (or failed), when
the title carries a company name AND a credit-rating signal, create ONE chunk
from "company - title (date)", embed locally (PAIL 768+L2, same space as
F10.4), and upsert to local Qdrant. Rows without company or rating signal are
dropped (recorded in raw_meta, never queued for manual download).
CRISIL never enters the manual queue from this lane.
"""
from __future__ import annotations

import argparse
import json
import re
import sqlite3
import sys
import time
from pathlib import Path

sys.path.insert(0, "src")

from nse_rag.manifest import Manifest
from nse_rag.qdrant_store import QdrantChunkStore
from nse_rag.schema import IngestStatus

RATING_RE = re.compile(r"Crisil\s+(AAA|AA|A|BBB|BB|B|C|D)\b|rating", re.IGNORECASE)
FILLER_PREFIXES = ("rating update", "rating", "update", "ratings")


def parse_title(title: str | None) -> tuple[str | None, bool]:
    """Return (company, has_rating_signal)."""
    text = (title or "").strip()
    if not text or ":" not in text:
        return None, bool(RATING_RE.search(text))
    first, rest = text.split(":", 1)
    company = first.strip()
    if company.lower().strip(" -") in FILLER_PREFIXES and rest:
        company = rest.split(":")[0].strip()
    if len(company) < 3 or company.lower() in FILLER_PREFIXES:
        company = None
    return company, bool(RATING_RE.search(text))


def title_chunk_text(company: str, title: str, filing_date: str | None) -> str:
    return f"{company} — {title} ({filing_date or 'date unknown'})"


def select_crisil_rows(manifest: Path, start: str, end: str) -> list[dict]:
    con = sqlite3.connect(f"file:{manifest}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    rows = [dict(r) for r in con.execute(
        "SELECT doc_id, title, company_name, filing_date, source_url, source_system, status, raw_meta_json "
        "FROM documents WHERE filing_date>=? AND filing_date<=? "
        "AND status IN ('queued_download','failed') "
        "AND (lower(source_system) LIKE '%crisil%' OR lower(title) LIKE '%crisil%')",
        (start, end))]
    con.close()
    out = []
    for row in rows:
        raw = json.loads(row.get("raw_meta_json") or "{}")
        disp = (raw.get("crisil_title") or {}).get("disposition")
        if disp and disp != "dropped_no_company_or_rating":
            continue  # already handled (chunk created) — idempotent
        # Legacy dropped rows may still be queued_download/failed (old bug:
        # dropped disposition recorded but status never changed, so the
        # downloader fetched the CRISIL URL). Re-include them so run()
        # re-marks them skipped_noise below; safe after the fix because
        # select only returns queued_download/failed rows.
        if row.get("status") == "indexed" and (raw.get("f104") or {}).get("disposition") == "indexed":
            continue
        out.append(row)
    return out


def run(manifest_path: Path, start: str, end: str, qdrant_url: str) -> dict:
    from llama_index.core.schema import TextNode

    from nse_rag.chunk_embed import DOC_EMBEDDER
    from nse_rag.embeddings import PailEmbedder, verify_embedder_space
    from nse_rag.manual_queue import ManualQueue

    rows = select_crisil_rows(manifest_path, start, end)
    kept, dropped = [], []
    for row in rows:
        company, has_rating = parse_title(row.get("title"))
        company = company or (row.get("company_name") or None)
        if company and has_rating:
            kept.append((row, company))
        else:
            dropped.append((row, company, has_rating))

    store = QdrantChunkStore.from_url(qdrant_url, collection="f104_chunks_768", dim=768, int8_quantization=True)
    embedder = PailEmbedder()
    verify_embedder_space(embedder, expected_model="qwen3-embedding-8b-q4_k_m", expected_dim=768)
    now = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    with Manifest(manifest_path) as manifest:
        for row, company, _rating in dropped:
            manifest.append_raw_meta(row["doc_id"], {"crisil_title": {
                "disposition": "dropped_no_company_or_rating", "recorded_at": now}})
            # Must change status too, else download_queued fetches the
            # (non-public) CRISIL URL next stage. Operator rule: no
            # company+rating in title -> drop, never download.
            manifest.mark_status(row["doc_id"], IngestStatus.SKIPPED_NOISE,
                                 filter_reason="crisil_no_company_or_rating_title")
        for row, company in kept:
            text = title_chunk_text(company, row["title"] or "", row.get("filing_date"))
            node = TextNode(text=text, metadata={
                "doc_id": row["doc_id"], "page_number": 1, "source_url": row.get("source_url"),
                "title": row.get("title"), "company_name": company,
                "filing_date": row.get("filing_date"), "kind": "crisil_title",
            })
            n = store.upsert_nodes([node], embedder)
            manifest.append_raw_meta(row["doc_id"], {
                "crisil_title": {"disposition": "title_chunk_created", "chunks": n, "recorded_at": now},
                "f104": {"disposition": "indexed", "chunks": n, "pages": 1,
                         "embedder": DOC_EMBEDDER, "kind": "crisil_title", "recorded_at": now},
            })
            manifest.mark_status(row["doc_id"], IngestStatus.INDEXED, chunk_count=n, page_count=1)
            manifest.record_classification(
                row["doc_id"], decision="KEEP", category="f106_crisil_title", materiality=None,
                reason=f"title chunk company={company}", confidence=None, model=DOC_EMBEDDER,
                input_sha256="", evidence_fields=f"title={row.get('title')}")
    # CRISIL is never a manual-queue item: close any open crisil jobs in range.
    with ManualQueue(manifest_path) as queue:
        closed = 0
        for job in queue.list():
            if job["category"] == "crisil_browser_import" and job["status"] != "COMPLETED":
                queue.complete(job["job_id"]); closed += 1
    result = {"range": [start, end], "crisil_rows": len(rows), "title_chunks_created": len(kept),
              "dropped": len(dropped), "manual_jobs_completed": closed}
    print(json.dumps(result), flush=True)
    return result


def main(argv=None) -> int:
    import os
    ap = argparse.ArgumentParser(description="F10.6 CRISIL title-chunk lane")
    ap.add_argument("--manifest", type=Path, default=Path("data/index/manifest.sqlite3"))
    ap.add_argument("--start", required=True)
    ap.add_argument("--end", required=True)
    ap.add_argument("--qdrant-url", default=os.environ.get("QDRANT_URL") or "http://127.0.0.1:6333")
    args = ap.parse_args(argv)
    run(args.manifest, args.start, args.end, args.qdrant_url)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
