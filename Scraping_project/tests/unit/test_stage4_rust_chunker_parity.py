"""Rust stage4_chunker must return exactly the spans of large_doc_processor.chunk_spans."""

from __future__ import annotations

import json
import os
import random
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
CRATE = ROOT / "stage4_chunker"

pytestmark = pytest.mark.skipif(shutil.which("cargo") is None, reason="cargo not installed")


def _cases() -> list[dict]:
    rng = random.Random(11)
    alphabet = ["a", "b", ".", ". ", " ", "é", "日", "\n", "😀"]
    cases = [{"id": "empty", "text": "", "chunk_size": 10, "overlap": 2}]
    for i in range(300):
        text = "".join(rng.choice(alphabet) for _ in range(rng.randint(0, 400)))
        size = rng.randint(1, 120)
        overlap = rng.randint(0, size // 2)
        cases.append({"id": f"r{i}", "text": text, "chunk_size": size, "overlap": overlap})
    cases += [
        {"id": "bad1", "text": "abc", "chunk_size": 0, "overlap": 0},
        {"id": "bad2", "text": "abc", "chunk_size": 4, "overlap": 3},
        {"id": "bad3", "text": "abc", "chunk_size": 4, "overlap": -1},
        {"id": "dots", "text": "." * 50, "chunk_size": 10, "overlap": 5},
    ]
    return cases


@pytest.fixture(scope="module")
def rust_rows() -> dict[str, dict]:
    payload = "\n".join(json.dumps(c) for c in _cases()) + "\n"
    proc = subprocess.run(
        ["cargo", "run", "--quiet", "--release", "--manifest-path", str(CRATE / "Cargo.toml")],
        input=payload,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=900,
    )
    assert proc.returncode == 0, proc.stderr
    return {r["id"]: r for r in map(json.loads, proc.stdout.splitlines()) if r}


def test_spans_match_python(rust_rows):
    from src.stage4.large_doc_processor import chunk_spans

    for case in _cases():
        got = rust_rows[case["id"]]
        try:
            expected = chunk_spans(case["text"], case["chunk_size"], case["overlap"])
        except ValueError:
            assert "error" in got, case["id"]
            continue
        assert [tuple(s) for s in got["spans"]] == expected, case["id"]


def test_worker_flag_uses_rust_and_matches(monkeypatch, rust_rows):
    from src.stage4 import large_doc_processor as ldp
    from src.stage4 import rust_chunker

    exe = CRATE / "target" / "release" / ("stage4_chunker.exe" if os.name == "nt" else "stage4_chunker")
    monkeypatch.setenv("STAGE4_RUST_CHUNKER_BIN", str(exe))
    monkeypatch.setattr(rust_chunker, "_disabled", False)
    valid = [c for c in _cases() if not c["id"].startswith("bad")]
    base = [ldp.chunk_spans(c["text"], c["chunk_size"], c["overlap"]) for c in valid]
    monkeypatch.setenv("STAGE4_RUST_CHUNKER", "1")
    got = [ldp.chunk_spans(c["text"], c["chunk_size"], c["overlap"]) for c in valid]
    assert got == base
    assert rust_chunker._proc is not None
    rust_chunker._disable("test done")
    with pytest.raises(ValueError):
        ldp.chunk_spans("abc", 0, 0)
