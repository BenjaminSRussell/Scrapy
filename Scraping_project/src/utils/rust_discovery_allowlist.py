"""Optional Rust port of normalize_domains and host_in_domains (default off).

Enable with ``UTILS_RUST_DISCOVERY_ALLOWLIST=1``. Binary: ``UTILS_DISCOVERY_ALLOWLIST_BIN`` or
``utils_discovery_allowlist/target/release/utils_discovery_allowlist[.exe]``. One JSON request per call; each call
starts a process, so this is for parity and measurement, not the hot path.
Parity: utils_discovery_allowlist/tests/golden.rs and tests/unit/test_utils_discovery_allowlist_parity.py.
"""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path
from typing import Any, cast

_TRUE = {"1", "true", "yes", "on"}
CRATE = "utils_discovery_allowlist"


def enabled() -> bool:
    return os.environ.get("UTILS_RUST_DISCOVERY_ALLOWLIST", "").strip().lower() in _TRUE


def binary_path() -> Path | None:
    explicit = os.environ.get("UTILS_DISCOVERY_ALLOWLIST_BIN")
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


def normalize_domains(domains: Any) -> list[str]:
    return cast("list[str]", _value("normalize_domains", {"domains": domains}))


def host_in_domains(host: str, domains: list[str]) -> bool:
    return bool(_value("host_in_domains", {"host": host, "domains": domains}))
