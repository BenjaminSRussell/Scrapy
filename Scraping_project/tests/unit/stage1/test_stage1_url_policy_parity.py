"""Parity for the optional Rust URL policy rule matching and decide (STAGE1_RUST_URL_POLICY, default off).

Goldens: stage1_url_policy/tests/fixtures/url_policy_cases.txt (scripts/stage1_url_policy_golden.py).
Each line is ``<request>\t<response>``. The Python bodies are checked on every case; the Rust bin is
checked on a sample (one process per call) when it is built.
"""

from __future__ import annotations

import fnmatch as _fnmatch
import json
from pathlib import Path

import pytest

from src.stage1 import rust_url_policy
from src.stage1 import url_policy as up

GOLDEN = Path(__file__).resolve().parents[3] / "stage1_url_policy" / "tests" / "fixtures" / "url_policy_cases.txt"
CASES = [line.split("\t", 1) for line in GOLDEN.read_text(encoding="utf-8").splitlines()]
needs_bin = pytest.mark.skipif(rust_url_policy.binary_path() is None, reason="stage1_url_policy binary not built")


def _canon(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"))


def _python_response(req):
    a = req["args"]
    if req["op"] == "rule_matches":
        value = up._rule_matches_py(a["rule"], a["url"])
    else:
        d = up._decide_py(
            a["url"],
            yaml_allow=tuple(a["yaml_allow"]),
            yaml_block=tuple(a["yaml_block"]),
            redis_allow=frozenset(a["redis_allow"]),
            redis_block=frozenset(a["redis_block"]),
        )
        value = {"allowed": d.allowed, "reason": d.reason, "rule": d.rule}
    return _canon({"ok": True, "value": value, "error": None})


@pytest.fixture
def linux_fnmatch(monkeypatch):
    # Production runs on Linux, where fnmatch is case-sensitive; Windows fnmatch lowercases both sides.
    monkeypatch.setattr(up, "fnmatch", _fnmatch.fnmatchcase)


def test_flag_off_by_default(monkeypatch):
    monkeypatch.delenv("STAGE1_RUST_URL_POLICY", raising=False)
    monkeypatch.setattr(rust_url_policy, "call", lambda *a, **k: (_ for _ in ()).throw(AssertionError("no Rust")))
    assert up.rule_matches("example.edu", "https://www.example.edu/x") is True
    assert up.decide(
        "https://other.org/",
        yaml_allow=("example.edu",),
        yaml_block=(),
        redis_allow=frozenset(),
        redis_block=frozenset(),
    ).reason == "not_allowlisted"


def test_python_bodies_match_goldens(linux_fnmatch):
    for i, (req_text, want) in enumerate(CASES):
        req = json.loads(req_text)
        assert _python_response(req) == want, f"line {i}: {req_text}"
    assert len(CASES) > 900


@needs_bin
def test_rust_bridge_matches_sampled_goldens(monkeypatch):
    monkeypatch.setenv("STAGE1_RUST_URL_POLICY", "1")
    for i, (req_text, want) in enumerate(CASES[::7]):
        req = json.loads(req_text)
        resp = rust_url_policy.call(req["op"], req["args"])
        assert _canon(resp) == want, f"sample {i}: {req_text}"


@needs_bin
def test_flag_on_routes_to_rust(monkeypatch):
    monkeypatch.setenv("STAGE1_RUST_URL_POLICY", "1")
    assert up.rule_matches("/calendar", "https://x.edu/calendar/2024") is True
    assert up.rule_matches("/calendar", "https://x.edu/calendar-archive") is False
    d = up.decide(
        "https://evil.org/",
        yaml_allow=("example.edu",),
        yaml_block=(),
        redis_allow=frozenset(),
        redis_block=frozenset({"evil.org"}),
    )
    assert (d.allowed, d.reason, d.rule) == (False, "block", "evil.org")
