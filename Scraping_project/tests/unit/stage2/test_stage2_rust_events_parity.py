"""Parity for the optional Rust events extractor (STAGE2_RUST_EVENTS, default off).

Goldens are the Python output (scripts/stage2_events_golden.py). The Rust tests check the same
files (cargo test in stage2_events/). This test runs the built binary when it is present.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from src.stage2 import intelligent_analyzer, rust_events

FIXTURES = Path(__file__).resolve().parents[3].parent / "stage2_events" / "tests" / "fixtures"
CASES = sorted(FIXTURES.glob("*.html"))


def _golden(html_file: Path) -> str:
    return html_file.with_suffix(".events.json").read_text(encoding="utf-8")


def test_flag_off_keeps_python_path(monkeypatch):
    monkeypatch.setenv("STAGE2_EVENT_EXTRACT_ENABLED", "1")
    monkeypatch.delenv("STAGE2_RUST_EVENTS", raising=False)

    def boom(_html):
        raise AssertionError("Rust must not run with STAGE2_RUST_EVENTS off")

    monkeypatch.setattr(rust_events, "events_json", boom)
    html = CASES[0].read_text(encoding="utf-8")
    assert intelligent_analyzer.events_json_field(html) == _golden(CASES[0])


@pytest.mark.parametrize("html_file", CASES, ids=lambda p: p.stem)
def test_rust_output_matches_python_golden(monkeypatch, html_file):
    binary = rust_events._binary()
    if binary is None:
        pytest.skip("stage2_events binary not built (cargo build --release in stage2_events/)")
    monkeypatch.setenv("STAGE2_EVENT_EXTRACT_ENABLED", "1")
    monkeypatch.setenv("STAGE2_RUST_EVENTS", "1")
    html = html_file.read_text(encoding="utf-8")
    assert intelligent_analyzer.events_json_field(html) == _golden(html_file)
