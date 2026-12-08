"""JSPriorityQueue against the QueueStore protocol, using an in-memory dict-backed store.

The store implements only the Redis calls the queue makes (sorted sets, sets, hashes, delete, pipeline).
The same scenario runs on this fake and on fakeredis, and the results must match: that is the check that the
protocol is the whole I/O surface the queue depends on.
"""

from __future__ import annotations

import fakeredis
import pytest

from src.stage1.processors.js_priority_queue import JSPriorityQueue, QueueStore

pytestmark = [pytest.mark.unit, pytest.mark.stage1]


class _Pipe:
    def __init__(self, store):
        self._store = store
        self._ops = []

    def __getattr__(self, name):
        def record(*args, **kwargs):
            self._ops.append((name, args, kwargs))
            return self

        return record

    def execute(self):
        results = [getattr(self._store, name)(*args, **kwargs) for name, args, kwargs in self._ops]
        self._ops = []
        return results


class DictSortedSetStore:
    """In-memory QueueStore. Members are str (like decode_responses=True)."""

    def __init__(self):
        self.zsets: dict[str, dict[str, float]] = {}
        self.sets: dict[str, set[str]] = {}
        self.hashes: dict[str, dict[str, str]] = {}

    def _z(self, name):
        return self.zsets.setdefault(name, {})

    def zadd(self, name, mapping):
        z = self._z(name)
        added = sum(1 for m in mapping if m not in z)
        z.update({str(m): float(s) for m, s in mapping.items()})
        return added

    def zrem(self, name, *members):
        z = self._z(name)
        removed = 0
        for m in members:
            if z.pop(str(m), None) is not None:
                removed += 1
        return removed

    def _sorted(self, name):
        return sorted(self._z(name).items(), key=lambda kv: (kv[1], kv[0]))

    def zrangebyscore(self, name, min, max):  # noqa: A002 - redis-py parameter names
        lo = float("-inf") if min == "-inf" else float(min)
        exclusive = str(max).startswith("(")
        hi = float(str(max).lstrip("("))
        out = []
        for m, s in self._sorted(name):
            if s < lo:
                continue
            if (s >= hi) if exclusive else (s > hi):
                continue
            out.append(m)
        return out

    def zcard(self, name):
        return len(self._z(name))

    def zpopmax(self, name, count):
        items = self._sorted(name)
        popped = list(reversed(items))[:count]
        for m, _ in popped:
            self._z(name).pop(m)
        return popped

    def zrange(self, name, start, end, withscores=False):
        items = self._sorted(name)
        n = len(items)
        end = n - 1 if end == -1 else end
        window = items[start : end + 1]
        return window if withscores else [m for m, _ in window]

    def sadd(self, name, *values):
        s = self.sets.setdefault(name, set())
        added = 0
        for v in values:
            if v not in s:
                s.add(v)
                added += 1
        return added

    def hset(self, name, key, value):
        h = self.hashes.setdefault(name, {})
        new = key not in h
        h[key] = value
        return 1 if new else 0

    def hget(self, name, key):
        return self.hashes.get(name, {}).get(key)

    def hdel(self, name, *keys):
        h = self.hashes.get(name, {})
        return sum(1 for k in keys if h.pop(k, None) is not None)

    def hlen(self, name):
        return len(self.hashes.get(name, {}))

    def delete(self, *names):
        n = 0
        for name in names:
            for table in (self.zsets, self.sets, self.hashes):
                if table.pop(name, None) is not None:
                    n += 1
        return n

    def pipeline(self):
        return _Pipe(self)


def _scenario(store):
    q = JSPriorityQueue(store, queue_key="scenario", max_size=5, ttl_seconds=0)
    for i in range(12):
        q.enqueue(f"https://u.edu/p{i}", priority=(i * 9) % 101, metadata={"n": i}, js_confidence=0.5)
    assert q.enqueue_batch([("https://u.edu/b", 99, {"src": "t"})]) == 1
    peeked = q.peek(10)
    stats = q.get_stats()
    dequeued = [d["url"] for d in q.dequeue(2)]
    return peeked, q.size(), stats["priority_distribution"], dequeued


def test_dict_store_satisfies_the_protocol_shape():
    store: QueueStore = DictSortedSetStore()
    assert callable(store.zadd) and callable(store.pipeline)


def test_scenario_matches_fakeredis():
    dict_result = _scenario(DictSortedSetStore())
    redis_result = _scenario(fakeredis.FakeRedis(decode_responses=True))
    assert dict_result == redis_result


def test_bounded_queue_keeps_the_highest_priorities_on_the_dict_store():
    store = DictSortedSetStore()
    q = JSPriorityQueue(store, queue_key="bounded", max_size=3, ttl_seconds=0)
    for p in [10, 90, 40, 70, 20]:
        q.enqueue(f"https://u.edu/{p}", priority=p)
    assert [p for _, p in q.peek(3)] == [90, 70, 40]
    assert q.size() == 3
    assert store.hlen(q.metadata_key) == 0  # no metadata was written for these, and nothing is orphaned


def test_dequeue_returns_metadata_and_clears_the_claim_and_index():
    store = DictSortedSetStore()
    q = JSPriorityQueue(store, queue_key="deq", max_size=0, ttl_seconds=0)
    q.enqueue("https://u.edu/a", priority=60, metadata={"k": "v"}, js_confidence=0.7)
    out = q.dequeue(1)
    assert out[0]["url"] == "https://u.edu/a"
    assert out[0]["metadata"]["k"] == "v"
    assert store.zcard(q.enqueued_key) == 0
