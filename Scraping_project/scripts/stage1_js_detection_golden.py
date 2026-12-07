"""Writes the Python results for js_detection JSDetector matchers (the parity goldens).

Run from Scraping_project/:  python scripts/stage1_js_detection_golden.py
Writes stage1_js_detection/tests/fixtures/cases.txt. Each line is ``<request>\t<response>``, both canonical JSON
(sort_keys, compact, ASCII escaped). An exception is ``{"ok": false, "value": null, "error": str(exc)}``.
"""

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import logging

from scrapy.http import HtmlResponse

from src.stage1 import js_detection as jd

logging.disable(logging.WARNING)

FIXTURES = ROOT / "stage1_js_detection" / "tests" / "fixtures"

def canon(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"))


DOCS = [
    "<html><body><p>Hello world, a plain server page with enough words here.</p></body></html>",
    '<html><body><div id="root"></div><script src="/static/js/main.abc12345.js"></script></body></html>',
    '<html><head><script src="https://cdn.example/react.js"></script><script>window.__NEXT_DATA__={}</script>'
    '</head><body><div id="__next"></div></body></html>',
    "<html><body><script>window.__INITIAL_STATE__ = {}; fetch('/a').then(x); await y; axios.get();</script></body></html>",
    "<html><body><pre>fetch(...).then(...) and react-dom tutorial</pre></body></html>",
    '<html><body><div class="svelte-abc"></div><script src="/_next/static/chunks/app.0123456789.js"></script></body></html>',
    '<html><body><div data-v-1234 v-cloak></div></body></html>',
    '<html><body><div ng-app ng-controller="x"></div><script src="vendor.deadbeef00.js"></script>'
    '<script src="bundle.deadbeef00.js"></script><script src="runtime.deadbeef00.js"></script>'
    '<script src="main.deadbeef00.js"></script></body></html>',
    "<HTML><BODY><SCRIPT>WINDOW.__store__ = 1; ASYNC FUNCTION f(){ await x } Promise.all([]);</SCRIPT></BODY></HTML>",
    "<html><body><p>Ünïcode İstanbul ΑΣ text</p><script>async function q(){}</script></body></html>",
    '<html><body><script src="/_nuxt/x.js"></script><script src="/static/js/x.js"></script>'
    '<div id="__nuxt"></div></body></html>',
    "<html><body></body></html>",
    '<html><body><script>window.__APOLLO_STATE__=1; window.__REDUX_STATE__=2; .then( .then( .then(</script>'
    '<script src="app.0123456789ab.js"></script></body></html>',
]


def main():
    lines = []
    for doc in DOCS:
        resp = HtmlResponse(url="https://site.example/", body=doc.encode("utf-8"), encoding="utf-8")
        det = jd.JSDetector(resp)
        srcs = resp.css("script::attr(src)").getall()
        cases = [
            ("framework", {"markup": det.markup}, det._detect_spa_framework_py()["framework"]),
            ("state_objects", {"markup": det.markup}, det._detect_state_objects_py()["objects"]),
            ("async_count", {"markup": det.markup}, det._detect_async_loading_py()["count"]),
            ("bundled", {"srcs": srcs},
             [s for s in srcs if any(p.search(s) for p in jd.JSDetector.BUNDLED_APP_PATTERNS)]),
        ]
        for op, args, value in cases:
            req = {"op": op, "args": args}
            lines.append(canon(req) + "\t" + canon({"ok": True, "value": value, "error": None}))
    FIXTURES.mkdir(parents=True, exist_ok=True)
    (FIXTURES / "cases.txt").write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    print(len(lines), "js detection cases")


if __name__ == "__main__":
    main()

