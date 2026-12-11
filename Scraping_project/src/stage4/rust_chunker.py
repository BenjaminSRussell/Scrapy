"""Optional Rust ``chunk_spans`` backend for Stage 4 (default off).

Enable with ``STAGE4_RUST_CHUNKER=1``. The binary is ``STAGE4_RUST_CHUNKER_BIN`` or
``stage4_chunker/target/release/stage4_chunker[.exe]``. Output equals the Python
``chunk_spans`` (tests/unit/test_stage4_rust_chunker_parity.py). Any failure
returns None and the caller uses the Python path.
"""

from __future__ import annotations

import json
import logging
import os
import subprocess
import threading
from pathlib import Path

logger = logging.getLogger(__name__)

_lock = threading.Lock()
_proc: subprocess.Popen | None = None
_disabled = False


def enabled() -> bool:
    return os.environ.get("STAGE4_RUST_CHUNKER", "").strip().lower() in {"1", "true", "yes", "on"} and not _disabled


def _binary() -> Path | None:
    explicit = os.environ.get("STAGE4_RUST_CHUNKER_BIN")
    if explicit:
        return Path(explicit)
    name = "stage4_chunker.exe" if os.name == "nt" else "stage4_chunker"
    path = Path(__file__).resolve().parents[2] / "stage4_chunker" / "target" / "release" / name
    return path if path.exists() else None


def _disable(reason: str) -> None:
    global _disabled, _proc
    if not _disabled:
        logger.warning("Stage 4 Rust chunker disabled, using Python: %s", reason)
    _disabled = True
    if _proc is not None:
        try:
            _proc.kill()
        except OSError:
            pass
        _proc = None


def spans(text: str, chunk_size: int, overlap: int) -> list[tuple[int, int]] | None:
    """Rust spans, or None when unavailable or the settings are invalid (Python then raises)."""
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
            _proc.stdin.write(json.dumps({"text": text, "chunk_size": chunk_size, "overlap": overlap}) + "\n")
            _proc.stdin.flush()
            reply = json.loads(_proc.stdout.readline())
            if "error" in reply:
                return None
            return [(int(a), int(b)) for a, b in reply["spans"]]
        except Exception as exc:  # noqa: BLE001 - any failure falls back to Python
            _disable(str(exc))
            return None
