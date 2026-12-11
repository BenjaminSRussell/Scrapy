"""Parity for the optional Rust timeutil.utc_now_iso (UTILS_RUST_TIMEUTIL, default off).

Goldens: core_timeutil/tests/fixtures/cases.txt (scripts/core_timeutil_golden.py).
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from src.core import rust_timeutil as bridge
from src.core import timeutil as tu

GOLDEN = Path(__file__).resolve().parents[2] / "core_timeutil" / "tests" / "fixtures" / "cases.txt"
CASES = [line.split("\t", 1) for line in GOLDEN.read_text(encoding="utf-8").splitlines()]
needs_bin = pytest.mark.skipif(bridge.binary_path() is None, reason="core_timeutil binary not built")


def _canon(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"))


@needs_bin
def test_bridge_matches_goldens(monkeypatch):
    monkeypatch.setenv("UTILS_RUST_TIMEUTIL", "1")
    for i, (req_text, want) in enumerate(CASES):
        req = json.loads(req_text)
        assert _canon(bridge.call(req["op"], req["args"])) == want, f"line {i}: {req_text}"
    assert len(CASES) > 10


def test_flag_on_routes_to_rust(monkeypatch):
    from datetime import datetime, timezone

    monkeypatch.setenv("UTILS_RUST_TIMEUTIL", "1")
    assert tu.utc_now_iso(now=datetime(2026, 10, 7, 22, 30, 0, 123456, tzinfo=timezone.utc)) == "2026-10-07T22:30:00.123456Z"
    assert tu.utc_now_iso(now=datetime(2026, 1, 2, 3, 4, 5, tzinfo=timezone.utc)) == "2026-01-02T03:04:05Z"

