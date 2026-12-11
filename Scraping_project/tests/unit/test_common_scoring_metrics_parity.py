"""Parity for the optional Rust scoring_metrics weighted average and half-life (UTILS_RUST_SCORING_METRICS, default off).

Goldens: common_scoring_metrics/tests/fixtures/cases.txt (scripts/common_scoring_metrics_golden.py).
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from src.utils import rust_scoring_metrics as bridge
from src.common import scoring_metrics as sm

GOLDEN = Path(__file__).resolve().parents[2] / "common_scoring_metrics" / "tests" / "fixtures" / "cases.txt"
CASES = [line.split("\t", 1) for line in GOLDEN.read_text(encoding="utf-8").splitlines()]
needs_bin = pytest.mark.skipif(bridge.binary_path() is None, reason="common_scoring_metrics binary not built")


def _canon(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"))


@needs_bin
def test_bridge_matches_goldens(monkeypatch):
    monkeypatch.setenv("UTILS_RUST_SCORING_METRICS", "1")
    for i, (req_text, want) in enumerate(CASES):
        req = json.loads(req_text)
        assert _canon(bridge.call(req["op"], req["args"])) == want, f"line {i}: {req_text}"
    assert len(CASES) > 20


def test_flag_on_routes_to_rust(monkeypatch):
    monkeypatch.setenv("UTILS_RUST_SCORING_METRICS", "1")
    assert sm.calculate_weighted_average([100.0, 80.0, 60.0], [0.5, 0.8, 1.0]) == pytest.approx(
        (50.0 + 64.0 + 60.0) / 2.3)
    assert sm.get_decay_half_life(0.01) == pytest.approx(69.3147, rel=1e-4)
    with pytest.raises(ValueError, match="must be in range"):
        sm.calculate_weighted_average([1.0], [1.5])

