"""Parity for the optional Rust normalize_domains and host_in_domains (UTILS_RUST_DISCOVERY_ALLOWLIST).

Goldens: utils_discovery_allowlist/tests/fixtures/cases.txt (scripts/utils_discovery_allowlist_golden.py).
The Python bodies are checked on every case; the Rust bin on a sample when it is built.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from src.utils import discovery_allowlist as da
from src.utils import rust_discovery_allowlist

GOLDEN = Path(__file__).resolve().parents[2] / "utils_discovery_allowlist" / "tests" / "fixtures" / "cases.txt"
CASES = [line.split("\t", 1) for line in GOLDEN.read_text(encoding="utf-8").splitlines()]
needs_bin = pytest.mark.skipif(rust_discovery_allowlist.binary_path() is None, reason="utils_discovery_allowlist binary not built")


def _canon(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"))


def _python_response(req):
    a = req["args"]
    if req["op"] == "normalize_domains":
        value = list(da._normalize_domains_py(a["domains"]))
    else:
        value = da._host_in_domains_py(a["host"], a["domains"])
    return _canon({"ok": True, "value": value, "error": None})


def test_flag_off_by_default(monkeypatch):
    monkeypatch.delenv("UTILS_RUST_DISCOVERY_ALLOWLIST", raising=False)
    monkeypatch.setattr(rust_discovery_allowlist, "call", lambda *a, **k: (_ for _ in ()).throw(AssertionError("no Rust")))
    assert da.normalize_domains(" UConn.EDU ") == ("uconn.edu",)
    assert da.host_in_domains("www.uconn.edu", ["uconn.edu"]) is True


def test_python_bodies_match_goldens():
    for i, (req_text, want) in enumerate(CASES):
        req = json.loads(req_text)
        assert _python_response(req) == want, f"line {i}: {req_text}"
    assert len(CASES) > 100


@needs_bin
def test_rust_bridge_matches_sampled_goldens(monkeypatch):
    monkeypatch.setenv("UTILS_RUST_DISCOVERY_ALLOWLIST", "1")
    for i, (req_text, want) in enumerate(CASES[::2]):
        req = json.loads(req_text)
        resp = rust_discovery_allowlist.call(req["op"], req["args"])
        assert _canon(resp) == want, f"sample {i}: {req_text}"


@needs_bin
def test_flag_on_routes_to_rust(monkeypatch):
    monkeypatch.setenv("UTILS_RUST_DISCOVERY_ALLOWLIST", "1")
    assert da.normalize_domains(["*.A.edu", ".a.edu", "b.edu"]) == ("a.edu", "b.edu")
    assert da.host_in_domains("uconn.edu.evil.com", ["uconn.edu"]) is False
    gen = (d for d in ["uconn.edu"])
    assert da.host_in_domains("x.uconn.edu", gen) is True
