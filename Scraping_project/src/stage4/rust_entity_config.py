"""Optional Rust port of ``config_from_mapping`` (default off).

Enable with ``STAGE4_RUST_ENTITY_CONFIG=1``. Binary: ``STAGE4_ENTITY_CONFIG_BIN`` or
``stage4_entity_config/target/release/stage4_entity_config[.exe]``. YAML loading stays in Python.
One JSON request per call; each call starts a process, so this is for parity and measurement.
Parity: stage4_entity_config/tests/golden.rs and tests/unit/stage4/test_stage4_entity_config_parity.py.
"""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path
from typing import Any, cast

_TRUE = {"1", "true", "yes", "on"}


def enabled() -> bool:
    return os.environ.get("STAGE4_RUST_ENTITY_CONFIG", "").strip().lower() in _TRUE


def _binary() -> Path | None:
    explicit = os.environ.get("STAGE4_ENTITY_CONFIG_BIN")
    if explicit:
        return Path(explicit)
    name = "stage4_entity_config.exe" if os.name == "nt" else "stage4_entity_config"
    path = Path(__file__).resolve().parents[2] / "stage4_entity_config" / "target" / "release" / name
    return path if path.exists() else None


def config_from_mapping(raw: Any, source: str) -> dict[str, Any]:
    """Run the Rust validator. Returns ``{"ok", "value", "error"}``. Raises RuntimeError when the bin
    cannot run or the raw mapping is not JSON-serialisable."""
    binary = _binary()
    if binary is None:
        raise RuntimeError("stage4_entity_config binary not built")
    try:
        request = json.dumps({"op": "config_from_mapping", "args": {"raw_json": json.dumps(raw), "source": source}},
                             ensure_ascii=True)
    except (TypeError, ValueError) as exc:
        raise RuntimeError(f"config not JSON: {exc}") from exc
    try:
        proc = subprocess.run([str(binary)], input=(request + "\n").encode("utf-8"), capture_output=True, timeout=120)
    except (OSError, subprocess.SubprocessError) as exc:
        raise RuntimeError(f"stage4_entity_config failed: {exc}") from exc
    if proc.returncode != 0:
        raise RuntimeError(f"stage4_entity_config exit {proc.returncode}")
    lines = proc.stdout.decode("utf-8").splitlines()
    if len(lines) != 1:
        raise RuntimeError("stage4_entity_config returned the wrong number of rows")
    return cast("dict[str, Any]", json.loads(lines[0]))
