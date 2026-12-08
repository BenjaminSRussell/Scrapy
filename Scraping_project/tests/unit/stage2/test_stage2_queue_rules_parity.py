"""Parity for the optional Rust stage2 queue branch table (STAGE2_RUST_QUEUE_RULES, default off).

Goldens: stage2_queue_rules/tests/fixtures/cases.txt (scripts/stage2_queue_rules_golden.py).
"""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from src.stage2 import rust_queue_rules
from src.stage2 import stage2_worker as W

GOLDEN = Path(__file__).resolve().parents[3] / "stage2_queue_rules" / "tests" / "fixtures" / "cases.txt"
CASES = [line.split("\t", 1) for line in GOLDEN.read_text(encoding="utf-8").splitlines()]
needs_bin = pytest.mark.skipif(rust_queue_rules.binary_path() is None, reason="stage2_queue_rules binary not built")


def _canon(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"))


def _batch():
    return [
        {"url": "https://a/ok", "has_error": False},
        {"url": "https://a/err1", "has_error": True, "error_code": 500},
        {"url": "https://a/404", "has_error": True, "error_code": 404},
        {"url": "https://a/soft", "has_error": True, "error_code": 503, "error_message": "soft_ban:captcha"},
        {"url": "", "has_error": True, "error_code": 500},
        {"url": None, "has_error": False},
        {"url": "https://a/err2", "has_error": True, "error_code": 503},
    ]


def _run(prior_seed, max_retries):
    rows = copy.deepcopy(_batch())
    prior = dict(prior_seed)
    completed, failed, retrying = W.plan_queue_updates(rows, prior, max_retries)
    return completed, failed, [r.get("url") for r in retrying], prior, [r.get("_retry_count") for r in rows]


def test_flag_off_by_default(monkeypatch):
    monkeypatch.delenv("STAGE2_RUST_QUEUE_RULES", raising=False)
    monkeypatch.setattr(rust_queue_rules, "call", lambda *a, **k: (_ for _ in ()).throw(AssertionError("no Rust")))
    completed, failed, _ = W.plan_queue_updates(copy.deepcopy(_batch()), {}, 2)
    assert completed == ["https://a/ok"]
    # 404 is terminal; the soft-ban row is retried (under the limit, not terminal).
    assert failed == ["https://a/404"]


def test_python_reference_matches_goldens():
    for i, (req_text, want) in enumerate(CASES):
        a = json.loads(req_text)["args"]
        got = _canon({"ok": True, "value": W._queue_step_py(a["has_url"], a["has_error"], a["over_max"],
                                                           a["terminal"]), "error": None})
        assert got == want, f"line {i}: {req_text}"
    assert len(CASES) == 24


@needs_bin
def test_rust_bridge_matches_goldens(monkeypatch):
    monkeypatch.setenv("STAGE2_RUST_QUEUE_RULES", "1")
    for i, (req_text, want) in enumerate(CASES):
        req = json.loads(req_text)
        out = rust_queue_rules.call(req["op"], req["args"])
        assert _canon(out) == want, f"line {i}: {req_text}"


@needs_bin
def test_plan_queue_updates_same_flag_off_and_on(monkeypatch):
    seeds = [({}, 2), ({"https://a/err1": 1}, 2), ({"https://a/err2": 5}, 3), ({}, 1)]

    def run():
        return [_run(seed, mr) for seed, mr in seeds]

    monkeypatch.delenv("STAGE2_RUST_QUEUE_RULES", raising=False)
    off = run()
    monkeypatch.setenv("STAGE2_RUST_QUEUE_RULES", "1")
    on = run()
    assert on == off


def test_bad_error_code_raises_below_the_limit_and_not_at_it(monkeypatch):
    monkeypatch.delenv("STAGE2_RUST_QUEUE_RULES", raising=False)
    row = {"url": "https://a/x", "has_error": True, "error_code": "abc"}
    with pytest.raises(ValueError):
        W.plan_queue_updates([copy.deepcopy(row)], {}, 3)
    completed, failed, retrying = W.plan_queue_updates([copy.deepcopy(row)], {"https://a/x": 2}, 3)
    assert failed == ["https://a/x"] and retrying == [] and completed == []
