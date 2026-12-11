"""Optional Rust port of the URL allow/block rule matching and decide (default off).

Enable with ``STAGE1_RUST_URL_POLICY=1``. Binary: ``STAGE1_URL_POLICY_BIN`` or
``stage1_url_policy/target/release/stage1_url_policy[.exe]``. One JSON request per call; each call
starts a process, so this is for parity and measurement, not the hot path.
Parity: stage1_url_policy/tests/golden.rs and tests/unit/stage1/test_stage1_url_policy_parity.py.
"""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path
from typing import Any

_TRUE = {"1", "true", "yes", "on"}


def enabled() -> bool:
    return os.environ.get("STAGE1_RUST_URL_POLICY", "").strip().lower() in _TRUE


def binary_path() -> Path | None:
    explicit = os.environ.get("STAGE1_URL_POLICY_BIN")
    if explicit:
        return Path(explicit)
    name = "stage1_url_policy.exe" if os.name == "nt" else "stage1_url_policy"
    path = Path(__file__).resolve().parents[2] / "stage1_url_policy" / "target" / "release" / name
    return path if path.exists() else None


def call(op: str, args: dict[str, Any]) -> dict[str, Any]:
    """Run one op. Returns ``{"ok", "value", "error"}``. Raises RuntimeError when the bin cannot run."""
    binary = binary_path()
    if binary is None:
        raise RuntimeError("stage1_url_policy binary not built")
    try:
        request = json.dumps({"op": op, "args": args}, ensure_ascii=True)
    except (TypeError, ValueError) as exc:
        raise RuntimeError(f"stage1_url_policy request not JSON: {exc}") from exc
    try:
        proc = subprocess.run([str(binary)], input=(request + "\n").encode("utf-8"), capture_output=True, timeout=120)
    except (OSError, subprocess.SubprocessError) as exc:
        raise RuntimeError(f"stage1_url_policy failed: {exc}") from exc
    if proc.returncode != 0:
        raise RuntimeError(f"stage1_url_policy exit {proc.returncode}")
    lines = proc.stdout.decode("utf-8").splitlines()
    if len(lines) != 1:
        raise RuntimeError("stage1_url_policy returned the wrong number of rows")
    return json.loads(lines[0])


def rule_matches(rule: str, url: str) -> bool:
    out = call("rule_matches", {"rule": rule, "url": url})
    if not out.get("ok"):
        raise RuntimeError(str(out.get("error")))
    return bool(out["value"])


def decide(url: str, *, yaml_allow: list[str], yaml_block: list[str], redis_allow: list[str], redis_block: list[str]) -> dict[str, Any]:
    out = call(
        "decide",
        {"url": url, "yaml_allow": yaml_allow, "yaml_block": yaml_block, "redis_allow": redis_allow, "redis_block": redis_block},
    )
    if not out.get("ok"):
        raise RuntimeError(str(out.get("error")))
    return out["value"]
