"""Writes the Python results for kafka_consumer_groups.client_id_for_group (the parity goldens).

Run from Scraping_project/:  python scripts/utils_consumer_client_id_golden.py
Writes utils_consumer_client_id/tests/fixtures/cases.txt. Each line is ``<request>\t<response>``, both canonical JSON
(sort_keys, compact, ASCII escaped). An exception is ``{"ok": false, "value": null, "error": str(exc)}``.
"""

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from src.utils import kafka_consumer_groups as kg

FIXTURES = ROOT / "utils_consumer_client_id" / "tests" / "fixtures"

def respond(fn):
    try:
        return {"ok": True, "value": fn(), "error": None}
    except ValueError as exc:
        return {"ok": False, "value": None, "error": str(exc)}


def canon(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"))


GROUPS = ["g", "group-1", "", " ", "a b", "x\ty", "ünï", "a\x1cb", "a\u00a0b", "grp", "a.b_c"]
SUFFIXES = ["1", "pid42", "", "a-b", " ", "x y", "ünï", "7", "a\u2003b"]


def main():
    lines = []
    for group in GROUPS:
        for suffix in SUFFIXES:
            req = {"op": "client_id", "args": {"group_id": group, "suffix": suffix}}
            resp = respond(lambda: kg._client_id_for_group_py(group, suffix))
            lines.append(canon(req) + "\t" + canon(resp))
    FIXTURES.mkdir(parents=True, exist_ok=True)
    (FIXTURES / "cases.txt").write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    print(len(lines), "consumer client id cases")


if __name__ == "__main__":
    main()

