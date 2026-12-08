"""Writes the Python results for the url_extractor pure rules (the parity goldens).

Run from Scraping_project/:  python scripts/stage1_url_extractor_golden.py
Writes stage1_url_extractor/tests/fixtures/cases.txt. Each line is ``<request>\t<response>``, both canonical
JSON (sort_keys, compact, ASCII escaped).
"""

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from src.stage1.processors import url_extractor as ue  # noqa: E402

FIXTURES = ROOT / "stage1_url_extractor" / "tests" / "fixtures"
TEMPLATE_URLS = ["", "a", "https://x/{id}", "x/${y}", "%{z}", "<%= a %>", "[% b %]", "a__b", "x##y",
                 "normal/path?x=1", "{{t}}", "}", "a%7Bb", "x]%]"]
MATCHES = ["example.edu/a).", "example.edu/a(b)", "example.edu/x,", "example.edu/q?", "http://a.b/c)))",
           "//cdn.x.com/a*", "a.b.c!!", "a.b.c'\"", "https://z.io/a.", ")", ".", "(a)", "a.com/(x))",
           "x.org/a)b)", "", "example.edu", "a.b.c...", "x.io/p:", "ok.com/a)"]
HREFS = ["", " ", "#", " # ", "#x", "javascript:void(0)", "JavaScript:x", "mailto:a@b", "tel:+1",
         "data:text/plain,x", " data:x ", "/rel", "https://x", "\tmailto:x\n", "urn:x", "  /p  "]
DECODED = ["http", "xhttpx", "/path", "path", "//x", "", "https://a", "/", "HTTP", "x/http"]
SCHEMES = ["http", "https", "HTTP", "ftp", "", "file", "mailto"]
NETLOCS = ["example.com", "x.example.com", "example.com.evil.org", "sub.example.edu", "localhost:8080",
           "127.0.0.1", "a.b", "notexample.com", "example.edu", "", "EXAMPLE.edu", "b.a.b"]
ALLOWED = [[], ["example.edu"], ["example.com", "a.b"], ["example.com"]]


def canon(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"))


def main():
    ext = ue.URLExtractor("https://example.com/", [], heuristics=None)
    cases = []
    for url in TEMPLATE_URLS:
        cases.append(("is_likely_template", {"url": url}, ext._is_likely_template(url)))
    for decoded in DECODED:
        cases.append(("looks_like_url", {"decoded": decoded}, ue.URLExtractor._looks_like_url(decoded)))
    for m in MATCHES:
        cases.append(("trim_match", {"match": m}, ue._trim_regex_match_py(m)))
    for href in HREFS:
        cases.append(("is_skipped_href", {"url": href}, ue._is_skipped_href_py(href.strip())))
    for scheme in SCHEMES:
        for netloc in NETLOCS:
            for allowed in ALLOWED:
                args = {"scheme": scheme, "netloc": netloc, "allowed_domains": allowed}
                cases.append(("is_valid_components", args, ue._is_valid_components_py(scheme, netloc, allowed)))
    lines = []
    for op, args, value in cases:
        req = {"op": op, "args": args}
        resp = {"ok": True, "value": value, "error": None}
        lines.append(canon(req) + "\t" + canon(resp))
    FIXTURES.mkdir(parents=True, exist_ok=True)
    (FIXTURES / "cases.txt").write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    print(len(lines), "url extractor cases")


if __name__ == "__main__":
    main()
