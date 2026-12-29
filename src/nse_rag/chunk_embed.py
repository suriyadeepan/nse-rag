"""Chunking + selection + cost ledger for F10.4 (A001 revised).

Docs are embedded LOCALLY by PAIL (PailEmbedder) and truncated to 768 + L2;
queries are embedded by OpenCode Go (768). Cross-source retrieval was proven
near-lossless in experiments E1/E3 (cosine 0.987 same-text; hard-set MRR
degradation 4.64%, Recall@5/10 0%). Chunking reuses the F001 recipe
(PyMuPDF per page + SentenceSplitter 500/50) and F10.3's HTML tag-strip.
"""

from __future__ import annotations

import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pymupdf
from llama_index.core.node_parser import SentenceSplitter
from llama_index.core.schema import TextNode

from nse_rag.content_filter import html_to_text

EMBEDDING_SPACE = "pail-qwen3-embedding-8b-q4_k_m/native4096-trunc768-l2 (docs) + opencode-qwen3-embedding-8b/dim768 (queries)"
DOC_EMBEDDER = "pail:qwen3-embedding-8b-q4_k_m trunc768+l2"
QUERY_EMBEDDER = "opencode-go:qwen3-embedding-8b dim768"


def default_splitter() -> SentenceSplitter:
    return SentenceSplitter(chunk_size=500, chunk_overlap=50)


def _base_meta(row: Mapping[str, Any], kind: str) -> dict[str, Any]:
    tier = row.get('tier') or 'tier1'
    return {
        'doc_id': row['doc_id'],
        'tier': tier,
        'doc_type': row.get('doc_type'),
        'source_system': row.get('source_system'),
        'source_url': row.get('source_url'),
        'symbol': row.get('symbol'),
        'isin': row.get('isin'),
        'filing_date': row.get('filing_date'),
        'company_name': row.get('company_name'),
        'title': row.get('title'),
        'kind': kind,
        'embedding_space': EMBEDDING_SPACE,
    }


def chunk_pdf(path, row: Mapping[str, Any], splitter: SentenceSplitter | None = None) -> list[TextNode]:
    """Per-page PDF nodes with real 1-based page numbers (F001 recipe)."""
    splitter = splitter or default_splitter()
    base = _base_meta(row, 'pdf')
    nodes: list[TextNode] = []
    doc = pymupdf.open(Path(path))
    try:
        for page_index, page in enumerate(doc, start=1):
            text = page.get_text('text').strip()
            if not text:
                continue
            meta = dict(base, page_number=page_index)
            for chunk in splitter.split_text(text):
                nodes.append(TextNode(text=chunk, metadata=dict(meta)))
    finally:
        doc.close()
    return nodes


def chunk_html(path, row: Mapping[str, Any], splitter: SentenceSplitter | None = None) -> list[TextNode]:
    """HTML nodes on a single logical page (page_number=1, A002)."""
    splitter = splitter or default_splitter()
    text = html_to_text(Path(path).read_bytes())
    meta = dict(_base_meta(row, 'html'), page_number=1)
    return [TextNode(text=c, metadata=dict(meta)) for c in splitter.split_text(text)]


def chunk_document(path, row: Mapping[str, Any], kind: str, splitter: SentenceSplitter | None = None) -> list[TextNode]:
    return chunk_html(path, row, splitter) if kind == 'html' else chunk_pdf(path, row, splitter)


def f103_disposition(row: Mapping[str, Any]) -> str | None:
    raw = row.get('raw_meta') if isinstance(row.get('raw_meta'), dict) else None
    if raw is None:
        import json as _json
        try:
            raw = _json.loads(row.get('raw_meta_json') or '{}')
        except Exception:
            return None
    return ((raw.get('f103') or {}).get('disposition'))


def f104_done(row: Mapping[str, Any]) -> bool:
    raw = row.get('raw_meta') if isinstance(row.get('raw_meta'), dict) else None
    if raw is None:
        import json as _json
        try:
            raw = _json.loads(row.get('raw_meta_json') or '{}')
        except Exception:
            return False
    return ((raw.get('f104') or {}).get('disposition')) == 'indexed'


def select_keep(rows: Sequence[Mapping[str, Any]], start: str, end: str) -> list[Mapping[str, Any]]:
    """F10.3 content_keep rows in [start, end] (inclusive, filing_date string
    compare), excluding rows F10.4 already indexed. Order preserved."""
    out = []
    for row in rows:
        if f103_disposition(row) != 'content_keep':
            continue
        filed = str(row.get('filing_date') or '')
        if not (start <= filed <= end):
            continue
        if f104_done(row):
            continue
        out.append(row)
    return out


@dataclass
class CostLedger:
    """Every embedding call, priced or free. Never invents a price: unknown
    usage is recorded as tokens=None with the raw basis noted."""

    entries: list[dict] = field(default_factory=list)

    def add(self, *, kind: str, source: str, chunks: int, tokens: int | None,
            list_cost_usd: float | None, basis: str, seconds: float = 0.0) -> None:
        self.entries.append({
            'kind': kind, 'source': source, 'chunks': chunks, 'tokens': tokens,
            'list_cost_usd': list_cost_usd, 'basis': basis, 'seconds': round(seconds, 2),
            'at': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()),
        })

    def totals(self) -> dict:
        priced = [e for e in self.entries if e['list_cost_usd'] is not None]
        tokens = [e for e in self.entries if e['tokens'] is not None]
        chunks = sum(e['chunks'] for e in self.entries)
        total_cost = sum(e['list_cost_usd'] for e in priced)
        total_tokens = sum(e['tokens'] for e in tokens)
        return {
            'calls': len(self.entries),
            'chunks': chunks,
            'tokens': total_tokens if tokens else None,
            'total_list_cost_usd': total_cost if priced else None,
            'avg_cost_per_chunk_usd': (total_cost / chunks) if priced and chunks else None,
            'avg_cost_per_1m_tokens_usd': (total_cost / total_tokens * 1_000_000) if priced and tokens and total_tokens else None,
        }

    def to_dict(self) -> dict:
        return {'entries': self.entries, 'totals': self.totals()}


def usage_tokens(usage: Mapping[str, Any] | None) -> int | None:
    if not usage:
        return None
    oc = usage.get('opencode') or {}
    toks = oc.get('tokens') or {}
    if toks.get('input') is not None:
        return int(toks['input'])
    if usage.get('total_tokens') is not None:
        return int(usage['total_tokens'])
    if usage.get('prompt_tokens') is not None:
        return int(usage['prompt_tokens'])
    return None


def usage_list_cost(usage: Mapping[str, Any] | None) -> float | None:
    if not usage:
        return None
    oc = usage.get('opencode') or {}
    if oc.get('list_cost') is not None:
        return float(oc['list_cost'])
    return None
