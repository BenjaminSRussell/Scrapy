"""Writes the Python results for the Stage 3 quality keep rule (the parity goldens).

Run from Scraping_project/:  python scripts/stage3_quality_select_golden.py
Writes stage3_quality_select/tests/fixtures/cases.txt. Each line is ``<request>\t<response>``, both canonical JSON
(sort_keys, compact, ASCII escaped). Each case is one batch of rows; the expected value comes from the Python
``select_quality_documents_py`` run on documents built from those rows.
"""

import itertools
import json
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from src.stage3 import rust_quality_select  # noqa: E402
from src.stage3.stage3_worker import select_quality_documents_py  # noqa: E402

FIXTURES = ROOT / "stage3_quality_select" / "tests" / "fixtures"


def canon(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"))


def doc_from_row(row):
    low, massive, error, has_text = row
    return {
        "is_low_quality": low,
        "is_massive_doc": massive,
        "has_error": error,
        "text_content": "text" if has_text else "",
        "url_hash": "h",
    }


def py_flags(rows):
    docs = [doc_from_row(r) for r in rows]
    kept = {id(d) for d in select_quality_documents_py(docs)}
    return [id(d) in kept for d in docs]


def main():
    rng = random.Random(20261207)
    batches = [[list(p)] for p in itertools.product([False, True], repeat=4)]
    batches.append([])
    for _ in range(200):
        batches.append([[rng.random() < 0.5 for _ in range(4)] for _ in range(rng.randint(1, 8))])
    lines = []
    for rows in batches:
        # The bridge's own row derivation must agree with the flags the Python predicate uses.
        assert [rust_quality_select.quality_row(doc_from_row(r)) for r in rows] == rows
        req = {"op": "keep_rows", "args": {"rows": rows}}
        resp = {"ok": True, "value": py_flags(rows), "error": None}
        lines.append(canon(req) + "\t" + canon(resp))
    FIXTURES.mkdir(parents=True, exist_ok=True)
    (FIXTURES / "cases.txt").write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    print(len(lines), "quality select cases")


if __name__ == "__main__":
    main()
