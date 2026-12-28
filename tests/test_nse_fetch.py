"""F09.5 offline tests: weekly windowing, checkpoint resume, DD-MM-YYYY params."""

from __future__ import annotations

import json
import sys
from datetime import date
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import fetch_nse_filings as nse_mod

from nse_rag.manifest import Manifest
from nse_rag.triage import TriageConfig

CONFIG = TriageConfig.from_file(Path(__file__).resolve().parents[1] / "config" / "tier1_filters.json")


def test_daterange_chunks_weekly():
    windows = list(nse_mod.daterange_chunks(date(2026, 12, 1), date(2026, 12, 28), chunk_days=7))
    assert windows == [
        (date(2026, 12, 1), date(2026, 12, 7)),
        (date(2026, 12, 8), date(2026, 12, 14)),
        (date(2026, 12, 15), date(2026, 12, 21)),
        (date(2026, 12, 22), date(2026, 12, 28)),
    ]


def test_daterange_chunks_rejects_zero():
    with pytest.raises(ValueError):
        list(nse_mod.daterange_chunks(date(2026, 1, 1), date(2026, 1, 7), chunk_days=0))


def test_build_windows_desc_reverses():
    windows = nse_mod.build_windows(date(2026, 12, 1), date(2026, 12, 28), chunk_days=7, order="desc")
    assert windows[0] == (date(2026, 12, 22), date(2026, 12, 28))
    assert windows[-1] == (date(2026, 12, 1), date(2026, 12, 7))


class FakeResponse:
    status_code = 200

    def __init__(self, payload):
        self._payload = payload

    def json(self):
        return self._payload

    def raise_for_status(self):
        return None


class FakeClient:
    """Returns one announcement per window; fails windows in fail_from set."""

    def __init__(self, fail_from=(), fail_windows=()):
        self.calls = []
        self.fail_from = set(fail_from)
        self.fail_windows = set(fail_windows)

    def get(self, url, params=None):
        self.calls.append((url, dict(params or {})))
        from_date = (params or {}).get("from_date")
        if from_date in self.fail_from or (from_date, (params or {}).get("to_date")) in self.fail_windows:
            raise ConnectionError("simulated outage")
        return FakeResponse([{
            "seq_id": f"seq-{from_date}",
            "symbol": "RELIANCE",
            "desc": "Outcome of board meeting",
            "attchmntText": "Outcome of Board Meeting",
            "attchmntFile": "https://nsearchives.nseindia.com/x.pdf",
            "an_dt": "05-12-2026",
            "isin": "INE002A01018",
        }])


def _run(tmp_path, client, **overrides):
    checkpoint = tmp_path / "windows.jsonl"
    kwargs = {"chunk_days": 7, "order": "desc", "checkpoint": checkpoint, "pace_seconds": 0.0, "sleep": lambda *_: None}
    kwargs.update(overrides)
    with Manifest(tmp_path / "manifest.sqlite3") as manifest:
        totals = nse_mod.run_harvest(client, manifest, CONFIG, date(2026, 12, 1), date(2026, 12, 21), **kwargs)
    return totals, checkpoint


def test_harvest_uses_dd_mm_yyyy_and_checkpoints_each_window(tmp_path):
    client = FakeClient()
    totals, checkpoint = _run(tmp_path, client)
    assert totals["windows_failed"] == []
    assert totals["windows_completed"] == 3
    assert totals["inserted"] == 3
    params = [call[1] for call in client.calls]
    assert params[0]["from_date"] == "15-12-2026"  # desc: newest window first
    assert params[0]["to_date"] == "21-12-2026"
    assert params[0]["index"] == "equities"
    entries = [json.loads(line) for line in checkpoint.read_text(encoding="utf-8").splitlines()]
    assert [(e["from"], e["to"]) for e in entries] == [
        ("2026-12-15", "2026-12-21"), ("2026-12-08", "2026-12-14"), ("2026-12-01", "2026-12-07")]


def test_harvest_resume_skips_completed_windows(tmp_path):
    totals, _checkpoint = _run(tmp_path, FakeClient())
    assert totals["inserted"] == 3
    client2 = FakeClient()
    totals2, _ = _run(tmp_path, client2)
    assert client2.calls == []
    assert totals2["windows_skipped"] == 3
    assert totals2["inserted"] == 0


def test_failed_window_not_checkpointed_and_run_continues(tmp_path):
    client = FakeClient(fail_windows={("08-12-2026", "14-12-2026")})
    totals, checkpoint = _run(tmp_path, client, min_chunk_days=7)
    assert totals["windows_completed"] == 2
    assert [(f["from"], f["to"]) for f in totals["windows_failed"]] == [("2026-12-08", "2026-12-14")]
    done = nse_mod.load_checkpoint(checkpoint)
    assert ("2026-12-08", "2026-12-14") not in done
    assert len(done) == 2
    # Resume with a healthy client only re-fetches the failed window.
    client2 = FakeClient()
    totals2, _ = _run(tmp_path, client2)
    assert totals2["windows_skipped"] == 2
    assert totals2["windows_completed"] == 1


