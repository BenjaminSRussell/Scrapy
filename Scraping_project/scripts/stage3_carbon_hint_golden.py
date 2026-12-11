"""Writes the Python results for the carbon hint document helpers (the parity goldens).

Run from Scraping_project/:  python scripts/stage3_carbon_hint_golden.py
Writes stage3_carbon_hint/tests/fixtures/carbon_hint_cases.txt. Each line is ``<request>\t<response>``,
both canonical JSON (sort_keys, compact, ASCII escaped). The response is ``{"ok","value","error"}``.
Only the document helpers are covered: the config-file read and YAML parsing stay in Python.
"""

import itertools
import json
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from src.stage3 import carbon_hint as ch  # noqa: E402

FIXTURES = ROOT / "stage3_carbon_hint" / "tests" / "fixtures"

TEXT_CASES = [
    "carbon_scheduling:\n  enabled: true\n",
    "carbon_scheduling:\n  enabled: false  # off\n",
    "carbon_scheduling:\n  enabled: yes\n",
    "carbon_scheduling:\n  enabled:   True   \n",
    "carbon_scheduling:\n  enabled: true false\n",
    "carbon_scheduling:\n  enabled:\n",
    "carbon_scheduling:\n    enabled: 'true'\n",
    "carbon_scheduling:\r\n  enabled: true\r\n",
    "carbon_scheduling:\n  # enabled: true\n",
    "carbon_scheduling:\n  other: 1\n  enabled: true\n",
    "carbon_scheduling: {enabled: true}\n",
    "enabled: true\n",
    "carbon_scheduling:\nenabled: true\n",
    "  carbon_scheduling:\n    enabled: true\n",
    "carbon_scheduling:\n\tenabled: true\n",
    "carbon_scheduling:\n    enabled: true\n  later: x\n",
    "carbon_scheduling:\n    enabled: on\n",
    "carbon_scheduling:\n  enabled: trué\n",
    "carbon_scheduling:\n  enabled: true\n",
    "carbon_scheduling:\n  enabled: true x\n",
    "carbon_scheduling:\x0c\n  enabled: true\n",
    "carbon_scheduling:\n  enabled:true\n",
    "carbon_scheduling:\n  enabled: \"yes # quoted\"\n",
    "carbon_scheduling:\n  enabled: null\n",
    "",
    "\n\n",
    "carbon_scheduling:\n",
    "carbon_scheduling:\n  enabled: true\x1f\n",
    "carbon_scheduling:\n  enabled: true\n  enabled: false\n",
]

POOL = [
    "carbon_scheduling:", "  enabled: true", "    enabled: false", "enabled: true", "  enabled: yes # c",
    "\tenabled: true", "other: x", "    other: y", "  enabled:", "  enabled: \"true\"", "# comment", "",
    "  delay_window_minutes: 30", "carbon_scheduling: null", "  enabled: TRUE", "     enabled: 1",
]

ENABLED_VALUES = [True, False, 1, 0, "true", "yes", None, "on", [], {}]
DELAY_VALUES = ["missing", 0, 15, -1, True, False, 5.0, "30", 2 ** 40, None]


def canon(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"))


def line(req, value):
    return canon(req) + "\t" + canon({"ok": True, "value": value, "error": None})


def documents():
    docs = [
        {}, {"carbon_scheduling": None}, {"carbon_scheduling": []}, {"carbon_scheduling": "enabled"},
        {"carbon_scheduling": {}}, {"other": {"enabled": True}},
    ]
    for enabled, delay in itertools.product(ENABLED_VALUES, DELAY_VALUES):
        section = {"enabled": enabled}
        if delay != "missing":
            section["delay_window_minutes"] = delay
        docs.append({"carbon_scheduling": section})
    return docs


def main():
    lines = []
    for text in TEXT_CASES:
        req = {"op": "enabled_scalar", "args": {"text": text}}
        lines.append(line(req, ch._enabled_scalar_py(text)))
    rng = random.Random(20261207)
    for _ in range(200):
        picked = [rng.choice(POOL) for _ in range(rng.randint(1, 6))]
        text = "\n".join(picked) + "\n"
        req = {"op": "enabled_scalar", "args": {"text": text}}
        lines.append(line(req, ch._enabled_scalar_py(text)))
    for doc in documents():
        req = {"op": "carbon_hint_enabled", "args": {"document": doc}}
        lines.append(line(req, ch._carbon_hint_enabled_py(doc)))
        req = {"op": "delay_window_minutes", "args": {"document": doc}}
        lines.append(line(req, ch._delay_window_minutes_py(doc)))
    FIXTURES.mkdir(parents=True, exist_ok=True)
    (FIXTURES / "carbon_hint_cases.txt").write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    print(len(lines), "carbon_hint cases")


if __name__ == "__main__":
    main()
