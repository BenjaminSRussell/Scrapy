"""Parity for the optional Rust spider_config polite delay helpers (UTILS_RUST_SPIDER_DELAYS, default off).

Goldens: stage1_spider_delays/tests/fixtures/cases.txt (scripts/stage1_spider_delays_golden.py).
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from src.utils import rust_spider_delays as bridge
from src.stage1.middlewares import spider_config as sc

GOLDEN = Path(__file__).resolve().parents[2] / "stage1_spider_delays" / "tests" / "fixtures" / "cases.txt"
CASES = [line.split("\t", 1) for line in GOLDEN.read_text(encoding="utf-8").splitlines()]
needs_bin = pytest.mark.skipif(bridge.binary_path() is None, reason="stage1_spider_delays binary not built")


def _canon(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"))


@needs_bin
def test_bridge_matches_goldens(monkeypatch):
    monkeypatch.setenv("UTILS_RUST_SPIDER_DELAYS", "1")
    for i, (req_text, want) in enumerate(CASES):
        req = json.loads(req_text)
        assert _canon(bridge.call(req["op"], req["args"])) == want, f"line {i}: {req_text}"
    assert len(CASES) > 20


def test_flag_on_routes_to_rust(monkeypatch):
    monkeypatch.setenv("UTILS_RUST_SPIDER_DELAYS", "1")
    assert sc.polite_autothrottle_max_delay(10) == 30.0
    assert sc.polite_autothrottle_max_delay(45.5) == 45.5
    assert sc.polite_target_concurrency(2.0, 8) == 2.0
    assert sc.polite_target_concurrency(None, None) == 1.0

