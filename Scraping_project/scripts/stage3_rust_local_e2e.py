"""Local check: serve a fixture site over HTTP, fetch its pages, run Stage 3 dedup
with the Python and the Rust MinHash backends and require identical survivors.

Needs no Kafka/Redis (in-memory fingerprint store). Build first:
  cargo build --release --manifest-path stage3_minhash/Cargo.toml
"""

from __future__ import annotations

import asyncio
import hashlib
import http.server
import re
import sys
import threading
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

BASE = "Admissions at the university open every autumn with campus tours and information sessions " * 12
PAGES = {
    "/": BASE + "home page welcome",
    "/a": BASE + "apply now",
    "/a-copy": BASE + "apply now",  # exact near-duplicate of /a
    "/b": "Library hours, study rooms, interlibrary loan, special collections and research guides " * 15,
    "/c": "Athletics schedule football basketball soccer tickets parking directions " * 15,
    "/c2": "Athletics schedule football basketball soccer tickets parking directions " * 15 + " updated",
}


class H(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        body = PAGES.get(self.path)
        if body is None:
            self.send_error(404)
            return
        data = f"<html><body><p>{body}</p></body></html>".encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *a):
        pass


async def run(docs, rust: bool):
    import os

    from src.stage3 import rust_minhash, stage3_worker

    os.environ["STAGE3_RUST_MINHASH"] = "1" if rust else "0"
    rust_minhash._disabled = False
    stage3_worker._fingerprint_redis_client = lambda: None
    w = stage3_worker.Stage3Worker.__new__(stage3_worker.Stage3Worker)
    w.SIMILARITY_THRESHOLD = 0.3
    out = await w._deduplicate_documents([dict(d) for d in docs])
    if rust:
        assert rust_minhash._proc is not None, "Rust backend not used"
    return [d["url"] for d in out]


def main() -> int:
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    docs = []
    for path in PAGES:
        html = urllib.request.urlopen(base + path, timeout=5).read().decode()
        text = re.sub(r"<[^>]+>", " ", html)
        docs.append({"url": base + path, "url_hash": hashlib.sha256(path.encode()).hexdigest(), "text_content": text})
    py = asyncio.run(run(docs, False))
    rs = asyncio.run(run(docs, True))
    print("python survivors:", [u.replace(base, "") for u in py])
    print("rust   survivors:", [u.replace(base, "") for u in rs])
    srv.shutdown()
    if py != rs:
        print("MISMATCH")
        return 1
    print(f"OK: {len(docs)} fetched, {len(py)} unique, backends identical")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
