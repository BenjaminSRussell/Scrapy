"""Parity for the optional Rust crawl_profile admit_job decision (UTILS_RUST_CRAWL_QUOTA, default off).

Goldens: core_crawl_quota/tests/fixtures/cases.txt (scripts/core_crawl_quota_golden.py).
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from src.core import rust_crawl_quota as bridge
from src.core import crawl_profile as cp

GOLDEN = Path(__file__).resolve().parents[2] / "core_crawl_quota" / "tests" / "fixtures" / "cases.txt"
CASES = [line.split("\t", 1) for line in GOLDEN.read_text(encoding="utf-8").splitlines()]
needs_bin = pytest.mark.skipif(bridge.binary_path() is None, reason="core_crawl_quota binary not built")


def _canon(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"))


@needs_bin
def test_bridge_matches_goldens(monkeypatch):
    monkeypatch.setenv("UTILS_RUST_CRAWL_QUOTA", "1")
    for i, (req_text, want) in enumerate(CASES):
        req = json.loads(req_text)
        assert _canon(bridge.call(req["op"], req["args"])) == want, f"line {i}: {req_text}"
    assert len(CASES) > 100


def test_flag_on_routes_to_rust(monkeypatch):
    monkeypatch.setenv("UTILS_RUST_CRAWL_QUOTA", "1")
    profile = cp.CrawlProfile(profile_id="p1", max_concurrent_jobs=1, max_urls_per_day=10)
    cp.reset_quota_for_tests()
    first = cp.admit_job(profile, 4)
    assert first.holds_slot and first.urls_charged == 4
    with pytest.raises(cp.QuotaExceededError, match="max_concurrent_jobs"):
        cp.admit_job(profile, 1)
    first.release()
    cp.reset_quota_for_tests()

