"""Parity for the optional Rust stage2 retry rules (STAGE2_RUST_RETRY_RULES, default off).

Goldens: stage2_retry_rules/tests/fixtures/cases.txt (scripts/stage2_retry_rules_golden.py). Declined inputs
(error "declined") are not compared on the Python side; the public functions below cover them.
"""

from __future__ import annotations

import json
import struct
from pathlib import Path

import pytest

from src.stage2 import rust_retry_rules
from src.stage2 import stage2_worker as W

GOLDEN = Path(__file__).resolve().parents[3] / "stage2_retry_rules" / "tests" / "fixtures" / "cases.txt"
CASES = [line.split("\t", 1) for line in GOLDEN.read_text(encoding="utf-8").splitlines()]
needs_bin = pytest.mark.skipif(rust_retry_rules.binary_path() is None, reason="stage2_retry_rules binary not built")


def _canon(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"))


def _py_response(req):
    op, a = req["op"], req["args"]
    if op == "parse_retry_after":
        v = a["value"]
        if v is not None and (not v.isascii() or "_" in v):
            return None  # declined by Rust; covered by the public-function test
        got = W._parse_retry_after_py(v)
        return {"ok": True, "value": None if got is None else struct.pack(">d", got).hex(), "error": None}
    if op == "classify_error":
        return {"ok": True, "value": W._classify_error_py(a["exact"], a["text"], a["soft_prefix"]), "error": None}
    if op == "code_terminal":
        return {"ok": True, "value": bool(W._code_terminal_py(a["code"])), "error": None}
    raise KeyError(op)


def _outcome(fn, *args):
    try:
        return ("ok", fn(*args))
    except Exception as exc:  # the same exception type must come from both paths
        return ("raise", type(exc).__name__)


def test_flag_off_by_default(monkeypatch):
    monkeypatch.delenv("STAGE2_RUST_RETRY_RULES", raising=False)
    monkeypatch.setattr(rust_retry_rules, "call", lambda *a, **k: (_ for _ in ()).throw(AssertionError("no Rust")))
    assert W._parse_retry_after("2.5") == 2.5
    assert W._parse_retry_after("-3") == 0.0
    assert W._parse_retry_after("Wed, 21 Oct 2026 07:28:00 GMT") is None
    assert W._is_terminal_error({"error_message": "invalid_url"}) is True
    assert W._is_terminal_error({"error_message": "soft_ban:captcha", "error_code": 403}) is False
    assert W._is_terminal_error({"error_code": 404}) is True
    assert W._is_terminal_error({"error_code": 429}) is False


def test_python_reference_matches_goldens():
    for i, (req_text, want) in enumerate(CASES):
        req = json.loads(req_text)
        expected = _py_response(req)
        if expected is None:
            continue
        assert _canon(expected) == want, f"line {i}: {req_text}"
    assert len(CASES) >= 100


@needs_bin
def test_rust_bridge_matches_goldens(monkeypatch):
    monkeypatch.setenv("STAGE2_RUST_RETRY_RULES", "1")
    for i, (req_text, want) in enumerate(CASES):
        req = json.loads(req_text)
        out = rust_retry_rules.call(req["op"], req["args"])
        assert _canon(out) == want, f"line {i}: {req_text}"


ROWS = [
    {"error_message": "invalid_url"},
    {"error_message": "robots_disallowed", "error_code": 500},
    {"error_message": "ssrf_blocked:10.0.0.1"},
    {"error_message": "soft_ban:captcha", "error_code": 500},
    {"error_message": None, "error_code": 404},
    {"error_message": 5, "error_code": "503"},
    {"error_code": "abc"},
    {"error_code": 2**70},
    {"error_code": 499},
    {"error_code": 408},
    {"error_message": "ssrf_blocked", "error_code": 400},
]
RETRY = ["2", " 1.5 ", "1_000", "é5", "nan", "-1", "", None, "Wed, 21 Oct 2026 07:28:00 GMT", "3600.25"]


@needs_bin
def test_public_functions_same_flag_off_and_on(monkeypatch):
    def run():
        return (
            [_outcome(W._is_terminal_error, row) for row in ROWS],
            [_outcome(W._parse_retry_after, v) for v in RETRY],
        )

    monkeypatch.delenv("STAGE2_RUST_RETRY_RULES", raising=False)
    off = run()
    monkeypatch.setenv("STAGE2_RUST_RETRY_RULES", "1")
    on = run()
    assert on == off
