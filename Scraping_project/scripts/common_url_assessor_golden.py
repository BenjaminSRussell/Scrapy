"""Writes the Python results for the url_value_assessor pure decisions (the parity goldens).

Run from Scraping_project/:  python scripts/common_url_assessor_golden.py
Writes common_url_assessor/tests/fixtures/cases.txt. Each line is ``<request>\t<response>``, both canonical
JSON (sort_keys, compact, ASCII escaped). Confidences cross as 16 hex digits of their bit pattern.
"""

import json
import random
import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from src.common import url_value_assessor as uva  # noqa: E402

FIXTURES = ROOT / "common_url_assessor" / "tests" / "fixtures"
HOSTS = ["example.edu", "EXAMPLE.EDU.", "education.com", "x.gov", "gov", "a.b.gov..", "", ".", "edu.",
         "co.uk", "a.b.c.d.example.com", "a.b.c.gov", "localhost", "user@host.gov:8080", "h.edu:443",
         "A.B.C.D.E.EDU", "x:1", "mail.example.org."]
TLDS = ["edu", "gov", "com", "uk", ""]
URLS = ["https://x.example/app/home", "https://x.example/apps/", "https://x.example/#/route",
        "https://x.example/dashboard/", "https://x.example/Viewer/1", "https://x.example/spa/",
        "https://x.example/APP/x", "https://x.example/a", "https://x.example/search?q=1",
        "https://x.example/tag/news", "https://x.example/archive/2020", "https://x.example/library",
        "https://x.example/Browse/", "http://y.example/Topic/z", "https://x.example/happy/path",
        "https://x.example/admin/", "https://x.example/app", "https://x.example/x/#/y",
        "https://x.example/category/c", "https://x.example/gallery", "https://x.example/Console/",
        "ftp://files.example/portal/a", "https://x.example/editor/"]
CONFS = [0.0, 0.25, 0.6, 0.61, 0.65, 0.7, 0.71, 0.9, 1.0]


def hexbits(x):
    return struct.pack(">d", float(x)).hex()


def canon(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"))


def main():
    ua = uva.URLValueAssessor(use_historical_data=False)
    rng = random.Random(20261207)
    cases = []
    for host in HOSTS:
        for tld in TLDS:
            cases.append(("host_suffix_is", {"host": host, "tld": tld}, uva._host_suffix_is(host, tld)))
    for domain in HOSTS:
        cases.append(("domain_base_score", {"domain": domain}, uva._domain_base_score_py(domain)))
    for url in URLS:
        for conf in CONFS:
            args = {"url": url, "js_confidence": hexbits(conf)}
            cases.append(("js_requirement", args, ua._assess_js_requirement_py(url, conf)))
            cases.append(("recommend_spider", args, ua._recommend_spider_py(url, conf, 50)))
    for _ in range(300):
        url = rng.choice(URLS) + rng.choice(["", "?id=3", "/x", "#/q", "/app/"])
        conf = rng.choice(CONFS + [rng.random()])
        args = {"url": url, "js_confidence": hexbits(conf)}
        cases.append(("js_requirement", args, ua._assess_js_requirement_py(url, conf)))
        cases.append(("recommend_spider", args, ua._recommend_spider_py(url, conf, 50)))
    lines = []
    for op, args, value in cases:
        req = {"op": op, "args": args}
        resp = {"ok": True, "value": value, "error": None}
        lines.append(canon(req) + "\t" + canon(resp))
    FIXTURES.mkdir(parents=True, exist_ok=True)
    (FIXTURES / "cases.txt").write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    print(len(lines), "url assessor cases")


if __name__ == "__main__":
    main()
