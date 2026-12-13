"""Optional Rust port of scoring_metrics weighted average and half-life (default off).

Enable with ``UTILS_RUST_SCORING_METRICS=1``. Binary: ``UTILS_SCORING_METRICS_BIN`` or
``common_scoring_metrics/target/release/common_scoring_metrics[.exe]``. One JSON request per call (a process per call):
parity and measurement, not the hot path.
Parity: common_scoring_metrics/tests/golden.rs and tests/unit/test_common_scoring_metrics_parity.py.
"""

from __future__ import annotations

import json
import os
import struct
import subprocess
from pathlib import Path
from typing import Any, cast

_TRUE = {"1", "true", "yes", "on"}
CRATE = "common_scoring_metrics"


def enabled() -> bool:
    return os.environ.get("UTILS_RUST_SCORING_METRICS", "").strip().lower() in _TRUE


def binary_path() -> Path | None:
    explicit = os.environ.get("UTILS_SCORING_METRICS_BIN")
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

def weighted_average(values: list[float], recency: list[float]) -> dict[str, Any]:
    return call("weighted_average", {"values": values, "recency": recency})


def decay_half_life(decay_constant: float) -> dict[str, Any]:
    return call("decay_half_life", {"decay_constant": decay_constant})


def hexbits(x: float) -> str:
    return struct.pack(">d", x).hex()


def decay_score(total_seconds: float, decay_constant: float) -> dict[str, Any]:
    return call("decay_score", {"total_seconds": hexbits(total_seconds), "decay_constant": hexbits(decay_constant)})
