from nse_rag.uint8_quantizer import Uint8Quantizer


def test_quantize_bounds_and_determinism():
    q = Uint8Quantizer(0.14)
    out = q.quantize([0.0, 0.14, -0.14, 99.0, -99.0])
    assert out == q.quantize([0.0, 0.14, -0.14, 99.0, -99.0])
    assert all(0 <= v <= 255 for v in out)
    assert out[0] == 128 and out[3] == 255 and out[4] == 0


def test_round_trip_within_half_step_in_range():
    q = Uint8Quantizer.fit([[0.05, -0.1, 0.14], [0.02, 0.0, -0.03]])
    for v in (0.05, -0.1, 0.0):
        back = (q.quantize([v])[0] - 127.5) / 127.5 * q.scale
        assert abs(back - v) <= q.scale / 255 + 1e-9


def test_fit_rejects_empty_and_bad_scale():
    import pytest

    with pytest.raises(ValueError):
        Uint8Quantizer.fit([])
    with pytest.raises(ValueError):
        Uint8Quantizer(0)
