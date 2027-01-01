"""Global affine uint8 quantization for dense vectors (F10.7a).

One byte per component, no FP32 originals kept in Qdrant. The fitted
scale must be identical on the write side (store/migration) and the
read side (search); the store persists it in point payloads.
"""
from __future__ import annotations

from collections.abc import Iterable, Sequence

import numpy as np

# F10.7 reference scale for the 768-dim qwen3 embedding space; only a
# fallback for search on a collection with no stored scale (see store).
REFERENCE_SCALE = 0.13926655299961638
SCALE_PAYLOAD_KEY = "uint8_scale"


class Uint8Quantizer:
    """clip(round(v/scale*127.5+127.5), 0, 255) — fitted at quantile 0.999."""

    def __init__(self, scale: float):
        if scale <= 0:
            raise ValueError("scale must be positive")
        self.scale = float(scale)

    @classmethod
    def fit(cls, vectors: Iterable[Sequence[float]], quantile: float = 0.999) -> "Uint8Quantizer":
        parts = [np.abs(np.asarray(v, dtype=np.float64).ravel()) for v in vectors]
        flat = np.concatenate(parts) if parts else np.array([])
        if flat.size == 0:
            raise ValueError("cannot fit uint8 scale on zero vectors")
        return cls(float(np.quantile(flat, quantile)))

    def quantize(self, vector: Sequence[float]) -> list[int]:
        v = np.asarray(vector, dtype=np.float64)
        q = np.clip(np.rint(v / self.scale * 127.5 + 127.5), 0, 255)
        return q.astype(np.uint8).tolist()

    def quantize_query(self, vector: Sequence[float]) -> list[int]:
        return self.quantize(vector)
