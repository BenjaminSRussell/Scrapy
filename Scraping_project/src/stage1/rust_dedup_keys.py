"""Optional Rust port of the discovery dedup key helpers (default off).

Enable with ``STAGE1_RUST_DEDUP_KEYS=1``. Binary: ``STAGE1_KEYS_BIN`` or
``stage1_keys/target/release/stage1_keys[.exe]``. One JSON request per call; each call starts a
process, so this is for parity and measurement, not the hot path.
Parity: stage1_keys/tests/golden.rs and tests/unit/stage1/test_stage1_keys_parity.py.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

from src.utils import rust_line_process as line_process
from typing import Any, cast

_TRUE = {"1", "true", "yes", "on"}


def enabled() -> bool:
    return os.environ.get("STAGE1_RUST_DEDUP_KEYS", "").strip().lower() in _TRUE


def _binary() -> Path | None:
    explicit = os.environ.get("STAGE1_KEYS_BIN")
    if explicit:
        return Path(explicit)
    name = "stage1_keys.exe" if os.name == "nt" else "stage1_keys"
    path = Path(__file__).resolve().parents[2] / "stage1_keys" / "target" / "release" / name
    return path if path.exists() else None


def call(op: str, args: dict[str, Any]) -> dict[str, Any]:
    """Run one op. Returns ``{"ok", "value", "error"}``. Raises RuntimeError when the bin cannot run."""
    binary = _binary()
    if binary is None:
        raise RuntimeError("stage1_keys binary not built")
    try:
        request = json.dumps({"op": op, "args": args}, ensure_ascii=True)
    except (TypeError, ValueError) as exc:
        raise RuntimeError(f"stage1_keys request not JSON: {exc}") from exc
    try:
        reply = line_process.request(binary, request)
    except OSError as exc:
        raise RuntimeError(f"stage1_keys failed: {exc}") from exc
    try:
        return cast("dict[str, Any]", json.loads(reply))
    except ValueError as exc:
        raise RuntimeError(f"stage1_keys sent a malformed reply: {exc}") from exc
