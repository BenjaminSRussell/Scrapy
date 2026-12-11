"""Local check: serve long documents over HTTP, fetch them, build Stage 4 chunk records
with the Python and Rust chunkers and require identical records (no Delta/models needed).

  cargo build --release --manifest-path stage4_chunker/Cargo.toml
"""

from __future__ import annotations

import http.server
import os
import signal
import sys
import threading
import urllib.request
from pathlib import Path

if not hasattr(signal, "SIGKILL"):  # Windows: pdf_sandbox references it at import
    signal.SIGKILL = 9  # type: ignore[attr-defined]

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

SENT = "Faculty publish findings on materials science. Students join labs in their second year. "
DOCS = {
    "/long": SENT * 400,
    "/nodots": ("campus life and housing options " * 600).strip(),
    "/unicode": ("Étude sur le café. 日本語のテキスト。 😀 " * 300),
    "/short": "Short document.",
}


class H(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        body = DOCS.get(self.path)
        if body is None:
            self.send_error(404)
            return
        data = body.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *a):
        pass


class StubDelta:
    def write(self, *a, **k):
        pass


def chunk_all(base: str, rust: bool):
    from src.stage4 import large_doc_processor as ldp
    from src.stage4 import rust_chunker

    os.environ["STAGE4_RUST_CHUNKER"] = "1" if rust else "0"
    rust_chunker._disabled = False
    ldp.get_delta = lambda: StubDelta()
    proc = ldp.LargeDocProcessor()
    out = {}
    for path in DOCS:
        text = urllib.request.urlopen(base + path, timeout=5).read().decode("utf-8")
        out[path] = proc.chunk_records(base + path, path, text)
    if rust:
        assert rust_chunker._proc is not None, "Rust backend not used"
    return out


def main() -> int:
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    py, rs = chunk_all(base, False), chunk_all(base, True)
    srv.shutdown()
    for path in DOCS:
        a = [{k: v for k, v in c.items() if k != "url"} for c in py[path]]
        b = [{k: v for k, v in c.items() if k != "url"} for c in rs[path]]
        if a != b:
            print("MISMATCH", path)
            return 1
        print(path, "chunks", len(a))
    print(f"OK: {len(DOCS)} documents chunked, Python and Rust records identical")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
