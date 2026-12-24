"""F09.1 incremental ingest: skip unchanged, reindex modified, crash-resume."""

import json

import pymupdf
import pytest
from llama_index.core.embeddings import MockEmbedding

from nse_rag.index_store import build_local_indexes_incremental, open_local_indexes
from nse_rag.manifest import Manifest


def write_pdf(path, text):
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((72, 72), text)
    doc.save(path)
    doc.close()
    return path


def setup_corpus(tmp_path, texts):
    pdf_dir = tmp_path / "pdfs"; meta_dir = tmp_path / "meta"; pdf_dir.mkdir(); meta_dir.mkdir()
    for i, text in enumerate(texts, 1):
        cid = f"c{i}"
        pdf = write_pdf(pdf_dir / f"{cid}.pdf", text)
        rec = {"circular_id": cid, "title": f"Circular {i}", "date": "01 APR 26",
               "category": "trading", "source": "NSE", "pdf_local_path": str(pdf)}
        (meta_dir / f"{cid}.json").write_text(json.dumps(rec))
    return pdf_dir, meta_dir


def corpus_texts(index_dir):
    return [json.loads(l)["text"] for l in (index_dir / "nodes.jsonl").read_text().splitlines() if l.strip()]


def test_incremental_skip_modify(tmp_path):
    pdf_dir, meta_dir = setup_corpus(tmp_path, ["alpha one", "beta two", "gamma three"])
    index_dir = tmp_path / "index"
    model = MockEmbedding(embed_dim=8)
    with Manifest(index_dir / "manifest.sqlite3") as m:
        m.backfill_legacy(pdf_dir, meta_dir)
        r1 = build_local_indexes_incremental(pdf_dir, meta_dir, index_dir, manifest=m, embedding_model=model)
        assert (r1.summary.pending, r1.summary.indexed, r1.summary.failed) == (3, 3, 0)
        assert r1.indexes.node_count == 3
        ids1 = {json.loads(l)["id_"] for l in (index_dir / "nodes.jsonl").read_text().splitlines()}

        r2 = build_local_indexes_incremental(pdf_dir, meta_dir, index_dir, manifest=m, embedding_model=model)
        assert (r2.summary.pending, r2.summary.indexed) == (0, 0)
        assert r2.indexes.node_count == 3

        write_pdf(pdf_dir / "c2.pdf", "beta two REVISED")
        assert [r.doc_id for r in m.pending_for_ingest()] == ["exchangecirculars:c2"]
        r3 = build_local_indexes_incremental(pdf_dir, meta_dir, index_dir, manifest=m, embedding_model=model)
        assert (r3.summary.indexed, r3.indexes.node_count) == (1, 3)
        assert any("REVISED" in t for t in corpus_texts(index_dir))
        ids3 = {json.loads(l)["id_"] for l in (index_dir / "nodes.jsonl").read_text().splitlines()}
        assert ids3 == ids1  # deterministic ids: replacement, not duplication
        assert open_local_indexes(index_dir, embedding_model=model).node_count == 3


def test_incremental_crash_resume(tmp_path):
    pdf_dir, meta_dir = setup_corpus(tmp_path, ["alpha one", "beta two", "gamma three"])
    index_dir = tmp_path / "index"
    model = MockEmbedding(embed_dim=8)
    with Manifest(index_dir / "manifest.sqlite3") as m:
        m.backfill_legacy(pdf_dir, meta_dir)

        def crash_after_first(doc_id):
            raise RuntimeError("simulated crash")

        with pytest.raises(RuntimeError):
            build_local_indexes_incremental(pdf_dir, meta_dir, index_dir, manifest=m,
                                            embedding_model=model, _fail_hook=crash_after_first)
        statuses = {d: m.get(d)["status"] for d in
                    ("exchangecirculars:c1", "exchangecirculars:c2", "exchangecirculars:c3")}
        assert statuses["exchangecirculars:c1"] == "indexed"
        assert statuses["exchangecirculars:c2"] == "downloaded"

        r = build_local_indexes_incremental(pdf_dir, meta_dir, index_dir, manifest=m, embedding_model=model)
        assert (r.summary.pending, r.summary.indexed) == (2, 2)
        assert r.indexes.node_count == 3
        assert all(m.get(f"exchangecirculars:c{i}")["status"] == "indexed" for i in (1, 2, 3))
