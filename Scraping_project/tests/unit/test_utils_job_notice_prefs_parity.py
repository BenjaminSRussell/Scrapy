"""Parity for the optional Rust hour_in_quiet_window and allow_notice (UTILS_RUST_JOB_NOTICE_PREFS).

Goldens: utils_job_notice_prefs/tests/fixtures/cases.txt (scripts/utils_job_notice_prefs_golden.py).
A ValueError is recorded as an error response; the Python body is checked on every case.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from src.utils import job_notice_prefs as jn
from src.utils import rust_job_notice_prefs

GOLDEN = Path(__file__).resolve().parents[2] / "utils_job_notice_prefs" / "tests" / "fixtures" / "cases.txt"
CASES = [line.split("\t", 1) for line in GOLDEN.read_text(encoding="utf-8").splitlines()]
needs_bin = pytest.mark.skipif(rust_job_notice_prefs.binary_path() is None, reason="utils_job_notice_prefs binary not built")


def _canon(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"))


def _respond(fn):
    try:
        return {"ok": True, "value": fn(), "error": None}
    except ValueError as exc:
        return {"ok": False, "value": None, "error": str(exc)}


def _python_response(req):
    a = req["args"]
    if req["op"] == "hour_in_quiet_window":
        q = a["quiet_hours"]
        pair = None if q is None else tuple(q)
        return _canon(_respond(lambda: jn._hour_in_quiet_window_py(a["local_hour"], pair)))
    if req["op"] == "parse_quiet_hours":
        return _canon(_respond(lambda: jn._parse_quiet_hours_py(a["value"])))
    p = a["prefs"]
    prefs = jn.NoticePrefs(
        notify_fail=p["notify_fail"],
        notify_success=p["notify_success"],
        notify_stall=p["notify_stall"],
        quiet_hours=None if p["quiet_hours"] is None else tuple(p["quiet_hours"]),
    )
    return _canon(_respond(lambda: jn._allow_notice_py(a["kind"], prefs, a["local_hour"])))


def test_flag_off_by_default(monkeypatch):
    monkeypatch.delenv("UTILS_RUST_JOB_NOTICE_PREFS", raising=False)
    monkeypatch.setattr(rust_job_notice_prefs, "call", lambda *a, **k: (_ for _ in ()).throw(AssertionError("no Rust")))
    assert jn.hour_in_quiet_window(23, (22, 6)) is True
    assert jn.hour_in_quiet_window(12, None) is False


def test_python_bodies_match_goldens():
    for i, (req_text, want) in enumerate(CASES):
        assert _python_response(json.loads(req_text)) == want, f"line {i}: {req_text}"
    assert len(CASES) > 400


@needs_bin
def test_rust_bridge_matches_sampled_goldens(monkeypatch):
    monkeypatch.setenv("UTILS_RUST_JOB_NOTICE_PREFS", "1")
    for i, (req_text, want) in enumerate(CASES[::4]):
        req = json.loads(req_text)
        assert _canon(rust_job_notice_prefs.call(req["op"], req["args"])) == want, f"sample {i}: {req_text}"


@needs_bin
def test_flag_on_routes_to_rust(monkeypatch):
    monkeypatch.setenv("UTILS_RUST_JOB_NOTICE_PREFS", "1")
    assert jn.hour_in_quiet_window(23, (22, 6)) is True
    assert jn.hour_in_quiet_window(12, (22, 6)) is False
    prefs = jn.NoticePrefs(quiet_hours=(8, 17))
    assert jn.allow_notice("success", prefs, 9) is False
    assert jn.allow_notice("fail", prefs, 9) is False
    assert jn.allow_notice("fail", prefs, 20) is True
    with pytest.raises(ValueError, match="unknown notice kind"):
        jn.allow_notice("bogus", prefs, 20)
    assert jn.parse_quiet_hours([22, 6]) == (22, 6)
    assert jn.parse_quiet_hours([]) is None
    with pytest.raises(ValueError, match="must be a pair"):
        jn.parse_quiet_hours("22")
    with pytest.raises(ValueError, match="integers 0..23"):
        jn.hour_in_quiet_window(24, (22, 6))
