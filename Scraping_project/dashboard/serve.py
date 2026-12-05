#!/usr/bin/env python3
"""
Pipeline Control Center - Dashboard Server

Serves the ops Control Center on port 8080. It is not Grafana.

Documented Grafana origins (COMPOSE.md / root README), one pair for both
this banner and the page chrome (#947):
- Monitoring profile (python start.py): http://localhost:3000
- Observability pack: http://127.0.0.1:3001

Purpose:
- Real-time operational monitoring
- Pipeline stage visualization
- System health checks
- Activity logging

Grafana is analytics (history, queries, alerts), on the URLs above.
"""

import argparse
import base64
import hmac
import http.server
import json
import math
import os
import socket
import socketserver
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit, urlunsplit

# #735: loopback by default. Containers/LAN must opt in explicitly
# (CC_HOST=0.0.0.0 or --host 0.0.0.0), which prints a warning.
DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8080
PORT = DEFAULT_PORT  # kept for backwards compatibility
# #947: same strings as the Control Center chrome. Monitoring-profile Grafana
# is the product URL (root README, start.py, COMPOSE.md). The pack is the other.
GRAFANA_MONITORING_URL = "http://localhost:3000"
GRAFANA_PACK_URL = "http://127.0.0.1:3001"
WILDCARD_HOSTS = frozenset({"", "0.0.0.0", "::", "[::]"})
DASHBOARD_DIR = Path(__file__).parent
# #721/#990: only these static types are served. Backups, docs, source, and
# other extensions are 404 so a guessed path cannot read them.
ALLOWED_SUFFIXES = frozenset({".html", ".js", ".css", ".svg", ".png", ".ico", ".map"})
DENIED_DIRS = frozenset({"tests", "__pycache__", "node_modules"})

# #245: enforcing CSP. index.html has no inline <script> (feature flags live in
# features.js); inline style attributes remain, hence style-src 'unsafe-inline'.
# Chart.js loads from jsDelivr. Accessibility audit mode (#950) may also load
# axe-core from that host when an operator turns it on; the page still audits
# with built-in checks if that script is blocked. connect-src is same-origin:
# metrics go through /api/metrics (#400). Extra origins (e.g. a cross-origin
# ?metrics= URL) must be allowed explicitly with CC_CONNECT_SRC.
CSP_BASE = {
    "default-src": "'self'",
    "script-src": "'self' https://cdn.jsdelivr.net",
    # #1005: optional shell service worker (dashboard/sw.js) is same-origin only.
    "worker-src": "'self'",
    "style-src": "'self' 'unsafe-inline'",
    "img-src": "'self' data:",
    "font-src": "'self'",
    "connect-src": "'self'",
    "object-src": "'none'",
    "base-uri": "'none'",
    "form-action": "'none'",
    "frame-ancestors": "'none'",
}
SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=(), payment=(), usb=()",
    "Cross-Origin-Opener-Policy": "same-origin",
}

# #969: HTML, the generated version script, and /api/* stay uncached. Other CSS/JS/
# images/fonts are reusable across a refresh. A content hash in the file name
# (app.a1b2c3d4.js) or ?v= / ?ver= / ?version= / ?hash= is immutable for a year.
NO_STORE = "no-cache, no-store, must-revalidate"
SHORT_CACHE = "public, max-age=300"
IMMUTABLE_CACHE = "public, max-age=31536000, immutable"
_CACHEABLE_SUFFIXES = frozenset({
    ".js", ".css", ".map", ".png", ".svg", ".ico", ".jpg", ".jpeg",
    ".gif", ".webp", ".woff", ".woff2",
})
_VERSION_QUERY_KEYS = frozenset({"v", "ver", "version", "hash"})
_HASH_SPLIT = ".-_"

# #400: Prometheus-format metrics are fetched server-side, so the browser only
# talks to this origin.
DEFAULT_METRICS_UPSTREAM = "http://127.0.0.1:9090/metrics"
# Grafana home, not a dashboard UID. /d/<uid> is trimmed so a missing JSON
# still opens the root (#1040, #157).
DEFAULT_GRAFANA_URL = "http://localhost:3000/"
UPSTREAM_MAX_BYTES = 8 * 1024 * 1024
# #401: Redis keys whose depth is shown on the System tab. js_spider:priority_queue
# is the only Redis-backed work queue (stage 2-4 queues are Delta tables / Kafka).
DEFAULT_QUEUE_KEYS = ("js_spider:priority_queue",)
_LENGTH_OPS = {"list": "llen", "zset": "zcard", "set": "scard", "stream": "xlen", "hash": "hlen"}
# #404: first-run wizard. The completion flag sits under data/config/ so it survives
# restarts; start.py reads the same path to decide whether to point operators here.
FIRST_RUN_FLAG = DASHBOARD_DIR.parent / "data" / "config" / "first_run.json"
SAMPLE_SEED_FILE = DASHBOARD_DIR.parent / "data" / "raw" / "uconn_urls.csv"
CLI_PATH = DASHBOARD_DIR.parent / "cli.py"
SAMPLE_SEED_COUNT = 5
SAMPLE_SEED_TIMEOUT = 120
DEFAULT_PROMETHEUS_HEALTH_URL = "http://127.0.0.1:9090/-/healthy"


