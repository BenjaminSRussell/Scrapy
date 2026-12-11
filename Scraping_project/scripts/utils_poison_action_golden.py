"""Writes the Python results for kafka_poison_policy.poison_action (the parity goldens).

Run from Scraping_project/:  python scripts/utils_poison_action_golden.py
Writes utils_poison_action/tests/fixtures/cases.txt. Each line is ``<request>\t<response>``, both canonical JSON
(sort_keys, compact, ASCII escaped). An exception is ``{"ok": false, "value": null, "error": str(exc)}``.
"""

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from src.utils import kafka_poison_policy as kp

FIXTURES = ROOT / "utils_poison_action" / "tests" / "fixtures"

def canon(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"))


FAILURES = [-1, 0, 1, 2, 3, 5, 10]
LIMITS = [-3, 0, 1, 2, 3, 5, 100]


def main():
    lines = []
    for failures in FAILURES:
        for limit in LIMITS:
            req = {"op": "poison_action", "args": {"failures": failures, "max_failures": limit}}
            value = kp._poison_action_py(failures, limit)
            resp = {"ok": True, "value": value, "error": None}
            lines.append(canon(req) + "\t" + canon(resp))
    FIXTURES.mkdir(parents=True, exist_ok=True)
    (FIXTURES / "cases.txt").write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    print(len(lines), "poison action cases")


if __name__ == "__main__":
    main()

