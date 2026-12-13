"""Optional Rust port of url_processor decisions (should_follow path check, document check, priority arithmetic) (default off).

Enable with ``UTILS_RUST_URL_PROCESSOR=1``. Binary: ``UTILS_URL_PROCESSOR_BIN`` or
``stage1_url_processor/target/release/stage1_url_processor[.exe]``. One JSON request per call (a process per call): parity and
measurement, not the hot path. Parity: stage1_url_processor/tests/golden.rs and tests/unit/test_stage1_url_processor_parity.py.
"""

from __future__ import annotations

import json
import os
import struct
import subprocess
from pathlib import Path
from typing import Any, cast

_TRUE = {"1", "true", "yes", "on"}
CRATE = "stage1_url_processor"


def enabled() -> bool:
    return os.environ.get("UTILS_RUST_URL_PROCESSOR", "").strip().lower() in _TRUE


def binary_path() -> Path | None:
    explicit = os.environ.get("UTILS_URL_PROCESSOR_BIN")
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


def should_follow_path(path: str) -> bool:
    return bool(_value("should_follow_path", {"path": path}))


def is_document_url(url: str) -> bool:
    return bool(_value("is_document_url", {"url": url}))


def priority(value_score: int, depth: int, js_confidence: float) -> int:
    return int(_value("priority", {"value_score": int(value_score), "depth": int(depth), "js_confidence": hexbits(js_confidence)}))


def content_hint(url: str, variant: str) -> str | None:
    """The spiders' content hint; None when Rust declined (non-ASCII URL)."""
    out = call("content_hint", {"url": url, "variant": variant})
    if not out.get("ok"):
        raise RuntimeError(str(out.get("error")))
    if out["error"] == "declined":
        return None
    return str(out["value"])
