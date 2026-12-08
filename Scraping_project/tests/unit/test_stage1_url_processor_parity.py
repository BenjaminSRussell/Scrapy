"""Parity for the optional Rust url_processor decisions (UTILS_RUST_URL_PROCESSOR, default off).

Goldens: stage1_url_processor/tests/fixtures/cases.txt (scripts/stage1_url_processor_golden.py).
"""

from __future__ import annotations

import json
import struct
from pathlib import Path

import pytest

from src.stage1.processors import url_processor as up
from src.utils import rust_url_processor

GOLDEN = Path(__file__).resolve().parents[2] / "stage1_url_processor" / "tests" / "fixtures" / "cases.txt"
CASES = [line.split("\t", 1) for line in GOLDEN.read_text(encoding="utf-8").splitlines()]
needs_bin = pytest.mark.skipif(rust_url_processor.binary_path() is None, reason="stage1_url_processor binary not built")
PROC = up.URLProcessor(base_url="https://a/", allowed_domains=["a"])


def _canon(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"))


def _py(op, args):
    if op == "should_follow_path":
        return PROC._should_follow_path_py(args["path"])
    if op == "is_document_url":
        return PROC.is_document_url(args["url"])
    if op == "priority":
        conf = struct.unpack(">d", bytes.fromhex(args["js_confidence"]))[0]
        return PROC.calculate_priority("https://a/x", value_score=args["value_score"], depth=args["depth"], js_confidence=conf)
    raise KeyError(op)


def test_flag_off_by_default(monkeypatch):
    monkeypatch.delenv("UTILS_RUST_URL_PROCESSOR", raising=False)
    monkeypatch.setattr(rust_url_processor, "call", lambda *a, **k: (_ for _ in ()).throw(AssertionError("no Rust")))
    assert PROC.should_follow_url("https://a/x.png") is False
    assert PROC.is_document_url("https://a/r.PDF") is True
    assert PROC.calculate_priority("https://a/x", value_score=60, depth=8, js_confidence=0.8) == 40


def test_python_bodies_match_goldens():
    for i, (req_text, want) in enumerate(CASES):
        req = json.loads(req_text)
        assert _canon({"ok": True, "value": _py(req["op"], req["args"]), "error": None}) == want, f"line {i}"
    assert len(CASES) > 300


@needs_bin
def test_rust_bridge_matches_goldens(monkeypatch):
    monkeypatch.setenv("UTILS_RUST_URL_PROCESSOR", "1")
    for i, (req_text, want) in enumerate(CASES):
        req = json.loads(req_text)
        assert _canon(rust_url_processor.call(req["op"], req["args"])) == want, f"line {i}: {req_text}"


@needs_bin
def test_processor_decisions_same_flag_off_and_on(monkeypatch):
    urls = ["https://a/x.png", "https://a/checkout", "https://a/r.PDF", "https://a/ok", "https://a/x.Docx?x"]
    monkeypatch.delenv("UTILS_RUST_URL_PROCESSOR", raising=False)
    off = [(PROC.should_follow_url(u), PROC.is_document_url(u)) for u in urls]
    prio_off = PROC.calculate_priority("https://a/x", value_score=70, depth=3, js_confidence=0.9)
    monkeypatch.setenv("UTILS_RUST_URL_PROCESSOR", "1")
    on = [(PROC.should_follow_url(u), PROC.is_document_url(u)) for u in urls]
    assert on == off
    assert PROC.calculate_priority("https://a/x", value_score=70, depth=3, js_confidence=0.9) == prio_off
