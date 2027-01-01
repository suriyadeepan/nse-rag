import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import numpy as np
import pytest

from scripts.f107_eval_common import (
    Uint8Quantizer, load_corpus, load_eval, ndcg_at_k, recall_at_k, reciprocal_rank, sha16, verify_ground_truth,
)


def test_sha16_matches_eval_convention():
    assert sha16("  hello world  ") == sha16("hello world")
    assert len(sha16("x")) == 16


def test_corpus_and_ground_truth_resolve():
    corpus = load_corpus()
    assert len(corpus) == 38937
    result = verify_ground_truth(corpus, load_eval())
    assert result["total"] == 116
    assert result["resolved"] == 116
    assert result["unresolved"] == []


def test_quantizer_bounds_and_determinism():
    rng = np.random.default_rng(7)
    vecs = rng.normal(0, 0.05, size=(50, 768))
    q = Uint8Quantizer.fit(vecs)
    out = q.quantize(vecs[0])
    assert len(out) == 768
    assert all(0 <= x <= 255 for x in out)
    assert out == q.quantize(vecs[0])
    assert q.quantize([10.0] * 4) == [255] * 4
    assert q.quantize([-10.0] * 4) == [0] * 4
    with pytest.raises(ValueError):
        Uint8Quantizer(0)


def test_metrics_hand_checked():
    ranked = ["a", "b", "c", "d"]
    gold = {"b", "d"}
    assert recall_at_k(ranked, gold, 1) == 0.0
    assert recall_at_k(ranked, gold, 4) == 1.0
    assert reciprocal_rank(ranked, gold) == 0.5
    assert 0.0 < ndcg_at_k(ranked, gold, 4) < 1.0
    assert ndcg_at_k(["b", "d", "a"], gold, 3) == 1.0
