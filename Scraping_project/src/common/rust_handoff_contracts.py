"""Optional Rust port of the chunk handoff validator and the js_spider_queue helpers (default off).

Flags: ``STAGE3_RUST_CHUNK_HANDOFF=1`` routes ``validate_handoff`` through Rust;
``STAGE1_RUST_JS_QUEUE=1`` routes ``js_spider_enabled`` (when a config object is passed) through Rust.
Binary: ``HANDOFF_CONTRACTS_BIN`` or ``handoff_contracts/target/release/handoff_contracts[.exe]``.
One request per call; each call starts a process, so this is for parity and measurement.
Parity: handoff_contracts/tests/golden.rs and tests/unit/stage3/test_handoff_contracts_parity.py.
"""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path
from typing import Any, cast

_TRUE = {"1", "true", "yes", "on"}


def chunk_enabled() -> bool:
    return os.environ.get("STAGE3_RUST_CHUNK_HANDOFF", "").strip().lower() in _TRUE


def js_enabled() -> bool:
    return os.environ.get("STAGE1_RUST_JS_QUEUE", "").strip().lower() in _TRUE


def _binary() -> Path | None:
    explicit = os.environ.get("HANDOFF_CONTRACTS_BIN")
    if explicit:
        return Path(explicit)
    name = "handoff_contracts.exe" if os.name == "nt" else "handoff_contracts"
    path = Path(__file__).resolve().parents[2] / "handoff_contracts" / "target" / "release" / name
    return path if path.exists() else None


def call(op: str, args: dict[str, Any]) -> dict[str, Any]:
    """Run one op. Returns ``{"ok", "value", "error"}``. Raises RuntimeError if the bin fails."""
    binary = _binary()
    if binary is None:
        raise RuntimeError("handoff_contracts binary not built")
    try:
        request = json.dumps({"op": op, "args": args}, ensure_ascii=True)
    except (TypeError, ValueError) as exc:
        raise RuntimeError(f"handoff_contracts request not JSON: {exc}") from exc
    try:
        proc = subprocess.run([str(binary)], input=(request + "\n").encode("utf-8"), capture_output=True, timeout=120)
    except (OSError, subprocess.SubprocessError) as exc:
        raise RuntimeError(f"handoff_contracts failed: {exc}") from exc
    if proc.returncode != 0:
        raise RuntimeError(f"handoff_contracts exit {proc.returncode}")
    lines = proc.stdout.decode("utf-8").splitlines()
    if len(lines) != 1:
        raise RuntimeError("handoff_contracts returned the wrong number of rows")
    return cast("dict[str, Any]", json.loads(lines[0]))
