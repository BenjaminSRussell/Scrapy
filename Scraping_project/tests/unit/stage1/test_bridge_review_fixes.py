"""Regressions from the self-review of the Scrapy branch (run-and-use pass 3, 2026-12-09).

- A malformed reply from a bridge helper is a RuntimeError, so the flag-on code falls back to Python (it used to
  escape as a ValueError from json.loads and skip the fallback).
- A reply cut off mid-line (the helper died while writing) is retried on a fresh helper, not returned as a
  partial answer.
"""
import io

import pytest

from src.stage1 import rust_url_policy
from src.stage1 import url_policy as up
from src.utils import rust_line_process as lp
from src.utils import rust_url_extractor


def test_malformed_policy_reply_is_a_runtime_error(monkeypatch):
    monkeypatch.setattr(rust_url_policy, "binary_path", lambda: __file__)
    monkeypatch.setattr(lp, "request", lambda binary, line: "not json at all")
    with pytest.raises(RuntimeError, match="malformed reply"):
        rust_url_policy.call("rule_matches", {"rule": "a", "url": "http://a/"})


def test_flag_on_falls_back_to_python_on_a_malformed_reply(monkeypatch):
    monkeypatch.setenv("STAGE1_RUST_URL_POLICY", "1")
    monkeypatch.setattr(rust_url_policy, "binary_path", lambda: __file__)
    monkeypatch.setattr(lp, "request", lambda binary, line: "{truncated")
    assert up.rule_matches("example.edu", "https://www.example.edu/x") is True


def test_malformed_extractor_reply_is_a_runtime_error(monkeypatch):
    monkeypatch.setattr(rust_url_extractor, "binary_path", lambda: __file__)
    monkeypatch.setattr(lp, "request", lambda binary, line: "{")
    with pytest.raises(RuntimeError, match="malformed reply"):
        rust_url_extractor.call("is_skipped_href", {"url": "#"})


class _Stream(io.StringIO):
    def __init__(self, text=""):
        super().__init__(text)
        self._pending = text

    def readline(self):
        out, sep, rest = self._pending.partition("\n")
        self._pending = rest
        return out + sep


class _Proc:
    def __init__(self, reply_text):
        self.stdin = io.StringIO()
        self.stdout = _Stream(reply_text)
        self.args = ["fake"]

    def poll(self):
        return None

    def kill(self):
        pass

    def wait(self, timeout=None):
        return 0


def test_reply_cut_off_mid_line_is_retried_on_a_fresh_helper(monkeypatch):
    started = []
    replies = ['{"ok": tru', '{"ok": true}\n']  # first helper dies mid-line; second answers in full

    def fake_start(binary):
        started.append(binary)
        return _Proc(replies.pop(0))

    monkeypatch.setattr(lp, "_start", fake_start)
    lp.shutdown()
    try:
        assert lp.request(__file__, '{"op":"x"}') == '{"ok": true}'
        assert len(started) == 2
    finally:
        lp.shutdown()
