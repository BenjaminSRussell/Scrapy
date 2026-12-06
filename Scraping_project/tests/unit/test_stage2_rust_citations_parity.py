"""Rust citations (meta + DOI rows) must match IntelligentAnalyzer._meta_and_doi_rows.

Corpus: the Stage 2 analysis fixture pages, hand-written edge cases, and 400
seeded random pages built from DOI-like tokens and citation meta tags. The
scholarly parser, dedupe and cap are Python in both paths and are not compared
here beyond the flag-on / flag-off `extract_citations` check.

Skipped without cargo. Malformed-HTML recovery (html.parser vs html5ever) is NOT
covered; see the PR body.
"""

from __future__ import annotations

import json
import os
import random
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
CRATE = ROOT / "stage2_analysis"
FIXTURE = ROOT / "tests" / "fixtures" / "stage2_analysis_html.jsonl"

pytestmark = pytest.mark.skipif(shutil.which("cargo") is None, reason="cargo not installed")

DOI_TOKENS = [
    "10.1234/abc.def", "(10.1000/xyz)", "doi:10.5555/12345.", "10.12/short", "x10.1234/abc",
    "a.10.1234/abc", "10.123456789/ok", "10.1234/", "10.1234/a(b)", "10.1234/ABC;", "[10.9999/q]",
    "10.1234/a)", "https://doi.org/10.1038/nature12373", "10.1234/a/b:c-d_e", "é10.1234/abc",
    "10.1234/é", "10.4444/spaced", "10.2000/x<y>", "10.1234/a_b.c,", "10.1234/z}", "10.3333/Q1",
    "10.1234/" + "x" * 250, "10.1234/" + "x" * 260,
]
WORDS = ["study", "results", "see", "the", "paper", "admissions", "fall", "2024", "1999", "x2024", "12024"]
META_NAMES = [
    "citation_title", "citation_author", "citation_authors", "citation_doi", "citation_journal_title",
    "citation_publication_date", "citation_date", "dc.title", "dc.creator", "dc.identifier",
    "dc.identifier.doi", "dc.date", "prism.doi", "prism.title", "prism.publicationname", "doi",
    "og:title", "CITATION_TITLE", " citation_title ",
]
CONTENTS = [
    "A Study of Things", "  padded title  ", "", "   ", "Smith, J.; Doe, A.", "Jane Roe",
    "Journal of Stuff", "2020-01-05", "Published 1850.", "10.1234/meta.doi", "doi:10.5555/m2.",
    "Tom &amp; Jerry", "t" * 600, "10.9/bad", "2019", "2030",
]


def _random_page(rng: random.Random) -> dict:
    head = []
    for _ in range(rng.randint(0, 9)):
        name = rng.choice(META_NAMES)
        content = rng.choice(CONTENTS)
        if rng.random() < 0.3:
            content = f"{rng.choice(DOI_TOKENS)} {rng.choice(CONTENTS)}"
        attr = rng.choice(["name", "property", "itemprop"])
        head.append(f'<meta {attr}="{name}" content="{content}">')
    if rng.random() < 0.2:
        head.append('<meta name="" property="citation_doi" content="10.1111/prop">')
    if rng.random() < 0.1:
        head.append('<meta name="citation_title">')
    body_words = [rng.choice(WORDS + DOI_TOKENS) for _ in range(rng.randint(0, 25))]
    body = " ".join(body_words)
    html = f"<html><head>{''.join(head)}</head><body><p>{body}</p></body></html>"
    text = body if rng.random() < 0.5 else ""
    return {"html": html, "text": text}


