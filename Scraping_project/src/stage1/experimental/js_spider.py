"""Enhanced JavaScript spider with priority queue and aggressive async processing."""

import logging
from collections.abc import AsyncGenerator, Iterator
from datetime import datetime
from typing import Any
from urllib.parse import urljoin

import scrapy
from scrapy.http import Response

from src.core.config import get_config
from src.stage1.experimental.js_budget import (
    DEFAULT_MB_PER_PAGE,
    DEFAULT_MEMORY_WARNING_MB,
    memory_warning,
    resolve_js_budget,
)
from src.stage1.experimental.playwright_guard import PageLedger
from src.stage1.experimental.gate import ExperimentalSpiderMixin
from src.utils.url_canon import url_hash
from src.stage1.processors.js_priority_queue import JSPriorityQueue
from src.stage1.processors.url_processor import URLProcessor
from src.stage1.middlewares.spider_config import get_spider_settings
from src.utils.delta import get_delta
from src.stage1.experimental.playwright_blocking import DEFAULT_BLOCKED_TYPES
from src.stage1.experimental.playwright_blocking import get_policy as get_blocking_policy
from src.stage1.experimental.js_screenshots import capture_page_screenshot
from src.lakehouse import SeedManager

logger = logging.getLogger(__name__)

# #460: preset + operator page cap, resolved once at import (env > config.yml > preset).
JS_BUDGET = resolve_js_budget(get_config())


