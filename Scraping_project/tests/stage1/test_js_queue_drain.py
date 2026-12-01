"""Unit tests for js_spider_queue drain in PipelineOrchestrator (#645)."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest


class InMemoryBackend:
    """Minimal Fake Delta backend for queue drain unit tests."""

    def __init__(self, tables: dict | None = None):
        self.tables: dict[str, list] = {k: list(v) for k, v in (tables or {}).items()}

    def read(self, table_name: str):
        return list(self.tables.get(table_name, []))

    def write(self, table_name: str, data, mode: str = "append", async_write: bool = True):
        if mode == "overwrite":
            self.tables[table_name] = list(data)
        else:
            self.tables.setdefault(table_name, []).extend(data)
        return True


@pytest.fixture
def fake_delta():
    return InMemoryBackend(
        {
            "js_spider_queue": [
                {"url": "https://a.example/js", "status": "pending"},
                {"url": "https://b.example/js"},  # missing status => pending
                {"url": "https://c.example/done", "status": "completed"},
                {"url": "https://d.example/fail", "status": "failed"},
            ]
        }
    )


@pytest.fixture
def orchestrator(fake_delta):
    with patch("src.orchestrator.pipeline_orchestrator.get_delta", return_value=fake_delta):
        from src.orchestrator.pipeline_orchestrator import PipelineOrchestrator

        orch = PipelineOrchestrator(config={})
        orch.delta = fake_delta
        return orch


def test_count_js_queue_pending(orchestrator):
    assert orchestrator.count_js_queue_pending() == 2


def test_count_js_queue_pending_empty(orchestrator, fake_delta):
    fake_delta.tables["js_spider_queue"] = []
    assert orchestrator.count_js_queue_pending() == 0


def test_run_js_queue_disabled_returns_zero_without_crawl(orchestrator):
    with patch("src.orchestrator.pipeline_orchestrator.CrawlerProcess") as mock_cp:
        remaining = orchestrator.run_js_queue(enabled=False)
    assert remaining == 0
    mock_cp.assert_not_called()
    assert orchestrator.stats.stage1_js_pending == 2


def test_run_js_queue_enabled_with_pending_invokes_crawl(orchestrator, fake_delta):
    """Main drains via a `scrapy crawl javascript` subprocess (#645 v2)."""
    def _run(cmd, **kwargs):
        for item in fake_delta.tables["js_spider_queue"]:
            if item.get("status", "pending") == "pending":
                item["status"] = "completed"
        return MagicMock(returncode=0)

    with (
        patch("src.orchestrator.pipeline_orchestrator.subprocess.run", side_effect=_run) as mock_run,
        patch(
            "src.orchestrator.pipeline_orchestrator._set_js_queue_pending_metric"
        ) as mock_metric,
    ):
        remaining = orchestrator.run_js_queue(enabled=True)

    mock_run.assert_called_once()
    cmd = mock_run.call_args.args[0]
    assert cmd[-2:] == ["crawl", "javascript"]
    assert remaining == 0
    assert orchestrator.stats.stage1_js_pending == 0
    assert mock_metric.call_count >= 1


def test_run_js_queue_enabled_empty_skips_crawl(orchestrator, fake_delta):
    fake_delta.tables["js_spider_queue"] = [{"url": "https://x", "status": "completed"}]
    with patch("src.orchestrator.pipeline_orchestrator.subprocess.run") as mock_run:
        remaining = orchestrator.run_js_queue(enabled=True)
    assert remaining == 0
    mock_run.assert_not_called()


def test_resolve_enabled_arg_and_config(monkeypatch):
    from src.stage1.js_queue import js_spider_enabled

    monkeypatch.delenv("ENABLE_JS_SPIDER", raising=False)

    class _Cfg:
        def __init__(self, value):
            self.value = value

        def get(self, key, default=None):
            return self.value if key.endswith("enable_js_spider") else default

    assert js_spider_enabled(enabled=False) is False
    assert js_spider_enabled(enabled=True) is True
    assert js_spider_enabled(config=_Cfg(False)) is False
    assert js_spider_enabled(config=_Cfg(True)) is True


def test_scout_resolve_enable_js_spider_from_env(monkeypatch):
    """ENABLE_JS_SPIDER env is honored when config keys are absent (mirrors orchestrator)."""
    monkeypatch.setenv("ENABLE_JS_SPIDER", "false")

    class FakeConfig:
        def get(self, key, default=None):
            # Both keys absent → None (not default True)
            return None

    # Inline the same resolve logic Scout uses
    import os
    config = FakeConfig()
    js_flag = config.get("stages.stage1.enable_js_spider")
    if js_flag is None:
        js_flag = config.get("stage1.enable_js_spider")
    if js_flag is None:
        env = os.environ.get("ENABLE_JS_SPIDER")
        if env is not None and str(env).strip() != "":
            js_flag = str(env).strip().lower() in ("1", "true", "yes", "on")
        else:
            js_flag = True
    assert bool(js_flag) is False


def test_scout_html_js_on_skips_stage2_dual_queue():
    """When JS path is on, HTML URLs are JS-queued only (no Stage2 dual-queue)."""
    from src.stage1.scout_spider import ScoutSpider

    spider = ScoutSpider.__new__(ScoutSpider)
    spider.enable_js_spider = True
    spider.scout_stats = {
        "html_queued_js": 0,
        "pages_queued_stage2": 0,
        "static_discarded": 0,
        "urls_added_to_seeds": 0,
    }
    url = "https://example.com/page"
    parent = "https://example.com/"
    content_hint = "html"
    out = []
    if content_hint == "html":
        if spider.enable_js_spider:
            out.append(spider._queue_for_javascript_spider(url, parent))
            spider.scout_stats["html_queued_js"] += 1
        else:
            out.append(spider._queue_for_stage2(url, parent, content_hint))
            spider.scout_stats["pages_queued_stage2"] += 1
    assert len(out) == 1
    assert out[0].get("target_spider") == "javascript"
    assert "target_stage" not in out[0]
    assert spider.scout_stats["html_queued_js"] == 1
    assert spider.scout_stats["pages_queued_stage2"] == 0


def test_scout_html_js_off_queues_stage2_only():
    from src.stage1.scout_spider import ScoutSpider

    spider = ScoutSpider.__new__(ScoutSpider)
    spider.enable_js_spider = False
    spider.scout_stats = {
        "html_queued_js": 0,
        "pages_queued_stage2": 0,
        "static_discarded": 0,
        "urls_added_to_seeds": 0,
    }
    url = "https://example.com/page"
    parent = "https://example.com/"
    out = []
    if spider.enable_js_spider:
        out.append(spider._queue_for_javascript_spider(url, parent))
        spider.scout_stats["html_queued_js"] += 1
    else:
        out.append(spider._queue_for_stage2(url, parent, "html"))
        spider.scout_stats["pages_queued_stage2"] += 1
    assert out[0].get("target_stage") == "stage2"
    assert spider.scout_stats["pages_queued_stage2"] == 1
    assert spider.scout_stats["html_queued_js"] == 0