def grafana_base_url(env=None) -> str:
    """CC_GRAFANA_URL, else Grafana home. http(s) only; no userinfo, query, or fragment.

    A ``/d/<uid>`` path is cut back to the base (subpath installs keep the
    prefix) so the System Health card does not depend on dashboard JSON.
    """
    env = os.environ if env is None else env
    raw = (env.get("CC_GRAFANA_URL") or "").strip()
    return _clean_grafana_url(raw) or DEFAULT_GRAFANA_URL


def alert_webhook_url(env=None) -> str | None:
    """ALERT_WEBHOOK_URL when it is an http(s) URL with no userinfo, else None (#426)."""
    env = os.environ if env is None else env
    raw = (env.get("ALERT_WEBHOOK_URL") or "").strip()
    if not raw or any(c.isspace() or ord(c) < 32 for c in raw):
        return None
    try:
        parts = urlsplit(raw)
        _ = parts.port
    except ValueError:
        return None
    if parts.scheme not in ("http", "https") or not parts.hostname:
        return None
    if parts.username is not None or parts.password is not None:
        return None
    return raw


def _clean_grafana_url(raw: str) -> str:
    if not raw or any(c.isspace() or ord(c) < 32 or c == "\\" for c in raw):
        return ""
    try:
        parts = urlsplit(raw)
        port = parts.port
    except ValueError:
        return ""
    if parts.scheme not in ("http", "https") or not parts.hostname:
        return ""
    if parts.username is not None or parts.password is not None or port == 0:
        return ""
    segments = [s for s in parts.path.split("/") if s and s not in (".", "..")]
    if "d" in segments:
        dash = segments.index("d")
        if dash + 1 < len(segments):
            segments = segments[:dash]
    path = ("/" + "/".join(segments) + "/") if segments else "/"
    return urlunsplit((parts.scheme, parts.netloc, path, "", ""))


def build_csp(env=None) -> str:
    """Enforcing CSP; CC_CONNECT_SRC adds space/comma separated http(s) origins."""
    env = os.environ if env is None else env
    directives = dict(CSP_BASE)
    extra = [o for o in env.get("CC_CONNECT_SRC", "").replace(",", " ").split()
             if o.startswith(("http://", "https://")) and not any(c in o for c in ";'\"")]
    if extra:
        directives["connect-src"] += " " + " ".join(extra)
    return "; ".join(f"{k} {v}" for k, v in directives.items())


def _env_float(env, name: str, default: float) -> float:
    try:
        value = float(env.get(name, default))
    except (TypeError, ValueError):
        raise SystemExit(f"invalid {name}: {env.get(name)!r}") from None
    if value < 0 or math.isnan(value):
        raise SystemExit(f"invalid {name}: {env.get(name)!r}")
    return value


class AuthGate:
    """Optional auth (#189/#455). Off unless CC_AUTH_TOKEN or CC_BASIC_AUTH is set.

    * ``CC_BASIC_AUTH=user:password``: browser login prompt (HTTP Basic).
    * ``CC_AUTH_TOKEN=<secret>``: ``Authorization: Bearer <secret>`` for scripts,
      or as the Basic password with any user name.
    Comparisons are constant-time. This is a shared-secret gate for LAN demos,
    not an identity provider: put real deployments behind an authenticating proxy.
    """

    def __init__(self, token: str = "", basic: str = ""):
        self.token = token or ""
        user, sep, password = (basic or "").partition(":")
        if basic and (not sep or not user or not password):
            raise SystemExit("CC_BASIC_AUTH must be user:password")
        self.basic = (user, password) if basic else None

    @classmethod
    def from_env(cls, env=None) -> "AuthGate":
        env = os.environ if env is None else env
        return cls(env.get("CC_AUTH_TOKEN", ""), env.get("CC_BASIC_AUTH", ""))

    @property
    def enabled(self) -> bool:
        return bool(self.token or self.basic)

    @staticmethod
    def _eq(a: str, b: str) -> bool:
        return hmac.compare_digest(a.encode("utf-8"), b.encode("utf-8"))

    def allows(self, header: str | None) -> bool:
        if not self.enabled:
            return True
        scheme, _, value = (header or "").partition(" ")
        scheme, value = scheme.lower(), value.strip()
        if scheme == "bearer" and self.token:
            return self._eq(value, self.token)
        if scheme == "basic":
            try:
                user, _, password = base64.b64decode(value, validate=True).decode("utf-8").partition(":")
            except (ValueError, UnicodeDecodeError):
                return False
            ok = False
            if self.basic:
                ok = self._eq(user, self.basic[0]) & self._eq(password, self.basic[1])
            if self.token:
                ok = ok | self._eq(password, self.token)
            return ok
        return False


