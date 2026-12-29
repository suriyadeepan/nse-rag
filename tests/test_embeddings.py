import json
import urllib.error
from types import SimpleNamespace

import nse_rag.embeddings as emb_mod
from nse_rag.embeddings import RemoteEmbedder


def test_curl_fallback_when_urllib_blocked(monkeypatch):
    def raising_urlopen(req, timeout=None):
        raise urllib.error.URLError("no route")

    monkeypatch.setattr(emb_mod.urllib.request, "urlopen", raising_urlopen)
    monkeypatch.setattr(emb_mod.shutil, "which", lambda name: "/usr/bin/curl")

    payload = json.dumps({"data": [{"index": 0, "embedding": [0.1] * 1536}]}) + "\n200"
    monkeypatch.setattr(
        emb_mod.subprocess, "run",
        lambda args, **kw: SimpleNamespace(returncode=0, stdout=payload, stderr=""),
    )
    vecs = RemoteEmbedder(base_url="http://192.168.1.39:8889/v1", api_key="x", dim=1536).embed(["hello world"])  # explicit old dim: isolates curl-fallback behaviour
    assert len(vecs) == 1 and len(vecs[0]) == 1536


def test_embed_sends_non_urllib_user_agent(monkeypatch):
    seen = {}

    class FakeResponse:
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def read(self):
            return json.dumps({"data": [{"index": 0, "embedding": [0.1] * 768}], "usage": {}}).encode()

    def fake_urlopen(req, timeout=None):
        seen["ua"] = req.get_header("User-agent")
        return FakeResponse()

    monkeypatch.setattr(emb_mod.urllib.request, "urlopen", fake_urlopen)
    vecs = RemoteEmbedder(base_url="https://example.com/v1", api_key="x", dim=768).embed(["hi"])
    assert len(vecs[0]) == 768
    assert seen["ua"] and "Python-urllib" not in seen["ua"]
