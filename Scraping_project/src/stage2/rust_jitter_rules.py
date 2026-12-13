"""Optional Rust jitter formula for jittered_idle_seconds (default off).

Enable with ``STAGE2_RUST_JITTER_RULES=1``. Binary: ``STAGE2_JITTER_RULES_BIN`` or
``stage2_jitter_rules/target/release/stage2_jitter_rules[.exe]``. One JSON request per call (a process per call):
parity and measurement, not the hot path. Python draws the uniform value, so the random stream is the same with
the flag on or off; floats cross the wire as 16 lowercase hex digits of their IEEE-754 bits.
Parity: stage2_jitter_rules/tests/golden.rs and tests/unit/stage2/test_stage2_jitter_rules_parity.py.
"""

from __future__ import annotations

import json
import os
import struct
import subprocess
from pathlib import Path
from typing import Any, cast

_TRUE = {"1", "true", "yes", "on"}
CRATE = "stage2_jitter_rules"


def enabled() -> bool:
    return os.environ.get("STAGE2_RUST_JITTER_RULES", "").strip().lower() in _TRUE


def binary_path() -> Path | None:
    explicit = os.environ.get("STAGE2_JITTER_RULES_BIN")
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


def _hex(x: float) -> str:
    return struct.pack(">d", x).hex()


def jittered(base: float, jitter: float, draw: float) -> float:
    """The jitter formula with the uniform ``draw`` supplied by the caller."""
    out = call("jittered", {"base": _hex(base), "jitter": _hex(jitter), "draw": _hex(draw)})
    if not out.get("ok"):
        raise RuntimeError(str(out.get("error")))
    return cast("float", struct.unpack(">d", bytes.fromhex(str(out["value"])))[0])
