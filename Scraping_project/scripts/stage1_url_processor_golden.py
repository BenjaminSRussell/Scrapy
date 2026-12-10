"""Writes the Python results for the url_processor pure decisions (the parity goldens).

Run from Scraping_project/:  python scripts/stage1_url_processor_golden.py
Writes stage1_url_processor/tests/fixtures/cases.txt. Each line is ``<request>\t<response>``, both canonical
JSON (sort_keys, compact, ASCII escaped). The js confidence crosses as 16 hex digits of its bit pattern.
"""

import json
import random
import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from src.stage1.processors import url_processor as up  # noqa: E402

FIXTURES = ROOT / "stage1_url_processor" / "tests" / "fixtures"
PATHS = ["/", "", "/a/b.PNG", "/a.jpg?x", "/a.jpeg", "/checkout", "/CHECKOUT", "/shop/checkout", "/checkout/",
         "/wp-login.php", "/WP-LOGIN.PHP", "/wp-login.phpx", "/a.css", "/x.mp4", "/x.pdf", "/doc.docx", "/a/.exe",
         "/a.woff2", "/a.map", "/checkoutx", "/shop.checkout", "/x.gz", "/a.svg", "/a.rpm", "/a.mkv"]
URLS = ["https://a/r.PDF", "https://a/x.docx", "https://a/x.doc?dl=1", "https://a/x.html", "https://a/",
        "https://a/x.pptx", "https://a/x.XLSX", "https://a/x.pdf.html", "", "https://a/x.ppt"]
CONFS = [0.0, 0.5, 0.7, 0.71, 0.9, 1.0]
# The spiders' _guess_content_type: substring checks, so an extension anywhere in the URL counts.
HINT_URLS = ["", "https://a/x.PDF", "https://a/report.pdf?x=.doc", "https://a/x.docx", "https://a/x.Doc",
             "https://a/x.xls", "https://a/x.XLSX", "https://a/x.ppt", "https://a/x.PPTX", "https://a/v.mp4",
             "https://a/v.AVI", "https://a/v.mov", "https://a/s.mp3", "https://a/s.wav", "https://a/x.html",
             "https://a/.docs/intro", "https://a/x.pd", "https://a/pdf", "https://a/x.mp4.doc",
             "https://a/slides.pptm", "https://a/a.movie", "https://a/?f=.wav", "https://a/x.p\x00df",
             "https://é.a/x.pdf", "https://a/İ.avİ", "https://a/v.avİ", "https://a/K"]


def hexbits(x):
    return struct.pack(">d", float(x)).hex()


def canon(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"))


def main():
    p = up.URLProcessor(base_url="https://a/", allowed_domains=["a"])
    rng = random.Random(20261207)
    cases = []
    for path in PATHS:
        cases.append(("should_follow_path", {"path": path}, p._should_follow_path_py(path)))
    for url in URLS:
        cases.append(("is_document_url", {"url": url}, p.is_document_url(url)))
    for _ in range(300):
        value = rng.randint(0, 100)
        depth = rng.randint(0, 12)
        conf = rng.choice(CONFS + [rng.random()])
        priority = p.calculate_priority("https://a/x", value_score=value, depth=depth, js_confidence=conf)
        cases.append(("priority", {"value_score": value, "depth": depth, "js_confidence": hexbits(conf)}, priority))
    lines = []
    for op, args, value in cases:
        req = {"op": op, "args": args}
        resp = {"ok": True, "value": value, "error": None}
        lines.append(canon(req) + "\t" + canon(resp))
    for url in HINT_URLS:
        for variant in ("scout", "depth"):
            req = {"op": "content_hint", "args": {"url": url, "variant": variant}}
            if url.isascii():
                resp = {"ok": True, "value": up.content_hint_py(url, variant), "error": None}
            else:  # Rust declines; the bridge falls back to this same Python body
                resp = {"ok": True, "value": None, "error": "declined"}
            lines.append(canon(req) + "\t" + canon(resp))
    FIXTURES.mkdir(parents=True, exist_ok=True)
    (FIXTURES / "cases.txt").write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    print(len(lines), "url processor cases")


if __name__ == "__main__":
    main()
