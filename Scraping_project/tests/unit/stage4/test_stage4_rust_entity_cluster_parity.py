"""Rust ``_cluster_facts`` and sentence extraction must match the Python exactly (STAGE4_RUST_ENTITY).

Seeded random inputs: ASCII text dense in terminators and in the whitespace only Python's
``strip``/``split`` treat as space (\\x1c..\\x1f, \\x0b, \\x0c); similarity matrices in float32 and
float64 with cells on both sides of the threshold, at ``float32(threshold)`` itself, and NaN.
Declined inputs (non-ASCII text, other dtypes, non-square) must fall back to Python unchanged.
Uses ``STAGE4_ENTITY_BIN`` when set; otherwise builds the crate, as the sibling parity test does.
"""

from __future__ import annotations

import os
import random
import shutil
import subprocess
from pathlib import Path

import numpy as np
import pytest

from src.stage4 import entity_summarization as es
from src.stage4 import rust_entity

CRATE = Path(__file__).resolve().parents[3] / "stage4_entity"


@pytest.fixture(scope="module")
def binary():
    explicit = os.environ.get("STAGE4_ENTITY_BIN")
    if explicit:
        return Path(explicit)
    if shutil.which("cargo") is None:
        pytest.skip("cargo not installed")
    exe = CRATE / "target" / "release" / ("stage4_entity.exe" if os.name == "nt" else "stage4_entity")
    if not exe.exists():
        subprocess.run(
            ["cargo", "build", "--quiet", "--release", "--manifest-path", str(CRATE / "Cargo.toml")],
            check=True,
            timeout=900,
        )
    return exe


@pytest.fixture
def rust_on(monkeypatch, binary):
    monkeypatch.setenv("STAGE4_RUST_ENTITY", "1")
    monkeypatch.setenv("STAGE4_ENTITY_BIN", str(binary))


def _agg(**kw) -> es.FactAggregator:
    return es.FactAggregator(**kw)


_PIECES = ["a", "b", "Jane", "jane", "DOE", "doe", " ", "  ", "\t", "\n", "\r", "\x0b", "\x0c", "\x1c", "\x1f",
           ".", "!", "?", "...", "?!", "x" * 25, "Prof", "smith", "-", ",", "e"]
_NAMES = ["Jane Doe", "jane", "DOE", "", "   ", "a b", "x\x1fy", "Prof Jane\tDoe", "zzz", "e"]


def _content(rng: random.Random) -> str:
    return "".join(rng.choice(_PIECES) for _ in range(rng.randint(0, 60)))


def _python_sentences(agg: es.FactAggregator, content: str, name: str) -> list[str]:
    return agg._filter_entity_sentences(agg._extract_sentences(content), name)


def test_flag_off_never_calls_rust(monkeypatch):
    monkeypatch.delenv("STAGE4_RUST_ENTITY", raising=False)
    monkeypatch.setattr(rust_entity, "_call", lambda *a, **k: (_ for _ in ()).throw(AssertionError("no Rust")))
    agg = _agg(min_fact_length=1)
    assert agg._entity_sentences("Jane wrote it. Bob did not!", "jane") == ["Jane wrote it."]
    m = np.array([[1.0, 0.9], [0.9, 1.0]], dtype=np.float32)
    assert agg._cluster_facts(m) == [[0, 1]]


@pytest.mark.parametrize("seed", range(40))
def test_sentences_match_python(rust_on, seed):
    rng = random.Random(seed)
    for _ in range(50):
        agg = _agg(min_fact_length=rng.choice([0, 1, 5, 20]), max_fact_length=rng.choice([10, 40, 500]))
        content, name = _content(rng), rng.choice(_NAMES)
        want = _python_sentences(agg, content, name)
        got = rust_entity.entity_sentences(content, name, agg.min_fact_length, agg.max_fact_length)
        assert got == want, (content, name)
        assert agg._entity_sentences(content, name) == want


def test_non_ascii_text_stays_python(rust_on, monkeypatch):
    agg = _agg(min_fact_length=1)
    monkeypatch.setattr(rust_entity, "_call", lambda *a, **k: (_ for _ in ()).throw(AssertionError("no Rust")))
    content = "Ünïcode Jane.  jane spaced . İstanbul jane!"
    assert agg._entity_sentences(content, "JANE") == _python_sentences(agg, content, "JANE")
    assert agg._entity_sentences("Jane here.", "Jané") == _python_sentences(agg, "Jane here.", "Jané")


def _matrix(rng: random.Random, n: int, threshold: float, dtype) -> np.ndarray:
    near = [threshold, float(np.float32(threshold)), np.nextafter(threshold, 0), np.nextafter(threshold, 2),
            float(np.nextafter(np.float32(threshold), np.float32(0))), 1.0, 0.0, -1.0, float("nan")]
    cells = [[rng.choice(near) if rng.random() < 0.6 else rng.random() for _ in range(n)] for _ in range(n)]
    return np.array(cells, dtype=dtype).reshape(n, n)


@pytest.mark.parametrize("seed", range(40))
@pytest.mark.parametrize("dtype", [np.float32, np.float64])
def test_clusters_match_python(rust_on, seed, dtype):
    rng = random.Random(seed)
    for _ in range(10):
        threshold = rng.choice([0.85, 0.7, 0.1, 0.3, 0.5, 1.0, 0.0, 0.999])
        agg = _agg(similarity_threshold=threshold)
        m = _matrix(rng, rng.randint(0, 9), threshold, dtype)
        want = agg._cluster_facts_python(m)
        assert rust_entity.cluster(m, threshold) == want, (m.tolist(), threshold)
        assert agg._cluster_facts(m) == want


def test_float32_compares_in_float32(rust_on):
    # 0.7 rounds down in float32; NumPy 2 compares the float32 cell in float32, so it clusters.
    agg = _agg(similarity_threshold=0.7)
    m = np.array([[1.0, np.float32(0.7)], [np.float32(0.7), 1.0]], dtype=np.float32)
    assert agg._cluster_facts_python(m) == [[0, 1]]
    assert agg._cluster_facts(m) == [[0, 1]]
    m64 = m.astype(np.float64)
    assert agg._cluster_facts_python(m64) == [[0], [1]]
    assert agg._cluster_facts(m64) == [[0], [1]]


def test_other_matrices_stay_python(rust_on, monkeypatch):
    agg = _agg(similarity_threshold=0.5)
    monkeypatch.setattr(rust_entity, "_call", lambda *a, **k: (_ for _ in ()).throw(AssertionError("no Rust")))
    for m in (
        np.array([[1.0, 0.6], [0.6, 1.0]], dtype=np.float16),
        np.array([[1, 0], [0, 1]], dtype=np.int64),
        np.ones((2, 3), dtype=np.float32),
    ):
        assert rust_entity.cluster(m, 0.5) is None
    m = np.array([[1.0, 0.6], [0.6, 1.0]], dtype=np.float16)
    assert agg._cluster_facts(m) == agg._cluster_facts_python(m)
