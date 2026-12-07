"""Parity for the optional Rust parse_bool (UTILS_RUST_FEATURE_FLAGS, default off).

Goldens: utils_feature_flags/tests/fixtures/cases.txt (scripts/utils_feature_flags_golden.py).
The Python body is checked on every case; the Rust bin on a sample when it is built.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from src.utils import feature_flags as ff
from src.utils import rust_feature_flags

GOLDEN = Path(__file__).resolve().parents[2] / "utils_feature_flags" / "tests" / "fixtures" / "cases.txt"
CASES = [line.split("\t", 1) for line in GOLDEN.read_text(encoding="utf-8").splitlines()]
needs_bin = pytest.mark.skipif(rust_feature_flags.binary_path() is None, reason="utils_feature_flags binary not built")


def _canon(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"))


def test_flag_off_by_default(monkeypatch):
    monkeypatch.delenv("UTILS_RUST_FEATURE_FLAGS", raising=False)
    monkeypatch.setattr(rust_feature_flags, "call", lambda *a, **k: (_ for _ in ()).throw(AssertionError("no Rust")))
    assert ff.parse_bool("yes", False) is True
    assert ff.parse_bool("maybe", True) is True


def test_python_body_matches_goldens():
    for i, (req_text, want) in enumerate(CASES):
        req = json.loads(req_text)
        a = req["args"]
        assert _canon({"ok": True, "value": ff._parse_bool_py(a["value"], a["default"]), "error": None}) == want, f"line {i}"
    assert len(CASES) > 50


@needs_bin
def test_rust_bridge_matches_goldens(monkeypatch):
    monkeypatch.setenv("UTILS_RUST_FEATURE_FLAGS", "1")
    for i, (req_text, want) in enumerate(CASES):
        req = json.loads(req_text)
        assert _canon(rust_feature_flags.call(req["op"], req["args"])) == want, f"line {i}: {req_text}"


@needs_bin
def test_flag_on_routes_to_rust(monkeypatch):
    monkeypatch.setenv("UTILS_RUST_FEATURE_FLAGS", "1")
    assert ff.parse_bool(" ON ", False) is True
    assert ff.parse_bool("off", True) is False
    assert ff.parse_bool(1.0, True) is True
