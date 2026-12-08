"""Parity for the optional Rust probe parsing (UTILS_RUST_PROBE_PARSE, default off).

Goldens: utils_probe_parse/tests/fixtures/cases.txt (scripts/utils_probe_parse_golden.py).
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from src.utils import probe, rust_probe_parse

GOLDEN = Path(__file__).resolve().parents[2] / "utils_probe_parse" / "tests" / "fixtures" / "cases.txt"
CASES = [line.split("\t", 1) for line in GOLDEN.read_text(encoding="utf-8").splitlines()]
needs_bin = pytest.mark.skipif(rust_probe_parse.binary_path() is None, reason="utils_probe_parse binary not built")


def _canon(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"))


def _py(op, args):
    if op == "tcp_deps":
        return [list(t) for t in probe._tcp_deps_py(args["value"])]
    fn = probe._stat_state_py if op == "state" else probe._stat_ppid_py
    try:
        return {"ok": True, "value": fn(args["stat"]), "error": None}
    except (IndexError, ValueError):
        return {"ok": False, "value": None, "error": "invalid"}


def test_flag_off_by_default(monkeypatch):
    monkeypatch.delenv("UTILS_RUST_PROBE_PARSE", raising=False)
    monkeypatch.setattr(rust_probe_parse, "call", lambda *a, **k: (_ for _ in ()).throw(AssertionError("no Rust")))
    assert probe._stat_state("1 (python) S 0 1") == "S"
    assert probe._stat_ppid("42 (a (b) c) R 7 42") == 7
    assert probe._tcp_triples("a:1, b:2,") == [("a:1", "a", "1"), ("b:2", "b", "2")]


def test_python_bodies_match_goldens():
    for i, (req_text, want) in enumerate(CASES):
        req = json.loads(req_text)
        if req["op"] == "tcp_deps":
            assert _canon({"ok": True, "value": _py("tcp_deps", req["args"]), "error": None}) == want, f"line {i}"
        else:
            assert _canon(_py(req["op"], req["args"])) == want, f"line {i}: {req_text}"
    assert len(CASES) > 100


@needs_bin
def test_rust_bridge_matches_goldens(monkeypatch):
    monkeypatch.setenv("UTILS_RUST_PROBE_PARSE", "1")
    for i, (req_text, want) in enumerate(CASES):
        req = json.loads(req_text)
        try:
            got = rust_probe_parse.call(req["op"], req["args"])
        except RuntimeError:
            got = {"ok": False, "value": None, "error": "invalid"}
        assert _canon(got) == want, f"line {i}: {req_text}"


@needs_bin
def test_malformed_stat_still_raises_with_flag_on(monkeypatch):
    # Rust reports the bad line, the Python fallback runs and raises as it always has.
    monkeypatch.setenv("UTILS_RUST_PROBE_PARSE", "1")
    with pytest.raises(IndexError):
        probe._stat_state("9 (no paren")


@needs_bin
def test_probe_decisions_same_flag_off_and_on(monkeypatch):
    stat_lines = ["1 (python) S 0 1", "42 (a (b) c) R 7 42", "5 (x) Z 3"]
    values = ["a:1, b:2,", "h:80,,  x:", "noport"]
    monkeypatch.delenv("UTILS_RUST_PROBE_PARSE", raising=False)
    off = ([probe._stat_state(s) for s in stat_lines], [probe._stat_ppid(s) for s in stat_lines],
           [probe._tcp_triples(v) for v in values])
    monkeypatch.setenv("UTILS_RUST_PROBE_PARSE", "1")
    on = ([probe._stat_state(s) for s in stat_lines], [probe._stat_ppid(s) for s in stat_lines],
          [probe._tcp_triples(v) for v in values])
    assert on == off
