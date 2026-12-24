"""Command line interface for full-corpus indexing and grounded queries."""

from __future__ import annotations

import argparse
import logging
import os
from pathlib import Path
from typing import Sequence

from nse_rag.answer import ClaimStatus, answer_from_passages
from nse_rag.filters import QueryFilter
from nse_rag.index_store import (
    DEFAULT_INDEX_DIR,
    DEFAULT_METADATA_DIR,
    DEFAULT_PDF_DIR,
    NODE_CORPUS_FILENAME,
    build_local_indexes,
    build_local_indexes_incremental,
    build_qdrant_indexes_incremental,
    open_local_indexes,
    open_qdrant_indexes,
)
from nse_rag.manifest import Manifest
from nse_rag.retrieval import RetrievalMode, RetrievalSettings, retrieve

LOGGER = logging.getLogger("nse_rag")


def _add_ingest_parser(subparsers) -> None:
    parser = subparsers.add_parser(
        "ingest",
        help="extract all local PDFs and build fresh local Chroma and BM25 indexes",
    )
    parser.add_argument("--pdf-dir", type=Path, default=DEFAULT_PDF_DIR)
    parser.add_argument("--metadata-dir", type=Path, default=DEFAULT_METADATA_DIR)
    parser.add_argument("--index-dir", type=Path, default=DEFAULT_INDEX_DIR)
    parser.add_argument("--batch-size", type=int, default=128)
    parser.add_argument("--backend", choices=["chroma", "qdrant"], default=None,
                        help="index backend (default: $NSE_INDEX_BACKEND or chroma)")
    parser.add_argument("--incremental", action="store_true",
                        help="embed only manifest-pending docs (resumable)")
    parser.add_argument("--manifest", type=Path, default=None,
                        help="manifest sqlite path (default: <index-dir>/manifest.sqlite3)")
    parser.add_argument("--limit", type=int, default=None,
                        help="max documents to ingest this run (incremental only, F09.3 A005)")
    parser.set_defaults(handler=_ingest)


def _add_query_parser(subparsers) -> None:
    parser = subparsers.add_parser("query", help="retrieve passages and answer a question")
    parser.add_argument("question", nargs="+", help="question to answer")
    parser.add_argument(
        "--mode",
        choices=[mode.value for mode in RetrievalMode],
        default=RetrievalMode.DENSE.value,
        help="dense, hybrid (BM25 + dense RRF), or hybrid-rerank (adds one Cohere rerank call)",
    )
    parser.add_argument("--index-dir", type=Path, default=DEFAULT_INDEX_DIR)
    parser.add_argument("--backend", choices=["chroma", "qdrant"], default=None,
                        help="index backend (default: $NSE_INDEX_BACKEND or chroma)")
    parser.add_argument("--symbol")
    parser.add_argument("--isin")
    parser.add_argument("--doc-type", dest="doc_type")
    parser.add_argument("--from-date", dest="from_date")
    parser.add_argument("--to-date", dest="to_date")
    parser.add_argument("--candidate-top-k", type=int, default=30)
    parser.add_argument("--top-k", type=int, default=5)
    parser.set_defaults(handler=_query)


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="nse-rag",
        description="Build and query a local NSE PDF RAG index.",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)
    _add_ingest_parser(subparsers)
    _add_query_parser(subparsers)
    _add_manifest_parser(subparsers)
    return parser


def _manifest_path(args: argparse.Namespace) -> Path:
    return args.manifest or (args.index_dir / "manifest.sqlite3")


def _ingest(args: argparse.Namespace) -> None:
    backend = getattr(args, "backend", None) or os.environ.get("NSE_INDEX_BACKEND") or "chroma"
    if getattr(args, "incremental", False) and backend == "qdrant":
        with Manifest(_manifest_path(args)) as manifest:
            result = build_qdrant_indexes_incremental(
                args.pdf_dir, args.metadata_dir, args.index_dir,
                manifest=manifest, batch_size=args.batch_size, limit=getattr(args, 'limit', None),
            )
        s = result.summary
        print(f"Qdrant incremental ingest complete: pending={s.pending}, indexed={s.indexed}, "
              f"failed={s.failed}, chunks indexed={s.nodes_indexed}")
        return
    if getattr(args, "incremental", False):
        with Manifest(_manifest_path(args)) as manifest:
            result = build_local_indexes_incremental(
                args.pdf_dir, args.metadata_dir, args.index_dir,
                manifest=manifest, batch_size=args.batch_size, limit=getattr(args, 'limit', None),
            )
        s = result.summary
        print(f"Incremental ingest complete: pending={s.pending}, indexed={s.indexed}, "
              f"failed={s.failed}, chunks indexed={s.nodes_indexed}")
        print(f"Local index: {args.index_dir}")
        return
    result = build_local_indexes(
        args.pdf_dir,
        args.metadata_dir,
        args.index_dir,
        batch_size=args.batch_size,
    )
    summary = result.summary
    print(
        "Ingestion complete: "
        f"PDFs found={summary.pdfs_found}, "
        f"metadata records loaded={summary.metadata_records_loaded}, "
        f"documents indexed={summary.documents_indexed}, "
        f"documents skipped={summary.documents_skipped}, "
        f"chunks indexed={summary.nodes_indexed}"
    )
    print(f"Local index: {args.index_dir}")


