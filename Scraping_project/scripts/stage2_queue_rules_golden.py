"""Writes the Python results for the plan_queue_updates branch table (the parity goldens).

Run from Scraping_project/:  python scripts/stage2_queue_rules_golden.py
Writes stage2_queue_rules/tests/fixtures/cases.txt. Each line is ``<request>\t<response>``, both canonical JSON
(sort_keys, compact, ASCII escaped). Exhaustive over has_url, has_error, over_max and terminal (None or bool).
"""

import itertools
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from src.stage2 import stage2_worker as W  # noqa: E402

FIXTURES = ROOT / "stage2_queue_rules" / "tests" / "fixtures"


def canon(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"))


def main():
    lines = []
    for has_url, has_error, over, terminal in itertools.product(
        [False, True], [False, True], [False, True], [None, False, True]
    ):
        args = {"has_url": has_url, "has_error": has_error, "over_max": over, "terminal": terminal}
        value = W._queue_step_py(has_url, has_error, over, terminal)
        lines.append(canon({"op": "queue_step", "args": args}) + "\t"
                     + canon({"ok": True, "value": value, "error": None}))
    FIXTURES.mkdir(parents=True, exist_ok=True)
    (FIXTURES / "cases.txt").write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    print(len(lines), "stage2 queue step cases")


if __name__ == "__main__":
    main()
