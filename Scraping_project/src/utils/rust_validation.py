"""Optional Rust port of sanitize_text and is_safe_filename (default off).

Enable with ``UTILS_RUST_VALIDATION=1``. Binary: ``UTILS_VALIDATION_BIN`` or
``utils_validation/target/release/utils_validation[.exe]``. One JSON request per call; each call
starts a process, so this is for parity and measurement, not the hot path.
Parity: utils_validation/tests/golden.rs and tests/unit/test_utils_validation_parity.py.
"""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path
from typing import Any, cast

_TRUE = {"1", "true", "yes", "on"}


def enabled() -> bool:
    return os.environ.get("UTILS_RUST_VALIDATION", "").strip().lower() in _TRUE


def binary_path() -> Path | None:
    explicit = os.environ.get("UTILS_VALIDATION_BIN")
    if explicit:
        return Path(explicit)
    name = "utils_validation.exe" if os.name == "nt" else "utils_validation"
    path = Path(__file__).resolve().parents[2] / "utils_validation" / "target" / "release" / name
    return path if path.exists() else None


def call(op: str, args: dict[str, Any]) -> dict[str, Any]:
    """Run one op. Returns ``{"ok", "value", "error"}``. Raises RuntimeError when the bin cannot run."""
    binary = binary_path()
    if binary is None:
        raise RuntimeError("utils_validation binary not built")
    try:
        request = json.dumps({"op": op, "args": args}, ensure_ascii=True)
    except (TypeError, ValueError) as exc:
        raise RuntimeError(f"utils_validation request not JSON: {exc}") from exc
    try:
        proc = subprocess.run([str(binary)], input=(request + "\n").encode("utf-8"), capture_output=True, timeout=120)
    except (OSError, subprocess.SubprocessError) as exc:
        raise RuntimeError(f"utils_validation failed: {exc}") from exc
    if proc.returncode != 0:
        raise RuntimeError(f"utils_validation exit {proc.returncode}")
    lines = proc.stdout.decode("utf-8").splitlines()
    if len(lines) != 1:
        raise RuntimeError("utils_validation returned the wrong number of rows")
    return cast("dict[str, Any]", json.loads(lines[0]))


def _value(op: str, args: dict[str, Any]) -> Any:
    out = call(op, args)
    if not out.get("ok"):
        raise RuntimeError(str(out.get("error")))
    return out["value"]


def sanitize_text(text: Any, max_length: int | None) -> str:
    return cast("str", _value("sanitize_text", {"text": text, "max_length": max_length}))


def is_safe_filename(filename: Any) -> bool:
    return bool(_value("is_safe_filename", {"filename": filename}))
