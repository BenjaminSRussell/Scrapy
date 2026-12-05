// Run: node --test Scraping_project/dashboard/tests/
// #656 (opt-in): the live stream is off unless ?sse=1 or window.CC_SSE === true.
const test = require('node:test');
const assert = require('node:assert');
const fs = require('node:fs');
const path = require('node:path');
const { metricsStreamOptIn } = require('../format-utils.js');

test('metricsStreamOptIn is off by default and on for ?sse=1 or CC_SSE', () => {
    assert.strictEqual(metricsStreamOptIn('', undefined), false);
    assert.strictEqual(metricsStreamOptIn('?tab=system', undefined), false);
    assert.strictEqual(metricsStreamOptIn('?sse=0', undefined), false);
    assert.strictEqual(metricsStreamOptIn('?sse=1', undefined), true);
    assert.strictEqual(metricsStreamOptIn('?x=2&sse=1', undefined), true);
    assert.strictEqual(metricsStreamOptIn('', true), true);
    assert.strictEqual(metricsStreamOptIn(null, false), false);
});

test('app.js polls unless the stream is live, and starts the stream opt-in only', () => {
    const app = fs.readFileSync(path.join(__dirname, '..', 'app.js'), 'utf8');
    assert.match(app, /sseLive \? Promise\.resolve\(\) : fetchMetrics\(\)/);
    assert.match(app, /if \(!metricsStreamOptIn\(search, flag\)\) return;/);
    assert.match(app, /new EventSource\('\/api\/metrics\/stream'\)/);
    assert.match(app, /startMetricsStream\(\);/);
});
