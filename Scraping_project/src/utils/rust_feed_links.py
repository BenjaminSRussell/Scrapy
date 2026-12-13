"""Optional Rust port of the pure link-choice logic in feed_parser (default off).

Enable with ``UTILS_RUST_FEED_LINKS=1``. Binary: ``UTILS_FEED_LINKS_BIN`` or
``stage1_feed_links/target/release/stage1_feed_links[.exe]``. One JSON request per call (a process per call):
parity and measurement, not the hot path.
Parity: stage1_feed_links/tests/golden.rs and tests/unit/test_stage1_feed_links_parity.py.
"""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path
from typing import Any, cast

_TRUE = {"1", "true", "yes", "on"}
CRATE = "stage1_feed_links"


def enabled() -> bool:
    return os.environ.get("UTILS_RUST_FEED_LINKS", "").strip().lower() in _TRUE


def binary_path() -> Path | None:
    explicit = os.environ.get("UTILS_FEED_LINKS_BIN")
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


def kind(name: str) -> str:
    return str(_value("kind", {"name": name}))


def rss_choose(items: list[dict[str, Any]]) -> list[str | None]:
    return list(_value("rss_choose", {"items": items}))


def atom_choose(entries: list[dict[str, Any]]) -> list[str | None]:
    return list(_value("atom_choose", {"entries": entries}))


def unique(urls: list[str], limit: int) -> list[str]:
    return list(_value("unique", {"urls": urls, "limit": limit}))
