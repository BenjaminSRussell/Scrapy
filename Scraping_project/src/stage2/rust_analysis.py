"""Optional Rust HTML-metrics backend for Stage 2 (default off).

Enable with ``STAGE2_RUST_ANALYSIS=1``. The binary is ``STAGE2_RUST_ANALYSIS_BIN`` or
``stage2_analysis/target/release/stage2_analysis[.exe]``. Text, counts, quality
score and pdf links match ``IntelligentAnalyzer._analyze_html`` (see
tests/unit/test_stage2_rust_analysis_parity.py). Any failure returns None and the
caller uses the Python path.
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
    return os.environ.get("STAGE2_RUST_ANALYSIS", "").strip().lower() in {"1", "true", "yes", "on"} and not _disabled


def _binary() -> Path | None:
    explicit = os.environ.get("STAGE2_RUST_ANALYSIS_BIN")
    if explicit:
        return Path(explicit)
    name = "stage2_analysis.exe" if os.name == "nt" else "stage2_analysis"
    path = Path(__file__).resolve().parents[2] / "stage2_analysis" / "target" / "release" / name
    return path if path.exists() else None


def _disable(reason: str) -> None:
    global _disabled, _proc
    if not _disabled:
        logger.warning("Stage 2 Rust MinHash disabled, using Python: %s", reason)
    _disabled = True
    if _proc is not None:
        try:
            _proc.kill()
        except OSError:
            pass
        _proc = None


def metrics(html: str) -> dict | None:
    """Rust metrics for ``html`` or None when unavailable."""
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
                    [str(binary)],
                    stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE,
                    text=True,
                    encoding="utf-8",
                )
            assert _proc.stdin is not None and _proc.stdout is not None
            _proc.stdin.write(json.dumps({"html": html}) + "\n")
            _proc.stdin.flush()
            result = json.loads(_proc.stdout.readline())["metrics"]
            if not isinstance(result, dict) or "word_count" not in result:
                raise ValueError("bad metrics")
            return result
        except Exception as exc:  # noqa: BLE001 - any failure falls back to Python
            _disable(str(exc))
            return None
