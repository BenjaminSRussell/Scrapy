"""Optional Rust ``load_sitemap_jsonl`` backend for Stage 1 handoff (default off).

Enable with ``STAGE1_RUST_DISCOVERY=1``. The binary is ``STAGE1_RUST_DISCOVERY_BIN`` or
``stage1_discovery/target/release/stage1_discovery[.exe]``. Output equals
``discovery_handoff.read_sitemap_jsonl``: ``(urls, checksum, codes)`` with the same
per-line error codes and ``PARSE_FAIL`` marker (tests/unit/test_stage1_rust_discovery_parity.py).
Failure, an unsupported JSON dialect or a missing file returns None so the Python path
runs (and raises its own errors).
"""

from __future__ import annotations

import json
import logging
import os
import subprocess
import threading
from pathlib import Path

from src.stage1.discovery_errors import DiscoveryErrorCode, coerce_error_code

logger = logging.getLogger(__name__)

_lock = threading.Lock()
_proc: subprocess.Popen | None = None
_disabled = False


def enabled() -> bool:
    return os.environ.get("STAGE1_RUST_DISCOVERY", "").strip().lower() in {"1", "true", "yes", "on"} and not _disabled


def _binary() -> Path | None:
    explicit = os.environ.get("STAGE1_RUST_DISCOVERY_BIN")
    if explicit:
        return Path(explicit)
    name = "stage1_discovery.exe" if os.name == "nt" else "stage1_discovery"
    path = Path(__file__).resolve().parents[2] / "stage1_discovery" / "target" / "release" / name
    return path if path.exists() else None


def _disable(reason: str) -> None:
    global _disabled, _proc
    if not _disabled:
        logger.warning("Stage 1 Rust discovery disabled, using Python: %s", reason)
    _disabled = True
    if _proc is not None:
        try:
            _proc.kill()
        except OSError:
            pass
        _proc = None


def load_sitemap_jsonl(path: str | Path) -> tuple[list[str], str, list[DiscoveryErrorCode]] | None:
    global _proc
    if not enabled():
        return None
    with _lock:
        try:
            if _proc is None or _proc.poll() is not None:
                binary = _binary()
                if binary is None:
                    _disable("binary not built")
                    return None
                _proc = subprocess.Popen(
                    [str(binary)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, encoding="utf-8"
                )
            assert _proc.stdin is not None and _proc.stdout is not None
            _proc.stdin.write(json.dumps({"path": str(path)}) + "\n")
            _proc.stdin.flush()
            reply = json.loads(_proc.stdout.readline())
            if "urls" not in reply or "error_codes" not in reply or "garbage" not in reply:
                return None  # declined, or a stale binary without error codes
            urls = [str(u) for u in reply["urls"]]
            codes: list[DiscoveryErrorCode] = []
            for raw_code in reply["error_codes"]:
                code = coerce_error_code(raw_code)
                if code is not None and code is not DiscoveryErrorCode.OK:
                    codes.append(code)
            if int(reply["garbage"]) and urls:
                codes.append(DiscoveryErrorCode.PARSE_FAIL)
            return urls, str(reply["checksum"]), codes
        except Exception as exc:  # noqa: BLE001 - any failure falls back to Python
            _disable(str(exc))
            return None
