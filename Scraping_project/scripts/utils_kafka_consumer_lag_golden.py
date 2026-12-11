"""Writes the Python results for records_lag (the parity goldens).

Run from Scraping_project/:  python scripts/utils_kafka_consumer_lag_golden.py
Writes utils_kafka_consumer_lag/tests/fixtures/cases.txt. Each line is ``<request>\t<response>``, both
canonical JSON (sort_keys, compact, ASCII escaped). The response is ``{"ok","value","error"}``.
"""

import itertools
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from src.utils import kafka_consumer_lag as kl  # noqa: E402

FIXTURES = ROOT / "utils_kafka_consumer_lag" / "tests" / "fixtures"
ENDS = [0, 1, 5, 10, 11, -2, 3]
COMMITTED = [None, -1, 0, 1, 3, 5, 6, 10, 20, -5]
STARTS = [0, 2, 5, 11]


def canon(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"))


def main():
    lines = []
    for end, committed, start in itertools.product(ENDS, COMMITTED, STARTS):
        req = {"op": "records_lag", "args": {"log_end": end, "committed": committed, "log_start": start}}
        resp = {"ok": True, "value": kl._records_lag_py(end, committed, start), "error": None}
        lines.append(canon(req) + "\t" + canon(resp))
    FIXTURES.mkdir(parents=True, exist_ok=True)
    (FIXTURES / "cases.txt").write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    print(len(lines), "records_lag cases")


if __name__ == "__main__":
    main()
