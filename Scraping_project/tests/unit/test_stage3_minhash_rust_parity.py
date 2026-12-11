"""Rust stage3_minhash must match datasketch scheme="legacy" bit for bit.

Skipped when cargo is unavailable. Stage 3 persists fingerprints in Redis, so a
single differing value would silently break dedup across the Python/Rust switch.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
CRATE = ROOT / "stage3_minhash"
FIXTURE = ROOT / "tests" / "fixtures" / "stage3_minhash_texts.jsonl"

pytestmark = pytest.mark.skipif(shutil.which("cargo") is None, reason="cargo not installed")


def _python_values(text: str) -> list[int]:
    from src.stage3.stage3_worker import _minhash_for_text

    return [int(v) for v in _minhash_for_text(text).hashvalues]


@pytest.fixture(scope="module")
def rust_rows() -> dict[str, list[int]]:
    proc = subprocess.run(
        ["cargo", "run", "--quiet", "--release", "--manifest-path", str(CRATE / "Cargo.toml")],
        input=FIXTURE.read_text(encoding="utf-8"),
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=600,
    )
    assert proc.returncode == 0, proc.stderr
    rows = [json.loads(line) for line in proc.stdout.splitlines() if line.strip()]
    return {r["id"]: r["hashvalues"] for r in rows}


def test_fingerprints_match_datasketch_legacy(rust_rows):
    records = [json.loads(line) for line in FIXTURE.read_text(encoding="utf-8").splitlines() if line.strip()]
    assert set(rust_rows) == {r["id"] for r in records}
    for rec in records:
        assert rust_rows[rec["id"]] == _python_values(rec["text"]), rec["id"]


def test_worker_rust_flag_matches_python(monkeypatch, rust_rows):
    from src.stage3 import rust_minhash, stage3_worker

    exe = CRATE / "target" / "release" / ("stage3_minhash.exe" if __import__("os").name == "nt" else "stage3_minhash")
    monkeypatch.setenv("STAGE3_MINHASH_BIN", str(exe))
    monkeypatch.setattr(rust_minhash, "_disabled", False)
    texts = [json.loads(line)["text"] for line in FIXTURE.read_text(encoding="utf-8").splitlines() if line.strip()]
    expected = [[int(v) for v in stage3_worker._minhash_for_text(t).hashvalues] for t in texts]
    monkeypatch.setenv("STAGE3_RUST_MINHASH", "1")
    got = [[int(v) for v in stage3_worker._minhash_for_text(t).hashvalues] for t in texts]
    assert got == expected
    assert rust_minhash._proc is not None  # Rust path actually used
    rust_minhash._disable("test done")
