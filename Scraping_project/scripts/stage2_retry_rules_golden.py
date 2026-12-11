"""Writes the Python results for the stage2 retry rules (the parity goldens).

Run from Scraping_project/:  python scripts/stage2_retry_rules_golden.py
Writes stage2_retry_rules/tests/fixtures/cases.txt. Each line is ``<request>\t<response>``, both canonical JSON
(sort_keys, compact, ASCII escaped). Declined inputs (the Rust side returns error "declined") store that decline.
"""

import itertools
import json
import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from src.stage2 import stage2_worker as W  # noqa: E402

FIXTURES = ROOT / "stage2_retry_rules" / "tests" / "fixtures"

RETRY_VALUES = [
    None, "", "  ", "0", "1", "1.5", "-2", "+3", "abc", "1e3", "1_000", "nan", "inf", "-inf", "Infinity",
    "NaN", " 2.5 ", "\t7\n", "1.2.3", ".5", "5.", "1e", "é5", "1\x1c", "-0", "2e308", "0x10", "+nan",
    "-nan", "120", "  -1  ", "3600.25", "1e-3", "1١", "\x0b4\x0c",
]
ERROR_EXACT = [None, "invalid_url", "robots_disallowed", "other", "ssrf_blocked:x"]
ERROR_TEXT = [
    "", "ssrf_blocked:x", "soft_ban:captcha", "invalid_url", "robots_disallowed", "x", "SSRF_BLOCKED:",
    "soft_ban:", "soft_bans", "ssrf_blocked", "é", "robots_disallowed ",
]
CODES = [-1, 0, 200, 299, 399, 400, 404, 407, 408, 409, 429, 430, 499, 500, 503, 599, 600, 2**62, -(2**63)]


def canon(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"))


def expected_retry(value):
    if value is not None and (not value.isascii() or "_" in value):
        return {"ok": True, "value": None, "error": "declined"}
    got = W._parse_retry_after_py(value)
    if got is None:
        return {"ok": True, "value": None, "error": None}
    return {"ok": True, "value": struct.pack(">d", got).hex(), "error": None}


def main():
    lines = []
    for v in RETRY_VALUES:
        lines.append(canon({"op": "parse_retry_after", "args": {"value": v}}) + "\t" + canon(expected_retry(v)))
    for exact, text in itertools.product(ERROR_EXACT, ERROR_TEXT):
        value = W._classify_error_py(exact, text, W.SOFT_BAN_PREFIX)
        lines.append(canon({"op": "classify_error", "args": {"exact": exact, "text": text,
                                                           "soft_prefix": W.SOFT_BAN_PREFIX}}) + "\t"
                     + canon({"ok": True, "value": value, "error": None}))
    for code in CODES:
        lines.append(canon({"op": "code_terminal", "args": {"code": code}}) + "\t"
                     + canon({"ok": True, "value": bool(W._code_terminal_py(code)), "error": None}))
    FIXTURES.mkdir(parents=True, exist_ok=True)
    (FIXTURES / "cases.txt").write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    print(len(lines), "stage2 retry rule cases")


if __name__ == "__main__":
    main()
