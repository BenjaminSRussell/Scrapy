"""Parity for the optional Rust pure rules in src/utils/redis.py (UTILS_RUST_REDIS_RULES, default off).

Goldens: utils_redis_rules/tests/fixtures/cases.txt (scripts/utils_redis_rules_golden.py). Non-ASCII inputs are
declined by Rust (value null) and keep the Python path, so the flag-on checks below compare only through the
public functions, which fall back for those inputs.
"""

from __future__ import annotations

import itertools
import json
from pathlib import Path

import pytest

from src.utils import redis as R
from src.utils import rust_redis_rules

GOLDEN = Path(__file__).resolve().parents[2] / "utils_redis_rules" / "tests" / "fixtures" / "cases.txt"
CASES = [line.split("\t", 1) for line in GOLDEN.read_text(encoding="utf-8").splitlines()]
needs_bin = pytest.mark.skipif(rust_redis_rules.binary_path() is None, reason="utils_redis_rules binary not built")


def _canon(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"))


def _python_value(req):
    op, a = req["op"], req["args"]
    if op == "site_id_ok":
        return bool(R._site_id_ok_py(a["candidate"])) if a["candidate"].isascii() else None
    if op == "shed_or_block":
        return R._shed_or_block_py(a["shed_mode"], a["low_priority"], a["exhausted"])
    raise KeyError(op)


def _circuit_py(name, host):
    import hashlib

    digest = hashlib.sha256(f"{name}\0{host}".encode()).hexdigest()
    return f"cbstate:{digest}", f"cbfail:{digest}"


def test_flag_off_by_default(monkeypatch):
    monkeypatch.delenv("UTILS_RUST_REDIS_RULES", raising=False)
    monkeypatch.setattr(rust_redis_rules, "call", lambda *a, **k: (_ for _ in ()).throw(AssertionError("no Rust")))
    assert R._shed_or_block(True, True, False) == "shed"
    assert R._shed_or_block(False, True, False) == "block"
    assert R._shed_or_block(False, False, True) == "shed"
    assert R._site_id_ok("x.y") is True and R._site_id_ok("-x") is False


def test_python_reference_matches_goldens():
    for i, (req_text, want) in enumerate(CASES):
        req = json.loads(req_text)
        op = req["op"]
        if op == "site_id_ok" and not req["args"]["candidate"].isascii():
            continue  # declined by Rust; covered by the public-function test below
        if op == "seen_set_key":
            continue  # covered through the public function below
        if op == "circuit_keys":
            got = _canon({"ok": True, "value": list(_circuit_py(req["args"]["name"], req["args"]["host"])),
                          "error": None})
        else:
            got = _canon({"ok": True, "value": _python_value(req), "error": None})
        assert got == want, f"line {i}: {req_text}"
    assert len(CASES) >= 84


@needs_bin
def test_rust_bridge_matches_goldens(monkeypatch):
    monkeypatch.setenv("UTILS_RUST_REDIS_RULES", "1")
    for i, (req_text, want) in enumerate(CASES):
        req = json.loads(req_text)
        out = rust_redis_rules.call(req["op"], req["args"])
        assert _canon(out) == want, f"line {i}: {req_text}"


@needs_bin
def test_public_functions_same_flag_off_and_on(monkeypatch):
    sites = ["default", "x.y", "Z9", "-x", "a b", "a" * 128, "a" * 129, ""]
    prefixes = ["seen", "scout", "a:b", "p\nq", "x"]

    def run():
        out = []
        for s in sites:
            try:
                out.append(("site", R._site_id_ok(s)))
            except ValueError:
                out.append(("site", "err"))
        for shed, low, ex in itertools.product([False, True], repeat=3):
            out.append(("shed", R._shed_or_block(shed, low, ex)))
        for name, host in [("stage2:x", "::1"), ("nm", "h")]:
            out.append(("circuit", R._shared_circuit_keys(name, host)))
        for site, prefix in itertools.product(["default", "x.y"], prefixes):
            try:
                out.append(("seen", R.seen_set_key(key_prefix=prefix, site_id=site)))
            except ValueError as exc:
                out.append(("seen", str(exc)))
        return out

    monkeypatch.delenv("UTILS_RUST_REDIS_RULES", raising=False)
    off = run()
    monkeypatch.setenv("UTILS_RUST_REDIS_RULES", "1")
    on = run()
    assert on == off
