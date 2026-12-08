"""Parity for the optional Rust url_extractor rules (UTILS_RUST_URL_EXTRACTOR, default off).

Goldens: stage1_url_extractor/tests/fixtures/cases.txt (scripts/stage1_url_extractor_golden.py).
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from src.stage1.processors import url_extractor as ue
from src.utils import rust_url_extractor

GOLDEN = Path(__file__).resolve().parents[2] / "stage1_url_extractor" / "tests" / "fixtures" / "cases.txt"
CASES = [line.split("\t", 1) for line in GOLDEN.read_text(encoding="utf-8").splitlines()]
needs_bin = pytest.mark.skipif(rust_url_extractor.binary_path() is None, reason="stage1_url_extractor binary not built")
EXT = ue.URLExtractor("https://example.com/", [], heuristics=None)


def _canon(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"))


def _py(op, args):
    if op == "is_likely_template":
        return EXT._is_likely_template(args["url"])
    if op == "looks_like_url":
        return ue.URLExtractor._looks_like_url(args["decoded"])
    if op == "trim_match":
        return ue._trim_regex_match_py(args["match"])
    if op == "is_skipped_href":
        return ue._is_skipped_href_py(args["url"].strip())
    if op == "is_valid_components":
        return ue._is_valid_components_py(args["scheme"], args["netloc"], args["allowed_domains"])
    raise KeyError(op)


def test_flag_off_by_default(monkeypatch):
    monkeypatch.delenv("UTILS_RUST_URL_EXTRACTOR", raising=False)
    monkeypatch.setattr(rust_url_extractor, "call", lambda *a, **k: (_ for _ in ()).throw(AssertionError("no Rust")))
    assert ue._trim_regex_match("example.edu/a).") == "https://example.edu/a"
    assert EXT._is_likely_template("https://x/{id}") is True


def test_python_bodies_match_goldens():
    for i, (req_text, want) in enumerate(CASES):
        req = json.loads(req_text)
        assert _canon({"ok": True, "value": _py(req["op"], req["args"]), "error": None}) == want, f"line {i}"
    assert len(CASES) > 300


@needs_bin
def test_rust_bridge_matches_goldens(monkeypatch):
    monkeypatch.setenv("UTILS_RUST_URL_EXTRACTOR", "1")
    for i, (req_text, want) in enumerate(CASES):
        req = json.loads(req_text)
        assert _canon(rust_url_extractor.call(req["op"], req["args"])) == want, f"line {i}: {req_text}"


@needs_bin
def test_extraction_same_flag_off_and_on(monkeypatch):
    html = (
        b"<html><body><a href='/research/x'>r</a><a href='javascript:void(0)'>j</a>"
        b"<a href='https://example.edu/a)'>e</a><a href='mailto:a@b'>m</a></body></html>"
    )
    from scrapy.http import HtmlResponse

    resp = HtmlResponse(url="https://example.edu/start", body=html, encoding="utf-8")
    text = "see example.edu/a). and https://x.example.edu/b, plus www.example.edu/c)"

    def run():
        e = ue.URLExtractor("https://example.edu/", ["example.edu"], heuristics=None)
        found = sorted(e.discover_all_urls(resp))
        return found, [u for u in e._regex_urls(text)], e._is_valid_url("https://example.com/a")

    monkeypatch.delenv("UTILS_RUST_URL_EXTRACTOR", raising=False)
    off = run()
    monkeypatch.setenv("UTILS_RUST_URL_EXTRACTOR", "1")
    on = run()
    assert on == off
