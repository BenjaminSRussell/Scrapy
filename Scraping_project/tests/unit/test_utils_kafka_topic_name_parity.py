"""Parity for the optional Rust kafka_topics.topic_name (UTILS_RUST_KAFKA_TOPIC_NAME, default off).

Goldens: utils_kafka_topic_name/tests/fixtures/cases.txt (scripts/utils_kafka_topic_name_golden.py).
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from src.utils import rust_kafka_topic_name as bridge
from src.utils import kafka_topics as kt

GOLDEN = Path(__file__).resolve().parents[2] / "utils_kafka_topic_name" / "tests" / "fixtures" / "cases.txt"
CASES = [line.split("\t", 1) for line in GOLDEN.read_text(encoding="utf-8").splitlines()]
needs_bin = pytest.mark.skipif(bridge.binary_path() is None, reason="utils_kafka_topic_name binary not built")


def _canon(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"))


@needs_bin
def test_bridge_matches_goldens(monkeypatch):
    monkeypatch.setenv("UTILS_RUST_KAFKA_TOPIC_NAME", "1")
    for i, (req_text, want) in enumerate(CASES):
        req = json.loads(req_text)
        assert _canon(bridge.call(req["op"], req["args"])) == want, f"line {i}: {req_text}"
    assert len(CASES) > 40


def test_flag_on_routes_to_rust(monkeypatch):
    monkeypatch.setenv("UTILS_RUST_KAFKA_TOPIC_NAME", "1")

    class Cfg:
        def get(self, key, default=None):
            return "custom-topic"

    assert kt.topic_name(Cfg(), "scraped_items") == "custom-topic"
    assert kt.topic_name(None, "dead_letter") == "scraped-items-dlq"

