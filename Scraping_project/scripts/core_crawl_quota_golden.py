"""Writes the Python results for crawl_profile admit_job decision (the parity goldens).

Run from Scraping_project/:  python scripts/core_crawl_quota_golden.py
Writes core_crawl_quota/tests/fixtures/cases.txt. Each line is ``<request>\t<response>``, both canonical JSON
(sort_keys, compact, ASCII escaped). An exception is ``{"ok": false, "value": null, "error": str(exc)}``.
"""

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from src.core import crawl_profile as cp  # noqa: E402  (after sys.path insert)

FIXTURES = ROOT / "core_crawl_quota" / "tests" / "fixtures"


def canon(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"))


I64_MAX = 2**63 - 1

# Sums past i64::MAX (review M3): Python ints don't wrap, so these are over the cap.
OVERFLOW_CASES = [
    (None, 0, 1000, 5, I64_MAX),
    (10, 0, 1000, 5, I64_MAX),
    (None, 0, I64_MAX, I64_MAX, 1),
    (None, 0, I64_MAX, 0, I64_MAX),
    (I64_MAX, I64_MAX, None, 0, None),
]


def case(job_cap, active, url_cap, used, urls):
    req = {
        "op": "decide",
        "args": {"job_cap": job_cap, "active": active, "url_cap": url_cap, "used": used, "urls": urls},
    }
    d = cp._admission_decision_py(job_cap, active, url_cap, used, urls)
    if d["error"] is None:
        resp = {"ok": True, "value": {"charged": d["charged"], "holds_slot": d["holds_slot"]}, "error": None}
    else:
        resp = {"ok": False, "value": None, "error": d["error"]}
    return canon(req) + "\t" + canon(resp)


def main():
    lines = []
    for job_cap in [None, 0, 1, 3]:
        for active in [0, 1, 2, 3]:
            for url_cap in [None, 0, 10]:
                for used in [0, 5, 10]:
                    for urls in [None, 0, 1, 5, 11]:
                        lines.append(case(job_cap, active, url_cap, used, urls))
    lines.extend(case(*c) for c in OVERFLOW_CASES)
    FIXTURES.mkdir(parents=True, exist_ok=True)
    (FIXTURES / "cases.txt").write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    print(len(lines), "crawl quota cases")


if __name__ == "__main__":
    main()
