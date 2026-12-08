"""Optional Rust port of url_extractor pure rules (template markers, decoded URL test, match trimming, skipped hrefs, component checks) (default off).

Enable with ``UTILS_RUST_URL_EXTRACTOR=1``. Binary: ``UTILS_URL_EXTRACTOR_BIN`` or
``stage1_url_extractor/target/release/stage1_url_extractor[.exe]``. One JSON request per call (a process per call): parity and
measurement, not the hot path. Parity: stage1_url_extractor/tests/golden.rs and tests/unit/test_stage1_url_extractor_parity.py.
"""

from __future__ import annotations

import json
import os
import struct
import subprocess
from pathlib import Path
from typing import Any

_TRUE = {"1", "true", "yes", "on"}
CRATE = "stage1_url_extractor"


def enabled() -> bool:
    return os.environ.get("UTILS_RUST_URL_EXTRACTOR", "").strip().lower() in _TRUE


def binary_path() -> Path | None:
    explicit = os.environ.get("UTILS_URL_EXTRACTOR_BIN")
    if explicit:
        return Path(explicit)
    name = f"{CRATE}.exe" if os.name == "nt" else CRATE
    path = Path(__file__).resolve().parents[2] / CRATE / "target" / "release" / name
    return path if path.exists() else None


def hexbits(x: float) -> str:
    return struct.pack(">d", float(x)).hex()


def call(op: str, args: dict[str, Any]) -> dict[str, Any]:
    """Run one op. Returns ``{"ok", "value", "error"}``. Raises RuntimeError when the bin cannot run."""
    binary = binary_path()
    if binary is None:
        raise RuntimeError(f"{CRATE} binary not built")
    try:
        request = json.dumps({"op": op, "args": args}, ensure_ascii=True)
    except (TypeError, ValueError) as exc:
        raise RuntimeError(f"{CRATE} request not JSON: {exc}") from exc
    try:
        proc = subprocess.run([str(binary)], input=(request + "\n").encode("utf-8"), capture_output=True, timeout=120)
    except (OSError, subprocess.SubprocessError) as exc:
        raise RuntimeError(f"{CRATE} failed: {exc}") from exc
    if proc.returncode != 0:
        raise RuntimeError(f"{CRATE} exit {proc.returncode}")
    lines = proc.stdout.decode("utf-8").splitlines()
    if len(lines) != 1:
        raise RuntimeError(f"{CRATE} returned the wrong number of rows")
    return json.loads(lines[0])


def _value(op: str, args: dict[str, Any]) -> Any:
    out = call(op, args)
    if not out.get("ok"):
        raise RuntimeError(str(out.get("error")))
    return out["value"]


def is_likely_template(url: str) -> bool:
    return bool(_value("is_likely_template", {"url": url}))


def looks_like_url(decoded: str) -> bool:
    return bool(_value("looks_like_url", {"decoded": decoded}))


def trim_match(matched: str) -> str | None:
    return _value("trim_match", {"match": matched})


def is_skipped_href(url: str) -> bool:
    return bool(_value("is_skipped_href", {"url": url}))


def is_valid_components(scheme: str, netloc: str, allowed_domains: list[str]) -> bool:
    return bool(_value("is_valid_components", {"scheme": scheme, "netloc": netloc, "allowed_domains": list(allowed_domains)}))
