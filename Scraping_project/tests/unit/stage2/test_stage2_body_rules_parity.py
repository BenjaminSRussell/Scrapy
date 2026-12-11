"""Parity for the optional Rust _decode_body (STAGE2_RUST_BODY_RULES, default off).

Goldens: stage2_body_rules/tests/fixtures/cases.txt (scripts/stage2_body_rules_golden.py).
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from src.stage2 import rust_body_rules
from src.stage2 import stage2_worker as W

GOLDEN = Path(__file__).resolve().parents[3] / "stage2_body_rules" / "tests" / "fixtures" / "cases.txt"
CASES = [line.split("\t", 1) for line in GOLDEN.read_text(encoding="utf-8").splitlines()]
needs_bin = pytest.mark.skipif(rust_body_rules.binary_path() is None, reason="stage2_body_rules binary not built")

SAMPLES = [
    b"",
    b"plain ascii",
    "café €".encode(),
    b"\xe2\x82",
    b"\x93quoted\x94 \x80\x81\x8d\x8f\x90\x9d",
    b"\xef\xbb\xbf\xed\xa0\x80",
    bytes(range(256)),
]


def _canon(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"))


def test_flag_off_by_default(monkeypatch):
    monkeypatch.delenv("STAGE2_RUST_BODY_RULES", raising=False)
    monkeypatch.setattr(rust_body_rules, "call", lambda *a, **k: (_ for _ in ()).throw(AssertionError("no Rust")))
    assert W._decode_body(b"caf\xc3\xa9", None) == "café"
    assert W._decode_body(b"\x93x\x94", "") == "“x”"


def test_python_reference_matches_goldens():
    for i, (req_text, want) in enumerate(CASES):
        body = bytes.fromhex(json.loads(req_text)["args"]["body"])
        got = W._decode_body_py(body, None)
        assert _canon({"ok": True, "value": got, "error": None}) == want, f"line {i}: {req_text}"
    assert len(CASES) >= 256


@needs_bin
def test_rust_bridge_matches_goldens():
    for i, (req_text, want) in enumerate(CASES):
        req = json.loads(req_text)
        out = rust_body_rules.call(req["op"], req["args"])
        assert _canon(out) == want, f"line {i}: {req_text}"


@needs_bin
@pytest.mark.parametrize("charset", [None, "", "utf-8", "UTF-8", "utf8"])
def test_same_text_flag_off_and_on(monkeypatch, charset):
    def run():
        return [W._decode_body(body, charset) for body in SAMPLES]

    monkeypatch.delenv("STAGE2_RUST_BODY_RULES", raising=False)
    off = run()
    monkeypatch.setenv("STAGE2_RUST_BODY_RULES", "1")
    on = run()
    assert on == off


@needs_bin
def test_declined_charsets_stay_in_python(monkeypatch):
    monkeypatch.setenv("STAGE2_RUST_BODY_RULES", "1")
    monkeypatch.setattr(rust_body_rules, "decode", lambda *a, **k: (_ for _ in ()).throw(AssertionError("declined")))
    assert W._decode_body(b"\xe9", "latin-1") == "é"
    with pytest.raises(TypeError):
        W._decode_body(b"x", 5)
