// Pipeline Control Center - Main Application
// Real-time monitoring dashboard for UConn scraping pipeline

// #1020: ?metrics= > localStorage > window.CC_METRICS_URL > relative /api/metrics.
// Filled in by loadMetricsChoice() once the storage helpers exist.
const STORE_METRICS_URL_KEY = 'cc.metricsUrl';
let METRICS_ENDPOINT = { url: '/api/metrics', source: 'default' };
let METRICS_URL = METRICS_ENDPOINT.url;
const REFRESH_INTERVAL = 5000;
const METRICS_TIMEOUT_MS = 4000; // #1032
// #1012: main-thread budget for one poll's updateDashboard.
const POLL_MAIN_THREAD_BUDGET_MS = 50;
const POLL_MARK_START = 'updateDashboard:start';
const POLL_MARK_END = 'updateDashboard:end';
const POLL_MEASURE_NAME = 'updateDashboard';
const STORE_TAB_KEY = 'cc.lastTab'; // #1034
const STORE_INTERVAL_KEY = 'cc.refreshInterval'; // #1015
const STORE_DANGER_SOUND_KEY = 'cc.dangerSound'; // #1037
let dangerSoundEnabled = false;
let dangerAudioCtx = null;
const STORE_LEAVE_GUARD_KEY = 'cc.leaveGuard'; // #973
let leaveGuardEnabled = false;
let connectionStateKey = null;
const STORE_COMPARE_KEY = 'cc.comparePrevHour'; // #1035
const STORE_THEME_KEY = 'cc.colorScheme'; // #946 light | dark; absent follows the system
let themeToggleBound = false;
const ACTIVITY_STORE_KEY = 'cc.activityLog'; // #1029 sessionStorage ring
const STORE_ACCENT_KEY = 'cc.accent'; // #1017
const STORE_DENSITY_KEY = 'cc.density'; // #1016
// #1021: first-visit tour writes this exact localStorage key (format-utils.js).
let refreshPaused = false;
let metricsFetcher = null;
let metricsWasDown = false;
let consecutiveFetchFailures = 0;
// #1030: last HEALTH_HISTORY_LIMIT metrics-poll outcomes (true = success).
let pollHistory = [];
// Static <title> captured once; connection state is prefixed onto it (#945).
const BASE_TITLE = (typeof document !== 'undefined' && document.title) || 'Pipeline Control Center';
let chartsHaveSample = false;
// #690: charts stay paused while a scrape is over the series or parse-time limit.
let metricsFlood = { degraded: false, calm: 0 };

let refreshScheduler = null;
let charts = {};
let comparisonEnabled = false; // #1035
let a11yAuditOn = false; // #950
let a11yReport = null;
let a11yAuditToken = 0;
let latestMetrics = {};
let historicalData = {
    timestamps: [],
    urls: [],
    pages: [],
    summaries: [],
    errorRates: [],  // errors/sec samples (#1003); only when the counter is present
    errorMetricPresent: null,  // null unknown, false absent, true reported
    sampleTimes: [],  // ms, parallel to the arrays above (#141)
    // Plotted points stay HISTORY_MAX_POINTS. rawCap is the in-memory buffer
    // for rates and sparklines (#1014). The activity log stays on the shared
    // 50-point ring and does not follow a chart axis (#691).
    rawCap: HISTORY_RAW_POINTS,
};
// Bare name. parseMetrics sums labelled series onto it (#365, #1003).
const ERROR_COUNTER = 'pipeline_errors_total';
let previousMetrics = {};
let previousMetricsAt = 0;  // ms timestamp of previousMetrics (#141)
let lastParsedMetrics = null; // last successful parseMetrics result (#1019)
let metricsCopyToastTimer = null;
let startTime = Date.now();
let activityLog = [];
let activityStaleText = null; // #1029 note for entries restored after a reload
// #1027: empty set shows every level. Pressed chips are the only levels on the Activity tab.
let activityLevelFilter = new Set();
let lastHistoryDayKey = null;

function formatHistoryLabel(d = new Date()) {
    const dayKey = `${d.getFullYear()}-${d.getMonth()}-${d.getDate()}`;
    const time = d.toLocaleTimeString();
    if (lastHistoryDayKey !== null && lastHistoryDayKey !== dayKey) {
        // Include short date when day changes (midnight boundary)
        const date = d.toLocaleDateString(undefined, { month: '2-digit', day: '2-digit' });
        lastHistoryDayKey = dayKey;
        return `${date} ${time}`;
    }
    lastHistoryDayKey = dayKey;
    return time;
}


// Chart.js comes from a CDN. When it is blocked (offline / corporate proxy)
// `Chart` is undefined; constructing charts used to throw inside initialize()
// and abort everything after it, including the metrics poll (#983). Charts are
// optional: degrade to a visible notice and keep the numeric metrics live.
let chartsUnavailable = false;

function showChartsUnavailable() {
    chartsUnavailable = true;
    document.querySelectorAll('.chart-container').forEach(el => {
        el.classList.add('is-unavailable');
        if (!el.querySelector('.chart-unavailable-note')) {
            const note = document.createElement('div');
            note.className = 'chart-unavailable-note';
            note.textContent = 'Chart unavailable';
            el.appendChild(note);
        }
    });
    if (document.getElementById('charts-unavailable')) return;
    const banner = document.createElement('div');
    banner.id = 'charts-unavailable';
    banner.className = 'charts-unavailable-banner';
    banner.setAttribute('role', 'status');
    banner.textContent = 'Charts unavailable: Chart.js could not be loaded (offline or CDN blocked). Numeric metrics still update.';
    const host = document.getElementById('main') || document.querySelector('.container') || document.body;
    host.insertBefore(banner, host.firstChild);
}

/** Returns true when charts were created, false when running chart-less. */
function initializeCharts() {
    if (typeof Chart === 'undefined') {
        console.warn('Chart.js not loaded; running without charts');
        showChartsUnavailable();
        return false;
    }
    try {
        buildCharts();
        return true;
    } catch (err) {
        console.error('Chart initialization failed:', err);
        Object.values(charts).forEach(ch => { try { ch.destroy(); } catch (_) {} });
        charts = {};
        showChartsUnavailable();
        return false;
    }
}

function axisTheme(palette, extra) {
    return Object.assign({
        ticks: { color: palette.tick },
        grid: { color: palette.grid },
        border: { color: palette.grid },
    }, extra || {});
}

function chartOptions(palette) {
    return {
        responsive: true,
        maintainAspectRatio: false,
        plugins: {
            legend: {
                display: false, // until first real sample (#1076)
                position: 'top',
                labels: { color: palette.tick },
            },
            tooltip: {
                enabled: false,
                // #965: hover stays the full value; y ticks below are K/M.
                callbacks: {
                    label(item) {
                        const raw = item && item.parsed ? item.parsed.y : undefined;
                        const text = formatPreciseNumber(raw);
                        const name = item && item.dataset && item.dataset.label;
                        return name ? name + ': ' + text : text;
                    }
                }
            }
        },
        scales: {
            x: axisTheme(palette),
            y: axisTheme(palette, {
                beginAtZero: true,
                ticks: { color: palette.tick, callback(value) { return formatNumber(value); } },
            }),
        },
    };
}

function buildCharts() {
    const palette = chartPalette(resolvedTheme());
    const chartConfig = chartOptions(palette);

    charts.throughput = new Chart(document.getElementById('throughput-chart'), {
        type: 'line',
        data: {
            labels: [],
            datasets: [{
                label: 'URLs/min',
                data: [],
                borderColor: palette.blue,
                backgroundColor: palette.blueFill,
                tension: 0.4
            }, {
                label: 'Pages/min',
                data: [],
                borderColor: palette.purple,
                backgroundColor: palette.purpleFill,
                tension: 0.4
            }]
        },
        options: chartConfig
    });

    charts.stageProgression = new Chart(document.getElementById('stage-progression-chart'), {
        type: 'bar',
        data: {
            labels: ['Stage 1', 'Stage 2', 'Stage 3', 'Stage 4'],
            datasets: [{
                label: 'Documents Processed',
                data: [0, 0, 0, 0],
                backgroundColor: [palette.blueBar, palette.purpleBar, palette.greenBar, palette.amberBar],
                borderColor: [palette.blue, palette.purple, palette.green, palette.amber],
                borderWidth: 2
            }]
        },
        options: chartConfig
    });

    charts.routing = new Chart(document.getElementById('routing-chart'), {
        type: 'doughnut',
        data: {
            labels: ['Quality Docs (Stage 3)', 'Massive Docs (Stage 4)'],
            datasets: [{
                data: [0, 0],
                backgroundColor: [palette.greenBar, palette.amberBar],
                borderColor: [palette.green, palette.amber],
                borderWidth: 2
            }]
        },
        options: {
            responsive: true,
            maintainAspectRatio: false,
            onResize: (chart, size) => applyDoughnutLegend(chart, size.width),
            plugins: {
                legend: {
                    display: false,
                    position: 'bottom',
                    labels: { color: palette.tick },
                },
                tooltip: { enabled: false }
            }
        }
    });
    applyDoughnutLegend(charts.routing, charts.routing.width);

    charts.urls = new Chart(document.getElementById('urls-chart'), {
        type: 'line',
        data: {
            labels: [],
            datasets: [{
                label: 'URLs Discovered',
                data: [],
                borderColor: palette.blue,
                backgroundColor: palette.blueFill,
                fill: true,
                tension: 0.4
            }]
        },
        options: chartConfig
    });

    charts.pages = new Chart(document.getElementById('pages-chart'), {
        type: 'line',
        data: {
            labels: [],
            datasets: [{
                label: 'Pages Analyzed',
                data: [],
                borderColor: palette.purple,
                backgroundColor: palette.purpleFill,
                fill: true,
                tension: 0.4
            }]
        },
        options: chartConfig
    });

    charts.summaries = new Chart(document.getElementById('summaries-chart'), {
        type: 'line',
        data: {
            labels: [],
            datasets: [{
                label: 'Summaries Created',
                data: [],
                borderColor: palette.green,
                backgroundColor: palette.greenFill,
                fill: true,
                tension: 0.4
            }]
        },
        options: chartConfig
    });
}

function paintChartChrome(chart, palette) {
    const options = chart && chart.options;
    if (!options) return;
    if (options.scales) {
        Object.keys(options.scales).forEach(key => {
            const axis = options.scales[key];
            if (!axis) return;
            axis.ticks = Object.assign({}, axis.ticks, { color: palette.tick });
            axis.grid = Object.assign({}, axis.grid, { color: palette.grid });
            axis.border = Object.assign({}, axis.border, { color: palette.grid });
        });
    }
    const legend = options.plugins && options.plugins.legend;
    if (legend) legend.labels = Object.assign({}, legend.labels, { color: palette.tick });
}

function paintLineChart(chart, palette, colors) {
    if (!chart || !chart.data || !Array.isArray(chart.data.datasets)) return;
    let i = 0;
    chart.data.datasets.forEach(ds => {
        if (ds.ccBaseline) {
            ds.borderColor = palette.baseline;
            ds.backgroundColor = 'transparent';
            return;
        }
        const spec = colors[Math.min(i, colors.length - 1)];
        ds.borderColor = spec.border;
        ds.backgroundColor = spec.fill;
        i += 1;
    });
    paintChartChrome(chart, palette);
    try { chart.update('none'); } catch (_) {}
}

// Recolour existing canvases when the scheme changes. Chart.js does not read
// CSS variables, so dataset, tick, grid and legend colours are applied here.
function applyChartTheme(theme) {
    const palette = chartPalette(theme === 'dark' ? 'dark' : 'light');
    paintLineChart(charts.throughput, palette, [
        { border: palette.blue, fill: palette.blueFill },
        { border: palette.purple, fill: palette.purpleFill },
    ]);
    paintLineChart(charts.urls, palette, [{ border: palette.blue, fill: palette.blueFill }]);
    paintLineChart(charts.pages, palette, [{ border: palette.purple, fill: palette.purpleFill }]);
    paintLineChart(charts.summaries, palette, [{ border: palette.green, fill: palette.greenFill }]);
    const bar = charts.stageProgression;
    if (bar && bar.data && bar.data.datasets && bar.data.datasets[0]) {
        bar.data.datasets[0].backgroundColor = [palette.blueBar, palette.purpleBar, palette.greenBar, palette.amberBar];
        bar.data.datasets[0].borderColor = [palette.blue, palette.purple, palette.green, palette.amber];
        paintChartChrome(bar, palette);
        try { bar.update('none'); } catch (_) {}
    }
    const ring = charts.routing;
    if (ring && ring.data && ring.data.datasets && ring.data.datasets[0]) {
        ring.data.datasets[0].backgroundColor = [palette.greenBar, palette.amberBar];
        ring.data.datasets[0].borderColor = [palette.green, palette.amber];
        paintChartChrome(ring, palette);
        try { ring.update('none'); } catch (_) {}
    }
}

function resolvedTheme() {
    const featureOn = !(window.__CC_FEATURES__ && window.__CC_FEATURES__.dark === false);
    return resolveColorScheme(
        storeGet(STORE_THEME_KEY),
        mediaQueryMatches('(prefers-color-scheme: dark)'),
        featureOn
    );
}

// parseMetrics / formatNumber / formatBytes come from format-utils.js (#1043)

function getUptime() {
    const seconds = Math.floor((Date.now() - startTime) / 1000);
    const hours = Math.floor(seconds / 3600);
    const minutes = Math.floor((seconds % 3600) / 60);
    const secs = seconds % 60;

    if (hours > 0) {
        return `${hours}h ${minutes}m`;
    } else if (minutes > 0) {
        return `${minutes}m ${secs}s`;
    }
    return `${secs}s`;
}


