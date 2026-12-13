"""Optional Rust port of the watermark decision in LastmodWatermarks (default off).

Enable with ``UTILS_RUST_SITEMAP_WATERMARK=1``. Binary: ``UTILS_SITEMAP_WATERMARK_BIN`` or
``stage1_sitemap_watermark/target/release/stage1_sitemap_watermark[.exe]``. One JSON request per call
(a process per call): parity and measurement, not the hot path. Floats cross as 16 hex digits of their
IEEE-754 bit pattern, so the comparison is exact.
Parity: stage1_sitemap_watermark/tests/golden.rs and tests/unit/test_stage1_sitemap_watermark_parity.py.
"""

from __future__ import annotations

import json
import os
import struct
import subprocess
from pathlib import Path
from typing import Any, cast

_TRUE = {"1", "true", "yes", "on"}
CRATE = "stage1_sitemap_watermark"


def enabled() -> bool:
    return os.environ.get("UTILS_RUST_SITEMAP_WATERMARK", "").strip().lower() in _TRUE


def binary_path() -> Path | None:
    explicit = os.environ.get("UTILS_SITEMAP_WATERMARK_BIN")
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


def unchanged(lastmod: float, stored_lastmod: float, recorded_at: float, now: float, max_age: float) -> bool:
    out = call(
        "unchanged",
        {
            "lastmod": hexbits(lastmod),
            "stored_lastmod": hexbits(stored_lastmod),
            "recorded_at": hexbits(recorded_at),
            "now": hexbits(now),
            "max_age": hexbits(max_age),
        },
    )
    if not out.get("ok"):
        raise RuntimeError(str(out.get("error")))
    return bool(out["value"])
