"""Parity for the optional Rust seed_sets._validate_name (name check) (UTILS_RUST_SEED_NAME, default off).

Goldens: common_seed_name/tests/fixtures/cases.txt (scripts/common_seed_name_golden.py).
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from src.common import rust_seed_name as bridge
from src.common import seed_sets as ss

GOLDEN = Path(__file__).resolve().parents[2] / "common_seed_name" / "tests" / "fixtures" / "cases.txt"
CASES = [line.split("\t", 1) for line in GOLDEN.read_text(encoding="utf-8").splitlines()]
needs_bin = pytest.mark.skipif(bridge.binary_path() is None, reason="common_seed_name binary not built")


def _canon(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"))


@needs_bin
def test_bridge_matches_goldens(monkeypatch):
    monkeypatch.setenv("UTILS_RUST_SEED_NAME", "1")
    for i, (req_text, want) in enumerate(CASES):
        req = json.loads(req_text)
        assert _canon(bridge.call(req["op"], req["args"])) == want, f"line {i}: {req_text}"
    assert len(CASES) > 20


def test_flag_on_routes_to_rust(monkeypatch):
    monkeypatch.setenv("UTILS_RUST_SEED_NAME", "1")
    assert ss._validate_name("  my-set.1 ") == "my-set.1"
    with pytest.raises(ValueError, match="invalid seed set name"):
        ss._validate_name("-bad")

