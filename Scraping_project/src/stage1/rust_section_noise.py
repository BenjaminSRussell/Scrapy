"""Optional Rust URL classifier for the Stage 1 section-noise trap check (default off).

Enable with ``STAGE1_RUST_SECTION_NOISE=1``. Binary: ``STAGE1_SECTION_BIN`` or
``stage1_policy/target/release/section_noise[.exe]``. The bin reads one URL per line on stdin and
prints ``{"section":...,"trap":...}`` per line. Parity: tests/unit/stage1/test_stage1_section_parity.py.
Each call starts a process, so this is for parity and measurement, not for the hot path.
"""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path


def enabled() -> bool:
    return os.environ.get("STAGE1_RUST_SECTION_NOISE", "").strip().lower() in {"1", "true", "yes", "on"}


def _binary() -> Path | None:
    explicit = os.environ.get("STAGE1_SECTION_BIN")
    if explicit:
        return Path(explicit)
    name = "section_noise.exe" if os.name == "nt" else "section_noise"
    path = Path(__file__).resolve().parents[2] / "stage1_policy" / "target" / "release" / name
    return path if path.exists() else None


def classify_many(urls: list[str]) -> list[dict]:
    """``{"section", "trap"}`` per URL. Raises RuntimeError on any failure or unsafe input."""
    if any("\n" in u or "\r" in u for u in urls):
        raise RuntimeError("URL contains a line break")
    binary = _binary()
    if binary is None:
        raise RuntimeError("section_noise binary not built")
    payload = "".join(u + "\n" for u in urls).encode("utf-8")
    try:
        proc = subprocess.run([str(binary)], input=payload, capture_output=True, timeout=120)
    except (OSError, subprocess.SubprocessError, UnicodeEncodeError) as exc:
        raise RuntimeError(f"section_noise failed: {exc}") from exc
    if proc.returncode != 0:
        raise RuntimeError(f"section_noise exit {proc.returncode}")
    rows = [json.loads(line) for line in proc.stdout.decode("utf-8").splitlines()]
    if len(rows) != len(urls):
        raise RuntimeError("section_noise returned a different number of rows")
    return rows
