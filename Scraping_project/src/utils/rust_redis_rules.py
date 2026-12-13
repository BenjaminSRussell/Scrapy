"""Optional Rust port of the pure rules in src/utils/redis.py (default off).

Enable with ``UTILS_RUST_REDIS_RULES=1``. Binary: ``UTILS_REDIS_RULES_BIN`` or
``utils_redis_rules/target/release/utils_redis_rules[.exe]``. One JSON request per call (a process per call):
parity and measurement, not the hot path. Covers the site-id pattern, the seen-set key format, the
circuit-breaker key digest and the shed-or-block choice. Non-ASCII site ids and prefixes are declined (returned
as None) so the Python path keeps its str semantics.
Parity: utils_redis_rules/tests/golden.rs and tests/unit/test_utils_redis_rules_parity.py.
"""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path
from typing import Any, cast

_TRUE = {"1", "true", "yes", "on"}
CRATE = "utils_redis_rules"


def enabled() -> bool:
    return os.environ.get("UTILS_RUST_REDIS_RULES", "").strip().lower() in _TRUE


def binary_path() -> Path | None:
    explicit = os.environ.get("UTILS_REDIS_RULES_BIN")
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


def site_id_ok(candidate: str) -> bool | None:
    """True/False for an ASCII candidate; None when declined (non-ASCII, Python decides)."""
    value = _checked("site_id_ok", {"candidate": candidate})["value"]
    return None if value is None else bool(value)


def seen_set_key(site: str, prefix: str) -> tuple[str | None, str | None]:
    """``(key, None)``, ``(None, "bad_prefix")``, or ``(None, None)`` when declined (non-ASCII)."""
    out = _checked("seen_set_key", {"site": site, "prefix": prefix})
    if out["error"] is not None:
        return None, str(out["error"])
    return out["value"], None


def circuit_keys(name: str, host: str) -> tuple[str, str]:
    state, fail = _checked("circuit_keys", {"name": name, "host": host})["value"]
    return str(state), str(fail)


def shed_or_block(shed_mode: bool, low_priority: bool, exhausted: bool) -> str:
    return str(_checked("shed_or_block", {"shed_mode": bool(shed_mode), "low_priority": bool(low_priority),
                                          "exhausted": bool(exhausted)})["value"])
