"""Optional Rust port of the pure decisions in URLValueAssessor (default off).

Enable with ``UTILS_RUST_URL_ASSESSOR=1``. Binary: ``UTILS_URL_ASSESSOR_BIN`` or
``common_url_assessor/target/release/common_url_assessor[.exe]``. One JSON request per call (a process per
call): parity and measurement, not the hot path. Covers the domain base score, the JS requirement and the
spider choice. The score composition in assess_url stays in Python.
Parity: common_url_assessor/tests/golden.rs and tests/unit/test_common_url_assessor_parity.py.
"""

from __future__ import annotations

import json
import os
import struct
import subprocess
from pathlib import Path
from typing import Any, cast

_TRUE = {"1", "true", "yes", "on"}
CRATE = "common_url_assessor"


def enabled() -> bool:
    return os.environ.get("UTILS_RUST_URL_ASSESSOR", "").strip().lower() in _TRUE


def binary_path() -> Path | None:
    explicit = os.environ.get("UTILS_URL_ASSESSOR_BIN")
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
    return cast("dict[str, Any]", json.loads(lines[0]))


def _value(op: str, args: dict[str, Any]) -> Any:
    out = call(op, args)
    if not out.get("ok"):
        raise RuntimeError(str(out.get("error")))
    return out["value"]


def domain_base_score(domain: str) -> int:
    return int(_value("domain_base_score", {"domain": domain}))


def js_requirement(url: str, js_confidence: float) -> int:
    return int(_value("js_requirement", {"url": url, "js_confidence": hexbits(js_confidence)}))


def recommend_spider(url: str, js_confidence: float) -> str:
    return str(_value("recommend_spider", {"url": url, "js_confidence": hexbits(js_confidence)}))
