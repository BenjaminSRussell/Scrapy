"""Regression (run-and-use pass, 2026-12-09): the Rust bridges reuse one process per binary.

Starting a process per call made the flag-on crawl minutes slower than flag-off (about 7 ms a call on Windows,
about 60,000 calls on a link-heavy page). These tests run the real helper binaries and check that a burst of
calls starts one process, that answers match the Python, and that a process killed mid-run is replaced.
Skipped when the release binaries are not built (set SCRAPY_RUST_BIN_DIR to their folder).
"""
import os
import time
from pathlib import Path

import pytest

from src.stage1.processors import url_extractor as ue
from src.utils import rust_line_process as lp
from src.utils import rust_url_extractor

BIN_DIR = Path(os.environ.get("SCRAPY_RUST_BIN_DIR", "D:/cargo-target/scrapy-run/release"))
EXTRACTOR = BIN_DIR / "stage1_url_extractor.exe"


@pytest.fixture
def extractor_bin(monkeypatch):
    if not EXTRACTOR.exists():
        pytest.skip("stage1_url_extractor release binary not built")
    monkeypatch.setenv("UTILS_URL_EXTRACTOR_BIN", str(EXTRACTOR))
    lp.shutdown()
    lp.spawns = 0
    yield EXTRACTOR
    lp.shutdown()


def test_burst_of_calls_starts_one_process(extractor_bin):
    for _ in range(300):
        assert rust_url_extractor.is_valid_components("http", "127.0.0.1:8781", ["127.0.0.1"]) is True
    assert lp.spawns == 1


def test_answers_match_python(extractor_bin):
    cases = [("http", "127.0.0.1:8781", ["127.0.0.1"]), ("https", "evil.test", ["uconn.edu"]), ("ftp", "x", [])]
    for scheme, netloc, allowed in cases:
        assert rust_url_extractor.is_valid_components(scheme, netloc, allowed) == ue._is_valid_components_py(
            scheme, netloc, allowed
        )


def test_killed_process_is_replaced(extractor_bin):
    assert rust_url_extractor.is_valid_components("http", "127.0.0.1:1", ["127.0.0.1"]) is True
    proc = lp._procs[str(EXTRACTOR)]
    proc.kill()
    proc.wait()
    assert rust_url_extractor.is_valid_components("http", "127.0.0.1:1", ["127.0.0.1"]) is True
    assert lp.spawns == 2


def test_burst_is_fast(extractor_bin):
    started = time.perf_counter()
    for i in range(300):
        rust_url_extractor.is_skipped_href(f"/page-{i}.html")
    elapsed = time.perf_counter() - started
    # Per-call processes took about 2 s for 300 calls here; one process takes a few milliseconds.
    assert elapsed < 1.0, f"300 bridge calls took {elapsed:.2f}s"
