"""SQLite ingestion manifest ledger (F09.1).

Single-file WAL ledger at ``data/index/manifest.sqlite3`` tracking every
document through discovered -> downloaded -> indexed / skipped / failed.
``indexed`` is only ever set by callers after vector + node persistence
succeeded (fail-closed parity invariant).
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from nse_rag.schema import DocumentMetadata, IngestStatus, from_legacy_circular_json

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS documents (
    doc_id             TEXT PRIMARY KEY,
    doc_type           TEXT NOT NULL,
    source_system      TEXT NOT NULL,
    status             TEXT NOT NULL DEFAULT 'discovered',
    filter_reason      TEXT,
    symbol             TEXT,
    isin               TEXT,
    company_name       TEXT,
    filing_date        TEXT,
    fiscal_period      TEXT,
    category           TEXT,
    title              TEXT NOT NULL,
    source_url         TEXT,
    local_path         TEXT,
    sha256             TEXT,
    file_size_bytes    INTEGER,
    page_count         INTEGER,
    chunk_count        INTEGER DEFAULT 0,
    dedup_key          TEXT,
    supersedes_doc_id  TEXT,
    legacy_circular_id TEXT,
    raw_meta_json      TEXT,
    error_message      TEXT,
    discovered_at      TEXT NOT NULL,
    updated_at         TEXT NOT NULL,
    tier               TEXT,
    url_kind           TEXT
);
CREATE INDEX IF NOT EXISTS idx_docs_status      ON documents(status);
CREATE INDEX IF NOT EXISTS idx_docs_sha256      ON documents(sha256);
CREATE INDEX IF NOT EXISTS idx_docs_dedup_key   ON documents(dedup_key);
CREATE INDEX IF NOT EXISTS idx_docs_entity_date ON documents(isin, filing_date, doc_type);

-- F09.4 A016.1/R005: append-only Reg 30 classification audit trail.
CREATE TABLE IF NOT EXISTS classifications (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    doc_id          TEXT NOT NULL REFERENCES documents(doc_id),
    decision        TEXT NOT NULL,
    category        TEXT NOT NULL,
    materiality     TEXT,
    reason          TEXT,
    confidence      REAL,
    model           TEXT NOT NULL,
    input_sha256    TEXT NOT NULL,
    evidence_fields TEXT NOT NULL,
    created_at      TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_classifications_doc ON classifications(doc_id);
"""

_COLUMNS = (
    "doc_id","doc_type","source_system","status","filter_reason","symbol","isin",
    "company_name","filing_date","fiscal_period","category","title","source_url",
    "local_path","sha256","file_size_bytes","page_count","chunk_count","dedup_key",
    "supersedes_doc_id","legacy_circular_id","raw_meta_json","error_message",
    "discovered_at","updated_at","tier","url_kind",
)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


@dataclass(frozen=True)
class UpsertStats:
    inserted: int
    already_present: int
    duplicates: int


@dataclass(frozen=True)
class BackfillSummary:
    pdfs_found: int
    metadata_records_loaded: int
    indexed: int
    downloaded: int
    discovered_extra: int
    duplicates: int


