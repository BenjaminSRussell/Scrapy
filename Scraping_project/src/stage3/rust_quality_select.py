"""Optional Rust port of the Stage 3 quality keep rule (default off).

Enable with ``STAGE3_RUST_QUALITY_SELECT=1``. Binary: ``STAGE3_QUALITY_SELECT_BIN`` or
``stage3_quality_select/target/release/stage3_quality_select[.exe]``. One JSON request per call (a process per
call): parity and measurement, not the hot path. Python reduces each document to its four truthiness values
(the same ``.get`` defaults as the original predicate); Rust returns the keep flags.
Parity: stage3_quality_select/tests/golden.rs and tests/unit/stage3/test_stage3_quality_select_parity.py.
"""

from __future__ import annotations

import json
import os
import subprocess
from collections.abc import Mapping
from pathlib import Path
from typing import Any, cast

_TRUE = {"1", "true", "yes", "on"}
CRATE = "stage3_quality_select"


def enabled() -> bool:
    return os.environ.get("STAGE3_RUST_QUALITY_SELECT", "").strip().lower() in _TRUE


def binary_path() -> Path | None:
    explicit = os.environ.get("STAGE3_QUALITY_SELECT_BIN")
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


def _value(op: str, args: dict[str, Any]) -> Any:
    out = call(op, args)
    if not out.get("ok"):
        raise RuntimeError(str(out.get("error")))
    return out["value"]


def quality_row(document: Mapping[str, Any]) -> list[bool]:
    """``[is_low_quality, is_massive_doc, has_error, has_text]`` with the original ``.get`` defaults."""
    return [
        bool(document.get("is_low_quality", True)),
        bool(document.get("is_massive_doc", False)),
        bool(document.get("has_error", False)),
        bool(document.get("text_content")),
    ]


def keep_flags(rows: list[list[bool]]) -> list[bool]:
    return [bool(x) for x in _value("keep_rows", {"rows": [[bool(x) for x in row] for row in rows]})]
