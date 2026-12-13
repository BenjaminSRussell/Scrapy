"""Optional Rust port of the pure rules in js_priority_queue (default off).

Enable with ``UTILS_RUST_JS_QUEUE_RULES=1``. Binary: ``UTILS_JS_QUEUE_RULES_BIN`` or
``stage1_js_queue_rules/target/release/stage1_js_queue_rules[.exe]``. One JSON request per call (a process per
call): parity and measurement, not the hot path. Covers the overflow count, the priority distribution and the
fallback JS priority. The Redis ops stay in Python behind the QueueStore protocol.
Parity: stage1_js_queue_rules/tests/golden.rs and tests/unit/test_stage1_js_queue_rules_parity.py.
"""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path
from typing import Any, cast

_TRUE = {"1", "true", "yes", "on"}
CRATE = "stage1_js_queue_rules"


def enabled() -> bool:
    return os.environ.get("UTILS_RUST_JS_QUEUE_RULES", "").strip().lower() in _TRUE


def binary_path() -> Path | None:
    explicit = os.environ.get("UTILS_JS_QUEUE_RULES_BIN")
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


def overflow_count(size: int, max_size: int) -> int:
    return int(_value("overflow_count", {"size": int(size), "max_size": int(max_size)}))


def distribution(priorities: list[int]) -> dict[str, int]:
    return {k: int(v) for k, v in _value("distribution", {"priorities": [int(p) for p in priorities]}).items()}


def fallback_priority(base: int, framework: str | None, is_spa: bool, url: str) -> int:
    return int(_value("fallback_priority", {"base": int(base), "framework": framework, "is_spa": bool(is_spa), "url": url}))
