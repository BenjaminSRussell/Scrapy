"""Parity for the optional Rust people extractor (STAGE2_RUST_PEOPLE, default off).

Goldens are the Python output (scripts/stage2_people_golden.py). The Rust test
(stage2_events/tests/people_parity.rs) checks the same goldens; this test runs the built binary when present.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from src.stage2 import intelligent_analyzer, rust_people

ROOT = Path(__file__).resolve().parents[3]
FIXTURES = ROOT / "tests" / "fixtures" / "people_directory"
GOLDENS = ROOT.parent / "stage2_events" / "tests" / "people_goldens"
URL = "https://uconn.edu/biology/people"
CASES = sorted(FIXTURES.glob("*.html"))


def test_flag_off_keeps_python_path(monkeypatch):
    monkeypatch.setenv("PEOPLE_DIRECTORY_PARSE_ENABLED", "1")
    monkeypatch.delenv("STAGE2_RUST_PEOPLE", raising=False)

    def boom(_html, _url):
        raise AssertionError("Rust must not run with STAGE2_RUST_PEOPLE off")

    monkeypatch.setattr(rust_people, "people_json", boom)
    html = (FIXTURES / "schema_person.html").read_text(encoding="utf-8")
    rows = intelligent_analyzer.people_records(html, URL)
    assert rows == json.loads((GOLDENS / "schema_person.people.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize("html_file", CASES, ids=lambda p: p.stem)
def test_rust_output_matches_python_golden(monkeypatch, html_file):
    if rust_people._binary() is None:
        pytest.skip("stage2_people binary not built (cargo build --release in stage2_events/)")
    monkeypatch.setenv("STAGE2_RUST_PEOPLE", "1")
    html = html_file.read_text(encoding="utf-8")
    golden = (GOLDENS / f"{html_file.stem}.people.json").read_text(encoding="utf-8")
    assert rust_people.people_json(html, URL) == golden
    assert intelligent_analyzer.people_records(html, URL) == json.loads(golden)
