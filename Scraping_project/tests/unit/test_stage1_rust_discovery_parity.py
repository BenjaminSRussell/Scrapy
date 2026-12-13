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
EXE_NAME = "stage1_discovery.exe" if os.name == "nt" else "stage1_discovery"
EXE = CRATE / "target" / "release" / EXE_NAME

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


def _build_exe() -> Path | None:
    """Build the release binary with cargo and return its path (honours CARGO_TARGET_DIR)."""
    proc = subprocess.run(
        ["cargo", "build", "--release", "--message-format=json", "--manifest-path", str(CRATE / "Cargo.toml")],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=900,
    )
    assert proc.returncode == 0, proc.stderr
    for line in proc.stdout.splitlines():
        try:
            msg = json.loads(line)
        except json.JSONDecodeError:
            continue
        if msg.get("reason") == "compiler-artifact" and msg.get("executable"):
            if Path(msg["executable"]).name == EXE_NAME:
                return Path(msg["executable"])
    return None


@pytest.fixture(scope="module")
def rust_exe() -> Path:
    """The stage1_discovery binary: built with cargo when available, else a prebuilt one.

    Skips (with the reason shown) only when there is no cargo and no binary.
    """
    explicit = os.environ.get("STAGE1_RUST_DISCOVERY_BIN")
    if explicit and Path(explicit).is_file():
        return Path(explicit)
    if shutil.which("cargo") is not None:
        exe = _build_exe()
        assert exe is not None and exe.is_file(), "cargo build did not produce stage1_discovery"
        return exe
    if EXE.is_file():
        return EXE
    pytest.skip("stage1_discovery binary absent: cargo not installed and no prebuilt binary or STAGE1_RUST_DISCOVERY_BIN")


@pytest.fixture(scope="module")
def rust_rows(tmp_path_factory, rust_exe) -> dict[str, dict]:
    d = tmp_path_factory.mktemp("sitemaps")
    lines = []
    for name, raw in CASES.items():
        (d / f"{name}.jsonl").write_bytes(raw)
        lines.append(json.dumps({"id": name, "path": str(d / f"{name}.jsonl")}))
    proc = subprocess.run(
        [str(rust_exe)],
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


def test_flag_path_and_checksum_urls(monkeypatch, rust_exe, tmp_path):
    from src.stage1 import discovery_handoff as dh
    from src.stage1 import rust_discovery

    monkeypatch.setenv("STAGE1_RUST_DISCOVERY_BIN", str(rust_exe))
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


CODED_CASES: dict[str, bytes] = {
    "coded_with_urls": (
        b'{"url":"https://a.edu/1","error_code":"timeout"}\n'
        b'{"url":"https://a.edu/2","error_code":"OK"}\n'
        b'{"url":"https://a.edu/3","error_code":" http_429 "}\n'
        b'{"url":"https://a.edu/4","error_code":"NOT_A_CODE"}\n'
        b'{"url":"https://a.edu/5","error_code":""}\n'
        b'{"url":"https://a.edu/6","error_code":null}\n'
        b'{"url":"https://a.edu/7","error_code":7}\n'
    ),
    "coded_no_urls": b'{"error_code":"ROBOTS_DENY"}\n',
    "garbage_with_urls": b"https://a.edu/ok\n{broken json\n",
    "garbage_only": b"{broken\n{also broken\n",
    "clean": b"https://a.edu/x\nhttps://a.edu/y\n",
    "empty": b"",
}


def test_flag_on_read_and_handoff_match_python(monkeypatch, rust_exe, tmp_path):
    """With STAGE1_RUST_DISCOVERY on, read_sitemap_jsonl and consume_rustmapper_handoff
    return the same 3-tuple / handoff as the Python path, including per-line error codes."""
    from src.stage1 import discovery_handoff as dh
    from src.stage1 import rust_discovery

    monkeypatch.setenv("STAGE1_RUST_DISCOVERY_BIN", str(rust_exe))
    monkeypatch.setattr(rust_discovery, "_disabled", False)
    paths = {}
    for name, raw in CODED_CASES.items():
        paths[name] = tmp_path / f"{name}.jsonl"
        paths[name].write_bytes(raw)

    monkeypatch.delenv("STAGE1_RUST_DISCOVERY", raising=False)
    base_read = {n: dh.read_sitemap_jsonl(p) for n, p in paths.items()}
    base_handoff = {n: dh.consume_rustmapper_handoff(p, job_id="j", site="s").to_dict() for n, p in paths.items()}

    monkeypatch.setenv("STAGE1_RUST_DISCOVERY", "1")
    for name, path in paths.items():
        assert rust_discovery.load_sitemap_jsonl(path) is not None, f"Rust declined {name}"
    got_read = {n: dh.read_sitemap_jsonl(p) for n, p in paths.items()}
    got_handoff = {n: dh.consume_rustmapper_handoff(p, job_id="j", site="s").to_dict() for n, p in paths.items()}
    assert not rust_discovery._disabled, "Rust backend disabled itself"
    assert rust_discovery._proc is not None, "Rust backend not used"

    assert got_read == base_read
    for name in paths:
        assert got_handoff[name] == base_handoff[name], name
    assert base_read["coded_with_urls"][2] == [
        dh.DiscoveryErrorCode.TIMEOUT,
        dh.DiscoveryErrorCode.HTTP_429,
    ]
    assert base_read["garbage_with_urls"][2] == [dh.DiscoveryErrorCode.PARSE_FAIL]
    rust_discovery._disable("test done")


def test_checksum_urls_golden_matches_rust_test():
    """The Rust integration test pins the same digest (cargo test runs it)."""
    from src.stage1.discovery_handoff import checksum_urls

    sample = ["https://b.edu/", "https://a.edu/é", "https://a.edu/", "https://b.edu/"]
    golden = (CRATE / "tests" / "checksum.rs").read_text(encoding="utf-8")
    assert checksum_urls(sample) in golden
