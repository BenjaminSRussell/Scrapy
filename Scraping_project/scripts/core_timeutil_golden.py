"""Writes the Python results for timeutil.utc_now_iso (the parity goldens).

Run from Scraping_project/:  python scripts/core_timeutil_golden.py
Writes core_timeutil/tests/fixtures/cases.txt. Each line is ``<request>\t<response>``, both canonical JSON
(sort_keys, compact, ASCII escaped). An exception is ``{"ok": false, "value": null, "error": str(exc)}``.
"""

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from datetime import datetime, timezone

from src.core import timeutil as tu

FIXTURES = ROOT / "core_timeutil" / "tests" / "fixtures"

def canon(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"))


MOMENTS = [
    (2026, 10, 7, 22, 30, 0, 123456), (2026, 1, 1, 0, 0, 0, 0), (1, 1, 1, 0, 0, 0, 0),
    (9999, 12, 31, 23, 59, 59, 999999), (2000, 2, 29, 12, 0, 0, 1), (2026, 6, 15, 8, 5, 3, 500),
    (1970, 1, 1, 0, 0, 0, 0), (2026, 12, 31, 23, 59, 59, 0), (999, 3, 4, 5, 6, 7, 8), (2026, 7, 4, 0, 0, 0, 100000),
    (1999, 12, 31, 12, 30, 45, 1000), (2038, 1, 19, 3, 14, 8, 0), (2026, 3, 8, 1, 59, 59, 999999),
    (2027, 11, 7, 6, 0, 0, 5), (10000 - 1, 1, 1, 1, 1, 1, 1),
]


def main():
    lines = []
    for parts in MOMENTS:
        moment = datetime(*parts, tzinfo=timezone.utc)
        req = {"op": "format_utc_iso", "args": dict(zip(
            ["year", "month", "day", "hour", "minute", "second", "microsecond"], parts))}
        resp = {"ok": True, "value": tu.utc_now_iso(now=moment), "error": None}
        lines.append(canon(req) + "\t" + canon(resp))
    FIXTURES.mkdir(parents=True, exist_ok=True)
    (FIXTURES / "cases.txt").write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    print(len(lines), "timeutil cases")


if __name__ == "__main__":
    main()

