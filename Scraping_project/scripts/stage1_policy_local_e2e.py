"""Local check: Stage 1 content policy, flag off vs on, on realistic responses.

  cargo build --release --manifest-path stage1_policy/Cargo.toml --bin stage1_policy
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.stage1 import content_policy as cp  # noqa: E402

SAMPLES = [
    (b"text/html; charset=utf-8", b"<!DOCTYPE html><html><body>News</body></html>", True),
    (b"text/html", b"%PDF-1.7 mislabeled", True),
    (b"application/pdf", b"%PDF-1.4 real", True),
    (None, b"<html><p>no header</p></html>", True),
    (None, b"\x89PNG\r\n\x1a\n\x00", True),
    (b"application/json", b'{"ok": true}', True),
    (b"text/html", b"   \n", True),
    (b"text/html", b"<html>xml-ish</html>", False),
    (b" Text/HTML ;charset=latin-1", b"<body>x</body>", True),
    (b"image/jpeg", b"\xff\xd8\xff\xe0", True),
]


def _run(flag: str) -> list[tuple]:
    os.environ["STAGE1_RUST_POLICY"] = flag
    out = []
    for ct, body, is_text in SAMPLES:
        d = cp.classify(ct, body, is_text_response=is_text)
        out.append((d.parse_html, d.reason, d.media_type))
    return out


def main() -> int:
    off = _run("0")
    on = _run("1")
    if off != on:
        print("MISMATCH", [(i, a, b) for i, (a, b) in enumerate(zip(off, on, strict=True)) if a != b])
        return 1
    parsed = sum(1 for d in off if d[0])
    print(f"OK: {len(off)} responses, {parsed} sent to HTML parsing, flag-off and Rust decisions identical")
    for (ct, _, _), d in zip(SAMPLES, off, strict=True):
        print(f"    {str(ct)[:28]:<30} -> {d[1]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
