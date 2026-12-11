"""Parity for the optional Rust feed link choice (UTILS_RUST_FEED_LINKS, default off).

Goldens: stage1_feed_links/tests/fixtures/cases.txt (scripts/stage1_feed_links_golden.py).
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from src.stage1 import feed_parser as fp
from src.utils import rust_feed_links

GOLDEN = Path(__file__).resolve().parents[2] / "stage1_feed_links" / "tests" / "fixtures" / "cases.txt"
CASES = [line.split("\t", 1) for line in GOLDEN.read_text(encoding="utf-8").splitlines()]
needs_bin = pytest.mark.skipif(rust_feed_links.binary_path() is None, reason="stage1_feed_links binary not built")

PY_OPS = {
    "kind": lambda a: fp._kind_name_py(a["name"]),
    "rss_choose": lambda a: fp._rss_choose_py(a["items"]),
    "atom_choose": lambda a: fp._atom_choose_py(a["entries"]),
    "unique": lambda a: fp._unique_py(a["urls"], a["limit"]),
}

FEED_RSS = b"""<?xml version="1.0"?><rss version="2.0"><channel>
<item><link>  /a/1  </link></item>
<item><link>#skip</link><guid isPermaLink="false">http://no/</guid></item>
<item><guid>http://g.example/2</guid><guid>http://g.example/3</guid></item>
<item><guid isPermaLink="false">http://no/2</guid><guid> http://g.example/4 </guid></item>
<item><link>/a/1</link></item>
</channel></rss>"""

FEED_ATOM = b"""<?xml version="1.0"?><feed xmlns="http://www.w3.org/2005/Atom">
<entry><link rel="self" href="/self"/><link rel="alternate" href="/post/1"/><link href="/other"/></entry>
<entry><link rel="enclosure" href="/e.mp3"/><id>https://id.example/2</id></entry>
<entry><link rel="related" href="/rel"/><link rel="alternate" href="#x"/></entry>
<entry><id>urn:nope</id></entry>
</feed>"""


def _canon(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"))


def test_flag_off_by_default(monkeypatch):
    monkeypatch.delenv("UTILS_RUST_FEED_LINKS", raising=False)
    monkeypatch.setattr(rust_feed_links, "call", lambda *a, **k: (_ for _ in ()).throw(AssertionError("no Rust")))
    result = fp.parse_feed(FEED_RSS, feed_url="http://feed.example/rss")
    assert result.kind == "rss"
    assert result.urls[0] == "http://feed.example/a/1"


def test_python_bodies_match_goldens():
    for i, (req_text, want) in enumerate(CASES):
        req = json.loads(req_text)
        assert _canon({"ok": True, "value": PY_OPS[req["op"]](req["args"]), "error": None}) == want, f"line {i}"
    assert len(CASES) > 500


@needs_bin
def test_rust_bridge_matches_goldens(monkeypatch):
    monkeypatch.setenv("UTILS_RUST_FEED_LINKS", "1")
    for i, (req_text, want) in enumerate(CASES):
        req = json.loads(req_text)
        assert _canon(rust_feed_links.call(req["op"], req["args"])) == want, f"line {i}: {req_text}"


@needs_bin
@pytest.mark.parametrize("body,url", [(FEED_RSS, "http://feed.example/rss"), (FEED_ATOM, "http://feed.example/atom")])
def test_parse_feed_same_flag_off_and_on(monkeypatch, body, url):
    monkeypatch.delenv("UTILS_RUST_FEED_LINKS", raising=False)
    off = fp.parse_feed(body, feed_url=url)
    monkeypatch.setenv("UTILS_RUST_FEED_LINKS", "1")
    on = fp.parse_feed(body, feed_url=url)
    assert (on.kind, on.urls, on.error) == (off.kind, off.urls, off.error)
    assert on.urls, "fixture should yield links"
