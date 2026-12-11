"""Parity for the optional Rust truncate_text (STAGE3_RUST_TEXT_TRUNCATE, default off).

Goldens: stage3_text/tests/fixtures/truncate_cases.txt (scripts/stage3_text_golden.py). Each line is
``<request>\t<response>``; this test runs the built bin when present.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from src.utils import rust_stage3_text, text_truncate

GOLDEN = Path(__file__).resolve().parents[3] / "stage3_text" / "tests" / "fixtures" / "truncate_cases.txt"
CASES = [line.split("\t", 1) for line in GOLDEN.read_text(encoding="utf-8").splitlines()]
needs_bin = pytest.mark.skipif(rust_stage3_text._binary() is None, reason="stage3_text binary not built")


def test_flag_off_keeps_python_truncate(monkeypatch):
    monkeypatch.delenv("STAGE3_RUST_TEXT_TRUNCATE", raising=False)

    def boom(*_a, **_k):
        raise AssertionError("Rust must not run with STAGE3_RUST_TEXT_TRUNCATE off")

    monkeypatch.setattr(rust_stage3_text, "call", boom)
    assert text_truncate.truncate_text("One. Two. Three.", 12) == "One. Two."


@needs_bin
@pytest.mark.parametrize("req_text,want", CASES, ids=[str(i) for i in range(len(CASES))])
def test_rust_response_matches_golden(req_text, want):
    req = json.loads(req_text)
    resp = rust_stage3_text.call(req["op"], req["args"])
    assert json.dumps(resp, sort_keys=True, separators=(",", ":")) == want


@needs_bin
def test_flag_on_truncate_uses_rust(monkeypatch):
    monkeypatch.setenv("STAGE3_RUST_TEXT_TRUNCATE", "1")
    for req_text, _want in CASES[:40]:
        req = json.loads(req_text)
        a = req["args"]
        assert text_truncate.truncate_text(a["text"], a["limit"], ellipsis=a["ellipsis"], min_ratio=a["min_ratio"]) == json.loads(_want)["value"]


QUANT_GOLDEN = Path(__file__).resolve().parents[3] / "stage3_text" / "tests" / "fixtures" / "quantized_cases.txt"
QUANT_CASES = [line.split("	", 1) for line in QUANT_GOLDEN.read_text(encoding="utf-8").splitlines()]


@needs_bin
@pytest.mark.parametrize("req_text,want", QUANT_CASES, ids=[str(i) for i in range(len(QUANT_CASES))])
def test_quantized_rust_matches_golden(req_text, want):
    req = json.loads(req_text)
    resp = rust_stage3_text.call(req["op"], req["args"])
    assert json.dumps(resp, sort_keys=True, separators=(",", ":")) == want


def test_quantized_flag_off_keeps_python(monkeypatch):
    from src.stage3 import quantized_model

    monkeypatch.delenv("STAGE3_RUST_QUANTIZED", raising=False)
    monkeypatch.setattr(rust_stage3_text, "call", lambda *a, **k: (_ for _ in ()).throw(AssertionError("no Rust")))
    assert quantized_model.quantized_offline_summary("One. Two. Three.", max_chars=100) == "One. Two."


@needs_bin
def test_quantized_flag_on_uses_rust(monkeypatch):
    from src.stage3 import quantized_model

    monkeypatch.setenv("STAGE3_RUST_QUANTIZED", "1")
    for req_text, want in QUANT_CASES[:60]:
        a = json.loads(req_text)["args"]
        assert quantized_model.quantized_offline_summary(a["text"], max_chars=a["max_chars"]) == json.loads(want)["value"]
