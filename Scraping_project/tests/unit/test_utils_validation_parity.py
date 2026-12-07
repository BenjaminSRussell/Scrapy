"""Parity for the optional Rust sanitize_text and is_safe_filename (UTILS_RUST_VALIDATION, default off).

Goldens: utils_validation/tests/fixtures/validation_cases.txt (scripts/utils_validation_golden.py).
Each line is ``<request>\t<response>``. The Python bodies are checked on every case; the Rust bin is
checked on a sample (one process per call) when it is built.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from src.utils import rust_validation
from src.utils import validation as v

GOLDEN = Path(__file__).resolve().parents[2] / "utils_validation" / "tests" / "fixtures" / "validation_cases.txt"
CASES = [line.split("\t", 1) for line in GOLDEN.read_text(encoding="utf-8").splitlines()]
needs_bin = pytest.mark.skipif(rust_validation.binary_path() is None, reason="utils_validation binary not built")


def _canon(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"))


def _python_response(req):
    a = req["args"]
    if req["op"] == "sanitize_text":
        value = v._sanitize_text_py(a["text"], a["max_length"])
    else:
        value = v._is_safe_filename_py(a["filename"])
    return _canon({"ok": True, "value": value, "error": None})


def test_flag_off_by_default(monkeypatch):
    monkeypatch.delenv("UTILS_RUST_VALIDATION", raising=False)
    monkeypatch.setattr(rust_validation, "call", lambda *a, **k: (_ for _ in ()).throw(AssertionError("no Rust")))
    assert v.sanitize_text("  Hello   World  ", max_length=100) == "Hello World"
    assert v.is_safe_filename("report.pdf") is True


def test_python_bodies_match_goldens():
    for i, (req_text, want) in enumerate(CASES):
        req = json.loads(req_text)
        assert _python_response(req) == want, f"line {i}: {req_text}"
    assert len(CASES) > 150


@needs_bin
def test_rust_bridge_matches_sampled_goldens(monkeypatch):
    monkeypatch.setenv("UTILS_RUST_VALIDATION", "1")
    for i, (req_text, want) in enumerate(CASES[::3]):
        req = json.loads(req_text)
        resp = rust_validation.call(req["op"], req["args"])
        assert _canon(resp) == want, f"sample {i}: {req_text}"


@needs_bin
def test_flag_on_routes_to_rust(monkeypatch):
    monkeypatch.setenv("UTILS_RUST_VALIDATION", "1")
    assert v.sanitize_text("  Hello   World  ", max_length=7) == "Hello W"
    assert v.is_safe_filename("abc\n") is True
    assert v.is_safe_filename("a/b") is False
