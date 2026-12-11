"""Parity for the optional Rust kafka_consumer_groups.client_id_for_group (UTILS_RUST_CONSUMER_CLIENT_ID, default off).

Goldens: utils_consumer_client_id/tests/fixtures/cases.txt (scripts/utils_consumer_client_id_golden.py).
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from src.utils import rust_consumer_client_id as bridge
from src.utils import kafka_consumer_groups as kg

GOLDEN = Path(__file__).resolve().parents[2] / "utils_consumer_client_id" / "tests" / "fixtures" / "cases.txt"
CASES = [line.split("\t", 1) for line in GOLDEN.read_text(encoding="utf-8").splitlines()]
needs_bin = pytest.mark.skipif(bridge.binary_path() is None, reason="utils_consumer_client_id binary not built")


def _canon(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"))


@needs_bin
def test_bridge_matches_goldens(monkeypatch):
    monkeypatch.setenv("UTILS_RUST_CONSUMER_CLIENT_ID", "1")
    for i, (req_text, want) in enumerate(CASES):
        req = json.loads(req_text)
        assert _canon(bridge.call(req["op"], req["args"])) == want, f"line {i}: {req_text}"
    assert len(CASES) > 40


def test_flag_on_routes_to_rust(monkeypatch):
    monkeypatch.setenv("UTILS_RUST_CONSUMER_CLIENT_ID", "1")
    assert kg.client_id_for_group("grp", "7") == "grp-7"
    with pytest.raises(kg.SharedConsumerGroupError, match="hyphen-free"):
        kg.client_id_for_group("grp", "a-b")
    with pytest.raises(kg.SharedConsumerGroupError, match="whitespace"):
        kg.client_id_for_group("a b", "1")

