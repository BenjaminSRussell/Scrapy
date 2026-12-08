"""Parity for the optional Rust stage2 claim token choice (STAGE2_RUST_CLAIM_RULES, default off).

Goldens: stage2_claim_rules/tests/fixtures/cases.txt (scripts/stage2_claim_rules_golden.py). A declined golden
(non-ASCII url_hash) is covered by the public-function test, which takes the Python path there.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from src.stage2 import rust_claim_rules
from src.stage2 import stage2_worker as W

GOLDEN = Path(__file__).resolve().parents[3] / "stage2_claim_rules" / "tests" / "fixtures" / "cases.txt"
CASES = [line.split("\t", 1) for line in GOLDEN.read_text(encoding="utf-8").splitlines()]
needs_bin = pytest.mark.skipif(rust_claim_rules.binary_path() is None, reason="stage2_claim_rules binary not built")


def _canon(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"))


def test_flag_off_by_default(monkeypatch):
    monkeypatch.delenv("STAGE2_RUST_CLAIM_RULES", raising=False)
    monkeypatch.setattr(rust_claim_rules, "call", lambda *a, **k: (_ for _ in ()).throw(AssertionError("no Rust")))
    assert W.stage2_claim_key("https://a/x", " h1 ") == W.STAGE2_CLAIM_PREFIX + "h1"
    assert W.stage2_claim_key("https://a/x", "") == W.STAGE2_CLAIM_PREFIX + "https://a/x"


def test_python_reference_matches_goldens():
    for i, (req_text, want) in enumerate(CASES):
        req = json.loads(req_text)
        a = req["args"]
        if a["url_hash"] is not None and not a["url_hash"].isascii():
            continue  # declined by Rust; covered by the public-function test below
        got = _canon({"ok": True, "value": W._claim_token_py(a["url"], a["url_hash"]), "error": None})
        assert got == want, f"line {i}: {req_text}"
    assert len(CASES) >= 40


@needs_bin
def test_rust_bridge_matches_goldens(monkeypatch):
    monkeypatch.setenv("STAGE2_RUST_CLAIM_RULES", "1")
    for i, (req_text, want) in enumerate(CASES):
        req = json.loads(req_text)
        out = rust_claim_rules.call(req["op"], req["args"])
        assert _canon(out) == want, f"line {i}: {req_text}"


@needs_bin
def test_public_function_same_flag_off_and_on(monkeypatch):
    pairs = [
        ("https://a.edu/x", "abc"), ("https://a.edu/x", " abc "), ("https://a.edu/x", ""),
        ("https://a.edu/x", None), ("https://a.edu/x", "é1"), ("é/p", "  "), ("x y", "a\x1cb"),
    ]

    def run():
        return [W.stage2_claim_key(u, h) for u, h in pairs]

    monkeypatch.delenv("STAGE2_RUST_CLAIM_RULES", raising=False)
    off = run()
    monkeypatch.setenv("STAGE2_RUST_CLAIM_RULES", "1")
    on = run()
    assert on == off
