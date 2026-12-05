"""Rust stage2_analysis must match IntelligentAnalyzer._analyze_html metrics.

Covers text extraction, counts, ratio, quality score and pdf links on fixture
HTML. Skipped without cargo. Malformed-HTML recovery differs between html5ever
and html.parser and is NOT covered (see PR).
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
CRATE = ROOT / "stage2_analysis"
FIXTURE = ROOT / "tests" / "fixtures" / "stage2_analysis_html.jsonl"

pytestmark = pytest.mark.skipif(shutil.which("cargo") is None, reason="cargo not installed")


def _records() -> list[dict]:
    return [json.loads(line) for line in FIXTURE.read_text(encoding="utf-8").splitlines() if line.strip()]


@pytest.fixture(scope="module")
def rust_rows() -> dict[str, dict]:
    proc = subprocess.run(
        ["cargo", "run", "--quiet", "--release", "--manifest-path", str(CRATE / "Cargo.toml")],
        input=FIXTURE.read_text(encoding="utf-8"),
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=900,
    )
    assert proc.returncode == 0, proc.stderr
    return {r["id"]: r["metrics"] for r in map(json.loads, proc.stdout.splitlines()) if r}


def _python_record(html: str) -> dict:
    from src.stage2.intelligent_analyzer import IntelligentAnalyzer

    analyzer = IntelligentAnalyzer(client=object(), delta=object())
    analyzer._extract_keywords = lambda text, is_heavy: []  # not part of the Rust slice
    analyzer._route_to_stage4 = lambda *a, **k: None
    return analyzer._analyze_html("http://x.test/", html, False)


@pytest.mark.parametrize("rec", _records(), ids=lambda r: r["id"])
def test_metrics_match_python(rec, rust_rows):
    py = _python_record(rec["html"])
    rs = rust_rows[rec["id"]]
    assert rs["word_count"] == py["word_count"]
    assert rs["content_length"] == py["content_length"]
    assert rs["html_length"] == py["html_length"]
    assert rs["text_to_html_ratio"] == py["text_to_html_ratio"]
    assert rs["quality_score"] == py["quality_score"]
    assert rs["pdf_links"][:10] == py["pdf_links"]
    if not py["is_low_quality"]:
        assert rs["text"][:10000] == py["text_extracted"]


def test_worker_rust_flag_matches_python(monkeypatch, rust_rows):
    from src.stage2 import rust_analysis

    exe = CRATE / "target" / "release" / ("stage2_analysis.exe" if os.name == "nt" else "stage2_analysis")
    monkeypatch.setenv("STAGE2_RUST_ANALYSIS_BIN", str(exe))
    monkeypatch.setattr(rust_analysis, "_disabled", False)
    base = {r["id"]: _python_record(r["html"]) for r in _records()}
    monkeypatch.setenv("STAGE2_RUST_ANALYSIS", "1")
    for rec in _records():
        got = _python_record(rec["html"])
        for key in ("word_count", "content_length", "html_length", "text_to_html_ratio", "quality_score", "pdf_links", "has_pdf", "text_extracted", "is_low_quality"):
            assert got[key] == base[rec["id"]][key], (rec["id"], key)
    assert rust_analysis._proc is not None
    rust_analysis._disable("test done")
