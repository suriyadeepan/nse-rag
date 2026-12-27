"""F09.4 T007 fixture test: metrics + evaluate() with a stub classifier."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from evaluate_reg30_classifier import compute_metrics, evaluate

from nse_rag.reg30_classifier import Reg30Output, StubClassifier


def _row(doc_id, label, title):
    return {
        "doc_id": doc_id,
        "label": label,
        "title": title,
        "category": "category text",
        "symbol": "ABC",
        "company_name": "Co",
        "filing_date": "2026-12-24",
        "description": title,
        "announcement_text": "category text",
        "voice_summary": "detail text",
    }


def test_metrics_and_stub_evaluate():
    rows = [
        _row("1", "KEEP", "Order win"),
        _row("2", "DROP", "Trading Window"),
        _row("3", "KEEP", "Unknown thing"),
    ]
    table = {
        "Order win": ("KEEP", "material_order_win"),
        "Trading Window": ("DROP", "trading_window"),
        "Unknown thing": ("DROP", "other"),
    }  # deliberate false negative
    stub = StubClassifier(
        lambda i: Reg30Output(
            decision=table[i.title][0],
            category=table[i.title][1],
            materiality="HIGH",
            reason="stub",
            confidence=0.9,
        )
    )
    outcome = evaluate(rows, stub)
    m = outcome["metrics"]
    assert m["keep_precision"] == 1.0
    assert m["keep_recall"] == 0.5
    assert m["keep_dropped_rate"] == 0.5  # the dangerous FN is surfaced, not hidden
    assert m["drop_accuracy"] == 1.0
    assert "agent" in m["label_caveat"].lower()
    direct = compute_metrics(outcome["results"])
    assert direct["confusion"]["KEEP->KEEP"] == 1


def test_evaluate_streams_partial_results(tmp_path):
    """Regression (2026-12-28 granite bug): per-row results hit disk during
    the run, so a killed eval still leaves a scoreable partial file."""
    import json as _json

    rows = [_row("1", "KEEP", "Order win"), _row("2", "DROP", "Trading Window")]
    stub = StubClassifier(
        lambda i: Reg30Output(
            decision="KEEP", category="other", materiality="HIGH",
            reason="stub", confidence=0.9,
        )
    )
    out = tmp_path / "partial.jsonl"
    evaluate(rows, stub, results_path=out)
    lines = [_json.loads(l) for l in out.read_text(encoding="utf-8").splitlines()]
    assert len(lines) == 2
    assert lines[0]["predicted"] == "KEEP" and lines[0]["model"] == "stub"
    assert compute_metrics(lines)["keep_recall"] == 1.0
