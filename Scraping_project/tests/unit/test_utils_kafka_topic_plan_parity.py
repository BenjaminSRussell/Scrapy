"""Parity for the optional Rust topic_plan assembly (UTILS_RUST_KAFKA_TOPIC_PLAN, default off).

Goldens: utils_kafka_topic_plan/tests/fixtures/cases.txt (scripts/utils_kafka_topic_plan_golden.py).
"""

from __future__ import annotations

import json
from dataclasses import asdict
from pathlib import Path

import pytest
import yaml

from src.utils import kafka_topics as kt
from src.utils import rust_kafka_topic_plan

ROOT = Path(__file__).resolve().parents[2]
GOLDEN = ROOT / "utils_kafka_topic_plan" / "tests" / "fixtures" / "cases.txt"
CASES = [line.split("\t", 1) for line in GOLDEN.read_text(encoding="utf-8").splitlines()]
CONFIG = yaml.safe_load((ROOT / "config.yml").read_text(encoding="utf-8"))
needs_bin = pytest.mark.skipif(
    rust_kafka_topic_plan.binary_path() is None, reason="utils_kafka_topic_plan binary not built"
)


class FakeConfig:
    def __init__(self, data):
        self.data = data

    def get(self, key, default=None):
        node = self.data
        for part in key.split("."):
            if not isinstance(node, dict) or part not in node:
                return default
            node = node[part]
        return node


def _canon(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"))


def _dicts(specs):
    return [asdict(s) for s in specs]


def test_flag_off_by_default(monkeypatch):
    monkeypatch.delenv("UTILS_RUST_KAFKA_TOPIC_PLAN", raising=False)
    monkeypatch.setattr(rust_kafka_topic_plan, "call", lambda *a, **k: (_ for _ in ()).throw(AssertionError("no Rust")))
    plan = {s.logical: s for s in kt.topic_plan(FakeConfig(CONFIG))}
    assert plan["validation_failures"].config == {
        "retention.ms": str(CONFIG["kafka"]["topic_settings"]["validation_failures"]["retention_ms"])
    }
    assert plan["scraped_items"].partitions == -1


def test_assembly_matches_goldens():
    for i, (req_text, want) in enumerate(CASES):
        req = json.loads(req_text)
        entries = req["args"]["entries"]
        assert _canon({"ok": True, "value": _dicts(kt._assemble_py(entries)), "error": None}) == want, f"line {i}"
    assert len(CASES) > 100


@needs_bin
def test_rust_bridge_matches_goldens(monkeypatch):
    monkeypatch.setenv("UTILS_RUST_KAFKA_TOPIC_PLAN", "1")
    for i, (req_text, want) in enumerate(CASES):
        req = json.loads(req_text)
        assert _canon(rust_kafka_topic_plan.call(req["op"], req["args"])) == want, f"line {i}: {req_text}"


@needs_bin
def test_topic_plan_same_flag_off_and_on(monkeypatch):
    configs = [CONFIG, {}, {"kafka.topics": {"extra": "x"}, "kafka.topic_settings": {"extra": {"cleanup_policy": "compact"}}}]
    monkeypatch.delenv("UTILS_RUST_KAFKA_TOPIC_PLAN", raising=False)
    off = [_dicts(kt.topic_plan(FakeConfig(c))) for c in configs]
    monkeypatch.setenv("UTILS_RUST_KAFKA_TOPIC_PLAN", "1")
    on = [_dicts(kt.topic_plan(FakeConfig(c))) for c in configs]
    assert on == off


@needs_bin
def test_bad_setting_still_raises_when_flag_on(monkeypatch):
    # Python does the coercion, so a non-numeric partitions count fails the same way with the flag on.
    monkeypatch.setenv("UTILS_RUST_KAFKA_TOPIC_PLAN", "1")
    with pytest.raises(ValueError):
        kt.topic_plan(FakeConfig({"kafka": {"topic_settings": {"scraped_items": {"partitions": "many"}}}}))