class RateLimiter:
    """Per-client token bucket (#257): CC_RATE_LIMIT req/min, CC_RATE_BURST burst; 0 disables."""

    MAX_CLIENTS = 10_000

    def __init__(self, per_minute: float = 600, burst: float = 120, clock=time.monotonic):
        self.rate = per_minute / 60.0
        self.burst = max(1.0, burst)
        self.clock = clock
        self._buckets: dict[str, tuple[float, float]] = {}
        self._lock = threading.Lock()

    @classmethod
    def from_env(cls, env=None) -> "RateLimiter":
        env = os.environ if env is None else env
        return cls(_env_float(env, "CC_RATE_LIMIT", 600), _env_float(env, "CC_RATE_BURST", 120))

    @property
    def enabled(self) -> bool:
        return self.rate > 0

    def check(self, client: str) -> tuple[bool, float, int]:
        """(allowed, retry_after_seconds, remaining_tokens)."""
        if not self.enabled:
            return True, 0.0, 0
        now = self.clock()
        with self._lock:
            tokens, last = self._buckets.get(client, (self.burst, now))
            tokens = min(self.burst, tokens + (now - last) * self.rate)
            if tokens >= 1:
                tokens -= 1
                allowed, retry = True, 0.0
            else:
                allowed, retry = False, (1 - tokens) / self.rate
            if client not in self._buckets and len(self._buckets) >= self.MAX_CLIENTS:
                cutoff = now - self.burst / self.rate  # idle long enough to be full again
                self._buckets = {k: v for k, v in self._buckets.items() if v[1] > cutoff}
            self._buckets[client] = (tokens, now)
            return allowed, retry, int(tokens)


def parse_cors_origins(env=None) -> tuple[str, ...]:
    """CC_CORS_ORIGINS: comma list of exact origins, or '*' (local dev only). Default: none."""
    env = os.environ if env is None else env
    return tuple(o.strip().rstrip("/") for o in env.get("CC_CORS_ORIGINS", "").split(",") if o.strip())


def fetch_upstream(url: str, timeout: float = 4.0, opener=urllib.request.urlopen) -> bytes:
    """GET an http(s) URL with a size cap; raises on non-2xx or transport errors."""
    if urlsplit(url).scheme not in ("http", "https"):
        raise ValueError(f"METRICS_UPSTREAM must be http(s): {url!r}")
    req = urllib.request.Request(url, headers={"Accept": "text/plain"})
    with opener(req, timeout=timeout) as resp:  # nosec B310 - scheme checked above
        body = resp.read(UPSTREAM_MAX_BYTES + 1)
    if len(body) > UPSTREAM_MAX_BYTES:
        raise ValueError("upstream response too large")
    return body


def _redis_from_env(env=None):
    """Client from REDIS_URL, else REDIS_HOST/PORT/DB/PASSWORD (short timeouts)."""
    import redis  # lazy: the static dashboard works without the package

    env = os.environ if env is None else env
    opts = {"socket_timeout": 2, "socket_connect_timeout": 2, "decode_responses": True}
    if env.get("REDIS_URL"):
        return redis.Redis.from_url(env["REDIS_URL"], **opts)
    return redis.Redis(host=env.get("REDIS_HOST", "localhost"), port=int(env.get("REDIS_PORT", 6379)),
                       db=int(env.get("REDIS_DB", 0)), password=env.get("REDIS_PASSWORD") or None, **opts)


def queue_keys(env=None) -> tuple[str, ...]:
    env = os.environ if env is None else env
    raw = env.get("CC_QUEUE_KEYS")
    if raw is None:
        return DEFAULT_QUEUE_KEYS
    return tuple(k.strip() for k in raw.split(",") if k.strip())


