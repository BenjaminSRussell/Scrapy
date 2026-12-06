"""Rust Stage 4 deterministic core must match the Python implementation exactly.

Covers merge_facts, cluster_signature, _create_citations and _embed_citations over
seeded random fact sets (unicode, control characters, duplicates, empty refs).
Skipped without cargo. Model calls are not covered (they stay in Python).
"""

from __future__ import annotations

import random
import shutil
from pathlib import Path

import pytest

from src.stage4 import entity_summarization as es
from src.stage4 import rust_entity

CRATE = Path(__file__).resolve().parents[3] / "stage4_entity"
pytestmark = pytest.mark.skipif(shutil.which("cargo") is None, reason="cargo not installed")

_ALPHABET = ["a", "b", " ", '"', "\\", "\n", "\t", "\x01", "é", "漢", "😀", "/", "z"]


@pytest.fixture(scope="module")
def binary(tmp_path_factory):
    import os
    import subprocess

    exe = CRATE / "target" / "release" / ("stage4_entity.exe" if os.name == "nt" else "stage4_entity")
    if not exe.exists():
        subprocess.run(
            ["cargo", "build", "--quiet", "--release", "--manifest-path", str(CRATE / "Cargo.toml"), "--bin", "stage4_entity"],
            check=True,
            timeout=900,
        )
    return exe


@pytest.fixture
def rust_on(monkeypatch, binary):
    monkeypatch.setenv("STAGE4_RUST_ENTITY", "1")
    monkeypatch.setenv("STAGE4_ENTITY_BIN", str(binary))


def _text(rng: random.Random) -> str:
    return "".join(rng.choice(_ALPHABET) for _ in range(rng.randint(0, 12)))


def _facts(seed: int, count: int) -> list[dict]:
    rng = random.Random(seed)
    facts = []
    for _ in range(count):
        if facts and rng.random() < 0.25:
            # duplicate of an earlier fact (same text and source) to exercise dedupe
            src = rng.choice(facts)
            fact = {"fact_text": src["fact_text"], "source_url": src.get("source_url")}
        else:
            fact = {"fact_text": _text(rng), "source_url": rng.choice([None, "", "http://a/1", "http://b/ü"])}
        if rng.random() < 0.5:
            fact["source_references"] = [{"source_url": "http://r"}] if rng.random() < 0.7 else []
        facts.append(fact)
    return facts


@pytest.mark.parametrize("seed", range(40))
def test_merge_matches_python(seed, rust_on, monkeypatch):
    rng = random.Random(seed)
    facts = _facts(seed, 30)
    cut = rng.randint(0, len(facts))
    prior, new = facts[:cut], facts[cut:]
    expected = es._merge_facts_python(prior, new)
    got = es.merge_facts(prior, new)
    assert [id(f) for f in got] == [id(f) for f in expected]


@pytest.mark.parametrize("seed", range(40))
def test_signature_matches_python(seed, rust_on):
    rng = random.Random(seed)
    facts = _facts(seed, 20)
    clusters = []
    pool = list(range(len(facts)))
    rng.shuffle(pool)
    while pool:
        size = rng.randint(1, 4)
        clusters.append(pool[:size])
        pool = pool[size:]
    assert es.cluster_signature(facts, clusters) == es._cluster_signature_python(facts, clusters)


@pytest.mark.parametrize("seed", range(40))
def test_citations_and_embed_match_python(seed, rust_on):
    facts = _facts(seed, 15)
    expected = _python_citations(facts)
    got = es.AbstractiveSummarizer._create_citations(None, facts)
    assert got == expected
    assert list(got.keys()) == sorted(got.keys())
    summary = _text(random.Random(seed)) + "."
    assert es.AbstractiveSummarizer._embed_citations(None, summary, got) == _python_embed(summary, got)


def _python_citations(facts):
    # Original body of AbstractiveSummarizer._create_citations, flag off.
    citations = {}
    num = 1
    for fact in facts:
        refs = fact.get("source_references", [])
        if refs:
            citations[num] = refs
            num += 1
    return citations


def _python_embed(summary, citations):
    # Original body of AbstractiveSummarizer._embed_citations, flag off.
    if not citations:
        return summary
    markers = [f"[{n}]" for n in sorted(citations) if citations[n]]
    return f"{summary} {' '.join(markers)}" if markers else summary


def test_flag_off_never_calls_binary(monkeypatch):
    monkeypatch.delenv("STAGE4_RUST_ENTITY", raising=False)
    monkeypatch.setattr(rust_entity, "_call", lambda *_: (_ for _ in ()).throw(AssertionError("called")))
    facts = _facts(1, 5)
    assert es.merge_facts(facts[:2], facts[2:]) == es._merge_facts_python(facts[:2], facts[2:])


def test_falls_back_when_binary_missing(monkeypatch):
    monkeypatch.setenv("STAGE4_RUST_ENTITY", "1")
    monkeypatch.setenv("STAGE4_ENTITY_BIN", str(Path("nope/stage4_entity.exe")))
    facts = _facts(2, 6)
    assert es.merge_facts(facts[:3], facts[3:]) == es._merge_facts_python(facts[:3], facts[3:])
