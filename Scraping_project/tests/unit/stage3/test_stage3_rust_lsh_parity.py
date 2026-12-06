"""Rust MinHash LSH (stage3_minhash::lsh) must match datasketch MinHashLSH.

Covers the band parameters over a threshold grid and seeded random sequences of
is_similar / add operations, the same calls stage3_worker.FingerprintStore makes.
Skipped without cargo. Redis persistence is NOT covered here (Python adapter; see PR).
"""

from __future__ import annotations

import json
import random
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
CRATE = ROOT / "stage3_minhash"
NUM_PERM = 128

pytestmark = pytest.mark.skipif(shutil.which("cargo") is None, reason="cargo not installed")


def _run(lines: list[str]) -> list[dict]:
    proc = subprocess.run(
        ["cargo", "run", "--quiet", "--release", "--manifest-path", str(CRATE / "Cargo.toml"), "--bin", "stage3_lsh"],
        input="".join(line + "\n" for line in lines),
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=900,
    )
    assert proc.returncode == 0, proc.stderr
    return [json.loads(line) for line in proc.stdout.splitlines() if line.strip()]


THRESHOLDS = [round(0.01 * i, 2) for i in range(0, 101)]


@pytest.fixture(scope="module")
def rust_params() -> dict[tuple[float, int], dict]:
    reqs = [json.dumps({"op": "params", "threshold": t, "num_perm": n}) for n in (64, 128, 256) for t in THRESHOLDS]
    replies = _run(reqs)
    keys = [(t, n) for n in (64, 128, 256) for t in THRESHOLDS]
    return dict(zip(keys, replies, strict=True))


@pytest.mark.parametrize("num_perm", [64, 128, 256])
def test_band_params_match_datasketch(num_perm, rust_params):
    from datasketch import MinHashLSH

    for t in THRESHOLDS:
        got = rust_params[(t, num_perm)]
        try:
            lsh = MinHashLSH(threshold=t, num_perm=num_perm)
            expected = {"b": lsh.b, "r": lsh.r}
        except ValueError:
            expected = {"error": "b < 2"}
        if "error" in expected:
            assert "error" in got, (t, num_perm, got)
        else:
            assert got == expected, (t, num_perm)


def _sketch_values(rng: random.Random, pool: list[list[int]]) -> list[int]:
    """Fresh, or a copy of a stored sketch with some bands replaced (so bands collide)."""
    roll = rng.random()
    if not pool or roll < 0.4:
        return [rng.randrange(0, 2**32) for _ in range(NUM_PERM)]
    values = list(rng.choice(pool))
    bands = rng.randint(1, NUM_PERM)
    for _ in range(bands):
        i = rng.randrange(NUM_PERM)
        values[i] = rng.randrange(0, 2**32)
    return values


def _ops(seed: int, count: int) -> list[dict]:
    rng = random.Random(seed)
    pool: list[list[int]] = []
    keys: list[str] = []
    ops: list[dict] = []
    for _ in range(count):
        roll = rng.random()
        if roll < 0.35 and keys:
            hv = _sketch_values(rng, pool)
            ops.append({"op": "is_similar", "hashvalues": hv})
        elif roll < 0.4 and keys:
            # duplicate key: datasketch raises ValueError, the worker returns False
            key = rng.choice(keys)
            ops.append({"op": "add", "key": key, "hashvalues": _sketch_values(rng, pool)})
        else:
            hv = _sketch_values(rng, pool)
            key = f"u{len(keys)}"
            keys.append(key)
            pool.append(hv)
            ops.append({"op": "add", "key": key, "hashvalues": hv})
    return ops


