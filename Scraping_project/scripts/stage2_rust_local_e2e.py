"""Local check: fetch a fixture site over HTTP through IntelligentAnalyzer.analyze with
the Python and Rust Stage 2 metrics and require identical records (no Kafka/Delta needed).

  cargo build --release --manifest-path stage2_analysis/Cargo.toml
"""

from __future__ import annotations

import http.server
import os
import sys
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

BODY = "Research funding and graduate programs described for applicants and visiting scholars. " * 15
PAGES = {
    "/": f"<html><head><title>Home</title></head><body><nav><a href='/n.pdf'>n</a></nav><p>{BODY}</p><a href='/guide.PDF'>guide</a><a href='/b'>b</a></body></html>",
    "/b": f"<html><body><header>skip</header><h1>B</h1><p>{BODY} caf&eacute;</p><a href='x.pdf?dl=1'>x</a></body></html>",
    "/short": "<p>tiny page</p>",
    "/paper": "<html><head><meta name='citation_title' content=' A Paper &amp; More '>"
    "<meta name='citation_author' content='Ada Lovelace'><meta name='citation_author' content='Alan Turing'>"
    "<meta name='citation_publication_date' content='2021/03/04'><meta property='citation_journal_title' content='J Test'>"
    f"</head><body><p>{BODY} See doi:10.1234/paper.2021.5). Also 10.5555/x.</p></body></html>",
}


class H(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        body = PAGES.get(self.path)
        if body is None:
            self.send_error(404)
            return
        data = body.encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *a):
        pass


class NullDelta:
    def write(self, *a, **k):
        pass


def crawl(base: str, rust: bool) -> dict:
    import httpx

    from src.stage2 import rust_analysis
    from src.stage2.intelligent_analyzer import IntelligentAnalyzer

    os.environ["STAGE2_RUST_ANALYSIS"] = "1" if rust else "0"
    os.environ["STAGE2_RUST_CITATIONS"] = "1" if rust else "0"
    rust_analysis._disabled = False
    a = IntelligentAnalyzer(client=httpx.Client(timeout=5), delta=NullDelta())
    out = {p: a.analyze(base + p) for p in PAGES}
    if rust:
        assert rust_analysis._proc is not None, "Rust backend not used"
        assert not rust_analysis._disabled, "Rust backend disabled mid-run"
    return out


def main() -> int:
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    py, rs = crawl(base, False), crawl(base, True)
    srv.shutdown()
    for p in PAGES:
        a = {k: v for k, v in py[p].items() if k != "url"}
        b = {k: v for k, v in rs[p].items() if k != "url"}
        if a != b:
            print("MISMATCH", p, {k: (a[k], b.get(k)) for k in a if a[k] != b.get(k)})
            return 1
        print(p, "words", a["word_count"], "pdf", a["pdf_links"], "q", a["quality_score"], "citations", len(a["citations"]))
    assert py["/paper"]["citations"], "citation fixture produced no rows"
    print(f"OK: {len(PAGES)} pages crawled, Python and Rust records identical (metrics + citations)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
