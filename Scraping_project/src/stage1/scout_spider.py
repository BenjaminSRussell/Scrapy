"""Scout spider focused on fast URL discovery."""

import logging
import time
from collections.abc import Iterable, Iterator
from datetime import datetime
from typing import Any
from urllib.parse import urlparse

import scrapy
from scrapy.http import HtmlResponse, Response
from twisted.internet import task, threads
from twisted.internet.defer import Deferred

from src.stage1.content_policy import classify_response, count_skipped
from src.stage1.middlewares.spider_config import get_spider_settings
from src.utils.delta import get_delta
from src.stage1.processors.url_extractor import URLExtractor
from src.stage1.processors.url_processor import should_follow_url
from src.core.url_record_envelope import URL_RECORD_ENVELOPE_VERSION
from src.lakehouse import SeedManager
from src.otel_tracing import ensure_crawl_job_id
from src.stage1.base_spider import BaseSpider
from src.stage1.sitemap_parser import discover_sitemaps_handoff_sync
from src.stage1.discovery_dedup import DiscoveryDedup, get_discovery_dedup_from_config
from src.stage1.discovery_errors import stage1_retry_plan
from src.stage1.discovery_handoff import (
    DiscoveryEmptyNeedsAck,
    DiscoveryHandoff,
    DiscoveryHandoffError,
    DiscoveryStatus,
    ingest_handoff_via_seed_manager,
    write_handoff_json,
    load_discovered_crawl_delays,
    merge_crawl_delay_maps,
)
from src.stage1.feed_parser import profile_feed_urls
from src.stage1.js_queue import js_spider_enabled
from src.stage1.section_noise import SectionNoiseTracker, section_of
from src.stage1.url_policy import UrlPolicy

try:
    from src.scrapy_prometheus import URLS_SKIPPED
    from src.utils.metric_labels import labels_for
except Exception:  # prometheus_client missing
    URLS_SKIPPED = None
    labels_for = None

try:  # batched seed MERGEs off the reactor thread (#1644)
    from prometheus_client import Counter as _ScoutCounter
    from prometheus_client import Histogram as _ScoutHistogram

    SCOUT_SEED_MERGE_SECONDS: Any = _ScoutHistogram(
        "scout_seed_merge_seconds",
        "Wall time of one batched scout seed MERGE (seed_urls and domain table), run off the reactor thread.",
    )
    SCOUT_SEED_MERGE_ROWS: Any = _ScoutCounter(
        "scout_seed_merge_rows_total",
        "Seed rows handed to a batched scout seed MERGE.",
    )
except Exception:  # prometheus_client missing or metric already registered
    SCOUT_SEED_MERGE_SECONDS = SCOUT_SEED_MERGE_ROWS = None

def _stage1_flag(config, key: str, default: bool) -> bool:
    """Read a boolean ``stage1.<key>`` (falling back to ``stages.stage1.<key>``) (#27)."""
    for prefix in ("stage1", "stages.stage1"):
        value = config.get(f"{prefix}.{key}")
        if value is None:
            continue
        if isinstance(value, str):
            return value.strip().lower() in ("1", "true", "yes", "on")
        return bool(value)
    return default


def get_delta_manager(*args, **kwargs):
    return get_delta()

_core_get_delta_manager = get_delta_manager

logger = logging.getLogger(__name__)


