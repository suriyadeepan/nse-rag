"""F10.4 bulk stage: chunk + embed (LOCAL PAIL) the F10.3 content_keep week.

Docs are embedded on PAIL (`qwen3-embedding-8b-q4_k_m`, native 4096 ->
truncate768 + L2); queries in later stages use OpenCode Go 768 (A001 revised,
E1/E3 evidence). Resumable: rows with f104.disposition=indexed are skipped.
`indexed` is marked only after vectors persist (fail-closed, docs/013).
Probe mode (--probe N) writes only to a *_probe collection, never the manifest.
"""
import argparse
import json
import os
import sqlite3
import sys
import time

sys.path.insert(0, 'src')

from nse_rag.chunk_embed import (
    DOC_EMBEDDER,
    CostLedger,
    chunk_document,
    f103_disposition,
    select_keep,
)
from nse_rag.embeddings import PailEmbedder, verify_embedder_space
from nse_rag.manifest import Manifest
from nse_rag.qdrant_store import QdrantChunkStore
from nse_rag.schema import IngestStatus

COLS = ("doc_id,tier,doc_type,source_system,source_url,symbol,isin,filing_date,"
        "company_name,title,local_path,sha256,raw_meta_json,status")


def load_rows(manifest_path):
    con = sqlite3.connect(f'file:{manifest_path}?mode=ro', uri=True)
    con.row_factory = sqlite3.Row
    rows = [dict(r) for r in con.execute(f"SELECT {COLS} FROM documents")]
    con.close()
    return rows


def kind_of(row):
    raw = json.loads(row.get('raw_meta_json') or '{}')
    return ((raw.get('f103') or {}).get('kind')) or 'pdf'


def run(args):
    rows = load_rows(args.manifest)
    eligible = select_keep(rows, args.start, args.end)
    done_already = sum(1 for r in rows if f103_disposition(r) == 'content_keep'
                       and args.start <= str(r.get('filing_date') or '') <= args.end) - len(eligible)
    target = eligible[:args.probe] if args.probe else eligible[:args.limit] if args.limit else eligible
    print(f'eligible={len(eligible)} already_indexed={done_already} target={len(target)} probe={bool(args.probe)}', flush=True)
    collection = args.collection + ('_probe' if args.probe else '')
    store = QdrantChunkStore.from_url(args.qdrant_url, collection=collection, dim=768, int8_quantization=True)
    embedder = PailEmbedder()
    verify_embedder_space(embedder, expected_model='qwen3-embedding-8b-q4_k_m', expected_dim=768)
    print('space probe OK (pail native -> 768)', flush=True)
    manifest = None if args.probe else Manifest(args.manifest)
    ledger = CostLedger()
    indexed, failed = [], []
    total_chunks = 0
    t_all = time.time()
    for i, row in enumerate(target, start=1):
        doc_id = row['doc_id']
        try:
            kind = kind_of(row)
            nodes = chunk_document(row['local_path'], row, kind)
            if not nodes:
                raise ValueError('no_chunks_extracted')
            t0 = time.time()
            n = store.upsert_nodes(nodes, embedder)
            secs = time.time() - t0
            ledger.add(kind='embed_docs', source='pail-local', chunks=n, tokens=None,
                       list_cost_usd=0.0, basis='local PAIL, no charge', seconds=secs)
            total_chunks += n
            pages = max(int(nd.metadata.get('page_number') or 1) for nd in nodes)
            if manifest is not None:
                manifest.append_raw_meta(doc_id, {'f104': {
                    'disposition': 'indexed', 'chunks': n, 'pages': pages,
                    'embedder': DOC_EMBEDDER, 'kind': kind,
                    'recorded_at': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()),
                }})
                manifest.mark_status(doc_id, IngestStatus.INDEXED, chunk_count=n, page_count=pages)
                manifest.record_classification(
                    doc_id, decision='KEEP', category='f104_chunk_embed', materiality=None,
                    reason=f'chunks={n} pages={pages} kind={kind}', confidence=None,
                    model=DOC_EMBEDDER, input_sha256=row.get('sha256') or '',
                    evidence_fields=f'chunks={n},pages={pages},kind={kind}')
            indexed.append(doc_id)
            print(f'[{i}/{len(target)}] indexed {doc_id} chunks={n} pages={pages} {secs:.1f}s', flush=True)
        except Exception as error:
            failed.append({'doc_id': doc_id, 'error': f'{type(error).__name__}: {error}'[:200]})
            if manifest is not None:
                manifest.append_raw_meta(doc_id, {'f104': {
                    'disposition': 'failed', 'error': failed[-1]['error'],
                    'embedder': DOC_EMBEDDER,
                    'recorded_at': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()),
                }})
            print(f'[{i}/{len(target)}] FAILED {doc_id}: {failed[-1]["error"]}', flush=True)
    elapsed = time.time() - t_all
    result = {
        'collection': collection, 'eligible': len(eligible), 'already_indexed': done_already,
        'target': len(target), 'indexed': indexed, 'failed': failed,
        'total_chunks': total_chunks, 'seconds': round(elapsed, 1),
        'qdrant_points': store.count(collection),
        'ledger': ledger.to_dict(),
    }
    with open(args.ledger_out, 'w') as fh:
        json.dump(result, fh, indent=1, ensure_ascii=False)
    print(f'DONE indexed={len(indexed)} failed={len(failed)} chunks={total_chunks} '
          f'points={result["qdrant_points"]} {elapsed:.0f}s ledger={args.ledger_out}', flush=True)
    return result


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--manifest', default='data/index/manifest.sqlite3')
    ap.add_argument('--start', default='2026-12-21')
    ap.add_argument('--end', default='2026-12-29')
    ap.add_argument('--collection', default='f104_chunks_768')
    ap.add_argument('--qdrant-url', default=os.environ.get('QDRANT_URL') or 'http://127.0.0.1:6333')
    ap.add_argument('--probe', type=int, default=0, help='first N docs, probe collection, no manifest writes')
    ap.add_argument('--limit', type=int, default=0)
    ap.add_argument('--ledger-out', default='eval/f10.4-cost-ledger.json')
    args = ap.parse_args()
    run(args)


if __name__ == '__main__':
    main()
