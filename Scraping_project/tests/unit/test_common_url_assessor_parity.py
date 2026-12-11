"""Parity for the optional Rust url_value_assessor decisions (UTILS_RUST_URL_ASSESSOR, default off).

Goldens: common_url_assessor/tests/fixtures/cases.txt (scripts/common_url_assessor_golden.py).
"""

from __future__ import annotations

import json
import struct
from pathlib import Path

import pytest

from src.common import url_value_assessor as uva
from src.utils import rust_url_assessor

GOLDEN = Path(__file__).resolve().parents[2] / "common_url_assessor" / "tests" / "fixtures" / "cases.txt"
CASES = [line.split("\t", 1) for line in GOLDEN.read_text(encoding="utf-8").splitlines()]
needs_bin = pytest.mark.skipif(rust_url_assessor.binary_path() is None, reason="common_url_assessor binary not built")
ASSESSOR = uva.URLValueAssessor(use_historical_data=False)


def _canon(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"))


def _unhex(h):
    return struct.unpack(">d", bytes.fromhex(h))[0]


def _py(op, args):
    if op == "host_suffix_is":
        return uva._host_suffix_is(args["host"], args["tld"])
    if op == "domain_base_score":
        return uva._domain_base_score_py(args["domain"])
    if op == "js_requirement":
        return ASSESSOR._assess_js_requirement_py(args["url"], _unhex(args["js_confidence"]))
    if op == "recommend_spider":
        return ASSESSOR._recommend_spider_py(args["url"], _unhex(args["js_confidence"]), 50)
    raise KeyError(op)


def test_flag_off_by_default(monkeypatch):
    monkeypatch.delenv("UTILS_RUST_URL_ASSESSOR", raising=False)
    monkeypatch.setattr(rust_url_assessor, "call", lambda *a, **k: (_ for _ in ()).throw(AssertionError("no Rust")))
    assert ASSESSOR._recommend_spider("https://x.example/tag/a", 0.0, 50) == "depth"
    assert uva._domain_base_score("a.b.c.d.example.edu") == 5


def test_python_bodies_match_goldens():
    for i, (req_text, want) in enumerate(CASES):
        req = json.loads(req_text)
        assert _canon({"ok": True, "value": _py(req["op"], req["args"]), "error": None}) == want, f"line {i}"
    assert len(CASES) > 1000


@needs_bin
def test_rust_bridge_matches_goldens(monkeypatch):
    monkeypatch.setenv("UTILS_RUST_URL_ASSESSOR", "1")
    for i, (req_text, want) in enumerate(CASES):
        req = json.loads(req_text)
        assert _canon(rust_url_assessor.call(req["op"], req["args"])) == want, f"line {i}: {req_text}"


@needs_bin
def test_assess_url_same_flag_off_and_on(monkeypatch):
    urls = [
        ("https://news.bbc.example.edu/app/a/b", 0.0, 0),
        ("https://x.example.gov/tag/archive/x.pdf?id=3", 0.8, 2),
        ("http://a.b.c.d.e.example.com/#/route", 0.3, 6),
        ("https://plain.example.org/about/", 0.0, 1),
    ]
    monkeypatch.delenv("UTILS_RUST_URL_ASSESSOR", raising=False)
    off = [ASSESSOR.assess_url(u, depth=d, js_confidence=c) for u, c, d in urls]
    monkeypatch.setenv("UTILS_RUST_URL_ASSESSOR", "1")
    on = [ASSESSOR.assess_url(u, depth=d, js_confidence=c) for u, c, d in urls]
    assert [(a.value_score, a.recommended_spider, a.reasons) for a in on] == [
        (a.value_score, a.recommended_spider, a.reasons) for a in off
    ]
