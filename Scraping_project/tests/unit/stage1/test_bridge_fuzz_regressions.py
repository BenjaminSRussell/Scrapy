"""Regressions from the differential fuzz of the Rust bridges against Python (run-and-use pass 3, 2026-12-09).

Each case runs the Python function and, when the release binary is built, the Rust bridge, and checks that they
agree. The skipped-href check strips first (the Python function now does, as the Rust port and the golden contract
do). Binaries come from SCRAPY_RUST_BIN_DIR (default D:/cargo-target/scrapy-run/release).
"""
import os
from pathlib import Path

import pytest

from src.stage1 import discovery_dedup as dd
from src.stage1.processors import url_extractor as ue

BIN_DIR = Path(os.environ.get("SCRAPY_RUST_BIN_DIR", "D:/cargo-target/scrapy-run/release"))
HAVE_BINS = (BIN_DIR / "stage1_keys.exe").exists() and (BIN_DIR / "stage1_url_extractor.exe").exists()
needs_bins = pytest.mark.skipif(not HAVE_BINS, reason="stage1_keys / stage1_url_extractor binaries not built")


@pytest.fixture
def flags_on(monkeypatch):
    monkeypatch.setenv("STAGE1_RUST_DEDUP_KEYS", "1")
    monkeypatch.setenv("UTILS_RUST_URL_EXTRACTOR", "1")
    monkeypatch.setenv("STAGE1_KEYS_BIN", str(BIN_DIR / "stage1_keys.exe"))
    monkeypatch.setenv("UTILS_URL_EXTRACTOR_BIN", str(BIN_DIR / "stage1_url_extractor.exe"))


@pytest.mark.parametrize("href", [" ", "\t", " javascript:void(0)", "#", "", "mailto:a@b"])
def test_skipped_href_strips_before_checking(href):
    assert ue._is_skipped_href_py(href) is True


@needs_bins
@pytest.mark.parametrize("href", [" ", " javascript:x", "https://a.b/c", "JavaScript:x"])
def test_skipped_href_rust_matches_python(flags_on, href):
    assert ue._is_skipped_href(href) == ue._is_skipped_href_py(href)


@needs_bins
@pytest.mark.parametrize("site", [
    "http://[fe80::1%25eth0]:65536/a",
    "http://[fe80::1%eth0]/x",
])
def test_ipv6_zone_site_key_matches_python(flags_on, site, monkeypatch):
    monkeypatch.setenv("STAGE1_RUST_DEDUP_KEYS", "0")
    expected = dd.site_key(site)
    monkeypatch.setenv("STAGE1_RUST_DEDUP_KEYS", "1")
    assert dd.site_key(site) == expected


@needs_bins
@pytest.mark.parametrize("site", ["Https:///~u/a;b?x=1", "ftp:///x;y", "x+y:///a;b"])
def test_params_site_key_matches_python(flags_on, site, monkeypatch):
    monkeypatch.setenv("STAGE1_RUST_DEDUP_KEYS", "0")
    expected = dd.site_key(site)
    monkeypatch.setenv("STAGE1_RUST_DEDUP_KEYS", "1")
    assert dd.site_key(site) == expected
