"""Writes the Python results for the probe parsing helpers (the parity goldens).

Run from Scraping_project/:  python scripts/utils_probe_parse_golden.py
Writes utils_probe_parse/tests/fixtures/cases.txt. Each line is ``<request>\t<response>``, both canonical JSON
(sort_keys, compact, ASCII escaped). A malformed stat line is the error response ``{"ok": false, "error": "invalid"}``,
which is what the Rust side returns, and the Python caller then raises as before.
"""

import json
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from src.utils import probe  # noqa: E402

FIXTURES = ROOT / "utils_probe_parse" / "tests" / "fixtures"
STATS = [
    "1 (python) S 0 1 1 0 -1 4194560",
    "1 (python) Z 0 1 1",
    "42 (a (b) c) R 7 42 42",
    "42 (x)  X   9",
    "1 (sh) D",
    "5 (name with spaces) S -3 5",
    "7 (only) S",
    "8 (none)",
    "9 (no paren",
    "10 (bad) S notnum",
    "11 (plus) S +12 0",
    "12 (neg) T -1 0",
    "13 () S 0",
    "",
    "(x) S 4",
    "14 (t) S  15  ",
    "15 (ws)\tS\t16",
]
VALUES = [
    "", " ", "a:1", "a:1,b:2", "  h:80  ,, x:", "noport", ":5", "a:b:9", "[::1]:80", " a:1 ", "a: 1",
    "h:", "x.y:443 , z.w:8080,", ",", " , ", "a:1,a:1", "a:b", "::", "host:12:34",
]


def canon(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"))


def _ok(value):
    return {"ok": True, "value": value, "error": None}


def _bad():
    return {"ok": False, "value": None, "error": "invalid"}


def main():
    rng = random.Random(20261207)
    stats = list(STATS)
    alphabet = "0123456789 ()RSZXDT-+\t"
    for _ in range(200):
        stats.append("".join(rng.choice(alphabet) for _ in range(rng.randint(0, 24))))
    lines = []
    for stat in stats:
        args = {"stat": stat}
        try:
            resp = _ok(probe._stat_state_py(stat))
        except (IndexError, ValueError):
            resp = _bad()
        lines.append(canon({"op": "state", "args": args}) + "\t" + canon(resp))
        try:
            resp = _ok(probe._stat_ppid_py(stat))
        except (IndexError, ValueError):
            resp = _bad()
        lines.append(canon({"op": "ppid", "args": args}) + "\t" + canon(resp))
    for value in VALUES:
        triples = [list(t) for t in probe._tcp_deps_py(value)]
        lines.append(canon({"op": "tcp_deps", "args": {"value": value}}) + "\t" + canon(_ok(triples)))
    FIXTURES.mkdir(parents=True, exist_ok=True)
    (FIXTURES / "cases.txt").write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    print(len(lines), "probe parse cases")


if __name__ == "__main__":
    main()
