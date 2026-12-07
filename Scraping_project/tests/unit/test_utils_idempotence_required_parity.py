"""Parity for the optional Rust kafka_config.idempotence_required (UTILS_RUST_IDEMPOTENCE, default off).

Goldens: utils_idempotence_required/tests/fixtures/cases.txt (scripts/utils_idempotence_required_golden.py).
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from src.utils import rust_idempotence_required as bridge
from src.utils import kafka_config as kc

GOLDEN = Path(__file__).resolve().parents[2] / "utils_idempotence_required" / "tests" / "fixtures" / "cases.txt"
CASES = [line.split("\t", 1) for line in GOLDEN.read_text(encoding="utf-8").splitlines()]
needs_bin = pytest.mark.skipif(bridge.binary_path() is None, reason="utils_idempotence_required binary not built")


def _canon(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"))


@needs_bin
def test_bridge_matches_goldens(monkeypatch):
    monkeypatch.setenv("UTILS_RUST_IDEMPOTENCE", "1")
    for i, (req_text, want) in enumerate(CASES):
        req = json.loads(req_text)
        assert _canon(bridge.call(req["op"], req["args"])) == want, f"line {i}: {req_text}"
    assert len(CASES) > 20


def test_flag_on_routes_to_rust(monkeypatch):
    monkeypatch.setenv("UTILS_RUST_IDEMPOTENCE", "1")
    assert kc.idempotence_required("YES") is True
    assert kc.idempotence_required(" off ") is False
    assert kc.idempotence_required(True) is True

