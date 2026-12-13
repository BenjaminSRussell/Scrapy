"""Optional Rust port of the carbon hint document helpers (default off).

Enable with ``STAGE3_RUST_CARBON_HINT=1``. Binary: ``STAGE3_CARBON_HINT_BIN`` or
``stage3_carbon_hint/target/release/stage3_carbon_hint[.exe]``. One JSON request per call; each call
starts a process, so this is for parity and measurement, not the hot path. Config file reading and
YAML parsing stay in Python.
Parity: stage3_carbon_hint/tests/golden.rs and tests/unit/stage3/test_stage3_carbon_hint_parity.py.
"""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path
from typing import Any, cast, Mapping

_TRUE = {"1", "true", "yes", "on"}


def enabled() -> bool:
    return os.environ.get("STAGE3_RUST_CARBON_HINT", "").strip().lower() in _TRUE


def binary_path() -> Path | None:
    explicit = os.environ.get("STAGE3_CARBON_HINT_BIN")
    if explicit:
        return Path(explicit)
    name = "stage3_carbon_hint.exe" if os.name == "nt" else "stage3_carbon_hint"
    path = Path(__file__).resolve().parents[2] / "stage3_carbon_hint" / "target" / "release" / name
    return path if path.exists() else None


def call(op: str, args: dict[str, Any]) -> dict[str, Any]:
    """Run one op. Returns ``{"ok", "value", "error"}``. Raises RuntimeError when the bin cannot run."""
    binary = binary_path()
    if binary is None:
        raise RuntimeError("stage3_carbon_hint binary not built")
    try:
        request = json.dumps({"op": op, "args": args}, ensure_ascii=True)
    except (TypeError, ValueError) as exc:
        raise RuntimeError(f"stage3_carbon_hint request not JSON: {exc}") from exc
    try:
        proc = subprocess.run([str(binary)], input=(request + "\n").encode("utf-8"), capture_output=True, timeout=120)
    except (OSError, subprocess.SubprocessError) as exc:
        raise RuntimeError(f"stage3_carbon_hint failed: {exc}") from exc
    if proc.returncode != 0:
        raise RuntimeError(f"stage3_carbon_hint exit {proc.returncode}")
    lines = proc.stdout.decode("utf-8").splitlines()
    if len(lines) != 1:
        raise RuntimeError("stage3_carbon_hint returned the wrong number of rows")
    return cast("dict[str, Any]", json.loads(lines[0]))


def _value(op: str, args: dict[str, Any]) -> Any:
    out = call(op, args)
    if not out.get("ok"):
        raise RuntimeError(str(out.get("error")))
    return out["value"]


def enabled_scalar(text: str) -> str | None:
    return cast("str | None", _value("enabled_scalar", {"text": text}))


def carbon_hint_enabled(document: Mapping[str, Any]) -> bool:
    return bool(_value("carbon_hint_enabled", {"document": document}))


def delay_window_minutes(document: Mapping[str, Any]) -> int | None:
    return cast("int | None", _value("delay_window_minutes", {"document": document}))
