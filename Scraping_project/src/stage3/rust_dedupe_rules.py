"""Optional Rust port of the Stage 3 dedup branch table (default off).

Enable with ``STAGE3_RUST_DEDUPE_RULES=1``. Binary: ``STAGE3_DEDUPE_RULES_BIN`` or
``stage3_dedupe_rules/target/release/stage3_dedupe_rules[.exe]``. One JSON request per call (a process per call):
parity and measurement, not the hot path. The fingerprint store stays in Python; Rust gets the four booleans the
loop has at that point and returns ``(keep, mark_seen)``.
Parity: stage3_dedupe_rules/tests/golden.rs and tests/unit/stage3/test_stage3_dedupe_rules_parity.py.
"""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path
from typing import Any, cast

_TRUE = {"1", "true", "yes", "on"}
CRATE = "stage3_dedupe_rules"


def enabled() -> bool:
    return os.environ.get("STAGE3_RUST_DEDUPE_RULES", "").strip().lower() in _TRUE


def binary_path() -> Path | None:
    explicit = os.environ.get("STAGE3_DEDUPE_RULES_BIN")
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


def dedupe_step(has_text: bool, seen: bool, similar: bool | None, added: bool | None) -> tuple[bool, bool]:
    out = call(
        "dedupe_step",
        {"has_text": bool(has_text), "seen": bool(seen), "similar": similar, "added": added},
    )
    if not out.get("ok"):
        raise RuntimeError(str(out.get("error")))
    keep, mark = out["value"]
    return bool(keep), bool(mark)