def _filename_has_hash(name: str) -> bool:
    """True when a bundler token in the stem is 8+ hex digits (app.a1b2c3d4.js)."""
    stem = Path(name).stem
    token: list[str] = []
    tokens: list[str] = []
    for ch in stem:
        if ch in _HASH_SPLIT:
            if token:
                tokens.append("".join(token))
                token = []
        else:
            token.append(ch)
    if token:
        tokens.append("".join(token))
    hexdigits = set("0123456789abcdef")
    return any(len(part) >= 8 and set(part.lower()) <= hexdigits for part in tokens)


def _versioned_query(query: str) -> bool:
    for key, values in parse_qs(query, keep_blank_values=True).items():
        if key.lower() in _VERSION_QUERY_KEYS and any(v.strip() for v in values):
            return True
    return False


def cache_control_for(url_path: str) -> str:
    """Cache-Control for one dashboard URL. Does not apply to error responses."""
    split = urlsplit(url_path or "/")
    path = split.path or "/"
    if path == "/":
        path = "/index.html"
    name = path.rsplit("/", 1)[-1]
    suffix = Path(name).suffix.lower()
    if path.startswith("/api/") or suffix == ".html" or name == "version.js" or suffix not in _CACHEABLE_SUFFIXES:
        return NO_STORE
    if _versioned_query(split.query) or _filename_has_hash(name):
        return IMMUTABLE_CACHE
    return SHORT_CACHE


def queue_depths(client, keys) -> list[dict]:
    """Type-aware depth per key (LLEN/ZCARD/SCARD/XLEN/HLEN); a missing key is 0."""
    out = []
    for key in keys:
        kind = client.type(key)
        kind = kind.decode() if isinstance(kind, bytes) else str(kind)
        op = _LENGTH_OPS.get(kind)
        depth = int(getattr(client, op)(key)) if op else 0
        out.append({"key": key, "type": kind, "depth": depth})
    return out


# #656 (opt-in): live metrics over Server-Sent Events. Off unless CC_SSE is set,
# so the default server opens no long-lived threads. Each open stream holds one
# request thread; CC_SSE_MAX caps them and SSE_MAX_LIFETIME_S ends a stream so
# EventSource reconnects and the count is re-checked.
SSE_MAX_LIFETIME_S = 600.0
_SSE_LOCK = threading.Lock()
_sse_open = 0


def sse_enabled_from_env(env) -> bool:
    return str(env.get("CC_SSE", "")).strip().lower() in ("1", "on", "true", "yes")


def sse_interval_from_env(env) -> float:
    return min(max(_env_float(env, "CC_SSE_INTERVAL", 2.0), 0.5), 60.0)


def sse_max_from_env(env) -> int:
    try:
        n = int(env.get("CC_SSE_MAX", 8))
    except (TypeError, ValueError):
        raise SystemExit(f"invalid CC_SSE_MAX: {env.get('CC_SSE_MAX')!r}") from None
    if n < 1:
        raise SystemExit(f"invalid CC_SSE_MAX: {env.get('CC_SSE_MAX')!r}")
    return min(n, 1000)


def _sse_acquire(limit: int) -> bool:
    global _sse_open
    with _SSE_LOCK:
        if _sse_open >= limit:
            return False
        _sse_open += 1
        return True


def _sse_release() -> None:
    global _sse_open
    with _SSE_LOCK:
        _sse_open = max(0, _sse_open - 1)


