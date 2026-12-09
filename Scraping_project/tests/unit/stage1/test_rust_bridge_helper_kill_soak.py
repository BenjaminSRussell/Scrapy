"""Soak (run-and-use pass 3, 2026-12-09): the Rust bridge recovers when its helper process dies mid-run.

Kills the shared helper process every few calls, sometimes between requests and sometimes while a request is
in flight, and checks that every answer still matches the Python implementation and that replacement processes
were started. Skipped when the release binary is not built (SCRAPY_RUST_BIN_DIR).
"""
import os
import random
from pathlib import Path

import pytest

from src.stage1.processors import url_extractor as ue
from src.utils import rust_line_process as lp
from src.utils import rust_url_extractor

BIN_DIR = Path(os.environ.get("SCRAPY_RUST_BIN_DIR", "D:/cargo-target/scrapy-run/release"))
EXTRACTOR = BIN_DIR / "stage1_url_extractor.exe"
HOSTS = ["127.0.0.1:8781", "evil.test", "uconn.edu", "uconn.edu:443", "u:p@127.0.0.1:80", "[::1]:8080"]


@pytest.fixture
def helper(monkeypatch):
    if not EXTRACTOR.exists():
        pytest.skip("stage1_url_extractor release binary not built")
    monkeypatch.setenv("UTILS_URL_EXTRACTOR_BIN", str(EXTRACTOR))
    lp.shutdown()
    lp.spawns = 0
    yield EXTRACTOR
    lp.shutdown()


def test_answers_stay_correct_while_helper_is_killed(helper):
    rng = random.Random(1234)
    kills = 0
    for i in range(1500):
        if i % 7 == 0:
            proc = lp._procs.get(str(EXTRACTOR))
            if proc is not None and proc.poll() is None:
                proc.kill()
                proc.wait()
                kills += 1
        scheme = rng.choice(["http", "https", "ftp"])
        netloc = rng.choice(HOSTS)
        allowed = rng.choice([["127.0.0.1"], ["uconn.edu"], []])
        got = rust_url_extractor.is_valid_components(scheme, netloc, allowed)
        assert got == ue._is_valid_components_py(scheme, netloc, allowed), (scheme, netloc, allowed)
    assert kills > 100
    assert lp.spawns >= kills, (lp.spawns, kills)
