"""Optional Rust port of the claim token choice in stage2_claim_key (default off).

Enable with ``STAGE2_RUST_CLAIM_RULES=1``. Binary: ``STAGE2_CLAIM_RULES_BIN`` or
``stage2_claim_rules/target/release/stage2_claim_rules[.exe]``. One JSON request per call (a process per call):
parity and measurement, not the hot path. A non-ASCII ``url_hash`` is declined (``None``) and the Python path runs,
because ``str.strip()`` on non-ASCII text is not reproduced in Rust.
Parity: stage2_claim_rules/tests/golden.rs and tests/unit/stage2/test_stage2_claim_rules_parity.py.
"""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path
from typing import Any, cast

_TRUE = {"1", "true", "yes", "on"}
CRATE = "stage2_claim_rules"


def enabled() -> bool:
    return os.environ.get("STAGE2_RUST_CLAIM_RULES", "").strip().lower() in _TRUE


def binary_path() -> Path | None:
    explicit = os.environ.get("STAGE2_CLAIM_RULES_BIN")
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


def claim_token(url: str, url_hash: str | None) -> str | None:
    """The token, or None when Rust declined (non-ASCII ``url_hash``)."""
    out = call("claim_token", {"url": url, "url_hash": url_hash})
    if out.get("error") == "declined":
        return None
    if not out.get("ok"):
        raise RuntimeError(str(out.get("error")))
    return str(out["value"])
