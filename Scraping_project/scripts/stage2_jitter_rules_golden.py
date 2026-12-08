"""Writes the Python results for the jitter formula of jittered_idle_seconds (the parity goldens).

Run from Scraping_project/:  python scripts/stage2_jitter_rules_golden.py
Writes stage2_jitter_rules/tests/fixtures/cases.txt. Each line is ``<request>\t<response>``, both canonical JSON
(sort_keys, compact, ASCII escaped). Floats are 16 lowercase hex digits of their IEEE-754 bits.
Exhaustive over edge values of base, jitter and draw, including zeros, negatives, NaN and infinities.
"""

import itertools
import json
import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from src.stage2 import stage2_worker as W  # noqa: E402

FIXTURES = ROOT / "stage2_jitter_rules" / "tests" / "fixtures"
BASES = [0.0, 1.0, 2.5, -1.0, -0.0, float("nan"), float("inf"), float("-inf")]
JITTERS = [0.0, -1.0, 0.5, 3.0, -0.0, float("nan"), float("inf")]
DRAWS = [0.0, 0.25, 0.5, 0.9999999999999999]


def canon(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"))


def hex_f64(x):
    return struct.pack(">d", x).hex()


def main():
    lines = []
    for base, jitter, draw in itertools.product(BASES, JITTERS, DRAWS):
        args = {"base": hex_f64(base), "jitter": hex_f64(jitter), "draw": hex_f64(draw)}
        value = hex_f64(W._jittered_idle_with_draw(base, jitter, draw))
        lines.append(canon({"op": "jittered", "args": args}) + "\t"
                     + canon({"ok": True, "value": value, "error": None}))
    FIXTURES.mkdir(parents=True, exist_ok=True)
    (FIXTURES / "cases.txt").write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    print(len(lines), "jitter cases")


if __name__ == "__main__":
    main()
