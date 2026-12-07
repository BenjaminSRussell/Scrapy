"""Writes the Python results for kafka_topics.topic_name (the parity goldens).

Run from Scraping_project/:  python scripts/utils_kafka_topic_name_golden.py
Writes utils_kafka_topic_name/tests/fixtures/cases.txt. Each line is ``<request>\t<response>``, both canonical JSON
(sort_keys, compact, ASCII escaped). An exception is ``{"ok": false, "value": null, "error": str(exc)}``.
"""

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from src.utils import kafka_topics as kt

FIXTURES = ROOT / "utils_kafka_topic_name" / "tests" / "fixtures"

class Cfg:
    def __init__(self, value):
        self.value = value

    def get(self, key, default=None):
        return self.value


def respond(fn):
    try:
        return {"ok": True, "value": fn(), "error": None}
    except (ValueError, KeyError) as exc:
        return {"ok": False, "value": None, "error": str(exc)}


def canon(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"))


LOGICALS = ["scraped_items", "dead_letter", "validation_failures", "unknown", "", "Scraped_Items"]
VALUES = [None, "", " ", "custom-topic", "a.b_c", "ünïcode-topic", "x" * 40, "  spaced  ", "0"]


def main():
    lines = []
    for value in VALUES:
        for logical in LOGICALS:
            req = {"op": "topic_name", "args": {"value": value, "logical": logical}}
            resp = respond(lambda: kt.topic_name(Cfg(value), logical))
            lines.append(canon(req) + "\t" + canon(resp))
    for logical in LOGICALS:
        req = {"op": "topic_name", "args": {"value": None, "logical": logical}}
        resp = respond(lambda: kt.topic_name(None, logical))
        lines.append(canon(req) + "\t" + canon(resp))
    FIXTURES.mkdir(parents=True, exist_ok=True)
    (FIXTURES / "cases.txt").write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    print(len(lines), "kafka topic name cases")


if __name__ == "__main__":
    main()

