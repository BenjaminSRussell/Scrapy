"""Parity for the optional Rust records_lag (UTILS_RUST_KAFKA_CONSUMER_LAG, default off).

Goldens: utils_kafka_consumer_lag/tests/fixtures/cases.txt (scripts/utils_kafka_consumer_lag_golden.py).
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from src.utils import kafka_consumer_lag as kl
from src.utils import rust_kafka_consumer_lag

GOLDEN = Path(__file__).resolve().parents[2] / "utils_kafka_consumer_lag" / "tests" / "fixtures" / "cases.txt"
CASES = [line.split("\t", 1) for line in GOLDEN.read_text(encoding="utf-8").splitlines()]
needs_bin = pytest.mark.skipif(rust_kafka_consumer_lag.binary_path() is None, reason="utils_kafka_consumer_lag binary not built")


def _canon(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"))


def test_flag_off_by_default(monkeypatch):
    monkeypatch.delenv("UTILS_RUST_KAFKA_CONSUMER_LAG", raising=False)
    monkeypatch.setattr(rust_kafka_consumer_lag, "call", lambda *a, **k: (_ for _ in ()).throw(AssertionError("no Rust")))
    assert kl.records_lag(10, 4) == 6
    assert kl.records_lag(10, None) == 10


def test_python_body_matches_goldens():
    for i, (req_text, want) in enumerate(CASES):
        a = json.loads(req_text)["args"]
        value = kl._records_lag_py(a["log_end"], a["committed"], a["log_start"])
        assert _canon({"ok": True, "value": value, "error": None}) == want, f"line {i}: {req_text}"
    assert len(CASES) > 200


@needs_bin
def test_rust_bridge_matches_sampled_goldens(monkeypatch):
    monkeypatch.setenv("UTILS_RUST_KAFKA_CONSUMER_LAG", "1")
    for i, (req_text, want) in enumerate(CASES[::3]):
        req = json.loads(req_text)
        assert _canon(rust_kafka_consumer_lag.call(req["op"], req["args"])) == want, f"sample {i}: {req_text}"


@needs_bin
def test_flag_on_routes_to_rust(monkeypatch):
    monkeypatch.setenv("UTILS_RUST_KAFKA_CONSUMER_LAG", "1")
    assert kl.records_lag(10, 4) == 6
    assert kl.records_lag(10, -1, 2) == 8
    assert kl.records_lag(3, 9) == 0
