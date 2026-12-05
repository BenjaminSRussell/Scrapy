# JS rendering: queue bounds and resource blocking

Settings for the Playwright-backed `javascript` spider (`src/stage1/experimental/js_spider.py`).
They all live in the `stage1:` block of `config.yml`.

## Browser install (#644)

The Python packages are already in `requirements.txt`. Chromium is not, and default CI does not download it.

| Where | How |
|---|---|
| Laptop | `python -m playwright install chromium` (`--with-deps` on a fresh Debian/Ubuntu box). See CONTRIBUTING. |
| Docker | From `Scraping_project/`: `docker build --target playwright -t scrapy-js:local .`. This stage is not a Compose service and is not published by the release workflow, so `production` / `crawler` stay free of the browser. The image sets `PLAYWRIGHT_BROWSERS_PATH=/ms-playwright`. |
| CI | Add the `ci:playwright` label to a pull request into `main`, or run **CI JS Playwright** (`workflow_dispatch`, once the workflow file is on `main`). That job runs `python -m playwright install --with-deps chromium` and `tests/unit/stage1/test_js_playwright_browser_644.py` with `PLAYWRIGHT_REQUIRE_BROWSER=1`. Without a browser the test skips; the manual job fails if it skips. Remove and re-add the label to rerun. |

If Chromium dies on startup inside a container, give it more shared memory (`docker run --shm-size=1g`). The GitHub-hosted smoke does not need that.

## Priority queue bounds (#377)

`JSPriorityQueue` (Redis sorted set `js_spider:priority_queue`) is bounded:

| Key | Default | Effect |
|---|---|---|
| `js_queue_max_size` | `100000` | Maximum number of queued candidates. On overflow the **lowest-priority** members are evicted (`ZPOPMAX`), so a low-priority arrival into a full queue is rejected. `0` = unbounded. |
| `js_queue_ttl_seconds` | `86400` | Candidates queued longer than this are dropped on the next enqueue or dequeue (enqueue times live in `js_spider:priority_queue:enqueued_at`). `0` = never. |

The metadata hash and the enqueue-time index are trimmed together with the queue. An evicted
URL stays in the `:hashes` claim set, so the same crawl doesn't re-queue it. Clear the queue
(`JSPriorityQueue.clear()`) to start fresh.

Metrics: `js_priority_queue_size{queue}` (set on enqueue and dequeue), `js_priority_queue_items_total{queue,op="enqueued"|"dequeued"}`, and `js_priority_queue_evictions_total{queue,reason="overflow"|"ttl"}`.

## Resource blocking (#390)

| Key | Default |
|---|---|
| `js_blocked_resource_types` | `[image, stylesheet, font, media]` |
| `js_blocked_resource_types_by_domain` | `{}` |

Valid types are Playwright's `Request.resource_type` values: `stylesheet`, `image`, `media`,
`font`, `script`, `texttrack`, `xhr`, `fetch`, `eventsource`, `websocket`, `manifest`, `other`.
`document` is never blocked. An unknown type fails at startup.

```yaml
stage1:
  js_blocked_resource_types: [image, stylesheet, font, media]
  js_blocked_resource_types_by_domain:
    catalog.example.edu: [image, font]   # needs its CSS: content is revealed by stylesheet rules
    media.example.edu: []                # block nothing
```

A domain key matches the rendered page's host and its subdomains, and the most specific key
wins. The match is on the page being rendered, not on the CDN serving the subresource.

Blocking is applied from the first subresource through scrapy-playwright's
`PLAYWRIGHT_ABORT_REQUEST`, and again by the in-page route while the spider scrolls. Before
#390 the block was only installed after the page reached `networkidle`, so the initial load
fetched everything.

**Tradeoffs**

- Blocking `image`/`media`/`font` is almost always safe for link discovery and cuts bandwidth and render time sharply.
- Blocking `stylesheet` is cheap, but it can hide content on sites that reveal text or trigger lazy loading through CSS (e.g. `display:none` until a class is added, or infinite scroll that depends on layout height). Override those domains.
- Blocking `script`, `xhr` or `fetch` usually defeats the point of rendering. Only do it for a domain where you know the content is server-rendered.

## Presets and memory budget (#460)

The `javascript` spider keeps one Chromium page per in-flight render. Memory grows with the number of
live pages, so the budget is set by the page cap, not by the queue length.

| Key (`stage1:` in `config.yml`) | Default | Effect |
|---|---|---|
| `js_spider_preset` | `default` | `default`: 20 requests, 10 per domain, 4 contexts x 8 pages. `low_memory`: 4 requests, 2 per domain, 2 contexts x 2 pages. |
| `js_max_concurrent_pages` | `null` | Caps live Playwright pages. Split into contexts (up to the preset's count) and pages per context, so the product never exceeds the cap. `null` keeps the preset's own split. |
| `js_estimated_mb_per_page` | `100` | Per-page figure for the memory estimate. A configured guess, not a measurement. |
| `js_memory_warning_mb` | `4096` | At startup the spider logs a warning when pages x MB per page is above this. |

Environment overrides: `PLAYWRIGHT_MAX_CONCURRENT_PAGES` takes the place of `js_max_concurrent_pages`. Without it,
`PLAYWRIGHT_MAX_CONTEXTS` and `PLAYWRIGHT_MAX_PAGES_PER_CONTEXT` still override the preset's fields one at a time.

```yaml
stage1:
  js_spider_preset: low_memory
  js_max_concurrent_pages: 6   # 2 contexts x 3 pages
```

The Control Center System tab has a "JavaScript render budget" card. It computes the same split and estimate from
the values you type, and shows the `PLAYWRIGHT_MAX_CONCURRENT_PAGES` line to apply. It does not save anything or
change the running spider.

**Benchmarks status.** This repository has no measured JS spider benchmark yet. The "about 4 GB" and "up to 12 GB"
figures in the experimental gate (`src/stage1/experimental/gate.py`) are prerequisites, not measurements. Measure
RSS per page on your host, then set `js_estimated_mb_per_page` to that number.
## Debug screenshots (#630)

Off by default. An empty render used to leave no artifact of what Chromium actually painted.

| Control | Default | Effect |
|---|---|---|
| `JS_SCREENSHOTS_ENABLED` or `feature_flags.js_screenshots_enabled` | off | Save a PNG after a successful render, and on a failed request when the Playwright page is still open. |
| `js_screenshot_retention_days` / `JS_SCREENSHOT_RETENTION_DAYS` | `7` | On the next successful capture, delete PNGs older than this. `0` keeps them. |
| `js_screenshot_max_files` / `JS_SCREENSHOT_MAX_FILES` | `200` | After the age pass, keep this many newest PNGs. `0` means no count cap. |

Files land in `data/screenshots/{url_hash}.png` (`url_hash` is the pipeline sha256, 16 hex chars). The directory is gitignored (`Scraping_project/.gitignore` and the repo `.gitignore`). The shot is taken after scrolling and before the page is closed, with a 5 second timeout. A capture error is logged and does not fail the crawl or skip page release. The same URL overwrites its previous PNG.

Turning the flag off does not delete files already written. Reclaim them without a crawl:

```bash
python -m cli data gc --roots data/screenshots --ttl-days 7 --apply
```

`--apply` is required; omit it to preview. Retention inside the spider still runs only while captures are enabled.
