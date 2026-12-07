"""Optional Rust events extractor for Stage 2 (default off).

Enable with ``STAGE2_RUST_EVENTS=1`` (on top of ``STAGE2_EVENT_EXTRACT_ENABLED``).
Binary: ``STAGE2_EVENTS_BIN`` or ``stage2_events/target/release/stage2_events[.exe]``.
The Rust side reads the HTML on stdin and prints the same events JSON string.
Parity: tests/unit/stage2/test_stage2_rust_events_parity.py.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path


def enabled() -> bool:
    return os.environ.get("STAGE2_RUST_EVENTS", "").strip().lower() in {"1", "true", "yes", "on"}


def _binary() -> Path | None:
    explicit = os.environ.get("STAGE2_EVENTS_BIN")
    if explicit:
        return Path(explicit)
    name = "stage2_events.exe" if os.name == "nt" else "stage2_events"
    path = Path(__file__).resolve().parents[3] / "stage2_events" / "target" / "release" / name
    return path if path.exists() else None


def events_json(html: str) -> str:
    """The events JSON string from the Rust extractor. Raises RuntimeError on any failure."""
    binary = _binary()
    if binary is None:
        raise RuntimeError("stage2_events binary not built")
    try:
        proc = subprocess.run(
            [str(binary)],
            input=html.encode("utf-8"),
            capture_output=True,
            timeout=120,
        )
    except (OSError, subprocess.SubprocessError, UnicodeEncodeError) as exc:
        raise RuntimeError(f"stage2_events failed: {exc}") from exc
    if proc.returncode != 0:
        raise RuntimeError(f"stage2_events exit {proc.returncode}: {proc.stderr.decode('utf-8', 'replace').strip()}")
    return proc.stdout.decode("utf-8")