class JavaScriptSpider(ExperimentalSpiderMixin, scrapy.Spider):

    name = "javascript"

    custom_settings = {
        **get_spider_settings("deep_dive"),
        "DOWNLOAD_HANDLERS": {
            "http": "scrapy_playwright.handler.ScrapyPlaywrightDownloadHandler",
            "https": "scrapy_playwright.handler.ScrapyPlaywrightDownloadHandler",
        },
        "PLAYWRIGHT_BROWSER_TYPE": "chromium",
        # Chromium is not in the core image. Dockerfile target `playwright`
        # and the manual ci:playwright workflow install it (#644).
        # #390: configurable blocking, applied from the first subresource (not only after load).
        "PLAYWRIGHT_ABORT_REQUEST": "src.stage1.experimental.playwright_blocking.should_abort_request",
        "PLAYWRIGHT_LAUNCH_OPTIONS": {
            "headless": True,
            "timeout": 30000,
        },
        # #452: hard caps enforced by scrapy-playwright (semaphores). When
        # saturated, new renders wait instead of spawning more Chromium state.
        "PLAYWRIGHT_MAX_CONTEXTS": JS_BUDGET.max_contexts,
        "PLAYWRIGHT_MAX_PAGES_PER_CONTEXT": JS_BUDGET.max_pages_per_context,
        "PLAYWRIGHT_DEFAULT_NAVIGATION_TIMEOUT": 30000,
        "CONCURRENT_REQUESTS": JS_BUDGET.concurrent_requests,
        "CONCURRENT_REQUESTS_PER_DOMAIN": JS_BUDGET.concurrent_requests_per_domain,
        "DOWNLOAD_TIMEOUT": 60,
        "MEMUSAGE_LIMIT_MB": 12288,
        "MEMUSAGE_WARNING_MB": 10240,
        "AUTOTHROTTLE_ENABLED": True,
        "AUTOTHROTTLE_START_DELAY": 0.5,
        "AUTOTHROTTLE_TARGET_CONCURRENCY": 15.0,
    }

    # Default only; the live list is stage1.js_blocked_resource_types (+ per-domain overrides, #390).
    BLOCKED_RESOURCE_TYPES = list(DEFAULT_BLOCKED_TYPES)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

        self.config = get_config()
        self.delta = get_delta()

        self.seed_manager = SeedManager(self.delta)

        from src.utils.redis import get_redis

        redis_client = get_redis().client

        self.priority_queue = JSPriorityQueue(redis_client, queue_key="js_spider:priority_queue")

        self.start_urls = self._load_js_queue()

        self.rendered_count = 0
        self.page_ledger = PageLedger()
        self.completed_urls = []
        self.failed_urls: dict[str, str] = {}
        self.priority_stats = {
            "critical": 0,
            "high": 0,
            "medium": 0,
            "low": 0,
        }

        queue_stats = self.priority_queue.get_stats()
        logger.info(
            f"[JS_SPIDER] Initialized | "
            f"Delta queue: {len(self.start_urls)} | "
            f"Priority queue: {queue_stats.get('total_size', 0)} | "
            f"Total pages to render: {len(self.start_urls) + queue_stats.get('total_size', 0)}"
        )

        estimate_per_page = float(self.config.get("stage1.js_estimated_mb_per_page", DEFAULT_MB_PER_PAGE))
        warn_mb = float(self.config.get("stage1.js_memory_warning_mb", DEFAULT_MEMORY_WARNING_MB))
        warning = memory_warning(JS_BUDGET.max_pages, estimate_per_page, warn_mb)
        if warning:
            logger.warning(f"[JS_SPIDER] {warning} Lower stage1.js_max_concurrent_pages or use preset low_memory.")

    def _load_js_queue(self) -> list[str]:
        try:
            all_queue_data = self.delta.read("js_spider_queue")

            pending_items = [r for r in all_queue_data if r.get("status") == "pending"]

            urls = [item["url"] for item in pending_items]
            logger.info(f"[JAVASCRIPT] Loaded {len(urls)} pending JS pages from js_spider_queue")
            return urls

        except Exception as e:
            logger.warning(f"[JAVASCRIPT] Could not load JS queue: {e}")
            return []

    async def start(self):
        # Scrapy 2.13+ reads start(), not start_requests(); the default start() only
        # reads start_urls, so without this the spider would crawl nothing (#1698 bump).
        for request in self.start_requests():
            yield request

    def start_requests(self) -> Iterator[scrapy.Request]:
        logger.info("[JS_SPIDER] Processing priority queue...")

        batch_size = 50
        while True:
            url_batch = self.priority_queue.dequeue(count=batch_size)
            if not url_batch:
                break

            for url_data in url_batch:
                url = url_data["url"]
                metadata = url_data.get("metadata", {})
                priority = metadata.get("priority", 0)

                if priority >= 100:
                    self.priority_stats["critical"] += 1
                elif priority >= 50:
                    self.priority_stats["high"] += 1
                elif priority >= 25:
                    self.priority_stats["medium"] += 1
                else:
                    self.priority_stats["low"] += 1

                yield scrapy.Request(
                    url,
                    callback=self.parse,
                    errback=self.handle_error,
                    meta={
                        "playwright": True,
                        "playwright_include_page": True,
                        "playwright_page_methods": [
                            ("wait_for_load_state", "networkidle"),
                        ],
                        "priority": priority,
                        "metadata": metadata,
                    },
                    priority=priority,
                )

        logger.info(
            f"[JS_SPIDER] Priority queue processed | "
            f"Critical: {self.priority_stats['critical']} | "
            f"High: {self.priority_stats['high']} | "
            f"Medium: {self.priority_stats['medium']} | "
            f"Low: {self.priority_stats['low']}"
        )

        logger.info("[JS_SPIDER] Processing Delta Lake queue...")
        for url in self.start_urls:
            yield scrapy.Request(
                url,
                callback=self.parse,
                errback=self.handle_error,
                meta={
                    "playwright": True,
                    "playwright_include_page": True,
                    "playwright_page_methods": [
                        ("wait_for_load_state", "networkidle"),
                    ],
                },
            )

    def _ledger(self) -> PageLedger:
        if getattr(self, "page_ledger", None) is None:
            self.page_ledger = PageLedger()
        return self.page_ledger

    async def parse(self, response: Response) -> AsyncGenerator[dict[str, Any], None]:
        url = response.url

        page = response.meta.get("playwright_page")
        ledger = self._ledger()
        ledger.acquired(page)
        intercepted_urls: list[str] = []

        # #452: all page work happens inside try/finally and the page is closed
        # *before* the first yield, so neither an exception mid-render nor an
        # abandoned generator can leak it.
        try:
            if page:
                # Listen before scrolling so XHRs triggered by scrolling are captured.
                page.on("response", lambda resp: self._handle_response(resp, intercepted_urls))

                await self._setup_resource_blocking(page)

                await self._simulate_scrolling(page)

            discovered_urls = self._extract_urls_from_rendered_html(response)

            if page and intercepted_urls:
                discovered_urls.extend(intercepted_urls)
        finally:
            # #630: shoot the rendered page before release. Nested so a capture
            # error cannot skip the close or leak the page.
            try:
                await self._capture_screenshot(page, url)
            finally:
                await ledger.release(page, "parse")

        discovered_urls = list(set(discovered_urls))

        logger.info(f"[JAVASCRIPT] Rendered {url[:80]} -> {len(discovered_urls)} URLs")

        if discovered_urls:
            self._add_urls_to_seeds(discovered_urls, url)

        for discovered_url in discovered_urls:
            discovered_hash = self._hash_url(discovered_url)

            yield {
                "url": discovered_url,
                "url_hash": discovered_hash,
                "depth": response.meta.get("depth", 0) + 1,
                "status_code": 200,
                "content_type": "text/html",
                "content_size": len(response.body),
                "discovered_at": datetime.now().isoformat(),
                "discovery_type": "js_rendered",
                "resource_type": "page",
                "parent_url": url,
                "discovered_via_js": True,
            }

        self.rendered_count += 1
        self.completed_urls.append(url)

    async def _setup_resource_blocking(self, page):
        policy = get_blocking_policy()

        async def handle_route(route):
            if policy.should_block(route.request.resource_type, page.url):
                await route.abort()
            else:
                # fallback, not continue_: let scrapy-playwright's own route handler run too.
                await route.fallback()

        await page.route("**/*", handle_route)

    async def _simulate_scrolling(self, page):
        try:
            previous_height = await page.evaluate("document.body.scrollHeight")

            max_scrolls = 5
            scroll_count = 0

            while scroll_count < max_scrolls:
                await page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
                await page.wait_for_timeout(500)

                new_height = await page.evaluate("document.body.scrollHeight")
                if new_height == previous_height:
                    break

                previous_height = new_height
                scroll_count += 1

            logger.debug(f"[JAVASCRIPT] Scrolling complete after {scroll_count} scrolls")

        except Exception as e:
            logger.debug(f"[JAVASCRIPT] Scrolling failed: {e}")

    def _handle_response(self, response, intercepted_urls: list):
        try:
            content_type = response.headers.get("content-type", "")
            if "application/json" in content_type:
                intercepted_urls.append(response.url)
                logger.debug(f"[JAVASCRIPT] Captured API URL: {response.url[:80]}")
        except Exception as e:
            logger.debug(f"[JAVASCRIPT] Response handler error: {e}")

    def _extract_urls_from_rendered_html(self, response: Response) -> list[str]:
        urls = []

        for link in response.css("a::attr(href), link::attr(href)").getall():
            absolute_url = urljoin(response.url, link)
            if absolute_url.startswith("http"):
                urls.append(absolute_url)

        for script in response.css("script::attr(src)").getall():
            absolute_url = urljoin(response.url, script)
            if absolute_url.startswith("http"):
                urls.append(absolute_url)

        for img in response.css("img::attr(src)").getall():
            absolute_url = urljoin(response.url, img)
            if absolute_url.startswith("http"):
                urls.append(absolute_url)

        # Was `BaseSpider.normalize_url(url)`: an unbound method call on a
        # class this spider does not inherit from (TypeError: missing `url`).
        return [self._normalize_url(url) for url in urls]

    def _normalize_url(self, url: str) -> str:
        processor = getattr(self, "_url_processor", None)
        if processor is None:
            processor = URLProcessor(
                base_url="",
                allowed_domains=list(getattr(self, "allowed_domains", None) or []),
                use_historical_data=False,
            )
            self._url_processor = processor
        return processor.normalize_url(url) or url

    def _hash_url(self, url: str) -> str:
        # Same canonical sha256[:16] as scout/Stage 2 (#728); was a full raw-URL digest.
        return url_hash(url)

    def _add_urls_to_seeds(self, urls: list[str], source_url: str) -> None:
        if not urls:
            return

        try:
            result = self.seed_manager.add_urls_to_seeds(
                urls=urls,
                source_url=source_url,
                source_spider=self.name,
                # Hop contract (#645): JS-only links continue to Stage 2.
                enqueue_stage2=True,
            )

            logger.info(
                f"[JS_SPIDER] SeedManager results: seeds={result['seed_inserted']}, domain={result.get('domain_inserted', result.get('uconn_inserted', 0))}"
            )

        except Exception as e:
            logger.error(f"[JS_SPIDER] Failed to add URLs via SeedManager: {e}", exc_info=True)

    async def _capture_screenshot(self, page: Any, url: str) -> None:
        """#630: optional PNG. Never raises; callers still release the page."""
        try:
            await capture_page_screenshot(page, url)
        except Exception as exc:
            logger.warning("[JAVASCRIPT] screenshot capture failed: %s", exc)

    async def handle_error(self, failure):
        logger.error(f"[JAVASCRIPT] Rendering failed: {failure.getErrorMessage()} for {failure.request.url[:80]}")
        # #645: a failed render must leave "pending", or the queue only ever grows.
        self._failed_urls()[failure.request.url] = str(failure.getErrorMessage())[:500]
        # #630: the errback page is often still open (navigation timeout, empty
        # document). Shoot it when we can, then always release (#452).
        try:
            meta = getattr(failure.request, "meta", None) or {}
            await self._capture_screenshot(meta.get("playwright_page"), failure.request.url)
        finally:
            await self._ledger().release_from_failure(failure)

    def _failed_urls(self) -> dict[str, str]:
        if not hasattr(self, "failed_urls"):  # spiders built without __init__ (tests)
            self.failed_urls = {}
        return self.failed_urls

    def closed(self, reason):
        logger.info(f"[JAVASCRIPT] Spider closing: {reason}")
        logger.info(f"[JAVASCRIPT] Rendered {self.rendered_count} pages successfully")
        leaked = self._ledger().open_count
        if leaked:
            logger.warning(f"[JAVASCRIPT] {leaked} Playwright pages still open at close (leak)")

        failed_urls = self._failed_urls()
        if self.completed_urls or failed_urls:
            try:
                all_queue_data = self.delta.read("js_spider_queue")

                completed_set = set(self.completed_urls)
                now = datetime.now().isoformat()

                for record in all_queue_data:
                    url = record.get("url")
                    if url in completed_set:
                        record["status"] = "completed"
                        record["completed_at"] = now
                    elif url in failed_urls and record.get("status") in (None, "pending"):
                        record["status"] = "failed"
                        record["failed_at"] = now
                        record["error"] = failed_urls[url]

                self.delta.write(
                    "js_spider_queue",
                    all_queue_data,
                    mode="overwrite",
                    async_write=False,
                )
                logger.info(
                    f"[JAVASCRIPT] Marked {len(self.completed_urls)} completed, "
                    f"{len(failed_urls)} failed in queue"
                )

            except Exception as e:
                logger.error(f"[JAVASCRIPT] Failed to update queue status: {e}")