def _query(args: argparse.Namespace) -> None:
    question = " ".join(args.question).strip()
    settings = RetrievalSettings(
        candidate_top_k=args.candidate_top_k,
        top_k=args.top_k,
    )
    backend = getattr(args, "backend", None) or os.environ.get("NSE_INDEX_BACKEND") or "chroma"
    filters = QueryFilter(
        symbol=args.symbol, isin=args.isin, doc_type=args.doc_type,
        from_date=args.from_date, to_date=args.to_date,
    )
    if backend == "qdrant":
        indexes = open_qdrant_indexes(args.index_dir)
    else:
        if not filters.is_empty:
            raise SystemExit("metadata filters require --backend qdrant")
        indexes = open_local_indexes(args.index_dir)
    if filters.is_empty and backend != "qdrant":
        passages = retrieve(question, indexes, mode=args.mode, settings=settings)
    else:
        passages = retrieve(question, indexes, mode=args.mode, settings=settings, filters=filters)
    answer = answer_from_passages(question, passages)

    print(f"Question: {question}\n")
    print(answer.answer)
    for reference in answer.references:
        details = []
        if reference.title:
            details.append(f"Title: {reference.title}")
        if reference.date:
            details.append(f"Date: {reference.date}")
        details_text = f" | {' | '.join(details)}" if details else ""
        print(
            f"\n[{reference.source_id}] Circular ID: {reference.circular_id}"
            f"{details_text} | PDF page: {reference.page_number}\n{reference.passage}"
        )
    if answer.claims:
        print(f"\nClaim checks ({answer.validation_note})")
        for claim in answer.claims:
            print(f"\n[{claim.status.value}] {claim.claim}")
            if not claim.references:
                print("  Evidence: no citation could be mapped; review required.")
            for reference in claim.references:
                title = f" | Title: {reference.title}" if reference.title else ""
                date = f" | Date: {reference.date}" if reference.date else ""
                print(
                    f"  Evidence: Circular ID: {reference.circular_id}{title}{date}"
                    f" | PDF page: {reference.page_number}\n  {reference.passage}"
                )
    if answer.insufficient_evidence:
        LOGGER.info("No supported answer found in retrieved passages")


def _add_manifest_parser(subparsers) -> None:
    parser = subparsers.add_parser("manifest", help="SQLite ingestion manifest ledger")
    parser.add_argument("--manifest", type=Path, default=None,
                        help="manifest sqlite path (default: data/index/manifest.sqlite3)")
    sub = parser.add_subparsers(dest="manifest_command", required=True)
    # --manifest accepted both before and after the subcommand (spec examples put it after)
    def _add_manifest_arg(sp):
        sp.add_argument("--manifest", type=Path, default=argparse.SUPPRESS,
                        help="manifest sqlite path (default: data/index/manifest.sqlite3)")
    _add_manifest_arg(sub.add_parser("init", help="create the manifest ledger if missing"))
    bf = sub.add_parser("backfill-legacy", help="import the F001 corpus without re-embedding")
    _add_manifest_arg(bf)
    bf.add_argument("--pdf-dir", type=Path, default=DEFAULT_PDF_DIR)
    bf.add_argument("--metadata-dir", type=Path, default=DEFAULT_METADATA_DIR)
    bf.add_argument("--index-dir", type=Path, default=DEFAULT_INDEX_DIR)
    _add_manifest_arg(sub.add_parser("stats", help="print counts grouped by doc_type and status"))
    parser.set_defaults(handler=_manifest)


def _manifest(args: argparse.Namespace) -> None:
    path = args.manifest or (DEFAULT_INDEX_DIR / "manifest.sqlite3")
    with Manifest(path) as manifest:
        if args.manifest_command == "init":
            print(f"Manifest ready: {path}")
        elif args.manifest_command == "backfill-legacy":
            summary = manifest.backfill_legacy(
                args.pdf_dir, args.metadata_dir,
                corpus_path=args.index_dir / NODE_CORPUS_FILENAME,
            )
            print(f"Backfill complete: PDFs found={summary.pdfs_found}, "
                  f"metadata records loaded={summary.metadata_records_loaded}, "
                  f"indexed={summary.indexed}, downloaded={summary.downloaded}, "
                  f"discovered (no PDF)={summary.discovered_extra}, duplicates={summary.duplicates}")
        elif args.manifest_command == "stats":
            rows = manifest.stats()
            if not rows:
                print("Manifest is empty (no documents).")
                return
            totals: dict[str, int] = {}
            for (doc_type, status), count in sorted(rows.items()):
                print(f"{doc_type}\t{status}\t{count}")
                totals[status] = totals.get(status, 0) + count
            print("--- stage totals ---")
            for status in sorted(totals):
                print(f"{status}\t{totals[status]}")
            print(f"total\t{sum(totals.values())}")


def main(argv: Sequence[str] | None = None) -> int:
    """Run the CLI. Credentials can be supplied with ``uv run --env-file``."""
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    args = _build_parser().parse_args(argv)
    args.handler(args)
    return 0
