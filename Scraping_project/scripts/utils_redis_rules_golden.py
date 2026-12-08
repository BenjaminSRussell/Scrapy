"""Writes the Python results for the pure rules in src/utils/redis.py (the parity goldens).

Run from Scraping_project/:  python scripts/utils_redis_rules_golden.py
Writes utils_redis_rules/tests/fixtures/cases.txt. Each line is ``<request>\t<response>``, both canonical JSON
(sort_keys, compact, ASCII escaped). Non-ASCII inputs are declined by the Rust side, so their golden is the decline
response (value null); the Python path for them is covered by the unit tests.
"""

import hashlib
import itertools
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from src.utils import redis as R  # noqa: E402

FIXTURES = ROOT / "utils_redis_rules" / "tests" / "fixtures"

SITE_CANDIDATES = [
    "default", "a", "A1._-", "x.y", "-x", "1ok", "a b", "a:b", "a/b", "ok\n", "", " ", "a" * 128, "a" * 129,
    "a.b_c-d", "Z9", "_u", ".x", "é", "site x",
]
PREFIXES = ["seen", "scout", "a:b", "p\nq", "p\rq", "p\x00q", "p q", "x" * 40, "é", ""]
SITES = ["default", "x.y", "Z9", "a:b", "é"]
NAME_HOST = [
    ("stage2:x", "::1"), ("stage2", "example.com"), ("", ""), ("a\x00b", "c"), ("x", ""), ("nm", "h" * 300),
]


def canon(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"))


def expected_site(c):
    if not c.isascii():
        return {"ok": True, "value": None, "error": None}
    return {"ok": True, "value": bool(R._site_id_ok_py(c)), "error": None}


def expected_seen(site, prefix):
    if not (site.isascii() and prefix.isascii()):
        return {"ok": True, "value": None, "error": None}
    if any(ch in prefix for ch in "\r\n\x00"):
        return {"ok": True, "value": None, "error": "bad_prefix"}
    return {"ok": True, "value": f"site:{site}:{prefix}:urls", "error": None}


def expected_circuit(name, host):
    digest = hashlib.sha256(f"{name}\0{host}".encode()).hexdigest()
    return {"ok": True, "value": [f"cbstate:{digest}", f"cbfail:{digest}"], "error": None}


def main():
    lines = []
    for c in SITE_CANDIDATES:
        lines.append(canon({"op": "site_id_ok", "args": {"candidate": c}}) + "\t" + canon(expected_site(c)))
    for site, prefix in itertools.product(SITES, PREFIXES):
        lines.append(canon({"op": "seen_set_key", "args": {"site": site, "prefix": prefix}}) + "\t"
                     + canon(expected_seen(site, prefix)))
    for name, host in NAME_HOST:
        lines.append(canon({"op": "circuit_keys", "args": {"name": name, "host": host}}) + "\t"
                     + canon(expected_circuit(name, host)))
    for shed, low, exhausted in itertools.product([False, True], repeat=3):
        value = R._shed_or_block_py(shed, low, exhausted)
        lines.append(canon({"op": "shed_or_block", "args": {"shed_mode": shed, "low_priority": low,
                                                           "exhausted": exhausted}}) + "\t"
                     + canon({"ok": True, "value": value, "error": None}))
    FIXTURES.mkdir(parents=True, exist_ok=True)
    (FIXTURES / "cases.txt").write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    print(len(lines), "redis rule cases")


if __name__ == "__main__":
    main()
