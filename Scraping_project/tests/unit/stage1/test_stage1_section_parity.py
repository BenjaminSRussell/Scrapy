"""Parity for the optional Rust section classifier (STAGE1_RUST_SECTION_NOISE, default off).

Goldens: stage1_policy/tests/fixtures/section_urls.golden.txt (scripts/stage1_section_golden.py).
The Rust test checks the same goldens; this test runs the built bin when present.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from src.stage1 import rust_section_noise, section_noise

FIXTURES = Path(__file__).resolve().parents[3] / "stage1_policy" / "tests" / "fixtures"
URLS = [u for u in (FIXTURES / "section_urls.txt").read_text(encoding="utf-8").split("\n") if u]
GOLDEN = [json.loads(line) for line in (FIXTURES / "section_urls.golden.txt").read_text(encoding="utf-8").splitlines()]


def test_flag_off_keeps_python_path(monkeypatch):
    monkeypatch.delenv("STAGE1_RUST_SECTION_NOISE", raising=False)

    def boom(_urls):
        raise AssertionError("Rust must not run with STAGE1_RUST_SECTION_NOISE off")

    monkeypatch.setattr(rust_section_noise, "classify_many", boom)
    assert section_noise.looks_like_trap("https://a.edu/news/2021/03/story") is True


@pytest.mark.skipif(rust_section_noise._binary() is None, reason="section_noise binary not built")
def test_rust_matches_python_golden():
    rows = rust_section_noise.classify_many(URLS)
    assert rows == GOLDEN
    assert [r["section"] for r in rows] == [section_noise.section_of(u) for u in URLS]


@pytest.mark.skipif(rust_section_noise._binary() is None, reason="section_noise binary not built")
def test_flag_on_looks_like_trap_uses_rust(monkeypatch):
    monkeypatch.setenv("STAGE1_RUST_SECTION_NOISE", "1")
    for url, row in zip(URLS, GOLDEN):
        assert section_noise.looks_like_trap(url) == row["trap"], url
