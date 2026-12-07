"""Writes the Python results for scoring_metrics weighted average and half-life (the parity goldens).

Run from Scraping_project/:  python scripts/common_scoring_metrics_golden.py
Writes common_scoring_metrics/tests/fixtures/cases.txt. Each line is ``<request>\t<response>``, both canonical JSON
(sort_keys, compact, ASCII escaped). An exception is ``{"ok": false, "value": null, "error": str(exc)}``.
"""

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import logging
import struct

from src.common import scoring_metrics as sm

logging.disable(logging.WARNING)

FIXTURES = ROOT / "common_scoring_metrics" / "tests" / "fixtures"

def canon(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"))


def hexbits(x):
    return struct.pack(">d", x).hex()


def error_code(values, recency):
    """The code the Rust side returns, classified independently of the Python function."""
    if not values or not recency:
        return "empty"
    if len(values) != len(recency):
        return "length"
    for i, w in enumerate(recency):
        if not 0.0 <= w <= 1.0:
            return f"range:{i}"
    return None


WEIGHTED = [
    ([100.0, 80.0, 60.0], [0.5, 0.8, 1.0]), ([1.0], [1.0]), ([1.0], [0.0]), ([5.0, 7.0], [0.0, 0.0]),
    ([2.0, 4.0, 6.0], [0.25, 0.5, 0.75]), ([0.1, 0.2, 0.3], [0.3, 0.3, 0.4]), ([-3.0, 9.5], [1.0, 0.5]),
    ([], []), ([1.0], []), ([1.0, 2.0], [1.0]), ([1.0], [1.5]), ([1.0], [-0.1]), ([1.0, 2.0], [0.2, 1.01]),
    ([1000.0, 0.001], [0.999, 0.001]), ([3, 4, 5], [0.5, 0.5, 0.5]), ([7.0], [0]),
]
HALF_LIFE = [0.01, 0.5, 1.0, 2.5, 1e-9, 1e9, 3.14159, 0.1, 7, 2, 0, -1, -0.5, 1e-300]


DECAY_SECONDS = [0.0, 1.0, 86400.0, 3.5e9, 1e12, 0.5, 123456.789, 31536000.0, 2.0 ** 40, 1e-7]
DECAY_K = [0.0, 0.01, 0.5, 1.0, 3.7, 1e-9, 25.0]


def main():
    lines = []
    for values, recency in WEIGHTED:
        req = {"op": "weighted_average", "args": {"values": values, "recency": recency}}
        code = error_code(values, recency)
        if code is None:
            resp = {"ok": True, "value": hexbits(sm._calculate_weighted_average_py(values, recency)), "error": None}
        else:
            resp = {"ok": False, "value": None, "error": code}
        lines.append(canon(req) + "\t" + canon(resp))
    for k in HALF_LIFE:
        req = {"op": "decay_half_life", "args": {"decay_constant": k}}
        if k > 0:
            resp = {"ok": True, "value": hexbits(sm._get_decay_half_life_py(k)), "error": None}
        else:
            resp = {"ok": False, "value": None, "error": "nonpositive"}
        lines.append(canon(req) + "\t" + canon(resp))
    for seconds in DECAY_SECONDS:
        for k in DECAY_K:
            req = {"op": "decay_score", "args": {"total_seconds": hexbits(seconds), "decay_constant": hexbits(k)}}
            resp = {"ok": True, "value": hexbits(sm._decay_from_seconds_py(seconds, k)), "error": None}
            lines.append(canon(req) + "\t" + canon(resp))
    FIXTURES.mkdir(parents=True, exist_ok=True)
    (FIXTURES / "cases.txt").write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    print(len(lines), "scoring metrics cases")


if __name__ == "__main__":
    main()

