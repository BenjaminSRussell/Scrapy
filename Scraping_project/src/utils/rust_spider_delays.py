"""Optional Rust port of spider_config polite delay helpers (default off).

Enable with ``UTILS_RUST_SPIDER_DELAYS=1``. Binary: ``UTILS_SPIDER_DELAYS_BIN`` or
``stage1_spider_delays/target/release/stage1_spider_delays[.exe]``. One JSON request per call (a process per call):
parity and measurement, not the hot path.
Parity: stage1_spider_delays/tests/golden.rs and tests/unit/test_stage1_spider_delays_parity.py.
"""

from __future__ import annotations

import json
import os
import struct
import subprocess
from pathlib import Path
from typing import Any, cast

_TRUE = {"1", "true", "yes", "on"}
CRATE = "stage1_spider_delays"


def enabled() -> bool:
    return os.environ.get("UTILS_RUST_SPIDER_DELAYS", "").strip().lower() in _TRUE


def binary_path() -> Path | None:
    explicit = os.environ.get("UTILS_SPIDER_DELAYS_BIN")
    if explicit:
        return Path(explicit)
    name = f"{CRATE}.exe" if os.name == "nt" else CRATE
    path = Path(__file__).resolve().parents[2] / CRATE / "target" / "release" / name
    return path if path.exists() else None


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


def to_float(hex_bits: str) -> float:
    """Decode a float that crossed the wire as 16 hex digits of its IEEE-754 bit pattern."""
    return cast("float", struct.unpack(">d", bytes.fromhex(hex_bits))[0])

def autothrottle_max_delay(value: Any) -> dict[str, Any]:
    """Raw response; ``value`` is the float as 16 hex digits (use to_float)."""
    return call("autothrottle_max_delay", {"value": value})


def target_concurrency(value: Any, per_domain: Any) -> dict[str, Any]:
    return call("target_concurrency", {"value": value, "per_domain": per_domain})
