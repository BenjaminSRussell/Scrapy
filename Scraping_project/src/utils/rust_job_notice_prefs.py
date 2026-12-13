"""Optional Rust port (default off). Enable with ``UTILS_RUST_JOB_NOTICE_PREFS=1``. Binary: ``UTILS_JOB_NOTICE_PREFS_BIN_BIN`` or
``utils_job_notice_prefs/target/release/utils_job_notice_prefs[.exe]``. One JSON request per call (a process per call): parity and
measurement, not the hot path. Parity: utils_job_notice_prefs/tests/golden.rs and tests/unit/test_utils_job_notice_prefs_parity.py.
A Rust-side ValueError (same message as Python) is raised as ValueError; a missing binary raises RuntimeError.
"""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path
from typing import Any, cast

_TRUE = {"1", "true", "yes", "on"}
CRATE = "utils_job_notice_prefs"


def enabled() -> bool:
    return os.environ.get("UTILS_RUST_JOB_NOTICE_PREFS", "").strip().lower() in _TRUE


def binary_path() -> Path | None:
    explicit = os.environ.get("UTILS_JOB_NOTICE_PREFS_BIN_BIN")
    if explicit:
        return Path(explicit)
    name = f"{CRATE}.exe" if os.name == "nt" else CRATE
    path = Path(__file__).resolve().parents[2] / CRATE / "target" / "release" / name
    return path if path.exists() else None


def call(op: str, args: dict[str, Any]) -> dict[str, Any]:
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
        raise ValueError(str(out.get("error")))
    return out["value"]


def hour_in_quiet_window(local_hour: Any, quiet_hours: list[int] | None) -> bool:
    return bool(_value("hour_in_quiet_window", {"local_hour": local_hour, "quiet_hours": quiet_hours}))


def parse_quiet_hours(value: Any) -> Any:
    return _value("parse_quiet_hours", {"value": value})


def allow_notice(kind: str, prefs: dict[str, Any], local_hour: Any) -> bool:
    return bool(_value("allow_notice", {"kind": kind, "prefs": prefs, "local_hour": local_hour}))