@pytest.mark.parametrize("threshold", [0.1, 0.3, 0.5, 0.7, 0.9])
@pytest.mark.parametrize("seed", [1, 2, 3])
def test_random_sequences_match_datasketch(threshold, seed):
    import numpy as np
    from datasketch import MinHash, MinHashLSH

    ops = _ops(seed * 1000 + int(threshold * 100), 300)
    replies = _run([json.dumps({"op": "open", "threshold": threshold, "num_perm": NUM_PERM})]
                   + [json.dumps(op) for op in ops])
    assert replies[0] == {"bad_on_load": 0}
    rust = replies[1:]

    lsh = MinHashLSH(threshold=threshold, num_perm=NUM_PERM)
    for op, got in zip(ops, rust, strict=True):
        sketch = MinHash(num_perm=NUM_PERM, hashvalues=np.array(op["hashvalues"], dtype=np.uint64), scheme="legacy")
        if op["op"] == "is_similar":
            expected = {"similar": bool(lsh.query(sketch))}
        else:
            try:
                lsh.insert(op["key"], sketch)
                added = True
            except ValueError:
                added = False
            expected = {"added": added, "persist_failures": 0}
        assert got == expected, (op["op"], op.get("key"))
    assert sum(1 for r in rust if r.get("added") is True) > 50, "sequence too small to matter"
    assert sum(1 for r in rust if r.get("similar") is True) >= 1, "no band hits exercised"


@pytest.fixture
def lsh_binary(monkeypatch):
    exe = CRATE / "target" / "release" / ("stage3_lsh.exe" if __import__("os").name == "nt" else "stage3_lsh")
    if not exe.exists():
        subprocess.run(
            ["cargo", "build", "--quiet", "--release", "--manifest-path", str(CRATE / "Cargo.toml"), "--bin", "stage3_lsh"],
            check=True,
            timeout=900,
        )
    monkeypatch.setenv("STAGE3_LSH_BIN", str(exe))
    return exe


def _store_decisions(w, ops, flag: str, monkeypatch) -> tuple[list, object]:
    import numpy as np
    from datasketch import MinHash

    monkeypatch.setenv("STAGE3_RUST_LSH", flag)
    store = w.FingerprintStore(0.5, None)
    out = []
    for op in ops:
        sketch = MinHash(num_perm=NUM_PERM, hashvalues=np.array(op["hashvalues"], dtype=np.uint64), scheme="legacy")
        if op["op"] == "is_similar":
            out.append(store.is_similar(sketch))
        else:
            out.append(store.add(op["key"], sketch))
    return out, store


def test_fingerprint_store_flag_on_matches_flag_off(monkeypatch, lsh_binary):
    from src.stage3 import stage3_worker as w

    ops = _ops(seed=7, count=250)
    off, _ = _store_decisions(w, ops, "0", monkeypatch)
    on, store_on = _store_decisions(w, ops, "1", monkeypatch)
    assert store_on._rust is not None, "Rust LSH never used"
    assert on == off


def test_fingerprint_store_falls_back_when_rust_fails(monkeypatch, lsh_binary):
    import numpy as np
    from datasketch import MinHash

    from src.stage3 import stage3_worker as w

    ops = _ops(seed=11, count=200)
    off, _ = _store_decisions(w, ops, "0", monkeypatch)

    class Flaky:
        """Delegates to the real Rust index, then starts raising after 60 calls."""

        def __init__(self, inner):
            self.inner = inner
            self.calls = 0

        def _tick(self):
            self.calls += 1
            if self.calls > 60:
                raise RuntimeError("simulated crash")

        def is_similar(self, values):
            self._tick()
            return self.inner.is_similar(values)

        def add(self, key, values):
            self._tick()
            return self.inner.add(key, values)

    monkeypatch.setenv("STAGE3_RUST_LSH", "1")
    store = w.FingerprintStore(0.5, None)
    assert store._rust is not None
    store._rust = Flaky(store._rust)
    got = []
    for op in ops:
        sketch = MinHash(num_perm=NUM_PERM, hashvalues=np.array(op["hashvalues"], dtype=np.uint64), scheme="legacy")
        got.append(store.is_similar(sketch) if op["op"] == "is_similar" else store.add(op["key"], sketch))
    assert store._rust is None, "fallback did not happen"
    assert got == off
