"""Parity for the Stage 3 dedup branch table (STAGE3_RUST_DEDUPE_RULES, default off) and the fingerprint store
behind the ``FingerprintRedis`` protocol.

Goldens: stage3_dedupe_rules/tests/fixtures/cases.txt (scripts/stage3_dedupe_rules_golden.py).
The dict-backed fake stands in for the Redis hash; no server is needed.
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest

from src.stage3 import rust_dedupe_rules
from src.stage3.stage3_worker import (
    _FINGERPRINT_KEY,
    FingerprintStore,
    Stage3Worker,
    _dedupe_step_py,
    dedupe_step,
)

GOLDEN = Path(__file__).resolve().parents[3] / "stage3_dedupe_rules" / "tests" / "fixtures" / "cases.txt"
CASES = [line.split("\t", 1) for line in GOLDEN.read_text(encoding="utf-8").splitlines()]
needs_bin = pytest.mark.skipif(rust_dedupe_rules.binary_path() is None, reason="stage3_dedupe_rules binary not built")

TEXT_A = "alpha beta gamma delta epsilon zeta eta theta iota kappa lambda mu nu xi omicron pi rho sigma tau"
TEXT_B = "one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen"


class DictFingerprintRedis:
    """In-memory FingerprintRedis. ``fail_*`` makes the matching call raise, to test the fallbacks."""

    def __init__(self, fail_get=False, fail_set=False):
        self.hashes: dict[str, dict[str, str]] = {}
        self.fail_get = fail_get
        self.fail_set = fail_set

    def hgetall(self, name):
        if self.fail_get:
            raise ConnectionError("down")
        return dict(self.hashes.get(name, {}))

    def hset(self, name, mapping):
        if self.fail_set:
            raise ConnectionError("down")
        self.hashes.setdefault(name, {}).update(mapping)
        return len(mapping)


def _worker(fingerprint_redis):
    worker = Stage3Worker.__new__(Stage3Worker)  # skips __init__, as the existing test doubles do
    worker._fingerprints = FingerprintStore(0.3, redis_client=fingerprint_redis)
    return worker


def _docs():
    return [
        {"url_hash": "h1", "url": "https://a/1", "text_content": TEXT_A},
        {"url_hash": "h2", "url": "https://a/2", "text_content": TEXT_A},  # identical text: similar
        {"url_hash": "h3", "url": "https://a/3", "text_content": ""},  # no text: silent skip
        {"url_hash": "h4", "url": "https://a/4", "text_content": TEXT_B},
        {"url_hash": "h1", "url": "https://a/5", "text_content": TEXT_B},  # seen hash in this batch
    ]


def _kept(worker):
    return [d["url_hash"] for d in asyncio.run(worker._deduplicate_documents(_docs()))]


def test_branch_table_matches_python_reference_flag_off(monkeypatch):
    monkeypatch.delenv("STAGE3_RUST_DEDUPE_RULES", raising=False)
    monkeypatch.setattr(rust_dedupe_rules, "call", lambda *a, **k: (_ for _ in ()).throw(AssertionError("no Rust")))
    assert dedupe_step(False, False, None, None) == (False, False)
    assert dedupe_step(True, True, None, None) == (False, False)
    assert dedupe_step(True, False, True, None) == (False, True)
    assert dedupe_step(True, False, False, False) == (False, True)
    assert dedupe_step(True, False, False, True) == (True, True)


def test_python_reference_matches_goldens():
    for i, (req_text, want) in enumerate(CASES):
        req = json.loads(req_text)
        a = req["args"]
        keep, mark = _dedupe_step_py(a["has_text"], a["seen"], a["similar"], a["added"])
        got = json.dumps({"ok": True, "value": [keep, mark], "error": None}, sort_keys=True, separators=(",", ":"))
        assert got == want, f"line {i}"
    assert len(CASES) == 36


@needs_bin
def test_rust_bridge_matches_goldens(monkeypatch):
    monkeypatch.setenv("STAGE3_RUST_DEDUPE_RULES", "1")
    for i, (req_text, want) in enumerate(CASES):
        req = json.loads(req_text)
        out = rust_dedupe_rules.call(req["op"], req["args"])
        assert json.dumps(out, sort_keys=True, separators=(",", ":")) == want, f"line {i}: {req_text}"


def test_dedup_loop_keeps_first_copies_flag_off(monkeypatch):
    monkeypatch.delenv("STAGE3_RUST_DEDUPE_RULES", raising=False)
    assert _kept(_worker(DictFingerprintRedis())) == ["h1", "h4"]


@needs_bin
def test_dedup_loop_same_flag_off_and_on(monkeypatch):
    monkeypatch.delenv("STAGE3_RUST_DEDUPE_RULES", raising=False)
    off = _kept(_worker(DictFingerprintRedis()))
    monkeypatch.setenv("STAGE3_RUST_DEDUPE_RULES", "1")
    on = _kept(_worker(DictFingerprintRedis()))
    assert on == off == ["h1", "h4"]


def test_fingerprints_survive_a_new_process_through_the_fake(monkeypatch):
    monkeypatch.delenv("STAGE3_RUST_DEDUPE_RULES", raising=False)
    redis = DictFingerprintRedis()
    assert _kept(_worker(redis)) == ["h1", "h4"]
    assert set(redis.hashes[_FINGERPRINT_KEY]) == {"h1", "h4"}
    # A new worker, same Redis: the earlier fingerprints are loaded and everything is a duplicate.
    assert _kept(_worker(redis)) == []


def test_unreadable_payloads_are_ignored_on_load():
    redis = DictFingerprintRedis()
    redis.hashes[_FINGERPRINT_KEY] = {"bad": "not,numbers", "short": "1,2,3"}
    store = FingerprintStore(0.3, redis_client=redis)
    assert store._hashes == {}


def test_load_failure_falls_back_to_in_memory(monkeypatch):
    monkeypatch.delenv("STAGE3_RUST_DEDUPE_RULES", raising=False)
    redis = DictFingerprintRedis(fail_get=True)
    assert _kept(_worker(redis)) == ["h1", "h4"]
    assert redis.hashes == {}  # nothing was persisted once the read failed


def test_persist_failure_disables_redis_but_keeps_dedup(monkeypatch):
    monkeypatch.delenv("STAGE3_RUST_DEDUPE_RULES", raising=False)
    redis = DictFingerprintRedis(fail_set=True)
    worker = _worker(redis)
    assert _kept(worker) == ["h1", "h4"]
    assert worker._fingerprints._redis is None
