"""Writes the Python results for kafka_config.idempotence_required (the parity goldens).

Run from Scraping_project/:  python scripts/utils_idempotence_required_golden.py
Writes utils_idempotence_required/tests/fixtures/cases.txt. Each line is ``<request>\t<response>``, both canonical JSON
(sort_keys, compact, ASCII escaped). An exception is ``{"ok": false, "value": null, "error": str(exc)}``.
"""

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from src.utils import kafka_config as kc

FIXTURES = ROOT / "utils_idempotence_required" / "tests" / "fixtures"

def canon(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"))


VALUES = [True, False, "1", "true", "TRUE", "True", "yes", "Yes", "on", "ON", " on ", "\ttrue\n", "\u00a0yes\u00a0",
          "0", "false", "", "   ", "no", "off", "y", "ｔｒｕｅ", "tRuE", "\x1c1\x1f", "10", "truee", "enable"]


def main():
    lines = []
    for value in VALUES:
        req = {"op": "idempotence_required", "args": {"value": value}}
        resp = {"ok": True, "value": kc.idempotence_required(value), "error": None}
        lines.append(canon(req) + "\t" + canon(resp))
    FIXTURES.mkdir(parents=True, exist_ok=True)
    (FIXTURES / "cases.txt").write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    print(len(lines), "idempotence cases")


if __name__ == "__main__":
    main()

