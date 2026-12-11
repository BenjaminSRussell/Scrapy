"""Parity for the optional Rust _visible_words (UTILS_RUST_SOFT_BAN, default off).

Goldens: utils_soft_ban/tests/fixtures/cases.txt (scripts/utils_soft_ban_golden.py).
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from src.utils import rust_soft_ban
from src.utils import soft_ban as sb

GOLDEN = Path(__file__).resolve().parents[2] / "utils_soft_ban" / "tests" / "fixtures" / "cases.txt"
CASES = [line.split("\t", 1) for line in GOLDEN.read_text(encoding="utf-8").splitlines()]
needs_bin = pytest.mark.skipif(rust_soft_ban.binary_path() is None, reason="utils_soft_ban binary not built")


def _canon(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"))


def test_flag_off_by_default(monkeypatch):
    monkeypatch.delenv("UTILS_RUST_SOFT_BAN", raising=False)
    monkeypatch.setattr(rust_soft_ban, "call", lambda *a, **k: (_ for _ in ()).throw(AssertionError("no Rust")))
    assert sb._visible_words("<p>one two</p>") == 2


def test_python_body_matches_goldens():
    for i, (req_text, want) in enumerate(CASES):
        html = json.loads(req_text)["args"]["html"]
        assert _canon({"ok": True, "value": sb._visible_words_py(html), "error": None}) == want, f"line {i}"
    assert len(CASES) > 200


@needs_bin
def test_rust_bridge_matches_goldens(monkeypatch):
    monkeypatch.setenv("UTILS_RUST_SOFT_BAN", "1")
    for i, (req_text, want) in enumerate(CASES):
        req = json.loads(req_text)
        assert _canon(rust_soft_ban.call(req["op"], req["args"])) == want, f"line {i}: {req_text}"


@needs_bin
def test_flag_on_routes_to_rust(monkeypatch):
    monkeypatch.setenv("UTILS_RUST_SOFT_BAN", "1")
    assert sb._visible_words("<SCRIPT>var x=1;</SCRIPT> visible words here") == 3
