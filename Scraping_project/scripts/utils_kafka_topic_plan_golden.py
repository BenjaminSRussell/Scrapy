"""Writes the goldens for the topic_plan assembly step (the Rust parity cases).

Run from Scraping_project/:  python scripts/utils_kafka_topic_plan_golden.py
Writes utils_kafka_topic_plan/tests/fixtures/cases.txt. Each line is ``<request>\t<response>``, both canonical
JSON (sort_keys, compact, ASCII escaped). The request is the entries Python builds from a config; the
response is the spec list, checked against ``_topic_plan_py`` on the same config while generating.
"""

import json
import random
import sys
from dataclasses import asdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from src.utils import kafka_topics as kt  # noqa: E402

FIXTURES = ROOT / "utils_kafka_topic_plan" / "tests" / "fixtures"
LOGICALS = ["scraped_items", "dead_letter", "validation_failures", "extra_topic", "other"]
NAME_POOL = ["scraped-items", "", "t-x", "Ünï", "name.with.dots", None, 5, "validation_failures"]
PARTITION_POOL = [None, 1, 3, 0, -1, "4", 12]  # None is handled below: absent key vs explicit None
RETENTION_POOL = [None, 0, 86400000, "1000", 1.5, 604800000]
CLEANUP_POOL = [None, "", "compact", "delete", "compact,delete"]


class FakeConfig:
    def __init__(self, data):
        self.data = data

    def get(self, key, default=None):
        node = self.data
        for part in key.split("."):
            if not isinstance(node, dict) or part not in node:
                return default
            node = node[part]
        return node


def canon(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"))


def spec_dicts(specs):
    return [asdict(s) for s in specs]


def random_config(rng):
    topics = {}
    for logical in rng.sample(LOGICALS, rng.randint(0, len(LOGICALS))):
        topics[logical] = rng.choice(NAME_POOL)
    settings = {}
    for logical in rng.sample(LOGICALS, rng.randint(0, len(LOGICALS))):
        s = {}
        if rng.random() < 0.6:
            s["partitions"] = rng.choice([p for p in PARTITION_POOL if p is not None])
        if rng.random() < 0.4:
            s["replication_factor"] = rng.choice([1, 2, -1])
        if rng.random() < 0.5:
            s["retention_ms"] = rng.choice(RETENTION_POOL)
        if rng.random() < 0.5:
            s["cleanup_policy"] = rng.choice(CLEANUP_POOL)
        settings[logical] = s
    cfg = {}
    if rng.random() < 0.9:
        cfg["kafka.topics"] = topics
    if rng.random() < 0.9:
        cfg["kafka.topic_settings"] = settings
    return cfg


HAND = [
    {},
    {"kafka.topics": {}, "kafka.topic_settings": {}},
    {"kafka.topic_settings": {"validation_failures": {"partitions": 1, "retention_ms": 1209600000}}},
    {"kafka.topics": {"scraped_items": None}},
    {"kafka.topics": {"extra": "x"}, "kafka.topic_settings": {"extra": {"cleanup_policy": "compact"}}},
    {"kafka.topic_settings": {"dead_letter": {"retention_ms": 0, "cleanup_policy": ""}}},
]


def main():
    rng = random.Random(20261207)
    configs = list(HAND)
    for _ in range(300):
        configs.append(random_config(rng))
    lines = []
    for data in configs:
        cfg = FakeConfig(data)
        reference = spec_dicts(kt._topic_plan_py(cfg))
        entries = kt.plan_entries(cfg)
        assembled = spec_dicts(kt._assemble_py(entries))
        if assembled != reference:
            raise SystemExit(f"assembly differs from _topic_plan_py for {data!r}")
        # Rust returns the spec without the Python-only ``logical`` ordering quirks; same keys either way.
        req = {"op": "plan", "args": {"entries": entries}}
        resp = {"ok": True, "value": reference, "error": None}
        lines.append(canon(req) + "\t" + canon(resp))
    FIXTURES.mkdir(parents=True, exist_ok=True)
    (FIXTURES / "cases.txt").write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    print(len(lines), "topic plan cases")


if __name__ == "__main__":
    main()
