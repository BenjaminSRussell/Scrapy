import asyncio
import logging
import os
import random
import time
from collections import Counter as TallyCounter
from contextlib import asynccontextmanager
from datetime import datetime
from typing import Any
from urllib.parse import urljoin

import aiohttp
import pyarrow as pa
from bs4 import BeautifulSoup
from deltalake import DeltaTable

from src.core.config import get_config, stage2_quality_thresholds, stage_worker_settings
from src.core.constants import TABLE_STAGE2_ERRORS
from src.core.url_record_envelope import UrlRecordEnvelopeError, validate_url_record_envelope
from src.stage1.middlewares.proxy_rotation_middleware import PROXY_FAILURE_STATUSES
from src.core.contracts import STAGE1_STAGE2, STAGE2_STAGE3, STAGE2_STAGE4, record_rejects, split_valid, stamp
from src.stage2 import rust_body_rules, rust_claim_rules, rust_jitter_rules, rust_queue_rules, rust_retry_rules, rust_split_rules
from src.utils.delta import get_delta
from src.utils.http_identity import EgressProxies, HttpPolicy, NoHealthyProxy
from src.utils.robots_gate import RobotsGate
from src.utils.ssrf import SSRFBlocked, count_blocked, safe_resolver, ssrf_block_reason, ssrf_error_from
from src.utils.soft_ban import DomainBackoff, SoftBanDetector, count_deferred, count_soft_ban, domain_of
from src.utils.postgres import get_postgres_manager
from src.utils.retry import CircuitBreaker
from src.utils.metrics_sink import record_error, record_performance
from src.otel_tracing import ensure_crawl_job_id, init_tracing, start_span

logger = logging.getLogger(__name__)

try:  # accepted vs quarantined Stage 2 rows (#331)
    from prometheus_client import Counter

    STAGE2_ROWS = Counter(
        "stage2_rows_total",
        "Stage 2 rows by outcome: accepted (stage2_page_analysis) or quarantined (stage2_errors).",
        ["outcome"],
    )
except Exception:  # prometheus_client missing or metric already registered
    STAGE2_ROWS = None

try:  # URLs refused by robots.txt Disallow (#1629); Stage 1 counts its own separately
    from prometheus_client import Counter as _RobotsCounter

    STAGE2_ROBOTS_DISALLOWED = _RobotsCounter(
        "stage2_robots_disallowed_total",
        "Stage 2 URLs ended as robots_disallowed because robots.txt disallows them.",
    )
except Exception:
    STAGE2_ROBOTS_DISALLOWED = None

try:  # exceptions escaping _analyze_url inside gather (#214)
    from prometheus_client import Counter as _Counter

    STAGE2_GATHER_EXCEPTIONS = _Counter(
        "stage2_gather_exceptions_total",
        "Exceptions raised out of Stage 2 URL analysis inside asyncio.gather.",
        ["exception"],
    )
except Exception:
    STAGE2_GATHER_EXCEPTIONS = None

try:  # queue status MERGE failures after retries (#168)
    from prometheus_client import Counter as _QCounter

    STAGE2_QUEUE_UPDATE_FAILURES = _QCounter(
        "stage2_queue_update_failures_total",
        "stage2_queue status MERGEs that failed after all retries (rows left pending).",
        ["status"],
    )
except Exception:
    STAGE2_QUEUE_UPDATE_FAILURES = None

try:  # empty vs unreadable queue, so idle is distinguishable from stuck (#220)
    from prometheus_client import Counter as _ECounter
    from prometheus_client import Gauge as _EGauge

    STAGE2_QUEUE_EMPTY: Any = _EGauge(
        "stage2_queue_empty",
        "1 when the last Stage 2 run found no pending stage2_queue rows, else 0.",
    )
    STAGE2_QUEUE_PENDING: Any = _EGauge(
        "stage2_queue_pending",
        "Pending stage2_queue rows seen at the start of the last Stage 2 run.",
    )
    STAGE2_QUEUE_READ_FAILURES: Any = _ECounter(
        "stage2_queue_read_failures_total",
        "Stage 2 runs that could not read stage2_queue at all (not the same as empty).",
    )
except Exception:
    STAGE2_QUEUE_EMPTY = STAGE2_QUEUE_PENDING = STAGE2_QUEUE_READ_FAILURES = None


def _record_queue_state(pending: int | None) -> None:
    """Export Stage 2 queue state (#220). ``None`` means the queue was unreadable."""
    if pending is None:
        if STAGE2_QUEUE_READ_FAILURES is not None:
            STAGE2_QUEUE_READ_FAILURES.inc()
        return
    if STAGE2_QUEUE_PENDING is not None:
        STAGE2_QUEUE_PENDING.set(pending)
    if STAGE2_QUEUE_EMPTY is not None:
        STAGE2_QUEUE_EMPTY.set(1 if pending == 0 else 0)

try:  # analysis upsert failures; their queue rows are left pending (#311)
    from prometheus_client import Counter as _ACounter

    STAGE2_ANALYSIS_WRITE_FAILURES = _ACounter(
        "stage2_analysis_write_failures_total",
        "stage2_page_analysis upserts that failed (queue rows left pending, not acked).",
    )
except Exception:
    STAGE2_ANALYSIS_WRITE_FAILURES = None

try:  # per-host concurrency cap (#195)
    from prometheus_client import Counter as _HCounter

    STAGE2_HOST_THROTTLED = _HCounter(
        "stage2_host_throttled_total",
        "Stage 2 fetches that waited for a per-host concurrency slot (#195).",
    )
except Exception:
    STAGE2_HOST_THROTTLED = None

DEFAULT_STAGE2_PER_HOST_CONCURRENCY = 4


def stage2_per_host_concurrency(max_concurrent: int, config: Any = None) -> int:
    """Per-host in-flight cap for Stage 2 (#195), clamped to [1, max_concurrent].

    Precedence: env ``STAGE2_PER_HOST_CONCURRENCY`` > config
    ``stage2.per_host_concurrency`` > ``stages.stage2.per_host_concurrency`` > 4.
    """
    candidates: list[Any] = [os.getenv("STAGE2_PER_HOST_CONCURRENCY")]
    try:
        cfg = config if config is not None else get_config()
        candidates += [cfg.get("stage2.per_host_concurrency"), cfg.get("stages.stage2.per_host_concurrency")]
    except Exception:
        pass
    value = DEFAULT_STAGE2_PER_HOST_CONCURRENCY
    for raw in candidates:
        if raw in (None, ""):
            continue
        try:
            parsed = int(raw)
        except (TypeError, ValueError):
            logger.warning(f"[STAGE2] Ignoring invalid per-host concurrency {raw!r}")
            continue
        if parsed >= 1:
            value = parsed
            break
    return max(1, min(value, max(1, int(max_concurrent))))


try:  # in-request HTTP retries and per-host circuit breaker (#158)
    from prometheus_client import Counter as _HCounter

    STAGE2_HTTP_FETCHES = _HCounter(
        "stage2_http_fetches_total",
        "Stage 2 URL fetches by outcome: first_try, recovered (succeeded after a retry), "
        "exhausted (transient failure on every attempt), deferred (backoff too long to sleep; queue retries) "
        "or circuit_open (host breaker open; URL deferred).",
        ["outcome"],
    )
    STAGE2_HTTP_RETRIES = _HCounter(
        "stage2_http_retries_total",
        "Stage 2 HTTP retry attempts by transient reason (timeout, connection, http_5xx/408).",
        ["reason"],
    )
except Exception:
    STAGE2_HTTP_FETCHES = None
    STAGE2_HTTP_RETRIES = None

try:  # time spent sleeping between in-request retries (#1517)
    from prometheus_client import Counter as _BCounter

    STAGE2_BACKOFF_SLEEP_SECONDS: Any = _BCounter(
        "stage2_backoff_sleep_seconds",
        "Seconds Stage 2 spent sleeping between in-request HTTP retries (slots released).",
    )
except Exception:
    STAGE2_BACKOFF_SLEEP_SECONDS = None

try:
    from prometheus_client import Counter as _OCounter

    STAGE2_OVERSIZED: Any = _OCounter(
        "stage2_oversized_skipped_total",
        "Stage 2 fetches skipped as too large (#248): html body over stage2.max_body_bytes, "
        "pdf over STAGE4_PDF_MAX_BYTES",
        ["kind"],
    )
except (ImportError, ValueError):
    STAGE2_OVERSIZED = None

try:  # conditional content reuse (#478); flag default off
    from prometheus_client import Counter as _CHitCounter

    STAGE2_CACHE_HITS: Any = _CHitCounter(
        "cache_hit_total",
        "Stage 2 fetches skipped because the cached body for this url_hash and validator is unchanged (#478).",
    )
except Exception:
    STAGE2_CACHE_HITS = None

DEFAULT_STAGE2_MAX_BODY_BYTES = 20 * 1024 * 1024
DEFAULT_STAGE4_PDF_MAX_BYTES = 50 * 1024 * 1024  # matches src/stage4/pdf_sandbox.py


def _decode_body(body: bytes, charset: str | None) -> str:
    """Bytes -> text: declared charset, else UTF-8, else cp1252 (never raises).

    Rust behind STAGE2_RUST_BODY_RULES (default off) for bytes with no charset or a utf-8 one. Other charsets
    stay in Python, where the codec lookup decides.
    """
    if (
        rust_body_rules.enabled()
        and isinstance(body, bytes)
        and (not charset or (isinstance(charset, str) and charset.lower() in {"utf-8", "utf8"}))
    ):
        return rust_body_rules.decode(body)
    return _decode_body_py(body, charset)


