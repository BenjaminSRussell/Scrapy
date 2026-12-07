"""Parity for the optional Rust retry.ensure_retryable_statuses (UTILS_RUST_RETRY_STATUSES, default off).

Goldens: utils_retry_statuses/tests/fixtures/cases.txt (scripts/utils_retry_statuses_golden.py).
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from src.utils import rust_retry_statuses as bridge
from src.utils import retry as rt

GOLDEN = Path(__file__).resolve().parents[2] / "utils_retry_statuses" / "tests" / "fixtures" / "cases.txt"
CASES = [line.split("\t", 1) for line in GOLDEN.read_text(encoding="utf-8").splitlines()]
needs_bin = pytest.mark.skipif(bridge.binary_path() is None, reason="utils_retry_statuses binary not built")


def _canon(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"))


@needs_bin
def test_bridge_matches_goldens(monkeypatch):
    monkeypatch.setenv("UTILS_RUST_RETRY_STATUSES", "1")
    for i, (req_text, want) in enumerate(CASES):
        req = json.loads(req_text)
        assert _canon(bridge.call(req["op"], req["args"])) == want, f"line {i}: {req_text}"
    assert len(CASES) > 10


def test_flag_on_routes_to_rust(monkeypatch):
    monkeypatch.setenv("UTILS_RUST_RETRY_STATUSES", "1")
    assert rt.ensure_retryable_statuses([200]) == frozenset({200, 429, 503})
    assert rt.ensure_retryable_statuses(None) == rt.DEFAULT_RETRY_STATUSES | rt.REQUIRED_RETRY_STATUSES

