"""Writes the Python results for tls_policy.tls_insecure_enabled (the parity goldens).

Run from Scraping_project/:  python scripts/core_tls_insecure_golden.py
Writes core_tls_insecure/tests/fixtures/cases.txt. Each line is ``<request>\t<response>``, both canonical JSON
(sort_keys, compact, ASCII escaped). An exception is ``{"ok": false, "value": null, "error": str(exc)}``.
"""

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from src.core import tls_policy as tp

FIXTURES = ROOT / "core_tls_insecure" / "tests" / "fixtures"

def canon(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"))


VALUES = [None, "1", "0", "", "true", "yes", " 1", "1 ", "01", "TRUE", "1\n", "None", "2", "-1"]


def main():
    lines = []
    for value in VALUES:
        env = {} if value is None else {tp.INSECURE_ENV: value}
        req = {"op": "insecure_enabled", "args": {"value": value}}
        resp = {"ok": True, "value": tp._tls_insecure_enabled_py(env), "error": None}
        lines.append(canon(req) + "\t" + canon(resp))
    FIXTURES.mkdir(parents=True, exist_ok=True)
    (FIXTURES / "cases.txt").write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    print(len(lines), "tls insecure cases")


if __name__ == "__main__":
    main()

