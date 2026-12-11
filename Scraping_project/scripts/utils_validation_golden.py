"""Writes the Python results for sanitize_text and is_safe_filename (the parity goldens).

Run from Scraping_project/:  python scripts/utils_validation_golden.py
Writes utils_validation/tests/fixtures/validation_cases.txt. Each line is ``<request>\t<response>``,
both canonical JSON (sort_keys, compact, ASCII escaped). The response is ``{"ok","value","error"}``.
"""

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from src.utils import validation as v  # noqa: E402

FIXTURES = ROOT / "utils_validation" / "tests" / "fixtures"

TEXTS = [
    "", "   ", "  Hello   World  ", "a\tb\nc", "a  b", "a b", "x\x1cy", "　hi　",
    "café  naïve", "北京  日本", "a\x0bb\x0cc\rd", "longer text here with words",
    "trail  ", "x" * 50, None, 5, "​zero", "a\x1fb c",
]
LIMITS = [None, 0, 1, 5, 7, 100, -3]

FILENAMES = [
    "", ".", "..", "a", "a.txt", "a-b_c.d", "a/b", "a\\b", "x..y", "a b", "abc\n", "\n", "a\n\n",
    "é.txt", "a" * 255, "a" * 256, "a" * 255 + "\n", "file.tar.gz", "-", "_", "...", "a\x00",
    "name\t", "ü", None, 5, ".hidden", "a\n.", "x" * 254 + "\n",
]


def canon(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"))


def line(req, value):
    return canon(req) + "\t" + canon({"ok": True, "value": value, "error": None})


def main():
    lines = []
    for text in TEXTS:
        for limit in LIMITS:
            req = {"op": "sanitize_text", "args": {"text": text, "max_length": limit}}
            lines.append(line(req, v._sanitize_text_py(text, limit)))
    for name in FILENAMES:
        req = {"op": "is_safe_filename", "args": {"filename": name}}
        lines.append(line(req, v._is_safe_filename_py(name)))
    FIXTURES.mkdir(parents=True, exist_ok=True)
    (FIXTURES / "validation_cases.txt").write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    print(len(lines), "validation cases")


if __name__ == "__main__":
    main()