class DashboardHandler(http.server.SimpleHTTPRequestHandler):
    """Custom request handler for dashboard files."""

    root: Path = DASHBOARD_DIR
    error_message_format = "<!DOCTYPE html><title>%(code)d</title><p>%(code)d %(message)s</p>\n"
    # Built once per process from the environment; tests swap these on a subclass.
    auth: AuthGate | None = None
    limiter: RateLimiter | None = None
    cors_origins: tuple[str, ...] | None = None
    csp: str | None = None
    metrics_upstream: str | None = None
    upstream_timeout: float = 4.0
    redis_factory = staticmethod(_redis_from_env)
    queue_keys: tuple[str, ...] | None = None
    grafana_url: str | None = None
    alert_webhook: str | None = None
    sse_enabled: bool = False
    sse_interval: float = 2.0
    sse_max: int = 8

    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(self.root), **kwargs)

    # ---- configuration (lazy so importing the module never reads env) ----
    @classmethod
    def configure(cls, env=None) -> None:
        env = os.environ if env is None else env
        cls.auth = AuthGate.from_env(env)
        cls.limiter = RateLimiter.from_env(env)
        cls.cors_origins = parse_cors_origins(env)
        cls.csp = build_csp(env)
        cls.metrics_upstream = env.get("METRICS_UPSTREAM", DEFAULT_METRICS_UPSTREAM)
        cls.upstream_timeout = _env_float(env, "CC_UPSTREAM_TIMEOUT", 4.0) or 4.0
        cls.queue_keys = queue_keys(env)
        cls.grafana_url = grafana_base_url(env)
        cls.alert_webhook = alert_webhook_url(env)
        cls.sse_enabled = sse_enabled_from_env(env)
        cls.sse_interval = sse_interval_from_env(env)
        cls.sse_max = sse_max_from_env(env)

    def _cfg(self):
        if self.auth is None:
            type(self).configure()

    def list_directory(self, path):  # noqa: ARG002 - no directory listings (#721/#990)
        self.send_error(404, "Not Found")
        return None

    def _is_servable(self, url_path: str) -> bool:
        # Decode first so %2Esecret.html is still a dotfile (#990).
        raw = url_path.split("?", 1)[0].split("#", 1)[0]
        try:
            decoded = unquote(raw, errors="strict")
        except UnicodeDecodeError:
            return False
        if "\x00" in decoded:
            return False
        parts = [p for p in decoded.split("/") if p]
        if not parts:
            return True  # "/" is rewritten to /index.html
        if any(p.startswith(".") or p in DENIED_DIRS for p in parts):
            return False
        return Path(parts[-1]).suffix.lower() in ALLOWED_SUFFIXES

    def guess_type(self, path):
        # #944: nosniff is on, and .svg is absent from SimpleHTTPRequestHandler.extensions_map.
        if Path(str(path)).suffix.lower() == ".svg":
            return "image/svg+xml"
        return super().guess_type(path)

    def send_head(self):
        if not self._is_servable(self.path):
            self.send_error(404, "Not Found")
            return None
        return super().send_head()

    def send_response(self, code, message=None):
        # A 404/401 must not be stored as if it were a fingerprinted asset (#969).
        self._status_code = int(code)
        super().send_response(code, message)

    def end_headers(self):
        self._cfg()
        origin = (self.headers.get("Origin") or "").rstrip("/") if self.headers else ""
        if "*" in (self.cors_origins or ()):
            self.send_header("Access-Control-Allow-Origin", "*")
        elif origin and origin in (self.cors_origins or ()):
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Vary", "Origin")
        if self.cors_origins:
            self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
            self.send_header("Access-Control-Allow-Headers", "Authorization, Content-Type")
        code = getattr(self, "_status_code", 200)
        if code >= 400 or getattr(self, "command", "") == "OPTIONS":
            cache = NO_STORE
        else:
            cache = cache_control_for(getattr(self, "path", "/") or "/")
        self.send_header("Cache-Control", cache)
        self.send_header("Content-Security-Policy", self.csp or build_csp({}))
        for name, value in SECURITY_HEADERS.items():
            self.send_header(name, value)
        super().end_headers()

    # ---- guards ----
    def _guard(self) -> bool:
        """Rate limit, then auth. False means a response was already sent."""
        self._cfg()
        assert self.limiter is not None and self.auth is not None
        allowed, retry, remaining = self.limiter.check(self.client_address[0])
        if not allowed:
            body = b"Too Many Requests\n"
            self.send_response(429)
            self.send_header("Retry-After", str(max(1, math.ceil(retry))))
            self.send_header("RateLimit-Remaining", "0")
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return False
        if not self.auth.allows(self.headers.get("Authorization")):
            body = b"Authentication required\n"
            self.send_response(401)
            if self.auth.basic or self.auth.token:
                self.send_header("WWW-Authenticate", 'Basic realm="Pipeline Control Center", charset="UTF-8"')
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return False
        return True

    def _send_bytes(self, status: int, body: bytes, ctype: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _send_json(self, status: int, payload: dict) -> None:
        self._send_bytes(status, json.dumps(payload).encode("utf-8"), "application/json; charset=utf-8")

    # ---- API ----
    def _api_metrics(self) -> None:
        try:
            body = fetch_upstream(self.metrics_upstream or DEFAULT_METRICS_UPSTREAM, self.upstream_timeout)
        except (OSError, ValueError, urllib.error.URLError) as e:
            self._send_json(502, {"ok": False, "error": f"metrics upstream unavailable: {type(e).__name__}"})
            return
        self._send_bytes(200, body, "text/plain; version=0.0.4; charset=utf-8")

    def _api_metrics_stream(self) -> None:
        if not self.sse_enabled:
            self._send_bytes(404, b"Live metrics stream is off (set CC_SSE=1)\n", "text/plain; charset=utf-8")
            return
        if not _sse_acquire(self.sse_max):
            self._send_bytes(503, b"Too many live metrics streams\n", "text/plain; charset=utf-8")
            return
        try:
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            deadline = time.monotonic() + SSE_MAX_LIFETIME_S
            while time.monotonic() < deadline:
                try:
                    body = fetch_upstream(self.metrics_upstream or DEFAULT_METRICS_UPSTREAM, self.upstream_timeout)
                    event, data = "metrics", body.decode("utf-8", "replace")
                except (OSError, ValueError, urllib.error.URLError) as e:
                    event, data = "upstream", type(e).__name__
                self.wfile.write(f"event: {event}\ndata: {json.dumps(data)}\n\n".encode("utf-8"))
                self.wfile.flush()
                time.sleep(self.sse_interval)
        except OSError:
            pass  # client went away; EventSource reconnects on its own
        finally:
            _sse_release()

    def _api_health(self) -> None:
        try:
            fetch_upstream(self.metrics_upstream or DEFAULT_METRICS_UPSTREAM, self.upstream_timeout)
            metrics = {"ok": True}
        except (OSError, ValueError, urllib.error.URLError) as e:
            metrics = {"ok": False, "error": type(e).__name__}
        self._send_json(200, {"ok": True, "metrics_upstream": metrics})

    def _api_queues(self) -> None:
        keys = self.queue_keys if self.queue_keys is not None else DEFAULT_QUEUE_KEYS
        try:
            client = self.redis_factory()
            client.ping()
            queues = queue_depths(client, keys)
        except ImportError:
            self._send_json(503, {"ok": False, "error": "redis package not installed"})
            return
        except Exception as e:  # connection refused, auth, timeout: never report fake zeros
            self._send_json(503, {"ok": False, "error": f"redis unavailable: {type(e).__name__}"})
            return
        self._send_json(200, {"ok": True, "queues": queues, "checked_at": time.time()})

    def _api_alert_test(self) -> None:
        # #426: a JSON content type is required. A cross-site form post cannot set it
        # without a CORS preflight, so it cannot fire this request.
        if not (self.headers.get("Content-Type") or "").lower().startswith("application/json"):
            self._send_json(415, {"ok": False, "error": "send Content-Type: application/json"})
            return
        if not self.alert_webhook:
            self._send_json(409, {"ok": False, "error": "no webhook URL configured (ALERT_WEBHOOK_URL)"})
            return
        payload = {
            "event": "job.test",
            "job": "test-notification",
            "stage": "none",
            "last_error": None,
            "sent_at": datetime.now().astimezone().isoformat(),
            "text": "Test notification from the Pipeline Control Center",
        }
        request = urllib.request.Request(
            self.alert_webhook,
            data=json.dumps(payload).encode("utf-8"),
            method="POST",
            headers={"Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(request, timeout=self.upstream_timeout) as response:
                status = response.status
        except Exception as e:  # DNS, refused, timeout, HTTP error status: report the class only
            self._send_json(502, {"ok": False, "error": f"webhook unavailable: {type(e).__name__}"})
            return
        delivered = 200 <= status < 300
        self._send_json(200 if delivered else 502, {"ok": delivered, "status": status})

    API_ROUTES = {"/api/metrics": "_api_metrics", "/api/health": "_api_health", "/api/queues": "_api_queues",
                  "/api/first-run": "_api_first_run",
                  "/api/metrics/stream": "_api_metrics_stream"}

    # #404: first-run wizard state and actions.
    first_run_flag = FIRST_RUN_FLAG
    seed_file = SAMPLE_SEED_FILE
    cli_path = CLI_PATH

    @staticmethod
    def _probe_http(url: str) -> tuple[bool, str]:
        try:
            with urllib.request.urlopen(url, timeout=2) as resp:  # noqa: S310 - operator-configured URL
                return 200 <= resp.status < 300, f"HTTP {resp.status}"
        except (OSError, ValueError) as e:
            return False, type(e).__name__

    def _first_run_checks(self) -> list[dict]:
        checks = []
        try:
            self.redis_factory().ping()
            checks.append({"name": "redis", "ok": True, "detail": "PING ok"})
        except Exception as e:  # missing package, refused, auth: report, never raise
            checks.append({"name": "redis", "ok": False, "detail": type(e).__name__})
        host = os.environ.get("POSTGRES_HOST", "localhost")
        try:
            port = int(os.environ.get("POSTGRES_PORT", 5432))
            with socket.create_connection((host, port), timeout=2):
                checks.append({"name": "postgres", "ok": True, "detail": f"{host}:{port} accepting connections"})
        except (OSError, ValueError) as e:
            checks.append({"name": "postgres", "ok": False, "detail": type(e).__name__})
        data_dir = DASHBOARD_DIR.parent / "data"
        writable = data_dir.is_dir() and os.access(data_dir, os.W_OK)
        checks.append({"name": "delta", "ok": writable,
                       "detail": "data/ writable" if writable else "data/ missing or read-only"})
        grafana = self.grafana_url or grafana_base_url()
        ok, detail = self._probe_http(grafana.rstrip("/") + "/api/health")
        checks.append({"name": "grafana", "ok": ok, "detail": detail})
        prom = os.environ.get("PROMETHEUS_HEALTH_URL", DEFAULT_PROMETHEUS_HEALTH_URL)
        ok, detail = self._probe_http(prom)
        checks.append({"name": "prometheus", "ok": ok, "detail": detail})
        return checks

    def _api_first_run(self) -> None:
        self._send_json(200, {
            "ok": True,
            "completed": self.first_run_flag.exists(),
            "checks": self._first_run_checks(),
            "sample_seed_count": SAMPLE_SEED_COUNT,
        })

    def _require_json_post(self) -> bool:
        # A JSON Content-Type is not a "simple" request, so a cross-site page cannot
        # trigger these POSTs without a CORS preflight that the origin check denies.
        if (self.headers.get("Content-Type") or "").split(";")[0].strip() != "application/json":
            self._send_json(415, {"ok": False, "error": "Content-Type must be application/json"})
            return False
        return True

    def _api_first_run_complete(self) -> None:
        if not self._require_json_post():
            return
        self.first_run_flag.parent.mkdir(parents=True, exist_ok=True)
        self.first_run_flag.write_text(json.dumps({"completed_at": time.time()}) + "\n", encoding="utf-8")
        self._send_json(200, {"ok": True, "completed": True})

    def _api_first_run_sample_seeds(self) -> None:
        if not self._require_json_post():
            return
        try:
            urls = [line.strip() for line in self.seed_file.read_text(encoding="utf-8").splitlines()]
        except OSError as e:
            self._send_json(500, {"ok": False, "error": f"seed file unreadable: {type(e).__name__}"})
            return
        sample = [u for u in urls if u.startswith(("http://", "https://"))][:SAMPLE_SEED_COUNT]
        added, failed = 0, []
        for url in sample:
            # Same path as `python cli.py seeds add`; argv is a list, never a shell string.
            cmd = [sys.executable, str(self.cli_path), "seeds", "add", url,
                   "--note", "first-run sample", "--actor", "first-run"]
            try:
                done = subprocess.run(cmd, capture_output=True, text=True, timeout=SAMPLE_SEED_TIMEOUT, check=False)
            except (OSError, subprocess.SubprocessError) as e:
                failed.append({"url": url, "error": type(e).__name__})
                continue
            if done.returncode == 0:
                added += 1
            else:
                failed.append({"url": url, "error": (done.stderr or "").strip()[-200:] or f"exit {done.returncode}"})
        self._send_json(200 if not failed else 207, {"ok": not failed, "added": added, "failed": failed})

    POST_ROUTES = {"/api/alerts/test": "_api_alert_test",
                   "/api/first-run/complete": "_api_first_run_complete",
                   "/api/first-run/sample-seeds": "_api_first_run_sample_seeds"}

    def do_OPTIONS(self):
        self._cfg()
        if not self._guard_rate_only():
            return
        self.send_response(204)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def _guard_rate_only(self) -> bool:
        assert self.limiter is not None
        allowed, retry, _ = self.limiter.check(self.client_address[0])
        if allowed:
            return True
        self.send_response(429)
        self.send_header("Retry-After", str(max(1, math.ceil(retry))))
        self.send_header("Content-Length", "0")
        self.end_headers()
        return False

    def do_HEAD(self):
        if not self._guard():
            return
        return super().do_HEAD()

    def do_POST(self):
        if not self._guard():
            return
        route = urlsplit(self.path).path
        if route in self.POST_ROUTES:
            getattr(self, self.POST_ROUTES[route])()
            return
        # POSTs only target the JSON API, so the 404 is JSON too (#426).
        self._send_json(404, {"ok": False, "error": "not found"})

    def do_GET(self):
        if not self._guard():
            return
        route = urlsplit(self.path).path
        if route in self.API_ROUTES:
            getattr(self, self.API_ROUTES[route])()
            return
        if route == '/':
            self.path = '/index.html'
        if route == '/version.js':
            version = _cc_version()
            grafana = self.grafana_url or grafana_base_url()
            body = (
                f"window.__CC_VERSION__ = {version!r};\n"
                f"window.__CC_GRAFANA_URL__ = {json.dumps(grafana)};\n"
            ).encode()
            self._send_bytes(200, body, 'application/javascript; charset=utf-8')
            return
        return super().do_GET()


class DashboardServer(socketserver.ThreadingTCPServer):
    """Threaded so a slow /api/* upstream never blocks static assets."""

    daemon_threads = True
    allow_reuse_address = True


def _cc_version() -> str:
    """CC_VERSION env, else `git describe --always --dirty`, else 'dev' (#1041)."""
    env = os.environ.get('CC_VERSION')
    if env:
        return env
    try:
        out = subprocess.run(
            ['git', 'describe', '--always', '--dirty'],
            cwd=str(DASHBOARD_DIR), capture_output=True, text=True, timeout=2,
        )
        if out.returncode == 0 and out.stdout.strip():
            return out.stdout.strip()
    except Exception:
        pass
    return 'dev'

def resolve_bind(host: str | None = None, port: int | str | None = None, env=None) -> tuple[str, int]:
    """--host/--port, else CC_HOST/CC_PORT, else 127.0.0.1:8080 (#735)."""
    env = os.environ if env is None else env
    host = host if host is not None else env.get("CC_HOST", DEFAULT_HOST)
    raw_port = port if port is not None else env.get("CC_PORT", DEFAULT_PORT)
    try:
        port_num = int(raw_port)
    except (TypeError, ValueError):
        raise SystemExit(f"invalid port: {raw_port!r}") from None
    if not 0 <= port_num <= 65535:
        raise SystemExit(f"invalid port: {raw_port!r}")
    return str(host), port_num


def make_server(host: str, port: int, handler=DashboardHandler, server_factory=DashboardServer, env=None):
    """Create (but do not start) the server; the factory is injectable for tests."""
    env = os.environ if env is None else env
    if host in WILDCARD_HOSTS:
        print(f"⚠️  Binding the dashboard to all interfaces ({host or '*'}:{port}); "
              "keep it behind a trusted network.", file=sys.stderr)
        if not AuthGate.from_env(env).enabled:
            print("⚠️  No CC_AUTH_TOKEN / CC_BASIC_AUTH set: anyone who can reach this port can "
                  "view the dashboard. See dashboard/README.md (Exposing the dashboard).", file=sys.stderr)
    if "*" in parse_cors_origins(env):
        print("⚠️  CC_CORS_ORIGINS=* allows any web page to read this dashboard's API; "
              "use it for local development only.", file=sys.stderr)
    return server_factory((host, port), handler)


def main(argv=None):
    parser = argparse.ArgumentParser(description="Serve the Pipeline Control Center")
    parser.add_argument("--host", default=None, help=f"bind address (default: CC_HOST or {DEFAULT_HOST})")
    parser.add_argument("--port", default=None, help=f"port (default: CC_PORT or {DEFAULT_PORT})")
    args = parser.parse_args(argv)
    host, port = resolve_bind(args.host, args.port)
    DashboardHandler.configure()
    shown = "localhost" if host in ("127.0.0.1", "localhost", "::1") else (host or "0.0.0.0")

    print("=" * 80)
    print("🎛️  PIPELINE CONTROL CENTER")
    print("=" * 80)
    print()
    print(f"📊 Dashboard:  http://{shown}:{port}  (ops Control Center, not Grafana)")
    print(f"📈 Metrics:    /api/metrics -> {DashboardHandler.metrics_upstream}  (METRICS_UPSTREAM)")
    print(f"🔐 Auth:       {'on' if DashboardHandler.auth and DashboardHandler.auth.enabled else 'off (CC_AUTH_TOKEN / CC_BASIC_AUTH)'}")
    print(f"📉 Analytics:  Grafana {GRAFANA_MONITORING_URL} (monitoring profile)")
    print(f"📉 Pack:       Grafana {GRAFANA_PACK_URL} (observability pack; not {GRAFANA_MONITORING_URL})")
    sse_note = "on (CC_SSE=1)" if DashboardHandler.sse_enabled else "off (set CC_SSE=1)"
    print(f"📡 Live:       /api/metrics/stream  ({sse_note})")
    print()
    print("Purpose:")
    print("  - Real-time pipeline monitoring")
    print("  - Stage-by-stage visualization")
    print("  - System health indicators")
    print("  - Activity logging")
    print()
    print("Note: This dashboard is for OPERATIONS. Grafana is for ANALYTICS.")
    print()
    print("Press Ctrl+C to stop the server")
    print("=" * 80)
    print()

    with make_server(host, port) as httpd:
        try:
            print(f"✅ Server started on {host or '*'}:{port}")
            httpd.serve_forever()
        except KeyboardInterrupt:
            print("\n\n🛑 Shutting down dashboard server...")
            httpd.shutdown()

if __name__ == "__main__":
    main()
