"""F10.7 shared helpers: corpus loading, sha mapping, uint8 quantization, metrics."""
from __future__ import annotations

import hashlib
import json
import math
from dataclasses import dataclass
from pathlib import Path

import numpy as np

DELIMITER = "<<<CHUNK-DELIMITER-9f3a7c>>>"
EVAL_PATH = Path("eval/nse-rag-EVAL100B.json")
CORPUS_DIR = Path("data/chunk_samples")


def sha16(text: str) -> str:
    return hashlib.sha256(text.strip().encode("utf-8")).hexdigest()[:16]


@dataclass(frozen=True)
class ChunkInstance:
    source_file: str
    chunk_index: int
    sha16: str
    text: str

    @property
    def point_id_key(self) -> str:
        return f"{self.source_file}#{self.chunk_index}"


def load_corpus(corpus_dir: Path = CORPUS_DIR) -> list[ChunkInstance]:
    out: list[ChunkInstance] = []
    for path in sorted(corpus_dir.glob("chunks_sample_*.txt")):
        parts = path.read_text(encoding="utf-8").split(DELIMITER)
        for i, part in enumerate(parts):
            text = part.strip()
            if text:
                out.append(ChunkInstance(path.name, i, sha16(text), text))
    return out


def load_eval(eval_path: Path = EVAL_PATH) -> dict:
    return json.loads(Path(eval_path).read_text(encoding="utf-8"))


def verify_ground_truth(corpus: list[ChunkInstance], eval_data: dict) -> dict:
    by_file_index = {(c.source_file, c.chunk_index): c for c in corpus}
    total = resolved = 0
    unresolved = []
    for q in eval_data["evaluation_set"]:
        for gt in q.get("ground_truth_chunks", []):
            total += 1
            inst = by_file_index.get((gt["source_file"], int(gt["chunk_index"])))
            if inst is not None and inst.sha16 == gt["chunk_sha256"]:
                resolved += 1
            else:
                unresolved.append({"id": q["id"], "source_file": gt["source_file"], "chunk_index": gt["chunk_index"]})
    return {"total": total, "resolved": resolved, "unresolved": unresolved}


class Uint8Quantizer:
    """Global affine map fitted on corpus components: clip(round(v/scale*127.5+127.5))."""

    def __init__(self, scale: float):
        if scale <= 0:
            raise ValueError("scale must be positive")
        self.scale = float(scale)

    @classmethod
    def fit(cls, vectors: np.ndarray, quantile: float = 0.999) -> "Uint8Quantizer":
        flat = np.abs(np.asarray(vectors, dtype=np.float64).ravel())
        scale = float(np.quantile(flat, quantile))
        return cls(scale)

    def quantize(self, vector) -> list[int]:
        v = np.asarray(vector, dtype=np.float64)
        q = np.clip(np.rint(v / self.scale * 127.5 + 127.5), 0, 255)
        return q.astype(np.uint8).tolist()

    def quantize_query(self, vector) -> list[int]:
        return self.quantize(vector)


def recall_at_k(ranked_shas: list[str], gold: set[str], k: int) -> float:
    if not gold:
        return 0.0
    return len(set(ranked_shas[:k]) & gold) / len(gold)


def reciprocal_rank(ranked_shas: list[str], gold: set[str], k: int = 10) -> float:
    for rank, sha in enumerate(ranked_shas[:k], start=1):
        if sha in gold:
            return 1.0 / rank
    return 0.0


def ndcg_at_k(ranked_shas: list[str], gold: set[str], k: int = 10) -> float:
    dcg = sum(1.0 / math.log2(rank + 1) for rank, sha in enumerate(ranked_shas[:k], start=1) if sha in gold)
    ideal = sum(1.0 / math.log2(rank + 1) for rank in range(1, min(len(gold), k) + 1))
    return dcg / ideal if ideal else 0.0
