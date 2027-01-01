"""F10.4 offline tests: PAIL trunc768+L2, OpenCode dimensions, selection, chunking, ledger, INT8 config."""
import json, math, urllib.error
from pathlib import Path

import pymupdf
import pytest

from nse_rag.chunk_embed import (CostLedger, chunk_html, chunk_pdf,
                                 select_keep, usage_list_cost, usage_tokens)
from nse_rag.embeddings import EmbeddingError, PailEmbedder, RemoteEmbedder
from nse_rag.qdrant_store import QdrantChunkStore
from nse_rag.embeddings import DeterministicEmbedder
from llama_index.core.schema import TextNode


def _vec(n, seed=0):
    return [float(((i + seed) % 7) - 3) for i in range(n)]


class StubClassifier:
    def __init__(self, dim=4096):
        self.dim = dim
        self.calls = []

    def call_tool(self, name, arguments):
        assert name == 'embed_texts'
        self.calls.append(arguments)
        return json.dumps({'vectors': [_vec(self.dim, i) for i in range(len(arguments['texts']))]})


def test_pail_embedder_truncates_and_normalizes():
    emb = PailEmbedder(classifier=StubClassifier())
    vecs = emb.embed(['hello world', 'second text'])
    assert len(vecs) == 2
    assert all(len(v) == 768 for v in vecs)
    assert all(abs(math.sqrt(sum(x * x for x in v)) - 1.0) < 1e-9 for v in vecs)


def test_pail_embedder_wrong_native_dim_fails_closed():
    emb = PailEmbedder(classifier=StubClassifier(dim=1536))
    with pytest.raises(EmbeddingError):
        emb.embed(['hello'])


def test_remote_embedder_sends_dimensions_and_captures_usage(monkeypatch):
    import nse_rag.embeddings as emb_mod
    seen = {}

    class Resp:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self):
            return json.dumps({
                'data': [{'index': 0, 'embedding': [0.01] * 768}],
                'usage': {'prompt_tokens': 5, 'total_tokens': 5,
                          'opencode': {'list_cost': 5e-8, 'tokens': {'input': 5}}},
            }).encode()

    def fake_urlopen(req, timeout=None):
        seen['body'] = json.loads(req.data.decode())
        return Resp()

    monkeypatch.setattr(emb_mod.urllib.request, 'urlopen', fake_urlopen)
    emb = RemoteEmbedder(base_url='https://opencode.ai/inference/go/openai/v1', api_key='x',
                         model='qwen3-embedding-8b', dim=768, dimensions=768)
    vecs = emb.embed(['hello world'])
    assert seen['body']['dimensions'] == 768
    assert seen['body']['model'] == 'qwen3-embedding-8b'
    assert len(vecs[0]) == 768
    assert usage_tokens(emb.last_usage) == 5
    assert usage_list_cost(emb.last_usage) == pytest.approx(5e-8)


def test_remote_embedder_403_falls_back_to_curl(monkeypatch):
    import nse_rag.embeddings as emb_mod

    def raising(req, timeout=None):
        raise urllib.error.HTTPError(req.full_url, 403, 'Forbidden', {}, None)

    monkeypatch.setattr(emb_mod.urllib.request, 'urlopen', raising)
    monkeypatch.setattr(RemoteEmbedder, '_embed_via_curl',
                        lambda self, body, headers: {'data': [{'index': 0, 'embedding': [0.02] * 768}], 'usage': {}})
    emb = RemoteEmbedder(base_url='https://example.invalid/v1', api_key='x', dim=768, dimensions=768)
    assert len(emb.embed(['hello'])[0]) == 768


def _row(doc_id, filed, disposition='content_keep', f104=None):
    raw = {'f103': {'disposition': disposition}}
    if f104:
        raw['f104'] = f104
    return {'doc_id': doc_id, 'filing_date': filed, 'raw_meta_json': json.dumps(raw)}


def test_select_keep_window_and_skip_done():
    rows = [
        _row('a', '2026-12-25'),
        _row('b', '2026-12-20'),
        _row('c', '2026-12-29', disposition='content_drop'),
        _row('d', '2026-12-29', f104={'disposition': 'indexed'}),
        _row('e', '2026-12-21', f104={'disposition': 'failed'}),
    ]
    got = [r['doc_id'] for r in select_keep(rows, '2026-12-21', '2026-12-29')]
    assert got == ['a', 'e']


def test_cost_ledger_totals():
    led = CostLedger()
    led.add(kind='embed_docs', source='pail-local', chunks=10, tokens=None, list_cost_usd=0.0, basis='local')
    led.add(kind='embed_queries', source='opencode', chunks=2, tokens=100, list_cost_usd=1e-6, basis='list')
    t = led.totals()
    assert t['chunks'] == 12 and t['tokens'] == 100
    assert t['total_list_cost_usd'] == pytest.approx(1e-6)
    assert t['avg_cost_per_chunk_usd'] == pytest.approx(1e-6 / 12)


def test_chunk_html_single_page(tmp_path):
    p = tmp_path / 'x.html'
    p.write_text('<html><script>evil()</script><body><p>' + 'profit rose nicely today. ' * 40 + '</p></body></html>')
    nodes = chunk_html(p, {'doc_id': 'd1', 'tier': 'tier2', 'doc_type': 'credit_rating'})
    assert nodes and all(n.metadata['page_number'] == 1 for n in nodes)
    assert all('evil' not in n.text for n in nodes)


def test_chunk_pdf_real_pages(tmp_path):
    p = tmp_path / 'x.pdf'
    doc = pymupdf.open()
    doc.new_page().insert_text((72, 72), 'Page one content about quarterly profit growth. ' * 3)
    doc.new_page().insert_text((72, 72), 'Page two content about debt repayment plans. ' * 3)
    doc.save(str(p))
    doc.close()
    nodes = chunk_pdf(p, {'doc_id': 'd2', 'tier': None, 'doc_type': 'reg30_event'})
    pages = {n.metadata['page_number'] for n in nodes}
    assert pages == {1, 2}
    assert nodes[0].metadata['tier'] == 'tier1'


def test_uint8_collection_roundtrip():
    from qdrant_client import models

    store = QdrantChunkStore.in_memory(collection='f104test', dim=64)
    store.ensure_collection()
    info = store.client.get_collection('f104test')
    dense = info.config.params.vectors['dense']
    assert dense.datatype == models.Datatype.UINT8
    assert dense.quantization_config is None
    node = TextNode(text='hello world profit', metadata={'doc_id': 'd1', 'page_number': 1, 'tier': 'tier1'})
    assert store.upsert_nodes([node], DeterministicEmbedder(dim=64)) == 1
    assert store.count() == 1



def test_remote_embedder_default_dim_768_and_env_dimensions(monkeypatch):
    monkeypatch.delenv('EMBEDDING_DIMENSIONS', raising=False)
    assert RemoteEmbedder(api_key='x').dim == 768
    monkeypatch.setenv('EMBEDDING_DIMENSIONS', '768')
    emb = RemoteEmbedder(api_key='x')
    assert emb.dim == 768
    assert emb.dimensions == 768
    emb2 = RemoteEmbedder(api_key='x', dim=1536, dimensions=1536)
    assert emb2.dim == 1536  # explicit args win
    assert emb2.dimensions == 1536