class Manifest:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(str(self.path))
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.execute("PRAGMA foreign_keys=ON")
        self._conn.execute("PRAGMA busy_timeout=5000")
        self._conn.executescript(SCHEMA_SQL)
        # F09.8 additive migration for pre-existing manifests.
        cols = {r[1] for r in self._conn.execute("PRAGMA table_info(documents)")}
        for col in ("tier", "url_kind"):
            if col not in cols:
                self._conn.execute(f"ALTER TABLE documents ADD COLUMN {col} TEXT")
        self._conn.commit()

    def close(self) -> None:
        self._conn.close()

    def __enter__(self) -> Manifest:
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    # -- writes ---------------------------------------------------------
    def upsert_discovered(
        self,
        records: list[DocumentMetadata],
        *,
        raw_meta: Mapping[str, dict] | None = None,
    ) -> UpsertStats:
        inserted = already = duplicates = 0
        now = _now()
        with self._conn:
            for rec in records:
                existing = self._conn.execute(
                    "SELECT doc_id, dedup_key FROM documents WHERE doc_id = ?", (rec.doc_id,)
                ).fetchone()
                if existing is not None:
                    already += 1
                    continue
                dedup = rec.dedup_key
                # Dedup requires entity evidence: a shared ISIN (cross-exchange
                # same filing) or byte-identical content. Title+date alone
                # produces false duplicates for generic circular titles
                # (F09.1 backfill evidence: 302/310 title+date collisions had
                # different SHA-256 contents).
                dup = None
                if rec.isin:
                    dup = self._conn.execute(
                        "SELECT doc_id FROM documents WHERE dedup_key = ? AND status != 'skipped_dup' LIMIT 1",
                        (dedup,),
                    ).fetchone()
                elif rec.sha256:
                    dup = self._conn.execute(
                        "SELECT doc_id FROM documents WHERE sha256 = ? AND doc_id != ? AND status != 'skipped_dup' LIMIT 1",
                        (rec.sha256, rec.doc_id),
                    ).fetchone()
                status = IngestStatus.DISCOVERED.value
                reason = None
                if dup is not None:
                    status = IngestStatus.SKIPPED_DUP.value
                    reason = f"dup_of:{dup['doc_id']}"
                    duplicates += 1
                raw_json = None
                if raw_meta and rec.doc_id in raw_meta:
                    raw_json = json.dumps(raw_meta[rec.doc_id], ensure_ascii=False)
                self._conn.execute(
                    f"INSERT INTO documents ({','.join(_COLUMNS)}) VALUES ({','.join('?' * len(_COLUMNS))})",
                    (
                        rec.doc_id, rec.doc_type.value, rec.source_system.value, status, reason,
                        rec.symbol, rec.isin, rec.company_name,
                        rec.filing_date.isoformat() if rec.filing_date else None,
                        rec.fiscal_period, rec.category, rec.title, rec.source_url,
                        rec.local_path, rec.sha256, rec.file_size_bytes, None, 0, dedup,
                        rec.supersedes_doc_id, rec.legacy_circular_id, raw_json, None, now, now, rec.tier, rec.url_kind,
                    ),
                )
                inserted += 1
        return UpsertStats(inserted, already, duplicates)


    def records_by_status(self, status: IngestStatus) -> list[DocumentMetadata]:
        rows = self._conn.execute(
            "SELECT * FROM documents WHERE status = ? ORDER BY discovered_at, doc_id",
            (status.value,),
        ).fetchall()
        return [self._row_to_metadata(row) for row in rows]

    def find_by_sha256(self, sha256: str | None, *, exclude_doc_id: str | None = None) -> str | None:
        """First non-skipped_dup doc_id sharing this content hash, else None."""
        if not sha256:
            return None
        row = self._conn.execute(
            "SELECT doc_id FROM documents WHERE sha256 = ? AND status != 'skipped_dup' "
            "AND (? IS NULL OR doc_id != ?) LIMIT 1",
            (sha256, exclude_doc_id, exclude_doc_id),
        ).fetchone()
        return row["doc_id"] if row else None

    def update_metadata(self, doc_id: str, *, isin: str | None = None, doc_type=None, symbol: str | None = None) -> None:
        """Resolve identifiers/doc_type in place (triage); recomputes dedup_key."""
        rec = self.get(doc_id)
        if rec is None:
            raise KeyError(f"unknown doc_id: {doc_id}")
        meta = self._row_to_metadata(rec) if isinstance(rec, dict) else rec
        merged = meta.model_copy(update={
            "isin": isin if isin is not None else meta.isin,
            "doc_type": doc_type if doc_type is not None else meta.doc_type,
            "symbol": symbol if symbol is not None else meta.symbol,
        })
        with self._conn:
            self._conn.execute(
                "UPDATE documents SET isin = ?, symbol = ?, doc_type = ?, dedup_key = ?, updated_at = ? WHERE doc_id = ?",
                (merged.isin, merged.symbol, merged.doc_type.value, merged.dedup_key, _now(), doc_id),
            )


    def set_local_path(self, doc_id: str, local_path: str) -> None:
        with self._conn:
            cur = self._conn.execute(
                "UPDATE documents SET local_path = ?, updated_at = ? WHERE doc_id = ?",
                (local_path, _now(), doc_id),
            )
        if cur.rowcount == 0:
            raise KeyError(f"unknown doc_id: {doc_id}")

    def mark_status(
        self,
        doc_id: str,
        status: IngestStatus,
        *,
        sha256: str | None = None,
        local_path: str | None = None,
        chunk_count: int | None = None,
        page_count: int | None = None,
        error: str | None = None,
        filter_reason: str | None = None,
    ) -> None:
        with self._conn:
            cur = self._conn.execute(
                """UPDATE documents SET status = ?, updated_at = ?,
                       sha256 = COALESCE(?, sha256),
                       local_path = COALESCE(?, local_path),
                       chunk_count = COALESCE(?, chunk_count),
                       page_count = COALESCE(?, page_count),
                       error_message = ?,
                       filter_reason = COALESCE(?, filter_reason)
                   WHERE doc_id = ?""",
                (status.value, _now(), sha256, local_path, chunk_count, page_count, error, filter_reason, doc_id),
            )
        if cur.rowcount == 0:
            raise KeyError(f"unknown doc_id: {doc_id}")


    def append_raw_meta(self, doc_id: str, updates: dict) -> None:
        """Merge updates into raw_meta_json without rewriting other keys."""
        current = self.raw_meta(doc_id)
        current.update(updates)
        import json as _json
        with self._conn:
            cur = self._conn.execute(
                "UPDATE documents SET raw_meta_json = ?, updated_at = ? WHERE doc_id = ?",
                (_json.dumps(current, ensure_ascii=False), _now(), doc_id),
            )
        if cur.rowcount == 0:
            raise KeyError(f"unknown doc_id: {doc_id}")

    # -- F09.4 classifications (append-only audit) ------------------------
    def record_classification(
        self, doc_id: str, *, decision: str, category: str, materiality: str | None,
        reason: str | None, confidence: float | None, model: str,
        input_sha256: str, evidence_fields: str,
    ) -> int:
        """Append one classification audit row; never updates history (R005)."""
        with self._conn:
            cur = self._conn.execute(
                """INSERT INTO classifications
                   (doc_id, decision, category, materiality, reason, confidence,
                    model, input_sha256, evidence_fields, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (doc_id, decision, category, materiality, reason, confidence,
                 model, input_sha256, evidence_fields, _now()),
            )
        return int(cur.lastrowid)

    def classifications_for(self, doc_id: str) -> list[dict]:
        rows = self._conn.execute(
            "SELECT * FROM classifications WHERE doc_id = ? ORDER BY id", (doc_id,)
        ).fetchall()
        return [dict(row) for row in rows]

    def latest_classification(self, doc_id: str) -> dict | None:
        rows = self.classifications_for(doc_id)
        return rows[-1] if rows else None

    def raw_meta(self, doc_id: str) -> dict:
        """Parsed raw_meta_json for a doc ({} when absent/unparseable)."""
        row = self._conn.execute(
            "SELECT raw_meta_json FROM documents WHERE doc_id = ?", (doc_id,)
        ).fetchone()
        if row is None or not row["raw_meta_json"]:
            return {}
        try:
            parsed = json.loads(row["raw_meta_json"])
        except (json.JSONDecodeError, TypeError):
            return {}
        return parsed if isinstance(parsed, dict) else {}

    # -- reads ----------------------------------------------------------
    def get_by_legacy_circular_id(self, legacy_circular_id: str) -> DocumentMetadata | None:
        """Look up the canonical record for a legacy circular id (migration)."""
        row = self._conn.execute(
            "SELECT * FROM documents WHERE legacy_circular_id = ? ORDER BY doc_id LIMIT 1",
            (legacy_circular_id,),
        ).fetchone()
        return self._row_to_metadata(row) if row else None

    def get(self, doc_id: str) -> dict | None:
        row = self._conn.execute("SELECT * FROM documents WHERE doc_id = ?", (doc_id,)).fetchone()
        return dict(row) if row is not None else None

    def _row_to_metadata(self, row: sqlite3.Row) -> DocumentMetadata:
        return DocumentMetadata(
            doc_id=row["doc_id"], doc_type=row["doc_type"], source_system=row["source_system"],
            title=row["title"], filing_date=row["filing_date"], symbol=row["symbol"],
            isin=row["isin"], company_name=row["company_name"], fiscal_period=row["fiscal_period"],
            category=row["category"], source_url=row["source_url"], local_path=row["local_path"],
            sha256=row["sha256"], file_size_bytes=row["file_size_bytes"],
            supersedes_doc_id=row["supersedes_doc_id"], legacy_circular_id=row["legacy_circular_id"],
            tier=row["tier"] if "tier" in row.keys() else None, url_kind=row["url_kind"] if "url_kind" in row.keys() else None,
        )

    def pending_for_ingest(self, limit: int | None = None) -> list[DocumentMetadata]:
        rows = self._conn.execute(
            "SELECT * FROM documents WHERE status IN (?, ?) ORDER BY discovered_at, doc_id",
            (IngestStatus.DOWNLOADED.value, IngestStatus.INDEXED.value),
        ).fetchall()
        pending: list[DocumentMetadata] = []
        for row in rows:
            if row["status"] == IngestStatus.INDEXED.value:
                local = row["local_path"]
                if not local or not Path(local).exists():
                    continue
                if file_sha256(Path(local)) == row["sha256"]:
                    continue
            pending.append(self._row_to_metadata(row))
            if limit is not None and len(pending) >= limit:
                break
        return pending

    def stats(self) -> dict[tuple[str, str], int]:
        rows = self._conn.execute(
            "SELECT doc_type, status, COUNT(*) AS n FROM documents GROUP BY doc_type, status"
        ).fetchall()
        return {(r["doc_type"], r["status"]): r["n"] for r in rows}

    # -- legacy backfill --------------------------------------------------
    def backfill_legacy(
        self,
        pdf_dir: Path,
        metadata_dir: Path,
        *,
        corpus_path: Path | None = None,
    ) -> BackfillSummary:
        """Import the F001 corpus without re-embedding.

        PDFs whose circular_id appears in the existing node corpus are marked
        ``indexed`` with its chunk count; other local PDFs become ``downloaded``
        (pending for incremental ingest); metadata records with no local PDF
        become ``discovered``. Stage counts are reported, never collapsed.
        """
        from nse_rag.ingest import discover_pdfs, load_metadata_for_pdfs

        pdf_paths = discover_pdfs(Path(pdf_dir))
        matched = load_metadata_for_pdfs(pdf_paths, Path(metadata_dir))
        corpus_counts: dict[str, int] = {}
        if corpus_path is not None and Path(corpus_path).exists():
            with Path(corpus_path).open(encoding="utf-8") as fh:
                for line in fh:
                    if not line.strip():
                        continue
                    meta = json.loads(line).get("metadata") or {}
                    cid = meta.get("circular_id")
                    if cid:
                        corpus_counts[str(cid)] = corpus_counts.get(str(cid), 0) + 1

        records: list[DocumentMetadata] = []
        raw_meta: dict[str, dict] = {}
        plan: list[tuple[str, IngestStatus, int]] = []  # doc_id, status, chunk_count
        for pdf_path in pdf_paths:
            raw = matched.by_pdf.get(pdf_path)
            if raw is not None:
                rec = from_legacy_circular_json(dict(raw), pdf_path)
                raw_meta[rec.doc_id] = dict(raw)
            else:
                rec = DocumentMetadata(
                    doc_id=f"exchangecirculars:{pdf_path.stem}",
                    doc_type="exchange_circular",
                    source_system="exchangecirculars",
                    title=pdf_path.stem,
                    local_path=str(pdf_path),
                    legacy_circular_id=pdf_path.stem,
                )
            rec.sha256 = file_sha256(pdf_path)
            rec.file_size_bytes = pdf_path.stat().st_size
            records.append(rec)
            chunks = corpus_counts.get(rec.legacy_circular_id or "")
            plan.append((rec.doc_id, IngestStatus.INDEXED if chunks else IngestStatus.DOWNLOADED, chunks or 0))

        matched_ids = {str(r.get("circular_id")) for r in matched.by_pdf.values()}
        pdf_stems = {p.stem for p in pdf_paths}
        discovered_extra = 0
        for meta_path in sorted(Path(metadata_dir).glob("*.json")):
            if meta_path.name == "all_circulars_metadata.json":
                continue
            try:
                raw = json.loads(meta_path.read_text(encoding="utf-8"))
            except (OSError, UnicodeError, json.JSONDecodeError):
                continue
            if not isinstance(raw, dict):
                continue
            cid = str(raw.get("circular_id") or "")
            if not cid or cid in matched_ids or cid in pdf_stems:
                continue
            local = raw.get("pdf_local_path")
            pdf_candidate = Path(local) if isinstance(local, str) and local else meta_path.with_suffix(".pdf")
            rec = from_legacy_circular_json(raw, pdf_candidate)
            rec.local_path = str(pdf_candidate) if pdf_candidate.exists() else None
            records.append(rec)
            raw_meta[rec.doc_id] = raw
            discovered_extra += 1

        stats = self.upsert_discovered(records, raw_meta=raw_meta)
        indexed = downloaded = 0
        for doc_id, status, chunks in plan:
            row = self.get(doc_id)
            if row is None or row["status"] == IngestStatus.SKIPPED_DUP.value:
                continue
            rec_sha = next(r.sha256 for r in records if r.doc_id == doc_id)
            self.mark_status(doc_id, status, sha256=rec_sha, chunk_count=chunks, error=None)
            if status == IngestStatus.INDEXED:
                indexed += 1
            else:
                downloaded += 1
        return BackfillSummary(
            pdfs_found=len(pdf_paths),
            metadata_records_loaded=matched.records_loaded,
            indexed=indexed,
            downloaded=downloaded,
            discovered_extra=discovered_extra,
            duplicates=stats.duplicates,
        )
