"""Rust stage1_discovery must match discovery_handoff.load_sitemap_jsonl and checksum_urls."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
CRATE = ROOT / "stage1_discovery"
EXE = CRATE / "target" / "release" / ("stage1_discovery.exe" if os.name == "nt" else "stage1_discovery")

pytestmark = pytest.mark.skipif(shutil.which("cargo") is None, reason="cargo not installed")

CASES: dict[str, bytes] = {
    "mixed": (
        b'{"url":"https://a.edu/x","depth":1}\n'
        b"https://b.edu/plain\n"
        b"  http://c.edu/space  \n"
        b'{"loc":"https://d.edu/loc"}\n'
        b'{"url":"","loc":"https://e.edu/fallback"}\n'
        b'{"url":null,"loc":" https://f.edu/trim "}\n'
        b"not a url\n"
        b"{broken json\n"
        b"\n"
        b'{"title":"no url"}\n'
        b"ftp://skipped.edu/x\n"
    ),
    "crlf_and_seps": "https://a.edu/1\r\nhttps://a.edu/2\rhttps://a.edu/3\x0bhttps://a.edu/4\x1chttps://a.edu/5 https://a.edu/6\u0085https://a.edu/7\n".encode(),
    "unicode": '{"url":"https://é.edu/日本"}\nhttps://x.edu/ \n'.encode(),
    "bad_utf8": b'https://a.edu/ok\n{"url":"https://b.edu/\xff\xfe"}\n\xc3\n',
    "empty": b"",
    "dups": b"https://a.edu/\nhttps://a.edu/\nhttps://b.edu/\n",
    "no_trailing_newline": b"https://a.edu/last",
    "non_string_url": b'{"url": 5}\n',
    "nan": b'{"url":"https://a.edu/","x":NaN}\n',
}


def _python(path: Path) -> tuple[list[str], str]:
    from src.stage1.discovery_handoff import load_sitemap_jsonl

    return load_sitemap_jsonl(path)


@pytest.fixture(scope="module")
def rust_rows(tmp_path_factory) -> dict[str, dict]:
    d = tmp_path_factory.mktemp("sitemaps")
    lines = []
    for name, raw in CASES.items():
        (d / f"{name}.jsonl").write_bytes(raw)
        lines.append(json.dumps({"id": name, "path": str(d / f"{name}.jsonl")}))
    proc = subprocess.run(
        ["cargo", "run", "--quiet", "--release", "--manifest-path", str(CRATE / "Cargo.toml")],
        input="\n".join(lines) + "\n",
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=900,
    )
    assert proc.returncode == 0, proc.stderr
    return {r["id"]: r for r in map(json.loads, proc.stdout.splitlines()) if r}


def test_loader_matches_python(rust_rows, tmp_path):
    for name, raw in CASES.items():
        got = rust_rows[name]
        path = tmp_path / f"{name}.jsonl"
        path.write_bytes(raw)
        try:
            urls, checksum = _python(path)
        except Exception:  # Python raises (e.g. AttributeError on odd values): Rust must defer
            assert "unsupported" in got, name
            continue
        if "unsupported" in got:
            continue  # Rust declines, Python path keeps running; fine
        assert got["urls"] == urls, name
        assert got["checksum"] == checksum, name
    assert "unsupported" in rust_rows["non_string_url"]
    assert "unsupported" in rust_rows["nan"]


def test_flag_path_and_checksum_urls(monkeypatch, rust_rows, tmp_path):
    from src.stage1 import discovery_handoff as dh
    from src.stage1 import rust_discovery

    monkeypatch.setenv("STAGE1_RUST_DISCOVERY_BIN", str(EXE))
    monkeypatch.setattr(rust_discovery, "_disabled", False)
    paths = {}
    for name, raw in CASES.items():
        paths[name] = tmp_path / f"{name}.jsonl"
        paths[name].write_bytes(raw)
    base = {n: dh.load_sitemap_jsonl(p) for n, p in paths.items() if n != "non_string_url"}
    monkeypatch.setenv("STAGE1_RUST_DISCOVERY", "1")
    got = {n: dh.load_sitemap_jsonl(p) for n, p in paths.items() if n != "non_string_url"}
    assert got == base
    assert rust_discovery._proc is not None
    rust_discovery._disable("test done")


def test_checksum_urls_golden_matches_rust_test():
    """The Rust integration test pins the same digest (cargo test runs it)."""
    from src.stage1.discovery_handoff import checksum_urls

    sample = ["https://b.edu/", "https://a.edu/é", "https://a.edu/", "https://b.edu/"]
    golden = (CRATE / "tests" / "checksum.rs").read_text(encoding="utf-8")
    assert checksum_urls(sample) in golden
