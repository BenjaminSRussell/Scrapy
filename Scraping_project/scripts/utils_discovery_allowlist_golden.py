"""Writes the Python results for normalize_domains and host_in_domains (the parity goldens).

Run from Scraping_project/:  python scripts/utils_discovery_allowlist_golden.py
Writes utils_discovery_allowlist/tests/fixtures/cases.txt. Each line is ``<request>\t<response>``, both
canonical JSON (sort_keys, compact, ASCII escaped). The response is ``{"ok","value","error"}``.
"""

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from src.utils import discovery_allowlist as da  # noqa: E402

FIXTURES = ROOT / "utils_discovery_allowlist" / "tests" / "fixtures"

DOMAIN_INPUTS = [
    None, "", "uconn.edu", " UConn.EDU ", ".uconn.edu", "*.uconn.edu", "*.*.x", "..x", "*.", ".*.x",
    ["a.edu", "A.edu", "a.edu ", "", " ", "*.b.edu", ".c.edu", "*."], [], ["."], ["*."], ["é.EDU"],
    ["uconn.edu", "x.org", "uconn.edu"], ["\t.Mixed.Case\n"], ["a.edu", "*.a.edu", ".a.edu"],
    ["K.edu"], [""], "*.uconn.edu.",
]

HOSTS = [
    "", None, "www.uconn.edu", "uconn.edu", "UConn.EDU.", "uconn.edu.evil.com", "notuconn.edu",
    "a.b.uconn.edu", " uconn.edu ", "x.uconn.edu..", "...", "uconn.edu.", "UCONN.edu", "xuconn.edu",
    "sub.x.org", "é.edu",
]
DOMAIN_SETS = [[], ["uconn.edu"], ["uconn.edu", "x.org"], ["UCONN.edu"], [""], ["."], ["a.edu", "uconn.edu"]]


def canon(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"))


def line(req, value):
    return canon(req) + "\t" + canon({"ok": True, "value": value, "error": None})


def main():
    lines = []
    for domains in DOMAIN_INPUTS:
        req = {"op": "normalize_domains", "args": {"domains": domains}}
        lines.append(line(req, list(da._normalize_domains_py(domains))))
    for host in HOSTS:
        for domains in DOMAIN_SETS:
            req = {"op": "host_in_domains", "args": {"host": host, "domains": domains}}
            lines.append(line(req, da._host_in_domains_py(host, domains)))
    FIXTURES.mkdir(parents=True, exist_ok=True)
    (FIXTURES / "cases.txt").write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    print(len(lines), "discovery allowlist cases")


if __name__ == "__main__":
    main()