def _decode_body_py(body: bytes, charset: str | None) -> str:
    """Python reference for _decode_body."""
    for encoding in (charset, "utf-8"):
        if not encoding:
            continue
        try:
            return body.decode(encoding)
        except (LookupError, UnicodeDecodeError):
            continue
    return body.decode("cp1252", errors="replace")

DEFAULT_STAGE2_MERGE_RETRIES = 4
ANALYSIS_TABLE = "stage2_page_analysis"


def ensure_url_hash(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Give every analysis row a url_hash (the upsert key, #311) using the seed hasher."""
    from src.lakehouse.seed_manager import default_url_hasher

    for row in rows:
        if not row.get("url_hash"):
            row["url_hash"] = default_url_hasher(str(row.get("url") or ""))
    return rows


def split_stage2_results_py(results: list[Any]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Split a batch into (accepted analysis rows, quarantined error rows) (#331). Python reference."""
    rows = [r for r in results if isinstance(r, dict)]
    accepted = [r for r in rows if not r.get("has_error")]
    quarantined = [r for r in rows if r.get("has_error")]
    return accepted, quarantined


def split_stage2_results(results: list[Any]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Split a batch into (accepted analysis rows, quarantined error rows) (#331).

    Rust behind STAGE2_RUST_SPLIT_RULES (default off): Python keeps the dict filter and the has_error truthiness,
    Rust does the partition of the indices.
    """
    if not rust_split_rules.enabled():
        return split_stage2_results_py(results)
    rows = [r for r in results if isinstance(r, dict)]
    accepted, quarantined = rust_split_rules.partition([bool(r.get("has_error")) for r in rows])
    return [rows[i] for i in accepted], [rows[i] for i in quarantined]


DEFAULT_STAGE2_MAX_RETRIES = 3
SOFT_BAN_PREFIX = "soft_ban:"
# In-request retry policy (#158). 429 is deliberately absent: it is a soft-ban
# signal (#582) handled by quarantine + DomainBackoff, and retried by the queue.
# The shared policy (#215) includes 429; _fetch_once still skips it in-request.
TRANSIENT_HTTP_STATUSES = frozenset({408, 500, 502, 503, 504})
ROBOTS_MAX_BYTES = 512 * 1024  # a larger robots.txt is treated as missing (allow-all) (#1629)
DEFAULT_STAGE2_HTTP_ATTEMPTS = 3
DEFAULT_STAGE2_HTTP_BACKOFF_BASE = 0.5
DEFAULT_STAGE2_HTTP_BACKOFF_MAX = 8.0
# Backoffs longer than this are not slept in-request: the URL is returned as a
# retryable error and the queue retries it later (#1517).
DEFAULT_STAGE2_IN_REQUEST_BACKOFF_MAX = 5.0
DEFAULT_STAGE2_BREAKER_FAILURES = 5
DEFAULT_STAGE2_BREAKER_RECOVERY = 60


def _env_number(name: str, default: float, minimum: float, cast: Any = float) -> Any:
    try:
        return max(minimum, cast(os.getenv(name, default)))
    except (TypeError, ValueError):
        return cast(default)


def _parse_retry_after_py(value: str | None) -> float | None:
    """Seconds from a numeric Retry-After header; HTTP-date forms are ignored."""
    if not value:
        return None
    try:
        return max(0.0, float(value.strip()))
    except ValueError:
        return None


def _parse_retry_after(value: str | None) -> float | None:
    """Retry-After seconds (Rust behind STAGE2_RUST_RETRY_RULES, default off; declined inputs stay Python)."""
    if rust_retry_rules.enabled() and (value is None or isinstance(value, str)):
        handled, seconds = rust_retry_rules.parse_retry_after(value)
        if handled:
            return seconds
    return _parse_retry_after_py(value)


def _classify_error_py(exact: Any, text: str, soft_prefix: str) -> str:
    """Message class for _is_terminal_error: terminal, soft (retry after backoff) or other."""
    if exact in ("invalid_url", "robots_disallowed"):  # robots: a refusal, not a failure (#1629)
        return "terminal"
    if text.startswith("ssrf_blocked:"):
        return "terminal"  # policy refusal (#682): retrying cannot make it safe
    if text.startswith(soft_prefix):
        return "soft"  # soft ban/captcha (#582): retry after backoff, up to max_retries
    return "other"


def _classify_error(exact: str | None, text: str, soft_prefix: str) -> str:
    if rust_retry_rules.enabled():
        return rust_retry_rules.classify_error(exact, text, soft_prefix)
    return _classify_error_py(exact, text, soft_prefix)


def _code_terminal_py(code: int) -> bool:
    return 400 <= code < 500 and code not in (408, 429)


def _code_terminal(code: int) -> bool:
    if rust_retry_rules.enabled():
        out = rust_retry_rules.code_terminal(code)
        if out is not None:
            return out
    return _code_terminal_py(code)


class TransientHTTPError(Exception):
    """A retryable HTTP status (TRANSIENT_HTTP_STATUSES) that was not a soft ban."""

    def __init__(self, status: int, retry_after: float | None = None):
        super().__init__(f"HTTP {status}")
        self.status = status
        self.retry_after = retry_after


def _accept_queue_envelope(row: dict[str, Any]) -> bool:
    """Stage 1 -> 2 envelope gate (#667). Rejected rows stay pending for a fixed consumer.

    Rows with no ``envelope_version`` predate the contract (or come from SeedManager)
    and pass through unchanged.
    """
    if row.get("envelope_version") is None:
        return True
    try:
        validate_url_record_envelope(row)
    except UrlRecordEnvelopeError as e:
        logger.error(f"[STAGE2] Skipping stage2_queue row {row.get('url')!r}: {e}")
        return False
    return True


def _is_terminal_error(row: dict[str, Any]) -> bool:
    """Errors that retrying cannot fix: bad URLs and 4xx other than 408/429."""
    raw = row.get("error_message")
    kind = _classify_error(raw if isinstance(raw, str) else None, str(raw or ""), SOFT_BAN_PREFIX)
    if kind == "terminal":
        return True
    if kind == "soft":
        return False
    code = int(row.get("error_code") or 0)
    return _code_terminal(code)


def plan_queue_updates(
    valid_results: list[dict[str, Any]],
    prior_failures: dict[str, int],
    max_retries: int,
) -> tuple[list[str], list[str], list[dict[str, Any]]]:
    """Decide queue transitions for a batch (#160).

    Returns (completed_urls, failed_urls, retry_rows). Successful rows complete;
    error rows stay ``pending`` until they have failed ``max_retries`` times in
    total (prior runs + this one) or hit a terminal error, then become ``failed``.
    ``prior_failures`` is updated in place with this batch's failures.
    """
    completed: list[str] = []
    failed: list[str] = []
    retrying: list[dict[str, Any]] = []
    for row in valid_results:
        url = row.get("url")
        has_error = bool(row.get("has_error"))
        over = False
        terminal: bool | None = None
        if url and has_error:
            attempts = prior_failures.get(url, 0) + 1
            prior_failures[url] = attempts
            row["_retry_count"] = attempts
            over = attempts >= max_retries
            # Lazy: _is_terminal_error can raise on a bad error_code, and the original never reached it at the limit.
            terminal = None if over else _is_terminal_error(row)
        step = _queue_step(bool(url), has_error, over, terminal)
        if step == "skip":
            continue
        if step == "complete":
            completed.append(url)
        elif step == "fail":
            failed.append(url)
        else:
            retrying.append(row)
    return completed, failed, retrying


def _queue_step_py(has_url: bool, has_error: bool, over_max: bool, terminal: bool | None) -> str:
    """Branch table of plan_queue_updates: skip (no url), complete, fail (limit or terminal), retry."""
    if not has_url:
        return "skip"
    if not has_error:
        return "complete"
    if over_max:
        return "fail"
    return "fail" if terminal else "retry"


def _queue_step(has_url: bool, has_error: bool, over_max: bool, terminal: bool | None) -> str:
    """Queue transition for one row (Rust behind STAGE2_RUST_QUEUE_RULES, default off)."""
    if rust_queue_rules.enabled():
        return rust_queue_rules.queue_step(has_url, has_error, over_max, terminal)
    return _queue_step_py(has_url, has_error, over_max, terminal)


# Not None. None means run_stage2_worker opened Redis and failed. REDIS_HOST
# defaults to localhost, so that failure is Redis down, not "unconfigured".
_LEASE_UNSET: Any = object()


class Stage2Worker:
    # Continuous replicas assign a client or None. The class default is only
    # for a one-shot worker that was not started as a replica.
    _claim_redis: Any = _LEASE_UNSET

    def __init__(self, max_concurrent: int = 50, batch_size: int = 100):
        self.max_concurrent = max_concurrent
        self.batch_size = batch_size
        self.semaphore = asyncio.Semaphore(max_concurrent)
        self.delta = get_delta()
        self.postgres = get_postgres_manager()

        # Quality gates from config.yml stage2.* / STAGE2_* env (#329).
        thresholds = stage2_quality_thresholds()
        self.MIN_WORD_COUNT = thresholds.min_word_count
        self.MIN_TEXT_TO_HTML_RATIO = thresholds.min_text_to_html_ratio
        self.MASSIVE_DOC_THRESHOLD = thresholds.massive_doc_threshold
        logger.info(
            f"[STAGE2] Quality thresholds: min_word_count={self.MIN_WORD_COUNT}, "
            f"min_text_to_html_ratio={self.MIN_TEXT_TO_HTML_RATIO}, "
            f"massive_doc_threshold={self.MASSIVE_DOC_THRESHOLD}"
        )

        self.perf_start_time = None
        self.perf_urls_processed = 0

        # Shared retry policy (#215). STAGE2_* env still wins; a bad value keeps
        # the historical constant so STAGE2_MAX_RETRIES=junk stays 3.
        from src.utils.retry import load_retry_policy

        policy = load_retry_policy()
        self.retryable_statuses = policy.retryable_statuses
        self._in_request_statuses = policy.in_request_statuses()
        raw_queue = os.getenv("STAGE2_MAX_RETRIES")
        if raw_queue is None or not raw_queue.strip():
            self.max_retries = policy.queue_attempts
        else:
            try:
                self.max_retries = max(1, int(raw_queue))
            except ValueError:
                self.max_retries = DEFAULT_STAGE2_MAX_RETRIES
        self._dlq: Any = None
        # One pooled HTTP session per run (#200); created in _run_traced.
        self._session: aiohttp.ClientSession | None = None
        # Soft-ban/captcha guard (#582).
        self.soft_ban = SoftBanDetector()
        self.domain_backoff = DomainBackoff(stage="stage2")
        # In-request retries + per-host circuit breaker (#158).
        self.http_attempts = _env_number("STAGE2_HTTP_ATTEMPTS", policy.attempts, 1, int)
        self.http_backoff_base = _env_number("STAGE2_HTTP_BACKOFF_BASE", policy.backoff_base, 0.0)
        self.http_backoff_max = _env_number("STAGE2_HTTP_BACKOFF_MAX", policy.backoff_max, 0.0)
        self.in_request_backoff_max = _env_number(
            "STAGE2_IN_REQUEST_BACKOFF_MAX", DEFAULT_STAGE2_IN_REQUEST_BACKOFF_MAX, 0.0
        )
        self.breaker_failures = _env_number("STAGE2_BREAKER_FAILURES", DEFAULT_STAGE2_BREAKER_FAILURES, 1, int)
        self.breaker_recovery = _env_number("STAGE2_BREAKER_RECOVERY", DEFAULT_STAGE2_BREAKER_RECOVERY, 0, int)
        self._host_breakers: dict[str, CircuitBreaker] = {}
        # Per-host concurrency cap (#195): a batch dominated by one host can't
        # stampede it or hog the global slots other hosts are waiting for.
        self.per_host_concurrency = stage2_per_host_concurrency(max_concurrent)
        self._host_slots: dict[str, asyncio.Semaphore] = {}
        logger.info(
            f"[STAGE2] Concurrency: global={max_concurrent}, per_host={self.per_host_concurrency}"
        )

    def _load_prior_failures(self) -> dict[str, int]:
        """Per-URL failure counts from earlier runs, from the stage2_errors quarantine."""
        try:
            rows = self.delta.read_table(TABLE_STAGE2_ERRORS)
            if hasattr(rows, "to_pylist"):
                rows = rows.to_pylist()
            return dict(TallyCounter(r.get("url") for r in (rows or []) if r.get("url")))
        except Exception as e:
            logger.debug(f"[STAGE2] No prior failure history ({e}); retry counts start at 0")
            return {}

    def _send_to_dlq(self, rows: list[dict[str, Any]]) -> None:
        """Escalate permanently failed URLs to the dead-letter queue (stage=stage2)."""
        try:
            if self._dlq is None:
                from src.utils.dead_letter_queue import DeadLetterQueue

                self._dlq = DeadLetterQueue()
            for row in rows:
                reason = row.get("error_message") or "stage2 analysis failed"
                self._dlq.add(
                    {"url": row.get("url"), "url_hash": row.get("url_hash"), "_retry_count": row.get("_retry_count", 0)},
                    RuntimeError(f"{reason} (error_code={row.get('error_code', 0)})"),
                    stage="stage2",
                    context={"max_retries": self.max_retries},
                )
        except Exception as e:
            logger.error(f"[STAGE2] Failed to write {len(rows)} entries to DLQ: {e}")

    async def run(self) -> dict[str, int]:
        """Analyze pending URLs; returns this run's counts (analyzed/quality_docs/massive_docs/errors)."""
        init_tracing(service_name="stage2-worker")
        crawl_job_id = ensure_crawl_job_id()
        with start_span("stage2.run", stage="stage2", crawl_job_id=crawl_job_id):
            async with self._http_session():
                return await self._run_traced()

    def _per_host_limit(self) -> int:
        limit = getattr(self, "per_host_concurrency", None)
        if limit is None:  # instances built without __init__ (tests)
            limit = stage2_per_host_concurrency(self.max_concurrent)
            self.per_host_concurrency = limit
        return int(limit)

    def _host_slot(self, domain: str) -> asyncio.Semaphore:
        """The per-host semaphore for ``domain`` (created on first use)."""
        slots: dict[str, asyncio.Semaphore] | None = getattr(self, "_host_slots", None)
        if slots is None:
            slots = self._host_slots = {}
        slot: asyncio.Semaphore | None = slots.get(domain)
        if slot is None:
            slot = slots[domain] = asyncio.Semaphore(self._per_host_limit())
        return slot

    def _new_session(self) -> aiohttp.ClientSession:
        """Pooled session: connector limit matches worker concurrency (#200),
        and connections per host match the per-host cap (#195)."""
        connector = aiohttp.TCPConnector(
            limit=self.max_concurrent,
            limit_per_host=self._per_host_limit(),
            ttl_dns_cache=300,
            resolver=safe_resolver("stage2"),  # #450: refuse non-public DNS answers at connect time
        )
        return aiohttp.ClientSession(
            connector=connector,
            timeout=aiohttp.ClientTimeout(total=30),
            headers=self._http_policy().headers(),  # #1629: the configured User-Agent, not aiohttp's default
        )

    def _http_policy(self) -> HttpPolicy:
        """Stage 1's USER_AGENT / ROBOTSTXT_OBEY / PROXY_* policy, resolved once per worker."""
        policy: HttpPolicy | None = getattr(self, "_policy", None)
        if policy is None:
            policy = self._policy = HttpPolicy.from_settings()
        return policy

    def _egress(self) -> EgressProxies:
        egress: EgressProxies | None = getattr(self, "_egress_pool", None)
        if egress is None:
            egress = self._egress_pool = EgressProxies(self._http_policy())
        return egress

    def _robots_gate(self) -> RobotsGate:
        """robots.txt cache for this run (reset with the session, so each run re-reads robots)."""
        gate: RobotsGate | None = getattr(self, "_robots_obj", None)
        if gate is None:
            policy = self._http_policy()
            gate = self._robots_obj = RobotsGate(
                policy.user_agent, self._fetch_robots, max_crawl_delay=policy.robots_max_crawl_delay
            )
        return gate

    @asynccontextmanager
    async def _http_session(self):
        """Share one ClientSession across every batch of a run; always closed."""
        session = self._new_session()
        self._session = session
        self._host_slots = {}  # semaphores bind to the running loop; fresh per run
        self._robots_obj = None
        try:
            yield session
        finally:
            self._session = None
            await session.close()

    async def _run_traced(self) -> dict[str, int]:
        counts = {"analyzed": 0, "quality_docs": 0, "massive_docs": 0, "errors": 0}
        logger.info(f"[STAGE2] Worker starting with {self.max_concurrent} concurrent workers")

        try:
            queue_data = self.delta.read_table("stage2_queue")
            # LakehouseManager / DeltaHelper return list[dict]; tolerate pyarrow Table
            # DeltaHelper turns read errors into [] and keeps the error (#220).
            read_error = getattr(self.delta, "last_read_error", None)
            if isinstance(read_error, Exception):
                raise read_error
            if hasattr(queue_data, "to_pylist"):
                all_queue_items = queue_data.to_pylist()
            else:
                all_queue_items = queue_data or []
        except Exception as e:
            # Unreadable is not "empty": count it so a broken queue does not
            # look like a healthy idle pipeline (#220).
            logger.error(f"[STAGE2] Could not read stage2_queue: {e}")
            _record_queue_state(None)
            return counts

        if not all_queue_items:
            logger.warning("[STAGE2] No URLs found in stage2_queue")
            _record_queue_state(0)
            return counts

        pending = [
            item for item in all_queue_items if item.get("status") == "pending" and _accept_queue_envelope(item)
        ]
        _record_queue_state(len(pending))
        # Versioned stage1->stage2 contract (#667): rows from an unknown (newer)
        # producer or missing required fields are left untouched, not processed.
        pending, rejected = split_valid(pending, STAGE1_STAGE2)
        record_rejects(rejected, logger)

        logger.info(f"[STAGE2] Found {len(pending)} pending URLs to analyze (out of {len(all_queue_items)} total)")

        if not pending:
            logger.info("[STAGE2] No pending URLs to process")
            return counts

        # A replica lease is expected whenever this worker was given a client
        # slot (#235). None means Redis is down. Do not analyze that batch:
        # two replicas that both miss the lock must not both proceed.
        if getattr(self, "_claim_redis", _LEASE_UNSET) is None:
            logger.warning(
                f"[STAGE2] Redis lease unavailable; not analyzing {len(pending)} pending URLs"
            )
            return counts

        prior_failures = self._load_prior_failures()

        # Claim each pending URL before analyzing it (#235). Replicas that lose
        # the lease, or whose SET NX EX fails, skip that URL.
        index = 0
        batch_number = 0
        skipped = 0
        while index < len(pending):
            stop = self._crawl_guard_reason()
            if stop:
                # #456: stop starting new batches; remaining URLs stay pending.
                logger.critical(f"[STAGE2] Crawl guard engaged ({stop}); leaving {len(pending) - index} URLs pending")
                break
            batch: list[dict[str, Any]] = []
            while index < len(pending) and len(batch) < self.batch_size:
                item = pending[index]
                index += 1
                if not self._claim_pending_url(item):
                    skipped += 1
                    continue
                batch.append(item)
            if not batch:
                continue
            batch_number += 1
            logger.info(f"Processing batch {batch_number}: {len(batch)} URLs")

            batch_start = time.time()

            tasks = [self._analyze_url(record) for record in batch]
            results = await asyncio.gather(*tasks, return_exceptions=True)

            batch_time = time.time() - batch_start

            valid_results = self._normalize_gather_results(batch, results)
            # Domain in soft-ban cooldown (#582): not attempted, not a failure,
            # stays pending for the next run.
            deferred = [r for r in valid_results if r.get("_deferred")]
            if deferred:
                valid_results = [r for r in valid_results if not r.get("_deferred")]
                logger.warning(f"[STAGE2] Deferred {len(deferred)} URLs from domains in soft-ban cooldown")
            # Silver analysis excludes failures; they go to a quarantine table (#331).
            accepted, quarantined = split_stage2_results(valid_results)

            # #311: upsert by url_hash, so reprocessing a URL whose queue ack was
            # lost (crash between write and ack) replaces its row instead of
            # duplicating it; and only ack URLs whose analysis is durable.
            analysis_ok = await self._write_analysis(accepted) if accepted else True
            if quarantined:
                self.delta.write(
                    TABLE_STAGE2_ERRORS,
                    quarantined,
                    mode="append",
                    async_write=False,
                )
                logger.info(f"[STAGE2] Quarantined {len(quarantined)} failed URLs to {TABLE_STAGE2_ERRORS}")
            if STAGE2_ROWS is not None:
                STAGE2_ROWS.labels(outcome="accepted").inc(len(accepted))
                STAGE2_ROWS.labels(outcome="quarantined").inc(len(quarantined))

            for r in valid_results:
                counts["analyzed"] += 1
                if r.get("has_error"):
                    counts["errors"] += 1
                elif r.get("is_massive_doc"):
                    counts["massive_docs"] += 1
                elif not r.get("is_low_quality", True):
                    counts["quality_docs"] += 1

            # Only successes complete; errors retry until capped, then fail + DLQ (#160).
            completed_urls, failed_urls, retrying = plan_queue_updates(
                valid_results, prior_failures, self.max_retries
            )
            if not analysis_ok:
                logger.error(
                    f"[STAGE2] Analysis upsert failed; leaving {len(completed_urls)} URLs pending (not acked)"
                )
                completed_urls = []
            if completed_urls:
                await self._update_queue_status(completed_urls)
            if failed_urls:
                await self._update_queue_status(failed_urls, status="failed")
                failed_set = set(failed_urls)
                self._send_to_dlq([r for r in valid_results if r.get("url") in failed_set])
            if retrying:
                logger.info(f"[STAGE2] {len(retrying)} failed URLs left pending for retry")

            if len(valid_results) > 0:
                # #586: dual-export; never raises, never silent on a sink failure.
                record_performance(
                    self.postgres,
                    stage="stage2",
                    urls_processed=len(valid_results),
                    processing_time_seconds=batch_time,
                    worker_count=self.max_concurrent,
                )

            if _drain_requested("stage2", min(index, len(pending)), len(pending)):
                break

        if skipped:
            logger.info(f"[STAGE2] Left {skipped} pending URLs unanalyzed (lease not held)")

        logger.info("[STAGE2] Worker completed all batches")
        return counts

    def _lease_owner(self) -> str:
        """Process-stable owner so the next cycle can refresh leases it still holds.

        A new ``Stage2Worker`` is built every poll. Keying the owner by pid keeps
        retries on this replica; another pod has a different pid. Tests pin
        ``_claim_owner_id`` so two workers in one process stay distinct.
        """
        owner = getattr(self, "_claim_owner_id", None)
        if isinstance(owner, str) and owner:
            return owner
        pinned = os.getenv("STAGE2_CLAIM_OWNER")
        owner = pinned.strip() if isinstance(pinned, str) and pinned.strip() else f"stage2:{os.getpid()}"
        self._claim_owner_id = owner
        return owner

    def _claim_pending_url(self, item: dict[str, Any]) -> bool:
        """True when this replica may analyze ``item`` (#235).

        The lease is not deleted after a successful ack. A peer that already
        read the same row as pending would otherwise ``SET NX`` and analyze it
        too. This process refreshes its own key; a different owner is skipped
        until the TTL expires (crash recovery). A missing client is Redis down,
        not a single-process bypass: the URL is not analyzed.
        """
        client = getattr(self, "_claim_redis", _LEASE_UNSET)
        if client is _LEASE_UNSET:
            return True
        if client is None:
            return False
        url = item.get("url") if isinstance(item.get("url"), str) else ""
        url_hash = item.get("url_hash") if isinstance(item.get("url_hash"), str) else ""
        return _lease_claim(client, stage2_claim_key(url, url_hash), self._lease_owner(), stage2_claim_lease_seconds())

    def _normalize_gather_results(
        self, batch: list[dict[str, Any]], results: list[Any]
    ) -> list[dict[str, Any]]:
        """Turn exceptions from ``gather`` into error records instead of dropping them (#214).

        An exception result becomes a normal ``has_error`` row for its input URL, so
        it is quarantined to stage2_errors and follows the retry/DLQ policy (#160)
        like any other failure. ``results`` is in ``batch`` order (``gather`` keeps it).
        """
        rows: list[dict[str, Any]] = []
        for record, result in zip(batch, results, strict=False):
            if isinstance(result, dict):
                rows.append(result)
                continue
            url = record.get("url") if isinstance(record.get("url"), str) else ""
            url_hash = record.get("url_hash") if isinstance(record.get("url_hash"), str) else ""
            if isinstance(result, BaseException):
                name = type(result).__name__
                logger.error(f"[STAGE2] Unhandled {name} analysing {str(url)[:80]}: {result}", exc_info=result)
                message = f"exception: {name}: {result}"
            else:
                name = type(result).__name__
                logger.error(f"[STAGE2] Unexpected {name} result for {str(url)[:80]}; recording as error")
                message = f"unexpected_result: {name}"
            if STAGE2_GATHER_EXCEPTIONS is not None:
                STAGE2_GATHER_EXCEPTIONS.labels(exception=name).inc()
            rows.append(self._error_record(url or "", url_hash or "", 0, message[:500]))
        return rows

    async def _write_analysis(self, accepted: list[dict[str, Any]]) -> bool:
        """Upsert accepted analysis rows into stage2_page_analysis by url_hash (#311)."""
        rows = [stamp(r, STAGE2_STAGE3) for r in ensure_url_hash(accepted)]  # #668
        update_columns = sorted({k for r in rows for k in r} - {"url_hash"})
        try:
            affected = await asyncio.to_thread(
                self.delta.merge_into, ANALYSIS_TABLE, rows, "url_hash", update_columns
            )
        except Exception as e:
            logger.error(f"[STAGE2] Analysis upsert raised: {e}")
            affected = -1
        if affected is None or affected < 0:
            if STAGE2_ANALYSIS_WRITE_FAILURES is not None:
                STAGE2_ANALYSIS_WRITE_FAILURES.inc()
            return False
        logger.info(f"[STAGE2] Upserted {len(rows)} analysis results")
        return True

    async def _update_queue_status(
        self, completed_urls: list[str], table_name: str = "stage2_queue", status: str = "completed"
    ) -> bool:
        """Set ``status`` (and ``completed_at`` as the finish time) for the given URLs.

        Uses a row-level Delta MERGE, retried with backoff because concurrent
        workers' commits conflict (#168). There is deliberately no full-table
        overwrite fallback: rewriting the whole queue from a stale read wiped
        other workers' updates. If every attempt fails, the rows simply stay
        ``pending`` (they are re-analysed next run) and
        ``stage2_queue_update_failures_total`` is incremented.
        """
        if not completed_urls:
            return True

        try:
            attempts = max(1, int(os.getenv("STAGE2_MERGE_RETRIES", DEFAULT_STAGE2_MERGE_RETRIES)))
        except ValueError:
            attempts = DEFAULT_STAGE2_MERGE_RETRIES
        last_error: Exception | None = None
        for attempt in range(1, attempts + 1):
            try:
                await asyncio.to_thread(self._merge_queue_status, completed_urls, table_name, status)
                logger.info(f"[STAGE2] Marked {len(completed_urls)} items as {status} in {table_name} via MERGE")
                return True
            except Exception as e:  # commit conflicts under concurrency are retryable
                last_error = e
                if attempt < attempts:
                    delay = 0.1 * (2 ** (attempt - 1))
                    logger.warning(
                        f"[STAGE2] Queue MERGE attempt {attempt}/{attempts} failed ({e}); retrying in {delay:.1f}s"
                    )
                    await asyncio.sleep(delay)

        if STAGE2_QUEUE_UPDATE_FAILURES is not None:
            STAGE2_QUEUE_UPDATE_FAILURES.labels(status=status).inc()
        logger.error(
            f"[STAGE2] Failed to mark {len(completed_urls)} items as {status} in {table_name} after "
            f"{attempts} MERGE attempts: {last_error}. Rows stay pending and will be retried next run."
        )
        return False

    def _merge_queue_status(self, urls: list[str], table_name: str, status: str) -> None:
        """One MERGE attempt against the current table version (re-read every call)."""
        # A re-crawl can enqueue the same URL twice in one batch; a MERGE source with
        # duplicate keys fails ("matched a target row with multiple source rows").
        urls = list(dict.fromkeys(urls))
        updates_table = pa.Table.from_pydict(
            {
                "url": pa.array(urls, type=pa.string()),
                "status": pa.array([status] * len(urls), type=pa.string()),
                "completed_at": pa.array([datetime.now() for _ in urls], type=pa.timestamp("ms")),
            }
        )
        target_table = DeltaTable(self.delta.get_table_path(table_name))
        # A queue table created by an earlier writer can predate completed_at; add it
        # (additive, nullable) so the MERGE below has a target column to set.
        if "completed_at" not in {f.name for f in target_table.schema().fields}:
            from deltalake import Field
            from deltalake.schema import PrimitiveType

            target_table.alter.add_columns([Field("completed_at", PrimitiveType("timestamp"))])
            target_table = DeltaTable(self.delta.get_table_path(table_name))
        (
            target_table.merge(
                source=updates_table,
                predicate="target.url = source.url",
                source_alias="source",
                target_alias="target",
            )
            .when_matched_update(
                updates={
                    "status": "source.status",
                    "completed_at": "source.completed_at",
                }
            )
            .execute()
        )

    MAX_REDIRECTS = 10
    REDIRECT_STATUSES = frozenset({301, 302, 303, 307, 308})

    async def _robots_decision(self, url: str) -> tuple[bool, float]:
        """(allowed, Crawl-delay) for ``url``. ROBOTSTXT_OBEY=false lets everything through (#1629)."""
        if not self._http_policy().robotstxt_obey:
            return True, 0.0
        return await self._robots_gate().check(url)

    async def _fetch_robots(self, robots_url: str) -> bytes | None:
        """robots.txt body, or None when it is missing or unreadable (allow-all, as in Scrapy).

        NoHealthyProxy propagates: a robots.txt we cannot fetch defers the URL, it does not allow it."""
        proxy = self._egress().pick()
        owns_session = getattr(self, "_session", None) is None  # direct callers outside run()
        session = self._new_session() if owns_session else self._session
        try:
            response = await self._get_guarded(session, robots_url, proxy)
            async with response:
                if response.status in PROXY_FAILURE_STATUSES:
                    self._egress().quarantine(proxy)
                if not 200 <= response.status < 300:
                    return None
                return await self._read_bounded(response, ROBOTS_MAX_BYTES)
        except SSRFBlocked:
            return None
        except TimeoutError:
            self._egress().quarantine(proxy)
            logger.info(f"[STAGE2] robots.txt timed out: {robots_url[:80]}; allowing")
            return None
        except aiohttp.ClientError as e:
            logger.info(f"[STAGE2] robots.txt unreachable ({type(e).__name__}): {robots_url[:80]}; allowing")
            return None
        finally:
            if owns_session:
                await session.close()

    async def _pace_host(self, domain: str, delay: float) -> None:
        """Hold this request until the host's Crawl-delay window opens (#1629)."""
        wait = self._robots_gate().reserve(domain, delay)
        if wait > 0:
            await asyncio.sleep(wait)

    async def _get_guarded(self, session: Any, url: str, proxy: str | None = None) -> Any:
        """GET following redirects by hand so every hop passes the SSRF guard
        *before* a connection is made (#682). aiohttp's own
        ``allow_redirects=True`` would follow a public URL into 169.254.169.254
        or an in-cluster service unchecked."""
        current = url
        for _ in range(self.MAX_REDIRECTS + 1):
            reason = ssrf_block_reason(current)
            if reason is not None:
                raise SSRFBlocked(current, reason)
            response = await session.get(current, allow_redirects=False, proxy=proxy)
            location = response.headers.get("Location")
            if response.status in self.REDIRECT_STATUSES and location:
                response.release()
                current = urljoin(str(response.url), location)
                continue
            return response
        raise SSRFBlocked(current, "too_many_redirects")

    def _crawl_guard(self) -> Any:
        guard = getattr(self, "_crawl_guard_obj", None)
        if guard is None:
            from src.utils.crawl_guard import CrawlGuard

            guard = self._crawl_guard_obj = CrawlGuard.from_config()
        return guard

    def _crawl_guard_reason(self) -> str | None:
        try:
            reason: str | None = self._crawl_guard().block_reason(stage="stage2")
            return reason
        except Exception as e:  # guard must never take Stage 2 down
            logger.warning(f"[STAGE2] crawl guard check failed: {e}")
            return None

    def _crawl_guard_charge(self) -> None:
        try:
            self._crawl_guard().charge(requests=1)
        except Exception as e:
            logger.warning(f"[STAGE2] crawl guard charge failed: {e}")

    def _content_cache_enabled(self) -> bool:
        """``STAGE2_CONTENT_CACHE_ENABLED`` (#478). Default off: every URL is fetched live."""
        from src.utils.feature_flags import get_bool

        return get_bool("STAGE2_CONTENT_CACHE_ENABLED", False)

    def _content_cache(self) -> Any | None:
        """Injected cache, else the process SmartCache. None keeps the live fetch path."""
        if not self._content_cache_enabled():
            return None
        if getattr(self, "_content_cache_failed", False):
            return None
        override = getattr(self, "content_cache", None)
        if override is not None:
            return override
        cached = getattr(self, "_content_cache_obj", None)
        if cached is not None:
            return cached
        try:
            from src.utils.cache import get_cache

            self._content_cache_obj = get_cache()
        except Exception as exc:
            self._content_cache_failed = True
            logger.warning(f"[STAGE2] Content cache unavailable ({exc}); fetching live")
            return None
        return self._content_cache_obj

    def _cached_html(self, url_hash: str) -> str | None:
        """Body when the cache says it is unchanged. Never raises; a miss fetches live."""
        cache = self._content_cache()
        if cache is None:
            return None
        try:
            from src.utils.cache import stage2_unchanged_body

            body = stage2_unchanged_body(cache, url_hash)
        except Exception as exc:
            self._content_cache_failed = True
            logger.warning(f"[STAGE2] Content cache read failed ({exc}); fetching live")
            return None
        return body if isinstance(body, str) and body else None

    def _store_cached_html(self, url_hash: str, html: str, headers: Any) -> None:
        """Remember HTML only when ETag or Last-Modified is present. Flag off is a no-op."""
        cache = self._content_cache()
        if cache is None or not html:
            return
        try:
            etag = headers.get("ETag") if headers is not None else None
            last_modified = headers.get("Last-Modified") if headers is not None else None
            from src.utils.cache import stage2_store_body

            stage2_store_body(cache, url_hash, html, etag, last_modified)
        except Exception as exc:
            logger.warning(f"[STAGE2] Content cache write failed ({exc})")

    @staticmethod
    def _count_cache_hit() -> None:
        if STAGE2_CACHE_HITS is not None:
            STAGE2_CACHE_HITS.inc()

    async def _analyze_url(self, record: dict[str, Any]) -> dict[str, Any]:
        url_value = record.get("url")
        url_hash_value = record.get("url_hash")

        if not isinstance(url_value, str) or not url_value:
            fallback_url = "" if url_value is None else str(url_value)
            fallback_hash = url_hash_value if isinstance(url_hash_value, str) else ""
            return self._error_record(fallback_url, fallback_hash, 0, "invalid_url")

        url = url_value
        url_hash = url_hash_value if isinstance(url_hash_value, str) else ""
        is_heavy = bool(record.get("is_heavy", False))

        domain = domain_of(url)
        host_slot = self._host_slot(domain)
        if host_slot.locked() and STAGE2_HOST_THROTTLED is not None:
            STAGE2_HOST_THROTTLED.inc()
        # Per-host slot first, so URLs queued behind a busy host don't hold
        # global slots that other hosts could use (#195).
        async with host_slot, self.semaphore:
            backoff = self._backoff()
            if backoff.blocked(domain):
                count_deferred("stage2")
                return {"url": url, "url_hash": url_hash, "_deferred": True}
            if self._crawl_guard_reason():
                # Kill switch / spent budget (#456): not attempted, not a failure.
                return {"url": url, "url_hash": url_hash, "_deferred": True}
            self._crawl_guard_charge()
            breaker = self._breaker(domain)
            if not breaker.can_execute():
                # Host keeps failing: leave the row pending instead of burning attempts.
                count_deferred("stage2")
                self._count_fetch("circuit_open")
                return {"url": url, "url_hash": url_hash, "_deferred": True}
            try:
                allowed, crawl_delay = await self._robots_decision(url)  # #1629: before any cache or fetch
                if not allowed:
                    if STAGE2_ROBOTS_DISALLOWED is not None:
                        STAGE2_ROBOTS_DISALLOWED.inc()
                    return self._error_record(url, url_hash, 0, "robots_disallowed")
                if crawl_delay > 0:
                    await self._pace_host(domain, crawl_delay)
                cached_html = self._cached_html(url_hash)
                if cached_html is not None:
                    # Stored ETag / Last-Modified still identify this body (#478).
                    self._count_cache_hit()
                    return await self._analyze_html(url, url_hash, cached_html, is_heavy)
                session = self._session
                owns_session = session is None  # direct callers outside run()
                if session is None:
                    session = self._new_session()
                try:
                    return await self._fetch_with_retries(session, url, url_hash, is_heavy, domain, breaker)
                finally:
                    if owns_session:
                        await session.close()
            except NoHealthyProxy:  # every egress proxy quarantined: defer, never fetch direct (#1629)
                count_deferred("stage2")
                return {"url": url, "url_hash": url_hash, "_deferred": True}
            except aiohttp.ClientError as e:  # non-transient client errors fail fast
                error_type = f"ClientError: {type(e).__name__}"
                self._log_error_to_postgres(url, error_type, str(e))
                return self._error_record(url, url_hash, 0, error_type)
            except Exception as e:
                logger.error(f"Failed to analyze {url}: {e}")
                self._log_error_to_postgres(url, type(e).__name__, str(e))
                return self._error_record(url, url_hash, 0, f"error: {str(e)}")

    async def _fetch_with_retries(
        self,
        session: aiohttp.ClientSession,
        url: str,
        url_hash: str,
        is_heavy: bool,
        domain: str,
        breaker: CircuitBreaker,
    ) -> dict[str, Any]:
        """Fetch + analyse with bounded exponential backoff on transient failures (#158).

        Retried: timeouts, connection/payload errors and TRANSIENT_HTTP_STATUSES.
        Not retried: soft bans (quarantine + domain backoff), other 4xx, non-network errors.
        Short backoffs sleep with the slots released; a backoff over
        ``in_request_backoff_max`` returns a retryable error for the queue (#1517).
        Exhausting every attempt counts one failure on the host's circuit breaker.
        """
        attempts = max(1, int(getattr(self, "http_attempts", DEFAULT_STAGE2_HTTP_ATTEMPTS)))
        code, message = 0, "timeout"
        for attempt in range(1, attempts + 1):
            retry_after: float | None = None
            try:
                result = await self._fetch_once(session, url, url_hash, is_heavy, domain)
            except SSRFBlocked as blocked:  # policy, not a transient failure: never retried
                count_blocked("stage2", blocked.reason)
                logger.warning(f"[STAGE2] SSRF guard blocked {blocked.url} ({blocked.reason})")
                return self._error_record(url, url_hash, 0, f"ssrf_blocked:{blocked.reason}")
            except TransientHTTPError as e:
                code, message, reason, retry_after = e.status, "http_error", f"http_{e.status}", e.retry_after
                exc_type, exc_text = "HTTPError", str(e)
            except TimeoutError as e:
                code, message, reason = 0, "timeout", "timeout"
                exc_type, exc_text = "TimeoutError", str(e)
            except (aiohttp.ClientConnectionError, aiohttp.ClientPayloadError) as e:
                dns_blocked = ssrf_error_from(e)
                if dns_blocked is not None:  # #450: resolver refused a non-public address
                    logger.warning(f"[STAGE2] SSRF guard blocked {url[:80]} ({dns_blocked.reason})")
                    return self._error_record(url, url_hash, 0, f"ssrf_blocked:{dns_blocked.reason}")
                code, message, reason = 0, f"ClientError: {type(e).__name__}", "connection"
                exc_type, exc_text = message, str(e)
            else:
                breaker.record_success()
                if attempt > 1:
                    logger.info(f"[STAGE2] {url[:80]} succeeded on attempt {attempt}/{attempts}")
                self._count_fetch("recovered" if attempt > 1 else "first_try")
                return result

            if attempt < attempts:
                delay = self._retry_delay(attempt, retry_after)
                if delay > getattr(self, "in_request_backoff_max", DEFAULT_STAGE2_IN_REQUEST_BACKOFF_MAX):
                    # Too long to hold a slot for: hand the URL to the queue (#1517).
                    logger.info(
                        f"[STAGE2] Transient {reason} for {url[:80]} (attempt {attempt}/{attempts}); "
                        f"deferring {delay:.2f}s backoff to queue retry"
                    )
                    breaker.record_failure()
                    self._count_fetch("deferred")
                    return self._error_record(url, url_hash, code, message)
                logger.info(
                    f"[STAGE2] Transient {reason} for {url[:80]} (attempt {attempt}/{attempts}); "
                    f"retrying in {delay:.2f}s"
                )
                if STAGE2_HTTP_RETRIES is not None:
                    STAGE2_HTTP_RETRIES.labels(reason=reason).inc()
                if STAGE2_BACKOFF_SLEEP_SECONDS is not None:
                    STAGE2_BACKOFF_SLEEP_SECONDS.inc(delay)
                async with self._slots_released(domain):
                    await asyncio.sleep(delay)

        breaker.record_failure()
        self._count_fetch("exhausted")
        logger.warning(f"[STAGE2] {url[:80]} failed after {attempts} attempt(s): {message} (code={code})")
        self._log_error_to_postgres(url, exc_type, f"{exc_text} after {attempts} attempt(s)")
        return self._error_record(url, url_hash, code, message)

    @asynccontextmanager
    async def _slots_released(self, domain: str):
        """Give back the host slot and global semaphore while a backoff sleeps (#1517).

        _analyze_url takes the host slot, then the global semaphore; they are
        re-taken in that same order so the sleeping URL rejoins the queue fairly.
        """
        host_slot = self._host_slot(domain)
        self.semaphore.release()
        host_slot.release()
        try:
            yield
        finally:
            await host_slot.acquire()
            await self.semaphore.acquire()

    async def _fetch_once(
        self, session: aiohttp.ClientSession, url: str, url_hash: str, is_heavy: bool, domain: str
    ) -> dict[str, Any]:
        """One GET. Raises TransientHTTPError / TimeoutError / ClientError for the retry loop."""
        proxy = self._egress().pick()  # #1629: NoHealthyProxy defers the URL; a retry picks the next proxy
        try:
            response = await self._get_guarded(session, url, proxy)  # #682: every hop SSRF-checked
        except TimeoutError:
            self._egress().quarantine(proxy)
            raise
        async with response:
            if response.status in PROXY_FAILURE_STATUSES:
                self._egress().quarantine(proxy)
            if response.status >= 400:
                body = ""
                if response.status in (403, 503):
                    body = await self._read_error_body(response)
                sig = self._detector().detect(response.status, body, response.headers)
                if sig:  # soft bans are never retried in-request (#582)
                    return self._soft_ban_record(url, url_hash, response.status, sig, domain)
                retryable = getattr(self, "_in_request_statuses", TRANSIENT_HTTP_STATUSES)
                if response.status in retryable:
                    raise TransientHTTPError(response.status, _parse_retry_after(response.headers.get("Retry-After")))
                return self._error_record(url, url_hash, response.status, "http_error")

            # #205: Stage 2 routes with the same content policy as Stage 1
            # (src/stage1/content_policy.py), so the stages can't disagree:
            #   application/pdf, or a PDF body under any/no header -> stage4_large_docs
            #   text/html, application/xhtml+xml, or a header-less HTML body -> HTML analysis
            #   anything else (JSON, images, Office, mislabeled binary) -> minimal record
            from src.stage1.content_policy import HTML_MEDIA_TYPES, classify, media_type

            mt = media_type(response.headers.get("Content-Type"))
            declared = response.content_length  # None when chunked / not sent
            if mt == "application/pdf":
                # #248: a PDF Stage 4 would quarantine as too_large is never queued.
                if declared is not None and 0 < self._stage4_pdf_max_bytes() < declared:
                    return self._oversized_record(url, url_hash, "pdf", declared, self._stage4_pdf_max_bytes())
                return self._route_pdf_to_stage4(url, url_hash)  # Stage 4 fetches the bytes
            if mt and mt not in HTML_MEDIA_TYPES:
                return self._minimal_record(url, url_hash, mt)  # body never downloaded

            limit = self._max_body_bytes()
            if declared is not None and 0 < limit < declared:
                return self._oversized_record(url, url_hash, "html", declared, limit)
            payload = await self._read_bounded(response, limit)
            if payload is None:  # no/false Content-Length, payload ran past the cap
                return self._oversized_record(url, url_hash, "html", None, limit)
            if payload.lstrip(b"\xef\xbb\xbf \t\r\n").startswith(b"%PDF-"):
                logger.info(f"[STAGE2] PDF payload served as {mt or 'no Content-Type'}: {url[:80]} -> Stage 4")
                return self._route_pdf_to_stage4(url, url_hash)
            decision = classify(mt, payload)
            if not decision.parse_html:
                logger.debug(f"[STAGE2] Not analysing {url[:80]}: {decision.reason}")
                return self._minimal_record(url, url_hash, mt or decision.reason)

            html = _decode_body(payload, response.charset)
            sig = self._detector().detect(response.status, html, response.headers)
            if sig:  # challenge page served as 200: never analysed as content
                return self._soft_ban_record(url, url_hash, response.status, sig, domain)
            self._store_cached_html(url_hash, html, response.headers)
            return await self._analyze_html(url, url_hash, html, is_heavy)

    def _max_body_bytes(self) -> int:
        """Stage 2 fetch body cap (#248): ``stage2.max_body_bytes`` / STAGE2_MAX_BODY_BYTES; 0 = off."""
        cached = getattr(self, "max_body_bytes", None)
        if cached is None:
            default = DEFAULT_STAGE2_MAX_BODY_BYTES
            try:
                configured = get_config().get("stage2.max_body_bytes")
                if configured is not None:
                    default = int(configured)
            except Exception:
                pass
            cached = self.max_body_bytes = _env_number("STAGE2_MAX_BODY_BYTES", default, 0, int)
        return int(cached)

    def _stage4_pdf_max_bytes(self) -> int:
        """Same cap Stage 4's PDF sandbox enforces (STAGE4_PDF_MAX_BYTES, #445)."""
        cached = getattr(self, "stage4_pdf_max_bytes", None)
        if cached is None:
            cached = self.stage4_pdf_max_bytes = _env_number(
                "STAGE4_PDF_MAX_BYTES", DEFAULT_STAGE4_PDF_MAX_BYTES, 0, int
            )
        return int(cached)

    @staticmethod
    async def _read_bounded(response: Any, limit: int) -> bytes | None:
        """Read the body, or None as soon as it exceeds ``limit`` bytes (0 = unbounded)."""
        if limit <= 0:
            return bytes(await response.read())
        chunks: list[bytes] = []
        size = 0
        async for chunk in response.content.iter_chunked(64 * 1024):
            size += len(chunk)
            if size > limit:
                return None
            chunks.append(chunk)
        return b"".join(chunks)

    def _oversized_record(
        self, url: str, url_hash: str, kind: str, size: int | None, limit: int
    ) -> dict[str, Any]:
        """Recorded and skipped, never retried (#248); counted for the reject-rate alert."""
        if STAGE2_OVERSIZED is not None:
            STAGE2_OVERSIZED.labels(kind=kind).inc()
        shown = f"{size} bytes" if size is not None else "body"
        logger.warning(f"[STAGE2] Skipping oversized {kind} ({shown} > {limit}): {url[:80]}")
        return self._minimal_record(url, url_hash, f"oversized:{kind}")

    def _retry_delay(self, attempt: int, retry_after: float | None = None) -> float:
        """Exponential backoff with jitter, capped; a numeric Retry-After raises it (also capped)."""
        cap = float(getattr(self, "http_backoff_max", DEFAULT_STAGE2_HTTP_BACKOFF_MAX))
        base = min(cap, float(getattr(self, "http_backoff_base", DEFAULT_STAGE2_HTTP_BACKOFF_BASE)) * (2 ** (attempt - 1)))
        delay: float = base * (0.5 + random.random() / 2)
        if retry_after is not None:
            delay = max(delay, min(float(retry_after), cap))
        return delay

    def _breaker(self, domain: str) -> CircuitBreaker:
        breakers: dict[str, CircuitBreaker] | None = getattr(self, "_host_breakers", None)
        if breakers is None:
            breakers = self._host_breakers = {}
        breaker: CircuitBreaker | None = breakers.get(domain)
        if breaker is None:
            breaker = breakers[domain] = CircuitBreaker(
                failure_threshold=int(getattr(self, "breaker_failures", DEFAULT_STAGE2_BREAKER_FAILURES)),
                recovery_timeout=int(getattr(self, "breaker_recovery", DEFAULT_STAGE2_BREAKER_RECOVERY)),
                name=f"stage2:{domain}",
                # Same (name, host) on every replica, so one trip is shared (#171).
                host=domain,
            )
        return breaker

    @staticmethod
    def _count_fetch(outcome: str) -> None:
        if STAGE2_HTTP_FETCHES is not None:
            STAGE2_HTTP_FETCHES.labels(outcome=outcome).inc()

    async def _analyze_html(self, url: str, url_hash: str, html: str, is_heavy: bool) -> dict[str, Any]:
        soup = BeautifulSoup(html, "html.parser")

        title_tag = soup.find("title")
        title = title_tag.get_text(strip=True) if title_tag else "Untitled"

        for tag in soup(["script", "style", "nav", "header", "footer", "aside", "iframe"]):
            tag.decompose()

        text = soup.get_text(separator=" ", strip=True)
        text = " ".join(text.split())

        word_count = len(text.split())
        content_length = len(text)
        html_length = len(html)
        text_to_html_ratio = content_length / html_length if html_length > 0 else 0

        is_low_quality = word_count < self.MIN_WORD_COUNT or text_to_html_ratio < self.MIN_TEXT_TO_HTML_RATIO

        is_massive_doc = content_length > self.MASSIVE_DOC_THRESHOLD

        if is_massive_doc and not is_low_quality:
            await self._route_to_stage4(url, url_hash, text, word_count, content_length)
            logger.info(f"Routed large doc ({content_length} chars) to Stage 4: {url[:80]}")

        keywords = []
        if not is_low_quality and not is_massive_doc:
            keywords = await self._extract_keywords_async(text, is_heavy)

        quality_score = self._calculate_quality_score(word_count, text_to_html_ratio)

        record = {
            "url": url or "",
            "url_hash": url_hash or "",
            "title": title or "",
            "word_count": word_count or 0,
            "content_length": content_length or 0,
            "html_length": html_length or 0,
            "text_to_html_ratio": (round(text_to_html_ratio, 3) if text_to_html_ratio else 0.0),
            "is_low_quality": is_low_quality if is_low_quality is not None else True,
            "is_massive_doc": is_massive_doc if is_massive_doc is not None else False,
            "quality_score": quality_score if quality_score is not None else 0.0,
            "text_content": text[:10000] if (not is_low_quality and text) else "",
            "keywords": (keywords if keywords else [""]),
            "has_error": False,
            "processed_at": datetime.now().isoformat(),
        }
        # Flag-gated. Off leaves the analysis row unchanged (#648).
        from src.stage2.intelligent_analyzer import events_json_field

        events = events_json_field(html)
        if events is not None:
            record["events"] = events
        return record

    async def _extract_keywords_async(self, text: str, is_heavy: bool) -> list[str]:
        if not text or len(text) < 50:
            return []

        try:
            loop = asyncio.get_running_loop()
            keywords = await loop.run_in_executor(None, self._extract_keywords_sync, text, is_heavy)
            return keywords
        except Exception as e:
            logger.warning(f"YAKE extraction failed: {e}")
            return []

    def _extract_keywords_sync(self, text: str, is_heavy: bool) -> list[str]:
        try:
            import yake

            max_keywords = 20 if is_heavy else 10

            kw_extractor = yake.KeywordExtractor(
                lan="en",
                n=3,
                dedupLim=0.9,
                top=max_keywords,
            )

            keywords = kw_extractor.extract_keywords(text[:5000])
            return [kw[0] for kw in keywords]

        except ImportError:
            logger.warning("YAKE not installed")
            return []
        except Exception as e:
            logger.warning(f"YAKE failed: {e}")
            return []

    def _calculate_quality_score(self, word_count: int, text_ratio: float) -> float:
        word_score = min(word_count / 1000, 0.6)
        ratio_score = min(text_ratio * 0.4, 0.4)
        return round(word_score + ratio_score, 3)

    # Full text up to this many chars rides on the stage4_large_docs row, so
    # Stage 4 summarizes what Stage 2 already extracted instead of re-fetching
    # the live URL (#320). Longer docs (or 0) leave it empty and Stage 4 fetches.
    STAGE4_INLINE_TEXT_MAX_CHARS = 2_000_000

    def _stage4_inline_text_limit(self) -> int:
        raw = os.environ.get("STAGE4_INLINE_TEXT_MAX_CHARS")
        try:
            return int(raw) if raw is not None else self.STAGE4_INLINE_TEXT_MAX_CHARS
        except ValueError:
            return self.STAGE4_INLINE_TEXT_MAX_CHARS

    async def _route_to_stage4(self, url: str, url_hash: str, text: str, word_count: int, content_length: int):
        limit = self._stage4_inline_text_limit()
        record = {
            "url": url,
            "url_hash": url_hash,
            "word_count": word_count,
            "content_length": content_length,
            "status": "pending",
            "queued_at": datetime.now().isoformat(),
            "schema_version": STAGE2_STAGE4.version,
            "text_content": text if text and 0 < len(text) <= limit else "",
            "content_type": "html",
        }

        try:
            self.delta.write("stage4_large_docs", [record], mode="append", async_write=True)
        except Exception as e:
            logger.error(f"Failed to route to Stage 4: {e}")

    def _route_pdf_to_stage4(self, url: str, url_hash: str) -> dict[str, Any]:
        record = {
            "url": url,
            "url_hash": url_hash,
            "word_count": 0,
            "content_length": 0,
            "status": "pending",
            "schema_version": STAGE2_STAGE4.version,
            "is_pdf": True,
            "queued_at": datetime.now().isoformat(),
        }

        self.delta.write("stage4_large_docs", [record], mode="append", async_write=True)

        return {
            "url": url or "",
            "url_hash": url_hash or "",
            "title": "PDF Document",
            "word_count": 0,
            "content_length": 0,
            "html_length": 0,
            "text_to_html_ratio": 0.0,
            "is_low_quality": True,
            "is_massive_doc": False,
            "quality_score": 0.0,
            "text_content": "",
            "keywords": [""],
            "is_pdf": True,
            "routed_to_stage4": True,
            "has_error": False,
            "processed_at": datetime.now().isoformat(),
        }

    def _minimal_record(self, url: str, url_hash: str, content_type: str) -> dict[str, Any]:
        return {
            "url": url or "",
            "url_hash": url_hash or "",
            "title": "Binary/Other Content",
            "content_type": content_type or "",
            "word_count": 0,
            "content_length": 0,
            "html_length": 0,
            "text_to_html_ratio": 0.0,
            "is_low_quality": True,
            "is_massive_doc": False,
            "quality_score": 0.0,
            "text_content": "",
            "keywords": [""],
            "has_error": False,
            "processed_at": datetime.now().isoformat(),
        }

    # -------------------------------------------------------- soft ban (#582)
    def _detector(self) -> SoftBanDetector:
        if getattr(self, "soft_ban", None) is None:
            self.soft_ban = SoftBanDetector()
        return self.soft_ban

    def _backoff(self) -> DomainBackoff:
        if getattr(self, "domain_backoff", None) is None:
            self.domain_backoff = DomainBackoff(stage="stage2")
        return self.domain_backoff

    @staticmethod
    async def _read_error_body(response: Any) -> str:
        try:
            raw = await response.content.read(65536)
            return str(raw.decode("utf-8", errors="replace"))
        except Exception:
            try:
                return str(await response.text())[:65536]
            except Exception:
                return ""

    def _soft_ban_record(self, url: str, url_hash: str, status: int, signature: str, domain: str) -> dict[str, Any]:
        """Quarantine a soft-ban response (stage2_errors) and feed the domain backoff."""
        count_soft_ban("stage2", signature)
        self._backoff().record(domain)
        logger.warning(f"[STAGE2] Soft ban ({signature}, HTTP {status}) for {url[:80]}; quarantined")
        return self._error_record(url, url_hash, status, f"{SOFT_BAN_PREFIX}{signature}")

    def _error_record(self, url: str, url_hash: str, error_code: int, error_msg: str) -> dict[str, Any]:
        return {
            "url": url or "",
            "url_hash": url_hash or "",
            "title": "Error",
            "has_error": True,
            "error_code": error_code or 0,
            "error_message": error_msg or "",
            "word_count": 0,
            "content_length": 0,
            "html_length": 0,
            "text_to_html_ratio": 0.0,
            "is_low_quality": True,
            "is_massive_doc": False,
            "quality_score": 0.0,
            "text_content": "",
            "keywords": [""],
            "processed_at": datetime.now().isoformat(),
        }

    def _log_error_to_postgres(
        self,
        url: str,
        error_type: str,
        error_message: str,
        http_status: int | None = None,
    ):
        """Export a per-URL error: Prometheus always, Postgres best effort (#586)."""
        record_error(
            self.postgres,
            stage="stage2",
            url=url,
            error_type=error_type,
            error_message=error_message,
            http_status_code=http_status,
        )

def _drain_requested(stage: str, done: int, total: int) -> bool:
    """SIGTERM/SIGINT seen: stop after the batch just flushed (#185, #325)."""
    from src.utils.graceful_shutdown import shutdown_requested

    if not shutdown_requested():
        return False
    logger.info(f"[{stage.upper()}] Shutdown requested: stopping after {done}/{total}; the rest stays pending")
    return True


DEFAULT_STAGE2_IDLE_SECONDS = 30.0
DEFAULT_STAGE2_ERROR_SLEEP_SECONDS = 10.0
# Half-width of the idle sleep. 15s puts replicas in [15, 45] instead of one 30s tick.
DEFAULT_STAGE2_POLL_JITTER_SECONDS = 15.0
# Longer than one poll so a peer with a stale pending snapshot cannot reclaim
# URLs this process is still holding. Same-owner refresh covers queue retries.
DEFAULT_STAGE2_CLAIM_LEASE_SECONDS = 900
STAGE2_CLAIM_PREFIX = "stage2:claim:"


def _configured_non_negative(env_name: str, *keys: str, default: float, config: Any = None) -> float:
    """Env, then optional config keys, then ``default``. Negative or junk falls through."""
    candidates: list[Any] = [os.getenv(env_name)]
    try:
        cfg = config if config is not None else get_config()
        candidates.extend(cfg.get(key) for key in keys)
    except Exception:
        pass
    for raw in candidates:
        if raw is None or raw == "":
            continue
        try:
            parsed = float(raw)
        except (TypeError, ValueError):
            logger.warning(f"[STAGE2] Ignoring invalid {env_name} value {raw!r}")
            continue
        if parsed < 0:
            logger.warning(f"[STAGE2] Ignoring negative {env_name} value {raw!r}")
            continue
        return parsed
    return default


def stage2_poll_jitter_seconds(config: Any = None) -> float:
    """Idle-sleep jitter half-width in seconds (#235). ``0`` keeps a fixed sleep.

    Precedence: ``STAGE2_POLL_JITTER_SECONDS`` > ``stage2.poll_jitter_seconds`` >
    ``stages.stage2.poll_jitter_seconds`` > 15. No config.yml key is required.
    """
    return _configured_non_negative(
        "STAGE2_POLL_JITTER_SECONDS",
        "stage2.poll_jitter_seconds",
        "stages.stage2.poll_jitter_seconds",
        default=DEFAULT_STAGE2_POLL_JITTER_SECONDS,
        config=config,
    )


def stage2_claim_lease_seconds(config: Any = None) -> int:
    """TTL for a pending-URL lease. Values under 1 second keep the default."""
    raw = _configured_non_negative(
        "STAGE2_CLAIM_LEASE_SECONDS",
        "stage2.claim_lease_seconds",
        "stages.stage2.claim_lease_seconds",
        default=float(DEFAULT_STAGE2_CLAIM_LEASE_SECONDS),
        config=config,
    )
    if raw < 1:
        return DEFAULT_STAGE2_CLAIM_LEASE_SECONDS
    return int(raw)


def _jittered_idle_with_draw(base: float, jitter: float, draw: float) -> float:
    """The jitter formula given the uniform ``draw`` in [0, 1) (shared with the Rust port)."""
    if jitter <= 0:
        return max(0.0, base)
    return max(0.0, base - jitter + draw * (jitter * 2.0))


def jittered_idle_seconds(base: float, jitter: float) -> float:
    """Uniform sleep in ``[base - jitter, base + jitter]``, never below 0.

    Rust behind STAGE2_RUST_JITTER_RULES (default off). The draw is taken here, and only when the jitter is not
    ``<= 0``, so the random stream is the same with the flag on or off.
    """
    base = float(base)
    jitter = float(jitter)
    draw = 0.0 if jitter <= 0 else random.random()
    if rust_jitter_rules.enabled():
        return rust_jitter_rules.jittered(base, jitter, draw)
    return _jittered_idle_with_draw(base, jitter, draw)


def _claim_token_py(url: str, url_hash: str | None = "") -> str:
    return url_hash.strip() if isinstance(url_hash, str) and url_hash.strip() else url


def _claim_token(url: str, url_hash: str | None = "") -> str:
    """Stripped url_hash, else the URL (Rust behind STAGE2_RUST_CLAIM_RULES, default off; non-ASCII stays Python)."""
    if rust_claim_rules.enabled() and isinstance(url, str) and (url_hash is None or isinstance(url_hash, str)):
        token = rust_claim_rules.claim_token(url, url_hash)
        if token is not None:
            return token
    return _claim_token_py(url, url_hash)


def stage2_claim_key(url: str, url_hash: str = "") -> str:
    """Lease key for one pending URL. Not a seen-set and not ``cbstate:`` / ``cbfail:``."""
    return f"{STAGE2_CLAIM_PREFIX}{_claim_token(url, url_hash)}"


def _lease_claim(client: Any, key: str, owner: str, ttl: int) -> bool:
    """``SET key owner NX EX ttl``. The same owner may refresh; anyone else waits."""
    try:
        acquired = client.set(key, owner, nx=True, ex=int(ttl))
    except Exception as exc:
        # SET NX EX failed. Do not analyze; another replica must not proceed either.
        logger.warning(f"[STAGE2] Batch claim unavailable ({exc}); leaving {key} unanalyzed")
        return False
    if acquired:
        return True
    try:
        current = client.get(key)
    except Exception as exc:
        logger.warning(f"[STAGE2] Batch claim read failed ({exc}); leaving {key} to the other replica")
        return False
    if isinstance(current, bytes):
        current = current.decode("utf-8", errors="replace")
    if current != owner:
        return False
    try:
        client.expire(key, int(ttl))
    except Exception:
        try:
            client.set(key, owner, ex=int(ttl))
        except Exception as exc:
            logger.warning(f"[STAGE2] Could not refresh lease {key} ({exc})")
    return True


def open_stage2_claim_redis() -> Any:
    """Redis client for the batch lease, or None when Redis is down (#235).

    ``REDIS_HOST`` defaults to localhost, so a connection error is the down
    path, not an unconfigured single-process path. The caller must not analyze
    a batch it could not lease. Does not read or publish ``REDIS_URL``.
    """
    try:
        from src.utils.redis import get_redis

        return get_redis().client
    except Exception as exc:
        logger.warning(f"[STAGE2] Redis lease unavailable ({exc}); pending URLs will not be analyzed")
        return None


async def run_stage2_worker(shutdown=None):
    from src.core.pipeline_contract import log_contract_drift
    from src.utils.graceful_shutdown import worker_shutdown

    log_contract_drift()
    logger.info("Stage 2 Worker starting in continuous mode...")

    max_concurrent, batch_size = stage_worker_settings(2, 50, 100)
    logger.info("Stage 2 Worker concurrency=%d batch_size=%d", max_concurrent, batch_size)
    claim_redis = open_stage2_claim_redis()

    async def run_once():
        worker = Stage2Worker(max_concurrent=max_concurrent, batch_size=batch_size)
        worker._claim_redis = claim_redis
        await worker.run()

    # Same drain contract as run_drain_loop (#185, #325). Idle sleep is jittered
    # each cycle so replicas do not poll on one 30s tick (#235). Error backoff
    # stays a fixed 10s and is not part of the poll jitter.
    if shutdown is None:
        shutdown = worker_shutdown("stage2")
    else:
        shutdown.begin_drain()
    try:
        while not shutdown.requested:
            try:
                await run_once()
            except KeyboardInterrupt:  # handlers not installed (non-main thread)
                logger.info("[stage2] Worker shutting down...")
                break
            except Exception as e:
                logger.error(f"[stage2] Error in worker loop: {e}")
                if await shutdown.sleep(DEFAULT_STAGE2_ERROR_SLEEP_SECONDS):
                    break
                continue
            if shutdown.requested:
                break
            jitter = stage2_poll_jitter_seconds()
            wait = jittered_idle_seconds(DEFAULT_STAGE2_IDLE_SECONDS, jitter)
            logger.info(
                f"[stage2] Waiting {wait:.2f} seconds before next check "
                f"(base {DEFAULT_STAGE2_IDLE_SECONDS:.0f}s, jitter ±{jitter:.0f}s)..."
            )
            if await shutdown.sleep(wait):
                break
    finally:
        shutdown.end_drain()
    logger.info(f"[stage2] Worker stopped ({shutdown.reason or 'loop ended'})")

if __name__ == "__main__":
    from src.utils.worker_metrics import start_worker_metrics_server

    start_worker_metrics_server("stage2")  # #789
    asyncio.run(run_stage2_worker())
