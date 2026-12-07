"""Writes the Python results for the sitemap watermark decision (the parity goldens).

Run from Scraping_project/:  python scripts/stage1_sitemap_watermark_golden.py
Writes stage1_sitemap_watermark/tests/fixtures/cases.txt. Each line is ``<request>\\t<response>``, both canonical
JSON (sort_keys, compact, ASCII escaped). Floats in the request are 16 hex digits of their bit pattern.
"""

import json
import random
import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from src.stage1 import sitemap_parser as sp  # noqa: E402

FIXTURES = ROOT / "stage1_sitemap_watermark" / "tests" / "fixtures"
DAY = 86400.0


def hexbits(x):
    return struct.pack(">d", float(x)).hex()


def canon(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"))


def main():
    rng = random.Random(20261207)
    cases = []
    # Hand cases: boundary (age exactly max_age), equal lastmod, older/newer lastmod, zero and negative values.
    hand = [
        (100.0, 100.0, 0.0, 10.0, 10.0),
        (100.0, 100.0, 0.0, 10.0 + 1e-9, 10.0),
        (99.0, 100.0, 5.0, 6.0, 30 * DAY),
        (101.0, 100.0, 5.0, 6.0, 30 * DAY),
        (100.0, 100.0, 0.0, 0.0, 0.0),
        (0.0, 0.0, 0.0, 1.0, -1.0),
        (1.7e9, 1.7e9, 1.7e9 - DAY, 1.7e9, 30 * DAY),
        (1.7e9 + 0.5, 1.7e9, 1.7e9 - 31 * DAY, 1.7e9, 30 * DAY),
    ]
    for lastmod, stored, recorded, now, max_age in hand:
        cases.append((lastmod, stored, recorded, now, max_age))
    for _ in range(600):
        now = rng.uniform(1.6e9, 1.9e9)
        recorded = now - rng.uniform(0, 60 * DAY)
        stored = rng.uniform(1.5e9, 1.9e9)
        lastmod = stored + rng.choice([-1.0, 0.0, 0.0, 1.0, rng.uniform(-DAY, DAY)])
        max_age = rng.choice([30 * DAY, 7 * DAY, 1.0, 0.0])
        cases.append((lastmod, stored, recorded, now, max_age))

    lines = []
    for lastmod, stored, recorded, now, max_age in cases:
        args = {
            "lastmod": hexbits(lastmod),
            "stored_lastmod": hexbits(stored),
            "recorded_at": hexbits(recorded),
            "now": hexbits(now),
            "max_age": hexbits(max_age),
        }
        value = sp.watermark_unchanged_py(lastmod, stored, recorded, now, max_age)
        req = {"op": "unchanged", "args": args}
        resp = {"ok": True, "value": value, "error": None}
        lines.append(canon(req) + "\t" + canon(resp))
    FIXTURES.mkdir(parents=True, exist_ok=True)
    (FIXTURES / "cases.txt").write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    print(len(lines), "watermark cases")


if __name__ == "__main__":
    main()