def test_load_checkpoint_tolerates_blank_and_bad_lines(tmp_path):
    path = tmp_path / "windows.jsonl"
    path.write_text('\n{"from": "2026-12-01", "to": "2026-12-07"}\nnot json\n', encoding="utf-8")
    assert nse_mod.load_checkpoint(path) == {("2026-12-01", "2026-12-07")}


class CapClient(FakeClient):
    """Returns row_cap_warning rows for wide windows, 1 row for narrow ones."""

    def get(self, url, params=None):
        from_date = (params or {}).get("from_date", "")
        to_date = (params or {}).get("to_date", "")
        self.calls.append((url, dict(params or {})))
        wide = from_date != to_date
        n = 2000 if wide else 1
        rows = [{
            "seq_id": f"seq-{from_date}-{i}",
            "symbol": "RELIANCE",
            "desc": f"Outcome of board meeting {i}",
            "attchmntText": "Outcome of Board Meeting",
            "attchmntFile": "https://nsearchives.nseindia.com/x.pdf",
            "an_dt": "05-12-2026",
            "isin": "INE002A01018",
        } for i in range(n)]
        return FakeResponse(rows)


def test_failed_window_bisects_and_checkpoints_subwindows(tmp_path):
    # Only the exact 7-day window fails; its halves succeed on bisection.
    client = FakeClient(fail_windows={("08-12-2026", "14-12-2026")})
    totals, checkpoint = _run(tmp_path, client)
    assert totals["windows_failed"] == []
    done = nse_mod.load_checkpoint(checkpoint)
    assert ("2026-12-08", "2026-12-10") in done
    assert ("2026-12-11", "2026-12-14") in done
    assert ("2026-12-08", "2026-12-14") in done  # parent checkpointed after both halves


def test_window_failing_at_min_size_is_reported_not_checkpointed(tmp_path):
    client = FakeClient(fail_from={"08-12-2026", "12-12-2026"})
    totals, checkpoint = _run(tmp_path, client, min_chunk_days=7)
    assert [(f["from"], f["to"]) for f in totals["windows_failed"]] == [("2026-12-08", "2026-12-14")]
    assert ("2026-12-08", "2026-12-14") not in nse_mod.load_checkpoint(checkpoint)


def test_row_cap_warning_bisects_wide_window(tmp_path):
    client = CapClient()
    totals, checkpoint = _run(tmp_path, client)
    assert totals["windows_failed"] == []
    done = nse_mod.load_checkpoint(checkpoint)
    # 7-day windows hit the 2000-row cap -> bisected instead of upserted whole.
    assert ("2026-12-15", "2026-12-17") in done
    assert ("2026-12-18", "2026-12-21") in done
    assert ("2026-12-15", "2026-12-21") in done


def test_periodic_cookie_refresh(tmp_path):
    refreshes = []
    client = FakeClient()
    totals, _ = _run(tmp_path, client, refresh_cookies=lambda: refreshes.append(1),
                     refresh_every_windows=2, refresh_every_seconds=10**9)
    assert totals["windows_failed"] == []
    assert len(refreshes) >= 1


def test_auth_error_refreshes_cookies_and_retries(tmp_path):
    class AuthClient(FakeClient):
        def __init__(self):
            super().__init__()
            self.auth_hits = 0

        def get(self, url, params=None):
            if (params or {}).get("from_date") == "15-12-2026" and self.auth_hits == 0:
                self.auth_hits += 1

                class Resp:
                    status_code = 403
                    def raise_for_status(self):
                        raise RuntimeError("HTTP 403")
                    def json(self):
                        return []
                return Resp()
            return super().get(url, params=params)

    refreshes = []
    client = AuthClient()
    totals, _ = _run(tmp_path, client, refresh_cookies=lambda: refreshes.append(1),
                     refresh_every_seconds=10**9)
    assert client.auth_hits == 1
    assert len(refreshes) >= 1
    assert totals["windows_failed"] == []
    assert totals["windows_completed"] == 3


def test_jittered_delay_within_10_percent():
    import random as _random
    rng = _random.Random(42)
    for _ in range(200):
        delay = nse_mod.jittered_delay(2.5, rng=rng)
        assert 2.25 <= delay <= 2.75
    assert nse_mod.jittered_delay(0.0, rng=rng) == 0.0


def test_default_pace_is_25_percent_above_2_seconds():
    import inspect
    sig = inspect.signature(nse_mod.fetch_announcements)
    assert sig.parameters["pace_seconds"].default == 2.5
