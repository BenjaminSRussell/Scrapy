"""Writes the Python results for retry.ensure_retryable_statuses (the parity goldens).

Run from Scraping_project/:  python scripts/utils_retry_statuses_golden.py
Writes utils_retry_statuses/tests/fixtures/cases.txt. Each line is ``<request>\t<response>``, both canonical JSON
(sort_keys, compact, ASCII escaped). An exception is ``{"ok": false, "value": null, "error": str(exc)}``.
"""

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from src.utils import retry as rt

FIXTURES = ROOT / "utils_retry_statuses" / "tests" / "fixtures"

def canon(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"))


CODES = [None, [], [200], [500], [429], [404, 418], [500, 500, 999], [-1], [0, 1], [503, 429],
         [1000], [200, 300, 400, 500], [429, 503, 500], [7, 8, 9, 10, 11, 12], [524]]


def main():
    lines = []
    for codes in CODES:
        req = {"op": "ensure_statuses", "args": {"codes": codes}}
        value = sorted(rt.ensure_retryable_statuses(codes))
        lines.append(canon(req) + "\t" + canon({"ok": True, "value": value, "error": None}))
    FIXTURES.mkdir(parents=True, exist_ok=True)
    (FIXTURES / "cases.txt").write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    print(len(lines), "retry status cases")


if __name__ == "__main__":
    main()

