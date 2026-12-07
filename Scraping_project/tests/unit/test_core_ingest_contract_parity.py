"""Parity for the optional Rust ingest_contract.missing_ingest_fields (UTILS_RUST_INGEST_CONTRACT, default off).

Goldens: core_ingest_contract/tests/fixtures/cases.txt (scripts/core_ingest_contract_golden.py).
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from src.core import rust_ingest_contract as bridge
from src.core import ingest_contract as ic

GOLDEN = Path(__file__).resolve().parents[2] / "core_ingest_contract" / "tests" / "fixtures" / "cases.txt"
CASES = [line.split("\t", 1) for line in GOLDEN.read_text(encoding="utf-8").splitlines()]
needs_bin = pytest.mark.skipif(bridge.binary_path() is None, reason="core_ingest_contract binary not built")


def _canon(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"))


@needs_bin
def test_bridge_matches_goldens(monkeypatch):
    monkeypatch.setenv("UTILS_RUST_INGEST_CONTRACT", "1")
    for i, (req_text, want) in enumerate(CASES):
        req = json.loads(req_text)
        assert _canon(bridge.call(req["op"], req["args"])) == want, f"line {i}: {req_text}"
    assert len(CASES) > 15


def test_flag_on_routes_to_rust(monkeypatch):
    monkeypatch.setenv("UTILS_RUST_INGEST_CONTRACT", "1")
    assert ic.missing_ingest_fields({"url": "u", "scraped_at_utc": " ", "spider_name": None}) == [
        "scraped_at_utc", "spider_name"]
    assert ic.missing_ingest_fields({"url": "u", "scraped_at_utc": "t", "spider_name": "s"}) == []

