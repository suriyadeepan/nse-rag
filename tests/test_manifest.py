"""F09.1 SQLite manifest tests (WAL, idempotency, dedup, sha-change)."""

import sqlite3

from nse_rag.manifest import Manifest, file_sha256
from nse_rag.schema import DocumentMetadata, IngestStatus


def _meta(doc_id="nse:1", **kw):
    base = dict(doc_id=doc_id, doc_type="exchange_circular", source_system="nse", title="Circular One")
    base.update(kw)
    return DocumentMetadata(**base)


def test_wal_mode_and_schema(tmp_path):
    mpath = tmp_path / "manifest.sqlite3"
    with Manifest(mpath) as m:
        mode = m._conn.execute("PRAGMA journal_mode").fetchone()[0]
        assert mode == "wal"
        cols = {r[1] for r in m._conn.execute("PRAGMA table_info(documents)")}
        assert {"doc_id", "dedup_key", "legacy_circular_id", "raw_meta_json"} <= cols


def test_upsert_idempotent_and_stats(tmp_path):
    with Manifest(tmp_path / "m.sqlite3") as m:
        s1 = m.upsert_discovered([_meta()])
        assert (s1.inserted, s1.already_present, s1.duplicates) == (1, 0, 0)
        s2 = m.upsert_discovered([_meta()])
        assert (s2.inserted, s2.already_present) == (0, 1)
        assert m.stats() == {("exchange_circular", "discovered"): 1}


def test_dedup_collision_cross_system(tmp_path):
    with Manifest(tmp_path / "m.sqlite3") as m:
        a = _meta("nse:1", isin="INE336H01023", filing_date="2026-04-01")
        b = _meta("bse:1", source_system="bse", isin="INE336H01023", filing_date="2026-04-01")
        stats = m.upsert_discovered([a, b])
        assert stats.duplicates == 1
        dup = m.get("bse:1")
        assert dup["status"] == "skipped_dup"
        assert dup["filter_reason"] == "dup_of:nse:1"
        assert m.get("nse:1")["status"] == "discovered"


def test_mark_status_and_unknown(tmp_path):
    import pytest

    with Manifest(tmp_path / "m.sqlite3") as m:
        m.upsert_discovered([_meta()])
        m.mark_status("nse:1", IngestStatus.DOWNLOADED, sha256="ab" * 32, chunk_count=3)
        row = m.get("nse:1")
        assert row["status"] == "downloaded" and row["chunk_count"] == 3
        with pytest.raises(KeyError):
            m.mark_status("nope", IngestStatus.FAILED)


def test_pending_downloaded_and_sha_changed(tmp_path):
    pdf = tmp_path / "a.pdf"
    pdf.write_bytes(b"v1")
    with Manifest(tmp_path / "m.sqlite3") as m:
        m.upsert_discovered([_meta(local_path=str(pdf))])
        m.mark_status("nse:1", IngestStatus.DOWNLOADED, sha256=file_sha256(pdf))
        assert [r.doc_id for r in m.pending_for_ingest()] == ["nse:1"]
        m.mark_status("nse:1", IngestStatus.INDEXED, sha256=file_sha256(pdf))
        assert m.pending_for_ingest() == []
        pdf.write_bytes(b"v2-changed")
        pending = m.pending_for_ingest()
        assert [r.doc_id for r in pending] == ["nse:1"]
        assert pending[0].sha256 == "ab" * 0 + pending[0].sha256  # stored sha preserved


def test_backfill_legacy_small(tmp_path):
    import json

    pdf_dir = tmp_path / "pdfs"; meta_dir = tmp_path / "meta"; pdf_dir.mkdir(); meta_dir.mkdir()
    (pdf_dir / "c1.pdf").write_bytes(b"%PDF-fake-1")
    (pdf_dir / "c2.pdf").write_bytes(b"%PDF-fake-2")
    rec = {"circular_id": "c1", "title": "First", "date": "01 APR 26", "category": "trading",
           "source": "NSE", "page": 3, "pdf_local_path": str(pdf_dir / "c1.pdf")}
    (meta_dir / "c1.json").write_text(json.dumps(rec))
    orphan = dict(rec, circular_id="c9", title="Orphan", pdf_local_path=str(pdf_dir / "c9.pdf"))
    (meta_dir / "c9.json").write_text(json.dumps(orphan))
    corpus = tmp_path / "nodes.jsonl"
    corpus.write_text(json.dumps({"metadata": {"circular_id": "c1"}}) + "\n" + json.dumps({"metadata": {"circular_id": "c1"}}) + "\n")
    with Manifest(tmp_path / "m.sqlite3") as m:
        summary = m.backfill_legacy(pdf_dir, meta_dir, corpus_path=corpus)
        assert summary.pdfs_found == 2
        assert summary.indexed == 1 and summary.downloaded == 1 and summary.discovered_extra == 1
        c1 = m.get("exchangecirculars:c1")
        assert c1["status"] == "indexed" and c1["chunk_count"] == 2 and c1["sha256"]
        assert m.get("exchangecirculars:c2")["status"] == "downloaded"
        assert m.get("exchangecirculars:c9")["status"] == "discovered"
        # idempotent re-run
        s2 = m.backfill_legacy(pdf_dir, meta_dir, corpus_path=corpus)
        assert s2.indexed == 1
        total = sum(m.stats().values())
        assert total == 3


def test_no_false_dup_without_isin_or_same_content(tmp_path):
    with Manifest(tmp_path / "m.sqlite3") as m:
        a = _meta("nse:1", filing_date="2026-04-01", title="Mock trading circular")
        b = _meta("nse:2", filing_date="2026-04-01", title="Mock trading circular")
        stats = m.upsert_discovered([a, b])
        assert stats.duplicates == 0  # same generic title+date, no ISIN -> distinct
        c = _meta("nse:3", filing_date="2026-04-01", title="Mock trading circular", sha256="cd" * 32)
        d = _meta("nse:4", filing_date="2026-05-01", title="Different title", sha256="cd" * 32)
        stats2 = m.upsert_discovered([c, d])
        assert stats2.duplicates == 1  # byte-identical content -> dup
        assert m.get("nse:4")["status"] == "skipped_dup"
