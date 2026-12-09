"""Regression (run-and-use pass, 2026-12-09): the Rust bridge helpers used per link are memoised.

The Rust bridge starts a process per call (~5 ms on Windows). A 20,000-link page made about 60,000 calls and the
flag-on crawl timed out where the flag-off crawl finished. Repeated inputs must not start the binary again.
"""
import pytest

from src.stage1.processors import url_extractor as ue
from src.utils import rust_url_extractor


@pytest.fixture
def counting_bridge(monkeypatch):
    calls = {"valid": 0, "skip": 0, "trim": 0}

    def valid(scheme, netloc, allowed):
        calls["valid"] += 1
        return ue._is_valid_components_py(scheme, netloc, list(allowed))

    def skip(url):
        calls["skip"] += 1
        return ue._is_skipped_href_py(url)

    def trim(matched):
        calls["trim"] += 1
        return matched

    monkeypatch.setenv("UTILS_RUST_URL_EXTRACTOR", "1")
    monkeypatch.setattr(rust_url_extractor, "is_valid_components", valid)
    monkeypatch.setattr(rust_url_extractor, "is_skipped_href", skip)
    monkeypatch.setattr(rust_url_extractor, "trim_match", trim)
    for helper in (ue._rust_is_valid_components, ue._rust_is_skipped_href, ue._rust_trim_match):
        helper.cache_clear()
    yield calls
    for helper in (ue._rust_is_valid_components, ue._rust_is_skipped_href, ue._rust_trim_match):
        helper.cache_clear()


def test_repeated_host_checks_start_the_binary_once(counting_bridge):
    for _ in range(1000):
        assert ue._is_valid_components("http", "127.0.0.1:8781", ["127.0.0.1"]) is True
    assert counting_bridge["valid"] == 1


def test_memoised_results_match_python(counting_bridge):
    cases = [("http", "127.0.0.1:8781", ["127.0.0.1"]), ("https", "evil.test", ["uconn.edu"]), ("ftp", "x", [])]
    for scheme, netloc, allowed in cases:
        assert ue._is_valid_components(scheme, netloc, allowed) == ue._is_valid_components_py(scheme, netloc, allowed)


def test_skipped_href_is_memoised(counting_bridge):
    for _ in range(500):
        ue._is_skipped_href("javascript:void(0)")
    assert counting_bridge["skip"] == 1
