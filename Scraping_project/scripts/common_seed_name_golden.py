"""Writes the Python results for seed_sets._validate_name (name check) (the parity goldens).

Run from Scraping_project/:  python scripts/common_seed_name_golden.py
Writes common_seed_name/tests/fixtures/cases.txt. Each line is ``<request>\t<response>``, both canonical JSON
(sort_keys, compact, ASCII escaped). An exception is ``{"ok": false, "value": null, "error": str(exc)}``.
"""

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from src.common import seed_sets as ss

FIXTURES = ROOT / "common_seed_name" / "tests" / "fixtures"

def canon(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"))


NAMES = ["", None, "a", "  b  ", "x" * 64, "x" * 65, "-a", "a b", "a_b.c-d", "é", "a\n", "\tz", "a/b", "9", "_x",
         "a" + "." * 63, "a" + "." * 64, "\u00a0ok\u00a0", "\x1cq\x1f", "A", "Zz9", "a\u2003b", "a..b"]


def main():
    lines = []
    for name in NAMES:
        req = {"op": "validate_name", "args": {"name": name}}
        stripped = (name or "").strip()
        try:
            resp = {"ok": True, "value": ss._validate_name_py(name), "error": None}
        except ValueError:
            resp = {"ok": False, "value": stripped, "error": "invalid"}
        lines.append(canon(req) + "\t" + canon(resp))
    FIXTURES.mkdir(parents=True, exist_ok=True)
    (FIXTURES / "cases.txt").write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    print(len(lines), "seed name cases")


if __name__ == "__main__":
    main()

