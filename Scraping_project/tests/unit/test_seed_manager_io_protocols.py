"""SeedManager's Delta and Redis I/O behind the SeedLakehouse and SeedRedis protocols, with dict-backed fakes.

The fakes implement only what the seed paths call: ``merge_into`` (upsert by merge key) and the Redis
``zcard`` / ``info`` reads that the enqueue gate uses. No server is needed. These cover the write and gate
decisions; URL validation and the rejection counts are covered by the existing seed tests.
"""

from __future__ import annotations

from typing import Any

import pytest

from src.lakehouse.seed_manager import SEED_REDIS_DEPTH_KEY, SeedManager, default_url_hasher

pytestmark = pytest.mark.unit


class DictLakehouse:
    """In-memory SeedLakehouse: upserts keyed by ``merge_key``, returns the number of rows merged."""

    def __init__(self) -> None:
        self.tables: dict[str, dict[Any, dict[str, Any]]] = {}

    def merge_into(self, table_name, updates_data, merge_key, update_columns) -> int:
        table = self.tables.setdefault(table_name, {})
        for row in updates_data:
            table[row[merge_key]] = dict(row)
        return len(updates_data)

    def rows(self, table_name: str) -> list[dict[str, Any]]:
        return list(self.tables.get(table_name, {}).values())


class FakeRedis:
    """In-memory SeedRedis. ``depth=None`` makes ``zcard`` raise (unknown state)."""

    def __init__(self, depth: int | None = 0, used: int = 0, maxmemory: int = 0) -> None:
        self.depth = depth
        self.used = used
        self.maxmemory = maxmemory

    def zcard(self, name: str) -> int:
        assert name == SEED_REDIS_DEPTH_KEY
        if self.depth is None:
            raise ConnectionError("down")
        return self.depth

    def info(self, section: str) -> dict[str, Any]:
        assert section == "memory"
        return {"used_memory": self.used, "maxmemory": self.maxmemory}


URLS = ["https://uconn.edu/about/", "https://example.com/offsite", "https://uconn.edu/about/"]


def _add(manager: SeedManager) -> dict[str, Any]:
    return manager.add_urls_to_seeds(
        urls=URLS,
        source_url="https://uconn.edu/",
        source_spider="scout",
        write_domain_urls=True,
        enqueue_stage2=False,
    )


def test_seed_rows_land_in_the_fake_keyed_by_url_hash():
    lake = DictLakehouse()
    result = _add(SeedManager(lake, redis_client=FakeRedis(depth=0)))
    assert result["seed_inserted"] == 2
    hashes = {row["url_hash"] for row in lake.rows("seed_urls")}
    assert hashes == {default_url_hasher(u) for u in ("https://uconn.edu/about/", "https://example.com/offsite")}


def test_repeat_run_is_idempotent_on_the_fake():
    lake = DictLakehouse()
    manager = SeedManager(lake, redis_client=FakeRedis(depth=0))
    _add(manager)
    before = {r["url_hash"]: r["url"] for r in lake.rows("seed_urls")}
    _add(manager)
    # discovered_at is refreshed on each run (update_columns); the merge key set must not grow.
    assert {r["url_hash"]: r["url"] for r in lake.rows("seed_urls")} == before
    assert len(lake.rows("seed_urls")) == len(before) == 2


def test_depth_above_the_watermark_writes_nothing():
    lake = DictLakehouse()
    _add(SeedManager(lake, redis_client=FakeRedis(depth=10**9)))
    assert lake.tables.get("seed_urls", {}) == {}


def test_unknown_depth_blocks_the_write():
    lake = DictLakehouse()
    _add(SeedManager(lake, redis_client=FakeRedis(depth=None)))
    assert lake.tables.get("seed_urls", {}) == {}


def test_memory_at_the_watermark_blocks_the_write():
    lake = DictLakehouse()
    _add(SeedManager(lake, redis_client=FakeRedis(depth=0, used=99, maxmemory=100), memory_watermark=0.9))
    assert lake.tables.get("seed_urls", {}) == {}


def test_memory_under_the_watermark_allows_the_write():
    lake = DictLakehouse()
    _add(SeedManager(lake, redis_client=FakeRedis(depth=0, used=10, maxmemory=100), memory_watermark=0.9))
    assert len(lake.rows("seed_urls")) == 2
