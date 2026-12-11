"""Writes the Python results for hour_in_quiet_window and allow_notice (the parity goldens).

Run from Scraping_project/:  python scripts/utils_job_notice_prefs_golden.py
Writes utils_job_notice_prefs/tests/fixtures/cases.txt. Each line is ``<request>\t<response>``, both
canonical JSON (sort_keys, compact, ASCII escaped). A ValueError from Python is recorded as
``{"ok": false, "value": null, "error": <message>}``.
"""

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from src.utils import job_notice_prefs as jn  # noqa: E402

FIXTURES = ROOT / "utils_job_notice_prefs" / "tests" / "fixtures"

QUIET_RAW = [None, [22, 6], [6, 22], [5, 5], [0, 23], [23, 0], [-1, 3], [3, 25], [8, 17], [0, 0], [24, 1]]
HOURS = [0, 5, 6, 8, 17, 21, 22, 23, 24, -1, True, 5.0, "9", None]
PREFS = [
    (True, True, True, None), (False, False, False, None), (True, False, True, [22, 6]),
    (False, True, False, [5, 5]), (True, True, False, [8, 17]), (False, False, True, [0, 23]),
]
KINDS = ["fail", "success", "stall", "bogus"]
VALID_HOURS = [0, 7, 8, 12, 17, 22, 23, 24, -1, True, None, "9"]
PARSE_VALUES = [
    None, [], [22, 6], [6, 22], [5, 5], [0, 23], [24, 1], [1], [1, 2, 3], "22", "", {"a": 1}, 5, 5.0,
    True, [True, 3], [5.0, 3], ["5", 3], [23, None], [0, -1], [25, 1], [-1, 0], [[1], 2], [8, 17],
]


def canon(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"))


def respond(fn):
    try:
        return {"ok": True, "value": fn(), "error": None}
    except ValueError as exc:
        return {"ok": False, "value": None, "error": str(exc)}


def main():
    lines = []
    for quiet in QUIET_RAW:
        for hour in HOURS:
            req = {"op": "hour_in_quiet_window", "args": {"local_hour": hour, "quiet_hours": quiet}}
            pair = None if quiet is None else tuple(quiet)
            resp = respond(lambda: jn._hour_in_quiet_window_py(hour, pair))
            lines.append(canon(req) + "\t" + canon(resp))
    for fail, success, stall, quiet in PREFS:
        for kind in KINDS:
            for hour in VALID_HOURS:
                req = {
                    "op": "allow_notice",
                    "args": {
                        "kind": kind,
                        "prefs": {
                            "notify_fail": fail,
                            "notify_success": success,
                            "notify_stall": stall,
                            "quiet_hours": quiet,
                        },
                        "local_hour": hour,
                    },
                }
                prefs = jn.NoticePrefs(
                    notify_fail=fail,
                    notify_success=success,
                    notify_stall=stall,
                    quiet_hours=None if quiet is None else tuple(quiet),
                )
                resp = respond(lambda: jn._allow_notice_py(kind, prefs, hour))
                lines.append(canon(req) + "\t" + canon(resp))
    for value in PARSE_VALUES:
        req = {"op": "parse_quiet_hours", "args": {"value": value}}
        resp = respond(lambda: jn._parse_quiet_hours_py(value))
        lines.append(canon(req) + "	" + canon(resp))
    FIXTURES.mkdir(parents=True, exist_ok=True)
    (FIXTURES / "cases.txt").write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    print(len(lines), "job notice prefs cases")


if __name__ == "__main__":
    main()
