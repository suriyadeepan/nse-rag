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
