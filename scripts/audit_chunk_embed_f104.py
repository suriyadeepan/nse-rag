"""F10.4 audit: manifest f104 states vs Qdrant points; preservation vs backup."""
import collections, json, sqlite3, sys
sys.path.insert(0, 'src')

from nse_rag.qdrant_store import QdrantChunkStore


def load(path):
    con = sqlite3.connect(f'file:{path}?mode=ro', uri=True)
    con.row_factory = sqlite3.Row
    rows = [dict(r) for r in con.execute(
        "SELECT doc_id,status,filter_reason,chunk_count,tier,doc_type,source_system,raw_meta_json FROM documents")]
    con.close()
    return {r['doc_id']: r for r in rows}


def f104(row):
    try:
        return (json.loads(row.get('raw_meta_json') or '{}').get('f104') or {})
    except Exception:
        return {}


def main():
    live = load('data/index/manifest.sqlite3')
    bak = load('data/index/manifest.sqlite3.bak-f104-pre-chunkembed')
    indexed = {d: r for d, r in live.items() if f104(r).get('disposition') == 'indexed'}
    failed = {d: r for d, r in live.items() if f104(r).get('disposition') == 'failed'}
    chunks_sum = sum(int(f104(r).get('chunks') or 0) for r in indexed.values())
    store = QdrantChunkStore.from_url('http://127.0.0.1:6333', collection='f104_chunks_768', dim=768, int8_quantization=True)
    points = store.count()
    by_cat = collections.Counter()
    for r in indexed.values():
        by_cat[(r['tier'] or 'tier1', r['doc_type'], r['source_system'])] += 1
    f001_live = sum(1 for r in live.values() if r['status'] == 'indexed' and not f104(r))
    f001_bak = sum(1 for r in bak.values() if r['status'] == 'indexed' and not f104(r))
    status_diffs = [d for d in live if d in bak and d not in indexed
                    and (live[d]['status'] != bak[d]['status'] or live[d]['filter_reason'] != bak[d]['filter_reason'])]
    circ_in_new = sum(1 for d in indexed if (live[d].get('doc_type') == 'exchange_circular'))
    out = {
        'indexed_docs': len(indexed), 'failed_docs': len(failed),
        'failed_ids': sorted(failed),
        'manifest_chunks_sum': chunks_sum, 'qdrant_points': points,
        'points_match_manifest': points == chunks_sum,
        'by_category': {str(k): v for k, v in sorted(by_cat.items())},
        'f001_indexed_live_excl_f104': f001_live, 'f001_indexed_backup': f001_bak,
        'status_filterreason_diffs_outside_f104': status_diffs,
        'circular_docs_in_new_collection': circ_in_new,
    }
    json.dump(out, open('eval/f10.4-chunkembed-audit.json', 'w'), indent=1, ensure_ascii=False)
    lines = ['# F10.4 Chunk+Embed Audit', '',
             f"- Indexed docs: {len(indexed)} (failed: {len(failed)})",
             f"- Manifest chunk sum: {chunks_sum} | Qdrant points: {points} | match: {points == chunks_sum}",
             f"- F001 indexed (excl. F10.4): live={f001_live} backup={f001_bak}",
             f"- Status/filter_reason diffs outside F10.4 rows: {len(status_diffs)}",
             f"- Circular docs in new collection: {circ_in_new}", '', '## By category']
    lines += [f"- {k}: {v}" for k, v in out['by_category'].items()]
    if failed:
        lines += ['', '## Failed'] + [f"- {d}" for d in sorted(failed)]
    open('eval/f10.4-chunkembed-audit.md', 'w').write('\n'.join(lines).rstrip() + '\n')
    print(json.dumps(out, indent=1)[:900])


if __name__ == '__main__':
    main()
