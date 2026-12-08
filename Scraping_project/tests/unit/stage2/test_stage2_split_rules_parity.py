"""Parity for the optional Rust partition of split_stage2_results (STAGE2_RUST_SPLIT_RULES, default off).

Goldens: stage2_split_rules/tests/fixtures/cases.txt (scripts/stage2_split_rules_golden.py).
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from src.stage2 import rust_split_rules
from src.stage2 import stage2_worker as W

GOLDEN = Path(__file__).resolve().parents[3] / "stage2_split_rules" / "tests" / "fixtures" / "cases.txt"
CASES = [line.split("\t", 1) for line in GOLDEN.read_text(encoding="utf-8").splitlines()]
needs_bin = pytest.mark.skipif(rust_split_rules.binary_path() is None, reason="stage2_split_rules binary not built")


def _canon(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"))


def _mixed_batch():
    return [
        {"url": "a", "has_error": False},
        "not a dict",
        {"url": "b", "has_error": 0},
        {"url": "c", "has_error": "x"},
        None,
        {"url": "d"},
        {"url": "e", "has_error": []},
        {"url": "f", "has_error": 1},
        {"url": "g", "has_error": ""},
    ]


def _ids(rows):
    return [r["url"] for r in rows]


def test_flag_off_by_default(monkeypatch):
    monkeypatch.delenv("STAGE2_RUST_SPLIT_RULES", raising=False)
    monkeypatch.setattr(rust_split_rules, "call", lambda *a, **k: (_ for _ in ()).throw(AssertionError("no Rust")))
    accepted, quarantined = W.split_stage2_results(_mixed_batch())
    # Falsy has_error (0, [], "", missing) is accepted; truthy ("x", 1) is quarantined.
    assert _ids(accepted) == ["a", "b", "d", "e", "g"]
    assert _ids(quarantined) == ["c", "f"]


def test_python_reference_matches_goldens():
    for i, (req_text, want) in enumerate(CASES):
        errors = json.loads(req_text)["args"]["errors"]
        rows = [{"i": k, "has_error": e} for k, e in enumerate(errors)]
        accepted, quarantined = W.split_stage2_results_py(rows)
        value = {"accepted": [r["i"] for r in accepted], "quarantined": [r["i"] for r in quarantined]}
        got = _canon({"ok": True, "value": value, "error": None})
        assert got == want, f"line {i}: {req_text}"
    assert len(CASES) == 63


@needs_bin
def test_rust_bridge_matches_goldens():
    for i, (req_text, want) in enumerate(CASES):
        req = json.loads(req_text)
        out = rust_split_rules.call(req["op"], req["args"])
        assert _canon(out) == want, f"line {i}: {req_text}"


@needs_bin
def test_split_same_flag_off_and_on(monkeypatch):
    batches = [
        _mixed_batch(),
        [],
        [{"url": "x", "has_error": True}],
        [{"url": "y", "has_error": False}, {"url": "z", "has_error": None}],
    ]

    def run():
        return [
            tuple(_ids(part) for part in W.split_stage2_results(batch))
            for batch in batches
        ]

    monkeypatch.delenv("STAGE2_RUST_SPLIT_RULES", raising=False)
    off = run()
    monkeypatch.setenv("STAGE2_RUST_SPLIT_RULES", "1")
    on = run()
    assert on == off


@needs_bin
def test_rust_path_keeps_row_identity(monkeypatch):
    monkeypatch.setenv("STAGE2_RUST_SPLIT_RULES", "1")
    rows = _mixed_batch()
    accepted, quarantined = W.split_stage2_results(rows)
    assert all(any(a is r for r in rows) for a in accepted + quarantined)
