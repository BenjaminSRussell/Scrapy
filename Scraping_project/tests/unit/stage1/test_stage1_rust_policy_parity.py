"""Rust Stage 1 content policy must match content_policy._classify_python exactly.

Seeded random Content-Type headers and bodies (magic bytes, BOMs, NULs, junk header
bytes, long bodies). Skipped without cargo. Scrapy itself is not exercised here.
"""

from __future__ import annotations

import os
import random
import shutil
import subprocess
from pathlib import Path

import pytest

from src.stage1 import content_policy as cp
from src.stage1 import rust_policy

CRATE = Path(__file__).resolve().parents[3] / "stage1_policy"
pytestmark = pytest.mark.skipif(shutil.which("cargo") is None, reason="cargo not installed")

CT_CHOICES = [
    None, b"", b"   ", b"text/html", b"TEXT/HTML; charset=utf-8", b" text/html ,x", b"application/xhtml+xml",
    b"application/json", b"application/pdf", b"image/png", b"text/plain", b"te xt/ht\x1cml", b"text/html\x85",
    b"\xa0text/html", b"Text\xe9/html", b"application/octet-stream;q=1",
]
BODY_FRAGMENTS = [
    b"", b" ", b"\n", b"\t\r\n", b"<!DOCTYPE html>", b"<html>", b"<HEAD>", b"<body>", b"<?xml version='1.0'?>",
    b"<p>hello</p>", b"%PDF-1.7", b"PK\x03\x04", b"\x89PNG\r\n\x1a\n", b"\xff\xd8\xff", b"GIF89a", b"\x1f\x8b",
    b"Rar!", b"ID3", b"OggS", b"\x00\x00\x01\x00", b"\xef\xbb\xbf", b"\xff\xfe", b"\xfe\xff", b"\x00", b"x",
    b"\x0b", b"\x0c", b"plain text", b"<html", b"<script>",
]


def _body(rng: random.Random) -> bytes:
    parts = [rng.choice(BODY_FRAGMENTS) for _ in range(rng.randint(0, 4))]
    if rng.random() < 0.2:
        parts.append(b"a" * rng.randint(1000, 1100))
        parts.append(rng.choice([b"<html>", b"%PDF-", b"\x00"]))
    if rng.random() < 0.1:
        parts.insert(0, bytes(rng.randrange(256) for _ in range(rng.randint(0, 6))))
    return b"".join(parts)


def _cases(seed: int, count: int) -> list[tuple]:
    rng = random.Random(seed)
    out = []
    for _ in range(count):
        ct = rng.choice(CT_CHOICES)
        if rng.random() < 0.1:
            ct = bytes(rng.choice(b"texhml/ ;,\t\x1c\xe9Z") for _ in range(rng.randint(1, 12)))
        out.append((ct, _body(rng), rng.random() < 0.85))
    return out


@pytest.fixture(scope="module")
def binary():
    exe = CRATE / "target" / "release" / ("stage1_policy.exe" if os.name == "nt" else "stage1_policy")
    if not exe.exists():
        subprocess.run(
            ["cargo", "build", "--quiet", "--release", "--manifest-path", str(CRATE / "Cargo.toml"), "--bin", "stage1_policy"],
            check=True,
            timeout=900,
        )
    return exe


@pytest.fixture
def rust_on(monkeypatch, binary):
    monkeypatch.setenv("STAGE1_RUST_POLICY", "1")
    monkeypatch.setenv("STAGE1_POLICY_BIN", str(binary))


@pytest.mark.parametrize("seed", range(8))
def test_rust_matches_python_on_random_responses(seed, binary, monkeypatch):
    monkeypatch.setenv("STAGE1_POLICY_BIN", str(binary))
    cases = _cases(seed, 250)
    replies = rust_policy.classify_many(cases)
    for (ct, body, is_text), got in zip(cases, replies, strict=True):
        want = cp._classify_python(ct, body, is_text_response=is_text)
        assert (got["parse_html"], got["reason"], got["media_type"]) == (
            want.parse_html,
            want.reason,
            want.media_type,
        ), (ct, body[:40], is_text)


def test_public_classify_matches_python_with_flag_on(rust_on):
    for ct, body, is_text in _cases(99, 60):
        assert cp.classify(ct, body, is_text_response=is_text) == cp._classify_python(ct, body, is_text_response=is_text)


def test_flag_off_never_calls_binary(monkeypatch):
    monkeypatch.delenv("STAGE1_RUST_POLICY", raising=False)
    monkeypatch.setattr(rust_policy, "classify_many", lambda *_: (_ for _ in ()).throw(AssertionError("called")))
    assert cp.classify(b"text/html", b"<html>").reason == "html"


def test_str_header_stays_in_python(rust_on, monkeypatch):
    monkeypatch.setattr(rust_policy, "classify_many", lambda *_: (_ for _ in ()).throw(AssertionError("called")))
    assert cp.classify("text/html", b"<html>").reason == "html"


def test_falls_back_when_binary_missing(monkeypatch):
    monkeypatch.setenv("STAGE1_RUST_POLICY", "1")
    monkeypatch.setenv("STAGE1_POLICY_BIN", str(Path("nope/stage1_policy.exe")))
    assert cp.classify(b"text/html", b"<html>").reason == "html"
