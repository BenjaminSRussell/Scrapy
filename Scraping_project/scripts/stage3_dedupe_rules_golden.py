"""Writes the Python results for the Stage 3 dedup branch table (the parity goldens).

Run from Scraping_project/:  python scripts/stage3_dedupe_rules_golden.py
Writes stage3_dedupe_rules/tests/fixtures/cases.txt. Each line is ``<request>\t<response>``, both canonical JSON
(sort_keys, compact, ASCII escaped). The cases are exhaustive: every (has_text, seen) pair with every
similar/added combination the loop can produce (None when the store was not asked).
"""

import itertools
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from src.stage3.stage3_worker import _dedupe_step_py  # noqa: E402

FIXTURES = ROOT / "stage3_dedupe_rules" / "tests" / "fixtures"


def canon(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"))


def main():
    lines = []
    for has_text, seen in itertools.product([False, True], repeat=2):
        for similar in (None, False, True):
            for added in (None, False, True):
                args = {"has_text": has_text, "seen": seen, "similar": similar, "added": added}
                keep, mark = _dedupe_step_py(has_text, seen, similar, added)
                req = {"op": "dedupe_step", "args": args}
                resp = {"ok": True, "value": [keep, mark], "error": None}
                lines.append(canon(req) + "\t" + canon(resp))
    FIXTURES.mkdir(parents=True, exist_ok=True)
    (FIXTURES / "cases.txt").write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    print(len(lines), "dedupe step cases")


if __name__ == "__main__":
    main()
