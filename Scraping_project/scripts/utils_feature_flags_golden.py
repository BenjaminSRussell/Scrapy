"""Writes the Python results for parse_bool (the parity goldens).

Run from Scraping_project/:  python scripts/utils_feature_flags_golden.py
Writes utils_feature_flags/tests/fixtures/cases.txt. Each line is ``<request>\t<response>``, both
canonical JSON (sort_keys, compact, ASCII escaped). The response is ``{"ok","value","error"}``.
Unrecognised text logs a warning in Python; that is expected while generating.
"""

import json
import logging
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
logging.disable(logging.WARNING)

from src.utils import feature_flags as ff  # noqa: E402

FIXTURES = ROOT / "utils_feature_flags" / "tests" / "fixtures"
VALUES = [
    True, False, 1, 0, 2, -1, 1.0, 0.0, 1.5, None, "1", "0", "2", "-1", "true", "TRUE", " yes ", "on",
    "off", "no", "false", "False", "maybe", "", "   ", "None", "ON\t", " true", "y", "t", "enabled",
    "1.0", "Ktrue", [], {},
]
DEFAULTS = [True, False]


def canon(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"))


def main():
    lines = []
    for value in VALUES:
        for default in DEFAULTS:
            req = {"op": "parse_bool", "args": {"value": value, "default": default}}
            resp = {"ok": True, "value": ff._parse_bool_py(value, default), "error": None}
            lines.append(canon(req) + "\t" + canon(resp))
    FIXTURES.mkdir(parents=True, exist_ok=True)
    (FIXTURES / "cases.txt").write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    print(len(lines), "feature flag cases")


if __name__ == "__main__":
    main()
