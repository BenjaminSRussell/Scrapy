"""Optional Rust MinHash backend for Stage 3 (default off).

Enable with ``STAGE3_RUST_MINHASH=1``. The binary is ``STAGE3_MINHASH_BIN`` or
``stage3_minhash/target/release/stage3_minhash[.exe]``. Fingerprints are
bit-identical to ``MinHash(scheme="legacy")`` (see
tests/unit/test_stage3_minhash_rust_parity.py), so Redis fingerprints stay valid
either way. Any failure returns None and the caller uses the Python path.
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
    return os.environ.get("STAGE3_RUST_MINHASH", "").strip().lower() in {"1", "true", "yes", "on"} and not _disabled


def _binary() -> Path | None:
    explicit = os.environ.get("STAGE3_MINHASH_BIN")
    if explicit:
        return Path(explicit)
    name = "stage3_minhash.exe" if os.name == "nt" else "stage3_minhash"
    path = Path(__file__).resolve().parents[2] / "stage3_minhash" / "target" / "release" / name
    return path if path.exists() else None


def _disable(reason: str) -> None:
    global _disabled, _proc
    if not _disabled:
        logger.warning("Stage 3 Rust MinHash disabled, using Python: %s", reason)
    _disabled = True
    if _proc is not None:
        try:
            _proc.kill()
        except OSError:
            pass
        _proc = None


def hashvalues(text: str, num_perm: int = 128) -> list[int] | None:
    """Rust fingerprint for ``text`` or None when unavailable."""
    global _proc
    if not enabled() or num_perm != 128:
        return None
    with _lock:
        try:
            if _proc is None or _proc.poll() is not None:
                binary = _binary()
                if binary is None:
                    _disable("binary not built")
                    return None
                _proc = subprocess.Popen(
                    [str(binary), str(num_perm)],
                    stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE,
                    text=True,
                    encoding="utf-8",
                )
            assert _proc.stdin is not None and _proc.stdout is not None
            _proc.stdin.write(json.dumps({"text": text}) + "\n")
            _proc.stdin.flush()
            line = _proc.stdout.readline()
            values = json.loads(line)["hashvalues"]
            if len(values) != num_perm:
                raise ValueError("wrong hash count")
            return [int(v) for v in values]
        except Exception as exc:  # noqa: BLE001 - any failure falls back to Python
            _disable(str(exc))
            return None