def _corpus() -> list[dict]:
    cases: list[dict] = []
    for line in FIXTURE.read_text(encoding="utf-8").splitlines():
        if line.strip():
            rec = json.loads(line)
            cases.append({"id": f"fixture:{rec['id']}", "html": rec["html"], "text": ""})
    edge = [
        '<html><head><meta name="citation_title" content="T"><meta name="citation_author" content="A">'
        "</head></html>",
        '<html><head><meta name="dc.title" content="T"><meta name="dc.creator" content="A"></head></html>',
        '<html><head><meta name="citation_title" content="T"><meta name="citation_author" content="A">'
        '<meta name="citation_date" content="1999-12-31"></head></html>',
        '<html><head><meta name="citation_title" content="T"><meta name="citation_author" content="A">'
        '<meta name="citation_doi" content="doi.org/10.4321/xyz"></head></html>',
        '<html><head><meta name=" " property="citation_doi" content="10.1111/blank"></head></html>',
        '<html><head><meta itemprop="dc.identifier" content="10.2222/item"></head></html>',
        "<html><body>" + " ".join(f"Author{i}" for i in range(40)) + "</body></html>",
        "<html><head>"
        + "".join(f'<meta name="citation_author" content="Person {i} {"x" * 320}">' for i in range(35))
        + '<meta name="citation_title" content="' + "T" * 700 + '"></head></html>',
        '<html><head><meta name="citation_doi" content="10.1234/first"><meta name="citation_doi" '
        'content="10.1234/second"></head><body>10.1234/first 10.1234/second</body></html>',
        '<html><head><meta name="citation_doi" content="not a doi"></head><body>10.1234/body</body></html>',
        "<html><body>nothing here</body></html>",
        "<html><body>10.1234/x</body></html>",
    ]
    for i, html in enumerate(edge):
        cases.append({"id": f"edge:{i}", "html": html, "text": ""})
        cases.append({"id": f"edge-text:{i}", "html": html, "text": "see 10.7777/textdoi and 10.7777/textdoi"})
    rng = random.Random(20261205)
    for i in range(400):
        cases.append({"id": f"random:{i}", **_random_page(rng)})
    return cases


CASES = _corpus()
EXE = CRATE / "target" / "release" / ("stage2_analysis.exe" if os.name == "nt" else "stage2_analysis")


@pytest.fixture(scope="module")
def rust_citations() -> dict[str, list]:
    payload = "".join(
        json.dumps({"id": c["id"], "op": "citations", "html": c["html"], "text": c["text"]}) + "\n" for c in CASES
    )
    proc = subprocess.run(
        ["cargo", "run", "--quiet", "--release", "--manifest-path", str(CRATE / "Cargo.toml")],
        input=payload,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=900,
    )
    assert proc.returncode == 0, proc.stderr
    replies = [json.loads(line) for line in proc.stdout.splitlines() if line.strip()]
    assert len(replies) == len(CASES)
    return {r["id"]: r["citations"] for r in replies}


@pytest.mark.parametrize("case", CASES, ids=lambda c: c["id"])
def test_meta_and_doi_rows_match_python(case, rust_citations):
    from src.stage2.intelligent_analyzer import _meta_and_doi_rows, _soup_for

    html = case["html"]
    python_rows = _meta_and_doi_rows(html, case["text"], _soup_for(html, None))
    assert rust_citations[case["id"]] == python_rows


def test_flag_on_extract_citations_matches_flag_off(monkeypatch, rust_citations):
    from src.stage2 import rust_analysis
    from src.stage2.intelligent_analyzer import extract_citations

    if not EXE.exists():
        pytest.skip("binary missing; rust_citations fixture builds it")
    monkeypatch.delenv("STAGE2_RUST_CITATIONS", raising=False)
    off = [extract_citations(c["html"], c["text"]) for c in CASES if c["html"].strip()]
    monkeypatch.setenv("STAGE2_RUST_ANALYSIS_BIN", str(EXE))
    monkeypatch.setenv("STAGE2_RUST_CITATIONS", "1")
    monkeypatch.setattr(rust_analysis, "_disabled", False)
    on = [extract_citations(c["html"], c["text"]) for c in CASES if c["html"].strip()]
    assert rust_analysis._proc is not None, "Rust path never ran"
    assert not rust_analysis._disabled
    assert on == off
    rust_analysis._disable("test done")


def test_flag_off_never_calls_binary(monkeypatch):
    from src.stage2 import rust_analysis

    monkeypatch.delenv("STAGE2_RUST_CITATIONS", raising=False)
    monkeypatch.setattr(rust_analysis, "_call", lambda payload: pytest.fail("binary called with flag off"))
    assert rust_analysis.citation_rows("<html></html>", "") is None
