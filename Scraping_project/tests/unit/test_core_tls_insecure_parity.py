"""Parity for the optional Rust tls_policy.tls_insecure_enabled (UTILS_RUST_TLS_POLICY, default off).

Goldens: core_tls_insecure/tests/fixtures/cases.txt (scripts/core_tls_insecure_golden.py).
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from src.core import rust_tls_policy as bridge
from src.core import tls_policy as tp

GOLDEN = Path(__file__).resolve().parents[2] / "core_tls_insecure" / "tests" / "fixtures" / "cases.txt"
CASES = [line.split("\t", 1) for line in GOLDEN.read_text(encoding="utf-8").splitlines()]
needs_bin = pytest.mark.skipif(bridge.binary_path() is None, reason="core_tls_insecure binary not built")


def _canon(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"))


@needs_bin
def test_bridge_matches_goldens(monkeypatch):
    monkeypatch.setenv("UTILS_RUST_TLS_POLICY", "1")
    for i, (req_text, want) in enumerate(CASES):
        req = json.loads(req_text)
        assert _canon(bridge.call(req["op"], req["args"])) == want, f"line {i}: {req_text}"
    assert len(CASES) > 8


def test_flag_on_routes_to_rust(monkeypatch):
    monkeypatch.setenv("UTILS_RUST_TLS_POLICY", "1")
    assert tp.tls_insecure_enabled({tp.INSECURE_ENV: "1"}) is True
    assert tp.tls_insecure_enabled({tp.INSECURE_ENV: " 1"}) is False
    assert tp.tls_insecure_enabled({}) is False

