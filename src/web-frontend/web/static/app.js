import { METRICS, providerLabel, shiftDate, seriesFrom, segments, formatValue,
  explanationLabel, clarificationReply } from './domain.js';

const $ = id => document.getElementById(id);
const state = { token: '', user: null, config: null, range: 7, epoch: 0, chartEpoch: 0,
  pending: null, controller: null, retryAt: 0 };
function el(tag, text, cls) {
  const node = document.createElement(tag);
  if (text != null) node.textContent = text;
  if (cls) node.className = cls;
  return node;
}
function notice(id, message) { $(id).textContent = message; $(id).hidden = !message; }
function route() {
  let page = location.hash.slice(1) || 'overview';
  if (!['overview', 'ask', 'account'].includes(page)) page = 'overview';
  if (!state.user) page = 'account';
  for (const name of ['overview', 'ask', 'account']) $(`${name}-page`).hidden = name !== page;
  for (const link of document.querySelectorAll('[data-page]')) {
    if (link.dataset.page === page) link.setAttribute('aria-current', 'page');
    else link.removeAttribute('aria-current');
  }
}
function setBusy(busy) {
  $('send').disabled = busy || Date.now() < state.retryAt;
  $('stop').hidden = !busy;
  $('ask-progress').textContent = busy ? 'Working with your records…' : '';
}
function endRequest(message = '') {
  state.epoch++; state.controller?.abort(); state.controller = null; state.pending = null;
  for (const control of document.querySelectorAll('.clarification button,.clarification input')) control.disabled = true;
  for (const waiting of document.querySelectorAll('[data-waiting]')) {
    waiting.textContent = 'Stopped waiting. The server may still finish.'; delete waiting.dataset.waiting;
  }
  setBusy(false); notice('ask-notice', message);
}
function clearIdentity() {
  endRequest(); state.chartEpoch++; state.token = ''; state.user = null; state.retryAt = 0;
  $('identity').textContent = 'Not connected'; $('turns').replaceChildren(); $('charts').replaceChildren();
  $('question').value = ''; $('disconnect').hidden = true; $('refresh').disabled = false;
  $('overview-progress').textContent = ''; setBusy(false); route();
}
async function api(path, { body, signal, token = state.token } = {}) {
  const started = performance.now();
  const response = await fetch(`/api${path}`, { method: body ? 'POST' : 'GET', signal,
    headers: { Authorization: `Bearer ${token}`, 'Content-Type': 'application/json' },
    ...(body ? { body: JSON.stringify(body) } : {}) });
  const data = await response.json();
  if (path === '/v1/assistant/ask') data.client_timing = {
    duration_ms: performance.now() - started,
    server_timing: response.headers.get('Server-Timing'),
    request_id: response.headers.get('X-Request-ID'),
  };
  if (!response.ok) {
    const messages = { 401: 'Your token was rejected. Reconnect with a valid demo token.',
      409: 'This clarification expired or was already used. Start a new question.',
      422: 'Check the question, dates and time zone, then try again.',
      429: 'Too many questions. Wait before trying again.',
      502: 'The API is temporarily unavailable.', 503: 'The service is not ready.',
      504: 'The request timed out. The server may have processed it; start a new question.' };
    const error = new Error(messages[response.status] || (typeof data.detail === 'string' ? data.detail : 'The request failed.'));
    error.status = response.status;
    error.timing = data.client_timing;
    const retry = response.headers.get('Retry-After');
    error.retry = Math.max(1, Number(retry) || Math.ceil((Date.parse(retry) - Date.now()) / 1000) || 60);
    throw error;
  }
  return data;
}
async function connect(event, local = false) {
  event.preventDefault(); let token = $('token').value.trim(); if (!local && !token) return;
  clearIdentity(); const epoch = state.epoch;
  $('connect').disabled = true; $('connect-message').textContent = 'Verifying the demo account…';
  $('connect-local').disabled = true;
  try {
    if (local) {
      const session = await fetch('/demo-session', { method: 'POST', headers: { 'X-HealthOps-Demo': 'connect' } });
      if (!session.ok) throw new Error('Demo connection failed. Please try again shortly.');
      token = (await session.json()).token;
    }
    const user = await api('/v1/me', { token });
    const configResponse = await fetch('/demo-config');
    if (!configResponse.ok) throw new Error('Demo initialization has not completed. Run make web-demo.');
    const config = await configResponse.json();
    if (epoch !== state.epoch) return;
    if (user.data_mode !== 'synthetic') throw new Error('A synthetic demo environment is required.');
    state.token = token; state.user = user; state.config = config; $('token').value = '';
    notice('global-notice', '');
    $('identity').textContent = `${user.display_name} · ${config.timezone}`;
    $('connect-message').textContent = `Connected as ${user.display_name}.`;
    $('disconnect').hidden = false; $('end-date').value = config.end_date;
    suggestions(); location.hash = '#overview'; route(); await loadOverview();
  } catch (error) { $('connect-message').textContent = error.message; }
  finally { $('connect').disabled = false; $('connect-local').disabled = false; }
}
function suggestions() {
  const end = state.config.end_date, start = shiftDate(end, -6);
  $('suggestions').replaceChildren();
  for (const question of [`How did my resting heart rate change from ${start} to ${end}?`,
    `Show my steps from ${start} to ${end}.`, 'How have I been doing recently?']) {
    const button = el('button', question); button.type = 'button';
    button.addEventListener('click', () => { $('question').value = question; $('question').focus(); });
    $('suggestions').append(button);
  }
}
function svg(tag, attrs = {}, text) {
  const n = document.createElementNS('http://www.w3.org/2000/svg', tag);
  for (const [k, v] of Object.entries(attrs)) n.setAttribute(k, v);
  if (text != null) n.textContent = text;
  return n;
}
function chart(channels, label) {
  const node = svg('svg', { viewBox: '0 0 600 190', class: 'plot', role: 'img', 'aria-label': `${label}. Gaps indicate missing or unusable values.` });
  const dates = [...new Set(channels.flatMap(s => s.points.map(p => p.date)))].sort();
  const values = channels.flatMap(s => s.points.filter(p => p.quality === 'value').map(p => p.value));
  if (!values.length) return el('p', 'No reliable values in this range.', 'empty');
  let low = Math.min(...values), high = Math.max(...values);
  const margin = (high - low) * .15 || Math.max(high * .1, 1); low = Math.max(0, low - margin); high += margin;
  const x = day => 55 + dates.indexOf(day) / Math.max(1, dates.length - 1) * 525;
  const y = v => 145 - (v - low) / (high - low) * 120;
  for (let i = 0; i < 3; i++) {
    const v = low + (high - low) * i / 2, yy = y(v);
    node.append(svg('line', { x1: 55, x2: 580, y1: yy, y2: yy, class: 'grid' }));
    node.append(svg('text', { x: 0, y: yy + 4 }, channels[0]?.unit === 's' ? `${(v / 3600).toFixed(1)} h` : Math.round(v).toLocaleString('en-US')));
  }
  dates.forEach((day, i) => {
    if (i % Math.max(1, Math.floor(dates.length / 5)) === 0 || i === dates.length - 1)
      node.append(svg('text', { x: x(day), y: 178, 'text-anchor': 'middle' }, day.slice(5)));
  });
  for (const channel of channels) {
    for (const run of segments(channel.points)) node.append(svg('polyline', {
      points: run.map(p => `${x(p.date)},${y(p.value)}`).join(' '), class: `series ${channel.provider}`,
    }));
    for (const p of channel.points.filter(p => p.quality === 'value')) {
      const dot = svg('circle', { cx: x(p.date), cy: y(p.value), r: 3.5, class: `point ${channel.provider}` });
      dot.append(svg('title', {}, `${p.date}: ${formatValue(p.raw, channel.unit)} · ${providerLabel(channel.provider)}`)); node.append(dot);
    }
  }
  return node;
}
function table(headers, rows) {
  const wrap = el('div', null, 'table-wrap'), t = el('table'), head = el('thead'), tr = el('tr');
  headers.forEach(v => tr.append(el('th', v))); head.append(tr); t.append(head);
  const body = el('tbody');
  rows.forEach(row => { const r = el('tr'); row.forEach(v => r.append(el('td', v ?? 'No data'))); body.append(r); });
  t.append(body); wrap.append(t); return wrap;
}
function metricCard(metric, response) {
  const card = el('article', null, 'metric-card'); card.append(el('h2', metric.label));
  const channels = seriesFrom(response);
  card.append(el('span', 'Daily values · sources shown separately', 'metric-unit'));
  if (!channels.length) { card.append(el('p', 'No records in this date range.', 'empty')); return card; }
  for (const channel of channels) {
    const line = el('div', null, 'channel-value'), name = el('span', null, 'provider-label');
    name.append(el('span', null, `swatch ${channel.provider}`), el('span', providerLabel(channel.provider)));
    const latest = channel.points.filter(p => p.quality === 'value').at(-1);
    line.append(name, el('strong', formatValue(latest?.raw, channel.unit))); card.append(line);
    if (latest) card.append(el('p', `Latest value: ${latest.date}`, 'coverage'));
  }
  card.append(chart(channels, metric.label));
  for (const channel of channels) {
    const count = q => channel.points.filter(p => p.quality === q).length;
    card.append(el('p', `${providerLabel(channel.provider)}: ${count('value')} days with values · ${count('none')} without records · ${count('unusable')} without a reliable value`, 'coverage'));
  }
  for (const warning of response.warnings || []) card.append(el('p', warning.replaceAll('_', ' '), 'warning'));
  const details = el('details'); details.append(el('summary', 'View daily values'));
  for (const channel of channels) details.append(el('h3', providerLabel(channel.provider)), table(['Date', 'Value'], channel.points.map(p => [p.date, p.quality === 'unusable' ? 'No reliable value' : formatValue(p.raw, channel.unit)])));
  card.append(details); return card;
}
async function loadOverview() {
  if (!state.user || !$('end-date').value) return;
  const epoch = ++state.chartEpoch;
  const end = $('end-date').value, start = shiftDate(end, 1 - state.range), timezone = state.config.timezone;
  $('refresh').disabled = true; $('overview-progress').textContent = 'Loading daily values…';
  $('date-context').textContent = `${start} to ${end} · ${timezone} · Demo history ends ${state.config.end_date}`;
  const results = await Promise.allSettled(METRICS.map(m => api(`/v1/tools/daily-summary?${new URLSearchParams({ metric: m.id, start_date: start, end_date: end, timezone })}`)));
  if (epoch !== state.chartEpoch || !state.user) return;
  const unauthorized = results.find(r => r.status === 'rejected' && r.reason.status === 401);
  if (unauthorized) { clearIdentity(); notice('global-notice', unauthorized.reason.message); return; }
  $('charts').replaceChildren(...results.map((r, i) => {
    if (r.status === 'fulfilled') return metricCard(METRICS[i], r.value);
    const card = el('article', null, 'metric-card'); card.append(el('h2', METRICS[i].label), el('p', r.reason.message, 'error')); return card;
  }));
  $('refresh').disabled = false; $('overview-progress').textContent = '';
}
function renderCard(card) {
  const node = el('article', null, 'evidence-card'); node.dataset.kind = card.kind;
  node.append(el('h3', card.title || 'Evidence'), el('p', [card.start_date, card.end_date, card.timezone, providerLabel(card.provider)].filter(Boolean).join(' · '), 'muted'));
  if (card.kind === 'daily_table') {
    const rows = card.rows || [];
    const mixed = new Set(rows.filter(r => r.quality !== 'none').map(r => r.kind)).size > 1;
    const kinds = { sample_mean: 'Mean of recorded samples', daily_summary: 'Vendor daily summary',
      daily_total: 'Vendor daily total', interval_total_sum: 'Sum of recorded intervals', none: 'No value' };
    node.append(table(mixed ? ['Date', 'Recorded value', 'Statistic'] : ['Date', 'Recorded value'],
      rows.map(r => mixed ? [r.date, r.display, kinds[r.kind] || 'Unknown'] : [r.date, r.display])));
  }
  else if (card.kind === 'comparison') {
    node.append(table(['Period', 'Dates', 'Value', 'Coverage'], ['baseline', 'current'].map(k => {
      const side = card[k] || {};
      return [k === 'baseline' ? 'Baseline' : 'Current',
        [side.start_date, side.end_date].filter(Boolean).join(' to ') || 'Unavailable',
        side.display ?? side.value,
        side.days_with_data != null && side.days_in_window != null
          ? `${side.days_with_data} / ${side.days_in_window} days` : 'Unavailable'];
    })));
    node.append(el('p', card.difference != null ? `Difference: ${card.difference} ${card.unit || ''}${card.direction ? ` (${card.direction})` : ''}` : 'Difference unavailable: one period has no value.'));
  } else if (card.kind === 'availability') node.append(table(['Source', 'Metric', 'Days with records'], (card.series || []).map(s => [providerLabel(s.provider), s.metric?.replaceAll('_', ' '), s.local_days_with_records])));
  else if (card.kind === 'reference') {
    node.append(el('p', card.text), el('p', [card.publisher, card.section, card.license].filter(Boolean).join(' · '), 'muted'));
    try { const url = new URL(card.source_url); if (['http:', 'https:'].includes(url.protocol)) {
      const link = el('a', 'Open source'); link.href = url.href; link.target = '_blank'; link.rel = 'noopener noreferrer'; node.append(link);
    } } catch { /* An invalid source URL is shown as non-link text only. */ }
    node.append(el('p', 'Reference material, not an assessment of your values.', 'muted'));
  } else if (card.kind === 'reconciliation') node.append(el('p', card.text || 'No estimate is available.'));
  else node.append(el('p', 'This card type is not supported by this version.', 'warning'));
  if (card.statistic) node.append(el('p', card.statistic.replaceAll('_', ' '), 'muted'));
  for (const warning of card.warning_text || []) node.append(el('p', warning, 'warning'));
  return node;
}
function clarification(response) {
  const form = response.clarification;
  if (!form || form.version !== 1) return el('p', 'Type the missing details in the question box.', 'notice');
  const block = el('section', null, 'clarification'), selected = {};
  block.append(el('h3', 'Let’s make it specific'));
  const custom = el('input'); custom.placeholder = 'Your dates, metric, or correction'; custom.setAttribute('aria-label', 'Additional clarification');
  const confirm = el('button', 'Confirm scope', 'primary'); confirm.type = 'button'; confirm.disabled = true;
  const update = () => { confirm.disabled = !clarificationReply(form, selected, custom.value).trim(); };
  for (const field of form.fields) {
    const fieldset = el('fieldset'); fieldset.append(el('legend', field.label)); const options = el('div', null, 'choices');
    for (const option of field.options || []) {
      const button = el('button', option.label); button.type = 'button'; button.setAttribute('aria-pressed', 'false');
      button.addEventListener('click', () => {
        const values = selected[field.id] || new Set();
        if (values.has(option.id)) values.delete(option.id);
        else { if (field.selection !== 'multiple') values.clear(); values.add(option.id); }
        selected[field.id] = values;
        for (const b of options.children) b.setAttribute('aria-pressed', String(values.has(b.dataset.id)));
        update();
      });
      button.dataset.id = option.id; options.append(button);
    }
    fieldset.append(options); block.append(fieldset);
  }
  custom.addEventListener('input', update); block.append(custom);
  confirm.addEventListener('click', () => { $('question').value = clarificationReply(form, selected, custom.value); ask(); });
  const cancel = el('button', 'Cancel'); cancel.type = 'button'; cancel.addEventListener('click', () => { endRequest('Clarification cancelled. Start a new question.'); $('question').value = ''; });
  const actions = el('div', null, 'actions'); actions.append(confirm, cancel); block.append(actions); return block;
}
function renderTiming(response, target) {
  if (!response.timing && !response.client_timing) return;
  const details = el('details', null, 'request-timing');
  details.append(el('summary', 'Request timing'));
  const seconds = ms => `${(ms / 1000).toFixed(3)} s`;
  if (response.client_timing) details.append(el('p', `Client request + decode: ${seconds(response.client_timing.duration_ms)}`));
  if (response.client_timing?.dom_ms != null) details.append(el('p', `Answer DOM update: ${seconds(response.client_timing.dom_ms)}`));
  if (response.timing) {
    details.append(el('p', `API processing: ${seconds(response.timing.total_ms)}`));
    details.append(el('p', `Request ID: ${response.timing.request_id}`, 'muted'));
    details.append(table(['Stage', 'Duration', 'Outcome'], response.timing.spans.map(s => [
      s.stage.replaceAll('_', ' '), seconds(s.duration_ms), s.outcome,
    ])));
    for (const s of response.timing.spans.filter(s => s.model)) {
      details.append(el('p', `${s.stage}: ${s.model} · input ${s.prompt_tokens ?? 'unknown'} / output ${s.completion_tokens ?? 'unknown'} tokens`, 'muted'));
      const parts = [['load', s.load_ms], ['prompt evaluation', s.prompt_eval_ms], ['generation', s.generation_ms], ['queue', s.queue_ms], ['time to first token', s.time_to_first_token_ms], ['mean inter-token latency', s.mean_itl_ms]]
        .filter(([, ms]) => ms != null).map(([label, ms]) => `${label}: ${seconds(ms)}`);
      if (parts.length) details.append(el('p', parts.join(' · '), 'muted'));
    }
  }
  if (response.client_timing?.server_timing) details.append(el('p', response.client_timing.server_timing, 'muted'));
  details.append(el('p', 'Model durations are included in their stage. Gateway durations include the API; do not add these totals together.', 'muted'));
  target.append(details);
}
function renderAnswer(response, target) {
  target.replaceChildren(el('p', response.answer || 'No answer was returned.', 'answer-text'));
  if (response.status === 'needs_clarification') { target.append(clarification(response)); return; }
  target.append(el('p', explanationLabel(response), 'answer-meta'));
  if (response.completion_status === 'incomplete') target.append(el('p', 'Some requested information was not covered.', 'warning'));
  if (response.cards?.length) {
    const details = el('details'); details.append(el('summary', `Evidence and sources (${response.cards.length})`));
    response.cards.forEach(card => details.append(renderCard(card))); target.append(details);
  }
  const details = el('details'); details.append(el('summary', 'Answer details'), el('p', `Data status: ${(response.status || 'unknown').replaceAll('_', ' ')}`));
  if (response.model?.name) details.append(el('p', `Routing and tools: ${response.model.name}`, 'muted'));
  if (response.narrative_model?.name) {
    const label = response.narrative_status === 'generated' ? 'Answer writer' : 'Configured writer';
    details.append(el('p', `${label}: ${response.narrative_model.name}`, 'muted'));
  }
  if (response.narrative_status) details.append(el('p', `Writer status: ${response.narrative_status.replaceAll('_', ' ')}`, 'muted'));
  if (response.disclaimer) details.append(el('p', response.disclaimer, 'muted'));
  target.append(details);
}
async function ask(event) {
  event?.preventDefault(); const question = $('question').value.trim();
  if (!state.user || !question || state.controller || Date.now() < state.retryAt) return;
  const body = { question, timezone: state.config.timezone, provider: $('provider').value || null, ...state.pending };
  state.pending = null;
  for (const control of document.querySelectorAll('.clarification button,.clarification input')) control.disabled = true;
  const controller = new AbortController(); state.controller = controller; const epoch = state.epoch;
  const turn = el('article', null, 'turn'), user = el('div', question, 'user-question');
  user.append(el('small', providerLabel(body.provider))); const answer = el('div', 'Working with your records…', 'answer'); answer.dataset.waiting = 'true';
  turn.append(user, answer); $('turns').append(turn); $('question').value = ''; notice('ask-notice', ''); setBusy(true);
  // Slightly longer than the API's execution deadline and gateway timeout.
  const timeout = setTimeout(() => controller.abort('timeout'), 155_000);
  try {
    const result = await api('/v1/assistant/ask', { body, signal: controller.signal });
    if (epoch !== state.epoch) return;
    if (result.status === 'needs_clarification' && result.conversation_id && result.conversation_version)
      state.pending = { conversation_id: result.conversation_id, conversation_version: result.conversation_version };
    const rendering = performance.now();
    renderAnswer(result, answer);
    if (result.client_timing) result.client_timing.dom_ms = performance.now() - rendering;
    renderTiming(result, answer);
  } catch (error) {
    if (epoch !== state.epoch) return;
    if (error.status === 401) { clearIdentity(); notice('global-notice', error.message); return; }
    const message = controller.signal.aborted ? 'Stopped waiting. The server may have processed the request. Start a new question.' : error.message;
    answer.replaceChildren(el('p', message, 'error')); $('question').value = question;
    if (error.timing) renderTiming({ client_timing: error.timing }, answer);
    if (error.status === 429) {
      state.retryAt = Date.now() + error.retry * 1000;
      notice('ask-notice', `Please wait ${error.retry} seconds before trying again.`);
      setTimeout(() => setBusy(Boolean(state.controller)), error.retry * 1000 + 50);
    }
  } finally {
    clearTimeout(timeout); delete answer.dataset.waiting;
    if (epoch === state.epoch) { state.controller = null; setBusy(false); }
  }
}
$('connect-form').addEventListener('submit', connect);
$('connect-local').addEventListener('click', event => connect(event, true));
fetch('/demo-config').then(response => response.ok ? response.json() : null).then(config => {
  $('connect-local').hidden = !(config?.local_session || config?.public_session);
  if (config?.public_session) {
    $('connect-local').textContent = 'Explore synthetic demo';
    $('token').hidden = true; $('token').required = false;
    document.querySelector('label[for="token"]').hidden = true;
    $('connect').hidden = true;
    $('connection-help').textContent = 'Explore a shared synthetic account. No personal records or login are required.';
  }
}).catch(() => { /* Manual connection remains available when initialization is incomplete. */ });
$('disconnect').addEventListener('click', () => { clearIdentity(); $('connect-message').textContent = 'Disconnected. This tab’s account and history were cleared.'; });
$('refresh').addEventListener('click', loadOverview);
$('end-date').addEventListener('change', loadOverview);
for (const button of document.querySelectorAll('[data-range]')) button.addEventListener('click', () => {
  state.range = Number(button.dataset.range);
  for (const b of document.querySelectorAll('[data-range]')) b.setAttribute('aria-pressed', String(b === button));
  loadOverview();
});
$('composer').addEventListener('submit', ask);
$('stop').addEventListener('click', () => endRequest('Stopped waiting. The server may still finish. Start a new question.'));
$('new-question').addEventListener('click', () => { endRequest('New question started. Earlier answers remain visible.'); $('question').value = ''; $('question').focus(); });
$('provider').addEventListener('change', () => { const pending = state.pending; endRequest('Data source changed. Start a new question for this source.'); if (pending) $('question').value = ''; });
window.addEventListener('hashchange', route); route();
