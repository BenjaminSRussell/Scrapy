# Pipeline Control Center dashboard

Static dashboard served by `serve.py` (port 8080). The browser tab icon is
`favicon.svg` (the title-mark spider on the blue-to-purple tile) so the tab is
distinct from Grafana and Prometheus (#944). The browser only talks to that
origin: metrics come from **`/api/metrics`**, which `serve.py` fetches server-side
from `METRICS_UPSTREAM` (default `http://127.0.0.1:9090/metrics`) (#400). That also
works when the page is opened via a LAN IP or hostname. Precedence (#1020):
a `?metrics=<http(s) url>` query, then the URL remembered in this browser
(`localStorage` key `cc.metricsUrl`), then `window.CC_METRICS_URL` (#141), then
the relative `/api/metrics` default. A valid `?metrics=` is saved for the next
visit; "Forget remembered URL" in the Status connection popover clears it and
drops the query. The popover always shows the URL actually in use. A cross-origin
override must also be allowed in the CSP with `CC_CONNECT_SRC` (see below). A
`?metrics=` value that is not http(s) is ignored (it does not fall through to
the remembered URL), and the dashboard says so in the activity log, the
popover, and the console (#910). Opened as a `file://` page (no server), the
default is `http://localhost:9090/metrics`.

The activity log keeps its last 50 entries in `sessionStorage` for this browser
tab (#1029). A reload restores them and shows a note that they came from before
the reload and may be stale. Closing the tab drops them; Clear drops them
immediately.

**Copy metrics JSON** on the refresh bar copies the last successfully parsed metrics object (pretty-printed JSON) to the clipboard and shows a toast. Nothing is copied before the first successful fetch (#1019).
Printing or saving a PDF (#974) uses the print stylesheet: the purple top bar and
tab buttons are left off the page, every section is expanded with black text, and
charts keep a fixed height instead of being clipped. Use the browser print dialog.
The server does not send anything to a printer.

All throughput figures are per minute, computed from the real time between samples (#141).
Line charts plot at most 50 of those samples (LTTB). The raw buffer keeps 200
so rates and the overview sparklines still see every poll. The activity log
stays on the 50-point ring (#1014).
Labelled series such as `errors_total{stage="stage1"}` are kept under their full key and
also summed under the bare name (`errors_total`) unless an unlabelled series of that name
exists (#365). The Overview **Error rate** card uses that sum of `pipeline_errors_total`
as errors per second between polls, with a sparkline (#1003). When the counter is absent
the card shows an em dash, not zero.

## Metrics flood (#690)

A high-cardinality scrape makes full chart history noise and burns CPU on a modest
NOC browser. After each scrape the dashboard counts exposition series (one sample
line each; the summed bare name is not an extra series) and times `parseMetrics`.
If either value is strictly over its threshold, charts, sparklines, and chart data
tables are hidden and only the numeric KPI counters keep updating. A banner names
the degraded mode. Charts come back after N consecutive samples under both limits.
One sample over either limit resets that streak.

| Knob | Default | Meaning |
|---|---|---|
| `window.CC_METRICS_FLOOD.maxSeries` or `?floodMaxSeries=` | `2000` | Series count that trips flood |
| `window.CC_METRICS_FLOOD.maxParseMs` or `?floodMaxParseMs=` | `50` | Parse time (ms) that trips flood |
| `window.CC_METRICS_FLOOD.recoverIntervals` or `?floodRecover=` | `3` | Calm intervals before charts return |

Query parameters override `window.CC_METRICS_FLOOD`. Non-numeric or negative values
fall back to the defaults. `floodRecover` must be at least 1. Example:
`window.CC_METRICS_FLOOD = { maxSeries: 500, maxParseMs: 30, recoverIntervals: 5 }`.

```bash
python Scraping_project/dashboard/serve.py
# open http://localhost:8080  (styleguide: /styleguide.html, plans: /plans.html)
node --test Scraping_project/dashboard/tests/   # helper unit tests
```

## Stage 1 job mode (#941)

Pipeline Stages → Stage 1 shows the sitemap-first job mode copy when discovery
degrades: mode status strings `abort`, `fallback_python`, and `resume_data_dir`,
plus reason strings and the next action for each. The same text is
`python cli.py stage1 job-mode`. The runbook is
`docs/runbooks/rustmapper_discovery_degraded.md`, linked from
`src/stage1/JOB_MODE.md`. The panel does not start a crawl and does not change
the failure policy.

- Bind address (#735): `127.0.0.1:8080` by default. Override with `--host/--port` or
  `CC_HOST`/`CC_PORT`. A wildcard bind (`--host 0.0.0.0`, e.g. inside a container) must be
  explicit and prints a warning.
- Only these static types are served (#721, #990): `.html`, `.js`, `.css`, `.svg`, `.png`, `.ico`, `.map`.
  Other extensions (including `.json`, `.txt`, fonts, images outside that list, and backups),
  missing files, directory listings, dotfiles, `tests/`, and source/docs (`serve.py`, `*.md`)
  return a plain 404 that never includes filesystem paths. A percent-encoded leading dot is still a dotfile.
- Version watermark: `CC_VERSION` env or `git describe` via `/version.js`.
- Footer (#970): the same version string, the clock time of the last successful metrics fetch (stays put when a poll fails), and links to raw metrics (`http://127.0.0.1:9090/metrics`) and Compose Grafana (`http://127.0.0.1:3000/`). It is a row of the refresh bar, so it is on every tab. The observability-pack Grafana remains `http://127.0.0.1:3001` (see below).
- Cache (#969): HTML, `/version.js`, and `/api/*` send `Cache-Control: no-store`
  so a reload always sees the current page and live data. CSS, JS, images, and
  fonts are `public, max-age=300` (reusable across a refresh, not pinned for a
  deploy). A content hash in the file name (`app.a1b2c3d4.js`) or a `?v=`,
  `?ver=`, `?version=`, or `?hash=` query is `public, max-age=31536000, immutable`.
  Error and `OPTIONS` responses stay `no-store`.
- Jobs tab (#996): empty state copy "Job API not connected" and a disabled Start
  button. The panel does not list or start crawl jobs. `jobs: false` in
  `features.js` hides the tab (#1047). The default is on so the shell is visible.
- Redis queue depths (#401): the System tab polls `/api/queues`, which reads the keys in
  `CC_QUEUE_KEYS` (comma list, default `js_spider:priority_queue`) with the type-aware
  length (`LLEN`/`ZCARD`/`SCARD`/`XLEN`/`HLEN`, so a list matches `redis-cli llen`).
  Connection: `REDIS_URL`, else `REDIS_HOST`/`REDIS_PORT`/`REDIS_DB`/`REDIS_PASSWORD`.
  If Redis is down the API returns 503 and the panel says "unavailable"; it never
  shows made-up zeros. Stage 2–4 backlogs are Delta tables / Kafka topics, not Redis
  keys; see Grafana for those. System Health links to Grafana home
  (`CC_GRAFANA_URL`, default `http://localhost:3000/`), not a `/d/<uid>` dashboard,
  so the card still works when that JSON is absent (#1040).
- Queue depth bars (#1002): the Overview tab draws one horizontal bar per hop from the
  parsed metrics map (`queueDepthView` in `format-utils.js`), not from `/api/queues`.
  Redis hops are Stage 1 → 2 (`redis_queue_length` queue `stage1_discovered_urls`),
  Stage 1 → JS (`priority_queue`, or `js_priority_queue_size` only when that series is
  absent), Stage 2 → 3, and Stage 2 → 4. Any other `redis_queue_length` queue is an
  extra bar. Delta write reads `delta_write_queue_depth`. Labelled samples use the max
  (same as `max by (queue)`); a bare summed name is not a depth. A missing series is
  **not reported**, never a zero.

  Threshold colors (fill plus the word beside the bar; `#` values are the dashboard tokens):

  | Level | Color | When |
  |---|---|---|
  | ok | `#10b981` | depth ≤ warning line |
  | warning | `#f59e0b` | depth > warning line and ≤ backlog line |
  | backlog | `#ef4444` | depth > backlog line |
  | not reported | `#64748b` | series absent |

  Redis warning line is **8000** (low watermark) and the backlog line is **10000**
  (`QueueBacklog`: `redis_queue_length > 10000`). Delta write warns above **50** and
  backlogs above **100** (`DeltaWriteQueueBacklog`). 50 is a display warning only; it
  is not an alert and not a fourth SLO. The bar width is depth ÷ backlog line, capped
  at 100%.

## Grafana empty home (#980)

`serve.py` does not serve markdown (`.md` is 404). [`grafana-empty.md`](grafana-empty.md) is the operator note for an empty Grafana at `http://localhost:3000`.

Compose sets `GF_DASHBOARDS_DEFAULT_HOME_DASHBOARD_PATH` to [`grafana-home.json`](grafana-home.json), mounted at `/etc/grafana/home.json`, so the Grafana home page lists the next steps even when `monitoring/dashboards/` did not provision. One click from that page: this Control Center at `http://127.0.0.1:8080`, or **Dashboards → New → Import** of `monitoring/dashboards/*.json`. Helm does not mount the home file; the note covers that gap. A home dashboard saved in Grafana overrides the file.

## Server settings

| Variable | Default | Purpose |
|---|---|---|
| `CC_HOST` / `CC_PORT` | `127.0.0.1` / `8080` | Bind address (#735) |
| `METRICS_UPSTREAM` | `http://127.0.0.1:9090/metrics` | Exporter fetched by `/api/metrics` and checked by `/api/health` (#400) |
| `CC_UPSTREAM_TIMEOUT` | `4` | Seconds per upstream fetch |
| `CC_QUEUE_KEYS` | `js_spider:priority_queue` | Redis keys shown by `/api/queues` (#401) |
| `CC_AUTH_TOKEN` | unset (auth off) | Shared secret: `Authorization: Bearer <token>`, or the password in the browser login prompt (any user name) (#189/#455) |
| `CC_BASIC_AUTH` | unset (auth off) | `user:password` for the browser login prompt (HTTP Basic) |
| `CC_CORS_ORIGINS` | unset (no CORS headers) | Comma list of exact origins allowed to read responses cross-origin; `*` is for local development only and prints a warning (#189) |
| `CC_CONNECT_SRC` | unset | Extra http(s) origins allowed in CSP `connect-src` (only for a cross-origin `?metrics=`) (#245) |
| `CC_GRAFANA_URL` | `http://localhost:3000/` | Grafana home linked from System Health. Injected on `/version.js`. A `/d/<uid>` path is trimmed back to the base (#1040) |
| `CC_RATE_LIMIT` / `CC_RATE_BURST` | `600` / `120` | Per-client token bucket: requests per minute and burst. Excess requests get `429` with `Retry-After`. `CC_RATE_LIMIT=0` disables it (#257) |

## Exposing the dashboard (#189/#455)

Auth is **off by default** because the default bind is loopback (solo local use).
To share it on a LAN for a demo:

```bash
CC_HOST=0.0.0.0 CC_BASIC_AUTH='ops:a-long-random-password' python Scraping_project/dashboard/serve.py
# browsers get a login prompt; scripts: curl -H "Authorization: Bearer $CC_AUTH_TOKEN" ...
```

A wildcard bind without `CC_AUTH_TOKEN`/`CC_BASIC_AUTH` prints a warning. The gate is a
shared-secret stub, not an identity provider, and Basic credentials are only as safe as the
transport. For anything beyond a trusted LAN, keep `serve.py` on loopback and publish it
through a reverse proxy or ingress that terminates TLS and authenticates users (for example
nginx/Traefik with OAuth2 Proxy, or a Kubernetes ingress with an auth annotation). Set
`CC_CORS_ORIGINS` only if another site really needs to read the API.
- Contributor styleguide: [`styleguide.html`](styleguide.html) (buttons, badges, tokens, and job/config form fields in `form-fields.css`, #993)
- Contributor styleguide: [`styleguide.html`](styleguide.html)
- Plan catalog (#674): [`plans.html`](plans.html). Static Free / Team / Enterprise matrix, a Free current-plan badge, and a `mailto:` upgrade stub. It does not enforce a plan or fill null `cost_controls` caps.
- Contributor styleguide: [`styleguide.html`](styleguide.html). Button variants (primary, secondary, danger, ghost) live in [`buttons.css`](buttons.css) (#992).
- Accessibility checklist for PRs: [`A11Y_CHECKLIST.md`](A11Y_CHECKLIST.md)
- Manual keyboard-only smoke checklist (run by hand, not part of `node --test`): [`KEYBOARD_SMOKE.md`](KEYBOARD_SMOKE.md)

## Accent color (#1017)

The refresh bar includes an accent color picker. The choice is kept in `localStorage` under `cc.accent` and applied as CSS variables: `--accent` (button fill), `--accent-ink` (button text, white or near-black for contrast), and `--accent-border` (active tab underline). A pale color is darkened for the underline until it reaches 3:1 against the tab bar. The default is `#2563eb`. Reset accent clears the saved choice.

## Overview screenshot (#1044)

One smoke capture of the Overview tab, for CSS refactors. It is not a pixel-diff
gate (fonts and Chrome builds differ), and it is not part of `node --test`.

| | |
|---|---|
| Artifact name | `dashboard-overview-screenshot` |
| File inside the artifact | `overview.png` |
| What it shows | `#tab-overview` (full page, Overview selected) after one frozen metrics sample. Viewport 1280×900, UTC, Chart.js CDN blocked, animations off, auto-refresh paused. The sticky top bar and refresh bar are captured in normal flow so a full-page shot does not pin them to the viewport. |
| Where it is produced | Optional workflow [`.github/workflows/ci-dashboard-visual.yml`](../../.github/workflows/ci-dashboard-visual.yml): pull requests that touch this directory, or Actions → Run workflow. `continue-on-error: true`, so a capture failure does not fail the dashboard unit tests. The artifact is kept 14 days. It does not run on every push to `main`. |
| Regenerate locally | `python Scraping_project/dashboard/overview_screenshot.py --channel chrome` (or bundled Chromium after `python -m playwright install chromium`). Default path: `Scraping_project/dashboard/visual/overview.png` (gitignored). Needs `playwright==1.55.0`, already pinned for the JS spider. |

## Color scheme (#946)

The page is light unless the operating system asks for dark (`prefers-color-scheme: dark`). **Dark mode** in the top bar is a toggle (`aria-pressed`) that stores `light` or `dark` in `localStorage` under `cc.colorScheme`. With no stored value, changing the system scheme updates the page, including chart colours. A stored value wins over the system until it is changed again.

`features.js` can force the light scheme with `dark: false` (the toggle is hidden). Chart.js does not read CSS variables, so series, axis ticks, grid lines, and the previous-hour baseline are repainted from `chartPalette()` when the scheme changes. The top bar gradient stays the same blue-to-purple in both schemes.

## Comparison mode (#1035)

The refresh-bar toggle **Compare to previous hour** overlays a dashed baseline on the throughput, URLs, pages, and summaries line charts (not the stage bar or routing doughnut). The choice is remembered in `localStorage` (`cc.comparePrevHour`).

The metrics feed does not publish hour averages yet, so the overlay is a labeled placeholder: a flat zero dashed line, not a computed average. A finite gauge replaces that one series:

| Series | Gauge |
|---|---|
| URLs discovered | `stage1_urls_discovered_prev_hour_avg` |
| Pages analyzed | `stage2_pages_analyzed_prev_hour_avg` |
| Summaries created | `stage3_summaries_created_prev_hour_avg` |
| URLs/min | `stage1_urls_per_min_prev_hour_avg` |
| Pages/min | `stage2_pages_per_min_prev_hour_avg` |

## Accessibility audit (#950)

The refresh-bar toggle **Accessibility audit** is off until an operator turns it on. It does not run on a timer and it does not scrape.

Turning it on scans the current page once and outlines each flagged node (`.cc-a11y-hit`). Serious and critical findings use a red outline; other findings use an amber outline. The impact word is also text in the list under the bar, so the result is not colour alone. `#a11y-audit-status` (polite) announces the count. Choose a row to scroll that node into view. Turn the toggle off to clear the outlines. The scan is a snapshot: turn it off and on to run it again.

**axe-core is optional.** The first scan tries to load `axe-core@4.14.0` from jsDelivr (`axe.min.js`, pinned with SRI). That host is already allowed by `script-src`. If the script is missing, blocked, or `axe.run` throws, the outline and the list still show the built-in checks (missing alt, unnamed buttons and links, unlabelled fields, empty headings, `tabindex` greater than 0, duplicate ids, focusable `aria-hidden`, untitled documents and frames). The status line says whether axe-core was included.

**Export audit report** stays disabled until a scan finishes, then downloads `a11y-audit.json` (count, axe-core state, and one object per finding). Nothing is stored in `localStorage`.

## Grafana deep links (#1097)

Control Center does not embed Grafana. The page is served from this origin (`:8080`) and Grafana is another origin (`:3000` for the monitoring profile, `:3001` for the observability pack), so an iframe would fight the CSP and would not be a supported embed. The topbar link **Analytics: Grafana** is http://localhost:3000, the same URL as the root README and `python start.py`. The links below are the observability pack at http://127.0.0.1:3001, a second Grafana, not a substitute for port 3000 and not this page (#947):

| Panel | URL |
|---|---|
| Lag, Redis depth, crawl rate, Delta commits | http://127.0.0.1:3001/d/ops-lag-depth-commits |
| Kafka consumer lag | http://127.0.0.1:3001/d/ops-lag-depth-commits?viewPanel=2 |
| Redis frontier depth | http://127.0.0.1:3001/d/ops-lag-depth-commits?viewPanel=3 |
| Crawl rate | http://127.0.0.1:3001/d/ops-lag-depth-commits?viewPanel=4 |
| Delta commits | http://127.0.0.1:3001/d/ops-lag-depth-commits?viewPanel=5 |

The same uid is provisioned on the monitoring-profile Grafana at http://localhost:3000/d/ops-lag-depth-commits. Redis depth on the System tab (`/api/queues`) is the live key length. The Grafana panel is `redis_queue_length` from StatsD. They are the same frontier, two views.

## Chart PNG export (#1018)

Each chart card has a **Download PNG** button. The click reads that canvas with
`canvas.toDataURL('image/png')` and saves a file named
`<canvas-id>-YYYYMMDDTHHMMSSZ.png` (UTC). The refresh status region announces
the filename. If the canvas cannot be read, nothing is downloaded.
## Card density (#1016)

The topbar **Density** control switches `.card` and `.stage-card` between comfortable
(default, `1.5rem` padding) and compact (30% less padding, `calc(1.5rem * 0.7)`).
Compact sets the `compact` class on `<html>`. The choice is stored as `cc.density`
in `localStorage` and restored on the next visit. A missing or unknown value stays comfortable.
## First visit (#1021)

On the first load, a checklist coach-marks the Overview tab, the System Health tab, and the Grafana link in the top bar. Compose publishes that dashboard at `http://localhost:3000/d/scraping-pipeline-health` (separate from this page). Skip, Done, Finish, or Escape writes `onboardingDone` in `localStorage` so the tour does not show again. The Grafana link stays after the tour.

## Connection state in the tab title (#945)

The browser tab title is prefixed with the live state so a background tab still signals trouble:

| Title prefix | Meaning |
|---|---|
| `● ONLINE` | metrics endpoint reachable (and `pipeline_running` is 1 or not reported) |
| `○ OFFLINE` | endpoint reachable but it reports `pipeline_running 0` |
| `⚠ ERROR` / `⚠ ERROR (N failed)` | the metrics fetch failed; N counts consecutive failures |

The topbar status is derived from the same state (`connectionState()` in `format-utils.js`).

## Offline vs metrics exporter (#1004)

Two banners, two fixes:

| Banner | When | What to fix |
|---|---|---|
| Blue `#offline-banner` | `navigator.onLine` is false, or the browser fires `offline` | Wi-Fi or the network. This is not an exporter error. |
| Red `#fetch-error-banner` | The browser is online, but the metrics request failed (HTTP 5xx, CORS, or timeout) | The metrics exporter or its proxy. |

`online` refreshes immediately. A successful fetch clears both banners. If the exporter is still down, the red metrics banner is shown instead.

## Metric name map (#1038)

The System tab Settings panel lists every Prometheus series the page reads and the UI field (element id) it fills. The list is `METRIC_UI_MAP` in `format-utils.js`, rendered by `renderMetricNameMap`. `app.js` does not keep a second copy. Session uptime and the last-refresh clock are not series. The Stage 4 overview spark follows `stage3_summaries_created_total` (the same sample buffer as the Stage 3 spark), not `stage4_large_doc_summaries_total`.

## Danger sound (#1037)

The Activity log has a **Sound on danger** checkbox. It is unchecked until an operator turns it on, and that choice is stored in `localStorage` under `cc.dangerSound`. When it is on, a new `danger` activity row plays a short tone (Web Audio, no audio file). The same message is not chimed again inside the screen-reader repeat window. Success, warning, info, and timeout rows never play a sound. `prefers-reduced-motion: reduce`, or a `prefers-muted` media preference, keeps the page silent even if the box is checked.

## Leave guard (#973)

The Activity log has a **Confirm before leaving on error** checkbox. It is unchecked until an operator turns it on, and that choice is stored in `localStorage` under `cc.leaveGuard`. When it is on, leaving the tab shows the browser's confirmation dialog while the metrics connection is ERROR (`never` or `offline` in `connectionState()`), or while one of the newest 10 activity rows is a live `danger` item. Rows restored from before a reload do not count. Success, warning, info, and timeout rows do not count on their own. The dialog is the browser's generic leave prompt; the page does not choose the wording.

## Scrape targets (#1052)

The Overview card **Scrape targets** ranks hosts from the metrics sample already
fetched for the rest of the page (`topScrapeTargets` in `format-utils.js`). It
reads only these families, using a `host` label or else a `domain` label:

`scrape_targets`, `pipeline_scrape_targets`, `seed_hosts`, `urls_by_host`,
`urls_by_domain` (a `_total` suffix is fine).

The same function accepts an API stub, `{ targets: [{ host, value }] }` or
`{ hosts: [...] }`, so a later route can supply the list without a second
parser. It does not call that route and it does not scrape. The configured
`domain` label on crawl counters is not a request host and is ignored.
Sentinels (`unknown`, `rejected`, `-`) are dropped. When no usable series is
present the card stays on **No scrape-target metric reported.** and does not
invent seeds. Host text is rendered with `textContent`.

## Activity log search (#1028)

The Activity tab filters its 50-message buffer by a case-insensitive substring of
the message text (not a regular expression, and not the level or timestamp).
Clear search, or Escape in the field, restores that list. Level chips (#1027)
still apply on the same tab. The Overview feed is not filtered. Export JSON
and Export CSV still download every buffered row, including ones the filter hides.
The match count is text in `#activity-filter-status`, not HTML.

## Activity log timestamps (#845)

Each activity row stores its time as an ISO-8601 UTC instant (for example `2026-10-15T22:36:12.345Z`). The row shows that instant in America/New_York with its zone abbreviation (`18:36:12 EDT`, or `EST` in winter). Hovering a time shows the UTC reading. Rows are ordered by that instant, so every browser time zone sees the same order. Export JSON and Export CSV write the UTC value. Rows saved by the previous build (local clock time, no zone) are not restored after a reload.

## Job started (#1022)

A confirmed start (`cc:job-started` on `#job-start`) draws one check on the Start control. There is no confetti. `prefers-reduced-motion: reduce` skips that stroke animation and shows the finished check. Start stays disabled until the job API exists (#147); the control does not launch a crawl.

## Keyboard shortcuts (#556)

Single keys work anywhere on the page, except while focus is in a text box, a search field, or a select, while the stage details panel is open, and with Ctrl, Cmd, or Alt. The keys for start, pause, and export leave focus where it is, so Tab still reaches every control. Each control names its key in `aria-keyshortcuts`.

| Key | Action | Same as |
|---|---|---|
| `1`–`5` | Switch to that visible tab (#952) | the tab button |
| `R` | Refresh metrics now (#1010) | Refresh now |
| `P` | Pause or resume auto-refresh (stop and start the live feed) | Pause / Resume |
| `S` | Start a job | Start. Disabled until the job API exists (#147); the status line says why. |
| `E` | Export the activity log as JSON | Export JSON |
| `C` | Export the activity log as CSV | Export CSV |

- **Start (`S`).** Start stays disabled until the job API exists (#147). The dashboard has no role model yet: its auth is a shared-secret gate (`CC_AUTH_TOKEN` or `CC_BASIC_AUTH`), not per-user identity, so a disabled Start is the only gate. A future role check should disable the Start button, and `S` follows it.
- **Stop a job** has no key, because the dashboard has no job stop control yet. #147 should add that control and its key.
- Single-letter keys cannot be turned off or remapped yet (WCAG 2.1.4). That is a known gap for a later change.
## Main-thread budget (#1012)

Each metrics poll runs `updateDashboard` on the main thread. The budget is **50ms**. The function records User Timing marks `updateDashboard:start` and `updateDashboard:end` and a measure named `updateDashboard` (visible in the browser Performance panel under User Timing). When that measure is over 50ms the console warns:

```
[perf] updateDashboard main-thread work 62.4ms exceeds 50ms budget
```

The warning does not fail the fetch. Metric flashes share one layout read per poll, unchanged chart series are not redrawn, and a chart data table is not rebuilt when its labels, values, and legend visibility are unchanged.
## Job history table (#1023)

`job-table.css` / `job-table.js` are the sortable table the Jobs tab will use.
The Jobs tab itself stays hidden unless `window.__CC_FEATURES__.jobs` is on (#1047);
this component does not invent rows. Specimens are on `/styleguide.html`.

- Sticky header: wrap the table in `.job-history-scroll` (`thead th` is `position: sticky`).
- Zebra striping is optional. Add `job-history-table--zebra` on the `<table>`; omit it for a plain table.
- Sort controls are `<button type="button" class="job-history-sort">` inside `<th scope="col">`, not a clickable header cell. The header sets `aria-sort` to `ascending`, `descending`, or `none`.
- Empty state: when there are no rows the header stays and one cell reads "No job history yet."

Keyboard (also listed on the styleguide):

| Key | Action |
|---|---|
| Tab / Shift+Tab | Move to a column sort button |
| Enter or Space | Cycle that column: ascending, then descending, then unsorted |
| Arrow Left / Arrow Right | Move focus between sort buttons. Does not change the sort and does not wrap |
| Home / End | Focus the first or last sort button |

The button's accessible name includes the column and the next action. Arrow keys only move focus.
## RTL layout stub (#1026)

The UI is English-only. Topbar and tab chrome use logical properties
(`margin-inline-start`, `inset-inline-end`, `border-inline-start`,
`text-align: start`) so a right-to-left writing direction does not pin
badges, the tab overflow fade, activity actions, or metric tables to the
physical left. Flex rows (topbar stats, metric rows, tab buttons) already
follow `direction`.

Smoke test, with the dashboard open:

```js
document.documentElement.dir = 'rtl'
```

Then check:

- Topbar: title, env badge, and Status / Total URLs / Summaries stay readable. The badge keeps its gap on the inline-start side. Below 1024px the stats wrap under the title instead of disappearing.
- Tabs: all five tabs stay clickable. ArrowLeft moves to the next tab and ArrowRight to the previous (WAI-ARIA for RTL). Home and End still jump to the first and last tab. On a narrow viewport the overflow fade sits on the inline-end edge.
- Metrics: label/value rows and fallback tables stay aligned to the writing direction. Activity export actions sit at the inline-end; the activity stripe stays on the inline-start edge.

Set `document.documentElement.dir = 'ltr'` (or remove the attribute) to restore the normal layout. This is not a translation.
## Job detail drawer (#998)

**Job details** (above the tabs) opens a right-side drawer. Status, Profile, Timestamps, and Actions are labeled placeholders only: nothing calls a jobs API, and Pause / Stop / Retry do not start or stop a crawl. Escape, Close, or a click on the backdrop dismisses it and returns focus to the button that opened it. The jobs list (#996) is a separate stub and is not wired up yet. Opening this drawer closes the stage drill-down panel if that panel is open.
## Crawl profile picker (#1001)

Above the tabs, a combobox chooses the crawl profile before a job is started.
The list is **mock** (UConn, UConn Today, Sandbox) and each row plus the field
carries a `mock` badge until `GET /api/profiles` exists. The picker does not
call that path and does not start a crawl. Arrow keys, Home, End, Enter, Space,
and Escape operate it; the choice is stored in `localStorage` as `cc.siteProfile`.
## Time to first meaningful metrics (#1013)

Control Center records **TTFM** once: milliseconds from navigation until the first successful metrics fetch has painted. The hook waits two animation frames after that DOM update (so the numbers are on screen), then stores:

- a User Timing mark and measure named `cc:ttfm` (`performance.getEntriesByName('cc:ttfm')`), measured from `performance.timeOrigin` (`performance.now()`)
- `window.__CC_TTFM__`: `{ name, durationMs, targetMs, withinTarget }`

**Local target: under 2 seconds (2000ms) on a warm cache.** Warm cache means the dashboard HTML, CSS, and JS are already cached; metrics are still fetched from `/api/metrics`. A sample under 2000ms has `withinTarget: true`. A sample at or over 2000ms does not, and one console info line is logged. This is a local regression guard for the page, not a server SLO. Without `performance.now()`, the duration falls back to time since `app.js` started and no User Timing entries are written.
## Language (#1007)

The page footer has a language `<select>`. English (`en`) is the only enabled
option; choosing it does not navigate, store a preference, or change
`<html lang>`. Other languages are visible but disabled, labelled Coming soon.

## Threat model notes (#1046)

**Activity log XSS.** Activity messages may contain text derived from metrics,
URLs, or error strings. Rows are built with DOM APIs only (`textContent`,
`setAttribute`), never `innerHTML` (#906): a `<script>` in a message renders as
text. Only `http(s)://` URLs become links (`splitLinks`). New-tab anchors
(activity URLs, and any later Grafana or docs link) go through
`applyExternalLink` (`target="_blank"` and `rel="noopener noreferrer"`).
Static HTML must use that same `rel` on every `target="_blank"`.
`javascript:` and other schemes are never linked.
Do not introduce `innerHTML` writes of unescaped data.

**CSP and headers (#245).** `serve.py` sends an enforcing
`Content-Security-Policy`: `default-src 'self'`, scripts only from this origin and
jsDelivr (Chart.js on load, and axe-core only if Accessibility audit is turned on; both pinned with an SRI `integrity` hash), `connect-src 'self'`,
jsDelivr (Chart.js, pinned with an SRI `integrity` hash), `worker-src 'self'`
(optional shell service worker, #1005), `connect-src 'self'`,
`object-src 'none'`, `base-uri 'none'`, `frame-ancestors 'none'`. Inline `<script>` is
not allowed (feature flags live in `features.js`). Inline style attributes are, via
`style-src 'unsafe-inline'`, until they move to CSS classes. It also sends
`X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer`,
`Permissions-Policy` and `Cross-Origin-Opener-Policy: same-origin`. Check with:

```bash
curl -sI http://127.0.0.1:8080/ | grep -iE 'content-security|x-frame|nosniff|referrer|permissions'
```

**Metrics origin.** The dashboard trusts whatever `METRICS_URL` returns (including a
`?metrics=` override, so only open dashboard links you trust).
Values are parsed numerically (`parseMetrics`) and rendered via `textContent`,
so a hostile metrics endpoint can lie about numbers but cannot inject markup.
Keep the metrics endpoint on localhost / a trusted network. `serve.py` sends no
CORS headers unless `CC_CORS_ORIGINS` is set.

**Feature flags / env.** `window.__CC_FEATURES__` and `__CC_ENV__` are UI hints,
not authorization. Anything sensitive must be enforced server-side.
`jobs` (default `false`) is the crawl job API flag (#147). The Overview
**Start crawl** form (#999) checks the seed URL in the browser (http or https
only) and keeps Submit disabled, with tooltip `Requires job API (#147)`, until
`jobs` is strictly `true`. The profile select lists the sample profiles
`uconn` and `example`. Turning the flag on does not POST a job; this page is
still a stub and does not start a crawl.

## Offline shell (#1005)

`window.__CC_FEATURES__.sw` defaults to true. `app.js` then registers `/sw.js`
(secure contexts only: localhost or HTTPS). The worker caches same-origin HTML,
CSS, and JS, network-first, and falls back to that cache when the network fails,
so a hard refresh still shows the last shell. `/api/metrics`, `/api/queues`,
`/api/health`, and any `/metrics` URL are fetched with `cache: 'no-store'` and
are never written to the Cache API. While `navigator.onLine` is false the page
shows the offline banner and the stale-data badges, including before the first
successful metrics fetch. Set `sw: false` in `features.js` (or set
`__CC_FEATURES__.sw` before `app.js` loads) to skip registration. The cached
shell is the static UI only; it does not include metric samples.

## Live metrics stream (#656, opt-in)

Off by default: the page polls `/api/metrics` as before. Set `CC_SSE=1` on the
server and open the page with `?sse=1` (or set `window.CC_SSE = true`) to receive
`/api/metrics/stream` as Server-Sent Events instead. While samples arrive, the
scheduled metrics poll is skipped; an upstream error or a closed stream hands
back to polling. `CC_SSE_INTERVAL` (seconds, default 2, clamped 0.5-60) sets the
push period and `CC_SSE_MAX` (default 8) caps open streams; one more gets 503.
Each open stream holds a server thread for up to 10 minutes, then reconnects.
