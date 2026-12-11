"""Optional Rust people-directory extractor for Stage 2 (default off).

Enable with ``STAGE2_RUST_PEOPLE=1``, on top of ``PEOPLE_DIRECTORY_PARSE_ENABLED``.
Binary: ``STAGE2_PEOPLE_BIN`` or ``stage2_events/target/release/stage2_people[.exe]``.
The binary reads the HTML on stdin, takes ``--url``, and prints the same list of records
as ``to_record()`` in compact JSON. Parity: tests/unit/stage2/test_stage2_people_parity.py.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path


def enabled() -> bool:
    return os.environ.get("STAGE2_RUST_PEOPLE", "").strip().lower() in {"1", "true", "yes", "on"}


def _binary() -> Path | None:
    explicit = os.environ.get("STAGE2_PEOPLE_BIN")
    if explicit:
        return Path(explicit)
    name = "stage2_people.exe" if os.name == "nt" else "stage2_people"
    path = Path(__file__).resolve().parents[3] / "stage2_events" / "target" / "release" / name
    return path if path.exists() else None


def people_json(html: str, source_url: str) -> str:
    """The people JSON string from the Rust extractor. Raises RuntimeError on any failure."""
    binary = _binary()
    if binary is None:
        raise RuntimeError("stage2_people binary not built")
    try:
        proc = subprocess.run(
            [str(binary), "--url", source_url],
            input=html.encode("utf-8"),
            capture_output=True,
            timeout=120,
        )
    except (OSError, subprocess.SubprocessError, UnicodeEncodeError) as exc:
        raise RuntimeError(f"stage2_people failed: {exc}") from exc
    if proc.returncode != 0:
        raise RuntimeError(f"stage2_people exit {proc.returncode}: {proc.stderr.decode('utf-8', 'replace').strip()}")
    return proc.stdout.decode("utf-8")
