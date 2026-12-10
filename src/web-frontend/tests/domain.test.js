import { test } from 'node:test';
import assert from 'node:assert/strict';
import { seriesFrom, segments, formatValue, formatNumber, shiftDate, explanationLabel,
  clarificationReply, requestTimeoutMs } from '../web/static/domain.js';

test('daily totals take priority; zero, missing and unusable remain distinct', () => {
  const [series] = seriesFrom({ metric_class: 'cumulative', unit: 'count', providers: [{ provider: 'healthkit', days: [
    { date: '2026-11-01', daily_total: '0.000000', interval_total_sum: '99', daily_total_count: 1 },
    { date: '2026-11-02' },
    { date: '2026-11-03', unsupported_count: 1 },
    { date: '2026-11-04', interval_total_sum: '4200', interval_total_count: 3 },
  ] }] });
  assert.deepEqual(series.points.map(p => p.quality), ['value','none','unusable','value']);
  assert.equal(series.points[0].value, 0);
  assert.equal(segments(series.points).length, 2);
  assert.equal(formatValue(series.points[0].raw, 'count'), '0 steps');
});
test('point data falls back to daily summary and channels remain separate', () => {
  const result = seriesFrom({ metric_class: 'point', providers: [
    { provider: 'healthkit', days: [{ date: '2026-11-01', sample_mean: '54', daily_summary: '60' }] },
    { provider: 'google_health', days: [{ date: '2026-11-01', daily_summary: '55' }] },
  ] });
  assert.deepEqual(result.map(s => s.points[0].value), [54,55]);
  assert.equal(formatValue('26100', 's'), '7 h 15 min');
  assert.equal(formatValue(null, 'bpm'), 'No data');
});
test('date arithmetic stays calendar-based across a daylight saving change', () => {
  assert.equal(shiftDate('2026-11-03', -6), '2026-10-28');
  assert.equal(shiftDate('2026-03-10', -6), '2026-03-04');
});
test('generated, fallback and unknown results never claim verified prose', () => {
  assert.match(explanationLabel({ status: 'answered', explanation_status: 'verified' }), /^Explanation checked/);
  assert.match(explanationLabel({ status: 'answered', explanation_status: 'model_generated' }), /^AI answer/);
  assert.match(explanationLabel({ status: 'answered', explanation_status: 'verified', narrative_status: 'fallback' }), /data summary/);
  assert.match(explanationLabel({ status: 'future_status', explanation_status: 'verified' }), /not verified/);
  assert.equal(explanationLabel({ status: 'model_error', explanation_status: 'not_applicable' }), 'No explanation step');
});
test('clarification sends only explicit selections and preserves server reply text', () => {
  const form = { fields: [{ id: 'metrics', options: [{ id: 'steps', label: 'Steps', reply_text: 'steps' }, { id: 'sleep', label: 'Sleep', reply_text: 'sleep duration' }] }] };
  assert.equal(clarificationReply(form, {}, ''), '');
  assert.equal(clarificationReply(form, { metrics: new Set(['sleep']) }, 'last week'), 'sleep duration; Additional details or correction: last week');
});

test('request deadline follows deployment configuration with a bounded legacy default', () => {
  assert.equal(requestTimeoutMs({ request_timeout_ms: 1265000 }), 1265000);
  assert.equal(requestTimeoutMs({ request_timeout_ms: 155000 }), 155000);
  for (const value of [undefined, null, 0, -1, 100, 1805001, Infinity, '1265000'])
    assert.equal(requestTimeoutMs({ request_timeout_ms: value }), 155000);
});

test('evidence displays source names for both readings and attribution', async () => {
  const { displaySourceNames } = await import('../web/static/domain.js');
  assert.equal(displaySourceNames('healthkit: 9,032. google_health: 12,021. HealthKit is farther.'),
    'Apple Health: 9,032. Google Health: 12,021. Apple Health is farther.');
});
test('displayed values carry at most two decimals and keep integers whole', () => {
  assert.equal(formatNumber('61.333333'), '61.33');
  assert.equal(formatNumber(7.083333333333333), '7.08');
  assert.equal(formatNumber('938.000000'), '938');
  assert.equal(formatNumber('12.5'), '12.5');
  assert.equal(formatNumber(0.005), '0.01');
  assert.equal(formatNumber(null), 'No data');
  assert.equal(formatValue('61.333333', 'bpm'), '61.33 bpm');
  assert.equal(formatValue('8412.000000', 'count'), '8412 steps');
  assert.equal(formatValue('26100', 's'), '7 h 15 min');
});
