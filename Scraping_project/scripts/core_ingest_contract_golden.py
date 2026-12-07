"""Writes the Python results for ingest_contract.missing_ingest_fields (the parity goldens).

Run from Scraping_project/:  python scripts/core_ingest_contract_golden.py
Writes core_ingest_contract/tests/fixtures/cases.txt. Each line is ``<request>\t<response>``, both canonical JSON
(sort_keys, compact, ASCII escaped). An exception is ``{"ok": false, "value": null, "error": str(exc)}``.
"""

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from src.core import ingest_contract as ic

FIXTURES = ROOT / "core_ingest_contract" / "tests" / "fixtures"

def canon(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"))


RECORDS = [
    {}, {"url": "u", "scraped_at_utc": "t", "spider_name": "s"},
    {"url": "u", "scraped_at_utc": "t", "spider_name": "s", "title": "", "extra": 5},
    {"url": "", "scraped_at_utc": "t", "spider_name": "s"}, {"url": "   ", "scraped_at_utc": "t", "spider_name": "s"},
    {"url": "u", "scraped_at_utc": None, "spider_name": "s"}, {"url": 1, "scraped_at_utc": "t", "spider_name": "s"},
    {"url": ["u"], "scraped_at_utc": "t", "spider_name": "s"}, {"url": True, "scraped_at_utc": "t", "spider_name": "s"},
    {"url": "\u00a0", "scraped_at_utc": "t", "spider_name": "s"}, {"url": "\x1c", "scraped_at_utc": "t", "spider_name": "s"},
    {"url": "\tu\n", "scraped_at_utc": "t", "spider_name": "s"}, {"url": "u", "scraped_at_utc": "t"},
    {"url": "u", "spider_name": "s"}, {"scraped_at_utc": "t", "spider_name": "s"},
    {"url": {}, "scraped_at_utc": "", "spider_name": "  "}, {"url": 0.0, "scraped_at_utc": "t", "spider_name": "s"},
    {"url": "http://x", "scraped_at_utc": "2026-01-01T00:00:00", "spider_name": "Scout"},
]


def main():
    lines = []
    for rec in RECORDS:
        req = {"op": "missing_fields", "args": {"record": rec}}
        resp = {"ok": True, "value": ic.missing_ingest_fields(rec), "error": None}
        lines.append(canon(req) + "\t" + canon(resp))
    FIXTURES.mkdir(parents=True, exist_ok=True)
    (FIXTURES / "cases.txt").write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    print(len(lines), "ingest contract cases")


if __name__ == "__main__":
    main()