class ScoutSpider(BaseSpider):

    name = "scout"

    custom_settings = get_spider_settings("scout")

    # Seed rows are merged in batches: one MERGE per this many rows or seconds,
    # never per page (#1644).
    seed_batch_max_rows = 500
    seed_batch_max_age = 30.0

    # NOTE: Static asset filtering is now handled by src.common.url_processor.should_follow_url()

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

        self.scout_stats = {
            "html_queued_js": 0,
            "pages_queued_stage2": 0,
            "static_discarded": 0,
            "urls_added_to_seeds": 0,
            "discovery_dedup_skipped": 0,
            "discovery_empty_acks": 0,
            "discovery_failures": 0,
            "url_policy_dropped": 0,
        }

        self._discovery_response: Response | None = None
        self._url_extractor: URLExtractor | None = None
        self._last_discovery_handoff = None
        # #939: host → robots Crawl-Delay seconds inherited from discovery.
        # Empty means every host stays on the configured download delay.
        self.host_crawl_delays: dict[str, float] = {}

        from src.core.config import get_config

        config = get_config()

        # config.yml keeps these under ``stage1:``; ``stages.stage1.*`` (what
        # this used to read, and which config.yml never had) is still honoured.
        self.expand_seeds = _stage1_flag(config, "expand_seeds", True)
        self.parse_sitemaps = _stage1_flag(config, "parse_sitemaps", True)
        self.aggressive_collection = _stage1_flag(config, "aggressive_collection", True)
        self.job_id = kwargs.get("job_id") or config.get("stage1.discovery.job_id") or "default"
        self.ack_empty_discovery = bool(
            kwargs.get("ack_empty_discovery")
            or config.get("stage1.discovery.ack_empty", False)
            or config.get("stages.stage1.discovery.ack_empty", False)
        )
        # #914: optional discovery_handoff.json sidecar, written after each sitemap walk.
        self.discovery_handoff_path = (
            config.get("stage1.discovery.handoff_path")
            or config.get("stages.stage1.discovery.handoff_path")
            or None
        )
        # #645: with the JS path off nothing drains js_spider_queue, so don't fill it.
        self.enable_js_spider = js_spider_enabled(config)

        self.seed_manager = SeedManager(self.delta)
        self._seed_pending: list[tuple[str, str]] = []
        self._seed_pending_since: float | None = None
        self._seed_flush_in_flight: Deferred | None = None
        self._seed_timer: task.LoopingCall | None = None
        self.discovery_dedup = self._init_discovery_dedup(config)
        self._adopt_crawl_delays(
            load_discovered_crawl_delays(
                handoff_path=config.get("stage1.discovery.handoff_path")
                or config.get("stages.stage1.discovery.handoff_path"),
                jsonl_path=config.get("stage1.discovery.jsonl_path")
                or config.get("stages.stage1.discovery.jsonl_path"),
            )
        )

        logger.info(f"[SCOUT] Initialized with allowed_domains={self.allowed_domains}")
        logger.info(f"[SCOUT] Seed expansion enabled: {self.expand_seeds}")
        logger.info(f"[SCOUT] Sitemap parsing enabled: {self.parse_sitemaps}")
        logger.info(f"[SCOUT] Aggressive collection mode: {self.aggressive_collection}")
        logger.info(
            f"[SCOUT] Discovery dedup mode={self.discovery_dedup.mode.value} job_id={self.job_id}"
        )

        if self.parse_sitemaps and hasattr(self, "start_urls") and self.start_urls:
            self._discover_and_add_sitemap_urls()

        # Profile feeds (#643). [] does not fetch. Item links join seeds and stage2_queue.
        self.feed_urls = profile_feed_urls(config)
        logger.info(f"[SCOUT] RSS/Atom feeds configured: {len(self.feed_urls)}")
        if self.feed_urls:
            self._discover_and_add_feed_urls()

    def _init_discovery_dedup(self, config) -> DiscoveryDedup:
        # BaseSpider already resolved REDIS_HOST/PORT/PASSWORD/DB. Reuse that
        # client so claims stay on the injected store (tests) and do not open
        # a second connection or read REDIS_URL. A failing SET falls back to
        # process-local claims inside DiscoveryDedup.
        return get_discovery_dedup_from_config(
            config,
            redis_client=getattr(self, "redis_client", None),
            job_id=self.job_id,
        )

    def _url_policy(self) -> UrlPolicy:
        # Reuse the spider's Redis client (REDIS_HOST/PORT/PASSWORD/DB). Do not
        # open a second connection and do not read REDIS_URL.
        policy: UrlPolicy | None = getattr(self, "_url_policy_obj", None)
        if policy is None:
            policy = UrlPolicy.from_config(client=getattr(self, "redis_client", None))
            self._url_policy_obj = policy
        return policy

    def _dropped_by_url_policy(self, url: str) -> bool:
        """True when the URL must not be requested or enqueued (#633).

        A policy bug or a Redis blip fails open after YAML rules have been
        applied inside ``UrlPolicy.decision`` (the last overlay is kept).
        """
        try:
            decision = self._url_policy().decision(url)
        except Exception as e:
            logger.warning(f"[SCOUT] URL policy check failed open for {url[:120]}: {e}")
            return False
        if decision.allowed:
            return False
        self.scout_stats["url_policy_dropped"] = self.scout_stats.get("url_policy_dropped", 0) + 1
        self._track_skip(url, "url_policy")
        logger.info(f"[SCOUT] URL policy drop ({decision.reason}): {url[:120]}")
        return True

    async def start(self):
        # Drop blocked seeds before Scrapy schedules the request.
        async for request in super().start():
            if self._dropped_by_url_policy(request.url):
                continue
            yield request

    def parse(self, response: Response) -> Iterator:
        decision = classify_response(response)  # #662: no binary into HTML parsing
        if not decision.parse_html and decision.reason == "empty_body":
            # Empty bodies keep the #199 accounting (skip_counters + urls_skipped_total).
            self._skip_response(response, "empty_body")
            return
        if not decision.parse_html:
            count_skipped("scout", decision.reason)
            logger.debug(f"[SCOUT] Not parsing ({decision.reason}) {response.url[:80]}")
            return

        empty_reason = self._empty_body_reason(response)
        if empty_reason:
            # Zero-byte bodies and blank shells (no text, no links/assets) carry
            # no URLs worth queueing; don't let them feed Stage 2 (#199).
            self._skip_response(response, empty_reason)
            return

        discovered_urls = self._extract_urls(response)

        url_hash = self._hash_url(response.url)
        depth = response.meta.get("depth", 0)
        self._record_discovery(
            response=response,
            url_hash=url_hash,
            depth=depth,
            content_size=len(response.body),
            url_count=len(discovered_urls),
            is_heavy=len(response.body) > 100000,
            requires_js=False,
        )

        if not discovered_urls:
            return

        new_urls, _ = self._deduplicate_urls(discovered_urls)

        # One Stage2 row per URL. Another engine's claim drops the URL.
        # A repeat scout claim does not: #191 dedup and noisy-section scoring
        # still see every URL this spider was handed.
        _claimed, claim_results = self.discovery_dedup.claim_urls(
            new_urls,
            discovery_source="scout",
            site=urlparse(response.url).netloc,
        )
        claimed_urls = {result.url for result in claim_results if result.claimed}
        owned_elsewhere = {
            result.url
            for result in claim_results
            if not result.claimed and result.prior_source not in (None, "scout")
        }
        skipped = len(claim_results) - len(claimed_urls)
        if skipped:
            self.scout_stats["discovery_dedup_skipped"] += skipped

        depth = response.meta.get("depth", 0)

        urls_to_add_to_seeds = []

        # Noisy-section adaptation (#26): judged on earlier pages of this section.
        noise = self._section_noise()
        section = section_of(response.url)
        noisy = noise.is_noisy(section)
        html_links = low_links = followed = 0

        for url in new_urls:
            if url in owned_elsewhere:
                continue
            # Block/allow before any request, Stage 2 row, JS row, or seed (#633).
            if self._dropped_by_url_policy(url):
                continue
            if self._is_external_url(url):
                yield self._create_offsite_item(response, url)

                if hasattr(self, "skip_counters"):
                    self.skip_counters["offsite"] = self.skip_counters.get("offsite", 0) + 1

                urls_to_add_to_seeds.append(url)

            elif not should_follow_url(url):
                self.scout_stats["static_discarded"] += 1

                skip_reason = self._categorize_skip_reason(url)
                self._track_skip(url, skip_reason)

                urls_to_add_to_seeds.append(url)

            else:
                content_hint = self._guess_content_type(url)

                if content_hint == "html":
                    low_value = noise.enabled and noise.is_low_value(url)
                    html_links += 1
                    low_links += low_value
                    if not noise.should_follow(section, url, followed, low_value):
                        continue
                    followed += 1

                    if self.enable_js_spider:
                        yield self._queue_for_javascript_spider(url, response.url)
                        self.scout_stats["html_queued_js"] += 1
                    if url in claimed_urls:
                        yield self._queue_for_stage2(url, response.url, content_hint)
                        self.scout_stats["pages_queued_stage2"] += 1

                    yield scrapy.Request(
                        url,
                        callback=self.parse,
                        errback=self.handle_error,
                        meta={"depth": depth + 1, "discovery_source": "scout"},
                        priority=-1 if noisy else 0,
                        dont_filter=False,
                    )

                    urls_to_add_to_seeds.append(url)

                else:
                    if url in claimed_urls:
                        yield self._queue_for_stage2(url, response.url, content_hint)
                        self.scout_stats["pages_queued_stage2"] += 1

                    urls_to_add_to_seeds.append(url)

        noise.record_page(section, html_links, low_links)

        if urls_to_add_to_seeds and self.expand_seeds:
            self._queue_seed_urls(urls_to_add_to_seeds, response.url)
            self.scout_stats["urls_added_to_seeds"] += len(urls_to_add_to_seeds)

        total_discovered = sum(self.scout_stats.values())
        if total_discovered % 100 == 0:
            self._log_scout_stats()

    def _section_noise(self) -> SectionNoiseTracker:
        tracker: SectionNoiseTracker | None = getattr(self, "_noise_tracker", None)
        if tracker is None:
            from src.core.config import get_config

            try:
                tracker = SectionNoiseTracker.from_config(get_config())
            except Exception as e:
                logger.warning(f"[SCOUT] noisy_sections config unreadable, using defaults: {e}")
                tracker = SectionNoiseTracker()
            self._noise_tracker = tracker
        return tracker

    @staticmethod
    def _empty_body_reason(response: Response) -> str | None:
        """``"empty_body"`` for a zero-byte/whitespace body or an HTML shell with
        no visible text and no ``href``/``src`` references; otherwise None (#199).

        JS app shells (``<div id=app></div><script src=app.js>``) are not empty:
        the ``src`` keeps them on the JS-detection path.
        """
        if not response.body or not response.body.strip():
            return "empty_body"
        if not isinstance(response, HtmlResponse):
            # Only HTML has a meaningful "blank shell"; a non-empty text/XML/JSON
            # body may carry bare URLs and is left to the extractors.
            return None
        try:
            has_text = bool(response.xpath("//body//text()[normalize-space()]").get())
            has_refs = bool(response.css("[href], [src]").get())
        except (ValueError, AttributeError):  # undecodable/non-text body
            return None
        if not has_text and not has_refs:
            return "empty_body"
        return None

    def _skip_response(self, response: Response, reason: str) -> None:
        self._track_skip(response.url, reason)
        if URLS_SKIPPED is not None and labels_for is not None:
            labels_for(URLS_SKIPPED, spider=self.name, skip_reason=reason).inc()
        logger.info(f"[SCOUT] Skipping {reason} response ({len(response.body)} bytes): {response.url[:80]}")

    def _initialize_discovery(self, response: Response) -> None:

        self._discovery_response = response
        self._url_extractor = URLExtractor(base_url=response.url, allowed_domains=list(self.allowed_domains))

    def discover_all_urls(self) -> Iterable[str]:

        if self._discovery_response is None or self._url_extractor is None:
            raise RuntimeError("Call _initialize_discovery before discovering URLs")

        discovered = set(self._url_extractor.discover_all_urls(self._discovery_response))
        discovered.update(self._extract_sitemap_urls())
        return sorted(discovered)

    def _extract_sitemap_urls(self) -> set[str]:

        if self._discovery_response is None:
            return set()

        parsed = urlparse(self._discovery_response.url)
        base = f"{parsed.scheme}://{parsed.netloc}"
        return {
            f"{base}/sitemap.xml",
            f"{base}/sitemap_index.xml",
            f"{base}/sitemap-index.xml",
        }

    def _detect_js_requirement(self, response: Response) -> bool:  # type: ignore[override]

        requires_js, _ = super()._detect_js_requirement(response)
        return requires_js

    def _guess_content_type(self, url: str) -> str:
        url_lower = url.lower()

        if ".pdf" in url_lower:
            return "pdf"
        elif any(ext in url_lower for ext in [".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx"]):
            return "doc"
        elif any(ext in url_lower for ext in [".mp4", ".avi", ".mov", ".mp3", ".wav"]):
            return "media"
        else:
            return "html"

    def _queue_for_javascript_spider(self, url: str, parent_url: str) -> dict:
        return {
            "url": url,
            "parent_url": parent_url,
            "priority": 1,
            "status": "pending",
            "queued_at": datetime.now().isoformat(),
            "queued_by": "scout",
            "discovery_source": "scout",
            "target_spider": "javascript",
        }

    def _queue_for_stage2(self, url: str, parent_url: str, content_hint: str) -> dict:
        return {
            "envelope_version": URL_RECORD_ENVELOPE_VERSION,
            "crawl_job_id": ensure_crawl_job_id(),
            "url": url,
            "parent_url": parent_url,
            "content_hint": content_hint,
            "priority": 2 if content_hint == "html" else 1,
            "status": "pending",
            "queued_at": datetime.now().isoformat(),
            "queued_by": "scout",
            "discovery_source": "scout",
            "target_stage": "stage2",
        }

    def _discover_and_add_sitemap_urls(self) -> None:
        if not self.start_urls:
            return

        base_url = self.start_urls[0]
        site = urlparse(base_url).netloc
        source = "sitemap_parser"

        if not self.discovery_dedup.acquire_mutex(site, source):
            logger.info(
                f"[SCOUT] Discovery mutex held for {site}; skipping Python sitemap pass "
                f"(another engine owns this job/site)"
            )
            return

        try:
            logger.info(f"[SCOUT] Discovering sitemap URLs from {base_url}")

            handoff = discover_sitemaps_handoff_sync(
                base_url,
                timeout=30,
                discovery_source=source,
                job_id=self.job_id,
            )
            self._last_discovery_handoff = handoff
            self._write_discovery_sidecar(handoff)
            self._adopt_crawl_delays(getattr(handoff, "crawl_delay_seconds", None))

            if handoff.status == DiscoveryStatus.FAILED:
                self.scout_stats["discovery_failures"] += 1
                plan = stage1_retry_plan(handoff.error_code, load=False)
                logger.error(
                    f"[SCOUT] Sitemap discovery FAILED (abort Stage2 ingest): {handoff.error} "
                    f"code={plan['code']} retry_action={plan['action']}"
                )
                return

            if handoff.status == DiscoveryStatus.EMPTY:
                if self.ack_empty_discovery:
                    self.scout_stats["discovery_empty_acks"] += 1
                    logger.info(
                        f"[SCOUT] Empty sitemap handoff for {base_url} — acked; skipping Stage2 seed"
                    )
                else:
                    logger.warning(
                        f"[SCOUT] Empty sitemap handoff for {base_url} — needs ack/skip Stage2 "
                        f"(set stage1.discovery.ack_empty=true to acknowledge)"
                    )
                return

            coverage = "n/a" if handoff.coverage_pct is None else f"{handoff.coverage_pct}%"
            logger.info(
                f"[SCOUT] Sitemap handoff success: {len(handoff.discovered)} URLs "
                f"checksum={handoff.checksum} coverage={coverage}"
            )
            if handoff.failed_sitemaps:
                logger.warning(
                    f"[SCOUT] Partial sitemap coverage for {base_url}: {len(handoff.failed_sitemaps)} child "
                    f"sitemap(s) not read; ingesting the {len(handoff.discovered)} parsed URLs anyway"
                )
            self._ingest_discovery_handoff(handoff, source_url=f"{base_url}/sitemap.xml")

        except Exception as e:
            self.scout_stats["discovery_failures"] += 1
            logger.warning(f"[SCOUT] Sitemap discovery failed: {e}")
        finally:
            self.discovery_dedup.release_mutex(site, source)

    def _discover_and_add_feed_urls(self) -> None:
        from src.stage1.feed_parser import fetch_feed, parse_feed

        for feed_url in list(getattr(self, "feed_urls", None) or []):
            try:
                body = fetch_feed(feed_url)
                parsed = parse_feed(body, feed_url=feed_url)
            except Exception as exc:
                self.scout_stats["discovery_failures"] += 1
                logger.warning(f"[SCOUT] Feed fetch/parse failed for {feed_url}: {exc}")
                continue
            if parsed.error or parsed.kind in {"error", "unknown"}:
                self.scout_stats["discovery_failures"] += 1
                logger.warning(
                    f"[SCOUT] Feed {feed_url} not ingested ({parsed.kind}): {parsed.error or 'unreadable'}"
                )
                continue
            if not parsed.urls:
                logger.info(f"[SCOUT] Feed {feed_url} has no item links")
                continue
            handoff = DiscoveryHandoff.success(
                parsed.urls,
                discovery_source="feed_parser",
                job_id=getattr(self, "job_id", None),
                site=urlparse(feed_url).netloc or None,
            )
            self._last_discovery_handoff = handoff
            logger.info(f"[SCOUT] Feed {feed_url}: {len(parsed.urls)} item links")
            self._ingest_discovery_handoff(handoff, source_url=feed_url, enqueue_stage2=True)

    def _write_discovery_sidecar(self, handoff) -> None:
        """Write the handoff to ``stage1.discovery.handoff_path`` when that key is set (#914).

        The sidecar keeps ``failed_sitemaps`` and ``coverage_pct`` after the run.
        Scout runs in-process under CrawlerProcess and returns nothing to the
        orchestrator, so the file and the log are the only places this shows up.
        """
        if not self.discovery_handoff_path:
            return
        try:
            write_handoff_json(self.discovery_handoff_path, handoff)
        except OSError as e:
            logger.warning(f"[SCOUT] Could not write discovery handoff {self.discovery_handoff_path}: {e}")
    def _adopt_crawl_delays(self, delays) -> None:
        """Keep the stricter discovered Crawl-Delay per host (#939)."""
        if not delays:
            return
        merged = merge_crawl_delay_maps(self.host_crawl_delays, delays)
        if merged == self.host_crawl_delays:
            return
        self.host_crawl_delays = merged
        logger.info(
            f"[SCOUT] Inherited Crawl-Delay for {len(self.host_crawl_delays)} host(s) from discovery"
        )

    def _ingest_discovery_handoff(self, handoff, source_url: str, *, enqueue_stage2: bool = False) -> None:
        kept = [url for url in list(handoff.discovered) if not self._dropped_by_url_policy(url)]
        if not kept:
            logger.info("[SCOUT] URL policy dropped every sitemap URL; nothing ingested")
            return
        if len(kept) != len(handoff.discovered):
            handoff = type(handoff).success(
                kept,
                discovery_source=str(handoff.discovery_source),
                job_id=handoff.job_id,
                site=handoff.site,
            )
        try:
            result = ingest_handoff_via_seed_manager(
                self.seed_manager,
                handoff,
                source_url=source_url,
                dedup=self.discovery_dedup,
                ack_empty=self.ack_empty_discovery,
                enqueue_stage2=enqueue_stage2,
            )
            self.scout_stats["urls_added_to_seeds"] += result.get("seed_inserted", 0)
            self.scout_stats["discovery_dedup_skipped"] += result.get("skipped_dedup", 0)
            logger.info(
                f"[SCOUT] Discovery ingest: status={result.get('status')} "
                f"seeds={result.get('seed_inserted')} claimed={result.get('claimed')} "
                f"dedup_skipped={result.get('skipped_dedup')} "
                f"source={result.get('discovery_source')}"
            )
        except DiscoveryHandoffError as e:
            self.scout_stats["discovery_failures"] += 1
            logger.error(f"[SCOUT] Discovery handoff abort: {e}")
        except DiscoveryEmptyNeedsAck as e:
            logger.warning(f"[SCOUT] {e}")

    def _queue_seed_urls(self, urls: list[str], source_url: str) -> None:
        """Buffer seed rows for the next batched MERGE. No I/O, so parse() never blocks (#1644)."""
        if not urls:
            return
        if not self._seed_pending:
            self._seed_pending_since = time.monotonic()
            self._start_seed_timer()
        self._seed_pending.extend((url, source_url) for url in urls)
        self._flush_seeds_if_due()

    def _seed_batch_due(self) -> bool:
        if not self._seed_pending:
            return False
        if len(self._seed_pending) >= self.seed_batch_max_rows:
            return True
        return time.monotonic() - self._seed_pending_since >= self.seed_batch_max_age

    def _flush_seeds_if_due(self) -> None:
        # One MERGE in flight at a time; rows keep buffering behind it.
        if self._seed_flush_in_flight is None and self._seed_batch_due():
            self._flush_seeds()

    def _flush_seeds(self) -> None:
        batch, self._seed_pending = self._seed_pending, []
        self._seed_pending_since = None
        deferred = threads.deferToThread(self._merge_seed_batch, batch)
        self._seed_flush_in_flight = deferred
        deferred.addBoth(self._seed_flush_done)

    def _seed_flush_done(self, _result: Any) -> None:
        self._seed_flush_in_flight = None
        self._flush_seeds_if_due()

    def _merge_seed_batch(self, pairs: list[tuple[str, str]]) -> None:
        """Runs on a thread-pool thread: one seed MERGE for the whole batch (#1644)."""
        started = time.perf_counter()
        try:
            result = self.seed_manager.add_seed_pairs(pairs, source_spider=self.name, enqueue_stage2=False)

            logger.info(
                f"[SCOUT] SeedManager results: rows={len(pairs)}, seeds={result['seed_inserted']}, "
                f"domain={result.get('domain_inserted', result.get('uconn_inserted', 0))}"
            )

        except Exception as e:
            logger.error(f"[SCOUT] Failed to add URLs via SeedManager: {e}", exc_info=True)
        finally:
            if SCOUT_SEED_MERGE_SECONDS is not None:
                SCOUT_SEED_MERGE_SECONDS.observe(time.perf_counter() - started)
            if SCOUT_SEED_MERGE_ROWS is not None:
                SCOUT_SEED_MERGE_ROWS.inc(len(pairs))

    def _drain_seed_batches(self) -> Deferred | None:
        """Write everything still buffered; the returned Deferred fires once it has landed."""
        if self._seed_flush_in_flight is None and self._seed_pending:
            self._flush_seeds()
        in_flight = self._seed_flush_in_flight
        if in_flight is None:
            return None
        return in_flight.addCallback(lambda _: self._drain_seed_batches())

    def _start_seed_timer(self) -> None:
        # Age-based flush for idle crawls: parse() only runs when a page arrives.
        if self._seed_timer is not None:
            return
        self._seed_timer = task.LoopingCall(self._flush_seeds_if_due)
        self._seed_timer.start(max(0.05, self.seed_batch_max_age / 2), now=False)

    def _stop_seed_timer(self) -> None:
        loop, self._seed_timer = self._seed_timer, None
        if loop is not None and loop.running:
            loop.stop()

    def _log_scout_stats(self):
        logger.info(
            f"[SCOUT STATS] "
            f"HTML→JS: {self.scout_stats['html_queued_js']} | "
            f"Pages→Stage2: {self.scout_stats['pages_queued_stage2']} | "
            f"Static discarded: {self.scout_stats['static_discarded']} | "
            f"Seeds added: {self.scout_stats['urls_added_to_seeds']} | "
            f"Dedup skipped: {self.scout_stats['discovery_dedup_skipped']} | "
            f"Empty acks: {self.scout_stats['discovery_empty_acks']} | "
            f"Failures: {self.scout_stats['discovery_failures']}"
        )

    def closed(self, reason):
        self._log_scout_stats()
        logger.info(f"[SCOUT] Spider closing: {reason}")

        super().closed(reason)
        self._stop_seed_timer()
        # Scrapy waits on a Deferred returned from a spider_closed handler.
        return self._drain_seed_batches()
