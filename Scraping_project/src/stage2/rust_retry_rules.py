"""Optional Rust port of the pure rules behind _parse_retry_after and _is_terminal_error (default off).

Enable with ``STAGE2_RUST_RETRY_RULES=1``. Binary: ``STAGE2_RETRY_RULES_BIN`` or
``stage2_retry_rules/target/release/stage2_retry_rules[.exe]``. One JSON request per call (a process per call):
parity and measurement, not the hot path. Python keeps the coercions that can raise (``int()`` on error codes,
``str()`` on messages). Declined inputs (``float()`` forms Rust does not accept, such as underscores and
non-ASCII digits, and codes outside the int64 range) return ``handled=False`` and the Python path runs.
Parity: stage2_retry_rules/tests/golden.rs and tests/unit/stage2/test_stage2_retry_rules_parity.py.
"""

from __future__ import annotations

import json
import os
import struct
import subprocess
from pathlib import Path
from typing import Any, cast

_TRUE = {"1", "true", "yes", "on"}
CRATE = "stage2_retry_rules"
_I64_MIN = -(2**63)
_I64_MAX = 2**63 - 1


def enabled() -> bool:
    return os.environ.get("STAGE2_RUST_RETRY_RULES", "").strip().lower() in _TRUE


def binary_path() -> Path | None:
    explicit = os.environ.get("STAGE2_RETRY_RULES_BIN")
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


def _checked(op: str, args: dict[str, Any]) -> dict[str, Any]:
    out = call(op, args)
    if not out.get("ok"):
        raise RuntimeError(str(out.get("error")))
    return out


def parse_retry_after(value: str | None) -> tuple[bool, float | None]:
    """``(handled, seconds)``. ``handled`` is False when Rust declined; the caller then uses Python."""
    out = _checked("parse_retry_after", {"value": value})
    if out["error"] == "declined":
        return False, None
    if out["value"] is None:
        return True, None
    return True, struct.unpack(">d", bytes.fromhex(str(out["value"])))[0]


def classify_error(exact: str | None, text: str, soft_prefix: str) -> str:
    return str(_checked("classify_error", {"exact": exact, "text": text, "soft_prefix": soft_prefix})["value"])


def code_terminal(code: int) -> bool | None:
    """True/False for a code in the int64 range; None when declined (Python decides)."""
    if not (_I64_MIN <= code <= _I64_MAX):
        return None
    return bool(_checked("code_terminal", {"code": int(code)})["value"])
