"""Optional Rust port of the branch table of plan_queue_updates (default off).

Enable with ``STAGE2_RUST_QUEUE_RULES=1``. Binary: ``STAGE2_QUEUE_RULES_BIN`` or
``stage2_queue_rules/target/release/stage2_queue_rules[.exe]``. One JSON request per call (a process per call):
parity and measurement, not the hot path. Python keeps the attempt counting, the failure bookkeeping and the
``_is_terminal_error`` call (which is evaluated only when the retry limit has not been reached).
Parity: stage2_queue_rules/tests/golden.rs and tests/unit/stage2/test_stage2_queue_rules_parity.py.
"""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path
from typing import Any, cast

_TRUE = {"1", "true", "yes", "on"}
CRATE = "stage2_queue_rules"


def enabled() -> bool:
    return os.environ.get("STAGE2_RUST_QUEUE_RULES", "").strip().lower() in _TRUE


def binary_path() -> Path | None:
    explicit = os.environ.get("STAGE2_QUEUE_RULES_BIN")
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


def queue_step(has_url: bool, has_error: bool, over_max: bool, terminal: bool | None) -> str:
    out = call(
        "queue_step",
        {"has_url": bool(has_url), "has_error": bool(has_error), "over_max": bool(over_max), "terminal": terminal},
    )
    if not out.get("ok"):
        raise RuntimeError(str(out.get("error")))
    return str(out["value"])
