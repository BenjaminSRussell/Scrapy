"""Writes the Python results for the split_stage2_results partition (the parity goldens).

Run from Scraping_project/:  python scripts/stage2_split_rules_golden.py
Writes stage2_split_rules/tests/fixtures/cases.txt. Each line is ``<request>\t<response>``, both canonical JSON
(sort_keys, compact, ASCII escaped). Exhaustive over every has_error pattern for 0 to 5 dict rows.
"""

import itertools
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from src.stage2 import stage2_worker as W  # noqa: E402

FIXTURES = ROOT / "stage2_split_rules" / "tests" / "fixtures"


def canon(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"))


def main():
    lines = []
    for n in range(6):
        for errors in itertools.product([False, True], repeat=n):
            rows = [{"i": k, "has_error": e} for k, e in enumerate(errors)]
            accepted, quarantined = W.split_stage2_results_py(rows)
            value = {"accepted": [r["i"] for r in accepted], "quarantined": [r["i"] for r in quarantined]}
            args = {"errors": list(errors)}
            lines.append(canon({"op": "partition", "args": args}) + "\t"
                         + canon({"ok": True, "value": value, "error": None}))
    FIXTURES.mkdir(parents=True, exist_ok=True)
    (FIXTURES / "cases.txt").write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    print(len(lines), "split partition cases")


if __name__ == "__main__":
    main()
