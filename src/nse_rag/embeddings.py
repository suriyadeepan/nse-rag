"""Embedding providers for the Qdrant path (F09.2 A001).

RemoteEmbedder talks to the operator's OpenAI-compatible embedding server
(local .env config only: EMBEDDING_BASE_URL / EMBEDDING_MODEL /
EMBEDDING_API_KEY). Keys are never logged or printed. DeterministicEmbedder
is an offline fake for tests (bag-of-words hashing, no network/credentials).
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import shutil
import time
import subprocess
import urllib.error
import urllib.request
from collections import Counter
from typing import Protocol

EMBEDDING_DIM = 768  # F10.5: permanent default (was 1536/F001 era)
_TOKEN_RE = re.compile(r"\w+", re.UNICODE)


class Embedder(Protocol):
    dim: int

    def embed(self, texts: list[str]) -> list[list[float]]: ...


class EmbeddingError(RuntimeError):
    """Carries endpoint/status only, never the API key or payload content."""


class RemoteEmbedder:
    """Batched client for an OpenAI-compatible /embeddings endpoint."""

    def __init__(
        self,
        base_url: str | None = None,
        *,
        api_key: str | None = None,
        model: str | None = None,
        dim: int = EMBEDDING_DIM,
        dimensions: int | None = None,
        timeout: float = 30.0,
        batch_size: int = 32,  # measured best throughput on LAN server (batch32 ~13/s on 4B; timeout is 30s)
    ) -> None:
        # F10.5: dim default is now permanently 768 (EMBEDDING_DIM).
        # OpenCode needs server-side dimensions=768; set it via
        # EMBEDDING_DIMENSIONS=768 in the deployment environment.
        if dimensions is None and os.environ.get("EMBEDDING_DIMENSIONS"):
            dimensions = int(os.environ["EMBEDDING_DIMENSIONS"])
        self.base_url = (base_url or os.environ.get("EMBEDDING_BASE_URL") or "http://192.168.1.39:8889/v1").rstrip("/")
        self.api_key = api_key if api_key is not None else os.environ.get("EMBEDDING_API_KEY", "")
        self.model = model or os.environ.get("EMBEDDING_MODEL") or "default"
        self.dim = dim
        self.dimensions = dimensions
        self.last_usage: dict = {}
        self.timeout = timeout
        self.batch_size = max(1, batch_size)

    def embed(self, texts: list[str]) -> list[list[float]]:
        results: list[list[float]] = []
        for start in range(0, len(texts), self.batch_size):
            batch = texts[start:start + self.batch_size]
            last_error: Exception | None = None
            for attempt in range(3):
                try:
                    results.extend(self._embed_batch(batch))
                    break
                except EmbeddingError as error:
                    last_error = error
                    if attempt < 2:
                        time.sleep(5 * (attempt + 1))
            else:
                raise last_error  # type: ignore[misc]
        return results


    def _embed_via_curl(self, body: bytes, headers: dict[str, str]) -> dict | None:
        curl = shutil.which("curl")
        if not curl:
            return None
        args = [curl, "-sS", "-m", str(self.timeout), "-w", "\n%{http_code}"]
        for name, value in headers.items():
            args += ["-H", f"{name}: {value}"]
        args += ["-d", body.decode("utf-8"), self.base_url + "/embeddings"]
        try:
            result = subprocess.run(args, capture_output=True, text=True, timeout=self.timeout + 5)
        except (OSError, subprocess.SubprocessError):
            return None
        if result.returncode != 0 or "\n" not in result.stdout:
            return None
        payload, _, code = result.stdout.rpartition("\n")
        if code.strip() != "200":
            raise EmbeddingError(f"embedding endpoint HTTP {code.strip()} at {self.base_url}")
        try:
            return json.loads(payload)
        except json.JSONDecodeError:
            return None

    def _embed_batch(self, texts: list[str]) -> list[list[float]]:
        payload: dict = {"model": self.model, "input": texts, "encoding_format": "float"}
        if self.dimensions is not None:
            payload["dimensions"] = self.dimensions
        body = json.dumps(payload).encode("utf-8")
        # Cloudflare in front of OpenCode Go rejects urllib's default UA (403/1010,
        # F10.5 EC2 test); any normal UA passes. The slim AWS image has no curl,
        # so the urllib path must work on its own now.
        headers = {"Content-Type": "application/json", "User-Agent": "curl/8.7.1"}
        if self.api_key:
            headers["Authorization"] = "Bearer " + self.api_key
        request = urllib.request.Request(self.base_url + "/embeddings", data=body, headers=headers, method="POST")
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                data = json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as error:
            # Some hosts (e.g. OpenCode Go behind Cloudflare) 403 urllib's UA
            # but answer curl; fall back before failing (F10.4).
            data = self._embed_via_curl(body, headers)
            if data is None:
                raise EmbeddingError(f"embedding endpoint HTTP {error.code} at {self.base_url}") from None
        except (urllib.error.URLError, TimeoutError, OSError) as error:
            # macOS Local Network permission is per-process: python processes
            # can get Errno 65 (no route) to LAN hosts while curl succeeds.
            # Fall back to curl when available (Linux/EC2 uses urllib path).
            data = self._embed_via_curl(body, headers)
            if data is None:
                raise EmbeddingError(f"embedding endpoint unreachable at {self.base_url}: {type(error).__name__}") from None
        self.last_usage = data.get("usage") or {}
        try:
            items = sorted(data["data"], key=lambda item: item["index"])
            vectors = [list(map(float, item["embedding"])) for item in items]
        except (KeyError, TypeError, ValueError) as error:
            raise EmbeddingError("malformed embedding response") from None
        if len(vectors) != len(texts) or any(len(v) != self.dim for v in vectors):
            raise EmbeddingError(
                f"embedding dimension mismatch: expected {self.dim}, got {[len(v) for v in vectors]}"
            )
        return vectors


def truncate_l2(vector, dim: int):
    """First-`dim` slice, L2-normalized (F10.4 A001/A006). Short vectors pass
    through unchanged except normalization; callers validate native length."""
    cut = [float(x) for x in vector[:dim]]
    norm = math.sqrt(sum(x * x for x in cut))
    return [x / norm for x in cut] if norm else cut


class PailEmbedder:
    """PAIL MCP ``embed_texts`` embedder (F10.4 A001 revised).

    Local model ``qwen3-embedding-8b-q4_k_m`` returns native 4096-dim vectors;
    production dim is 768 via truncate+L2 (experiment E1: cosine vs OpenCode
    full-precision native = 0.987, vs OpenCode trunc768+L2 = 0.987 — close but
    NOT the same space; pair with OpenCode queries only, per E3)."""

    def __init__(
        self,
        *,
        model: str = "qwen3-embedding-8b-q4_k_m",
        dim: int = 768,
        native_dim: int = 4096,
        batch_size: int = 8,
        classifier=None,
    ) -> None:
        self.model = model
        self.dim = dim
        self.native_dim = native_dim
        self.batch_size = max(1, batch_size)
        self._classifier = classifier
        self.last_usage: dict = {}

    def _client(self):
        if self._classifier is None:
            from nse_rag.reg30_classifier import PailReg30Classifier

            self._classifier = PailReg30Classifier(timeout=900)
        return self._classifier

    def embed(self, texts: list[str]) -> list[list[float]]:
        client = self._client()
        out: list[list[float]] = []
        for start in range(0, len(texts), self.batch_size):
            batch = texts[start:start + self.batch_size]
            try:
                raw = client.call_tool("embed_texts", {"texts": batch, "model": self.model})
                parsed = json.loads(raw)
            except Exception as error:
                raise EmbeddingError(f"pail embed_texts failed: {type(error).__name__}") from None
            vecs = parsed.get("vectors") or parsed.get("embeddings") or parsed.get("data")
            if vecs and isinstance(vecs[0], dict):
                vecs = [v.get("embedding") for v in vecs]
            if not vecs or len(vecs) != len(batch):
                raise EmbeddingError("malformed pail embed_texts response")
            for vec in vecs:
                if vec is None or len(vec) != self.native_dim:
                    got = len(vec) if vec else 0
                    raise EmbeddingError(
                        f"pail native dim mismatch: expected {self.native_dim}, got {got}"
                    )
                out.append(truncate_l2(vec, self.dim))
        return out


class DeterministicEmbedder:
    """Offline hashing embedder for tests: same tokens -> similar vectors."""

    def __init__(self, dim: int = EMBEDDING_DIM) -> None:
        self.dim = dim

    def embed(self, texts: list[str]) -> list[list[float]]:
        vectors = []
        for text in texts:
            vec = [0.0] * self.dim
            for token, count in Counter(_TOKEN_RE.findall(text.lower())).items():
                digest = hashlib.sha256(token.encode("utf-8")).digest()
                idx = int.from_bytes(digest[:4], "big") % self.dim
                sign = 1.0 if digest[4] % 2 == 0 else -1.0
                vec[idx] += sign * (1.0 + math.log(count))
            norm = math.sqrt(sum(v * v for v in vec)) or 1.0
            vectors.append([v / norm for v in vec])
        return vectors


def verify_embedder_space(embedder, *, expected_model: str | None = None, expected_dim: int = EMBEDDING_DIM) -> None:
    """Fail closed before writing points if the embedder is not the expected
    model space (F09.3 A006). Model identity is only checkable when the
    embedder exposes one (RemoteEmbedder.model) and an expectation is given;
    dimension is always probed. Never logs keys or vector content."""
    model = getattr(embedder, "model", None)
    if expected_model is not None and model is not None and model != expected_model:
        raise EmbeddingError(f"embedding model mismatch: expected {expected_model!r}, got {model!r}")
    probe_dim = int(getattr(embedder, "dim", expected_dim))
    if probe_dim != expected_dim:
        raise EmbeddingError(f"embedding dimension mismatch: expected {expected_dim}, got {probe_dim}")
    vectors = embedder.embed(["hello world"])
    if len(vectors) != 1 or len(vectors[0]) != expected_dim:
        got = len(vectors[0]) if vectors else 0
        raise EmbeddingError(f"embedding probe dimension mismatch: expected {expected_dim}, got {got}")
