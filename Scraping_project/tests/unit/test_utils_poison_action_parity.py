"""Parity for the optional Rust kafka_poison_policy.poison_action (UTILS_RUST_POISON_ACTION, default off).

Goldens: utils_poison_action/tests/fixtures/cases.txt (scripts/utils_poison_action_golden.py).
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from src.utils import rust_poison_action as bridge
from src.utils import kafka_poison_policy as kp

GOLDEN = Path(__file__).resolve().parents[2] / "utils_poison_action" / "tests" / "fixtures" / "cases.txt"
CASES = [line.split("\t", 1) for line in GOLDEN.read_text(encoding="utf-8").splitlines()]
needs_bin = pytest.mark.skipif(bridge.binary_path() is None, reason="utils_poison_action binary not built")


def _canon(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"))


@needs_bin
def test_bridge_matches_goldens(monkeypatch):
    monkeypatch.setenv("UTILS_RUST_POISON_ACTION", "1")
    for i, (req_text, want) in enumerate(CASES):
        req = json.loads(req_text)
        assert _canon(bridge.call(req["op"], req["args"])) == want, f"line {i}: {req_text}"
    assert len(CASES) > 40


def test_flag_on_routes_to_rust(monkeypatch):
    monkeypatch.setenv("UTILS_RUST_POISON_ACTION", "1")
    assert kp.poison_action(3, 3) == "dlq_and_commit"
    assert kp.poison_action(2, 3) == "retry"
    assert kp.poison_action(1, 0) == "dlq_and_commit"

