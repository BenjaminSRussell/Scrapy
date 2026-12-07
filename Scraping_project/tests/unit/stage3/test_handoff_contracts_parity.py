"""Parity for the optional Rust handoff contracts (STAGE3_RUST_CHUNK_HANDOFF, STAGE1_RUST_JS_QUEUE; default off).

Goldens: handoff_contracts/tests/fixtures/handoff_cases.txt (scripts/handoff_contracts_golden.py).
Each line is ``<request>\t<response>``; this test runs the built bin when present.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from src.common import rust_handoff_contracts as rust
from src.stage1 import js_queue
from src.stage3 import chunk_handoff
from src.stage3.chunk_handoff import ChunkHandoffError

GOLDEN = Path(__file__).resolve().parents[3] / "handoff_contracts" / "tests" / "fixtures" / "handoff_cases.txt"
CASES = [line.split("\t", 1) for line in GOLDEN.read_text(encoding="utf-8").splitlines()]
needs_bin = pytest.mark.skipif(rust._binary() is None, reason="handoff_contracts binary not built")


def test_flag_off_keeps_python_validator(monkeypatch):
    monkeypatch.delenv("STAGE3_RUST_CHUNK_HANDOFF", raising=False)

    def boom(*_a, **_k):
        raise AssertionError("Rust must not run with STAGE3_RUST_CHUNK_HANDOFF off")

    monkeypatch.setattr(rust, "call", boom)
    payload = {"schema_version": 1, "source_url": "https://a.edu", "source_url_hash": "h", "chunks": []}
    assert chunk_handoff.validate_handoff(payload)["chunks"] == []


def test_flag_off_keeps_python_js_queue(monkeypatch):
    monkeypatch.delenv("STAGE1_RUST_JS_QUEUE", raising=False)
    monkeypatch.setattr(rust, "call", lambda *a, **k: (_ for _ in ()).throw(AssertionError("no Rust")))
    assert js_queue.js_spider_enabled({"stage1.enable_js_spider": "0"}, enabled=None) is False


@needs_bin
@pytest.mark.parametrize("req_text,want", CASES, ids=[str(i) for i in range(len(CASES))])
def test_rust_response_matches_golden(req_text, want):
    req = json.loads(req_text)
    resp = rust.call(req["op"], req["args"])
    assert json.dumps(resp, sort_keys=True, separators=(",", ":")) == want


@needs_bin
def test_flag_on_validate_raises_python_message(monkeypatch):
    monkeypatch.setenv("STAGE3_RUST_CHUNK_HANDOFF", "1")
    bad = {"schema_version": 2, "source_url": "x", "source_url_hash": "y", "chunks": []}
    with pytest.raises(ChunkHandoffError, match="unsupported schema_version 2; expected 1"):
        chunk_handoff.validate_handoff(bad)


@needs_bin
def test_flag_on_js_queue_uses_rust(monkeypatch):
    monkeypatch.setenv("STAGE1_RUST_JS_QUEUE", "1")
    monkeypatch.delenv("ENABLE_JS_SPIDER", raising=False)
    assert js_queue.js_spider_enabled({"stages.stage1.enable_js_spider": "no"}, enabled=None) is False
    assert js_queue.js_spider_enabled({}, enabled=None) is True
