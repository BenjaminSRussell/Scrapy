"""Writes the Python results for the metric label bounding helpers (the parity goldens).

Run from Scraping_project/:  python scripts/utils_metric_labels_golden.py
Writes utils_metric_labels/tests/fixtures/metric_labels_cases.txt. Each line is ``<request>\t<response>``,
both canonical JSON (sort_keys, compact, ASCII escaped). The response is ``{"ok","value","error"}``.
"""

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from src.utils import metric_labels as ml  # noqa: E402

FIXTURES = ROOT / "utils_metric_labels" / "tests" / "fixtures"

SITE_VALUES = [
    None, "", "  ", "abc", " abc ", "A", "a-b.c_d", "a b", "-abc", ".abc", "_x", "1abc", "a" * 128,
    "a" * 129, "a" * 127 + "x", "site\n", "\tsite", " site ", "a b", "a\x1fb", "K",
    "ünicode", "a.b_c-d", "Site01", "x" * 128 + "\n", "a\x0bb",
]

STAGE_VALUES = [
    None, "", "  ", "stage_1", "Stage", "STAGE", "stage1", "K", "1abc", "_x", "a" * 32, "a" * 33,
    "a" * 31, "a b", "a-b", "\tstage4\n", "x ", "K" * 3, "k", "ok_stage", "İ",
]

DEFAULTS = ["unknown", "stage1", "", None, "Bad Default", "ok_stage", "  Stage2  "]


def canon(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"))


def line(req, value):
    return canon(req) + "\t" + canon({"ok": True, "value": value, "error": None})


def main():
    lines = []
    for value in SITE_VALUES:
        req = {"op": "bounded_site_token", "args": {"value": value}}
        lines.append(line(req, ml._bounded_site_token_py(value)))
    for value in STAGE_VALUES:
        for default in DEFAULTS:
            req = {"op": "bound_stage", "args": {"value": value, "default": default}}
            lines.append(line(req, ml._bound_stage_py(value, default=default)))
    FIXTURES.mkdir(parents=True, exist_ok=True)
    (FIXTURES / "metric_labels_cases.txt").write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    print(len(lines), "metric_labels cases")


if __name__ == "__main__":
    main()
