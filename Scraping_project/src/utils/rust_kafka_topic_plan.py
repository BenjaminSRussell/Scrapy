"""Optional Rust port of the spec assembly in kafka_topics.topic_plan (default off).

Enable with ``UTILS_RUST_KAFKA_TOPIC_PLAN=1``. Binary: ``UTILS_KAFKA_TOPIC_PLAN_BIN`` or
``utils_kafka_topic_plan/target/release/utils_kafka_topic_plan[.exe]``. One JSON request per call (a process
per call): parity and measurement, not the hot path. Python does the config reads and coercions.
Parity: utils_kafka_topic_plan/tests/golden.rs and tests/unit/test_utils_kafka_topic_plan_parity.py.
"""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path
from typing import Any, cast

_TRUE = {"1", "true", "yes", "on"}
CRATE = "utils_kafka_topic_plan"


def enabled() -> bool:
    return os.environ.get("UTILS_RUST_KAFKA_TOPIC_PLAN", "").strip().lower() in _TRUE


def binary_path() -> Path | None:
    explicit = os.environ.get("UTILS_KAFKA_TOPIC_PLAN_BIN")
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


def plan(entries: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out = call("plan", {"entries": entries})
    if not out.get("ok"):
        raise RuntimeError(str(out.get("error")))
    return list(out["value"])
