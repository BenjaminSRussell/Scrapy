// Pure helpers shared by app.js and node tests (#1043).
(function (root, factory) {
    const api = factory();
    if (typeof module === 'object' && module.exports) module.exports = api;
    else Object.assign(root, api);
})(typeof self !== 'undefined' ? self : this, function () {
    // Prometheus text exposition: `name{l1="v",l2="w"} value [timestamp_ms]`.
    // Label values may contain spaces, commas and escaped quotes.
    const SERIES_RE = /^([a-zA-Z_:][a-zA-Z0-9_:]*)(\{(?:[^"}]|"(?:[^"\\]|\\.)*")*\})?\s+(\S+)(?:\s+-?\d+)?\s*$/;
    // #365: labelled series are kept under their full key (e.g. `x{a="b"}`, used
    // by countLabelValues) AND summed under the bare metric name, unless the
    // exporter also emits an unlabelled series of that name, which then wins.
    // So `errors_total{stage="s1"} 3` + `errors_total{stage="s2"} 4` gives
    // metrics.errors_total === 7 for the flat names updateDashboard reads.
    // #690: one exposition sample line is one series. The count is a
    // non-enumerable symbol so Object.keys / spread stay the flat map.
    const METRIC_SERIES_COUNT = Symbol('metricSeriesCount');
    function parseMetrics(text) {
        const metrics = {};
        const sums = Object.create(null);
        const unlabelled = new Set();
        let seriesCount = 0;
        for (const raw of String(text || '').split('\n')) {
            const line = raw.trim();
            if (line === '' || line.startsWith('#')) continue;
            const m = line.match(SERIES_RE);
            if (!m) continue;
            const value = parseFloat(m[3]);
            if (isNaN(value)) continue;
            seriesCount += 1;
            const name = m[1];
            const labels = m[2] || '';
            metrics[name + labels] = value;
            if (labels) sums[name] = (sums[name] || 0) + value;
            else unlabelled.add(name);
        }
        for (const name of Object.keys(sums)) {
            if (!unlabelled.has(name)) metrics[name] = sums[name];
        }
        Object.defineProperty(metrics, METRIC_SERIES_COUNT, { value: seriesCount, enumerable: false });
        return metrics;
    }
    function metricSeriesCount(metrics) {
        if (!metrics) return 0;
        const n = metrics[METRIC_SERIES_COUNT];
        return Number.isFinite(n) ? n : 0;
    }
    // #690: chart history is noise (and CPU) once a scrape is too wide or too
    // slow to parse. Defaults are the documented Control Center knobs.
    // Query params override window.CC_METRICS_FLOOD; bad values keep the default.
    // A sample trips flood only when it is strictly over a limit.
    const METRICS_FLOOD_DEFAULTS = Object.freeze({
        maxSeries: 2000,
        maxParseMs: 50,
        recoverIntervals: 3,
    });
    function finiteAtLeast(raw, min, fallback) {
        const n = Number(raw);
        if (!Number.isFinite(n) || n < min) return fallback;
        return n;
    }
    function metricsFloodLimits(source) {
        const src = source || {};
        const cfg = (src.CC_METRICS_FLOOD && typeof src.CC_METRICS_FLOOD === 'object') ? src.CC_METRICS_FLOOD : {};
        let search = '';
        if (typeof src.search === 'string') search = src.search;
        else if (src.location && typeof src.location.search === 'string') search = src.location.search;
        const params = new URLSearchParams(search);
        function pick(key, queryName, fallback, min, integer) {
            const q = params.get(queryName);
            const raw = (q != null && q !== '') ? q : cfg[key];
            let n = finiteAtLeast(raw, min, fallback);
            if (integer) n = Math.floor(n);
            if (!Number.isFinite(n) || n < min) return fallback;
            return n;
        }
        return {
            maxSeries: pick('maxSeries', 'floodMaxSeries', METRICS_FLOOD_DEFAULTS.maxSeries, 0, true),
            maxParseMs: pick('maxParseMs', 'floodMaxParseMs', METRICS_FLOOD_DEFAULTS.maxParseMs, 0, false),
            recoverIntervals: pick('recoverIntervals', 'floodRecover', METRICS_FLOOD_DEFAULTS.recoverIntervals, 1, true),
        };
    }
    // state: { degraded, calm }. Calm counts consecutive under-limit samples
    // while already degraded; one over-limit sample zeros the streak.
    function advanceMetricsFlood(state, sample, limits) {
        const limIn = limits || METRICS_FLOOD_DEFAULTS;
        const maxSeries = finiteAtLeast(limIn.maxSeries, 0, METRICS_FLOOD_DEFAULTS.maxSeries);
        const maxParseMs = finiteAtLeast(limIn.maxParseMs, 0, METRICS_FLOOD_DEFAULTS.maxParseMs);
        const recoverIntervals = Math.floor(finiteAtLeast(limIn.recoverIntervals, 1, METRICS_FLOOD_DEFAULTS.recoverIntervals));
        const prevDegraded = !!(state && state.degraded);
        const prevCalm = (state && Number.isFinite(Number(state.calm))) ? Number(state.calm) : 0;
        const seriesCount = Math.max(0, Number(sample && sample.seriesCount) || 0);
        const parseMs = Math.max(0, Number(sample && sample.parseMs) || 0);
        const overSeries = seriesCount > maxSeries;
        const overParse = parseMs > maxParseMs;
        const flooded = overSeries || overParse;
        let degraded = prevDegraded;
        let calm = prevCalm;
        let recovered = false;
        if (flooded) {
            degraded = true;
            calm = 0;
        } else if (prevDegraded) {
            calm = prevCalm + 1;
            if (calm >= recoverIntervals) {
                degraded = false;
                calm = 0;
                recovered = true;
            }
        } else {
            calm = 0;
        }
        return {
            degraded,
            calm,
            recovered,
            flooded,
            overSeries,
            overParse,
            entered: degraded && !prevDegraded,
            seriesCount,
            parseMs,
            limits: { maxSeries, maxParseMs, recoverIntervals },
        };
    }
    function metricsFloodBannerText(decision) {
        const d = decision || {};
        if (!d.degraded) return '';
        const lim = d.limits || METRICS_FLOOD_DEFAULTS;
        const series = Math.round(Number(d.seriesCount) || 0);
        const parseMs = Math.round((Number(d.parseMs) || 0) * 10) / 10;
        if (d.flooded) {
            const bits = [];
            if (d.overSeries) bits.push('series count ' + series + ' exceeds ' + lim.maxSeries);
            if (d.overParse) bits.push('parse time ' + parseMs + 'ms exceeds ' + lim.maxParseMs + 'ms');
            const why = bits.length ? bits.join(' and ') : 'the scrape is over the flood threshold';
            return 'Metrics flood: charts paused. Showing summary counters only because ' + why + '. Charts return after ' + lim.recoverIntervals + ' calm intervals.';
        }
        const left = Math.max(1, lim.recoverIntervals - (Number(d.calm) || 0));
        return 'Metrics flood: charts still paused. Showing summary counters only. Last sample is under the limit (' + series + ' series, ' + parseMs + 'ms). Charts return after ' + left + ' more calm interval' + (left === 1 ? '' : 's') + '.';
    }
    // #141: every throughput figure is items per MINUTE, computed from the real
    // time between samples (refreshes can be paused or late). Counter resets
    // and missing values read as 0 rather than negative or NaN rates.
    function ratePerMinute(current, previous, elapsedMs) {
        const c = Number(current), p = Number(previous), ms = Number(elapsedMs);
        if (!Number.isFinite(c) || !Number.isFinite(p) || !Number.isFinite(ms) || ms <= 0) return 0;
        const delta = c - p;
        if (delta <= 0) return 0;
        return delta / (ms / 60000);
    }
    // http(s) only. javascript: and other schemes are never a metrics URL (#141/#910).
    const METRICS_HTTP_RE = /^https?:\/\/[^\s]+$/i;
    function defaultMetricsUrl(loc) {
        // Same-origin proxy when the page is served. file:// has no proxy (#400).
        if (loc && /^https?:$/.test(loc.protocol)) return '/api/metrics';
        return 'http://localhost:9090/metrics';
    }
    function readMetricsQuery(loc) {
        const search = (loc && loc.search) || '';
        let params;
        try { params = new URLSearchParams(search); } catch (_) { return { present: false, url: null }; }
        if (!params.has('metrics')) return { present: false, url: null };
        const raw = params.get('metrics');
        if (raw && METRICS_HTTP_RE.test(raw)) return { present: true, url: raw };
        return { present: true, url: null };
    }
    // Second arg is either a legacy override string (window.CC_METRICS_URL) or
    // { stored, override }. stored is the localStorage value (#1020).
    function metricsChoiceArgs(storedOrOverride) {
        if (storedOrOverride && typeof storedOrOverride === 'object') {
            const stored = storedOrOverride.stored == null || storedOrOverride.stored === ''
                ? null : String(storedOrOverride.stored);
            const override = storedOrOverride.override ? String(storedOrOverride.override) : null;
            return { stored, override };
        }
        if (storedOrOverride) return { stored: null, override: String(storedOrOverride) };
        return { stored: null, override: null };
    }
    // #1020: ?metrics=http(s) > localStorage > window.CC_METRICS_URL > relative
    // /api/metrics. A present but rejected ?metrics= does not use storage or the
    // baked override — the operator is told the default is in use (#910).
    function metricsEndpoint(loc, storedOrOverride) {
        const choice = metricsChoiceArgs(storedOrOverride);
        const q = readMetricsQuery(loc);
        if (q.url) return { url: q.url, source: 'query' };
        if (q.present) return { url: defaultMetricsUrl(loc), source: 'default', rejectedQuery: true };
        if (choice.stored && METRICS_HTTP_RE.test(choice.stored)) return { url: choice.stored, source: 'storage' };
        if (choice.override) return { url: choice.override, source: 'override' };
        return { url: defaultMetricsUrl(loc), source: 'default' };
    }
    function resolveMetricsUrl(loc, storedOrOverride) {
        return metricsEndpoint(loc, storedOrOverride).url;
    }
    function metricsEndpointLabel(endpoint, loc) {
        if (!endpoint || !endpoint.source) return '';
        if (endpoint.source === 'query') return 'Override from ?metrics= (saved in this browser)';
        if (endpoint.source === 'storage') return 'Remembered in this browser';
        if (endpoint.source === 'override') return 'Set by window.CC_METRICS_URL';
        const relative = loc && /^https?:$/.test(loc.protocol);
        const base = relative ? 'Relative default' : 'Default exporter URL';
        return endpoint.rejectedQuery ? base + ' (invalid ?metrics= ignored)' : base;
    }
    // #401: /api/queues payload -> rows for the System tab. Redis down (ok:false)
    // is reported as an error, never as zero-depth queues.
    function queueDepthRows(payload) {
        if (!payload || payload.ok !== true || !Array.isArray(payload.queues)) {
            const why = payload && typeof payload.error === 'string' ? payload.error : 'no data';
            return { error: `Queue depths unavailable: ${why}`, rows: [] };
        }
        const rows = payload.queues
            .filter(q => q && typeof q.key === 'string')
            .map(q => ({
                key: q.key,
                type: typeof q.type === 'string' ? q.type : 'unknown',
                depth: Number.isFinite(Number(q.depth)) ? Number(q.depth) : null,
            }));
        return { error: null, rows };
    }
    // #910: an explicit ?metrics= that we refuse must be reported, not silently
    // replaced by the default (the operator would watch the wrong exporter).
    function metricsUrlProblem(loc) {
        const search = (loc && loc.search) || '';
        const raw = new URLSearchParams(search).get('metrics');
        if (raw === null) return null;
        if (/^https?:\/\/[^\s]+$/i.test(raw)) return null;
        const shown = raw.length > 80 ? raw.slice(0, 80) + '\u2026' : raw;
        return `Ignored ?metrics=${JSON.stringify(shown)}: only http(s):// URLs are allowed; using the default exporter URL.`;
    }
    // #906: split text into plain and http(s)-link segments so callers can build
    // DOM nodes (textContent / href) instead of HTML strings. Trailing
    // punctuation is kept out of the link. Other schemes are never links.
    function splitLinks(text) {
        const s = String(text ?? '');
        const out = [];
        const re = /https?:\/\/[^\s<>"']+/gi;
        let last = 0;
        let m;
        while ((m = re.exec(s)) !== null) {
            let url = m[0];
            const trail = url.match(/[.,;:!?)\]]+$/);
            if (trail) url = url.slice(0, -trail[0].length);
            if (m.index > last) out.push({ text: s.slice(last, m.index) });
            out.push({ text: url, href: url });
            last = m.index + url.length;
            re.lastIndex = last;
        }
        if (last < s.length) out.push({ text: s.slice(last) });
        return out;
    }
    // #988: a target=_blank page can set window.opener unless rel includes
    // noopener. noreferrer also drops the Referer. Grafana, docs, and activity
    // URLs that open a new tab must go through applyExternalLink. Same-document
    // fragments and downloads do not.
    const EXTERNAL_LINK_REL = 'noopener noreferrer';
    function applyExternalLink(anchor, href) {
        if (anchor == null || typeof anchor !== 'object') {
            throw new TypeError('applyExternalLink requires an anchor element');
        }
        if (href != null) anchor.href = String(href);
        anchor.target = '_blank';
        anchor.rel = EXTERNAL_LINK_REL;
        return anchor;
    }
    function formatNumber(num) {
        num = Number(num) || 0;
        if (num >= 1000000) return (num / 1000000).toFixed(1) + 'M';
        if (num >= 1000) return (num / 1000).toFixed(1) + 'K';
        return Math.round(num).toLocaleString('en-US');
    }
    // #965: chart hover keeps the full value. Axis ticks use formatNumber (K/M).
    function formatPreciseNumber(num) {
        if (num === null || num === undefined || num === '') return '';
        const n = Number(num);
        if (!Number.isFinite(n)) return '';
        return n.toLocaleString('en-US', { maximumFractionDigits: 20, useGrouping: true });
    }
    function formatBytes(bytes) {
        bytes = Number(bytes) || 0;
        if (bytes >= 1073741824) return (bytes / 1073741824).toFixed(2) + ' GB';
        if (bytes >= 1048576) return (bytes / 1048576).toFixed(2) + ' MB';
        if (bytes >= 1024) return (bytes / 1024).toFixed(2) + ' KB';
        return bytes + ' B';
    }
    // #364: a missing or zero epoch rendered "Invalid Date" (or 1970). Show a
    // dash instead so "never updated" reads as that, not as a bug.
    function formatEpochTime(seconds) {
        const n = Number(seconds);
        if (!Number.isFinite(n) || n <= 0) return '\u2014';
        const d = new Date(n * 1000);
        return isNaN(d.getTime()) ? '\u2014' : d.toLocaleTimeString();
    }
    // #389: count distinct values of `label` across series whose name contains
    // `nameFragment` (e.g. tables reporting delta_lake_records). null when no
    // such series exists, so the caller can say "not reported" instead of
    // inventing a number.
    function countLabelValues(metrics, nameFragment, label) {
        const seen = new Set();
        const re = new RegExp(label + '="([^"]*)"');
        for (const key of Object.keys(metrics || {})) {
            if (!key.includes(nameFragment)) continue;
            const m = key.match(re);
            if (m) seen.add(m[1]);
        }
        return seen.size > 0 ? seen.size : null;
    }
    // #987: a missing stage series is not a zero. Only a finite number counts
    // as present, so a key that is absent, null, or NaN stays "not reported"
    // while a real 0 still displays as 0.
    function stageMetricReading(metrics, key) {
        if (!metrics || typeof metrics !== 'object') return { missing: true, value: null };
        if (!Object.prototype.hasOwnProperty.call(metrics, key)) return { missing: true, value: null };
        const raw = metrics[key];
        if (typeof raw !== 'number' || !Number.isFinite(raw)) return { missing: true, value: null };
        return { missing: false, value: raw };
    }
    function stageMetricNumber(reading) {
        return reading && reading.missing === false ? reading.value : 0;
    }
    function stageMetricText(reading, presentText) {
        if (!reading || reading.missing) return '\u2014';
        return String(presentText);
    }
    // Present 0 stays "0x". Callers must not use this for a missing series;
    // stageMetricText already substitutes an em dash in that case.
    function stageCompressionLabel(value) {
        const n = Number(value);
        if (!Number.isFinite(n) || n <= 0) return '0x';
        return (1 / n).toFixed(0) + 'x';
    }
    // Which pipeline stages are currently doing work (#976). Order matches the
    // four Pipeline-tab stage cards. A stage is active when its per-interval
    // rate is a finite number above `threshold`; missing/NaN rates (series not
    // exported, first sample) count as idle rather than guessing.
    const STAGE_RATE_KEYS = ['urls', 'pages', 'summaries', 'largeDocs'];
    function stageActivity(rates, threshold = 0) {
        return STAGE_RATE_KEYS.map(k => {
            const v = Number(rates && rates[k]);
            return Number.isFinite(v) && v > threshold;
        });
    }
    // #384: badge state for the four Overview stage cards, derived from the
    // live sample instead of hardcoded text. Order matches the stage cards.
    // 'running' when the stage's per-interval rate is positive or work is
    // queued behind it, 'standby' when the rate is ~0 with an empty queue,
    // 'unknown' when the exporter has not reported the stage's counter series
    // (never invent a state; the fetch-failure path repaints them as Unknown).
    const STAGE_BADGE_DEFS = [
        { metric: 'stage1_urls_discovered_total', rate: 'urls', counters: ['stage1_urls_queued_total'], queues: ['priority_queue'] },
        { metric: 'stage2_pages_analyzed_total', rate: 'pages', counters: [], queues: ['stage2_queue'] },
        { metric: 'stage3_summaries_created_total', rate: 'summaries', counters: [], queues: ['stage3_queue'] },
        { metric: 'stage4_large_doc_summaries_total', rate: 'largeDocs', counters: [], queues: ['stage4_queue'] },
    ];
    function stageQueueBacklog(metrics, queueNames) {
        let total = 0;
        for (const key of Object.keys(metrics || {})) {
            const m = key.match(/^redis_queue_length\{.*\bqueue="([^"]+)"/);
            if (m && queueNames.includes(m[1])) {
                const v = Number(metrics[key]);
                if (Number.isFinite(v) && v > 0) total += v;
            }
        }
        return total;
    }
    function stageBadgeStates(metrics, rates) {
        const m = metrics || {};
        return STAGE_BADGE_DEFS.map(def => {
            if (!Number.isFinite(Number(m[def.metric]))) return 'unknown';
            const rate = Number(rates && rates[def.rate]);
            if (Number.isFinite(rate) && rate > 0) return 'running';
            const backlog = def.counters.reduce((sum, k) => sum + (Number(m[k]) || 0), 0)
                + stageQueueBacklog(m, def.queues);
            return backlog > 0 ? 'running' : 'standby';
        });
    }
    // #412: live job progress strip. Counters come from the same sample as the
    // stage cards. A series that is not exported is null ("not reported"), never 0,
    // and no metrics at all is the empty state.
    const JOB_PROGRESS_STAGES = [
        { key: 'stage1', label: 'URLs discovered', metric: 'stage1_urls_discovered_total', rate: 'urls' },
        { key: 'stage2', label: 'Pages analyzed', metric: 'stage2_pages_analyzed_total', rate: 'pages' },
        { key: 'stage3', label: 'Summaries', metric: 'stage3_summaries_created_total', rate: 'summaries' },
        { key: 'stage4', label: 'Large-doc summaries', metric: 'stage4_large_doc_summaries_total', rate: 'largeDocs' },
    ];
    function jobProgress(metrics, rates) {
        const m = metrics || {};
        const finite = v => (typeof v === 'number' && Number.isFinite(v) ? v : null);
        const stages = JOB_PROGRESS_STAGES.map(s => ({
            key: s.key,
            label: s.label,
            total: finite(m[s.metric]),
            perMinute: finite(rates && rates[s.rate]),
        }));
        const reported = stages.some(s => s.total !== null);
        const queueDepth = finite(m['redis_queue_length']);
        const moving = stages.some(s => s.perMinute > 0);
        const state = !reported ? 'empty' : (moving || m['pipeline_running'] === 1) ? 'running' : 'idle';
        return { state, stages, queueDepth, urlsPerMinute: stages[0].perMinute };
    }
    // Doughnut legend layout by canvas width (#977): beside the ring when the
    // card is wide (a doughnut leaves horizontal space unused), compact labels
    // underneath when narrow so the legend never clips or eats the ring.
    function doughnutLegendLayout(width) {
        if (Number(width) >= 480) {
            return { position: 'right', labels: { boxWidth: 14, padding: 12, font: { size: 12 } } };
        }
        return { position: 'bottom', labels: { boxWidth: 10, padding: 6, font: { size: 11 } } };
    }
    // Comparison mode (#1035). The metrics feed does not publish previous-hour
    // averages yet. A missing or non-finite gauge stays a dashed placeholder
    // (flat zero); a finite gauge replaces that series with a horizontal line.
    const COMPARISON_BASELINE_ROLE = 'prev-hour';
    const PREV_HOUR_AVG_KEYS = {
        urls: 'stage1_urls_discovered_prev_hour_avg',
        pages: 'stage2_pages_analyzed_prev_hour_avg',
        summaries: 'stage3_summaries_created_prev_hour_avg',
        urlsRate: 'stage1_urls_per_min_prev_hour_avg',
        pagesRate: 'stage2_pages_per_min_prev_hour_avg',
    };
    function finiteNumberOrNull(value) {
        if (value == null || value === '') return null;
        const n = Number(value);
        return Number.isFinite(n) ? n : null;
    }
    function readPrevHourAverage(metrics, seriesKey) {
        const name = PREV_HOUR_AVG_KEYS[seriesKey];
        if (!name) return null;
        return finiteNumberOrNull(metrics && metrics[name]);
    }
    function comparisonBaselineSeries(pointCount, average) {
        const n = Math.max(0, Math.floor(Number(pointCount) || 0));
        const value = finiteNumberOrNull(average);
        const placeholder = value === null;
        const data = [];
        for (let i = 0; i < n; i++) data.push(placeholder ? 0 : value);
        return {
            ccBaseline: COMPARISON_BASELINE_ROLE,
            label: placeholder ? 'Previous hour (placeholder)' : 'Previous hour avg',
            data: data,
            placeholder: placeholder,
            borderDash: [6, 4],
            borderWidth: 2,
            pointRadius: 0,
            pointHoverRadius: 0,
            fill: false,
            tension: 0,
            borderColor: '#475569',
            backgroundColor: 'transparent',
        };
    }
    function comparisonNote(enabled, placeholderCount, realCount) {
        if (!enabled) return '';
        const placeholders = Number(placeholderCount) || 0;
        const reals = Number(realCount) || 0;
        if (reals > 0 && placeholders === 0) {
            return 'Comparison on. Dashed lines are the previous hour average.';
        }
        if (reals > 0 && placeholders > 0) {
            return 'Comparison on. Dashed lines use previous-hour averages where the metrics feed provides them; other series stay on the placeholder baseline.';
        }
        if (placeholders === 0) {
            return 'Comparison on. Placeholder baseline is ready and will overlay the line charts when they are available.';
        }
        return 'Comparison on. Showing a dashed placeholder baseline until previous-hour averages are in the metrics feed.';
    }
    // Single refresh scheduler (#986). Owns the only fetch timer and records
    // when the next fetch will start, so the visible countdown is derived from
    // `nextFetchAt` instead of a second, independently ticking counter that
    // drifted against the real poll. Timers/clock are injectable for tests.
    function createRefreshScheduler(opts) {
        let interval = opts.interval;
        const doFetch = opts.fetch;
        const now = opts.now || (() => Date.now());
        const setT = opts.setTimeout || ((fn, ms) => setTimeout(fn, ms));
        const clearT = opts.clearTimeout || ((id) => clearTimeout(id));
        let timer = null;
        let nextAt = null;
        let paused = false;
        let inFlight = null;

        function cancel() {
            if (timer !== null) clearT(timer);
            timer = null;
            nextAt = null;
        }
        function schedule() {
            cancel();
            if (paused) return;
            nextAt = now() + interval;
            timer = setT(run, interval);
        }
        function run() {
            if (inFlight) return inFlight;
            cancel(); // countdown reads 0 while the fetch is running
            let started;
            try {
                started = Promise.resolve(doFetch()); // starts synchronously at 0
            } catch (err) {
                started = Promise.reject(err);
            }
            inFlight = started
                .catch(() => {})
                .then(() => { inFlight = null; schedule(); });
            return inFlight;
        }
        return {
            start: run,
            refreshNow: run,
            setPaused(p) {
                paused = !!p;
                if (paused) cancel();
                else if (!inFlight && timer === null) schedule();
            },
            // #1015: change the poll interval; a pending wait restarts with the new length.
            setInterval(ms) {
                const v = Number(ms);
                if (!Number.isFinite(v) || v <= 0) return;
                interval = v;
                if (timer !== null) schedule();
            },
            getInterval: () => interval,
            isPaused: () => paused,
            isFetching: () => inFlight !== null,
            nextFetchAt: () => nextAt,
            // Whole seconds until the next fetch starts; 0 while fetching,
            // null while paused.
            secondsRemaining() {
                if (paused) return null;
                if (nextAt === null) return 0;
                return Math.max(0, Math.ceil((nextAt - now()) / 1000));
            },
        };
    }
    // #945: one source of truth for the tab title and the topbar status.
    // kind is the metrics-fetch outcome ('online' | 'never' | 'offline');
    // pipelineRunning is the optional `pipeline_running` gauge (0 => stopped).
    function connectionState(kind, pipelineRunning, failures) {
        if (kind === 'online') {
            if (pipelineRunning === 0) {
                return { key: 'stopped', title: 'OFFLINE', glyph: '\u25CB', top: '\u25D0 Pipeline offline' };
            }
            return { key: 'online', title: 'ONLINE', glyph: '\u25CF', top: '\u25CF Online' };
        }
        const n = Math.max(0, Math.floor(Number(failures) || 0));
        const suffix = n > 1 ? ' (' + n + ' failed)' : '';
        if (kind === 'never') {
            return { key: 'never', title: 'ERROR' + suffix, glyph: '\u26A0', top: '\u25CB Not connected' };
        }
        return { key: 'offline', title: 'ERROR' + suffix, glyph: '\u26A0', top: '\u25CF Disconnected' };
    }
    function documentTitle(state, baseTitle) {
        const base = String(baseTitle || '').trim();
        const head = state.glyph + ' ' + state.title;
        return base ? head + ' \u00B7 ' + base : head;
    }
    // #962: what (if anything) to say to screen readers for a new activity
    // item. Identical consecutive messages (e.g. "Failed to fetch metrics"
    // every poll during an outage) are spoken once per repeatMs.
    const ACTIVITY_SPOKEN_TYPE = { success: 'Success', warning: 'Warning', danger: 'Error', info: 'Info', timeout: 'Timeout' };
    function createActivityAnnouncer(opts) {
        const o = opts || {};
        const now = o.now || (() => Date.now());
        const repeatMs = o.repeatMs == null ? 300000 : o.repeatMs;
        let lastKey = null;
        let lastAt = -Infinity;
        return {
            text(type, message) {
                const msg = String(message == null ? '' : message).replace(/\s+/g, ' ').trim();
                if (!msg) return null;
                const label = ACTIVITY_SPOKEN_TYPE[type] || 'Info';
                const key = label + '\u0000' + msg;
                const t = now();
                if (key === lastKey && t - lastAt < repeatMs) return null;
                lastKey = key;
                lastAt = t;
                return label + ': ' + msg;
            },
        };
    }
    // #1031/#1032: one metrics request at a time, bounded by a timeout. Starting a
    // new request aborts the previous one (its rejection has superseded=true so
    // callers can ignore it); a request still running after timeoutMs is
    // aborted and rejects with timedOut=true.
    function createMetricsFetcher(opts) {
        const o = opts || {};
        const doFetch = o.fetch;
        const timeoutMs = o.timeoutMs || 4000;
        const AC = o.AbortController || (typeof AbortController !== 'undefined' ? AbortController : null);
        const setT = o.setTimeout || ((fn, ms) => setTimeout(fn, ms));
        const clearT = o.clearTimeout || ((id) => clearTimeout(id));
        let current = null;
        function fetchText(url) {
            if (current) { current.superseded = true; if (current.ctrl) current.ctrl.abort(); }
            const req = { ctrl: AC ? new AC() : null, superseded: false, timedOut: false };
            current = req;
            const timer = setT(() => { req.timedOut = true; if (req.ctrl) req.ctrl.abort(); }, timeoutMs);
            const init = req.ctrl ? { signal: req.ctrl.signal } : {};
            return Promise.resolve()
                .then(() => doFetch(url, init))
                .then(response => {
                    if (!response.ok) throw new Error(`HTTP ${response.status}: ${response.statusText}`);
                    return response.text();
                })
                .catch(err => {
                    let e = err;
                    if (req.timedOut) {
                        e = new Error(`Timed out after ${Math.round(timeoutMs / 100) / 10}s`);
                        e.timedOut = true;
                    } else if (req.superseded) {
                        e = new Error('Superseded by a newer request');
                        e.superseded = true;
                    }
                    throw e;
                })
                .finally(() => { clearT(timer); if (current === req) current = null; });
        }
        return { fetchText, inFlight: () => current !== null, timeoutMs };
    }
    // #1015: allowed auto-refresh intervals (ms); anything else falls back to 5s.
    const REFRESH_INTERVAL_CHOICES = [5000, 10000, 30000];
    function parseRefreshInterval(value, fallback = 5000) {
        const v = Number(value);
        return REFRESH_INTERVAL_CHOICES.includes(v) ? v : fallback;
    }
    // #1016: card density. Only "compact" is remembered; anything else is comfortable.
    function parseDensity(value) {
        return String(value == null ? '' : value).trim().toLowerCase() === 'compact' ? 'compact' : 'comfortable';
    }
    function nextDensity(value) {
        return parseDensity(value) === 'compact' ? 'comfortable' : 'compact';
    }
    // #952/#1010: keyboard shortcuts. Digits 1..N pick the Nth visible tab, R
    // refreshes. #556: S starts a job (see jobStartShortcutDecision), P pauses or
    // resumes auto-refresh, E exports the activity log as JSON and C as CSV.
    // Ignored with modifier keys, during IME composition, or while typing in a
    // form field / contenteditable.
    // #952/#1010/#1008: keyboard shortcuts. Digits 1..N pick the Nth visible tab,
    // R refreshes, ? opens the shortcut map, Escape closes it. Ignored with
    // modifier keys, during IME composition, or while typing in a form field /
    // contenteditable (so ? inside an input does not open the map).
    function shortcutAction(event, tabNames) {
        if (!event || event.defaultPrevented || event.isComposing) return null;
        if (event.ctrlKey || event.metaKey || event.altKey) return null;
        const t = event.target || {};
        const tag = String(t.tagName || '').toUpperCase();
        if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT' || t.isContentEditable) return null;
        const key = String(event.key || '');
        if (/^[1-9]$/.test(key)) {
            const tab = (tabNames || [])[Number(key) - 1];
            return tab ? { type: 'tab', tab } : null;
        }
        if (key === 'r' || key === 'R') return { type: 'refresh' };
        if (key === '?') return { type: 'help' };
        if (key === 'Escape' || key === 'Esc') return { type: 'dismiss' };
        // Holding a key must not repeat a job start, a pause toggle, or an export.
        if (event.repeat) return null;
        const letter = key.toLowerCase();
        if (letter === 's') return { type: 'job-start' };
        if (letter === 'p') return { type: 'pause' };
        if (letter === 'e') return { type: 'export', format: 'json' };
        if (letter === 'c') return { type: 'export', format: 'csv' };
        return null;
    }
    // #556: S runs only while the Start control is enabled, so it is off whenever
    // the button is (the job API is not connected yet; a future role check will
    // disable the button the same way). A blocked press returns the sentence to
    // announce, so a keyboard user hears why nothing ran.
    function jobStartShortcutDecision(startControl) {
        if (startControl && !startControl.disabled) return { run: true };
        return { run: false, message: 'Start is unavailable: it needs the job API (#147).' };
    }
    // #1008: rows for the ? overlay. Tab digits follow the visible tab count
    // (same 1..9 cap as shortcutHintText). `keys` is a display label.
    function shortcutMapEntries(tabCount) {
        const n = Math.min(Math.max(0, Number(tabCount) || 0), 9);
        const rows = [];
        if (n > 0) {
            rows.push({ keys: n === 1 ? '1' : '1\u2013' + n, action: 'Switch tabs' });
        }
        rows.push({ keys: 'R', action: 'Refresh metrics' });
        rows.push({ keys: '?', action: 'Show this shortcut list' });
        rows.push({ keys: 'Esc', action: 'Close this dialog' });
        return rows;
    }
    // #1034: a deep link (?tab= / #tab) wins; otherwise the remembered tab if it
    // still exists; otherwise null (keep the default tab).
    function pickInitialTab(deepLink, stored, validTabs) {
        const valid = new Set(validTabs || []);
        if (deepLink && valid.has(deepLink)) return deepLink;
        if (stored && valid.has(stored)) return stored;
        return null;
    }
    // #1037: danger chime is opt-in. Missing or unrecognised storage stays off.
    function parseDangerSoundEnabled(stored) {
        if (stored === true || stored === 1) return true;
        if (stored == null || stored === false || stored === 0) return false;
        const s = String(stored).trim().toLowerCase();
        return s === '1' || s === 'true' || s === 'on' || s === 'yes';
    }
    // Play only for a new danger row, and only when the operator turned sound
    // on. reducedMotion and prefersMuted win over the toggle. announced false
    // is a repeat the activity announcer already suppressed.
    function dangerSoundDecision(opts) {
        const o = opts || {};
        if (String(o.type || '') !== 'danger') return { play: false, reason: 'not-danger' };
        if (!parseDangerSoundEnabled(o.enabled)) return { play: false, reason: 'off' };
        if (o.reducedMotion) return { play: false, reason: 'reduced-motion' };
        if (o.prefersMuted) return { play: false, reason: 'prefers-muted' };
        if (o.announced === false) return { play: false, reason: 'repeat' };
        return { play: true, reason: 'danger' };
    }
    // #973: confirm-before-leave is opt-in. Missing or unrecognised storage stays off.
    function parseLeaveGuardEnabled(stored) {
        return parseDangerSoundEnabled(stored);
    }
    // Newest-first activity log. A danger row inside this window is live error
    // context. Rows restored from before a reload are stale and do not count.
    const LEAVE_GUARD_RECENT = 10;
    function leaveGuardStatusIsError(status) {
        const s = String(status == null ? '' : status).trim();
        if (s === 'never' || s === 'offline' || s === 'error') return true;
        return s.indexOf('ERROR') === 0;
    }
    function leaveGuardShouldPrompt(opts) {
        const o = opts || {};
        if (!parseLeaveGuardEnabled(o.enabled)) return { prompt: false, reason: 'off' };
        if (leaveGuardStatusIsError(o.status)) return { prompt: true, reason: 'error' };
        const items = Array.isArray(o.activityLog) ? o.activityLog : [];
        let windowSize = LEAVE_GUARD_RECENT;
        if (o.recent != null) {
            const n = Math.floor(Number(o.recent));
            windowSize = Number.isFinite(n) && n >= 0 ? n : LEAVE_GUARD_RECENT;
        }
        for (let i = 0; i < items.length && i < windowSize; i++) {
            const item = items[i];
            if (!item || item.restored) continue;
            if (String(item.type || '') === 'danger') return { prompt: true, reason: 'danger' };
        }
        return { prompt: false, reason: 'clear' };
    }
    // #984: activity text is plain text (textContent). `<` and `>` from a
    // metric or error string are escaped so the stored line cannot be a tag
    // if it is later copied into HTML. Quotes and `&` stay, so a rejected
    // ?metrics= value remains readable. A second pass is a no-op.
    function escapeActivityText(value) {
        return String(value)
            .replace(/[\u0000-\u001F\u007F]/g, ' ')
            .replace(/</g, '&lt;')
            .replace(/>/g, '&gt;');
    }
    // Counts use formatNumber. A short non-integer (timeout seconds) keeps
    // its decimals; NaN and Infinity become 0 rather than "NaN" or an object
    // string.
    function safeActivityNumber(num) {
        if (typeof num !== 'number' || !Number.isFinite(num)) return '0';
        if (!Number.isInteger(num) && Math.abs(num) < 1000) {
            const text = String(Math.round(num * 1000) / 1000);
            return /^-?\d+(\.\d+)?$/.test(text) ? text : '0';
        }
        return formatNumber(num);
    }
    function formatActivityValue(value) {
        if (value == null) return '';
        if (typeof value === 'number') return safeActivityNumber(value);
        if (typeof value === 'bigint') return safeActivityNumber(Number(value));
        if (typeof value === 'boolean') return value ? 'true' : 'false';
        if (typeof value === 'string') return escapeActivityText(value);
        return '';
    }
    // #984: every activity line. `template` is a trusted literal with {name}
    // holes; only `params` are formatted. Unknown types become info.
    function formatActivity(type, template, params) {
        const rawType = typeof type === 'string' ? type : '';
        const safeType = /^[a-z][a-z0-9-]{0,31}$/.test(rawType) ? rawType : 'info';
        const tpl = typeof template === 'string' ? template : '';
        const bag = params && typeof params === 'object' ? params : null;
        let message = tpl;
        if (bag) {
            message = tpl.replace(/\{([A-Za-z_][A-Za-z0-9_]*)\}/g, (full, name) => {
                if (!Object.prototype.hasOwnProperty.call(bag, name)) return full;
                return formatActivityValue(bag[name]);
            });
        }
        message = escapeActivityText(message).slice(0, ACTIVITY_LOG_TEXT_MAX);
        return { type: safeType, message };
    }
    // #767: a timed-out metrics request is its own activity type, not a generic error.
    function metricsFailureActivity(error, timeoutMs) {
        if (error && error.timedOut) {
            const secs = Math.round((Number(timeoutMs) || 0) / 100) / 10;
            return formatActivity('timeout', 'Metrics request timed out after {secs}s and was aborted', { secs: secs });
        }
        const raw = error && error.message ? error.message : String(error);
        const detail = typeof raw === 'string' ? raw : String(raw);
        return formatActivity('danger', 'Failed to fetch metrics: {detail}', { detail: detail });
    }
    // #1027: Activity-tab chips. An empty selection shows every level; otherwise
    // only the pressed levels. Counts cover the whole log, not the filtered slice.
    const ACTIVITY_LEVELS = ['success', 'warning', 'danger', 'timeout', 'info'];
    function activityLevelCounts(items) {
        const counts = {};
        for (const level of ACTIVITY_LEVELS) counts[level] = 0;
        for (const item of items || []) {
            const type = item && item.type;
            if (Object.prototype.hasOwnProperty.call(counts, type)) counts[type] += 1;
        }
        return counts;
    }
    function activityLevelSelection(selected) {
        if (selected == null) return [];
        if (typeof selected === 'string') return selected ? [selected] : [];
        return Array.from(selected).filter(level => level);
    }
    function filterActivityItems(items, selected) {
        const list = Array.isArray(items) ? items : [];
        const levels = activityLevelSelection(selected);
        if (levels.length === 0) return list.slice();
        const on = new Set(levels);
        return list.filter(item => item && on.has(item.type));
    }
    function toggleActivityLevel(selected, level) {
        const next = new Set(activityLevelSelection(selected));
        if (!level) return next;
        if (next.has(level)) next.delete(level);
        else next.add(level);
        return next;
    }
    // #1028: case-insensitive substring over activity message text. A blank
    // query matches every item. Not a regex: "." and "(" are literal. Order
    // is preserved and the input array is not mutated. Non-arrays yield [].
    function filterActivityMessages(items, query) {
        const list = Array.isArray(items) ? items : [];
        const q = String(query == null ? '' : query).trim().toLowerCase();
        if (!q) return list.slice();
        const out = [];
        for (const item of list) {
            const msg = String(item && item.message != null ? item.message : '').toLowerCase();
            if (msg.includes(q)) out.push(item);
        }
        return out;
    }
    // Empty string when the query is blank (the status stays hidden). Counts
    // are of the capped Activity-tab buffer, not the overview feed.
    function activityFilterStatus(shown, total, query) {
        const q = String(query == null ? '' : query).trim();
        if (!q) return '';
        const n = Math.max(0, Math.floor(Number(shown) || 0));
        const t = Math.max(0, Math.floor(Number(total) || 0));
        if (n === 0) return `No activity matches "${q}".`;
        return `Showing ${n} of ${t}`;
    }
    // #961: cleared or unused feeds. A non-empty log that a chip or a search
    // filters down to nothing is not this case.
    const ACTIVITY_EMPTY_COPY = 'No activity yet';
    function activityEmptyCopy(logLength) {
        if (typeof logLength !== 'number' || !Number.isFinite(logLength) || logLength > 0) return null;
        return ACTIVITY_EMPTY_COPY;
    }
    // #503: on-screen hint text for the digit shortcuts.
    // #503/#1008: on-screen hint. The trailing "? list" is how the map is found.
    function shortcutHintText(tabCount) {
        const n = Math.min(Math.max(0, Number(tabCount) || 0), 9);
        const tail = ' \u00b7 ? list';
        if (n === 0) return 'Shortcut: R refresh' + tail;
        return `Shortcuts: ${n === 1 ? '1' : '1\u2013' + n} switch tabs \u00b7 R refresh` + tail;
    }
    // #153 / #1026: WAI-ARIA tabs keyboard model. Index of the tab to focus
    // for `key` from `index` among `count` tabs (wrapping), or null if not a
    // tab key. When `rtl` is true, horizontal arrows follow the writing
    // direction (ArrowLeft moves to the next tab).
    function tabKeyTarget(key, index, count, rtl) {
        const n = Math.floor(Number(count) || 0);
        if (n <= 0) return null;
        const i = Math.min(Math.max(Math.floor(Number(index) || 0), 0), n - 1);
        let k = key;
        if (rtl && (k === 'ArrowLeft' || k === 'Left' || k === 'ArrowRight' || k === 'Right')) {
            k = (k === 'ArrowLeft' || k === 'Left') ? 'ArrowRight' : 'ArrowLeft';
        }
        switch (k) {
            case 'ArrowRight': case 'Right': return (i + 1) % n;
            case 'ArrowLeft': case 'Left': return (i - 1 + n) % n;
            case 'Home': return 0;
            case 'End': return n - 1;
            default: return null;
        }
    }
    // #941: Stage 1 job mode copy. Status strings and next actions must match
    // src/stage1/rustmapper_degraded_copy.py (and the runbook). No crawl.
    const RUSTMAPPER_DEGRADED = {
        intro: 'Stage 1 job mode (sitemap-first) prints one mode status and one reason status when rustmapper discovery degrades. The same words are used in Control Center and the CLI. Choosing the mode at runtime remains issue 587; this is the operator copy only.',
        runbook: 'Scraping_project/docs/runbooks/rustmapper_discovery_degraded.md',
        modes: [
            {
                status: 'abort',
                label: 'Abort',
                when: 'The Stage 1 job stops. An empty or crashed rustmapper run is not a successful discovery and must not seed Stage 2.',
                nextAction: 'Leave the job failed. Read the reason string on the job. Do not resume, and do not start Python sitemap discovery, unless you switch this job to fallback_python.',
            },
            {
                status: 'fallback_python',
                label: 'Fallback Python',
                when: 'Rustmapper is not the seed source for this job. Stage 1 continues with SitemapParser or Scout.',
                nextAction: 'Confirm the handoff discovery_source is sitemap_parser or scout. A missing rustmapper sitemap.jsonl is not zero Python URLs. If Python is also empty, that is an empty handoff (ack or skip Stage 2), not a rustmapper success.',
            },
            {
                status: 'resume_data_dir',
                label: 'Resume data-dir',
                when: 'The same rustmapper data-dir (WAL and sitemap.jsonl) should continue. A new directory is a different crawl.',
                nextAction: 'Run rustmapper resume --data-dir <that dir> (from source: cargo run --release -- resume --data-dir <dir>). Use the job existing data-dir. Do not delete the WAL. Enqueue only after the handoff status is success.',
            },
        ],
        reasons: [
            {
                status: 'install_missing',
                label: 'Install missing',
                mode: 'abort',
                nextAction: 'Install rustmapper, or switch the job to fallback_python. Do not resume a data-dir that was never created.',
            },
            {
                status: 'crawl_empty',
                label: 'Empty frontier',
                mode: 'abort',
                nextAction: 'Do not enqueue. Empty discovery is not success. If sitemap.jsonl has URLs, the job is not empty; check the handoff. Otherwise fix seeds or switch to fallback_python.',
            },
            {
                status: 'timeout_storm',
                label: 'Timeout storm',
                mode: 'resume_data_dir',
                nextAction: 'Prefer sitemap seeding and a shorter timeout (--timeout 5, --seeding-strategy sitemap, per Rust-sitemap troubleshooting), then resume the same data-dir. Use fallback_python if this job cannot wait.',
            },
            {
                status: 'oom',
                label: 'Out of memory',
                mode: 'resume_data_dir',
                nextAction: 'Lower workers (--workers 64 is the Rust-sitemap relief valve) and resume the same data-dir. Do not raise workers first.',
            },
            {
                status: 'crash',
                label: 'Crash',
                mode: 'resume_data_dir',
                nextAction: 'Resume the same data-dir. If resume fails again, abort or switch to fallback_python. Do not start a second data-dir for this job.',
            },
            {
                status: 'sitemap_jsonl_missing',
                label: 'sitemap.jsonl missing',
                mode: 'abort',
                nextAction: 'Abort. fallback_python only when this job mode allows Python discovery. resume_data_dir only when that data-dir already exists.',
            },
        ],
    };
    function rustmapperDegradedModes() {
        return {
            intro: RUSTMAPPER_DEGRADED.intro,
            runbook: RUSTMAPPER_DEGRADED.runbook,
            modes: RUSTMAPPER_DEGRADED.modes.map(row => ({
                status: row.status,
                label: row.label,
                when: row.when,
                nextAction: row.nextAction,
            })),
            reasons: RUSTMAPPER_DEGRADED.reasons.map(row => ({
                status: row.status,
                label: row.label,
                mode: row.mode,
                nextAction: row.nextAction,
            })),
        };
    }
    // #1033: side panel for one pipeline stage. Metrics are a subset of the
    // card (not every line). Job and queue hrefs are fragments only —
    // those views do not exist yet (`placeholder: true`).
    const STAGE_DRILLDOWNS = [
        {
            stage: 1,
            title: 'URL Discovery',
            metrics: [
                { id: 'pipeline-s1-discovered', label: 'URLs Discovered' },
                { id: 'pipeline-s1-queued', label: 'Queued for Stage 2' },
            ],
        },
        {
            stage: 2,
            title: 'Page Analysis',
            metrics: [
                { id: 'pipeline-s2-analyzed', label: 'Pages Analyzed' },
                { id: 'pipeline-s2-quality', label: 'Quality Documents' },
            ],
        },
        {
            stage: 3,
            title: 'Summarization',
            metrics: [
                { id: 'pipeline-s3-summaries', label: 'Summaries Created' },
                { id: 'pipeline-s3-rate', label: 'Processing Rate' },
            ],
        },
        {
            stage: 4,
            title: 'Large Documents',
            metrics: [
                { id: 'pipeline-s4-summaries', label: 'Large Summaries' },
                { id: 'pipeline-s4-rate', label: 'Processing Rate' },
            ],
        },
    ];
    function stageDrilldown(stage) {
        const spec = STAGE_DRILLDOWNS.find(s => s.stage === Number(stage));
        if (!spec) return null;
        return {
            stage: spec.stage,
            title: spec.title,
            metrics: spec.metrics.map(m => ({ id: m.id, label: m.label })),
            links: [
                { kind: 'jobs', label: `Stage ${spec.stage} jobs`, href: '#jobs', placeholder: true },
                { kind: 'queue', label: `Stage ${spec.stage} queue`, href: '#queues', placeholder: true },
            ],
            // #941: only Stage 1 has sitemap-first job-mode copy. Other stages
            // keep the two placeholder links and nothing else.
            jobMode: spec.stage === 1 ? rustmapperDegradedModes() : null,
        };
    }
    // Enter/Space activate a stage card; Escape closes the panel. Other keys
    // are left to the tab shortcuts.
    function stageDrilldownKey(key) {
        if (key === 'Enter' || key === ' ' || key === 'Spacebar') return 'activate';
        if (key === 'Escape' || key === 'Esc') return 'close';
        return null;
    }
    // #351: data is stale once the last successful fetch is older than
    // `factor` refresh intervals (default 3; never before the first success,
    // which is "loading", not "stale"). Paused refresh is reported separately.
    function staleState(lastSuccessAt, now, intervalMs, factor = 3) {
        if (!lastSuccessAt) return { stale: false, ageMs: null };
        const ageMs = Math.max(0, Number(now) - Number(lastSuccessAt));
        const limit = Math.max(1, Number(intervalMs) || 5000) * Math.max(1, Number(factor) || 3);
        return { stale: ageMs > limit, ageMs, limitMs: limit };
    }
    // #1005: the offline shell must show the stale badge even before the first
    // successful metrics fetch. Aged samples keep the #351 rule.
    function offlineShellStale(onLine, agedStale) {
        if (onLine === false) return true;
        return !!agedStale;
    }
    // #1038: series the dashboard reads, and the UI fields each one fills.
    // Rendered in the System tab Settings panel. An exporter rename moves a
    // field only when this row changes with the reader in app.js.
    const METRIC_UI_MAP = [
        {
            metric: 'stage1_urls_discovered_total',
            read: 'Counter. Rates are items per minute since the previous sample; the Stage 1 card is active when that rate is above 0. Milestones at 1000, 10000, 100000 and 1000000.',
            fields: [
                { label: 'Top bar · Total URLs', id: 'topbar-urls' },
                { label: 'Overview · URLs', id: 'overview-kpi-urls' },
                { label: 'Overview · URLs Found', id: 'overview-s1-discovered' },
                { label: 'Pipeline · URLs Discovered', id: 'pipeline-s1-discovered' },
                { label: 'Performance · URLs discovered chart', id: 'urls-chart' },
                { label: 'Overview · Stage 1 discovery trend', id: 'spark-overview-s1-discovered' },
                { label: 'Overview · Stage 1 trend direction', id: 'spark-dir-overview-s1-discovered' },
                { label: 'Performance · Stage 1 rate', id: 'perf-s1-rate' },
                { label: 'Overview · Throughput URLs/min', id: 'throughput-chart' },
                { label: 'Pipeline · Stage progression (Stage 1)', id: 'stage-progression-chart' },
                { label: 'Activity log', id: 'activity-log' },
                { label: 'Overview · Recent Activity', id: 'overview-activity' },
            ],
        },
        {
            metric: 'stage1_urls_queued_total',
            read: 'Counter.',
            fields: [
                { label: 'Overview · Queued', id: 'overview-s1-queued' },
                { label: 'Pipeline · Queued for Stage 2', id: 'pipeline-s1-queued' },
            ],
        },
        {
            metric: 'stage2_pages_analyzed_total',
            read: 'Counter. Rates are items per minute; the Stage 2 card is active when that rate is above 0. Same milestone thresholds as URLs discovered.',
            fields: [
                { label: 'Overview · Pages Analyzed', id: 'overview-s2-analyzed' },
                { label: 'Pipeline · Pages Analyzed', id: 'pipeline-s2-analyzed' },
                { label: 'Performance · Pages analyzed chart', id: 'pages-chart' },
                { label: 'Overview · Stage 2 analyze trend', id: 'spark-overview-s2-analyzed' },
                { label: 'Overview · Stage 2 trend direction', id: 'spark-dir-overview-s2-analyzed' },
                { label: 'Performance · Stage 2 rate', id: 'perf-s2-rate' },
                { label: 'Overview · Throughput Pages/min', id: 'throughput-chart' },
                { label: 'Pipeline · Stage progression (Stage 2)', id: 'stage-progression-chart' },
                { label: 'Activity log', id: 'activity-log' },
                { label: 'Overview · Recent Activity', id: 'overview-activity' },
            ],
        },
        {
            metric: 'stage2_quality_docs_total',
            read: 'Counter.',
            fields: [
                { label: 'Overview · Quality Docs', id: 'overview-s2-quality' },
                { label: 'Pipeline · Quality Documents', id: 'pipeline-s2-quality' },
                { label: 'Pipeline · Traffic routing (Quality Docs)', id: 'routing-chart' },
            ],
        },
        {
            metric: 'stage2_massive_docs_total',
            read: 'Counter.',
            fields: [
                { label: 'Pipeline · Massive Documents', id: 'pipeline-s2-massive' },
                { label: 'Pipeline · Traffic routing (Massive Docs)', id: 'routing-chart' },
            ],
        },
        {
            metric: 'stage2_avg_word_count',
            read: 'Gauge.',
            fields: [
                { label: 'Pipeline · Avg Word Count', id: 'pipeline-s2-words' },
            ],
        },
        {
            metric: 'stage3_summaries_created_total',
            read: 'Counter. Rates are items per minute; the Stage 3 card is active when that rate is above 0. The Stage 4 overview spark uses this sample history, not stage4_large_doc_summaries_total.',
            fields: [
                { label: 'Top bar · Summaries', id: 'topbar-summaries' },
                { label: 'Overview · Summaries', id: 'overview-kpi-summaries' },
                { label: 'Overview · Stage 3 Summaries', id: 'overview-s3-summaries' },
                { label: 'Pipeline · Summaries Created', id: 'pipeline-s3-summaries' },
                { label: 'Performance · Summaries produced chart', id: 'summaries-chart' },
                { label: 'Overview · Stage 3 summaries trend', id: 'spark-overview-s3-summaries' },
                { label: 'Overview · Stage 3 trend direction', id: 'spark-dir-overview-s3-summaries' },
                { label: 'Overview · Stage 4 large-doc trend', id: 'spark-overview-s4-summaries' },
                { label: 'Overview · Stage 4 trend direction', id: 'spark-dir-overview-s4-summaries' },
                { label: 'Pipeline · Stage 3 processing rate', id: 'pipeline-s3-rate' },
                { label: 'Performance · Stage 3 rate', id: 'perf-s3-rate' },
                { label: 'Pipeline · Stage progression (Stage 3)', id: 'stage-progression-chart' },
                { label: 'Activity log', id: 'activity-log' },
                { label: 'Overview · Recent Activity', id: 'overview-activity' },
            ],
        },
        {
            metric: 'stage3_documents_deduplicated_total',
            read: 'Counter. A positive delta is also written to the activity log.',
            fields: [
                { label: 'Overview · Deduplicated', id: 'overview-s3-dedup' },
                { label: 'Pipeline · Deduplicated', id: 'pipeline-s3-dedup' },
                { label: 'Activity log', id: 'activity-log' },
                { label: 'Overview · Recent Activity', id: 'overview-activity' },
            ],
        },
        {
            metric: 'stage4_large_doc_summaries_total',
            read: 'Counter. Rates are items per minute; the Stage 4 card is active when that rate is above 0. Does not feed the Stage 4 overview spark.',
            fields: [
                { label: 'Overview · Processed', id: 'overview-s4-summaries' },
                { label: 'Pipeline · Large Summaries', id: 'pipeline-s4-summaries' },
                { label: 'Pipeline · Stage 4 processing rate', id: 'pipeline-s4-rate' },
                { label: 'Performance · Stage 4 rate', id: 'perf-s4-rate' },
                { label: 'Pipeline · Stage progression (Stage 4)', id: 'stage-progression-chart' },
                { label: 'Activity log', id: 'activity-log' },
                { label: 'Overview · Recent Activity', id: 'overview-activity' },
            ],
        },
        {
            metric: 'stage4_avg_compression_ratio',
            read: 'Gauge. Shown as (1/value)x when the series is present and above 0, and 0x when it is present and 0. An absent series shows an em dash and a warning, not 0x.',
            fields: [
                { label: 'Overview · Compression (out÷in)', id: 'overview-s4-compression' },
                { label: 'Pipeline · Avg Compression', id: 'pipeline-s4-compression' },
            ],
        },
        {
            metric: 'pipeline_redis_keys',
            read: 'Gauge, 0 when absent. Redis health is Healthy when this series or pipeline_redis_memory_bytes is present.',
            fields: [
                { label: 'System · Redis Keys', id: 'redis-keys' },
                { label: 'System · Redis health', id: 'redis-health' },
            ],
        },
        {
            metric: 'pipeline_redis_memory_bytes',
            read: 'Bytes. Redis health uses the same presence check as pipeline_redis_keys.',
            fields: [
                { label: 'System · Memory Used', id: 'redis-memory' },
                { label: 'System · Redis health', id: 'redis-health' },
            ],
        },
        {
            metric: 'pipeline_last_update_timestamp',
            read: 'Unix seconds. Missing, zero, or non-finite shows an em dash.',
            fields: [
                { label: 'System · Last Update timestamp', id: 'last-update' },
            ],
        },
        {
            metric: 'pipeline_scout_instances',
            read: 'Gauge. An absent series shows an em dash and a warning icon, not zero. A present 0 still shows 0.',
            fields: [
                { label: 'Pipeline · Scout Instances', id: 'scout-instances' },
            ],
        },
        {
            metric: 'pipeline_running',
            read: 'After a successful fetch, 0 is Pipeline offline. Any other value, including an absent series, stays Online.',
            fields: [
                { label: 'Top bar · Status', id: 'topbar-status' },
                { label: 'System · Status', id: 'system-status' },
            ],
        },
        {
            metric: 'delta_lake_records',
            read: 'Count of distinct table label values. The sample value is not shown. No labelled series shows an em dash.',
            fields: [
                { label: 'System · Delta Lake Tables', id: 'delta-table-count' },
            ],
        },
        {
            metric: '(any series)',
            read: 'Collecting when the scrape parsed at least one sample; Stale when it parsed none; Fetch failed after an error.',
            fields: [
                { label: 'System · Metrics health', id: 'metrics-health' },
            ],
        },
    ];
    function renderMetricNameMap(root, doc) {
        const d = doc || (typeof document !== 'undefined' ? document : null);
        if (!root || !d || typeof d.createElement !== 'function') return;
        while (root.firstChild) root.removeChild(root.firstChild);
        const table = d.createElement('table');
        table.className = 'data-fallback-table';
        table.id = 'metric-name-map-table';
        const caption = d.createElement('caption');
        caption.className = 'visually-hidden';
        caption.textContent = 'Prometheus metric names and the UI fields that read them';
        table.appendChild(caption);
        const thead = d.createElement('thead');
        const hr = d.createElement('tr');
        for (const label of ['Prometheus series', 'UI fields', 'Read as']) {
            const th = d.createElement('th');
            th.scope = 'col';
            th.textContent = label;
            hr.appendChild(th);
        }
        thead.appendChild(hr);
        table.appendChild(thead);
        const tbody = d.createElement('tbody');
        for (const row of METRIC_UI_MAP) {
            const tr = d.createElement('tr');
            const name = d.createElement('td');
            const code = d.createElement('code');
            code.textContent = row.metric;
            name.appendChild(code);
            tr.appendChild(name);
            const fields = d.createElement('td');
            const list = d.createElement('ul');
            for (const field of row.fields) {
                const li = d.createElement('li');
                li.textContent = field.label + ' (' + field.id + ')';
                list.appendChild(li);
            }
            fields.appendChild(list);
            tr.appendChild(fields);
            const read = d.createElement('td');
            read.textContent = row.read;
            tr.appendChild(read);
            tbody.appendChild(tr);
        }
        table.appendChild(tbody);
        root.appendChild(table);
    }
    // #1030: rolling window of metrics-poll outcomes. The status pill is only
    // the latest sample; this keeps the last N so a flapping exporter shows up.
    const HEALTH_HISTORY_LIMIT = 20;
    function healthHistoryLimit(limit) {
        const n = Math.floor(Number(limit));
        return Number.isFinite(n) && n >= 1 ? n : HEALTH_HISTORY_LIMIT;
    }
    // Newest outcomes, capped at `limit`. Only strict `true` is a success.
    function pollWindow(history, limit) {
        const n = healthHistoryLimit(limit);
        const next = [];
        if (Array.isArray(history)) {
            for (const item of history) next.push(item === true);
        }
        if (next.length > n) next.splice(0, next.length - n);
        return next;
    }
    function pushPollOutcome(history, ok, limit) {
        const n = healthHistoryLimit(limit);
        const next = pollWindow(history, n);
        next.push(ok === true);
        if (next.length > n) next.splice(0, next.length - n);
        return next;
    }
    // Slots are oldest-left, newest-right, padded with 'empty' until `limit`.
    function healthHistoryView(history, limit) {
        const n = healthHistoryLimit(limit);
        const windowed = pollWindow(history, n);
        const slots = [];
        for (let i = windowed.length; i < n; i++) slots.push('empty');
        let okCount = 0;
        for (const item of windowed) {
            if (item) { slots.push('ok'); okCount += 1; }
            else slots.push('fail');
        }
        const failCount = windowed.length - okCount;
        let caption;
        if (windowed.length === 0) caption = 'No polls yet';
        else {
            const newest = windowed[windowed.length - 1] ? 'newest succeeded' : 'newest failed';
            caption = `${okCount}/${windowed.length} succeeded, ${failCount} failed \u00b7 ${newest}`;
        }
        const label = windowed.length === 0
            ? `Metrics poll history, last ${n} outcomes. No polls yet. Oldest on the left.`
            : `Metrics poll history, last ${n} outcomes. ${caption}. Oldest on the left.`;
        return { slots, ok: okCount, fail: failCount, total: windowed.length, limit: n, label, caption };
    }

    // #691: default ring for client time-series that do not set rawCap (the
    // activity log). It does not follow a chart axis. Chart history keeps a
    // longer raw buffer and still cannot grow without a bound (#1014).
    // #691: one ring-buffer cap for every client time-series (chart history and
    // the activity log). Chart.js may draw a shorter window; this bound does
    // not follow an axis or tick max, so a wider chart cannot grow memory.
    const HISTORY_MAX_POINTS = 50;
    const HISTORY_RAW_POINTS = 200;
    function resolveHistoryCap(max) {
        if (max == null) return HISTORY_MAX_POINTS;
        const n = Math.floor(Number(max));
        if (!Number.isFinite(n) || n < 1) return HISTORY_MAX_POINTS;
        return n;
    }
    function historyDebug() {
        return typeof process === 'undefined'
            || !process.env
            || process.env.NODE_ENV !== 'production';
    }
    // Debug builds (the static dashboard, and node tests) assert length ≤ cap.
    // NODE_ENV=production skips the assert; the trim itself still applies.
    function assertHistoryBound(length, max) {
        const cap = max == null ? HISTORY_MAX_POINTS : max;
        if (!historyDebug()) return true;
        const ok = Number(length) <= cap;
        if (typeof console !== 'undefined' && typeof console.assert === 'function') {
            console.assert(ok, `client history length ${length} exceeds cap ${cap}`);
        }
        if (!ok) throw new Error(`client history length ${length} exceeds cap ${cap}`);
        return true;
    }
    // drop 'start': oldest-first series (charts). drop 'end': newest-first logs.
    // `max` defaults to HISTORY_MAX_POINTS. Chart stores pass rawCap (#1014).
    function boundHistoryBuffer(buffer, drop, max) {
        if (!Array.isArray(buffer)) return buffer;
        const cap = resolveHistoryCap(max);
        const overflow = buffer.length - cap;
        if (overflow > 0) {
            if (drop === 'end') buffer.splice(cap, overflow);
            else buffer.splice(0, overflow);
        }
        assertHistoryBound(buffer.length, cap);
        return buffer;
    }
    function pushHistorySample(buffer, value, max) {
        if (!Array.isArray(buffer)) return buffer;
        buffer.push(value);
        return boundHistoryBuffer(buffer, 'start', max);
    }
    function enforceHistoryCap(store, drop) {
        if (!store || typeof store !== 'object') return store;
        const cap = resolveHistoryCap(store.rawCap);
        for (const key of Object.keys(store)) {
            if (Array.isArray(store[key])) boundHistoryBuffer(store[key], drop, cap);
        }
        return store;
    }
    // #1029: sessionStorage ring for the activity log. Newest first, same cap
    // the on-screen log already uses. Only type/message/timestamp are kept.
    const ACTIVITY_LOG_CAP = HISTORY_MAX_POINTS;
    const ACTIVITY_LOG_TEXT_MAX = 1000;
    const ACTIVITY_LOG_SCAN_MAX = 500;
    function activityLogCapSize(cap) {
        const n = Math.floor(Number(cap));
        return Number.isFinite(n) && n >= 1 ? n : ACTIVITY_LOG_CAP;
    }
    function activityLogItem(item) {
        if (!item || typeof item !== 'object') return null;
        const message = typeof item.message === 'string' ? item.message : '';
        if (!message.trim()) return null;
        const rawType = typeof item.type === 'string' ? item.type : '';
        const type = /^[a-z][a-z0-9-]{0,31}$/.test(rawType) ? rawType : 'info';
        const timestamp = typeof item.timestamp === 'string' ? item.timestamp.slice(0, 80) : '';
        return { type, message: message.slice(0, ACTIVITY_LOG_TEXT_MAX), timestamp };
    }
    function capActivityLog(items, cap) {
        const n = activityLogCapSize(cap);
        const list = Array.isArray(items) ? items : [];
        const out = [];
        const scan = Math.min(list.length, ACTIVITY_LOG_SCAN_MAX);
        for (let i = 0; i < scan && out.length < n; i++) {
            const row = activityLogItem(list[i]);
            if (row) out.push(row);
        }
        return out;
    }
    function activityStaleNote(count) {
        const n = Math.floor(Number(count));
        if (!Number.isFinite(n) || n <= 0) return null;
        if (n === 1) {
            return 'Restored 1 earlier entry from this tab. It is from before the reload and may be stale.';
        }
        return `Restored ${n} earlier entries from this tab. They are from before the reload and may be stale.`;
    }
    function restoreActivityLog(raw, cap) {
        let parsed = null;
        if (typeof raw === 'string' && raw.length > 0 && raw.length <= 200000) {
            try { parsed = JSON.parse(raw); } catch (_) { parsed = null; }
        }
        const items = capActivityLog(parsed, cap);
        return { items, staleNote: activityStaleNote(items.length) };
    }
    // #845: activity timestamps are ISO-8601 UTC (`2026-10-15T22:36:12.345Z`), the
    // form addActivityLogItem writes. Each one is shown in this single zone, so
    // every operator reads the same clock, labelled with its abbreviation.
    const ACTIVITY_TIME_ZONE = 'America/New_York';
    const ACTIVITY_UTC_RE = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d{3})?Z$/;
    let activityTimeFormat = null;
    // Epoch ms for a UTC stamp, or null for anything else. Local clock strings from
    // older builds have no zone, so they get null rather than a guessed zone.
    function activityTimeMs(stamp) {
        if (typeof stamp !== 'string' || !ACTIVITY_UTC_RE.test(stamp)) return null;
        const ms = Date.parse(stamp);
        return Number.isFinite(ms) ? ms : null;
    }
    // Newest first by instant, the same in every zone. Array#sort is stable, so
    // equal instants keep their order, and rows without a usable stamp sort last.
    function compareActivityNewestFirst(a, b) {
        const ta = activityTimeMs(a && a.timestamp);
        const tb = activityTimeMs(b && b.timestamp);
        if (ta === tb) return 0;
        if (ta === null) return 1;
        if (tb === null) return -1;
        return tb - ta;
    }
    // { text, title, iso }: text is the time in ACTIVITY_TIME_ZONE with its label,
    // e.g. "18:36:12 EDT". title is the UTC reading for the tooltip. A bad stamp
    // is an em dash, as formatEpochTime shows for a missing value (#364).
    function formatActivityTime(stamp) {
        const ms = activityTimeMs(stamp);
        if (ms === null) return { text: '\u2014', title: '', iso: '' };
        if (!activityTimeFormat) {
            activityTimeFormat = new Intl.DateTimeFormat('en-US', {
                timeZone: ACTIVITY_TIME_ZONE,
                hourCycle: 'h23',
                hour: '2-digit',
                minute: '2-digit',
                second: '2-digit',
                timeZoneName: 'short',
            });
        }
        const d = new Date(ms);
        const iso = d.toISOString();
        return {
            text: activityTimeFormat.format(d),
            title: iso.slice(0, 10) + ' ' + iso.slice(11, 19) + ' UTC',
            iso,
        };
    }
    // #1052: hosts in play, ranked from a small set of labelled series or from
    // an API stub of the same shape. The configured `domain` label on crawl
    // counters is not a request host (see metric_labels.py) and is ignored.
    // Missing series, or only sentinel hosts (`unknown`, `rejected`, `-`),
    // are an empty state — never invented domains.
    const SCRAPE_TARGET_METRICS = {
        scrape_targets: 1,
        scrape_targets_total: 1,
        pipeline_scrape_targets: 1,
        pipeline_scrape_targets_total: 1,
        seed_hosts: 1,
        seed_hosts_total: 1,
        urls_by_host: 1,
        urls_by_host_total: 1,
        urls_by_domain: 1,
        urls_by_domain_total: 1,
    };
    const SCRAPE_TARGET_EMPTY = 'No scrape-target metric reported.';
    const SCRAPE_TARGET_SENTINELS = { '': 1, '-': 1, unknown: 1, rejected: 1 };

    function scrapeTargetCap(limit) {
        const n = Math.floor(Number(limit));
        if (!Number.isFinite(n) || n <= 0) return 8;
        return Math.min(n, 50);
    }
    function scrapeTargetHost(raw) {
        const host = String(raw == null ? '' : raw).replace(/\\(.)/g, '$1').trim();
        if (!host || host.length > 253 || SCRAPE_TARGET_SENTINELS[host.toLowerCase()]) return null;
        if (/[\u0000-\u001f\u007f]/.test(host)) return null;
        return host;
    }
    function scrapeTargetLabel(key, label) {
        const m = String(key).match(new RegExp('(?:^|[{,])' + label + '="((?:[^"\\\\]|\\\\.)*)"'));
        return m ? scrapeTargetHost(m[1]) : null;
    }
    function addScrapeTarget(totals, host, value) {
        const name = scrapeTargetHost(host);
        if (!name) return;
        const prev = totals.get(name) || { host: name, value: null };
        if (Number.isFinite(value) && value >= 0) {
            prev.value = (Number.isFinite(prev.value) ? prev.value : 0) + value;
        }
        totals.set(name, prev);
    }
    function rowsFromTargetItems(list) {
        const totals = new Map();
        for (const item of list || []) {
            if (typeof item === 'string') {
                addScrapeTarget(totals, item, null);
                continue;
            }
            if (!item || typeof item !== 'object') continue;
            const raw = item.host != null ? item.host : item.domain;
            const value = item.value != null ? item.value : item.count;
            const n = Number(value);
            addScrapeTarget(totals, raw, Number.isFinite(n) ? n : null);
        }
        return rankedScrapeTargets(totals);
    }
    function rowsFromTargetMetrics(metrics) {
        const totals = new Map();
        for (const key of Object.keys(metrics || {})) {
            const brace = key.indexOf('{');
            if (brace < 1) continue;
            if (!SCRAPE_TARGET_METRICS[key.slice(0, brace)]) continue;
            const host = scrapeTargetLabel(key, 'host') || scrapeTargetLabel(key, 'domain');
            const n = Number(metrics[key]);
            addScrapeTarget(totals, host, Number.isFinite(n) ? n : null);
        }
        return rankedScrapeTargets(totals);
    }
    function rankedScrapeTargets(totals) {
        return [...totals.values()].sort((a, b) => {
            const aNum = Number.isFinite(a.value);
            const bNum = Number.isFinite(b.value);
            if (aNum && bNum && a.value !== b.value) return b.value - a.value;
            if (aNum !== bNum) return aNum ? -1 : 1;
            return a.host < b.host ? -1 : a.host > b.host ? 1 : 0;
        });
    }
    function topScrapeTargets(input, limit) {
        const cap = scrapeTargetCap(limit);
        let rows;
        if (Array.isArray(input)) rows = rowsFromTargetItems(input);
        else if (input && typeof input === 'object' && (Array.isArray(input.targets) || Array.isArray(input.hosts))) {
            rows = rowsFromTargetItems(Array.isArray(input.targets) ? input.targets : input.hosts);
        } else rows = rowsFromTargetMetrics(input);
        if (!rows.length) return { missing: true, rows: [], empty: SCRAPE_TARGET_EMPTY };
        return { missing: false, rows: rows.slice(0, cap), empty: SCRAPE_TARGET_EMPTY };
    }
    // #1040: Grafana home for the System Health card. http(s) only, no userinfo,
    // query, or fragment. A /d/<uid> path is cut back to the base so a missing
    // dashboard JSON still opens Grafana home. Rejected values use fallback.
    const DEFAULT_GRAFANA_HOME = 'http://localhost:3000/';
    function grafanaHomeUrl(raw, fallback) {
        const fb = (typeof fallback === 'string' && fallback) ? fallback : DEFAULT_GRAFANA_HOME;
        if (typeof raw !== 'string') return fb;
        const text = raw.trim();
        if (!text || /[\s\\]/.test(text) || /[\u0000-\u001f]/.test(text)) return fb;
        let url;
        try { url = new URL(text); } catch (e) { return fb; }
        if (url.protocol !== 'http:' && url.protocol !== 'https:') return fb;
        if (url.username || url.password || url.port === '0') return fb;
        const segments = url.pathname.split('/').filter(function (s) {
            return s && s !== '.' && s !== '..';
        });
        const dash = segments.indexOf('d');
        if (dash >= 0 && dash + 1 < segments.length) segments.splice(dash);
        url.pathname = segments.length ? '/' + segments.join('/') + '/' : '/';
        url.search = '';
        url.hash = '';
        return url.href;
    }
    // #1022: a confirmed job start is one check, never confetti. Reduced motion
    // skips the stroke draw and shows the finished check.
    function jobStartedPresentation(reducedMotion) {
        const reduced = !!reducedMotion;
        return {
            animate: !reduced,
            className: reduced ? 'is-static' : 'is-on',
            label: 'Job started',
            confetti: false
        };
    }
    // #460: JS render budget estimate. Mirrors stage1.js_spider_preset and the
    // stage1.js_* memory keys in config.yml (contexts per preset, MB per page, warning).
    // The estimate is pages x MB per page. It is a guess, not a measurement.
    const JS_PRESET_CONTEXTS = { default: 4, low_memory: 2 };
    const JS_PRESET_PAGES = { default: 32, low_memory: 4 };
    // Blank or non-numeric input falls back to the preset's default page cap.
    function jsBudgetSplit(preset, totalPages) {
        const maxContexts = JS_PRESET_CONTEXTS[preset] || JS_PRESET_CONTEXTS.default;
        const parsed = Math.floor(Number(totalPages));
        const total = parsed >= 1 ? parsed : (JS_PRESET_PAGES[preset] || JS_PRESET_PAGES.default);
        const contexts = Math.min(maxContexts, total);
        return { total, contexts, pagesPerContext: Math.max(1, Math.floor(total / contexts)) };
    }
    function jsRenderBudget(preset, totalPages, mbPerPage, warnMb) {
        const split = jsBudgetSplit(preset, totalPages);
        const pages = split.contexts * split.pagesPerContext;
        const perPage = Number(mbPerPage) > 0 ? Number(mbPerPage) : 100;
        const limitMb = Number(warnMb) > 0 ? Number(warnMb) : 4096;
        const estimateMb = pages * perPage;
        const over = estimateMb > limitMb;
        const estimateText = Math.round(estimateMb).toLocaleString('en-US');
        const limitText = Math.round(limitMb).toLocaleString('en-US');
        const message = over
            ? `Warning: estimated ${estimateText} MB for ${pages} pages is over the ${limitText} MB limit. Lower the page cap or use low_memory.`
            : `Estimated ${estimateText} MB for ${pages} pages, within the ${limitText} MB limit.`;
        const snippet = `PLAYWRIGHT_MAX_CONCURRENT_PAGES=${split.total}`;
        return { pages, contexts: split.contexts, pagesPerContext: split.pagesPerContext, estimateMb, limitMb, over, message, snippet };
    }
    // #1017: custom accent. Only #rrggbb is accepted so a stored value cannot
    // be written into a CSS variable as anything other than a color.
    const DEFAULT_ACCENT = '#2563eb';
    const ACCENT_INK_DARK = '#111827';
    const ACCENT_BORDER_BG = '#f9fafb'; // active tab bar (--gray-50)

    function parseAccentColor(value, fallback) {
        const fb = arguments.length > 1 ? fallback : DEFAULT_ACCENT;
        const s = String(value == null ? '' : value).trim();
        return /^#[0-9a-fA-F]{6}$/.test(s) ? s.toLowerCase() : fb;
    }

    function _hexRgb(hex) {
        const n = parseInt(hex.slice(1), 16);
        return [(n >> 16) & 255, (n >> 8) & 255, n & 255];
    }

    function _relLuminance(hex) {
        const lin = (c) => {
            const v = c / 255;
            return v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4;
        };
        const [r, g, b] = _hexRgb(hex);
        return 0.2126 * lin(r) + 0.7152 * lin(g) + 0.0722 * lin(b);
    }

    function _contrast(a, b) {
        const x = _relLuminance(a);
        const y = _relLuminance(b);
        const hi = x > y ? x : y;
        const lo = x > y ? y : x;
        return (hi + 0.05) / (lo + 0.05);
    }

    // Button label: white or near-black, whichever contrasts more with the fill.
    function accentInk(hex) {
        const color = parseAccentColor(hex);
        return _contrast(color, '#ffffff') >= _contrast(color, ACCENT_INK_DARK) ? '#ffffff' : ACCENT_INK_DARK;
    }

    // Active-tab underline. A pale accent is mixed toward black until it is
    // at least 3:1 against the tab bar, so the border stays visible.
    function accentBorder(hex, against) {
        const bg = parseAccentColor(against, ACCENT_BORDER_BG);
        let [r, g, b] = _hexRgb(parseAccentColor(hex));
        for (let i = 0; i < 24; i++) {
            const cur = '#' + [r, g, b].map((c) => c.toString(16).padStart(2, '0')).join('');
            if (_contrast(cur, bg) >= 3) return cur;
            r = Math.round(r * 0.82);
            g = Math.round(g * 0.82);
            b = Math.round(b * 0.82);
        }
        return ACCENT_INK_DARK;
    }

    function accentCssVars(hex) {
        const color = parseAccentColor(hex);
        return {
            '--accent': color,
            '--accent-ink': accentInk(color),
            '--accent-border': accentBorder(color),
        };
    }

    // #1014: indices to plot so a line chart stays readable when the raw history
    // buffer is longer than `maxPoints`. Largest-Triangle-Three-Buckets keeps
    // the first and last sample and, in each bucket, the point with the largest
    // triangle on any series (a spike on one line is not averaged away).
    // `series` is one value array or an array of parallel value arrays.
    // `xs` is optional numeric x (sample time); otherwise the index is x.
    function downsampleIndices(series, maxPoints, xs) {
        const cols = [];
        if (Array.isArray(series) && series.length && Array.isArray(series[0])) {
            for (let s = 0; s < series.length; s++) cols.push(series[s]);
        } else if (Array.isArray(series)) {
            cols.push(series);
        }
        let n = cols.length ? cols[0].length : 0;
        for (let s = 1; s < cols.length; s++) n = Math.min(n, cols[s].length);
        if (xs && Array.isArray(xs)) n = Math.min(n, xs.length);
        const all = [];
        for (let i = 0; i < n; i++) all.push(i);
        const max = Math.floor(Number(maxPoints));
        if (!Number.isFinite(max) || max >= n || n === 0) return all;
        if (max <= 1) return [n - 1];
        if (max === 2) return [0, n - 1];
        const xOf = (i) => {
            if (!xs) return i;
            const x = Number(xs[i]);
            return Number.isFinite(x) ? x : i;
        };
        const yOf = (col, i) => {
            const y = Number(col[i]);
            return Number.isFinite(y) ? y : 0;
        };
        const sampled = [0];
        const bucketSize = (n - 2) / (max - 2);
        let a = 0;
        for (let i = 0; i < max - 2; i++) {
            const avgStart = Math.floor((i + 1) * bucketSize) + 1;
            let avgEnd = Math.floor((i + 2) * bucketSize) + 1;
            if (avgEnd > n) avgEnd = n;
            let avgX = 0;
            const avgYs = [];
            for (let s = 0; s < cols.length; s++) avgYs.push(0);
            const avgLen = avgEnd - avgStart;
            if (avgLen <= 0) {
                avgX = xOf(n - 1);
                for (let s = 0; s < cols.length; s++) avgYs[s] = yOf(cols[s], n - 1);
            } else {
                for (let j = avgStart; j < avgEnd; j++) {
                    avgX += xOf(j);
                    for (let s = 0; s < cols.length; s++) avgYs[s] += yOf(cols[s], j);
                }
                avgX /= avgLen;
                for (let s = 0; s < cols.length; s++) avgYs[s] /= avgLen;
            }
            const rangeStart = Math.floor(i * bucketSize) + 1;
            let rangeEnd = Math.floor((i + 1) * bucketSize) + 1;
            if (rangeEnd > n - 1) rangeEnd = n - 1;
            if (rangeEnd <= rangeStart) rangeEnd = Math.min(n - 1, rangeStart + 1);
            const ax = xOf(a);
            let maxArea = -1;
            let nextA = rangeStart;
            for (let j = rangeStart; j < rangeEnd; j++) {
                const xj = xOf(j);
                let area = 0;
                for (let s = 0; s < cols.length; s++) {
                    const ay = yOf(cols[s], a);
                    const tri = Math.abs((ax - avgX) * (yOf(cols[s], j) - ay) - (ax - xj) * (avgYs[s] - ay));
                    if (tri > area) area = tri;
                }
                if (area > maxArea) {
                    maxArea = area;
                    nextA = j;
                }
            }
            sampled.push(nextA);
            a = nextA;
        }
        sampled.push(n - 1);
        return sampled;
    }

    // #946: explicit "light" / "dark" wins; anything else follows the system.
    function parseStoredColorScheme(value) {
        return value === 'dark' || value === 'light' ? value : null;
    }
    function resolveColorScheme(stored, systemDark, featureEnabled) {
        if (featureEnabled === false) return 'light';
        const explicit = parseStoredColorScheme(stored);
        if (explicit) return explicit;
        return systemDark ? 'dark' : 'light';
    }
    // Light series are the original Chart.js colours. On a #1e293b card the
    // light blue and purple are under 3:1, so the dark palette is lighter.
    const CHART_PALETTE_LIGHT = {
        blue: 'rgb(37, 99, 235)',
        blueFill: 'rgba(37, 99, 235, 0.1)',
        purple: 'rgb(124, 58, 237)',
        purpleFill: 'rgba(124, 58, 237, 0.1)',
        green: 'rgb(16, 185, 129)',
        greenFill: 'rgba(16, 185, 129, 0.1)',
        amber: 'rgb(245, 158, 11)',
        blueBar: 'rgba(37, 99, 235, 0.7)',
        purpleBar: 'rgba(124, 58, 237, 0.7)',
        greenBar: 'rgba(16, 185, 129, 0.7)',
        amberBar: 'rgba(245, 158, 11, 0.7)',
        tick: '#374151',
        grid: 'rgba(55, 65, 81, 0.2)',
        baseline: '#475569',
    };
    const CHART_PALETTE_DARK = {
        blue: '#93c5fd',
        blueFill: 'rgba(147, 197, 253, 0.22)',
        purple: '#c4b5fd',
        purpleFill: 'rgba(196, 181, 253, 0.22)',
        green: '#6ee7b7',
        greenFill: 'rgba(110, 231, 183, 0.22)',
        amber: '#fcd34d',
        blueBar: 'rgba(147, 197, 253, 0.85)',
        purpleBar: 'rgba(196, 181, 253, 0.85)',
        greenBar: 'rgba(110, 231, 183, 0.85)',
        amberBar: 'rgba(252, 211, 77, 0.85)',
        tick: '#e2e8f0',
        grid: 'rgba(226, 232, 240, 0.28)',
        baseline: '#cbd5e1',
    };
    function chartPalette(theme) {
        return Object.assign({}, theme === 'dark' ? CHART_PALETTE_DARK : CHART_PALETTE_LIGHT);
    }
    // #999: start-crawl stub. Submit stays disabled until the job API flag
    // (`__CC_FEATURES__.jobs`, #147) is strictly true. The tooltip string is
    // the contract for that disabled state.
    const START_CRAWL_API_TITLE = 'Requires job API (#147)';
    function jobApiEnabled(features) {
        return !!(features && features.jobs === true);
    }
    function validateSeedUrl(raw) {
        const value = String(raw == null ? '' : raw).trim();
        if (!value) return { ok: false, message: 'Enter a seed URL.' };
        let url;
        try {
            url = new URL(value);
        } catch (e) {
            return { ok: false, message: 'Enter a valid http(s) URL.' };
        }
        if (url.protocol !== 'http:' && url.protocol !== 'https:') {
            return { ok: false, message: 'Seed URL must use http:// or https://.' };
        }
        if (!url.hostname) return { ok: false, message: 'Enter a valid http(s) URL.' };
        return { ok: true, href: url.href, message: '' };
    }
    function startCrawlSubmitState(features, seed) {
        const seedResult = validateSeedUrl(seed);
        const api = jobApiEnabled(features);
        if (!api) {
            return { disabled: true, title: START_CRAWL_API_TITLE, api: false, seed: seedResult };
        }
        return { disabled: false, title: '', api: true, seed: seedResult };
    }
    // #1019: clipboard text of the last successfully parsed metrics object.
    // null means nothing has been parsed yet (do not write "{}").
    function metricsSnapshotJson(metrics) {
        if (metrics == null || typeof metrics !== 'object' || Array.isArray(metrics)) return null;
        return JSON.stringify(metrics, null, 2);
    }
    function metricsCopyToast(outcome) {
        if (outcome === 'copied') return 'Metrics snapshot copied';
        if (outcome === 'empty') return 'No metrics snapshot to copy yet';
        return 'Could not copy metrics snapshot';
    }
    // writeText(text) resolves after the clipboard write. It is not called
    // when there is no snapshot.
    function copyMetricsSnapshot(metrics, writeText) {
        const text = metricsSnapshotJson(metrics);
        if (text == null) {
            return Promise.resolve({ outcome: 'empty', message: metricsCopyToast('empty'), text: null });
        }
        if (typeof writeText !== 'function') {
            return Promise.resolve({ outcome: 'failed', message: metricsCopyToast('failed'), text });
        }
        return Promise.resolve()
            .then(() => writeText(text))
            .then(() => ({ outcome: 'copied', message: metricsCopyToast('copied'), text }))
            .catch(() => ({ outcome: 'failed', message: metricsCopyToast('failed'), text }));
    }
    // #1002: horizontal bars for pipeline hops, read from a parseMetrics map.
    // Comparisons match the shipped alerts (`>`), not new SLOs. QueueBacklog
    // stays redis_queue_length > 10000; the warning line is the low watermark
    // 8000. DeltaWriteQueueBacklog stays delta_write_queue_depth > 100; the
    // warning line is 50 (half of that alert, display only). A missing series
    // is unknown, never a fabricated zero. Colours are the dashboard tokens.
    const QUEUE_DEPTH_LEVELS = {
        ok: { color: '#10b981', label: 'ok' },
        warn: { color: '#f59e0b', label: 'warning' },
        critical: { color: '#ef4444', label: 'backlog' },
        unknown: { color: '#64748b', label: 'not reported' },
    };
    const QUEUE_DEPTH_HOPS = [
        {
            id: 'stage1-stage2',
            label: 'Stage 1 \u2192 2',
            warn: 8000,
            critical: 10000,
            sources: [{ metric: 'redis_queue_length', queues: ['stage1_discovered_urls', 'stage1_to_stage2'] }],
        },
        {
            id: 'stage1-js',
            label: 'Stage 1 \u2192 JS',
            warn: 8000,
            critical: 10000,
            sources: [
                { metric: 'redis_queue_length', queues: ['priority_queue', 'js_spider:priority_queue', 'stage1_js_render_pending'] },
                { metric: 'js_priority_queue_size', queues: null },
            ],
        },
        {
            id: 'stage2-stage3',
            label: 'Stage 2 \u2192 3',
            warn: 8000,
            critical: 10000,
            sources: [{ metric: 'redis_queue_length', queues: ['stage2_analyzed_pages', 'stage2_to_stage3'] }],
        },
        {
            id: 'stage2-stage4',
            label: 'Stage 2 \u2192 4',
            warn: 8000,
            critical: 10000,
            sources: [{ metric: 'redis_queue_length', queues: ['stage2_large_docs', 'stage2_to_stage4'] }],
        },
        {
            id: 'delta-write',
            label: 'Delta write',
            warn: 50,
            critical: 100,
            sources: [{ metric: 'delta_write_queue_depth', queues: null }],
        },
    ];
    function promLabel(key, name) {
        const re = new RegExp('(?:^|[{,])' + name + '="((?:[^"\\\\]|\\\\.)*)"');
        const m = String(key).match(re);
        return m ? m[1].replace(/\\(.)/g, '$1') : null;
    }
    // Max across matching series. Labelled samples win; the bare key is the
    // unlabelled gauge only when no labelled series exist (parseMetrics stores
    // the sum of labelled series under the bare name, which is not a depth).
    function maxSeries(metrics, metricName, queues) {
        const want = queues ? new Set(queues) : null;
        let best = null;
        let sawLabelled = false;
        const prefix = metricName + '{';
        for (const key of Object.keys(metrics)) {
            if (!key.startsWith(prefix)) continue;
            sawLabelled = true;
            if (want && !want.has(promLabel(key, 'queue'))) continue;
            const v = Number(metrics[key]);
            if (!Number.isFinite(v)) continue;
            if (best === null || v > best) best = v;
        }
        if (best !== null) return best;
        if (!want && !sawLabelled && Object.prototype.hasOwnProperty.call(metrics, metricName)) {
            const v = Number(metrics[metricName]);
            if (Number.isFinite(v)) return v;
        }
        return null;
    }
    function queueDepthLevel(depth, warn, critical) {
        const d = Number(depth);
        if (!Number.isFinite(d)) return 'unknown';
        if (d > critical) return 'critical';
        if (d > warn) return 'warn';
        return 'ok';
    }
    function queueDepthPct(depth, critical) {
        const d = Number(depth);
        const c = Number(critical);
        if (!Number.isFinite(d) || !Number.isFinite(c) || c <= 0) return 0;
        return Math.max(0, Math.min(100, (d / c) * 100));
    }
    function queueDepthBar(id, label, depth, warn, critical) {
        const known = depth !== null && Number.isFinite(Number(depth));
        const level = known ? queueDepthLevel(depth, warn, critical) : 'unknown';
        const spec = QUEUE_DEPTH_LEVELS[level];
        const pct = known ? queueDepthPct(depth, critical) : 0;
        const depthText = known ? formatNumber(depth) : '\u2014';
        const meta = known ? depthText + ' \u00b7 ' + spec.label : spec.label;
        return {
            id: id,
            label: label,
            depth: known ? Number(depth) : null,
            warn: warn,
            critical: critical,
            level: level,
            color: spec.color,
            levelLabel: spec.label,
            pct: pct,
            depthText: depthText,
            meta: meta,
            aria: label + ': ' + (known ? depth + ' ' + spec.label : spec.label) +
                '. Warning above ' + warn + ', backlog above ' + critical + '.',
        };
    }
    function queueDepthSummary(bars) {
        const crit = bars.filter(b => b.level === 'critical').map(b => b.label);
        const warn = bars.filter(b => b.level === 'warn').map(b => b.label);
        if (crit.length) return 'Backlog: ' + crit.join(', ');
        if (warn.length) return 'Warning: ' + warn.join(', ');
        if (bars.every(b => b.level === 'unknown')) return 'Queue depths not reported by the metrics exporter.';
        return 'Reported queues are under the warning line.';
    }
    function queueDepthView(metrics) {
        const m = metrics && typeof metrics === 'object' ? metrics : {};
        const claimed = new Set();
        for (const hop of QUEUE_DEPTH_HOPS) {
            for (const source of hop.sources) {
                if (source.metric === 'redis_queue_length' && source.queues) {
                    for (const q of source.queues) claimed.add(q);
                }
            }
        }
        const bars = QUEUE_DEPTH_HOPS.map(hop => {
            let depth = null;
            for (const source of hop.sources) {
                const found = maxSeries(m, source.metric, source.queues || null);
                if (found !== null) { depth = found; break; }
            }
            return queueDepthBar(hop.id, hop.label, depth, hop.warn, hop.critical);
        });
        const extras = new Map();
        for (const key of Object.keys(m)) {
            if (!key.startsWith('redis_queue_length{')) continue;
            const q = promLabel(key, 'queue');
            if (!q || claimed.has(q)) continue;
            const v = Number(m[key]);
            if (!Number.isFinite(v)) continue;
            const prev = extras.get(q);
            if (prev === undefined || v > prev) extras.set(q, v);
        }
        for (const name of [...extras.keys()].sort()) {
            bars.push(queueDepthBar('redis:' + name, name, extras.get(name), 8000, 10000));
        }
        return { levels: QUEUE_DEPTH_LEVELS, bars: bars, summary: queueDepthSummary(bars) };
    }
    // #1021: first-visit coach marks. `onboardingDone` in localStorage hides the
    // checklist after Skip, Done, or Finish. Steps point at Overview, System
    // Health, and the Grafana link.
    const ONBOARDING_STORAGE_KEY = 'onboardingDone';
    const ONBOARDING_STEPS = Object.freeze([
        { id: 'overview', targetId: 'tabbtn-overview', tab: 'overview', title: 'Overview' },
        { id: 'system', targetId: 'tabbtn-system', tab: 'system', title: 'System Health' },
        { id: 'grafana', targetId: 'grafana-link', tab: null, title: 'Grafana' },
    ]);
    function onboardingIsDone(stored) {
        if (stored == null) return false;
        const s = String(stored).trim().toLowerCase();
        return s !== '' && s !== '0' && s !== 'false';
    }
    function onboardingShouldShow(stored) {
        return !onboardingIsDone(stored);
    }
    function onboardingClamp(index) {
        const n = ONBOARDING_STEPS.length;
        const i = Math.floor(Number(index));
        if (!Number.isFinite(i) || i < 0) return 0;
        if (i >= n) return n - 1;
        return i;
    }
    function onboardingView(index, show, persist) {
        const i = onboardingClamp(index);
        const step = ONBOARDING_STEPS[i];
        return {
            show: !!show,
            persist: !!persist,
            index: i,
            stepId: show ? step.id : null,
            targetId: show ? step.targetId : null,
            tab: show ? step.tab : null,
            title: show ? step.title : null,
            total: ONBOARDING_STEPS.length,
        };
    }
    // action.type: show | next | prev | goto | skip | done.
    // Skip, Done, and Next on the last step persist so the tour shows once.
    function onboardingReduce(state, action) {
        const index = onboardingClamp(state && state.index);
        const kind = action && action.type;
        if (kind === 'skip' || kind === 'done') return onboardingView(index, false, true);
        if (kind === 'next') {
            if (index >= ONBOARDING_STEPS.length - 1) return onboardingView(index, false, true);
            return onboardingView(index + 1, true, false);
        }
        if (kind === 'prev') return onboardingView(index - 1, true, false);
        if (kind === 'goto') {
            const found = ONBOARDING_STEPS.findIndex(s => s.id === (action && action.id));
            return onboardingView(found < 0 ? index : found, true, false);
        }
        return onboardingView(index, true, false);
    }
    // #1003: errors/sec from a counter between polls. null when this sample has
    // no finite value, or there is no previous sample yet — the card shows an
    // em dash, not a fake zero. A flat counter or a reset is a real 0/s.
    function errorPerSecond(current, previous, elapsedMs) {
        if (current === undefined || current === null || current === '') return null;
        const c = Number(current);
        if (!Number.isFinite(c)) return null;
        const p = Number(previous);
        const ms = Number(elapsedMs);
        if (!Number.isFinite(p) || !Number.isFinite(ms) || ms <= 0) return null;
        const delta = c - p;
        if (delta <= 0) return 0;
        return delta / (ms / 1000);
    }
    function formatErrorRate(rate) {
        // Number(null) is 0; a missing rate must stay an em dash, not 0/s.
        if (rate == null || rate === '') return '\u2014';
        const n = Number(rate);
        if (!Number.isFinite(n)) return '\u2014';
        const abs = Math.abs(n);
        const body = abs >= 100 ? n.toFixed(0) : abs >= 10 ? n.toFixed(1) : n.toFixed(2);
        return body + '/s';
    }
    // > 0.1/s matches PipelineHighErrorRate, on the summed counter rather than
    // one stage+site series.
    function errorRateBadge(rate) {
        if (rate == null || !Number.isFinite(Number(rate))) return { text: '\u2014', level: 'info' };
        if (Number(rate) > 0.1) return { text: 'High', level: 'danger' };
        return { text: 'OK', level: 'success' };
    }
    // #1013: time to first meaningful metrics. Local warm-cache budget is
    // under 2s from navigation to the first successful metrics paint.
    const TTFM_MARK = 'cc:ttfm';
    const TTFM_TARGET_MS = 2000;
    function timeToFirstMeaningful(durationMs) {
        if (typeof durationMs !== 'number' || !Number.isFinite(durationMs) || durationMs < 0) return null;
        return {
            name: TTFM_MARK,
            durationMs: durationMs,
            targetMs: TTFM_TARGET_MS,
            withinTarget: durationMs < TTFM_TARGET_MS,
        };
    }
    // Schedules `onPaint` once, after the next paint (two animation frames).
    // With no requestAnimationFrame, runs it immediately. `already` skips so
    // only the first successful fetch is measured.
    function scheduleFirstMeaningfulMark(opts) {
        const o = opts || {};
        if (o.already) return false;
        if (typeof o.onPaint !== 'function') return false;
        const raf = o.requestAnimationFrame;
        if (typeof raf !== 'function') {
            o.onPaint();
            return true;
        }
        raf(() => { raf(() => { o.onPaint(); }); });
        return true;
    }
    // #1007: only English is shipped. Choosing it changes nothing (no
    // navigation, storage, or lang write). Any other code snaps back to en.
    const ENABLED_LOCALE = 'en';
    const LOCALE_CHOICES = [
        { code: 'en', label: 'English', enabled: true },
        { code: 'es', label: 'Español', enabled: false },
        { code: 'fr', label: 'Français', enabled: false },
        { code: 'de', label: 'Deutsch', enabled: false },
        { code: 'zh', label: '中文', enabled: false },
    ];
    function applyLocaleChoice(code) {
        const requested = String(code == null ? '' : code);
        if (requested === ENABLED_LOCALE) return { locale: ENABLED_LOCALE, changed: false };
        return { locale: ENABLED_LOCALE, changed: false, rejected: true };
    }
    // #656 (opt-in): the live metrics stream is off unless ?sse=1 or window.CC_SSE === true.
    function metricsStreamOptIn(search, flag) {
        if (flag === true) return true;
        return /(?:^|[?&])sse=1(?:&|$)/.test(String(search == null ? '' : search));
    }
    return { tabKeyTarget, staleState, queueDepthRows, metricsFailureActivity, shortcutHintText, parseMetrics, metricSeriesCount, METRICS_FLOOD_DEFAULTS, metricsFloodLimits, advanceMetricsFlood, metricsFloodBannerText, ratePerMinute, resolveMetricsUrl, metricsEndpoint, metricsEndpointLabel, formatNumber, formatPreciseNumber, formatBytes, formatEpochTime, countLabelValues, createRefreshScheduler, stageActivity, jobProgress, stageDrilldown, stageDrilldownKey, doughnutLegendLayout, connectionState, documentTitle, createActivityAnnouncer, metricsUrlProblem, splitLinks, createMetricsFetcher, REFRESH_INTERVAL_CHOICES, parseRefreshInterval, shortcutAction, pickInitialTab, METRIC_UI_MAP, renderMetricNameMap, parseDangerSoundEnabled, dangerSoundDecision, HEALTH_HISTORY_LIMIT, pushPollOutcome, healthHistoryView, COMPARISON_BASELINE_ROLE, PREV_HOUR_AVG_KEYS, readPrevHourAverage, comparisonBaselineSeries, comparisonNote, ACTIVITY_LOG_CAP, capActivityLog, activityStaleNote, restoreActivityLog, topScrapeTargets, SCRAPE_TARGET_EMPTY, ACTIVITY_LEVELS, activityLevelCounts, filterActivityItems, filterActivityMessages, activityFilterStatus, toggleActivityLevel, HISTORY_MAX_POINTS, HISTORY_RAW_POINTS, assertHistoryBound, boundHistoryBuffer, pushHistorySample, enforceHistoryCap, downsampleIndices, grafanaHomeUrl, jobStartedPresentation, JS_PRESET_PAGES, jsBudgetSplit, jsRenderBudget, DEFAULT_ACCENT, parseAccentColor, accentInk, accentBorder, accentCssVars, rustmapperDegradedModes, jobStartShortcutDecision, ACTIVITY_TIME_ZONE, activityTimeMs, compareActivityNewestFirst, formatActivityTime, stageBadgeStates, ACTIVITY_EMPTY_COPY, activityEmptyCopy, parseStoredColorScheme, resolveColorScheme, chartPalette, parseLeaveGuardEnabled, leaveGuardShouldPrompt, LEAVE_GUARD_RECENT, START_CRAWL_API_TITLE, jobApiEnabled, validateSeedUrl, startCrawlSubmitState, metricsSnapshotJson, metricsCopyToast, copyMetricsSnapshot, offlineShellStale, queueDepthView, queueDepthLevel, QUEUE_DEPTH_LEVELS, QUEUE_DEPTH_HOPS, parseDensity, nextDensity, shortcutMapEntries, ONBOARDING_STORAGE_KEY, ONBOARDING_STEPS, onboardingShouldShow, onboardingReduce, errorPerSecond, formatErrorRate, errorRateBadge, formatActivity, metricsStreamOptIn, stageMetricReading, stageMetricNumber, stageMetricText, stageCompressionLabel, EXTERNAL_LINK_REL, applyExternalLink, TTFM_MARK, TTFM_TARGET_MS, timeToFirstMeaningful, scheduleFirstMeaningfulMark, ENABLED_LOCALE, LOCALE_CHOICES, applyLocaleChoice };
});
