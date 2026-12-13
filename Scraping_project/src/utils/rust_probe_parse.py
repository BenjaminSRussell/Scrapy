"""Optional Rust port of the pure parsing in src/utils/probe.py (default off).

Enable with ``UTILS_RUST_PROBE_PARSE=1``. Binary: ``UTILS_PROBE_PARSE_BIN`` or
``utils_probe_parse/target/release/utils_probe_parse[.exe]``. One JSON request per call (a process per call):
parity and measurement, not the hot path. Covers the /proc stat state and ppid fields and the HEALTHCHECK_TCP
split. ``isdigit`` and the socket checks stay in Python.
Parity: utils_probe_parse/tests/golden.rs and tests/unit/test_utils_probe_parse_parity.py.
"""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path
from typing import Any, cast

_TRUE = {"1", "true", "yes", "on"}
CRATE = "utils_probe_parse"


def enabled() -> bool:
    return os.environ.get("UTILS_RUST_PROBE_PARSE", "").strip().lower() in _TRUE


def binary_path() -> Path | None:
    explicit = os.environ.get("UTILS_PROBE_PARSE_BIN")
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
        # A malformed stat line or an unknown op: the caller falls back to Python, which decides.
        raise RuntimeError(str(out.get("error")))
    return out["value"]


def state(stat: str) -> str:
    return str(_value("state", {"stat": stat}))


def ppid(stat: str) -> int:
    return int(_value("ppid", {"stat": stat}))


def tcp_deps(value: str) -> list[list[str]]:
    return [list(t) for t in _value("tcp_deps", {"value": value})]
