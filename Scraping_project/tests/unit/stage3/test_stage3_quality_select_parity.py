"""Parity for the optional Rust Stage 3 quality keep rule (STAGE3_RUST_QUALITY_SELECT, default off).

Goldens: stage3_quality_select/tests/fixtures/cases.txt (scripts/stage3_quality_select_golden.py).
The Stage 2 read sits behind ``Stage2Reader``; the fake below is an in-memory reader.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from src.stage3 import rust_quality_select
from src.stage3.stage3_worker import (
    STAGE2_TABLE,
    read_stage2_rows,
    select_quality_documents,
    select_quality_documents_py,
)

GOLDEN = Path(__file__).resolve().parents[3] / "stage3_quality_select" / "tests" / "fixtures" / "cases.txt"
CASES = [line.split("\t", 1) for line in GOLDEN.read_text(encoding="utf-8").splitlines()]
needs_bin = pytest.mark.skipif(rust_quality_select.binary_path() is None, reason="stage3_quality_select binary not built")

DOCS = [
    {"url_hash": "a", "text_content": "x", "is_low_quality": False},
    {"url_hash": "b", "text_content": "x", "is_low_quality": True},
    {"url_hash": "c", "text_content": "x", "is_low_quality": False, "is_massive_doc": True},
    {"url_hash": "d", "text_content": "x", "is_low_quality": False, "has_error": True},
    {"url_hash": "e", "text_content": "", "is_low_quality": False},
    {"url_hash": "f", "text_content": "x"},  # missing is_low_quality counts as low quality
    {"url_hash": "g", "text_content": "y", "is_low_quality": 0, "is_massive_doc": 0, "has_error": None},
]


class FakeReader:
    def __init__(self, rows):
        self.rows = rows
        self.tables = []

    def read(self, table):
        self.tables.append(table)
        return list(self.rows)


def _hashes(docs):
    return [d["url_hash"] for d in docs]


def test_flag_off_by_default(monkeypatch):
    monkeypatch.delenv("STAGE3_RUST_QUALITY_SELECT", raising=False)
    monkeypatch.setattr(rust_quality_select, "call", lambda *a, **k: (_ for _ in ()).throw(AssertionError("no Rust")))
    assert _hashes(select_quality_documents(DOCS)) == ["a", "g"]


def _doc_from_row(row):
    low, massive, error, has_text = row
    return {
        "is_low_quality": low,
        "is_massive_doc": massive,
        "has_error": error,
        "text_content": "text" if has_text else "",
        "url_hash": "h",
    }


def test_python_body_matches_goldens():
    for i, (req_text, want) in enumerate(CASES):
        req = json.loads(req_text)
        rows = req["args"]["rows"]
        docs = [_doc_from_row(r) for r in rows]
        kept = {id(d) for d in select_quality_documents_py(docs)}
        got = json.dumps({"ok": True, "value": [id(d) in kept for d in docs], "error": None}, sort_keys=True,
                         separators=(",", ":"))
        assert got == want, f"line {i}"
    assert len(CASES) >= 200


@needs_bin
def test_rust_bridge_matches_python_on_fixture_documents(monkeypatch):
    monkeypatch.setenv("STAGE3_RUST_QUALITY_SELECT", "1")
    assert _hashes(select_quality_documents(DOCS)) == _hashes(select_quality_documents_py(DOCS)) == ["a", "g"]


@needs_bin
def test_rust_bridge_matches_goldens(monkeypatch):
    monkeypatch.setenv("STAGE3_RUST_QUALITY_SELECT", "1")
    for i, (req_text, want) in enumerate(CASES):
        req = json.loads(req_text)
        out = rust_quality_select.call(req["op"], req["args"])
        got = json.dumps(out, sort_keys=True, separators=(",", ":"))
        assert got == want, f"line {i}: {req_text}"


def test_reader_fake_feeds_the_selection(monkeypatch):
    monkeypatch.delenv("STAGE3_RUST_QUALITY_SELECT", raising=False)
    reader = FakeReader(DOCS)
    rows = read_stage2_rows(reader)
    assert reader.tables == [STAGE2_TABLE]
    assert _hashes(select_quality_documents(rows)) == ["a", "g"]


@needs_bin
def test_reader_fake_same_flag_off_and_on(monkeypatch):
    monkeypatch.delenv("STAGE3_RUST_QUALITY_SELECT", raising=False)
    off = _hashes(select_quality_documents(read_stage2_rows(FakeReader(DOCS))))
    monkeypatch.setenv("STAGE3_RUST_QUALITY_SELECT", "1")
    on = _hashes(select_quality_documents(read_stage2_rows(FakeReader(DOCS))))
    assert on == off
