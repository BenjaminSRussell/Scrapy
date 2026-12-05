"""Every Stage 1 spider yields its seed requests through Scrapy's start() (#1698 bump).

Scrapy 2.13+ calls start(); the default start() reads only start_urls. A spider that
defines only start_requests() would crawl nothing, so each spider must reach its
requests through start().
"""

import asyncio

import pytest
import scrapy

from src.stage1.experimental.deep_dive_spider import DeepDiveSpider
from src.stage1.experimental.depth_spider import DepthSpider
from src.stage1.experimental.js_spider import JavaScriptSpider
from src.stage1.scout_spider import ScoutSpider

SEEDS = ["https://www.uconn.edu/a", "https://www.uconn.edu/b"]
SPIDERS = [ScoutSpider, DeepDiveSpider, DepthSpider, JavaScriptSpider]


def _has_start_requests(cls) -> bool:
    return any("start_requests" in k.__dict__ for k in cls.__mro__)


def _collect(agen):
    async def run():
        return [r async for r in agen]

    return asyncio.run(run())


@pytest.mark.parametrize("cls", SPIDERS, ids=lambda c: c.__name__)
def test_start_is_overridden_not_scrapys_default(cls):
    # The default start() ignores start_requests(); every spider must override it.
    assert cls.start is not scrapy.Spider.start


@pytest.mark.parametrize("cls", SPIDERS, ids=lambda c: c.__name__)
def test_start_yields_the_seed_requests(cls, monkeypatch):
    spider = cls.__new__(cls)
    if _has_start_requests(cls):
        # Only start_requests() carries the seeds; start_urls is empty, so a start() that
        # ignored start_requests() would yield nothing and fail below.
        spider.start_urls = []
        seeds = [scrapy.Request(u, dont_filter=True) for u in SEEDS]
        monkeypatch.setattr(spider, "start_requests", lambda: iter(seeds), raising=False)
    else:
        spider.start_urls = list(SEEDS)
    assert [r.url for r in _collect(spider.start())] == SEEDS