function escapeHtml(s) {
    return String(s ?? '')
        .replace(/&/g, '&amp;')
        .replace(/</g, '&lt;')
        .replace(/>/g, '&gt;')
        .replace(/"/g, '&quot;')
        .replace(/'/g, '&#39;');
}

function addActivityLogItem(type, message) {
    // #845: stored as ISO-8601 UTC, which carries no zone; formatActivityTime shows it.
    const timestamp = new Date().toISOString();
    activityLog.unshift({ type, message, timestamp });
    // Order by instant, not by push order: a wall-clock step cannot leave an older row above a newer one.
    activityLog.sort(compareActivityNewestFirst);
    boundHistoryBuffer(activityLog, 'end');
    if (activityLog.length > ACTIVITY_LOG_CAP) {
        activityLog.length = ACTIVITY_LOG_CAP;
    }

    persistActivityLog();
    updateActivityLog();
    announceActivity(type, message);
}

// #962: the visual feeds are re-rendered wholesale (and live in hidden tabs),
// so they are aria-live="off"; only the new item goes to a dedicated,
// always-present live region. Text only, never HTML.
const ACTIVITY_ANNOUNCE_KEEP = 5;
const activityAnnouncer = createActivityAnnouncer();
function mediaQueryMatches(query) {
    try {
        return !!(window.matchMedia && window.matchMedia(query).matches);
    } catch (_) {
        return false;
    }
}

// Short sine blip. No asset file. A missing or suspended context stays silent.
function playDangerChime() {
    const AC = window.AudioContext || window.webkitAudioContext;
    if (!AC) return;
    try {
        if (!dangerAudioCtx) dangerAudioCtx = new AC();
    } catch (_) {
        return;
    }
    const ctx = dangerAudioCtx;
    const start = () => {
        try {
            const t = ctx.currentTime;
            const osc = ctx.createOscillator();
            const gain = ctx.createGain();
            osc.type = 'sine';
            osc.frequency.setValueAtTime(880, t);
            osc.frequency.exponentialRampToValueAtTime(440, t + 0.12);
            gain.gain.setValueAtTime(0.0001, t);
            gain.gain.exponentialRampToValueAtTime(0.05, t + 0.015);
            gain.gain.exponentialRampToValueAtTime(0.0001, t + 0.16);
            osc.connect(gain);
            gain.connect(ctx.destination);
            osc.start(t);
            osc.stop(t + 0.18);
        } catch (_) { /* autoplay policy or a closed context */ }
    };
    if (ctx.state === 'suspended') {
        ctx.resume().then(start).catch(() => {});
    } else {
        start();
    }
}

function considerDangerSound(type, announced) {
    const decision = dangerSoundDecision({
        type,
        enabled: dangerSoundEnabled,
        reducedMotion: mediaQueryMatches('(prefers-reduced-motion: reduce)'),
        prefersMuted: mediaQueryMatches('(prefers-muted: reduce)') || mediaQueryMatches('(prefers-muted)'),
        announced,
    });
    if (decision.play) playDangerChime();
}

function announceActivity(type, message) {
    const region = document.getElementById('activity-announce');
    if (!region) return;
    const text = activityAnnouncer.text(type, message);
    considerDangerSound(type, text != null);
    if (!text) return;
    const node = document.createElement('div');
    node.textContent = text;
    region.appendChild(node);
    while (region.childElementCount > ACTIVITY_ANNOUNCE_KEEP) region.firstElementChild.remove();
}

let activityPinned = false;
document.addEventListener('DOMContentLoaded', () => {
    ['activity-log', 'overview-activity'].forEach(id => {
        const el = document.getElementById(id);
        if (!el) return;
        el.addEventListener('scroll', () => {
            activityPinned = el.scrollTop + el.clientHeight < el.scrollHeight - 8;
        });
    });
});


// #906: rows are built with DOM APIs only (textContent / setAttribute), never
// innerHTML, so API- or metrics-derived text can't become markup.
function renderActivityMessage(el, message) {
    for (const seg of splitLinks(message)) {
        if (seg.href) {
            const a = document.createElement('a');
            // #988: one helper for every new-tab URL (activity, Grafana, docs).
            applyExternalLink(a, seg.href);
            a.textContent = seg.text;
            el.appendChild(a);
        } else {
            el.appendChild(document.createTextNode(seg.text));
        }
    }
}

function renderActivityList(container, { maxItems = HISTORY_MAX_POINTS, levels = null, query = '' } = {}) {
    if (!container) return 0;
    // null levels = unfiltered (overview). A selection, including an empty one, is the Activity tab.
    const source = levels == null ? activityLog : filterActivityItems(activityLog, levels);
    const capped = source.slice(0, maxItems);
    // #1028: case-insensitive message substring. Overview passes query ''.
    const items = filterActivityMessages(capped, query);
    const frag = document.createDocumentFragment();
    // #961: empty log (cleared or unused) is a placeholder, not a blank panel.
    // A level filter or a search with no matches leaves the feed empty; those lines explain it.
    const emptyCopy = !items.length ? activityEmptyCopy(activityLog.length) : null;
    if (emptyCopy) {
        const empty = document.createElement('p');
        empty.className = 'activity-empty';
        empty.textContent = emptyCopy;
        frag.appendChild(empty);
    }
    for (const item of items) {
        const li = document.createElement('li');
        li.className = 'activity-item';
        const type = String(item.type || '');
        if (/^[a-z-]+$/.test(type)) li.classList.add(type);
        const ts = document.createElement('div');
        ts.className = 'activity-timestamp';
        // #845: zone-labelled time for the eye; the <time> element carries the UTC instant.
        const when = formatActivityTime(item.timestamp);
        const time = document.createElement('time');
        time.textContent = when.text;
        if (when.iso) time.setAttribute('datetime', when.iso);
        if (when.title) time.title = when.title;
        ts.appendChild(time);
        if (item.restored) {
            li.classList.add('restored');
            ts.appendChild(document.createTextNode(' \u00b7 '));
            const tag = document.createElement('span');
            tag.className = 'activity-restored-tag';
            tag.textContent = 'before reload';
            ts.appendChild(tag);
        }
        const msg = document.createElement('div');
        msg.className = 'activity-message';
        renderActivityMessage(msg, item.message);
        li.append(ts, msg);
        frag.appendChild(li);
    }
    container.replaceChildren(frag);
    return items.length;
}

function currentActivityQuery() {
    const input = document.getElementById('activity-search');
    return input ? input.value : '';
}

function syncActivitySearchStatus() {
    const capped = filterActivityItems(activityLog, activityLevelFilter).slice(0, HISTORY_MAX_POINTS);
    const query = currentActivityQuery();
    const shown = filterActivityMessages(capped, query).length;
    const status = document.getElementById('activity-filter-status');
    const clearBtn = document.getElementById('clear-activity-search');
    // An empty log uses the feed placeholder, not a search-miss line.
    const text = activityLog.length === 0 ? '' : activityFilterStatus(shown, capped.length, query);
    if (clearBtn) clearBtn.disabled = String(query).trim() === '';
    if (status) {
        status.textContent = text;
        status.hidden = text === '';
    }
}

// Search and Clear bypass the scroll pin so the visible rows match the field.
function renderActivitySearch() {
    const log = document.getElementById('activity-log');
    if (log) {
        renderActivityList(log, {
            maxItems: HISTORY_MAX_POINTS,
            levels: activityLevelFilter,
            query: currentActivityQuery()
        });
    }
    syncActivityLevelChips();
    syncActivitySearchStatus();
}

function setupActivitySearch() {
    const input = document.getElementById('activity-search');
    const clearBtn = document.getElementById('clear-activity-search');
    if (input) {
        const apply = () => renderActivitySearch();
        input.addEventListener('input', apply);
        input.addEventListener('search', apply);
        input.addEventListener('keydown', (event) => {
            if (event.key !== 'Escape' || !input.value) return;
            event.preventDefault();
            input.value = '';
            apply();
        });
    }
    if (clearBtn) {
        clearBtn.addEventListener('click', () => {
            if (input) {
                input.value = '';
                input.focus();
            }
            renderActivitySearch();
        });
    }
}

function updateActivityLog() {

    const logContainers = [
        document.getElementById('overview-activity'),
        document.getElementById('activity-log')
    ];

    logContainers.forEach(container => {
        if (!container) return;
        if (activityPinned && container.id === "activity-log" && currentActivityQuery().trim() === '') return;
        const maxItems = container.id === 'overview-activity' ? 8 : HISTORY_MAX_POINTS;
        // #1027: chips filter the Activity tab only. Overview stays the latest mix.
        const levels = container.id === 'activity-log' ? activityLevelFilter : null;
        // #1028: search filters the Activity tab only. Overview stays unfiltered.
        const query = container.id === 'activity-log' ? currentActivityQuery() : '';
        renderActivityList(container, { maxItems, levels, query });
    });
    syncActivityLevelChips();
    syncActivitySearchStatus();
}

function syncActivityLevelChips() {
    const counts = activityLevelCounts(activityLog);
    document.querySelectorAll('#tab-activity .activity-chip[data-level]').forEach(btn => {
        const level = btn.getAttribute('data-level');
        const countEl = btn.querySelector('[data-level-count]');
        if (countEl) countEl.textContent = String(counts[level] || 0);
        btn.setAttribute('aria-pressed', activityLevelFilter.has(level) ? 'true' : 'false');
    });
    const empty = document.getElementById('activity-filter-empty');
    if (!empty) return;
    const filtering = activityLevelFilter.size > 0;
    const matches = filtering ? filterActivityItems(activityLog, activityLevelFilter).length : activityLog.length;
    // An empty log uses the feed placeholder, not the filter-miss line.
    empty.hidden = !filtering || matches > 0 || activityLog.length === 0;
}

// #1029: sessionStorage can be missing or throw (privacy mode, quota). Never fatal.
function sessionGet(key) {
    try {
        if (typeof window === 'undefined' || !window.sessionStorage) return null;
        return window.sessionStorage.getItem(key);
    } catch (_) { return null; }
}
function sessionSet(key, value) {
    try {
        if (typeof window !== 'undefined' && window.sessionStorage) window.sessionStorage.setItem(key, String(value));
    } catch (_) { /* quota / privacy */ }
}
function sessionRemove(key) {
    try {
        if (typeof window !== 'undefined' && window.sessionStorage) window.sessionStorage.removeItem(key);
    } catch (_) { /* ignore */ }
}

function persistActivityLog() {
    const items = capActivityLog(activityLog);
    if (!items.length) {
        sessionRemove(ACTIVITY_STORE_KEY);
        return;
    }
    sessionSet(ACTIVITY_STORE_KEY, JSON.stringify(items));
}

function syncActivityStaleNotes() {
    ['overview-activity', 'activity-log'].forEach((id) => {
        const feed = document.getElementById(id);
        if (!feed || !feed.parentNode) return;
        const noteId = 'activity-stale-note-' + id;
        let note = document.getElementById(noteId);
        if (!activityStaleText) {
            if (note) note.remove();
            return;
        }
        if (!note) {
            note = document.createElement('p');
            note.id = noteId;
            note.className = 'activity-stale-note';
            note.setAttribute('role', 'status');
            note.textContent = activityStaleText;
            feed.parentNode.insertBefore(note, feed);
            return;
        }
        if (note.textContent !== activityStaleText) note.textContent = activityStaleText;
    });
}

function restorePersistedActivityLog() {
    const restored = restoreActivityLog(sessionGet(ACTIVITY_STORE_KEY));
    // #845: rows saved by the previous build have a local clock reading and no zone,
    // so they cannot be labelled or ordered. They are dropped; the note counts the rest.
    const rows = restored.items.filter((item) => activityTimeMs(item.timestamp) !== null);
    activityLog = rows.map((item) => ({
        type: item.type,
        message: item.message,
        timestamp: item.timestamp,
        restored: true
    })).sort(compareActivityNewestFirst);
    activityStaleText = activityStaleNote(rows.length);
    syncActivityStaleNotes();
    if (activityLog.length) updateActivityLog();
}

function clearActivityLog() {
    activityLog.length = 0;
    activityStaleText = null;
    activityPinned = false;
    persistActivityLog();
    syncActivityStaleNotes();
    updateActivityLog();
}

function detectSignificantChanges(metrics) {
    const prev = previousMetrics;

    if (metrics['stage1_urls_discovered_total'] > prev['stage1_urls_discovered_total']) {
        const newUrls = metrics['stage1_urls_discovered_total'] - prev['stage1_urls_discovered_total'];
        const line = formatActivity('success', 'Stage 1: Discovered {count} new URL(s)', { count: newUrls });
        addActivityLogItem(line.type, line.message);
    }

    if (metrics['stage2_pages_analyzed_total'] > prev['stage2_pages_analyzed_total']) {
        const newPages = metrics['stage2_pages_analyzed_total'] - prev['stage2_pages_analyzed_total'];
        const line = formatActivity('success', 'Stage 2: Analyzed {count} new page(s)', { count: newPages });
        addActivityLogItem(line.type, line.message);
    }

    if (metrics['stage3_summaries_created_total'] > prev['stage3_summaries_created_total']) {
        const newSummaries = metrics['stage3_summaries_created_total'] - prev['stage3_summaries_created_total'];
        const line = formatActivity('success', 'Stage 3: Created {count} new summary(ies)', { count: newSummaries });
        addActivityLogItem(line.type, line.message);
    }

    if (metrics['stage4_large_doc_summaries_total'] > prev['stage4_large_doc_summaries_total']) {
        const newLarge = metrics['stage4_large_doc_summaries_total'] - prev['stage4_large_doc_summaries_total'];
        const line = formatActivity('success', 'Stage 4: Processed {count} large document(s)', { count: newLarge });
        addActivityLogItem(line.type, line.message);
    }

    if (metrics['stage3_documents_deduplicated_total'] > prev['stage3_documents_deduplicated_total']) {
        const dedupCount = metrics['stage3_documents_deduplicated_total'] - prev['stage3_documents_deduplicated_total'];
        const line = formatActivity('warning', 'Stage 3: Deduplicated {count} document(s)', { count: dedupCount });
        addActivityLogItem(line.type, line.message);
    }
}

function updateHistoricalData(metrics, now = new Date()) {
    latestMetrics = metrics || {};
    const timeLabel = now.toLocaleTimeString();

    // Each series is capped on its own at rawCap. A short chart-label series
    // must not leave urls, pages, summaries, or sampleTimes free to grow (#691).
    // Line charts downsample that buffer to HISTORY_MAX_POINTS (#1014).
    const cap = historicalData.rawCap;
    pushHistorySample(historicalData.timestamps, timeLabel, cap);
    pushHistorySample(historicalData.urls, metrics['stage1_urls_discovered_total'] || 0, cap);
    pushHistorySample(historicalData.pages, metrics['stage2_pages_analyzed_total'] || 0, cap);
    pushHistorySample(historicalData.summaries, metrics['stage3_summaries_created_total'] || 0, cap);
    pushHistorySample(historicalData.sampleTimes, now.getTime(), cap);
    enforceHistoryCap(historicalData, 'start');
    recordOverviewErrorRate(metrics, now.getTime());
    updatePerformanceCharts();
    markChartsHaveSample();
}
function projectAt(values, indices) {
    const out = new Array(indices.length);
    for (let k = 0; k < indices.length; k++) out[k] = values[indices[k]];
    return out;
}

function updatePerformanceCharts() {
    // Plot a downsampled view. historicalData itself stays the raw buffer (#1014).
    const plotMax = HISTORY_MAX_POINTS;
    const idx = downsampleIndices(
        [historicalData.urls, historicalData.pages, historicalData.summaries],
        plotMax,
        historicalData.sampleTimes
    );
    const labels = projectAt(historicalData.timestamps, idx);

    if (charts.urls) {
        charts.urls.data.labels = labels;
        charts.urls.data.datasets[0].data = projectAt(historicalData.urls, idx);
        scheduleMetricsChartPaint(charts.urls);
    }

    if (charts.pages) {
        charts.pages.data.labels = labels;
        charts.pages.data.datasets[0].data = projectAt(historicalData.pages, idx);
        scheduleMetricsChartPaint(charts.pages);
    }

    if (charts.summaries) {
        charts.summaries.data.labels = labels;
        charts.summaries.data.datasets[0].data = projectAt(historicalData.summaries, idx);
        scheduleMetricsChartPaint(charts.summaries);
    }

    if (charts.throughput && historicalData.timestamps.length > 1) {
        const urlsRate = [];
        const pagesRate = [];
        const rateTimes = [];
        const rateLabels = [];

        for (let i = 1; i < historicalData.urls.length; i++) {
            const ms = historicalData.sampleTimes[i] - historicalData.sampleTimes[i-1];
            urlsRate.push(ratePerMinute(historicalData.urls[i], historicalData.urls[i-1], ms));
            pagesRate.push(ratePerMinute(historicalData.pages[i], historicalData.pages[i-1], ms));
            rateTimes.push(historicalData.sampleTimes[i]);
            rateLabels.push(historicalData.timestamps[i]);
        }

        const rateIdx = downsampleIndices([urlsRate, pagesRate], plotMax, rateTimes);
        charts.throughput.data.labels = projectAt(rateLabels, rateIdx);
        charts.throughput.data.datasets[0].data = projectAt(urlsRate, rateIdx);
        charts.throughput.data.datasets[1].data = projectAt(pagesRate, rateIdx);
        scheduleMetricsChartPaint(charts.throughput);
    }
    applyComparisonBaselines();
    syncAllChartTables();
    updateOverviewSparklines();
}

// Line charts that can carry a previous-hour overlay (#1035). Bars and the
// routing doughnut are snapshots, not time series, so they are left alone.
const COMPARISON_CHARTS = {
    urls: ['urls'],
    pages: ['pages'],
    summaries: ['summaries'],
    throughput: ['urlsRate', 'pagesRate'],
};

function livePointCount(chart, live, index) {
    const ds = live[index];
    if (ds && Array.isArray(ds.data)) return ds.data.length;
    if (index === 0 && chart.data && Array.isArray(chart.data.labels)) return chart.data.labels.length;
    return 0;
}

function applyComparisonBaselines() {
    let placeholderCount = 0;
    let realCount = 0;
    for (const [chartKey, seriesKeys] of Object.entries(COMPARISON_CHARTS)) {
        const chart = charts[chartKey];
        if (!chart || !chart.data || !chart.data.datasets) continue;
        const live = chart.data.datasets.filter(ds => ds.ccBaseline !== COMPARISON_BASELINE_ROLE);
        if (!comparisonEnabled) {
            if (live.length !== chart.data.datasets.length) {
                chart.data.datasets = live;
                try { chart.update('none'); } catch (_) {}
            }
            continue;
        }
        const next = live.slice();
        seriesKeys.forEach((seriesKey, i) => {
            const series = comparisonBaselineSeries(
                livePointCount(chart, live, i),
                readPrevHourAverage(latestMetrics, seriesKey)
            );
            if (series.placeholder) placeholderCount += 1;
            else realCount += 1;
            if (typeof chartPalette === 'function') {
                series.borderColor = chartPalette(resolvedTheme()).baseline;
            }
            next.push(series);
        });
        chart.data.datasets = next;
        try { chart.update('none'); } catch (_) {}
    }
    const note = document.getElementById('comparison-baseline-note');
    if (!note) return;
    const text = comparisonNote(comparisonEnabled, placeholderCount, realCount);
    if (!text) {
        note.textContent = '';
        note.hidden = true;
        return;
    }
    if (note.hidden) note.hidden = false;
    if (note.textContent !== text) note.textContent = text;
}

function setComparisonMode(on, persist) {
    comparisonEnabled = !!on;
    const btn = document.getElementById('compare-prev-hour');
    if (btn) btn.setAttribute('aria-pressed', comparisonEnabled ? 'true' : 'false');
    if (persist) storeSet(STORE_COMPARE_KEY, comparisonEnabled ? '1' : '0');
    applyComparisonBaselines();
    if (typeof syncAllChartTables === 'function') syncAllChartTables();
}

function setupComparisonToggle() {
    const btn = document.getElementById('compare-prev-hour');
    if (!btn) return;
    btn.addEventListener('click', () => setComparisonMode(!comparisonEnabled, true));
    if (storeGet(STORE_COMPARE_KEY) === '1') setComparisonMode(true, false);
}

// Highlight the Pipeline-tab stage cards that processed work in the last
// interval; previously stages 1-2 were hardcoded active forever (#976).
function applyStageActivity(rates) {
    const flags = stageActivity(rates);
    document.querySelectorAll('#tab-pipeline .stage-card').forEach((card, i) => {
        const on = !!flags[i];
        card.classList.toggle('active', on);
        card.dataset.activity = on ? 'active' : 'idle';
    });
}

// #384: Overview stage-card badges and the System Health stage rows track the
// live sample: Running when the stage moved work in the last interval (or has
// a queue backlog), Standby when idle with an empty queue, Unknown when the
// stage's counter is not exported. The fetch-failure path repaints both as
// Unknown/danger.
const STAGE_BADGE_LABELS = { running: 'Running', standby: 'Standby', unknown: 'Unknown' };
const STAGE_BADGE_CLASSES = { running: 'badge-success', standby: 'badge-info', unknown: 'badge-danger' };
function applyStageBadges(metrics, rates) {
    const states = stageBadgeStates(metrics, rates);
    states.forEach((state, i) => {
        const badge = document.getElementById(`overview-s${i + 1}-badge`);
        if (badge) {
            badge.textContent = STAGE_BADGE_LABELS[state];
            badge.classList.remove('badge-info', 'badge-success', 'badge-danger');
            badge.classList.add(STAGE_BADGE_CLASSES[state]);
        }
        setHealthTile(`stage${i + 1}-health`, `Stage ${i + 1}`, state !== 'unknown', STAGE_BADGE_LABELS[state]);
    });
}

function calculateRates(metrics, now = Date.now()) {
    // #141: all rates are per minute, from the actual time since the last sample.
    const prev = previousMetrics;
    const elapsedMs = previousMetricsAt ? now - previousMetricsAt : 0;
    const rates = { urls: 0, pages: 0, summaries: 0, largeDocs: 0 };
    if (Object.keys(prev).length > 0) {
        rates.urls = ratePerMinute(metrics['stage1_urls_discovered_total'], prev['stage1_urls_discovered_total'], elapsedMs);
        rates.pages = ratePerMinute(metrics['stage2_pages_analyzed_total'], prev['stage2_pages_analyzed_total'], elapsedMs);
        rates.summaries = ratePerMinute(metrics['stage3_summaries_created_total'], prev['stage3_summaries_created_total'], elapsedMs);
        rates.largeDocs = ratePerMinute(metrics['stage4_large_doc_summaries_total'], prev['stage4_large_doc_summaries_total'], elapsedMs);
    }
    return rates;
}


/** Announce System Health tile transitions once per change (#1096). */
const _healthLastState = Object.create(null);

function setHealthTile(id, label, healthy, detailText) {
    const el = document.getElementById(id);
    if (!el) return;
    const state = healthy ? 'healthy' : 'unhealthy';
    const value = detailText || (healthy ? 'Healthy' : 'Unhealthy');
    const prev = _healthLastState[id];
    el.classList.toggle('healthy', healthy);
    el.classList.toggle('unhealthy', !healthy);
    const valueEl = el.querySelector('.health-value');
    if (valueEl) valueEl.textContent = value;
    if (prev === state + '|' + value) return;
    _healthLastState[id] = state + '|' + value;
    const live = document.getElementById('health-announce');
    if (live) {
        live.textContent = `${label}: ${value}`;
    }
}


// One forced layout per poll restarts every changed metric's flash (#1012).
const _flashQueue = [];
let _pollT0 = null;

function setFlashingText(el, value) {
    if (!el) return;
    const next = String(value);
    if (el.textContent === next) return;
    el.textContent = next;
    el.classList.remove('flash');
    _flashQueue.push(el);
}

function flushFlashingText() {
    if (_flashQueue.length === 0) return;
    const pending = _flashQueue.splice(0, _flashQueue.length);
    void pending[0].offsetWidth;
    for (let i = 0; i < pending.length; i++) pending[i].classList.add('flash');
}

function setMetricText(id, value) {
    setFlashingText(document.getElementById(id), value);
}

function setPrefixedMetric(prefixes, suffix, value) {
    for (let i = 0; i < prefixes.length; i++) {
        setFlashingText(document.getElementById(prefixes[i] + suffix), value);
    }
}

function sameSeries(prev, next) {
    if (!prev || prev.length !== next.length) return false;
    for (let i = 0; i < next.length; i++) {
        if (prev[i] !== next[i]) return false;
    }
    return true;
}

// Idle polls used to call Chart.update even when the series had not moved.
function writeChartDataset(chart, values) {
    if (!chart || !chart.data || !chart.data.datasets || !chart.data.datasets[0]) return;
    if (sameSeries(chart.data.datasets[0].data, values)) return;
    chart.data.datasets[0].data = values;
    chart.update('none');
}

function pollPerf() {
    return (typeof performance !== 'undefined') ? performance : null;
}

function beginPollMeasure() {
    const perf = pollPerf();
    _pollT0 = perf && typeof perf.now === 'function' ? perf.now() : Date.now();
    if (!perf || typeof perf.mark !== 'function') return;
    try { if (typeof perf.clearMarks === 'function') perf.clearMarks(POLL_MARK_START); } catch (_) {}
    try { if (typeof perf.clearMarks === 'function') perf.clearMarks(POLL_MARK_END); } catch (_) {}
    try { if (typeof perf.clearMeasures === 'function') perf.clearMeasures(POLL_MEASURE_NAME); } catch (_) {}
    try { perf.mark(POLL_MARK_START); } catch (_) {}
}

function finishPollMeasure() {
    const perf = pollPerf();
    let duration = null;
    const t1 = perf && typeof perf.now === 'function' ? perf.now() : Date.now();
    if (perf && typeof perf.mark === 'function' && typeof perf.measure === 'function') {
        try {
            perf.mark(POLL_MARK_END);
            let measure = perf.measure(POLL_MEASURE_NAME, POLL_MARK_START, POLL_MARK_END);
            if ((!measure || typeof measure.duration !== 'number') && typeof perf.getEntriesByName === 'function') {
                const entries = perf.getEntriesByName(POLL_MEASURE_NAME);
                measure = entries && entries[entries.length - 1];
            }
            if (measure && typeof measure.duration === 'number') duration = measure.duration;
        } catch (_) {}
    }
    if (duration === null && _pollT0 !== null) duration = t1 - _pollT0;
    if (typeof duration === 'number' && duration > POLL_MAIN_THREAD_BUDGET_MS) {
        console.warn(
            `[perf] updateDashboard main-thread work ${duration.toFixed(1)}ms exceeds ${POLL_MAIN_THREAD_BUDGET_MS}ms budget`
        );
    }
}

const MILESTONES = [1000, 10000, 100000, 1000000];
const milestonesHit = {};
let milestonesPrimed = false;

function checkMilestones(metrics) {
    const tracked = {
        stage1_urls_discovered_total: 'URLs discovered',
        stage2_pages_analyzed_total: 'pages analyzed',
    };
    for (const [key, label] of Object.entries(tracked)) {
        const value = metrics[key] || 0;
        for (const m of MILESTONES) {
            const id = key + ':' + m;
            if (value >= m && !milestonesHit[id]) {
                milestonesHit[id] = true;
                // Milestones already passed on first load are recorded silently.
                if (milestonesPrimed) {
                    const line = formatActivity('success', 'Milestone: {count} {label}', { count: m, label: label });
                    addActivityLogItem(line.type, line.message);
                }
            }
        }
    }
    milestonesPrimed = true;
}

// #412: job progress strip. Dashes until a series is reported; no zeros are invented.
function renderJobProgress(metrics, rates) {
    const root = document.getElementById('job-progress');
    if (!root) return;
    const p = jobProgress(metrics, rates);
    const fmt = v => (v === null ? '—' : formatNumber(v));
    root.dataset.state = p.state;
    const badge = document.getElementById('job-progress-badge');
    const labels = { empty: 'Waiting', running: 'Running', idle: 'Idle' };
    if (badge) badge.textContent = labels[p.state];
    const status = document.getElementById('job-progress-status');
    if (status) {
        status.textContent = p.state === 'empty'
            ? 'Metrics not reported yet. Values appear once the exporter reports this job.'
            : p.state === 'running' ? 'Job running. Refreshes with each metrics poll.' : 'No active throughput in the last sample.';
    }
    const set = (id, text) => { const el = document.getElementById(id); if (el) el.textContent = text; };
    set('job-progress-urls-min', fmt(p.state === 'empty' ? null : p.urlsPerMinute));
    set('job-progress-queue', fmt(p.queueDepth));
    p.stages.forEach((s, i) => set(`job-progress-stage${i + 1}`, fmt(s.total)));
}

// #666: one Chart.js update per frame. Data is already the latest snapshot;
// a second sample before the frame runs only joins this set.
let chartPaintScheduled = false;
const chartsPendingPaint = new Set();

function scheduleMetricsChartPaint(chart) {
    if (chart && typeof chart.update === 'function') chartsPendingPaint.add(chart);
    if (chartPaintScheduled || chartsPendingPaint.size === 0) return;
    chartPaintScheduled = true;
    const flush = () => {
        chartPaintScheduled = false;
        const pending = Array.from(chartsPendingPaint);
        chartsPendingPaint.clear();
        for (const ch of pending) {
            try { ch.update('none'); } catch (_) {}
        }
    };
    if (typeof requestAnimationFrame === 'function') requestAnimationFrame(flush);
    else if (typeof setTimeout === 'function') setTimeout(flush, 0);
    else flush();
}

// #987: warning triangle for a stage row or card whose series was not exported.
function warningIcon(extraClass) {
    const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
    svg.setAttribute('class', 'ui-icon ' + extraClass);
    svg.setAttribute('viewBox', '0 0 24 24');
    svg.setAttribute('aria-hidden', 'true');
    svg.setAttribute('focusable', 'false');
    svg.setAttribute('fill', 'none');
    svg.setAttribute('stroke', 'currentColor');
    svg.setAttribute('stroke-width', '2');
    svg.setAttribute('stroke-linecap', 'round');
    svg.setAttribute('stroke-linejoin', 'round');
    const tri = document.createElementNS('http://www.w3.org/2000/svg', 'path');
    tri.setAttribute('d', 'M10.29 3.86 1.82 18a2 2 0 0 0 1.71 3h16.94a2 2 0 0 0 1.71-3L13.71 3.86a2 2 0 0 0-3.42 0z');
    const stem = document.createElementNS('http://www.w3.org/2000/svg', 'path');
    stem.setAttribute('d', 'M12 9v4');
    const dot = document.createElementNS('http://www.w3.org/2000/svg', 'path');
    dot.setAttribute('d', 'M12 17h.01');
    svg.append(tri, stem, dot);
    return svg;
}

function ensureStageMetricFigure(el) {
    const parent = el.parentElement;
    if (!parent) return null;
    if (parent.classList.contains('stage-metric-figure')) return parent;
    const fig = document.createElement('span');
    fig.className = 'stage-metric-figure';
    parent.insertBefore(fig, el);
    fig.appendChild(el);
    return fig;
}

function applyStageMetricElement(el, text, missing) {
    if (!el) return;
    const next = String(text);
    setFlashingText(el, next);
    // Attributes change only on a state flip, so an idle poll writes nothing (#1012).
    const wasMissing = el.classList.contains('is-missing');
    const row = typeof el.closest === 'function' ? el.closest('.stage-metric, .metric-row') : null;
    if (row) row.classList.toggle('is-missing', !!missing);
    el.classList.toggle('is-missing', !!missing);
    if (missing && !wasMissing) {
        el.title = 'Not reported by the metrics exporter';
        el.setAttribute('aria-label', 'Not reported');
    } else if (!missing && wasMissing) {
        el.removeAttribute('title');
        el.removeAttribute('aria-label');
    }
    const fig = ensureStageMetricFigure(el);
    if (!fig) return;
    const icon = fig.querySelector('.stage-metric-warn');
    if (missing) {
        if (!icon) fig.insertBefore(warningIcon('stage-metric-warn'), el);
    } else if (icon) {
        icon.remove();
    }
}

function paintStageMetric(id, reading, presentText) {
    applyStageMetricElement(
        document.getElementById(id),
        stageMetricText(reading, presentText),
        !!(reading && reading.missing)
    );
}

// Spinner while the card's values are still the first-load placeholders, and
// a dashed card plus title icon once any of its series is missing (#987).
function syncStageCardStates() {
    document.querySelectorAll('#tab-pipeline .stage-card, #tab-overview .grid-4 > .card').forEach(card => {
        const loading = !!card.querySelector('.metric-value.is-loading, .stage-metric-value.is-loading');
        // Scout instances are often unreported on purpose. That row still shows
        // its own warning, but it must not mark the whole Stage 1 card partial.
        const missingRows = card.querySelectorAll('.stage-metric.is-missing, .metric-row.is-missing');
        const partial = !loading && Array.from(missingRows).some(row => !row.querySelector('#scout-instances'));
        card.classList.toggle('is-card-loading', loading);
        card.classList.toggle('is-partial', partial);
        if (loading) card.setAttribute('aria-busy', 'true');
        else card.removeAttribute('aria-busy');
        const title = card.querySelector('.stage-title, .card-title');
        if (!title) return;
        let spinner = title.querySelector('.stage-card-spinner');
        if (loading) {
            if (!spinner) {
                spinner = document.createElement('span');
                spinner.className = 'stage-card-spinner';
                spinner.setAttribute('aria-hidden', 'true');
                title.insertBefore(spinner, title.firstChild);
            }
        } else if (spinner) {
            spinner.remove();
        }
        const icon = title.querySelector('.stage-card-warn');
        const note = title.querySelector('.stage-card-missing-note');
        if (partial) {
            if (!icon) title.insertBefore(warningIcon('stage-card-warn'), title.firstChild);
            if (!note) {
                const span = document.createElement('span');
                span.className = 'visually-hidden stage-card-missing-note';
                span.textContent = 'Some metrics were not reported';
                title.appendChild(span);
            }
        } else {
            if (icon) icon.remove();
            if (note) note.remove();
        }
    });
}

function updateDashboard(metrics) {
    beginPollMeasure();
    try {
    checkMilestones(metrics);
    if (metricsWasDown) {
        metricsWasDown = false;
        // spoken once via the activity announcer (#962), not a second region
        const line = formatActivity('success', 'Metrics connection restored');
        addActivityLogItem(line.type, line.message);
    }
    const s1Discovered = stageMetricReading(metrics, 'stage1_urls_discovered_total');
    const s1Queued = stageMetricReading(metrics, 'stage1_urls_queued_total');
    const s2Analyzed = stageMetricReading(metrics, 'stage2_pages_analyzed_total');
    const s2Quality = stageMetricReading(metrics, 'stage2_quality_docs_total');
    const s2Massive = stageMetricReading(metrics, 'stage2_massive_docs_total');
    const s2Words = stageMetricReading(metrics, 'stage2_avg_word_count');
    const s3Summaries = stageMetricReading(metrics, 'stage3_summaries_created_total');
    const s3Dedup = stageMetricReading(metrics, 'stage3_documents_deduplicated_total');
    const s4Summaries = stageMetricReading(metrics, 'stage4_large_doc_summaries_total');
    const s4Compression = stageMetricReading(metrics, 'stage4_avg_compression_ratio');
    const s1DiscoveredN = stageMetricNumber(s1Discovered);
    const s2AnalyzedN = stageMetricNumber(s2Analyzed);
    const s2QualityN = stageMetricNumber(s2Quality);
    const s2MassiveN = stageMetricNumber(s2Massive);
    const s3SummariesN = stageMetricNumber(s3Summaries);
    const s4SummariesN = stageMetricNumber(s4Summaries);

    const rates = calculateRates(metrics);
    renderJobProgress(metrics, rates);

    // topbar status is owned by setConnectionStatus (#945)
    setMetricText('topbar-urls', stageMetricText(s1Discovered, formatNumber(s1DiscoveredN)));
    setMetricText('topbar-summaries', stageMetricText(s3Summaries, formatNumber(s3SummariesN)));
    // #989: same counters as the top bar, repeated in the overview strip.
    paintStageMetric('overview-kpi-urls', s1Discovered, formatNumber(s1DiscoveredN));
    paintStageMetric('overview-kpi-summaries', s3Summaries, formatNumber(s3SummariesN));

    const stagePairs = [
        ['s1-discovered', s1Discovered, formatNumber(s1DiscoveredN)],
        ['s1-queued', s1Queued, formatNumber(stageMetricNumber(s1Queued))],
        ['s2-analyzed', s2Analyzed, formatNumber(s2AnalyzedN)],
        ['s2-quality', s2Quality, formatNumber(s2QualityN)],
        ['s3-summaries', s3Summaries, formatNumber(s3SummariesN)],
        ['s3-dedup', s3Dedup, formatNumber(stageMetricNumber(s3Dedup))],
        ['s4-summaries', s4Summaries, formatNumber(s4SummariesN)],
        ['s4-compression', s4Compression, stageCompressionLabel(s4Compression.value)],
    ];
    for (const [suffix, reading, presentText] of stagePairs) {
        for (const prefix of ['overview', 'pipeline']) {
            paintStageMetric(`${prefix}-${suffix}`, reading, presentText);
        }
    }
    paintStageMetric('pipeline-s2-massive', s2Massive, formatNumber(s2MassiveN));
    paintStageMetric('pipeline-s2-words', s2Words, formatNumber(stageMetricNumber(s2Words)));
    paintStageMetric('pipeline-s3-rate', s3Summaries, rates.summaries.toFixed(1) + '/min');
    paintStageMetric('pipeline-s4-rate', s4Summaries, rates.largeDocs.toFixed(1) + '/min');
    const scout = stageMetricReading(metrics, 'pipeline_scout_instances');
    paintStageMetric('scout-instances', scout, formatNumber(stageMetricNumber(scout)));

    applyStageActivity(rates);
    applyStageBadges(metrics, rates);

    paintStageMetric('perf-s1-rate', s1Discovered, rates.urls.toFixed(1) + ' URLs/min');
    paintStageMetric('perf-s2-rate', s2Analyzed, rates.pages.toFixed(1) + ' pages/min');
    paintStageMetric('perf-s3-rate', s3Summaries, rates.summaries.toFixed(1) + ' summaries/min');
    paintStageMetric('perf-s4-rate', s4Summaries, rates.largeDocs.toFixed(1) + ' docs/min');

    const redisKeys = metrics['pipeline_redis_keys'] || 0;
    const redisMemory = metrics['pipeline_redis_memory_bytes'] || 0;
    setMetricText('redis-keys', formatNumber(redisKeys));
    setMetricText('redis-memory', formatBytes(redisMemory));

    // System Health tiles (#1096)
    const redisReported = ('pipeline_redis_keys' in metrics) || ('pipeline_redis_memory_bytes' in metrics);
    setHealthTile('redis-health', 'Redis', redisReported, redisReported ? 'Healthy' : 'Unreachable');
    const metricsOk = Boolean(metrics) && Object.keys(metrics).length > 0;
    setHealthTile('metrics-health', 'Metrics', metricsOk, metricsOk ? 'Collecting' : 'Stale');

    const lastUpdateEl = document.getElementById('last-update');
    if (lastUpdateEl) lastUpdateEl.textContent = formatEpochTime(metrics['pipeline_last_update_timestamp']);

    // #389/#393: these tiles used to be hardcoded (12 tables, 8 scouts). Show
    // a real value when the exporter reports one, otherwise an explicit dash.
    setReportedValue('delta-table-count', countLabelValues(metrics, 'delta_lake_records', 'table'));
    const lastRefreshEl = document.getElementById('last-refresh-time');
    if (lastRefreshEl) lastRefreshEl.textContent = new Date().toLocaleTimeString();
    const uptimeEl = document.getElementById('uptime');
    if (uptimeEl) uptimeEl.textContent = getUptime();

    // #690: summary counters above stay live. Chart history does not.
    // History refresh syncs every data table once. Doing it here as well
    // rebuilt all six tables twice per poll (#1012).
    if (!metricsFlood.degraded) {
        writeChartDataset(charts.stageProgression, [s1DiscoveredN, s2AnalyzedN, s3SummariesN, s4SummariesN]);
        writeChartDataset(charts.routing, [s2QualityN, s2MassiveN]);
    }

    if (Object.keys(previousMetrics).length > 0) {
        detectSignificantChanges(metrics);
    }

    if (!metricsFlood.degraded) updateHistoricalData(metrics);
    renderScrapeTargets(metrics);

    renderQueueDepthViz(metrics);

    if (metricsFlood.degraded) {
        previousMetrics = {
            stage1_urls_discovered_total: metrics['stage1_urls_discovered_total'],
            stage2_pages_analyzed_total: metrics['stage2_pages_analyzed_total'],
            stage3_summaries_created_total: metrics['stage3_summaries_created_total'],
            stage4_large_doc_summaries_total: metrics['stage4_large_doc_summaries_total'],
            stage3_documents_deduplicated_total: metrics['stage3_documents_deduplicated_total'],
        };
    } else {
        previousMetrics = { ...metrics };
    }
    previousMetricsAt = Date.now();
    syncStageDrilldownValues();
    syncStageCardStates();
    } finally {
        flushFlashingText();
        finishPollMeasure();
    }
}

// #1052: rank hosts from the metrics sample (or an API stub of the same
// shape). Rows are DOM nodes with textContent so a host cannot become markup.
function renderScrapeTargets(metrics) {
    const empty = document.getElementById('scrape-targets-empty');
    const table = document.getElementById('scrape-targets-table');
    const list = document.getElementById('scrape-targets-list');
    if (!empty || !table || !list || typeof topScrapeTargets !== 'function') return;
    const summary = topScrapeTargets(metrics);
    list.replaceChildren();
    if (summary.missing) {
        empty.hidden = false;
        empty.textContent = summary.empty;
        table.hidden = true;
        return;
    }
    empty.hidden = true;
    table.hidden = false;
    for (const row of summary.rows) {
        const tr = document.createElement('tr');
        const host = document.createElement('td');
        host.textContent = row.host;
        const value = document.createElement('td');
        value.textContent = Number.isFinite(row.value) ? formatNumber(row.value) : '\u2014';
        tr.appendChild(host);
        tr.appendChild(value);
        list.appendChild(tr);
    }
}

function readMetricsFloodLimits() {
    const loc = typeof location !== 'undefined' ? location : null;
    const win = typeof window !== 'undefined' ? window : {};
    return metricsFloodLimits({
        CC_METRICS_FLOOD: win.CC_METRICS_FLOOD,
        search: loc ? loc.search : '',
    });
}

function clockMs() {
    return (typeof performance !== 'undefined' && typeof performance.now === 'function')
        ? performance.now()
        : Date.now();
}

function applyMetricsFlood(decision) {
    const was = !!metricsFlood.degraded;
    metricsFlood = { degraded: !!decision.degraded, calm: decision.calm || 0 };
    const banner = document.getElementById('metrics-flood-banner');
    const text = document.getElementById('metrics-flood-text');
    const host = document.getElementById('main');
    if (host && host.classList) host.classList.toggle('metrics-flood', !!decision.degraded);
    if (banner) {
        if (decision.degraded) {
            if (text) text.textContent = metricsFloodBannerText(decision);
            banner.hidden = false;
        } else {
            banner.hidden = true;
        }
    }
    if (decision.entered && !was) {
        const line = formatActivity('warning', 'Metrics flood: charts paused, showing summary counters only');
        addActivityLogItem(line.type, line.message);
    } else if (decision.recovered) {
        const line = formatActivity('success', 'Metrics flood cleared: charts resumed');
        addActivityLogItem(line.type, line.message);
    }
}

// #1002: horizontal bars from queueDepthView(metrics). Text nodes only.
function renderQueueDepthViz(metrics) {
    const root = document.getElementById('queue-depth-viz');
    const tbody = document.querySelector('#queue-depth-viz-table tbody');
    const status = document.getElementById('queue-depth-viz-status');
    if (!root || !tbody || typeof queueDepthView !== 'function') return;
    const view = queueDepthView(metrics);
    root.replaceChildren();
    tbody.replaceChildren();
    for (const bar of view.bars) {
        const row = document.createElement('div');
        row.className = 'qd-row';
        const name = document.createElement('div');
        name.className = 'qd-name';
        name.textContent = bar.label;
        const track = document.createElement('div');
        track.className = 'qd-track';
        track.setAttribute('role', 'img');
        track.setAttribute('aria-label', bar.aria);
        const fill = document.createElement('div');
        fill.className = 'qd-fill qd-' + bar.level;
        fill.style.width = bar.pct.toFixed(1) + '%';
        track.appendChild(fill);
        const meta = document.createElement('div');
        meta.className = 'qd-meta';
        meta.textContent = bar.meta;
        row.append(name, track, meta);
        root.appendChild(row);
        const tr = document.createElement('tr');
        for (const value of [bar.label, bar.depthText, bar.levelLabel, String(bar.warn), String(bar.critical)]) {
            const td = document.createElement('td');
            td.textContent = value;
            tr.appendChild(td);
        }
        tbody.appendChild(tr);
    }
    if (status && status.textContent !== view.summary) status.textContent = view.summary;
}


function setReportedValue(id, value) {
    const el = document.getElementById(id);
    if (!el) return;
    if (value === null || value === undefined) {
        el.textContent = '\u2014';
        el.title = 'Not reported by the metrics exporter';
    } else {
        el.textContent = formatNumber(value);
        el.removeAttribute('title');
    }
}

function renderHealthHistory() {
    const strip = document.getElementById('health-history');
    if (!strip) return;
    const view = healthHistoryView(pollHistory, HEALTH_HISTORY_LIMIT);
    strip.replaceChildren();
    strip.setAttribute('aria-label', view.label);
    for (const kind of view.slots) {
        const seg = document.createElement('span');
        seg.className = 'health-seg health-seg-' + kind;
        seg.setAttribute('aria-hidden', 'true');
        strip.appendChild(seg);
    }
    const caption = document.getElementById('health-history-caption');
    if (caption) caption.textContent = view.caption;
}

function notePollOutcome(ok) {
    pollHistory = pushPollOutcome(pollHistory, ok, HEALTH_HISTORY_LIMIT);
    renderHealthHistory();
}

function setConnectionStatus(kind, pipelineRunning) {
    // kind: 'online' | 'never' | 'offline'
    const state = connectionState(kind, pipelineRunning, consecutiveFetchFailures);
    connectionStateKey = state.key;
    const sys = document.getElementById('system-status');
    const top = document.getElementById('topbar-status');
    const labels = {
        online: 'Online',
        never: 'Not connected',
        offline: 'Disconnected',
    };
    if (sys) {
        sys.classList.remove('online', 'offline', 'never');
        sys.classList.add(kind === 'online' ? 'online' : kind === 'never' ? 'never' : 'offline');
        const span = sys.querySelector('span:last-child');
        if (span) { const __n = labels[kind] || kind; if (span.textContent !== String(__n)) { span.textContent = __n; span.classList.remove('flash'); void span.offsetWidth; span.classList.add('flash'); } else { span.textContent = __n; } }
    }
    const title = documentTitle(state, BASE_TITLE);
    if (document.title !== title) document.title = title;
    if (top) { const __n = state.top; if (top.textContent !== String(__n)) { top.textContent = __n; top.classList.remove('flash'); void top.offsetWidth; top.classList.add('flash'); } else { top.textContent = __n; } }
}

// #401: Redis queue depths from serve.py. Only when served over http(s) (the
// API lives on this origin); a file:// page has no server to ask.
const QUEUES_URL = '/api/queues';
async function fetchQueueDepths() {
    if (typeof window === 'undefined' || !/^https?:$/.test(window.location.protocol)) return;
    const status = document.getElementById('queue-depths-status');
    const tbody = document.getElementById('queue-depths');
    if (!status || !tbody) return;
    let payload = null;
    try {
        const ctrl = typeof AbortController !== 'undefined' ? new AbortController() : null;
        const timer = ctrl ? setTimeout(() => ctrl.abort(), METRICS_TIMEOUT_MS) : null;
        try {
            const resp = await fetch(QUEUES_URL, { cache: 'no-store', signal: ctrl ? ctrl.signal : undefined });
            payload = await resp.json().catch(() => ({ ok: false, error: `HTTP ${resp.status}` }));
        } finally {
            if (timer) clearTimeout(timer);
        }
    } catch (error) {
        payload = { ok: false, error: (error && error.name === 'AbortError') ? 'timed out' : 'request failed' };
    }
    const { error, rows } = queueDepthRows(payload);
    tbody.replaceChildren();
    if (error) {
        status.textContent = error;
        return;
    }
    status.textContent = rows.length ? `Updated ${new Date().toLocaleTimeString()}` : 'No queue keys configured (CC_QUEUE_KEYS).';
    for (const row of rows) {
        const tr = document.createElement('tr');
        for (const value of [row.key, row.type, row.depth === null ? '—' : formatNumber(row.depth)]) {
            const td = document.createElement('td');
            td.textContent = String(value);
            tr.appendChild(td);
        }
        tbody.appendChild(tr);
    }
}

let metricsApplySeq = 0; // #666: newest in-flight fetchMetrics owns the snapshot

// #1013: mark once, after the first successful metrics response has painted.
// Duration is performance.now() (ms since navigation) when User Timing exists,
// otherwise ms since this script started. Local warm-cache target is <2s.
let ttfmRecorded = false;
function noteFirstMeaningfulMetrics() {
    if (typeof scheduleFirstMeaningfulMark !== 'function' || typeof timeToFirstMeaningful !== 'function') return;
    const useTiming = typeof performance !== 'undefined' && typeof performance.now === 'function';
    const scheduled = scheduleFirstMeaningfulMark({
        already: ttfmRecorded,
        requestAnimationFrame: (typeof requestAnimationFrame === 'function')
            ? (fn) => requestAnimationFrame(fn)
            : null,
        onPaint() {
            const durationMs = useTiming ? performance.now() : (Date.now() - startTime);
            const sample = timeToFirstMeaningful(durationMs);
            if (!sample) return;
            try {
                if (useTiming && typeof performance.mark === 'function') {
                    performance.mark(sample.name);
                    if (typeof performance.measure === 'function') {
                        performance.measure(sample.name, { start: 0, end: sample.durationMs, detail: sample });
                    }
                }
            } catch (_) { /* User Timing is optional */ }
            if (typeof window !== 'undefined') window.__CC_TTFM__ = sample;
            if (!sample.withinTarget) {
                console.info(`Control Center TTFM ${Math.round(sample.durationMs)}ms is over the local warm-cache target of ${sample.targetMs}ms`);
            }
        },
    });
    if (scheduled) ttfmRecorded = true;
}

// One metrics sample, from a poll or from the opt-in stream (#656).
function acceptMetricsText(text) {
    const parseStarted = clockMs();
    const metrics = parseMetrics(text);
    const decision = advanceMetricsFlood(metricsFlood, {
        seriesCount: metricSeriesCount(metrics),
        parseMs: clockMs() - parseStarted,
    }, readMetricsFloodLimits());
    applyMetricsFlood(decision);
    updateDashboard(metrics);
    hasEverSucceeded = true;
    lastMetricsAt = Date.now();
    consecutiveFetchFailures = 0;
    finishLoading(false);
    hideFetchError();
    hideOfflineBanner();
    renderStale();
    setConnectionStatus('online', metrics['pipeline_running']);
    notePollOutcome(true);
    noteFirstMeaningfulMetrics();
}

// #656 (opt-in): while the stream delivers samples, scheduled polls skip the
// metrics request. An upstream error or a closed stream hands back to polling.
let metricsStream = null;
let sseLive = false;

function startMetricsStream() {
    if (metricsStream || typeof EventSource === 'undefined') return;
    const search = typeof location !== 'undefined' ? location.search : '';
    const flag = typeof window !== 'undefined' ? window.CC_SSE : undefined;
    if (!metricsStreamOptIn(search, flag)) return;
    if (METRICS_ENDPOINT.source !== 'default') return; // same-origin proxy only
    let es;
    try { es = new EventSource('/api/metrics/stream'); } catch (_) { return; }
    metricsStream = es;
    es.addEventListener('metrics', ev => {
        if (refreshPaused) return;
        let text;
        try { text = JSON.parse(ev.data); } catch (_) { return; }
        sseLive = true;
        try { acceptMetricsText(text); } catch (err) { console.error('Live metrics sample failed:', err); }
    });
    es.addEventListener('upstream', () => { sseLive = false; });
    es.onerror = () => {
        sseLive = false;
        if (es.readyState === EventSource.CLOSED) metricsStream = null;
    };
}

async function fetchMetrics() {
    const applySeq = ++metricsApplySeq;
    const main = document.getElementById('main') || document.querySelector('.container');
    if (main) main.setAttribute('aria-busy', 'true');
    try {
        // #1031/#1032: aborts a previous in-flight request; times out after 4s.
        if (!metricsFetcher) {
            metricsFetcher = createMetricsFetcher({ fetch: (u, init) => fetch(u, init), timeoutMs: METRICS_TIMEOUT_MS });
        }
        const text = await metricsFetcher.fetchText(METRICS_URL);
        // #666: a slower overlapping response must not paint over a newer snapshot.
        if (applySeq !== metricsApplySeq) return;
        acceptMetricsText(text);
    } catch (error) {
        if (error && error.superseded) return; // a newer request owns the result (#1031)
        metricsWasDown = true;
        console.error('Error fetching metrics:', error);
        const failure = metricsFailureActivity(error, METRICS_TIMEOUT_MS);
        if (!hasEverSucceeded) finishLoading(true);
        // #1004: navigator.onLine false is Wi-Fi/network, not an exporter 5xx/CORS/timeout.
        if (!browserIsOnline()) {
            const line = formatActivity('warning', OFFLINE_BANNER_COPY);
            addActivityLogItem(line.type, line.message);
            showOfflineBanner();
        } else {
            const line = formatActivity(failure.type, '{message}', { message: failure.message });
            addActivityLogItem(line.type, line.message);
            hideOfflineBanner();
            showFetchError(failure.message);
        }
        consecutiveFetchFailures += 1;
        setConnectionStatus(hasEverSucceeded ? 'offline' : 'never');
        notePollOutcome(false);
        document.querySelectorAll('.card-badge.badge-info, .card-badge.badge-success').forEach(b => {
            b.textContent = 'Unknown';
            b.classList.remove('badge-info', 'badge-success');
            b.classList.add('badge-danger');
        });
        document.querySelectorAll('.health-item.healthy').forEach(el => {
            el.classList.remove('healthy');
            el.classList.add('unhealthy');
            const v = el.querySelector('.health-value');
            if (v) v.textContent = 'Unreachable';
        });
        renderJobProgress(null, null);
        const delta = document.getElementById('delta-tables');
        if (delta) delta.textContent = '—';
        if (typeof setHealthTile === 'function') {
            setHealthTile('metrics-health', 'Metrics', false, 'Fetch failed');
            setHealthTile('redis-health', 'Redis', false, 'Unknown');
            // #384: stage rows are live too; a failed fetch means Unknown.
            for (let i = 1; i <= 4; i++) setHealthTile(`stage${i}-health`, `Stage ${i}`, false, 'Unknown');
        }
    } finally {
        if (main) main.setAttribute('aria-busy', 'false');
    }
}


function showMetricsCopyToast(message, ok) {
    const el = document.getElementById('metrics-copy-toast');
    if (!el) return;
    el.classList.toggle('is-error', !ok);
    el.hidden = false;
    el.textContent = message;
    if (metricsCopyToastTimer) clearTimeout(metricsCopyToastTimer);
    metricsCopyToastTimer = setTimeout(() => {
        el.hidden = true;
        metricsCopyToastTimer = null;
    }, 3200);
}

async function writeClipboardText(text) {
    if (typeof navigator !== 'undefined' && navigator.clipboard && typeof navigator.clipboard.writeText === 'function') {
        try {
            await navigator.clipboard.writeText(text);
            return;
        } catch (_) { /* permission or insecure context; try the fallback */ }
    }
    if (typeof document === 'undefined' || typeof document.execCommand !== 'function') {
        throw new Error('clipboard unavailable');
    }
    const ta = document.createElement('textarea');
    ta.value = text;
    ta.setAttribute('readonly', '');
    ta.style.position = 'fixed';
    ta.style.top = '0';
    ta.style.left = '-9999px';
    document.body.appendChild(ta);
    let ok = false;
    try {
        ta.select();
        ok = document.execCommand('copy');
    } finally {
        ta.remove();
    }
    if (!ok) throw new Error('clipboard unavailable');
}

async function copyMetricsSnapshotToClipboard() {
    const result = await copyMetricsSnapshot(lastParsedMetrics, writeClipboardText);
    showMetricsCopyToast(result.message, result.outcome === 'copied');
}

function downloadBlob(filename, mime, text) {
    const blob = new Blob([text], { type: mime });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = filename;
    a.rel = 'noopener';
    document.body.appendChild(a);
    a.click();
    a.remove();
    URL.revokeObjectURL(url);
    const live = document.getElementById('refresh-status');
    if (live) live.textContent = `Downloaded ${filename}`;
}

// #1018: one PNG per chart for incident notes. Stamp is UTC so two uploads
// of the same second sort together; canvas id is the filename prefix.
function chartPngStamp(when) {
    const d = when instanceof Date && !Number.isNaN(when.getTime()) ? when : new Date();
    const p = (n) => String(n).padStart(2, '0');
    return `${d.getUTCFullYear()}${p(d.getUTCMonth() + 1)}${p(d.getUTCDate())}T${p(d.getUTCHours())}${p(d.getUTCMinutes())}${p(d.getUTCSeconds())}Z`;
}

function chartPngFilename(canvasId, when) {
    const slug = String(canvasId || 'chart').replace(/[^A-Za-z0-9_-]+/g, '-').replace(/^-+|-+$/g, '') || 'chart';
    return `${slug}-${chartPngStamp(when)}.png`;
}

function downloadChartPng(canvas, when) {
    const live = document.getElementById('refresh-status');
    const fail = () => {
        if (live) live.textContent = 'Chart PNG unavailable';
        return null;
    };
    if (!canvas || typeof canvas.toDataURL !== 'function') return fail();
    let href;
    try {
        href = canvas.toDataURL('image/png');
    } catch (_) {
        return fail();
    }
    if (typeof href !== 'string' || href.indexOf('data:image/png') !== 0) return fail();
    const canvasId = canvas.id || (typeof canvas.getAttribute === 'function' ? canvas.getAttribute('id') : '');
    const filename = chartPngFilename(canvasId, when);
    const a = document.createElement('a');
    a.href = href;
    a.download = filename;
    a.rel = 'noopener';
    if (document.body) document.body.appendChild(a);
    a.click();
    if (typeof a.remove === 'function') a.remove();
    if (live) live.textContent = `Downloaded ${filename}`;
    return filename;
}

function setupChartPngExports() {
    document.querySelectorAll('[data-chart-export]').forEach(btn => {
        btn.addEventListener('click', () => {
            const id = btn.getAttribute('data-chart-export');
            downloadChartPng(id ? document.getElementById(id) : null);
        });
    });
}

function exportActivityLog(format) {
    const rows = activityLog.map(item => ({
        timestamp: item.timestamp || '',
        type: item.type || '',
        message: item.message || ''
    }));
    if (format === 'json') {
        downloadBlob('activity-log.json', 'application/json', JSON.stringify(rows, null, 2));
        return;
    }
    const esc = (v) => `"${String(v).replace(/"/g, '""')}"`;
    const lines = ['timestamp,type,message'];
    for (const r of rows) {
        lines.push([esc(r.timestamp), esc(r.type), esc(r.message)].join(','));
    }
    downloadBlob('activity-log.csv', 'text/csv', lines.join('\n'));
}

const chartTableSig = new WeakMap();

function chartTableSignature(chart) {
    const labels = (chart.data && chart.data.labels) || [];
    const datasets = (chart.data && chart.data.datasets) || [];
    const parts = [String(labels.length)];
    for (let i = 0; i < labels.length; i++) parts.push(String(labels[i]));
    for (let idx = 0; idx < datasets.length; idx++) {
        const ds = datasets[idx] || {};
        let hidden = false;
        if (typeof chart.getDatasetMeta === 'function') {
            const meta = chart.getDatasetMeta(idx);
            hidden = !!(meta && meta.hidden);
        }
        const data = ds.data || [];
        parts.push(String(ds.label || ''), hidden ? '1' : '0', String(data.length));
        for (let j = 0; j < data.length; j++) parts.push(String(data[j]));
    }
    return parts.join('\u0001');
}

function syncChartDataTable(chart, tableId) {
    const table = document.getElementById(tableId);
    if (!table || !chart) return;
    const sig = chartTableSignature(chart);
    if (chartTableSig.get(table) === sig) return;
    chartTableSig.set(table, sig);
    const thead = table.querySelector('thead');
    const tbody = table.querySelector('tbody');
    const labels = chart.data.labels || [];
    const datasets = chart.data.datasets || [];
    thead.innerHTML = `<tr><th scope="col">Label</th>${datasets.map(ds => `<th scope="col">${escapeHtml(ds.label || 'Series')}</th>`).join('')}</tr>`;
    const n = Math.max(labels.length, ...datasets.map(ds => (ds.data || []).length), 0);
    let body = '';
    for (let i = 0; i < n; i++) {
        body += `<tr><th scope="row">${escapeHtml(labels[i] ?? i)}</th>`;
        for (const ds of datasets) {
            const v = (ds.data || [])[i];
            body += `<td>${v == null ? '' : escapeHtml(v)}</td>`;
        }
        body += '</tr>';
    }
    tbody.innerHTML = body;

    const legend = document.getElementById(`${tableId}-legend`);
    if (legend && datasets.length) {
        legend.innerHTML = datasets.map((ds, idx) => {
            const hidden = typeof chart.getDatasetMeta === 'function' && chart.getDatasetMeta(idx)?.hidden;
            const pressed = hidden ? 'false' : 'true';
            return `<button type="button" class="btn btn-ghost" data-dataset-index="${idx}" aria-pressed="${pressed}">${escapeHtml(ds.label || `Series ${idx + 1}`)}</button>`;
        }).join('');
        legend.querySelectorAll('button[data-dataset-index]').forEach(btn => {
            btn.addEventListener('click', () => {
                const i = Number(btn.getAttribute('data-dataset-index'));
                const meta = chart.getDatasetMeta(i);
                meta.hidden = !meta.hidden;
                chart.update();
                btn.setAttribute('aria-pressed', meta.hidden ? 'false' : 'true');
            });
        });
    }
}


// #1003: Overview error/sec. A missing counter stays an em dash and does not
// append a zero (that would look like a quiet pipeline). The first sample
// has no previous counter, so the rate stays unknown until the next poll.
function recordOverviewErrorRate(metrics, nowMs) {
    const present = !!metrics && Object.prototype.hasOwnProperty.call(metrics, ERROR_COUNTER);
    historicalData.errorMetricPresent = present;
    if (!present) {
        setMetricText('overview-error-rate', '\u2014');
        setErrorRateBadge(null);
        return;
    }
    const elapsed = previousMetricsAt ? nowMs - previousMetricsAt : 0;
    const previous = Object.prototype.hasOwnProperty.call(previousMetrics, ERROR_COUNTER)
        ? previousMetrics[ERROR_COUNTER]
        : undefined;
    const rate = errorPerSecond(metrics[ERROR_COUNTER], previous, elapsed);
    if (rate == null) {
        setMetricText('overview-error-rate', '\u2014');
        setErrorRateBadge(null);
        return;
    }
    historicalData.errorRates.push(rate);
    if (historicalData.errorRates.length > historicalData.rawCap) {
        historicalData.errorRates.shift();
    }
    setMetricText('overview-error-rate', formatErrorRate(rate));
    setErrorRateBadge(rate);
}

function setErrorRateBadge(rate) {
    const badge = document.getElementById('overview-error-badge');
    if (!badge) return;
    const state = errorRateBadge(rate);
    badge.textContent = state.text;
    badge.className = 'card-badge badge-' + state.level;
}

function sparkPath(values, w = 100, h = 28) {
    if (!values || values.length < 2) return '';
    const min = Math.min(...values);
    const max = Math.max(...values);
    const span = max - min || 1;
    return values.map((v, i) => {
        const x = (i / (values.length - 1)) * w;
        const y = h - ((v - min) / span) * (h - 4) - 2;
        return `${i === 0 ? 'M' : 'L'}${x.toFixed(1)},${y.toFixed(1)}`;
    }).join(' ');
}

function updateOverviewSparklines() {
    const series = [
        ['overview-s1-discovered', historicalData.urls],
        ['overview-s2-analyzed', historicalData.pages],
        ['overview-s3-summaries', historicalData.summaries],
        ['overview-s4-summaries', historicalData.summaries],
        ['overview-error-rate', historicalData.errorRates],
    ];
    for (const [id, values] of series) {
        const svg = document.getElementById(`spark-${id}`);
        const dir = document.getElementById(`spark-dir-${id}`);
        if (!svg) continue;
        if (id === 'overview-error-rate' && historicalData.errorMetricPresent === false) {
            if (dir) dir.textContent = 'Trend: metric not reported';
            if (!values || values.length < 2) svg.innerHTML = '';
            continue;
        }
        if (!values || values.length < 2) {
            svg.innerHTML = '';
            if (dir) dir.textContent = 'Trend: waiting for samples';
            continue;
        }
        const d = sparkPath(values);
        const first = values[0];
        const last = values[values.length - 1];
        const delta = last - first;
        const arrow = delta > 0 ? '▲ rising' : delta < 0 ? '▼ falling' : '● flat';
        const shown = Number.isInteger(delta) ? String(delta) : delta.toFixed(2);
        svg.innerHTML = `<path d="${d}" fill="none" stroke="currentColor" stroke-width="1.5" />`;
        if (dir) dir.textContent = `Trend: ${arrow} (${delta >= 0 ? '+' : ''}${shown})`;
    }
}

function syncAllChartTables() {
    const map = [
        ['throughput', 'table-throughput'],
        ['stageProgression', 'table-stage'],
        ['routing', 'table-routing'],
        ['urls', 'table-urls'],
        ['pages', 'table-pages'],
        ['summaries', 'table-summaries'],
    ];
    for (const [key, tid] of map) {
        if (charts[key]) syncChartDataTable(charts[key], tid);
    }
}



function resetChartHistory() {
    for (const key of Object.keys(historicalData)) {
        if (Array.isArray(historicalData[key])) historicalData[key].length = 0;
    }
    historicalData.timestamps.length = 0;
    historicalData.urls.length = 0;
    historicalData.pages.length = 0;
    historicalData.summaries.length = 0;
    historicalData.errorRates.length = 0;
    historicalData.errorMetricPresent = null;
    lastHistoryDayKey = null;
    Object.values(charts || {}).forEach(ch => {
        if (!ch?.data) return;
        ch.data.labels = [];
        (ch.data.datasets || []).forEach(ds => { ds.data = []; });
        try { ch.update('none'); } catch (_) {}
    });
    applyComparisonBaselines();
    syncAllChartTables?.();
    document.querySelectorAll('[id^="spark-dir-"]').forEach(el => {
        el.textContent = 'Trend: waiting for samples';
    });
    const live = document.getElementById('refresh-status');
    if (live) live.textContent = 'Chart history reset';
}


function applyDoughnutLegend(chart, width) {
    const legend = chart?.options?.plugins?.legend;
    if (!legend) return;
    const layout = doughnutLegendLayout(width);
    const labels = legend.labels || {};
    const same = legend.position === layout.position && labels.boxWidth === layout.labels.boxWidth;
    if (same) return;
    legend.position = layout.position;
    legend.labels = Object.assign({}, labels, layout.labels);
    try { chart.update('none'); } catch (_) {}
}

function markChartsHaveSample() {
    if (chartsHaveSample) return;
    chartsHaveSample = true;
    Object.values(charts || {}).forEach(ch => {
        if (!ch?.options?.plugins) return;
        if (ch.options.plugins.legend) ch.options.plugins.legend.display = true;
        if (ch.options.plugins.tooltip) ch.options.plugins.tooltip.enabled = true;
        try { ch.update('none'); } catch (_) {}
    });
    document.querySelectorAll('.chart-container.is-empty').forEach(el => el.classList.remove('is-empty'));
    document.querySelectorAll('.chart-empty-placeholder').forEach(el => el.remove());
    document.querySelectorAll('.chart-container .skeleton').forEach(el => el.remove());
}

// #1025: one placeholder block. Cards use it as a bar; charts fill the plot.
function skeletonEl() {
    const el = document.createElement('div');
    el.className = 'skeleton';
    el.setAttribute('aria-hidden', 'true');
    return el;
}

function ensureChartPlaceholders() {
    if (chartsHaveSample || chartsUnavailable) return;
    document.querySelectorAll('.chart-container').forEach(el => {
        el.classList.add('is-empty');
        if (!el.querySelector('.skeleton')) {
            el.insertBefore(skeletonEl(), el.firstChild);
        }
        if (!el.querySelector('.chart-empty-placeholder')) {
            const ph = document.createElement('div');
            ph.className = 'chart-empty-placeholder';
            ph.textContent = 'Waiting for first metrics sample…';
            el.appendChild(ph);
        }
    });
}


function activateTab(tabName, pushUrl = true) {
    const tabButtons = document.querySelectorAll('.tab-button');
    const tabContents = document.querySelectorAll('.tab-content');
    let found = false;
    tabButtons.forEach(btn => {
        const on = btn.getAttribute('data-tab') === tabName;
        btn.classList.toggle('active', on);
        btn.setAttribute('aria-selected', on ? 'true' : 'false');
        btn.setAttribute('tabindex', on ? '0' : '-1'); // #153 roving tabindex
        if (on) found = true;
    });
    if (!found) return false;
    tabContents.forEach(content => {
        const on = content.id === `tab-${tabName}`;
        content.classList.toggle('active', on);
    });
    requestAnimationFrame(() => {
        Object.values(charts || {}).forEach(ch => { try { ch.resize(); } catch (_) {} });
    });
    storeSet(STORE_TAB_KEY, tabName); // #1034
    if (pushUrl) {
        const url = new URL(window.location.href);
        url.searchParams.set('tab', tabName);
        url.hash = tabName;
        history.replaceState(null, '', url);
    }
    return true;
}

// localStorage can be missing or throw (privacy mode, file://); never fatal.
function storeGet(key) {
    try { return window.localStorage ? window.localStorage.getItem(key) : null; } catch (_) { return null; }
}
function storeSet(key, value) {
    try { if (window.localStorage) window.localStorage.setItem(key, String(value)); } catch (_) { /* ignore */ }
}
function storeDel(key) {
    try { if (window.localStorage) window.localStorage.removeItem(key); } catch (_) { /* ignore */ }
}
function storeRemove(key) {
    try { if (window.localStorage) window.localStorage.removeItem(key); } catch (_) { /* ignore */ }
}

// #1017: accent picker writes --accent / --accent-ink / --accent-border.
function applyAccent(hex) {
    const vars = accentCssVars(hex);
    const root = document.documentElement;
    Object.keys(vars).forEach((name) => root.style.setProperty(name, vars[name]));
    const input = document.getElementById('accent-color');
    if (input && input.value !== vars['--accent']) input.value = vars['--accent'];
    return vars;
}

function setupAccentControl() {
    const stored = storeGet(STORE_ACCENT_KEY);
    const color = parseAccentColor(stored);
    if (stored && color !== String(stored).trim().toLowerCase()) storeDel(STORE_ACCENT_KEY);
    applyAccent(color);
    const input = document.getElementById('accent-color');
    if (input) {
        input.addEventListener('input', () => {
            const next = parseAccentColor(input.value);
            applyAccent(next);
            storeSet(STORE_ACCENT_KEY, next);
            const live = document.getElementById('refresh-status');
            if (live) live.textContent = 'Accent color updated';
        });
    }
    const resetBtn = document.getElementById('accent-reset');
    if (resetBtn) {
        resetBtn.addEventListener('click', () => {
            storeDel(STORE_ACCENT_KEY);
            applyAccent(DEFAULT_ACCENT);
            const live = document.getElementById('refresh-status');
            if (live) live.textContent = 'Accent color reset';
        });
    }
}

// #1020: query wins, then a remembered http(s) URL, then CC_METRICS_URL, then
// the relative default. A valid ?metrics= is what later visits remember.
function loadMetricsChoice() {
    const loc = typeof location !== 'undefined' ? location : null;
    METRICS_ENDPOINT = metricsEndpoint(loc, {
        stored: storeGet(STORE_METRICS_URL_KEY),
        override: (typeof window !== 'undefined' && window.CC_METRICS_URL) || null,
    });
    METRICS_URL = METRICS_ENDPOINT.url;
    if (METRICS_ENDPOINT.source === 'query') storeSet(STORE_METRICS_URL_KEY, METRICS_URL);
}
loadMetricsChoice();

function renderConnectionPopover() {
    const urlEl = document.getElementById('connection-metrics-url');
    const srcEl = document.getElementById('connection-metrics-source');
    const loc = typeof location !== 'undefined' ? location : null;
    if (urlEl) urlEl.textContent = METRICS_URL;
    if (srcEl) srcEl.textContent = metricsEndpointLabel(METRICS_ENDPOINT, loc);
    const forget = document.getElementById('connection-forget');
    if (!forget || forget.dataset.bound === '1') return;
    forget.dataset.bound = '1';
    const remembered = METRICS_ENDPOINT.source === 'query' || METRICS_ENDPOINT.source === 'storage';
    forget.hidden = !remembered;
    forget.addEventListener('click', () => {
        storeRemove(STORE_METRICS_URL_KEY);
        if (!loc) return;
        const next = new URL(loc.href);
        next.searchParams.delete('metrics');
        loc.assign(next.toString());
    });
}

function visibleTabNames() {
    return Array.from(document.querySelectorAll('.tab-button'))
        .filter(b => !b.hidden && b.style.display !== 'none')
        .map(b => b.getAttribute('data-tab'));
}

// #952/#1010: 1-5 switch tabs, R refreshes (see shortcutAction in format-utils.js).
// #556: S starts a job, P pauses or resumes auto-refresh, E and C export the
// activity log. Each one clicks or calls the same control the mouse uses, and
// none of them moves focus.
// #952/#1010: digits switch visible tabs (1-6 with Jobs), R refreshes
// (see shortcutAction in format-utils.js).
// #952/#1010/#1008: 1-5 switch tabs, R refreshes, ? lists them (format-utils.js).
function shortcutMapDialog() {
    return document.getElementById('shortcut-map');
}

function fillShortcutMap() {
    const rows = document.getElementById('shortcut-map-rows');
    if (!rows || typeof shortcutMapEntries !== 'function') return;
    rows.replaceChildren();
    for (const entry of shortcutMapEntries(visibleTabNames().length)) {
        const tr = document.createElement('tr');
        const keyCell = document.createElement('th');
        keyCell.scope = 'row';
        const kbd = document.createElement('kbd');
        kbd.textContent = entry.keys;
        keyCell.appendChild(kbd);
        const actionCell = document.createElement('td');
        actionCell.textContent = entry.action;
        tr.append(keyCell, actionCell);
        rows.appendChild(tr);
    }
}

function openShortcutMap() {
    const dlg = shortcutMapDialog();
    if (!dlg || dlg.open) return;
    fillShortcutMap();
    if (typeof dlg.showModal === 'function') dlg.showModal();
    else dlg.setAttribute('open', '');
}

function closeShortcutMap() {
    const dlg = shortcutMapDialog();
    if (dlg && dlg.open) dlg.close();
}

function setupShortcuts() {
    visibleTabNames().forEach((name, i) => {
        const btn = document.querySelector(`.tab-button[data-tab="${name}"]`);
        if (btn && i < 9) btn.setAttribute('aria-keyshortcuts', String(i + 1));
    });
    const manualBtn = document.getElementById('manual-refresh');
    if (manualBtn) manualBtn.setAttribute('aria-keyshortcuts', 'R');
    for (const [id, key] of [['job-start', 'S'], ['pause-refresh', 'P'], ['export-activity-json', 'E'], ['export-activity-csv', 'C']]) {
        const el = document.getElementById(id);
        if (el) el.setAttribute('aria-keyshortcuts', key);
    }
    const hint = document.getElementById('shortcut-hint');
    if (hint) hint.textContent = shortcutHintText(visibleTabNames().length);  // #503
    const closeBtn = document.getElementById('shortcut-map-close');
    if (closeBtn) closeBtn.addEventListener('click', closeShortcutMap);
    document.addEventListener('keydown', (event) => {
        // Stage drill-down owns the keyboard while it is open (#1033).
        if (stageDrilldownIsOpen()) return;
        const jobDrawer = document.getElementById('job-detail-drawer');
        if (jobDrawer && jobDrawer.open) return; // #998: modal owns the keyboard
        const action = shortcutAction(event, visibleTabNames());
        if (!action) return;
        const dlg = shortcutMapDialog();
        if (action.type === 'dismiss') {
            if (dlg && dlg.open) {
                event.preventDefault();
                closeShortcutMap();
            }
            return;
        }
        if (action.type === 'help') {
            event.preventDefault();
            if (event.repeat) return;
            if (dlg && dlg.open) closeShortcutMap();
            else openShortcutMap();
            return;
        }
        // The map is modal: tab and refresh keys wait until it is closed.
        if (dlg && dlg.open) {
            event.preventDefault();
            return;
        }
        event.preventDefault();
        if (action.type === 'tab') {
            activateTab(action.tab, true);
            const btn = document.querySelector(`.tab-button[data-tab="${action.tab}"]`);
            if (btn) btn.focus();
        } else if (action.type === 'refresh' && refreshScheduler) {
            requestRefresh();
        } else if (action.type === 'job-start') {
            const startBtn = document.getElementById('job-start');
            const decision = jobStartShortcutDecision(startBtn);
            if (decision.run) {
                startBtn.click();
            } else {
                const live = document.getElementById('job-start-status');
                if (live) live.textContent = decision.message;
            }
        } else if (action.type === 'pause') {
            const pauseBtn = document.getElementById('pause-refresh');
            if (pauseBtn) pauseBtn.click();
        } else if (action.type === 'export') {
            exportActivityLog(action.format);
        }
    });
}

// #963: no polling while the tab is hidden; fetch at once when it is shown
// again. A manual Pause (refreshPaused) is kept either way.
function setupVisibilityPause() {
    document.addEventListener('visibilitychange', () => {
        if (!refreshScheduler) return;
        const live = document.getElementById('refresh-status');
        if (document.hidden) {
            refreshScheduler.setPaused(true);
        } else if (!refreshPaused) {
            refreshScheduler.setPaused(false);
            refreshScheduler.refreshNow();
            if (live) live.textContent = 'Auto-refresh resumed';
        }
        renderCountdown();
    });
}

// #1037: muted until the operator opts in. The choice survives reloads.
function setupDangerSound() {
    dangerSoundEnabled = parseDangerSoundEnabled(storeGet(STORE_DANGER_SOUND_KEY));
    const box = document.getElementById('danger-sound-toggle');
    if (!box) return;
    box.checked = dangerSoundEnabled;
    box.addEventListener('change', () => {
        dangerSoundEnabled = !!box.checked;
        storeSet(STORE_DANGER_SOUND_KEY, dangerSoundEnabled ? '1' : '0');
        if (dangerSoundEnabled) {
            const AC = window.AudioContext || window.webkitAudioContext;
            try {
                if (AC && !dangerAudioCtx) dangerAudioCtx = new AC();
                if (dangerAudioCtx && dangerAudioCtx.state === 'suspended') {
                    dangerAudioCtx.resume().catch(() => {});
                }
            } catch (_) { /* toggle still persists without Web Audio */ }
        }
        const live = document.getElementById('refresh-status');
        if (live) {
            live.textContent = dangerSoundEnabled
                ? 'Sound alerts on for new danger activity'
                : 'Sound alerts off';
        }
    });
}

// #973: native leave prompt only while opted in and metrics are mid-error,
// or a recent non-restored danger row is still in the activity log.
function onLeaveGuard(event) {
    const decision = leaveGuardShouldPrompt({
        enabled: leaveGuardEnabled,
        status: connectionStateKey,
        activityLog: activityLog,
    });
    if (!decision.prompt) return;
    event.preventDefault();
    event.returnValue = '';
}

function setupLeaveGuard() {
    leaveGuardEnabled = parseLeaveGuardEnabled(storeGet(STORE_LEAVE_GUARD_KEY));
    const box = document.getElementById('leave-guard-toggle');
    if (box) {
        box.checked = leaveGuardEnabled;
        box.addEventListener('change', () => {
            leaveGuardEnabled = !!box.checked;
            storeSet(STORE_LEAVE_GUARD_KEY, leaveGuardEnabled ? '1' : '0');
            const live = document.getElementById('refresh-status');
            if (live) {
                live.textContent = leaveGuardEnabled
                    ? 'Ask before leaving while metrics are in error'
                    : 'Leave confirmation off';
            }
        });
    }
    window.addEventListener('beforeunload', onLeaveGuard);
}
// #1016: comfortable (default) or compact. Compact is the `compact` class on <html>,
// which cuts card padding 30%. Remembered in localStorage.
function applyDensityMode(mode) {
    const next = parseDensity(mode);
    document.documentElement.classList.toggle('compact', next === 'compact');
    const btn = document.getElementById('density-toggle');
    if (btn) {
        btn.setAttribute('aria-pressed', next === 'compact' ? 'true' : 'false');
        btn.textContent = next === 'compact' ? 'Compact' : 'Comfortable';
    }
    return next;
}

function setupDensityControl() {
    applyDensityMode(storeGet(STORE_DENSITY_KEY));
    const btn = document.getElementById('density-toggle');
    if (!btn) return;
    btn.addEventListener('click', () => {
        const current = btn.getAttribute('aria-pressed') === 'true' ? 'compact' : 'comfortable';
        const next = nextDensity(current);
        applyDensityMode(next);
        storeSet(STORE_DENSITY_KEY, next);
        const live = document.getElementById('refresh-status');
        if (live) live.textContent = next === 'compact' ? 'Card density set to compact' : 'Card density set to comfortable';
    });
}

// #1007: English is the only live locale. Selecting it does not navigate,
// persist, or rewrite documentElement.lang. A non-en value is put back.
function setupLocaleSwitcher() {
    const select = document.getElementById('locale-switcher');
    if (!select || typeof applyLocaleChoice !== 'function') return;
    const sync = () => {
        const result = applyLocaleChoice(select.value);
        if (select.value !== result.locale) select.value = result.locale;
    };
    sync();
    select.addEventListener('change', sync);
}

// #1015: 5/10/30s interval picker, remembered in localStorage.
function setupIntervalControl() {
    const select = document.getElementById('refresh-interval');
    const ms = parseRefreshInterval(storeGet(STORE_INTERVAL_KEY), REFRESH_INTERVAL);
    refreshScheduler.setInterval(ms);
    if (!select) return;
    select.value = String(ms);
    select.addEventListener('change', () => {
        const v = parseRefreshInterval(select.value, REFRESH_INTERVAL);
        refreshScheduler.setInterval(v);
        storeSet(STORE_INTERVAL_KEY, v);
        renderCountdown();
        const live = document.getElementById('refresh-status');
        if (live) live.textContent = `Auto-refresh every ${v / 1000} seconds`;
    });
}

// #1021: coach-mark checklist. Shows until Skip, Done, or Finish writes
// localStorage onboardingDone, then stays hidden.
function setupOnboarding() {
    const root = document.getElementById('onboarding');
    if (!root || typeof onboardingShouldShow !== 'function') return;
    let index = 0;
    if (!onboardingShouldShow(storeGet(ONBOARDING_STORAGE_KEY))) {
        root.hidden = true;
        return;
    }
    const paint = (view) => {
        root.hidden = !view.show;
        const status = document.getElementById('onboarding-status');
        const nextBtn = document.getElementById('onboarding-next');
        const prevBtn = document.getElementById('onboarding-prev');
        document.querySelectorAll('.is-coach-target').forEach(el => el.classList.remove('is-coach-target'));
        root.querySelectorAll('[data-onboarding-step]').forEach(el => {
            const on = view.show && el.getAttribute('data-onboarding-step') === view.stepId;
            el.classList.toggle('is-current', on);
            el.setAttribute('aria-current', on ? 'step' : 'false');
        });
        if (!view.show) {
            if (view.persist) storeSet(ONBOARDING_STORAGE_KEY, '1');
            if (status) status.textContent = 'First-visit tour dismissed';
            const active = document.activeElement;
            if (active && root.contains(active)) {
                const back = document.getElementById('tabbtn-overview');
                if (back && typeof back.focus === 'function') back.focus();
            }
            return;
        }
        const target = view.targetId ? document.getElementById(view.targetId) : null;
        if (target) target.classList.add('is-coach-target');
        if (prevBtn) prevBtn.disabled = view.index === 0;
        if (nextBtn) nextBtn.textContent = view.index >= view.total - 1 ? 'Finish' : 'Next';
        if (status && view.title) status.textContent = `Step ${view.index + 1} of ${view.total}: ${view.title}`;
    };
    const run = (action) => {
        const view = onboardingReduce({ index }, action);
        index = view.index;
        paint(view);
    };
    run({ type: 'show' });
    root.addEventListener('click', (event) => {
        const t = event.target;
        if (!t || typeof t.closest !== 'function') return;
        if (t.closest('#onboarding-skip')) { event.preventDefault(); run({ type: 'skip' }); return; }
        if (t.closest('#onboarding-done')) { event.preventDefault(); run({ type: 'done' }); return; }
        if (t.closest('#onboarding-next')) { event.preventDefault(); run({ type: 'next' }); return; }
        if (t.closest('#onboarding-prev')) { event.preventDefault(); run({ type: 'prev' }); return; }
        const step = t.closest('[data-onboarding-step]');
        if (!step) return;
        event.preventDefault();
        const id = step.getAttribute('data-onboarding-step');
        run({ type: 'goto', id });
        const spec = (typeof ONBOARDING_STEPS !== 'undefined' ? ONBOARDING_STEPS : []).find(s => s.id === id);
        if (spec && spec.tab) activateTab(spec.tab, true);
        const mark = spec && document.getElementById(spec.targetId);
        if (mark && typeof mark.focus === 'function') mark.focus();
    });
    root.addEventListener('keydown', (event) => {
        if (event.key !== 'Escape' || root.hidden) return;
        event.preventDefault();
        run({ type: 'skip' });
    });
}

function tabFromLocation() {
    const params = new URLSearchParams(window.location.search);
    const q = params.get('tab');
    if (q) return q;
    const h = (window.location.hash || '').replace(/^#/, '');
    return h || null;
}

function setupTabs() {
    setupChartPngExports();
    const resetHist = document.getElementById('reset-chart-history');
    if (resetHist) resetHist.addEventListener('click', resetChartHistory);

    const clearBtn = document.getElementById('clear-activity');
    if (clearBtn) clearBtn.addEventListener('click', clearActivityLog);
    const exportJson = document.getElementById('export-activity-json');
    if (exportJson) exportJson.addEventListener('click', () => exportActivityLog('json'));
    const exportCsv = document.getElementById('export-activity-csv');
    if (exportCsv) exportCsv.addEventListener('click', () => exportActivityLog('csv'));

    // #1027: toggle chips. No chip pressed shows every level; Danger alone is danger-only.
    const filterGroup = document.querySelector('#tab-activity .activity-filters');
    if (filterGroup) {
        filterGroup.addEventListener('click', (event) => {
            const btn = event.target.closest('button[data-level]');
            if (!btn || !filterGroup.contains(btn)) return;
            activityLevelFilter = toggleActivityLevel(activityLevelFilter, btn.getAttribute('data-level'));
            activityPinned = false;
            updateActivityLog();
        });
    }

    const tabButtons = document.querySelectorAll('.tab-button');
    const tabContents = document.querySelectorAll('.tab-content');

    tabButtons.forEach(button => {
        button.addEventListener('click', () => {
            const tabName = button.getAttribute('data-tab');
            activateTab(tabName, true);
        });
    });

    // #153 / #1026: WAI-ARIA tabs. Arrows / Home / End move between the
    // visible tabs and select them. In RTL, ArrowLeft is forward.
    const tablist = document.querySelector('[role="tablist"]');
    if (tablist) {
        tablist.addEventListener('keydown', (event) => {
            const tabs = Array.from(tablist.querySelectorAll('[role="tab"]')).filter(t => !t.hidden && t.style.display !== 'none');
            const current = tabs.indexOf(document.activeElement);
            if (current < 0) return;
            const rtl = getComputedStyle(tablist).direction === 'rtl';
            const next = tabKeyTarget(event.key, current, tabs.length, rtl);
            if (next === null) return;
            event.preventDefault();
            const target = tabs[next];
            activateTab(target.getAttribute('data-tab'), true);
            target.focus();
        });
    }
}

// #352: until the first successful fetch, numbers are placeholders, not zeros.
const LOADING_SELECTOR = '.metric-value, .stage-metric-value, .topbar-stat-value, .health-value';
function markLoading() {
    document.querySelectorAll(LOADING_SELECTOR).forEach(el => {
        el.classList.add('is-loading');
        el.setAttribute('aria-busy', 'true');
    });
    const top = document.getElementById('topbar-status');
    if (top) top.textContent = 'Loading…';
    syncStageCardStates();
}
function finishLoading(failed) {
    document.querySelectorAll('.is-loading').forEach(el => {
        el.classList.remove('is-loading');
        el.removeAttribute('aria-busy');
        // Never fetched: say "unknown" instead of revealing the static 0 / Never.
        if (failed) el.textContent = '\u2014';
    });
    syncStageCardStates();
}

// #1004: browser offline (navigator.onLine, online/offline events) is Wi-Fi or
// the network. Copy must not match the metrics exporter banner (5xx, CORS, timeout).
const OFFLINE_BANNER_COPY = 'You are offline. Check Wi-Fi or your network connection. This is not a metrics exporter error.';

function browserIsOnline() {
    if (typeof navigator === 'undefined' || navigator === null) return true;
    if (typeof navigator.onLine !== 'boolean') return true;
    return navigator.onLine;
}

function showOfflineBanner() {
    const banner = document.getElementById('offline-banner');
    const text = document.getElementById('offline-banner-text');
    // Unhide before writing so role=alert announces the new text.
    if (banner && banner.hidden) banner.hidden = false;
    if (text) text.textContent = OFFLINE_BANNER_COPY;
    hideFetchError();
}

function hideOfflineBanner() {
    const banner = document.getElementById('offline-banner');
    if (banner && !banner.hidden) banner.hidden = true;
}

function onBrowserOffline() {
    showOfflineBanner();
}

function onBrowserOnline() {
    hideOfflineBanner();
    // Refresh so a healthy exporter clears the UI and a still-down exporter
    // shows the metrics banner instead of the offline copy.
    if (refreshScheduler && refreshScheduler.isFetching()) {
        return Promise.resolve(refreshScheduler.refreshNow()).then(() => {
            if (!browserIsOnline() || !refreshScheduler || refreshScheduler.isFetching()) return;
            return requestRefresh();
        });
    }
    return requestRefresh();
}

function setupConnectivityBanner() {
    if (!browserIsOnline()) showOfflineBanner();
    if (typeof window === 'undefined' || typeof window.addEventListener !== 'function') return;
    window.addEventListener('offline', onBrowserOffline);
    window.addEventListener('online', onBrowserOnline);
}

// #362: visible error with a Retry control; cleared by the next success.
function showFetchError(message) {
    const banner = document.getElementById('fetch-error-banner');
    const text = document.getElementById('fetch-error-text');
    // Unhide before writing so role=alert announces the new text.
    if (banner && banner.hidden) banner.hidden = false;
    if (text) text.textContent = `Could not load metrics: ${message}`;
}
function hideFetchError() {
    const banner = document.getElementById('fetch-error-banner');
    if (banner && !banner.hidden) banner.hidden = true;
}

// #446: copy the diagnose command shown under the error. If the clipboard is
// unavailable or refuses, the status line says so and repeats the command.
function setupCopyDiagnose() {
    const btn = document.getElementById('copy-diagnose');
    if (!btn) return;
    btn.addEventListener('click', async () => {
        const command = (document.getElementById('diagnose-command') || {}).textContent || '';
        const status = document.getElementById('copy-diagnose-status');
        let copied = false;
        try {
            if (navigator.clipboard && navigator.clipboard.writeText) {
                await navigator.clipboard.writeText(command.trim());
                copied = true;
            }
        } catch (_) {
            copied = false;
        }
        if (status) {
            status.textContent = copied
                ? 'Diagnose command copied.'
                : `Could not copy. Run this instead: ${command.trim()}`;
        }
    });
}

// #351: Stale badge once the last good sample is older than 3 refresh intervals.
// #1005: also while the browser is offline, so a cached shell cannot look live.
let staleShown = false;
function renderStale() {
    const interval = refreshScheduler ? refreshScheduler.getInterval() : REFRESH_INTERVAL;
    const aged = staleState(lastMetricsAt, Date.now(), interval, 3).stale;
    const onLine = typeof navigator === 'undefined' ? true : navigator.onLine !== false;
    const stale = offlineShellStale(onLine, aged);
    const banner = document.getElementById('offline-shell-banner');
    if (banner && banner.hidden !== onLine) banner.hidden = onLine;
    ['stale-badge', 'topbar-stale'].forEach(id => {
        const el = document.getElementById(id);
        if (!el) return;
        const hide = !stale;
        if (el.hidden !== hide) el.hidden = hide;
        if (!onLine) el.title = 'Offline: metrics are not live and are not served from cache';
    });
    if (stale === staleShown) return;
    staleShown = stale;
    const live = document.getElementById('refresh-status');
    // The offline banner is the announcement. Avoid claiming metrics are current
    // when this session has not had a successful fetch (#1005).
    if (!live || !onLine) return;
    if (stale) live.textContent = 'Metrics are stale: no successful update for several intervals';
    else if (lastMetricsAt) live.textContent = 'Metrics are current again';
}

// #1005: optional. flags.sw defaults on; false skips registration entirely.
function registerOptionalShellCache() {
    const flags = window.__CC_FEATURES__ || {};
    if (!flags.sw) return;
    if (typeof navigator === 'undefined' || !navigator.serviceWorker) return;
    if (typeof location === 'undefined' || !/^https?:$/.test(location.protocol)) return;
    navigator.serviceWorker.register('/sw.js', { scope: '/' }).catch((err) => {
        console.warn('Optional shell cache was not registered', err);
    });
}

// #349: Refresh now shows a busy state while a fetch is in flight (it stays
// focusable: aria-disabled, not disabled), and the countdown restarts after it.
function setRefreshBusy(busy) {
    const btn = document.getElementById('manual-refresh');
    if (!btn) return;
    btn.setAttribute('aria-busy', busy ? 'true' : 'false');
    btn.setAttribute('aria-disabled', busy ? 'true' : 'false');
    btn.textContent = busy ? 'Refreshing…' : 'Refresh now';
}
function requestRefresh() {
    if (!refreshScheduler || refreshScheduler.isFetching()) return;
    return refreshScheduler.refreshNow();
}

function formatRelative(ts) {
    if (!ts) return 'never';
    const sec = Math.max(0, Math.floor((Date.now() - ts) / 1000));
    if (sec < 60) return sec + 's ago';
    if (sec < 3600) return Math.floor(sec / 60) + 'm ago';
    return Math.floor(sec / 3600) + 'h ago';
}
let lastMetricsAt = null;
let hasEverSucceeded = false;

// Display only: the countdown is read from the scheduler's nextFetchAt, so it
// reaches 0 exactly when a fetch starts and cannot drift from the poll (#986).
function renderCountdown() {
    if (!refreshScheduler) return;
    const el = document.getElementById('refresh-countdown');
    if (el) {
        const s = refreshScheduler.secondsRemaining();
        const text = s === null ? 'paused' : String(s);
        if (el.textContent !== text) el.textContent = text;
    }
    const rel = document.getElementById('last-updated-rel');
    if (rel) rel.textContent = formatRelative(lastMetricsAt);
    renderFooterSuccess();
    renderStale();
}

// #970: absolute time of the last successful metrics fetch. Failures leave
// lastMetricsAt alone, so this stays on the previous success (or Never).
function renderFooterSuccess() {
    const ok = document.getElementById('cc-footer-last-success');
    if (!ok) return;
    if (!lastMetricsAt) {
        if (ok.textContent !== 'Never') ok.textContent = 'Never';
        ok.removeAttribute('datetime');
        return;
    }
    const d = new Date(lastMetricsAt);
    const text = d.toLocaleTimeString();
    if (ok.textContent !== text) ok.textContent = text;
    const iso = d.toISOString();
    if (ok.getAttribute('datetime') !== iso) ok.setAttribute('datetime', iso);
}

function startCountdown() {
    renderCountdown();
    setInterval(renderCountdown, 250);
}

// One aria announcement per completed successful fetch (#1093).
async function fetchAndAnnounce() {
    const before = lastMetricsAt;
    setRefreshBusy(true);
    try {
        await Promise.all([sseLive ? Promise.resolve() : fetchMetrics(), fetchQueueDepths()]);
    } finally {
        setRefreshBusy(false);
    }
    const live = document.getElementById('refresh-status');
    if (live && lastMetricsAt !== before) live.textContent = 'Metrics refreshed';
    renderCountdown();
}


// #1033: click or Enter/Space on a pipeline stage card opens a side panel
// with a subset of that stage's metrics and placeholder job/queue links.
// #941: Stage 1 also shows the sitemap-first job-mode copy (no crawl).
let stageDrilldownReturnFocus = null;

function appendJobModeRows(host, heading, rows, hintText) {
    const title = document.createElement('h3');
    title.className = 'stage-drilldown-links-title';
    title.textContent = heading;
    const list = document.createElement('ul');
    list.className = 'stage-drilldown-links';
    rows.forEach(row => {
        const li = document.createElement('li');
        const status = document.createElement('span');
        status.className = 'stage-drilldown-status-token';
        status.textContent = row.status;
        const hint = document.createElement('p');
        hint.className = 'stage-drilldown-note';
        hint.textContent = hintText(row);
        li.append(status, hint);
        list.append(li);
    });
    host.append(title, list);
}

function renderStage1JobMode(spec) {
    const host = document.getElementById('stage-drilldown-job-mode');
    if (!host) return;
    host.replaceChildren();
    const copy = spec && spec.jobMode;
    if (!copy) {
        host.hidden = true;
        return;
    }
    host.hidden = false;
    const title = document.createElement('h3');
    title.className = 'stage-drilldown-links-title';
    title.id = 'stage1-job-mode';
    title.textContent = 'Stage 1 job mode';
    const intro = document.createElement('p');
    intro.className = 'stage-drilldown-note';
    intro.textContent = copy.intro;
    host.append(title, intro);
    appendJobModeRows(host, 'Mode status strings', copy.modes, row => row.when + ' Next: ' + row.nextAction);
    appendJobModeRows(
        host,
        'Reason status strings',
        copy.reasons,
        row => 'Use mode ' + row.mode + '. Next: ' + row.nextAction
    );
    const where = document.createElement('p');
    where.className = 'stage-drilldown-note';
    where.textContent = 'Runbook: ' + copy.runbook + '. CLI: python cli.py stage1 job-mode';
    host.append(where);
}

function stageDrilldownIsOpen() {
    const root = document.getElementById('stage-drilldown');
    return !!(root && !root.hidden);
}

function renderStageDrilldown(stage) {
    const spec = stageDrilldown(stage);
    const root = document.getElementById('stage-drilldown');
    if (!spec || !root) return false;
    const title = document.getElementById('stage-drilldown-title');
    if (title) title.textContent = `Stage ${spec.stage}: ${spec.title}`;
    const card = document.querySelector(`#tab-pipeline .stage-card[data-stage="${spec.stage}"]`);
    const status = document.getElementById('stage-drilldown-status');
    if (status) status.textContent = card && card.dataset.activity === 'active' ? 'Active' : 'Idle';
    const list = document.getElementById('stage-drilldown-metrics');
    if (list) {
        list.replaceChildren();
        spec.metrics.forEach(metric => {
            const src = document.getElementById(metric.id);
            const row = document.createElement('div');
            row.className = 'stage-metric';
            const label = document.createElement('span');
            label.className = 'stage-metric-label';
            label.textContent = metric.label;
            const value = document.createElement('span');
            value.className = 'stage-metric-value';
            value.dataset.metricId = metric.id;
            row.append(label, value);
            applyStageMetricElement(
                value,
                src ? src.textContent : '\u2014',
                !!(src && src.classList.contains('is-missing'))
            );
            list.append(row);
        });
    }
    const links = document.getElementById('stage-drilldown-links');
    if (links) {
        links.replaceChildren();
        spec.links.forEach(link => {
            const li = document.createElement('li');
            const a = document.createElement('a');
            a.href = link.href;
            a.className = 'stage-drilldown-link';
            a.dataset.placeholder = 'true';
            a.setAttribute('aria-disabled', 'true');
            a.textContent = `${link.label} (coming soon)`;
            li.append(a);
            links.append(li);
        });
    }
    const note = document.getElementById('stage-drilldown-note');
    if (note) {
        note.textContent = spec.jobMode
            ? 'Job and queue links are placeholders until those views exist. Degraded rustmapper discovery copy is under Stage 1 job mode. Press Escape to close.'
            : 'Job and queue links are placeholders until those views exist. Press Escape to close.';
    }
    renderStage1JobMode(spec);
    root.dataset.stage = String(spec.stage);
    document.querySelectorAll('#tab-pipeline .stage-card').forEach(el => {
        el.setAttribute('aria-expanded', el === card ? 'true' : 'false');
    });
    return true;
}

function syncStageDrilldownValues() {
    if (!stageDrilldownIsOpen()) return;
    const root = document.getElementById('stage-drilldown');
    const spec = stageDrilldown(root.dataset.stage);
    if (!spec) return;
    const card = document.querySelector(`#tab-pipeline .stage-card[data-stage="${spec.stage}"]`);
    const status = document.getElementById('stage-drilldown-status');
    if (status) {
        const next = card && card.dataset.activity === 'active' ? 'Active' : 'Idle';
        if (status.textContent !== next) status.textContent = next;
    }
    root.querySelectorAll('[data-metric-id]').forEach(el => {
        const src = document.getElementById(el.dataset.metricId);
        if (!src) return;
        applyStageMetricElement(el, src.textContent, src.classList.contains('is-missing'));
    });
}

function openStageDrilldown(stage, trigger) {
    if (!renderStageDrilldown(stage)) return;
    const root = document.getElementById('stage-drilldown');
    root.hidden = false;
    stageDrilldownReturnFocus = trigger || document.activeElement;
    const closeBtn = document.getElementById('stage-drilldown-close');
    if (closeBtn) closeBtn.focus();
    const live = document.getElementById('stage-drilldown-announce');
    const title = document.getElementById('stage-drilldown-title');
    if (live && title) live.textContent = `Opened ${title.textContent}`;
}

function closeStageDrilldown() {
    const root = document.getElementById('stage-drilldown');
    if (!root || root.hidden) return;
    root.hidden = true;
    document.querySelectorAll('#tab-pipeline .stage-card').forEach(el => {
        el.setAttribute('aria-expanded', 'false');
    });
    const live = document.getElementById('stage-drilldown-announce');
    if (live) live.textContent = 'Closed stage details';
    const back = stageDrilldownReturnFocus;
    stageDrilldownReturnFocus = null;
    if (back && typeof back.focus === 'function') back.focus();
}

function stageDrilldownFocusables() {
    const root = document.getElementById('stage-drilldown');
    if (!root) return [];
    return Array.from(root.querySelectorAll('.stage-drilldown-panel button, .stage-drilldown-panel a[href]'));
}

function setupStageDrilldown() {
    const root = document.getElementById('stage-drilldown');
    if (!root || typeof stageDrilldown !== 'function') return;
    document.querySelectorAll('#tab-pipeline .stage-card').forEach(card => {
        card.addEventListener('click', () => openStageDrilldown(card.dataset.stage, card));
        card.addEventListener('keydown', (event) => {
            if (stageDrilldownKey(event.key) !== 'activate') return;
            event.preventDefault();
            openStageDrilldown(card.dataset.stage, card);
        });
    });
    const closeBtn = document.getElementById('stage-drilldown-close');
    if (closeBtn) closeBtn.addEventListener('click', closeStageDrilldown);
    const backdrop = document.getElementById('stage-drilldown-backdrop');
    if (backdrop) backdrop.addEventListener('click', closeStageDrilldown);
    root.addEventListener('click', (event) => {
        const link = event.target.closest && event.target.closest('a[data-placeholder="true"]');
        if (link) event.preventDefault();
    });
    document.addEventListener('keydown', (event) => {
        if (!stageDrilldownIsOpen()) return;
        if (stageDrilldownKey(event.key) === 'close') {
            event.preventDefault();
            closeStageDrilldown();
            return;
        }
        if (event.key !== 'Tab') return;
        const items = stageDrilldownFocusables();
        if (!items.length) return;
        const first = items[0];
        const last = items[items.length - 1];
        const active = document.activeElement;
        if (event.shiftKey && (active === first || !root.contains(active))) {
            event.preventDefault();
            last.focus();
        } else if (!event.shiftKey && (active === last || !root.contains(active))) {
            event.preventDefault();
            first.focus();
        }
    });
}

function prefersReducedMotion() {
    return !!(window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches);
}

// #1022: draw one check on Start after a confirmed job start. Reduced motion
// shows that check with no stroke animation. This does not launch a crawl
// and never adds confetti.
function showJobStarted(root) {
    const scope = root && root.querySelector ? root : document;
    const mark = (scope.querySelector && scope.querySelector('.job-started-check'))
        || document.querySelector('#job-start .job-started-check');
    if (!mark) return null;
    const view = jobStartedPresentation(prefersReducedMotion());
    mark.hidden = false;
    mark.classList.remove('is-on', 'is-static');
    if (view.animate) {
        void mark.getBoundingClientRect();
        mark.classList.add('is-on');
    } else {
        mark.classList.add('is-static');
    }
    const live = document.getElementById('job-start-status');
    if (live) live.textContent = view.label;
    return view;
}

function setupJobStarted() {
    document.addEventListener('cc:job-started', (ev) => {
        showJobStarted(ev && ev.target);
    });
}

// #426: the browser cannot POST to the webhook (CORS), so the test goes through
// serve.py, which holds the webhook URL env var and sends it.
const ALERT_TEST_URL = '/api/alerts/test';

async function sendAlertTest() {
    const btn = document.getElementById('alert-test-send');
    const out = document.getElementById('alert-test-status');
    if (!btn || !out) return;
    btn.disabled = true;
    out.textContent = 'Sending test notification…';
    try {
        const resp = await fetch(ALERT_TEST_URL, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: '{}',
            cache: 'no-store',
        });
        const body = await resp.json().catch(() => ({}));
        out.textContent = resp.ok && body.ok
            ? 'Test notification delivered.'
            : `Test notification not sent: ${body.error || 'HTTP ' + resp.status}`;
    } catch (_) {
        out.textContent = 'Test notification not sent: the Control Center could not reach the server.';
    } finally {
        btn.disabled = false;
    }
}

function setupAlertTest() {
    const btn = document.getElementById('alert-test-send');
    if (btn) btn.addEventListener('click', sendAlertTest);
}

// #460: estimate the JS render budget from the operator's inputs. Nothing is
// saved or sent; the spider reads config.yml / env at its own startup.
function renderJsBudget() {
    const preset = document.getElementById('js-budget-preset');
    const pages = document.getElementById('js-budget-pages');
    const mb = document.getElementById('js-budget-mb');
    const result = document.getElementById('js-budget-result');
    const snippet = document.getElementById('js-budget-snippet');
    if (!preset || !pages || !mb || !result) return null;
    const view = jsRenderBudget(preset.value, pages.value, mb.value);
    result.textContent = view.message;
    result.classList.toggle('is-warning', view.over);
    if (snippet) snippet.textContent = view.snippet;
    return view;
}

function setupJsBudget() {
    const preset = document.getElementById('js-budget-preset');
    const pages = document.getElementById('js-budget-pages');
    if (!preset || !pages) return;
    preset.addEventListener('change', () => {
        pages.value = String(JS_PRESET_PAGES[preset.value] || JS_PRESET_PAGES.default);
        renderJsBudget();
    });
    pages.addEventListener('input', renderJsBudget);
    document.getElementById('js-budget-mb').addEventListener('input', renderJsBudget);
    renderJsBudget();
}

// #950: point-in-time accessibility audit. Off until toggled. axe-core is optional.
function a11yHelpLink(url) {
    if (typeof a11yHelpUrl === 'function') return a11yHelpUrl(url);
    const value = String(url || '');
    return /^https:\/\//i.test(value) && !/[\s"'<>]/.test(value) ? value : '';
}

function focusA11yTarget(selector) {
    if (!selector || selector === 'html' || selector === 'body') return;
    let node = null;
    try { node = document.querySelector(selector); } catch (_) { node = null; }
    if (!node) return;
    if (typeof node.scrollIntoView === 'function') {
        try { node.scrollIntoView({ block: 'nearest', inline: 'nearest' }); } catch (_) { /* ignore */ }
    }
    if (typeof node.focus === 'function') {
        try { node.focus({ preventScroll: true }); } catch (_) {
            try { node.focus(); } catch (__) { /* not focusable */ }
        }
    }
}

function renderA11yAudit(report) {
    const status = document.getElementById('a11y-audit-status');
    const list = document.getElementById('a11y-audit-list');
    if (status) {
        status.hidden = !report;
        status.textContent = report && typeof a11yStatusText === 'function' ? a11yStatusText(report) : '';
    }
    if (!list) return;
    list.replaceChildren();
    const issues = report && Array.isArray(report.issues) ? report.issues : [];
    if (!issues.length) {
        list.hidden = true;
        return;
    }
    list.hidden = false;
    for (const issue of issues) {
        const li = document.createElement('li');
        li.className = 'a11y-audit-item';
        const impact = document.createElement('span');
        impact.className = 'a11y-audit-impact';
        impact.textContent = `${issue.impact || 'minor'}:`;
        const jump = document.createElement('button');
        jump.type = 'button';
        jump.className = 'a11y-audit-jump';
        const where = issue.selector ? ` (${issue.selector})` : '';
        jump.textContent = `${issue.message || issue.id || 'Issue'}${where}`;
        jump.addEventListener('click', () => focusA11yTarget(issue.selector));
        li.append(impact, document.createTextNode(' '), jump);
        const help = a11yHelpLink(issue.helpUrl);
        if (help) {
            const link = document.createElement('a');
            link.href = help;
            link.target = '_blank';
            link.rel = 'noopener noreferrer';
            link.textContent = 'Help';
            li.append(document.createTextNode(' '), link);
        }
        list.append(li);
    }
}

async function setA11yAuditMode(on) {
    const token = ++a11yAuditToken;
    a11yAuditOn = !!on;
    const btn = document.getElementById('a11y-audit-toggle');
    const exportBtn = document.getElementById('a11y-audit-export');
    const status = document.getElementById('a11y-audit-status');
    if (btn) {
        btn.setAttribute('aria-pressed', a11yAuditOn ? 'true' : 'false');
        btn.setAttribute('aria-busy', a11yAuditOn ? 'true' : 'false');
    }
    if (!a11yAuditOn) {
        if (typeof clearA11yHighlights === 'function') clearA11yHighlights(document);
        a11yReport = null;
        if (exportBtn) exportBtn.disabled = true;
        renderA11yAudit(null);
        if (btn) btn.setAttribute('aria-busy', 'false');
        return;
    }
    if (typeof runA11yAudit !== 'function' || typeof highlightA11yIssues !== 'function') {
        a11yAuditOn = false;
        if (btn) {
            btn.setAttribute('aria-pressed', 'false');
            btn.setAttribute('aria-busy', 'false');
        }
        if (status) {
            status.hidden = false;
            status.textContent = 'Accessibility audit is unavailable.';
        }
        return;
    }
    if (status) {
        status.hidden = false;
        status.textContent = 'Scanning for accessibility issues…';
    }
    try {
        let axe = null;
        if (typeof loadOptionalAxe === 'function') axe = await loadOptionalAxe(document);
        if (token !== a11yAuditToken || !a11yAuditOn) return;
        const report = await runA11yAudit(document, { axe: axe || null, now: Date.now() });
        if (token !== a11yAuditToken || !a11yAuditOn) return;
        a11yReport = report;
        highlightA11yIssues(document, report.issues);
        if (exportBtn) exportBtn.disabled = false;
        renderA11yAudit(report);
    } catch (_) {
        if (token !== a11yAuditToken || !a11yAuditOn) return;
        a11yReport = null;
        if (exportBtn) exportBtn.disabled = true;
        if (status) {
            status.hidden = false;
            status.textContent = 'Accessibility audit failed.';
        }
    } finally {
        if (btn && token === a11yAuditToken) btn.setAttribute('aria-busy', 'false');
    }
}

function exportA11yReport() {
    if (!a11yReport || typeof a11yReportJson !== 'function') return;
    downloadBlob('a11y-audit.json', 'application/json', a11yReportJson(a11yReport));
}

function setupA11yAudit() {
    const btn = document.getElementById('a11y-audit-toggle');
    if (btn) btn.addEventListener('click', () => { setA11yAuditMode(!a11yAuditOn); });
    const exportBtn = document.getElementById('a11y-audit-export');
    if (exportBtn) {
        exportBtn.disabled = true;
        exportBtn.addEventListener('click', exportA11yReport);
    }
}

function applyEnvBadge() {
    const env = (window.__CC_FEATURES__ && window.__CC_FEATURES__.env) || window.__CC_ENV__ || 'local';
    const el = document.getElementById('env-badge');
    if (!el) return;
    el.textContent = env;
    el.className = 'env-badge env-' + String(env).toLowerCase().replace(/[^a-z]/g, '');
    if (/prod/i.test(env)) el.classList.add('env-prod');
}

function syncThemeToggle() {
    const btn = document.getElementById('theme-toggle');
    if (!btn) return;
    btn.setAttribute('aria-pressed', resolvedTheme() === 'dark' ? 'true' : 'false');
}

// #946: system scheme unless the operator has stored light or dark.
// features.dark === false forces light and hides the toggle.
function setupTheme() {
    const featureOn = !(window.__CC_FEATURES__ && window.__CC_FEATURES__.dark === false);
    const root = document.documentElement;
    const btn = document.getElementById('theme-toggle');
    if (!featureOn) {
        if (root) root.dataset.theme = 'light';
        if (btn) btn.hidden = true;
        applyChartTheme('light');
        return;
    }
    if (btn) btn.hidden = false;
    const stored = typeof parseStoredColorScheme === 'function'
        ? parseStoredColorScheme(storeGet(STORE_THEME_KEY))
        : null;
    if (root) {
        if (stored) root.dataset.theme = stored;
        else delete root.dataset.theme;
    }
    syncThemeToggle();
    applyChartTheme(resolvedTheme());
    if (themeToggleBound) return;
    themeToggleBound = true;
    if (btn) {
        btn.addEventListener('click', () => {
            const next = resolvedTheme() === 'dark' ? 'light' : 'dark';
            storeSet(STORE_THEME_KEY, next);
            if (document.documentElement) document.documentElement.dataset.theme = next;
            syncThemeToggle();
            applyChartTheme(next);
            const live = document.getElementById('refresh-status');
            if (live) live.textContent = next === 'dark' ? 'Dark mode on' : 'Light mode on';
        });
    }
    let mql = null;
    try { mql = window.matchMedia && window.matchMedia('(prefers-color-scheme: dark)'); } catch (_) { mql = null; }
    const onScheme = () => {
        if (parseStoredColorScheme(storeGet(STORE_THEME_KEY))) return;
        if (window.__CC_FEATURES__ && window.__CC_FEATURES__.dark === false) return;
        if (document.documentElement) delete document.documentElement.dataset.theme;
        syncThemeToggle();
        applyChartTheme(resolvedTheme());
    };
    if (mql && mql.addEventListener) mql.addEventListener('change', onScheme);
    else if (mql && mql.addListener) mql.addListener(onScheme);
}
// #999: seed URL is checked in the browser. Submit is disabled exactly while
// the job API flag is off; the form never POSTs a crawl.
function syncStartCrawlForm() {
    if (typeof startCrawlSubmitState !== 'function') return;
    const seedEl = document.getElementById('start-crawl-seed');
    const submit = document.getElementById('start-crawl-submit');
    const errorEl = document.getElementById('start-crawl-seed-error');
    const note = document.getElementById('start-crawl-api-note');
    if (!seedEl || !submit) return;
    const features = (typeof window !== 'undefined' && window.__CC_FEATURES__) || {};
    const state = startCrawlSubmitState(features, seedEl.value);
    submit.disabled = state.disabled;
    if (state.title) submit.setAttribute('title', state.title);
    else submit.removeAttribute('title');
    const showError = seedEl.getAttribute('data-touched') === '1' && !state.seed.ok;
    seedEl.setAttribute('aria-invalid', showError ? 'true' : 'false');
    if (errorEl) {
        errorEl.textContent = showError ? state.seed.message : '';
        errorEl.hidden = !showError;
    }
    if (note) {
        note.textContent = state.api
            ? 'Job API flag is on. This page still does not start a crawl.'
            : START_CRAWL_API_TITLE + '.';
    }
}

function setupStartCrawlForm() {
    const form = document.getElementById('start-crawl-form');
    if (!form || form.getAttribute('data-bound') === '1') return;
    form.setAttribute('data-bound', '1');
    const seedEl = document.getElementById('start-crawl-seed');
    if (seedEl) {
        seedEl.addEventListener('input', () => {
            seedEl.setAttribute('data-touched', '1');
            syncStartCrawlForm();
        });
    }
    form.addEventListener('submit', (event) => {
        event.preventDefault();
        if (seedEl) seedEl.setAttribute('data-touched', '1');
        syncStartCrawlForm();
        const status = document.getElementById('start-crawl-status');
        if (!status || typeof startCrawlSubmitState !== 'function') return;
        const features = window.__CC_FEATURES__ || {};
        const state = startCrawlSubmitState(features, seedEl ? seedEl.value : '');
        const submit = document.getElementById('start-crawl-submit');
        if (!state.api || (submit && submit.disabled)) {
            status.textContent = '';
            return;
        }
        if (!state.seed.ok) {
            status.textContent = state.seed.message;
            return;
        }
        status.textContent = 'Not sent. This form does not call the job API.';
    });
    syncStartCrawlForm();
}

function applyFeatureFlags() {
    const f = window.__CC_FEATURES__ || {};
    // Hide jobs tab unless flag on (#1047)
    document.querySelectorAll('[data-tab="jobs"], #tab-jobs').forEach(el => {
        el.hidden = !f.jobs;
        if (!f.jobs) el.style.display = 'none';
    });
    setupTheme();
    applyEnvBadge();
    syncStartCrawlForm();
}

function applyVersionWatermark() {
    // /version.js (serve.py) sets __CC_VERSION__ from CC_VERSION or git describe.
    const label = 'v' + (window.__CC_VERSION__ || 'dev');
    ['cc-version', 'cc-footer-version'].forEach(id => {
        const el = document.getElementById(id);
        if (el) el.textContent = label;
    });
}

/** System Health card: Grafana home from CC_GRAFANA_URL (#1040). */
function applyGrafanaLink() {
    const link = document.getElementById('grafana-analytics-link');
    if (!link) return;
    const home = grafanaHomeUrl(window.__CC_GRAFANA_URL__, link.getAttribute('href') || undefined);
    link.href = home;
    const shown = document.getElementById('grafana-analytics-base');
    if (shown) shown.textContent = home;
    // #412: the job progress strip links to the same Grafana home.
    const jobLink = document.getElementById('job-progress-grafana');
    if (jobLink) jobLink.href = home;
}

/** #404: first-run checklist. Built with textContent only; service details are untrusted text. */
function renderFirstRunChecks(checks) {
    const list = document.getElementById('first-run-checks');
    if (!list) return;
    list.replaceChildren(...checks.map(check => {
        const item = document.createElement('li');
        item.className = check.ok ? 'first-run-check ok' : 'first-run-check down';
        const name = document.createElement('strong');
        name.textContent = check.name;
        const state = document.createElement('span');
        state.textContent = check.ok ? ' healthy' : ' not reachable';
        const detail = document.createElement('small');
        detail.textContent = ` (${check.detail || 'no detail'})`;
        item.append(name, state, detail);
        return item;
    }));
}

function setFirstRunStatus(text) {
    const status = document.getElementById('first-run-status');
    if (status) status.textContent = text;
}

async function refreshFirstRunChecks() {
    try {
        const res = await fetch('/api/first-run', { cache: 'no-store' });
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        const state = await res.json();
        renderFirstRunChecks(state.checks || []);
        return state;
    } catch (err) {
        setFirstRunStatus(`Could not check services: ${err.message}`);
        return null;
    }
}

async function postFirstRun(path) {
    const res = await fetch(path, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: '{}',
    });
    return { status: res.status, body: await res.json().catch(() => ({})) };
}

/** #404: wizard shows once; completion is recorded server-side under data/config/. */
async function setupFirstRunWizard() {
    const wizard = document.getElementById('first-run-wizard');
    if (!wizard) return;
    const state = await refreshFirstRunChecks();
    if (!state || state.completed) return;
    wizard.hidden = false;
    const grafana = document.getElementById('first-run-grafana');
    if (grafana) grafana.href = grafanaHomeUrl(window.__CC_GRAFANA_URL__);

    document.getElementById('first-run-recheck').addEventListener('click', () => {
        setFirstRunStatus('Checking services...');
        refreshFirstRunChecks().then(() => setFirstRunStatus(''));
    });
    document.getElementById('first-run-load-seeds').addEventListener('click', async () => {
        setFirstRunStatus('Loading sample seeds...');
        try {
            const { body } = await postFirstRun('/api/first-run/sample-seeds');
            setFirstRunStatus(body.failed && body.failed.length
                ? `Loaded ${body.added || 0} sample seeds; ${body.failed.length} failed.`
                : `Loaded ${body.added || 0} sample seeds.`);
        } catch (err) {
            setFirstRunStatus(`Sample seed load failed: ${err.message}`);
        }
    });
    document.getElementById('first-run-finish').addEventListener('click', async () => {
        try {
            const { status } = await postFirstRun('/api/first-run/complete');
            if (status !== 200) throw new Error(`HTTP ${status}`);
            wizard.hidden = true;
            const line = formatActivity('success', 'First-run setup complete');
            addActivityLogItem(line.type, line.message);
        } catch (err) {
            setFirstRunStatus(`Could not save setup state: ${err.message}`);
        }
    });
}

// #998: job detail drawer stub. Placeholders only — no jobs API, no crawl control.
function setupJobDetailDrawer() {
    const dialog = document.getElementById('job-detail-drawer');
    const openBtn = document.getElementById('open-job-detail');
    const closeBtn = document.getElementById('job-detail-close');
    if (!dialog || !openBtn || typeof dialog.showModal !== 'function') return;
    let opener = null;

    function closeDrawer() {
        if (!dialog.open) return;
        dialog.close();
    }

    function openDrawer() {
        if (dialog.open) return;
        if (typeof closeStageDrilldown === 'function' && stageDrilldownIsOpen()) closeStageDrilldown();
        opener = openBtn;
        try {
            dialog.showModal();
        } catch (_) {
            opener = null;
            return;
        }
        openBtn.setAttribute('aria-expanded', 'true');
        const initial = dialog.querySelector('[data-drawer-initial]') || closeBtn;
        if (initial && typeof initial.focus === 'function') initial.focus();
    }

    openBtn.addEventListener('click', openDrawer);
    if (closeBtn) closeBtn.addEventListener('click', closeDrawer);
    dialog.addEventListener('click', (event) => {
        if (event.target === dialog) closeDrawer();
    });
    dialog.addEventListener('keydown', (event) => {
        if (event.key !== 'Escape' && event.key !== 'Esc') return;
        event.preventDefault();
        closeDrawer();
    });
    dialog.addEventListener('close', () => {
        openBtn.setAttribute('aria-expanded', 'false');
        const back = opener && typeof opener.focus === 'function' ? opener : openBtn;
        opener = null;
        // After the UA restores its own focus, put it back on the opener.
        setTimeout(() => {
            if (back && typeof back.focus === 'function') back.focus();
        }, 0);
    });
    openBtn.setAttribute('aria-expanded', 'false');
}

// #1000: transport controls are a stub. There is no job-control API, so Stop,
// Pause, and Resume stay disabled and this function never sends a request.
// Stop opens its confirm dialog only after that control is enabled.
function setupJobControls() {
    const reasonEl = document.getElementById('job-controls-reason');
    const reason = reasonEl ? reasonEl.textContent : '';
    ['job-control-stop', 'job-control-pause', 'job-control-resume', 'job-stop-confirm-btn'].forEach((id) => {
        const el = document.getElementById(id);
        if (!el) return;
        el.disabled = true;
        if (reason) el.title = reason;
    });
    const stop = document.getElementById('job-control-stop');
    const dialog = document.getElementById('job-stop-confirm');
    const cancel = document.getElementById('job-stop-cancel');
    const confirmBtn = document.getElementById('job-stop-confirm-btn');
    if (stop && dialog) {
        stop.addEventListener('click', () => {
            if (stop.disabled) return;
            if (typeof dialog.showModal === 'function') dialog.showModal();
        });
    }
    if (cancel && dialog) {
        cancel.addEventListener('click', () => {
            if (typeof dialog.close === 'function') dialog.close();
        });
    }
    if (confirmBtn) {
        confirmBtn.addEventListener('click', (event) => {
            event.preventDefault();
        });
    }
}

// #974: hidden tabs have a 0-size canvas until shown, and print media is
// applied too late for Chart.js to measure. Expand on screen, resize, restore.
function resizeChartsNow() {
    Object.values(charts || {}).forEach(ch => { try { ch.resize(); } catch (_) {} });
}

function setupPrintLayout() {
    if (typeof window === 'undefined' || typeof window.addEventListener !== 'function') return;
    const root = document.documentElement;
    if (!root || !root.classList) return;
    const onBefore = () => {
        root.classList.add('cc-print');
        resizeChartsNow();
        // A second pass after layout, in case print media applies on the next frame.
        if (typeof requestAnimationFrame === 'function') requestAnimationFrame(resizeChartsNow);
    };
    const onAfter = () => {
        root.classList.remove('cc-print');
        resizeChartsNow();
    };
    window.addEventListener('beforeprint', onBefore);
    window.addEventListener('afterprint', onAfter);
    if (typeof window.matchMedia !== 'function') return;
    const mql = window.matchMedia('print');
    const onChange = (e) => { if (e.matches) onBefore(); else onAfter(); };
    if (mql.addEventListener) mql.addEventListener('change', onChange);
    else if (mql.addListener) mql.addListener(onChange);
}

function initialize() {
    console.log('Initializing Pipeline Control Center...');

    applyFeatureFlags();
    setupAccentControl();
    setupStartCrawlForm();
    applyVersionWatermark();
    setupJobControls();
    setupDensityControl();
    // #1038: Settings panel. A missing helper must not block the metrics poll.
    if (typeof renderMetricNameMap === 'function') {
        renderMetricNameMap(document.getElementById('metric-name-map-body'), document);
    }
    renderHealthHistory();
    applyGrafanaLink();
    setupFirstRunWizard();
    renderConnectionPopover();
    if (typeof mountProfilePicker === 'function') mountProfilePicker(document); // #1001
    setupTabs();
    setupActivitySearch();
    setupStageDrilldown();
    setupJobDetailDrawer();
    setupShortcuts();
    const initialTab = pickInitialTab(tabFromLocation(), storeGet(STORE_TAB_KEY), visibleTabNames());
    if (initialTab) activateTab(initialTab, false);
    setupOnboarding();
    markLoading();
    initializeCharts();
    ensureChartPlaceholders();
    setupPrintLayout();
    setupComparisonToggle();
    setupA11yAudit();
    renderQueueDepthViz({});
    refreshScheduler = createRefreshScheduler({ interval: REFRESH_INTERVAL, fetch: fetchAndAnnounce });
    setupConnectivityBanner();
    setupIntervalControl();
    setupLocaleSwitcher();
    setupVisibilityPause();
    setupDangerSound();
    setupLeaveGuard();
    startCountdown();

    const pauseBtn = document.getElementById('pause-refresh');
    if (pauseBtn) {
        pauseBtn.addEventListener('click', () => {
            refreshPaused = !refreshPaused;
            pauseBtn.setAttribute('aria-pressed', refreshPaused ? 'true' : 'false');
            pauseBtn.textContent = refreshPaused ? 'Resume' : 'Pause';
            pauseBtn.setAttribute('aria-label', refreshPaused ? 'Resume auto-refresh' : 'Pause auto-refresh');
            refreshScheduler.setPaused(refreshPaused);
            renderCountdown();
            const live = document.getElementById('refresh-status');
            if (live) live.textContent = refreshPaused ? 'Auto-refresh paused' : 'Auto-refresh resumed';
        });
    }
    const manualBtn = document.getElementById('manual-refresh');
    if (manualBtn) manualBtn.addEventListener('click', requestRefresh);
    const copyMetricsBtn = document.getElementById('copy-metrics-json');
    if (copyMetricsBtn) copyMetricsBtn.addEventListener('click', () => { copyMetricsSnapshotToClipboard(); });
    const retryBtn = document.getElementById('retry-fetch');
    if (retryBtn) retryBtn.addEventListener('click', requestRefresh);
    setupCopyDiagnose();
    setupJobStarted();
    setupAlertTest();
    setupJsBudget();
    const retryOfflineBtn = document.getElementById('retry-offline');
    if (retryOfflineBtn) retryOfflineBtn.addEventListener('click', requestRefresh);

    restorePersistedActivityLog(); // #1029: before the fresh init line, so it stays newest
    const line = formatActivity('success', 'Pipeline Control Center initialized');
    addActivityLogItem(line.type, line.message);

    refreshScheduler.start();
    startMetricsStream();

    const chartHeightMql = window.matchMedia('(max-width: 640px)');
    const onChartBreak = () => {
        requestAnimationFrame(() => {
            Object.values(charts || {}).forEach(ch => { try { ch.resize(); } catch (_) {} });
        });
    };
    if (chartHeightMql.addEventListener) chartHeightMql.addEventListener('change', onChartBreak);
    else if (chartHeightMql.addListener) chartHeightMql.addListener(onChartBreak);

    // #910: a rejected ?metrics= override is a config error, not a silent fallback.
    const metricsProblem = metricsUrlProblem(typeof location !== 'undefined' ? location : null);
    if (metricsProblem) {
        console.error(`[config] ${metricsProblem}`);
        const line = formatActivity('danger', '{detail}', { detail: metricsProblem });
        addActivityLogItem(line.type, line.message);
    }

    registerOptionalShellCache();
    window.addEventListener('online', renderStale);
    window.addEventListener('offline', renderStale);
    renderStale();

    console.log('Dashboard ready!');
}

if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', initialize);
} else {
    initialize();
}
