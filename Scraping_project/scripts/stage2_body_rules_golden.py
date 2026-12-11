"""Writes the Python results for _decode_body with no declared charset (the parity goldens).

Run from Scraping_project/:  python scripts/stage2_body_rules_golden.py
Writes stage2_body_rules/tests/fixtures/cases.txt. Each line is ``<request>\t<response>``, both canonical JSON
(sort_keys, compact, ASCII escaped). Covers every single byte, and every pair of bytes from a set of
boundary values (ASCII, cp1252 high bytes, undefined bytes, UTF-8 lead and continuation bytes, surrogates).
"""

import itertools
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from src.stage2 import stage2_worker as W  # noqa: E402

FIXTURES = ROOT / "stage2_body_rules" / "tests" / "fixtures"
BOUNDARY = [0x00, 0x41, 0x7F, 0x80, 0x81, 0x8D, 0x8F, 0x90, 0x9D, 0x9F, 0xA0, 0xC3, 0xA9, 0xE2, 0xED, 0xF0, 0xFF]


def canon(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"))


def main():
    bodies = [bytes([b]) for b in range(256)]
    bodies += [bytes(pair) for pair in itertools.product(BOUNDARY, repeat=2)]
    bodies += [b"", b"\xef\xbb\xbfabc", b"\xe2\x82\xac", b"\xe2\x82", b"\xed\xa0\x80", "café".encode()]
    lines = []
    for body in bodies:
        args = {"body": body.hex()}
        value = W._decode_body_py(body, None)
        lines.append(canon({"op": "decode", "args": args}) + "\t"
                     + canon({"ok": True, "value": value, "error": None}))
    FIXTURES.mkdir(parents=True, exist_ok=True)
    (FIXTURES / "cases.txt").write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    print(len(lines), "decode body cases")


if __name__ == "__main__":
    main()
