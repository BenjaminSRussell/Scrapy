"""Writes the Python results for spider_config polite delay helpers (the parity goldens).

Run from Scraping_project/:  python scripts/stage1_spider_delays_golden.py
Writes stage1_spider_delays/tests/fixtures/cases.txt. Each line is ``<request>\t<response>``, both canonical JSON
(sort_keys, compact, ASCII escaped). An exception is ``{"ok": false, "value": null, "error": str(exc)}``.
"""

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import logging
import struct

from src.stage1.middlewares import spider_config as sc

logging.disable(logging.WARNING)

FIXTURES = ROOT / "stage1_spider_delays" / "tests" / "fixtures"

def canon(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"))


def hexbits(x):
    return struct.pack(">d", x).hex()


DELAYS = [None, 0, 1, 29.999, 30, 30.0, 45, 60, 120.5, 1e6, -5, 0.0, 29, 1e-9, 2 ** 40]
TARGETS = [(None, None), (2.0, 8), (8, 2), (0.5, 8), (0.5, 0.5), (2, None), (None, 4), (100, 512), (0, 0),
           (-3, 2), (3.5, 3.5), (2, 0), (1000.0, 1000.0), (None, 0.25)]


def main():
    lines = []
    for value in DELAYS:
        req = {"op": "autothrottle_max_delay", "args": {"value": value}}
        resp = {"ok": True, "value": hexbits(sc._polite_autothrottle_max_delay_py(value)), "error": None}
        lines.append(canon(req) + "\t" + canon(resp))
    for value, per_domain in TARGETS:
        req = {"op": "target_concurrency", "args": {"value": value, "per_domain": per_domain}}
        resp = {"ok": True, "value": hexbits(sc._polite_target_concurrency_py(value, per_domain)), "error": None}
        lines.append(canon(req) + "\t" + canon(resp))
    FIXTURES.mkdir(parents=True, exist_ok=True)
    (FIXTURES / "cases.txt").write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    print(len(lines), "spider delay cases")


if __name__ == "__main__":
    main()

