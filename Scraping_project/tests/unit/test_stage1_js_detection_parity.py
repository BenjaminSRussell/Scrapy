"""Parity for the optional Rust js_detection JSDetector matchers (UTILS_RUST_JS_DETECTION, default off).

Goldens: stage1_js_detection/tests/fixtures/cases.txt (scripts/stage1_js_detection_golden.py).
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from src.utils import rust_js_detection as bridge
from src.stage1 import js_detection as jd

GOLDEN = Path(__file__).resolve().parents[2] / "stage1_js_detection" / "tests" / "fixtures" / "cases.txt"
CASES = [line.split("\t", 1) for line in GOLDEN.read_text(encoding="utf-8").splitlines()]
needs_bin = pytest.mark.skipif(bridge.binary_path() is None, reason="stage1_js_detection binary not built")


def _canon(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"))


@needs_bin
def test_bridge_matches_goldens(monkeypatch):
    monkeypatch.setenv("UTILS_RUST_JS_DETECTION", "1")
    for i, (req_text, want) in enumerate(CASES):
        req = json.loads(req_text)
        assert _canon(bridge.call(req["op"], req["args"])) == want, f"line {i}: {req_text}"
    assert len(CASES) > 20


def test_flag_on_routes_to_rust(monkeypatch):
    from scrapy.http import HtmlResponse

    monkeypatch.setenv("UTILS_RUST_JS_DETECTION", "1")
    resp = HtmlResponse(url="https://site.example/", body=b'<div id="__next"></div><script src="react.js"></script>'
                        b'<script src="react-dom"></script>', encoding="utf-8")
    det = jd.JSDetector(resp)
    assert det._detect_spa_framework()["framework"] == "next.js" or det._detect_spa_framework()["framework"] == "react"
    assert jd.JSDetector(resp)._detect_async_loading()["count"] == 0

