"""Parity for the optional Rust watermark decision (UTILS_RUST_SITEMAP_WATERMARK, default off).

Goldens: stage1_sitemap_watermark/tests/fixtures/cases.txt (scripts/stage1_sitemap_watermark_golden.py).
"""

from __future__ import annotations

import json
import struct
from pathlib import Path

import pytest

from src.stage1 import sitemap_parser as sp
from src.utils import rust_sitemap_watermark

GOLDEN = Path(__file__).resolve().parents[2] / "stage1_sitemap_watermark" / "tests" / "fixtures" / "cases.txt"
CASES = [line.split("\t", 1) for line in GOLDEN.read_text(encoding="utf-8").splitlines()]
needs_bin = pytest.mark.skipif(
    rust_sitemap_watermark.binary_path() is None, reason="stage1_sitemap_watermark binary not built"
)


def _unpack(hex_bits):
    return struct.unpack(">d", bytes.fromhex(hex_bits))[0]


def _canon(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"))


class FakeClock:
    def __init__(self, t):
        self.t = t

    def __call__(self):
        return self.t


def _sequence(clock):
    """Entries recorded at t=1000, then checked at several times and lastmods."""
    wm = sp.LastmodWatermarks("Example.com", max_age_seconds=100.0, clock=clock)
    wm.record("http://e/a", 500.0)
    wm.record("http://e/b", 500.0)
    out = []
    for now, lastmod in [(1050.0, 500.0), (1050.0, 499.0), (1050.0, 501.0), (1100.0, 500.0),
                         (1100.5, 500.0), (1100.5, None), (1200.0, 500.0)]:
        clock.t = now
        out.append(wm.is_unchanged("http://e/a", lastmod))
    return out


def test_flag_off_by_default(monkeypatch):
    monkeypatch.delenv("UTILS_RUST_SITEMAP_WATERMARK", raising=False)
    monkeypatch.setattr(rust_sitemap_watermark, "call", lambda *a, **k: (_ for _ in ()).throw(AssertionError("no Rust")))
    assert _sequence(FakeClock(1000.0)) == [True, True, False, True, False, False, False]


def test_python_body_matches_goldens():
    for i, (req_text, want) in enumerate(CASES):
        args = json.loads(req_text)["args"]
        value = sp.watermark_unchanged_py(
            *(_unpack(args[k]) for k in ("lastmod", "stored_lastmod", "recorded_at", "now", "max_age"))
        )
        assert _canon({"ok": True, "value": value, "error": None}) == want, f"line {i}"
    assert len(CASES) > 500


@needs_bin
def test_rust_bridge_matches_goldens(monkeypatch):
    monkeypatch.setenv("UTILS_RUST_SITEMAP_WATERMARK", "1")
    for i, (req_text, want) in enumerate(CASES):
        req = json.loads(req_text)
        assert _canon(rust_sitemap_watermark.call(req["op"], req["args"])) == want, f"line {i}: {req_text}"


@needs_bin
def test_watermark_sequence_same_flag_off_and_on(monkeypatch):
    monkeypatch.delenv("UTILS_RUST_SITEMAP_WATERMARK", raising=False)
    off = _sequence(FakeClock(1000.0))
    monkeypatch.setenv("UTILS_RUST_SITEMAP_WATERMARK", "1")
    on = _sequence(FakeClock(1000.0))
    assert on == off
