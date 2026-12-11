"""Writes the Python results for org_catalog.resolve_org_id (the parity goldens).

Run from Scraping_project/:  python scripts/utils_org_id_golden.py
Writes utils_org_id/tests/fixtures/cases.txt. Each line is ``<request>\t<response>``, both canonical JSON
(sort_keys, compact, ASCII escaped). An exception is ``{"ok": false, "value": null, "error": str(exc)}``.
"""

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from src.utils import org_catalog as oc

FIXTURES = ROOT / "utils_org_id" / "tests" / "fixtures"

def respond(fn):
    try:
        return {"ok": True, "value": fn(), "error": None}
    except ValueError as exc:
        return {"ok": False, "value": None, "error": str(exc)}


def canon(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"))


IDS = [None, "", "   ", "local", "Acme-1", "a.b_c", "x" * 128, "x" * 129, "a" + "-" * 127, "-bad", ".bad",
       "_x", "a b", " trimmed ", "a\n", "\tpad\t", "ünï", "a/b", "1", "a\x1cb", "\u00a0ok\u00a0",
       5, True, ["a"]]


def main():
    lines = []
    for org_id in IDS:
        req = {"op": "resolve_org_id", "args": {"org_id": org_id}}
        resp = respond(lambda: oc.resolve_org_id(org_id))
        lines.append(canon(req) + "\t" + canon(resp))
    FIXTURES.mkdir(parents=True, exist_ok=True)
    (FIXTURES / "cases.txt").write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    print(len(lines), "org id cases")


if __name__ == "__main__":
    main()

