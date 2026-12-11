"""Parity for the optional Rust js_priority_queue rules (UTILS_RUST_JS_QUEUE_RULES, default off).

Goldens: stage1_js_queue_rules/tests/fixtures/cases.txt (scripts/stage1_js_queue_rules_golden.py).
"""

from __future__ import annotations

import json
from pathlib import Path

import fakeredis
import pytest

from src.stage1.processors import js_priority_queue as jpq
from src.utils import rust_js_queue_rules

GOLDEN = Path(__file__).resolve().parents[2] / "stage1_js_queue_rules" / "tests" / "fixtures" / "cases.txt"
CASES = [line.split("\t", 1) for line in GOLDEN.read_text(encoding="utf-8").splitlines()]
needs_bin = pytest.mark.skipif(rust_js_queue_rules.binary_path() is None, reason="stage1_js_queue_rules binary not built")


def _canon(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"))


def _py(op, args):
    if op == "overflow_count":
        return jpq._overflow_count_py(args["size"], args["max_size"])
    if op == "distribution":
        return jpq._distribution_py(args["priorities"])
    if op == "fallback_priority":
        return jpq._fallback_priority_py(args["base"], args["framework"], args["is_spa"], args["url"])
    raise KeyError(op)


def test_flag_off_by_default(monkeypatch):
    monkeypatch.delenv("UTILS_RUST_JS_QUEUE_RULES", raising=False)
    monkeypatch.setattr(rust_js_queue_rules, "call", lambda *a, **k: (_ for _ in ()).throw(AssertionError("no Rust")))
    assert jpq._overflow_count(7, 5) == 2
    assert jpq._distribution([100, 50, 25, 0]) == {"critical": 1, "high": 1, "medium": 1, "low": 1}
    assert jpq._fallback_priority(40, "React", False, "https://x/app") == 100


def test_python_bodies_match_goldens():
    for i, (req_text, want) in enumerate(CASES):
        req = json.loads(req_text)
        assert _canon({"ok": True, "value": _py(req["op"], req["args"]), "error": None}) == want, f"line {i}"
    assert len(CASES) > 200


@needs_bin
def test_rust_bridge_matches_goldens(monkeypatch):
    monkeypatch.setenv("UTILS_RUST_JS_QUEUE_RULES", "1")
    for i, (req_text, want) in enumerate(CASES):
        req = json.loads(req_text)
        assert _canon(rust_js_queue_rules.call(req["op"], req["args"])) == want, f"line {i}: {req_text}"


@needs_bin
def test_queue_behaviour_same_flag_off_and_on(monkeypatch):
    def run():
        q = jpq.JSPriorityQueue(fakeredis.FakeRedis(decode_responses=True), queue_key="rules", max_size=4, ttl_seconds=0)
        for i in range(9):
            q.enqueue(f"https://u.edu/app/{i}", priority=(i * 13) % 110, js_confidence=0.8)
        return q.peek(10), q.get_stats()["priority_distribution"], jpq._fallback_priority(30, "vue", True, "https://x/dashboard")

    monkeypatch.delenv("UTILS_RUST_JS_QUEUE_RULES", raising=False)
    off = run()
    monkeypatch.setenv("UTILS_RUST_JS_QUEUE_RULES", "1")
    on = run()
    assert on == off
