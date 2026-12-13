"""Optional Rust port of ``truncate_text`` (default off).

Enable with ``STAGE3_RUST_TEXT_TRUNCATE=1``. Binary: ``STAGE3_TEXT_BIN`` or
``stage3_text/target/release/stage3_text[.exe]``. One JSON request per call; each call starts a process,
so this is for parity and measurement, not the hot path.
Parity: stage3_text/tests/golden.rs and tests/unit/stage3/test_stage3_text_parity.py.
"""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path
from typing import cast

_TRUE = {"1", "true", "yes", "on"}


def enabled() -> bool:
    return os.environ.get("STAGE3_RUST_TEXT_TRUNCATE", "").strip().lower() in _TRUE


def quantized_enabled() -> bool:
    return os.environ.get("STAGE3_RUST_QUANTIZED", "").strip().lower() in _TRUE


def _binary() -> Path | None:
    explicit = os.environ.get("STAGE3_TEXT_BIN")
    if explicit:
        return Path(explicit)
    name = "stage3_text.exe" if os.name == "nt" else "stage3_text"
    path = Path(__file__).resolve().parents[2] / "stage3_text" / "target" / "release" / name
    return path if path.exists() else None


def call(op: str, args: dict) -> dict:
    """Run one op. Returns ``{"ok", "value", "error"}``. Raises RuntimeError when the bin cannot run."""
    binary = _binary()
    if binary is None:
        raise RuntimeError("stage3_text binary not built")
    try:
        request = json.dumps({"op": op, "args": args}, ensure_ascii=True)
    except (TypeError, ValueError) as exc:
        raise RuntimeError(f"stage3_text request not JSON: {exc}") from exc
    try:
        proc = subprocess.run([str(binary)], input=(request + "\n").encode("utf-8"), capture_output=True, timeout=120)
    except (OSError, subprocess.SubprocessError) as exc:
        raise RuntimeError(f"stage3_text failed: {exc}") from exc
    if proc.returncode != 0:
        raise RuntimeError(f"stage3_text exit {proc.returncode}")
    lines = proc.stdout.decode("utf-8").splitlines()
    if len(lines) != 1:
        raise RuntimeError("stage3_text returned the wrong number of rows")
    return cast("dict", json.loads(lines[0]))
