"""Optional Rust port of ingest_contract.missing_ingest_fields (default off).

Enable with ``UTILS_RUST_INGEST_CONTRACT=1``. Binary: ``UTILS_INGEST_CONTRACT_BIN`` or
``core_ingest_contract/target/release/core_ingest_contract[.exe]``. One JSON request per call (a process per call):
parity and measurement, not the hot path.
Parity: core_ingest_contract/tests/golden.rs and tests/unit/test_core_ingest_contract_parity.py.
"""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path
from typing import Any, cast

_TRUE = {"1", "true", "yes", "on"}
CRATE = "core_ingest_contract"


def enabled() -> bool:
    return os.environ.get("UTILS_RUST_INGEST_CONTRACT", "").strip().lower() in _TRUE


def binary_path() -> Path | None:
    explicit = os.environ.get("UTILS_INGEST_CONTRACT_BIN")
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

def missing_fields(record: dict[str, Any]) -> list[str]:
    out = call("missing_fields", {"record": record})
    if not out.get("ok"):
        raise RuntimeError(str(out.get("error")))
    return [str(x) for x in out["value"]]
