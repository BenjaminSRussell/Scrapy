"""Parity for the optional Rust dedup key helpers (STAGE1_RUST_DEDUP_KEYS, default off).

Goldens: stage1_keys/tests/fixtures/keys_cases.txt (scripts/stage1_keys_golden.py).
Each line is ``<request>\t<response>``; this test runs the built bin when present.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from src.stage1 import discovery_dedup as dd
from src.stage1 import rust_dedup_keys

GOLDEN = Path(__file__).resolve().parents[3] / "stage1_keys" / "tests" / "fixtures" / "keys_cases.txt"
CASES = [line.split("\t", 1) for line in GOLDEN.read_text(encoding="utf-8").splitlines()]
needs_bin = pytest.mark.skipif(rust_dedup_keys._binary() is None, reason="stage1_keys binary not built")


def test_flag_off_keeps_python(monkeypatch):
    monkeypatch.delenv("STAGE1_RUST_DEDUP_KEYS", raising=False)
    monkeypatch.setattr(rust_dedup_keys, "call", lambda *a, **k: (_ for _ in ()).throw(AssertionError("no Rust")))
    assert dd.url_hash("https://a.edu/") == dd.url_hash("https://a.edu/")
    assert dd.site_key("WWW.Example.com") == "example.com"
    assert dd.mutex_key("https://a.edu/x", "j1") == "discovery_mutex:j1:a.edu"


@needs_bin
@pytest.mark.parametrize("req_text,want", CASES, ids=[str(i) for i in range(len(CASES))])
def test_rust_response_matches_golden(req_text, want):
    req = json.loads(req_text)
    resp = rust_dedup_keys.call(req["op"], req["args"])
    assert json.dumps(resp, sort_keys=True, separators=(",", ":")) == want


@needs_bin
def test_flag_on_keys_use_rust(monkeypatch):
    monkeypatch.setenv("STAGE1_RUST_DEDUP_KEYS", "1")
    assert dd.site_key("WWW.Example.com") == "example.com"
    assert dd.seen_claim_key("https://www.A.edu/p", "ab", "j1") == "seen:j1:a.edu:ab"
    with pytest.raises(ValueError, match="Invalid IPv6 URL"):
        dd.site_key("[x")
