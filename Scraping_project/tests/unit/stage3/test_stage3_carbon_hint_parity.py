"""Parity for the optional Rust carbon hint document helpers (STAGE3_RUST_CARBON_HINT, default off).

Goldens: stage3_carbon_hint/tests/fixtures/carbon_hint_cases.txt (scripts/stage3_carbon_hint_golden.py).
Each line is ``<request>\t<response>``. The Python bodies are checked on every case; the Rust bin is
checked on a sample (one process per call) when it is built.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from src.stage3 import carbon_hint as ch
from src.stage3 import rust_carbon_hint

GOLDEN = Path(__file__).resolve().parents[3] / "stage3_carbon_hint" / "tests" / "fixtures" / "carbon_hint_cases.txt"
CASES = [line.split("\t", 1) for line in GOLDEN.read_text(encoding="utf-8").splitlines()]
needs_bin = pytest.mark.skipif(rust_carbon_hint.binary_path() is None, reason="stage3_carbon_hint binary not built")


def _canon(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"))


def _python_response(req):
    a = req["args"]
    if req["op"] == "enabled_scalar":
        value = ch._enabled_scalar_py(a["text"])
    elif req["op"] == "carbon_hint_enabled":
        value = ch._carbon_hint_enabled_py(a["document"])
    else:
        value = ch._delay_window_minutes_py(a["document"])
    return _canon({"ok": True, "value": value, "error": None})


def test_flag_off_by_default(monkeypatch):
    monkeypatch.delenv("STAGE3_RUST_CARBON_HINT", raising=False)
    monkeypatch.setattr(rust_carbon_hint, "call", lambda *a, **k: (_ for _ in ()).throw(AssertionError("no Rust")))
    doc = {"carbon_scheduling": {"enabled": True, "delay_window_minutes": 10}}
    assert ch.carbon_hint_enabled(doc) is True
    assert ch.delay_window_minutes(doc) == 10


def test_python_bodies_match_goldens():
    for i, (req_text, want) in enumerate(CASES):
        req = json.loads(req_text)
        assert _python_response(req) == want, f"line {i}: {req_text}"
    assert len(CASES) > 300


@needs_bin
def test_rust_bridge_matches_sampled_goldens(monkeypatch):
    monkeypatch.setenv("STAGE3_RUST_CARBON_HINT", "1")
    for i, (req_text, want) in enumerate(CASES[::5]):
        req = json.loads(req_text)
        resp = rust_carbon_hint.call(req["op"], req["args"])
        assert _canon(resp) == want, f"sample {i}: {req_text}"


@needs_bin
def test_flag_on_routes_to_rust(monkeypatch):
    monkeypatch.setenv("STAGE3_RUST_CARBON_HINT", "1")
    assert ch.carbon_hint_enabled({"carbon_scheduling": {"enabled": True}}) is True
    assert ch.carbon_hint_enabled({"carbon_scheduling": {"enabled": "true"}}) is False
    assert ch.delay_window_minutes({"carbon_scheduling": {"delay_window_minutes": 5.0}}) is None
    assert ch._enabled_scalar("carbon_scheduling:\n  enabled: true\n") == "true"
