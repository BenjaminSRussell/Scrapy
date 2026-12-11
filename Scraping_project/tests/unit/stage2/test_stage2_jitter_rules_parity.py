"""Parity for the optional Rust jitter formula of jittered_idle_seconds (STAGE2_RUST_JITTER_RULES, default off).

Goldens: stage2_jitter_rules/tests/fixtures/cases.txt (scripts/stage2_jitter_rules_golden.py).
"""

from __future__ import annotations

import json
import math
import random
import struct
from pathlib import Path

import pytest

from src.stage2 import rust_jitter_rules
from src.stage2 import stage2_worker as W

GOLDEN = Path(__file__).resolve().parents[3] / "stage2_jitter_rules" / "tests" / "fixtures" / "cases.txt"
CASES = [line.split("\t", 1) for line in GOLDEN.read_text(encoding="utf-8").splitlines()]
needs_bin = pytest.mark.skipif(rust_jitter_rules.binary_path() is None, reason="stage2_jitter_rules binary not built")


def _canon(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"))


def _hex(x):
    return struct.pack(">d", x).hex()


def _same(a, b):
    return (math.isnan(a) and math.isnan(b)) or a == b and math.copysign(1, a) == math.copysign(1, b)


def test_flag_off_by_default(monkeypatch):
    monkeypatch.delenv("STAGE2_RUST_JITTER_RULES", raising=False)
    monkeypatch.setattr(rust_jitter_rules, "call", lambda *a, **k: (_ for _ in ()).throw(AssertionError("no Rust")))
    monkeypatch.setattr(random, "random", lambda: 0.5)
    assert W.jittered_idle_seconds(2.0, 1.0) == pytest.approx(2.0)
    assert W.jittered_idle_seconds(0.5, 0.0) == 0.5
    assert W.jittered_idle_seconds(-3.0, 0.0) == 0.0


def test_python_reference_matches_goldens():
    for i, (req_text, want) in enumerate(CASES):
        a = json.loads(req_text)["args"]
        base, jitter, draw = (struct.unpack(">d", bytes.fromhex(a[k]))[0] for k in ("base", "jitter", "draw"))
        got = _hex(W._jittered_idle_with_draw(base, jitter, draw))
        assert _canon({"ok": True, "value": got, "error": None}) == want, f"line {i}: {req_text}"
    assert len(CASES) == 224


@needs_bin
def test_rust_bridge_matches_goldens():
    for i, (req_text, want) in enumerate(CASES):
        req = json.loads(req_text)
        out = rust_jitter_rules.call(req["op"], req["args"])
        assert _canon(out) == want, f"line {i}: {req_text}"


@needs_bin
@pytest.mark.parametrize("seed", [1, 7, 42])
def test_same_values_and_random_stream_flag_off_and_on(monkeypatch, seed):
    cases = [(0.0, 0.0), (1.0, 0.5), (2.5, 3.0), (-1.0, 1.0), (float("nan"), 1.0), (1.0, float("nan")), (4.0, -2.0)]

    def run():
        rng = random.Random(seed)
        monkeypatch.setattr(random, "random", rng.random)
        return [W.jittered_idle_seconds(b, j) for b, j in cases] + [rng.random()]

    monkeypatch.delenv("STAGE2_RUST_JITTER_RULES", raising=False)
    off = run()
    monkeypatch.setenv("STAGE2_RUST_JITTER_RULES", "1")
    on = run()
    assert all(_same(a, b) for a, b in zip(off, on, strict=True))
