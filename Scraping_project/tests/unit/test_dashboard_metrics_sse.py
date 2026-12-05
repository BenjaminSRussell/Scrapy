"""#656 (opt-in): GET /api/metrics/stream. Off by default; on with CC_SSE=1 it streams upstream text as SSE."""
from __future__ import annotations

import http.server
import importlib.util
import threading
import urllib.error
import urllib.request
from pathlib import Path

import pytest

DASH = Path(__file__).resolve().parents[2] / "dashboard"


@pytest.fixture(scope="module")
def serve():
    spec = importlib.util.spec_from_file_location("_cc_serve_656", DASH / "serve.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_env_defaults_are_off_and_bounded(serve):
    assert serve.sse_enabled_from_env({}) is False
    assert serve.sse_enabled_from_env({"CC_SSE": "0"}) is False
    assert serve.sse_enabled_from_env({"CC_SSE": "1"}) is True
    assert serve.sse_interval_from_env({}) == 2.0
    assert serve.sse_interval_from_env({"CC_SSE_INTERVAL": "0"}) == 0.5
    assert serve.sse_interval_from_env({"CC_SSE_INTERVAL": "500"}) == 60.0
    assert serve.sse_max_from_env({}) == 8


def test_concurrency_slots_are_bounded(serve):
    assert serve._sse_acquire(1) is True
    assert serve._sse_acquire(1) is False
    serve._sse_release()
    assert serve._sse_acquire(1) is True
    serve._sse_release()


def _serve_app(serve, env):
    handler = type("H", (serve.DashboardHandler,), {})
    handler.configure(env)
    httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd


def test_stream_is_404_when_off(serve):
    httpd = _serve_app(serve, {})
    try:
        url = f"http://127.0.0.1:{httpd.server_address[1]}/api/metrics/stream"
        with pytest.raises(urllib.error.HTTPError) as err:
            urllib.request.urlopen(url, timeout=5)
        assert err.value.code == 404
    finally:
        httpd.shutdown()
        httpd.server_close()


def test_stream_pushes_upstream_text_when_on(serve, monkeypatch):
    monkeypatch.setattr(serve, "fetch_upstream", lambda *a, **k: b"stage1_urls_discovered_total 7\n")
    httpd = _serve_app(serve, {"CC_SSE": "1", "CC_SSE_INTERVAL": "0.5"})
    try:
        url = f"http://127.0.0.1:{httpd.server_address[1]}/api/metrics/stream"
        with urllib.request.urlopen(url, timeout=5) as resp:
            assert resp.headers.get_content_type() == "text/event-stream"
            lines = [resp.readline() for _ in range(2)]
        assert lines[0] == b"event: metrics\n"
        assert b"stage1_urls_discovered_total 7" in lines[1]
    finally:
        httpd.shutdown()
        httpd.server_close()
