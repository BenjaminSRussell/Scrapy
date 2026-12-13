"""Optional Rust port of kafka_consumer_groups.client_id_for_group (default off).

Enable with ``UTILS_RUST_CONSUMER_CLIENT_ID=1``. Binary: ``UTILS_CONSUMER_CLIENT_ID_BIN`` or
``utils_consumer_client_id/target/release/utils_consumer_client_id[.exe]``. One JSON request per call (a process per call):
parity and measurement, not the hot path.
Parity: utils_consumer_client_id/tests/golden.rs and tests/unit/test_utils_consumer_client_id_parity.py.
"""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path
from typing import Any, cast

_TRUE = {"1", "true", "yes", "on"}
CRATE = "utils_consumer_client_id"


def enabled() -> bool:
    return os.environ.get("UTILS_RUST_CONSUMER_CLIENT_ID", "").strip().lower() in _TRUE


def binary_path() -> Path | None:
    explicit = os.environ.get("UTILS_CONSUMER_CLIENT_ID_BIN")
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

def client_id(group_id: str, suffix: str) -> dict[str, Any]:
    """Raw response. ``ok`` false carries the SharedConsumerGroupError message."""
    return call("client_id", {"group_id": group_id, "suffix": suffix})
