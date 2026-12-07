"""Writes the Python config_from_mapping results (the parity goldens).

Run from Scraping_project/:  python scripts/stage4_entity_config_golden.py
Writes stage4_entity_config/tests/fixtures/config_cases.txt. Each line is ``<request>\t<response>``,
canonical JSON. ``raw_json`` in the request is the raw mapping as JSON text, key order kept.
A EntityConfigError becomes ``{"ok": false, "error": str(exc)}``; success is ``cfg.as_dict()``.
"""

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from src.stage4.entity_config import EntityConfigError, config_from_mapping  # noqa: E402

OUT = ROOT / "stage4_entity_config" / "tests" / "fixtures" / "config_cases.txt"
SOURCE = "cfg.yml"

RAW = [
    {},
    None,
    [1],
    "x",
    5,
    {"entity_summarization": None},
    {"entity_summarization": {}},
    {"entity_summarization": {"batch_size": 7, "device": 0}},
    {"entity_summarization": 5},
    {"entity_summarization": "x"},
    {"entity_summarization": False, "other": 1},
    {"batchsize": 1},
    {"batchsize": 1, "devise": 2},
    {"similarity_threshold": 1},
    {"similarity_threshold": 0.5},
    {"similarity_threshold": True},
    {"similarity_threshold": 1.5},
    {"similarity_threshold": -0.1},
    {"similarity_threshold": "0.5"},
    {"batch_size": 1.0},
    {"batch_size": 0},
    {"batch_size": True},
    {"device": -2},
    {"device": -1},
    {"device": 3},
    {"min_fact_length": 0},
    {"min_fact_length": 30, "max_fact_length": 30},
    {"min_fact_length": 30, "max_fact_length": 31},
    {"summary_min_length": 0},
    {"summary_min_length": 200, "summary_max_length": 200},
    {"embedding_model": "   "},
    {"embedding_model": " custom/model "},
    {"embedding_model": 3},
    {"delta_table_name": ""},
    {"input_source": "csv"},
    {"input_source": "kafka"},
    {"delta_write_mode": "overwrite"},
    {"citation_style": "apa"},
    {"log_level": "loud"},
    {"log_level": "debug"},
    {"date_format": "abc"},
    {"date_format": "%Y-%m-%d"},
    {"date_format": "%B %d, %Y"},
    {"date_format": "%%"},
    {"date_format": "%a %A %b %j"},
    {"date_format": ""},
    {"verbose": "yes"},
    {"enable_citations": 0},
    {"enable_date_prefixes": False},
    {"device": "x", "batch_size": "y"},
    {"batch_size": 0, "device": -5},
    {"similarity_threshold": 0.9, "log_level": "warning", "device": 2, "date_format": "%d/%m/%Y"},
    {"entity_summarization": {"input_source": "kafka", "kafka_input_topic": " topic "}},
]


def canon(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"))


def main():
    lines = []
    for raw in RAW:
        try:
            cfg = config_from_mapping(raw, source=SOURCE)
            resp = {"ok": True, "value": cfg.as_dict(), "error": None}
        except EntityConfigError as exc:
            resp = {"ok": False, "value": None, "error": str(exc)}
        req = {"op": "config_from_mapping", "args": {"raw_json": json.dumps(raw), "source": SOURCE}}
        lines.append(canon(req) + "\t" + canon(resp))
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    print(len(lines), "cases")


if __name__ == "__main__":
    main()
