"""Writes the Python results for the discovery dedup key helpers (the parity goldens).

Run from Scraping_project/:  python scripts/stage1_keys_golden.py
Writes stage1_keys/tests/fixtures/keys_cases.txt. Each line is a request and a response, separated by a
tab, both canonical JSON. A ValueError from Python becomes ``{"ok": false, "error": str(exc)}``.
"""

import json
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from src.stage1 import discovery_dedup as dd  # noqa: E402

OUT = ROOT / "stage1_keys" / "tests" / "fixtures" / "keys_cases.txt"

URLS = [
    "", "https://a.edu/", "https://a.edu/x?y=1#z", "http://WWW.UConn.edu:8080/Path",
    "https://user:pw@Host.EDU/a", "//proto.edu/rel", "  https://lead.edu/space",
    "https://a.edu/tab\there", "https://a.edu/new\nline", "mailto:x@uconn.edu",
    "ftp://files.uconn.edu/pub", "https://café.edu/ü", "https://a.edu/%E2%9C%93", "漢字",
]
HOSTS = [
    "example.com", "WWW.Example.com", "www.example.com/path?x", "example.com:443",
    "https://www.Example.com/a", "http://a.b.c/d#e", "a.edu?x=1", "/only/path", "",
    "user@host.edu", "  spaced.edu  ", "mailto:x@y.edu", "[::1]:80/x", "[bad.edu",
]
JOBS = [None, "", "job-1", "j:2"]
SITES = ["example.com", "https://www.Example.com/a", "WWW.x.edu", "http://u@h.edu:1/p", "bad site", "[x"]


def canon(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"))


def outcome(fn, *args):
    try:
        return {"ok": True, "value": fn(*args), "error": None}
    except ValueError as exc:
        return {"ok": False, "value": None, "error": str(exc)}


def main():
    reqs = []
    for u in URLS:
        reqs.append(("url_hash", {"url": u}, outcome(dd.url_hash, u)))
    for h in HOSTS:
        reqs.append(("site_key", {"url_or_host": h}, outcome(dd.site_key, h)))
    rng = random.Random(4483)
    alphabet = ["a", "B", "x.y", "www.", "://", "/", "?", "#", " ", "\t", "é", ":", "@", "1", "[", "]"]
    for _ in range(200):
        text = "".join(rng.choice(alphabet) for _ in range(rng.randint(0, 14)))
        reqs.append(("site_key", {"url_or_host": text}, outcome(dd.site_key, text)))
    for site in SITES:
        for job in JOBS:
            reqs.append(("seen_claim_key", {"site": site, "hashed": "ab12", "job_id": job},
                         outcome(dd.seen_claim_key, site, "ab12", job)))
        reqs.append(("mutex_key", {"site": site, "job_id": "job-1"}, outcome(dd.mutex_key, site, "job-1")))
    lines = [canon({"op": op, "args": args}) + "\t" + canon(resp) for op, args, resp in reqs]
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    print(len(lines), "cases")


if __name__ == "__main__":
    main()
