"""Local check: a fixture site serves sitemap.jsonl; fetch it, then load it through
discovery_handoff.load_sitemap_jsonl with the Python and Rust loaders and compare
(urls and checksum), then crawl each discovered URL on the fixture site.

  cargo build --release --manifest-path stage1_discovery/Cargo.toml
"""

from __future__ import annotations

import http.server
import os
import sys
import tempfile
import threading
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


class H(http.server.BaseHTTPRequestHandler):
    base = ""

    def do_GET(self):
        if self.path == "/sitemap.jsonl":
            lines = [f'{{"url":"{self.base}/p{i}","depth":1,"status_code":200,"content_length":10,"title":"t{i}","link_count":0}}' for i in range(5)]
            lines += [f"{self.base}/bare", "{broken", ""]
            body = "\n".join(lines).encode()
        elif self.path.startswith(("/p", "/bare")):
            body = b"<html><body>page</body></html>"
        else:
            self.send_error(404)
            return
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


def main() -> int:
    from src.stage1 import discovery_handoff as dh
    from src.stage1 import rust_discovery

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
    H.base = f"http://127.0.0.1:{srv.server_address[1]}"
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    with tempfile.TemporaryDirectory() as d:
        path = Path(d) / "sitemap.jsonl"
        path.write_bytes(urllib.request.urlopen(H.base + "/sitemap.jsonl", timeout=5).read())
        os.environ["STAGE1_RUST_DISCOVERY"] = "0"
        py = dh.load_sitemap_jsonl(path)
        os.environ["STAGE1_RUST_DISCOVERY"] = "1"
        rust_discovery._disabled = False
        rs = dh.load_sitemap_jsonl(path)
        assert rust_discovery._proc is not None, "Rust backend not used"
    ok = py == rs
    fetched = sum(urllib.request.urlopen(u, timeout=5).status == 200 for u in rs[0])
    srv.shutdown()
    print(f"urls={len(rs[0])} fetched={fetched} identical={ok}")
    return 0 if ok and fetched == len(rs[0]) else 1


if __name__ == "__main__":
    raise SystemExit(main())
