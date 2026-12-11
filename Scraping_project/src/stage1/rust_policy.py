"""Optional Rust content policy for Stage 1 (default off).

Enable with ``STAGE1_RUST_POLICY=1``. Binary: ``STAGE1_POLICY_BIN`` or
``stage1_policy/target/release/stage1_policy[.exe]``. Only bytes/None Content-Type
values go to Rust (what Scrapy provides); anything else stays in Python.
Parity: tests/unit/stage1/test_stage1_rust_policy_parity.py.
"""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path
from typing import Any


def enabled() -> bool:
    return os.environ.get("STAGE1_RUST_POLICY", "").strip().lower() in {"1", "true", "yes", "on"}


def _binary() -> Path | None:
    explicit = os.environ.get("STAGE1_POLICY_BIN")
    if explicit:
        return Path(explicit)
    name = "stage1_policy.exe" if os.name == "nt" else "stage1_policy"
    path = Path(__file__).resolve().parents[2] / "stage1_policy" / "target" / "release" / name
    return path if path.exists() else None


def supports(content_type: Any) -> bool:
    return content_type is None or isinstance(content_type, (bytes, bytearray))


def classify_many(items: list[tuple[Any, bytes, bool]]) -> list[dict[str, Any]]:
    """One subprocess for many responses. Raises RuntimeError on any failure."""
    binary = _binary()
    if binary is None:
        raise RuntimeError("stage1_policy binary not built")
    lines = []
    for content_type, body, is_text in items:
        ct = None if content_type is None else bytes(content_type).hex()
        lines.append(json.dumps({"ct": ct, "body": bytes(body or b"").hex(), "text": bool(is_text)}))
    try:
        proc = subprocess.run(
            [str(binary)],
            input="\n".join(lines) + "\n",
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=120,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise RuntimeError(f"stage1_policy failed: {exc}") from exc
    if proc.returncode != 0:
        raise RuntimeError(f"stage1_policy exit {proc.returncode}: {proc.stderr.strip()}")
    replies = [json.loads(line) for line in proc.stdout.splitlines() if line.strip()]
    if len(replies) != len(items):
        raise RuntimeError("stage1_policy reply count mismatch")
    return replies
