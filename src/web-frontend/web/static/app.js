import { displaySourceNames, journalEntryLabel } from './domain.js';
import { drawBody } from './body-map.js';
import { METRICS, providerLabel, shiftDate, seriesFrom, segments, formatValue, formatNumber,
  explanationLabel, fallbackReason, comparisonPreview, clarificationReply, requestTimeoutMs } from './domain.js';

// Only the bundled iOS account workspace installs this handler. The bearer stays in Keychain.
const account = window.webkit?.messageHandlers?.healthopsAccount;
const $ = id => document.getElementById(id);
const state = { token: '', user: null, config: null, range: 30, epoch: 0, chartEpoch: 0,
  pending: null, controller: null, retryAt: 0, connecting: false, refreshing: null, refreshAgain: false,
  preparing: false };
function el(tag, text, cls) {
  const node = document.createElement(tag);
  if (text != null) node.textContent = cls === 'user-question' ? text : displaySourceNames(text);
  if (cls) node.className = cls;
  return node;
}
function notice(id, message) { $(id).textContent = displaySourceNames(message || ''); $(id).hidden = !message; }
function route() {
  let page = location.hash.slice(1) || 'overview';
  if (!['overview', 'ask', 'journal'].includes(page)) page = 'overview';
  for (const name of ['overview', 'ask', 'journal']) $(`${name}-page`).hidden = name !== page;
  if (page === 'journal' && state.token) loadJournal();
  else closeEntry();
  for (const link of document.querySelectorAll('[data-page]')) {
    if (link.dataset.page === page) link.setAttribute('aria-current', 'page');
    else link.removeAttribute('aria-current');
  }
}
function setBusy(busy) {
  $('send').disabled = !state.user || state.preparing || busy || Date.now() < state.retryAt;
  $('stop').hidden = !busy;
  $('ask-progress').textContent = busy ? 'Working with your records…' : '';
}
function endRequest(message = '') {
  state.epoch++; state.controller?.abort(); state.controller = null; state.pending = null;
  collapseClarifications('Clarification closed');
  for (const waiting of document.querySelectorAll('[data-waiting]')) {
    waiting.textContent = 'Stopped waiting. The server may still finish.'; delete waiting.dataset.waiting;
  }
  setBusy(false); notice('ask-notice', message);
}
function clearIdentity() {
  closeEntry();
  notice('jfeedback', '');
  endRequest(); state.chartEpoch++; state.token = ''; state.user = null; state.config = null; state.retryAt = 0;
  $('identity').textContent = 'Synthetic demo'; $('turns').replaceChildren(); $('charts').replaceChildren();
  $('charts').setAttribute('aria-busy', 'false');
  for (const id of ['jentries','jstatus','jweek','jmonth','jfront','jback']) $(id).replaceChildren();
  $('jday').value = ''; state.journalReceipt=null; state.lastSubmission=null;
  $('question').value = ''; $('suggestions').replaceChildren();
  sessionNotice('The demo session ended. Retry to continue.', true);
  $('overview-progress').textContent = ''; setBusy(false); route();
}
async function accountResponse(path, method, body, signal) {
  signal?.throwIfAborted();
  const result = await account.postMessage({ path, method, body: body ?? null });
  signal?.throwIfAborted();
  return new Response(result.text, { status: result.status, headers: result.headers });
}
async function api(path, { body, method = body ? 'POST' : 'GET', signal, token = state.token } = {}) {
  const started = performance.now();
  const response = account ? await accountResponse(path, method, body, signal) : await fetch(`/api${path}`, { method, signal,
    headers: { Authorization: `Bearer ${token}`, 'Content-Type': 'application/json' },
    ...(body ? { body: JSON.stringify(body) } : {}) });
  const data = await response.json();
  if (path === '/v1/assistant/ask') data.client_timing = {
    duration_ms: performance.now() - started,
    server_timing: response.headers.get('Server-Timing'),
    request_id: response.headers.get('X-Request-ID'),
  };
  if (!response.ok) {
    const messages = { 401: 'The demo session expired. Retry to continue.',
      409: 'This clarification expired or was already used. Start a new question.',
      422: 'Check the question, dates and time zone, then try again.',
      429: 'Too many questions. Wait before trying again.',
      502: 'The API is temporarily unavailable.', 503: 'The service is not ready.',
      504: 'The request timed out. The server may have processed it; start a new question.' };
    if (path.startsWith('/v1/journal/')) Object.assign(messages, {
      404: 'This entry is no longer available. The list has been refreshed.',
      409: 'The entry changed. Close this window and reopen the entry.',
      422: typeof data.detail === 'string' ? data.detail : 'Check the date, activity and note. Future dates are not allowed.',
      429: 'Too many requests. Please wait before trying again.',
      504: 'The request timed out. Check the journal before trying again.',
    });
    const error = new Error(messages[response.status] || (typeof data.detail === 'string' ? data.detail : 'The request failed.'));
    error.status = response.status;
    error.timing = data.client_timing;
    const retry = response.headers.get('Retry-After');
    error.retry = Math.max(1, Number(retry) || Math.ceil((Date.parse(retry) - Date.now()) / 1000) || 60);
    throw error;
  }
  return data;
}
function sessionNotice(message, retry = false) {
  $('session-message').textContent = message; $('session-status').hidden = !message;
  $('session-retry').hidden = !retry;
  for (const id of ['refresh', 'end-date', 'provider', 'question', 'new-question', 'clear-history']) $(id).disabled = !state.user;
  for (const button of document.querySelectorAll('[data-range]')) button.disabled = !state.user;
  setBusy(Boolean(state.controller));
}
async function openWorkspaceSession(signal) {
  if (account) {
    const timezone = Intl.DateTimeFormat().resolvedOptions().timeZone;
    const end_date = localDay(timezone);
    return { config: { timezone, end_date }, token: 'connected' };
  }
  const configResponse = await fetch('/demo-config', { signal: signal });
  if (!configResponse.ok) throw new Error('The demo is temporarily unavailable. Please try again.');
  const config = await configResponse.json();
  if (!(config.local_session || config.public_session))
    throw new Error('The demo is not available yet. Please try again later.');
  const session = await fetch('/demo-session', { method: 'POST', signal: signal,
    headers: { 'X-HealthOps-Demo': 'connect' } });
  if (!session.ok) throw new Error('The demo is temporarily unavailable. Please try again.');
  const token = (await session.json()).token;
  return { config, token };
}
function localDay(timezone) {
  return new Intl.DateTimeFormat('en-CA', {
    timeZone: timezone, year: 'numeric', month: '2-digit', day: '2-digit'
  }).format(new Date());
}
async function connectDemo() {
  if (state.connecting) return;
  clearIdentity(); state.connecting = true;
  const epoch = state.epoch, controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), 20_000);
  sessionNotice(account ? 'Loading your records…' : 'Loading the synthetic demo…');
  try {
    const { config, token } = await openWorkspaceSession(controller.signal);
    const user = await api('/v1/me', { token, signal: controller.signal });
    if (epoch !== state.epoch) return;
    if (!account && user.data_mode !== 'synthetic') throw new Error('This demo is temporarily unavailable.');
    state.token = token; state.user = user; state.config = config;
    if (config.public_session) $('demo-scope').textContent = 'Shared sample history. Your workouts and meals belong to this browser profile.';
    notice('global-notice', '');
    if (account) {
      document.querySelector('.demo-label').textContent = 'CONNECTED ACCOUNT';
      document.querySelector('.topbar > span').textContent = 'HEALTHOPS';
      $('demo-scope').textContent = 'Showing records for your connected account.';
    }
    $('identity').textContent = account ? user.display_name : `Synthetic demo · ${config.timezone}`;
    setOverviewDate(config);
    sessionNotice(''); suggestions(); route();
    clearTimeout(timeout);
    await loadOverview();
  } catch (error) {
    if (epoch === state.epoch) sessionNotice(controller.signal.aborted
      ? 'The demo took too long to load. Please try again.'
      : error.message, true);
  } finally { clearTimeout(timeout); state.connecting = false; }
}
async function refreshDemoWindow() {
  if (account && state.config) {
    const today = localDay(state.config.timezone);
    if (today !== state.config.end_date) {
      state.config.end_date = today;
      setOverviewDate(state.config);
      await loadOverview();
      if (location.hash === '#journal') await loadJournal();
    }
    return false;
  }
  if (!state.user || !state.config?.rolling_dates) return false;
  // A trigger during a refresh (focus while the hash change is still fetching) must not be lost:
  // the dates may have rolled since that request left, so one more check runs afterwards.
  if (state.refreshing) { state.refreshAgain = true; return state.refreshing; }
  const epoch = state.epoch;
  state.refreshing = (async () => {
    const response = await fetch('/demo-config', { signal: window.AbortSignal.timeout(20_000) });
    if (!response.ok) throw new Error('Demo dates are temporarily unavailable.');
    const config = await response.json();
    if (epoch !== state.epoch || !state.user) return false;
    if (config.end_date === state.config.end_date && config.version === state.config.version) return false;
    endRequest('The demo has refreshed for today. Start a new question with the updated dates.');
    $('turns').replaceChildren(); $('question').value = '';
    state.config = config; setOverviewDate(config);
    suggestions(); await loadOverview();
    return true;
  })().catch(() => {
    if (epoch === state.epoch) {
      clearIdentity(); sessionNotice('The demo could not refresh. Please try again.', true);
    }
    return true;
  }).finally(() => {
    state.refreshing = null;
    if (state.refreshAgain) { state.refreshAgain = false; refreshDemoWindow(); }
  });
  return state.refreshing;
}
function suggestions() {
  $('suggestions').replaceChildren();
  for (const question of ['Yesterday I trained legs, had a chicken salad for lunch, and ate Hainanese chicken rice for dinner.',
    'How did I sleep after leg day last week? Did I sleep less than usual?',
    'Was my HRV RMSSD related to my sleep duration over the past 30 days?',
    'For my step counts yesterday, which device should I trust?']) {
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
function chart(channels, label, bars = false) {
  const wrap = el('div', null, 'interactive-chart');
  const tooltip = el('div', null, 'chart-tooltip'); tooltip.hidden = true; tooltip.setAttribute('role', 'tooltip');
  const node = svg('svg', { viewBox: '0 0 600 190', class: 'plot', role: 'group', 'aria-label': `${label}. Gaps indicate missing or unusable values.` });
  const dates = [...new Set(channels.flatMap(s => s.points.map(p => p.date)))].sort();
  const values = channels.flatMap(s => s.points.filter(p => p.quality === 'value').map(p => p.value));
  if (!values.length) return el('p', 'No reliable values in this range.', 'empty');
  let low = Math.min(...values), high = Math.max(...values);
  const margin = (high - low) * .15 || Math.max(high * .1, 1); low = Math.max(0, low - margin); high += margin; if (bars) low = 0;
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
  const clear = () => {
    tooltip.hidden = true;
    for (const group of node.querySelectorAll('.chart-channel')) group.classList.remove('highlighted', 'dimmed');
  };
  for (const channel of channels) {
    const group = svg('g', { class: `chart-channel ${channel.provider}`, 'data-provider': channel.provider });
    for (const run of (bars ? [] : segments(channel.points))) group.append(svg('polyline', {
      points: run.map(p => `${x(p.date)},${y(p.value)}`).join(' '), class: `series ${channel.provider}`,
    }));
    for (const p of channel.points.filter(p => p.quality === 'value')) {
      const text = `${providerLabel(channel.provider)} · ${p.date} · ${formatValue(p.raw, channel.unit)}`;
      const dot = svg('circle', { cx: x(p.date), cy: y(p.value), r: 3.5, class: `point ${channel.provider}` });
      const hit = svg('circle', { cx: x(p.date), cy: y(p.value), r: 10, class: 'point-hit', tabindex: '0', role: 'button', 'aria-label': text });
      const show = () => {
        for (const other of node.querySelectorAll('.chart-channel')) {
          other.classList.toggle('highlighted', other === group); other.classList.toggle('dimmed', other !== group);
        }
        tooltip.textContent = `${p.date} · ${formatValue(p.raw, channel.unit)}`; tooltip.hidden = false;
        const bounds = wrap.getBoundingClientRect(), point = dot.getBoundingClientRect();
        tooltip.style.left = `${Math.max(0, Math.min(point.x - bounds.x - tooltip.offsetWidth / 2, bounds.width - tooltip.offsetWidth))}px`;
        tooltip.style.top = `${Math.max(0, point.y - bounds.y - tooltip.offsetHeight - 10)}px`;
      };
      hit.addEventListener('pointerenter', show); hit.addEventListener('pointerleave', clear);
      hit.addEventListener('focus', show); hit.addEventListener('blur', clear);
      hit.addEventListener('click', show);
      hit.addEventListener('keydown', event => { if (event.key === 'Escape') { hit.blur(); clear(); } });
      if (bars) {
        const width = Math.min(20, 300 / dates.length);
        group.append(svg('rect', {x:x(p.date)-width/2, y:y(p.value), width,
          height:Math.max(1,y(0)-y(p.value)), fill:'currentColor'}));
      }
      group.append(dot, hit);
    }
    node.append(group);
  }
  wrap.append(node, tooltip); return wrap;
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
function setOverviewDate(config) {
  const input = $('end-date');
  const today = localDay(config.timezone);
  input.max = config.end_date < today ? config.end_date : today;
  input.value = input.max;
}
async function loadOverview() {
  if (!state.user) return;
  const input = $('end-date');
  if (!input.value || input.value > input.max) input.value = input.max;
  const epoch = ++state.chartEpoch;
  const end = $('end-date').value, start = shiftDate(end, 1 - state.range), timezone = state.config.timezone;
  $('refresh').disabled = true; $('overview-progress').textContent = 'Loading daily values…';
  // The previous window must not remain interactive under the new date heading.
  $('charts').replaceChildren(); $('charts').setAttribute('aria-busy', 'true');
  $('date-context').textContent = `${start} to ${end} · ${timezone}${account ? '' : ' · Synthetic history through ' + state.config.end_date}`;
  const results = await Promise.allSettled(METRICS.map(m => api(`/v1/tools/daily-summary?${new URLSearchParams({ metric: m.id, start_date: start, end_date: end, timezone })}`)));
  if (epoch !== state.chartEpoch || !state.user) return;
  const unauthorized = results.find(r => r.status === 'rejected' && r.reason.status === 401);
  if (unauthorized) { clearIdentity(); notice('global-notice', unauthorized.reason.message); return; }
  $('charts').replaceChildren(...results.map((r, i) => {
    if (r.status === 'fulfilled') return metricCard(METRICS[i], r.value);
    const card = el('article', null, 'metric-card'); card.append(el('h2', METRICS[i].label), el('p', r.reason.message, 'error')); return card;
  }));
  $('refresh').disabled = false; $('overview-progress').textContent = '';
  $('charts').setAttribute('aria-busy', 'false');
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
        side.display ?? formatNumber(side.value),
        side.days_with_data != null && side.days_in_window != null
          ? `${side.days_with_data} / ${side.days_in_window} days` : 'Unavailable'];
    })));
    node.append(el('p', card.difference != null ? `Difference: ${formatNumber(card.difference)} ${card.unit || ''}${card.direction ? ` (${card.direction})` : ''}` : 'Difference unavailable: one period has no value.'));
  } else if (card.kind === 'availability') node.append(table(['Source', 'Metric', 'Days with records'], (card.series || []).map(s => [providerLabel(s.provider), s.metric?.replaceAll('_', ' '), s.local_days_with_records])));
  else if (card.kind === 'reference') {
    node.append(el('p', card.evidence_id ? `[${card.evidence_id}] Source excerpt` : 'Source excerpt', 'muted'));
    node.append(el('p', card.text), el('p', [card.publisher, card.section, card.license].filter(Boolean).join(' · '), 'muted'));
    const projectSource = /^https:\/\/github\.com\/HuihanCui\/ac215_Megatron\/blob\/[^/]+\/(knowledge\/own\/|src\/api-service\/healthops\/tools\/)/.test(card.source_url || '');
    if (projectSource) {
      const button = el('button', 'View project source');
      const source = el('div'); source.hidden = true;
      button.addEventListener('click', async () => {
        if (source.dataset.loaded) { source.hidden = !source.hidden; return; }
        button.disabled = true;
        try {
          const document = await api(`/v1/knowledge/project-source?url=${encodeURIComponent(card.source_url)}`);
          source.replaceChildren();
          source.append(el('h3', document.title), el('p', document.origin, 'muted'), el('p', document.path, 'muted'));
          for (const section of document.sections) source.append(el('h3', section.heading), el('p', section.text));
          source.hidden = false; source.dataset.loaded = 'true';
        } catch (error) {
          source.replaceChildren(el('p', error.message, 'error')); source.hidden = false;
        } finally { button.disabled = false; }
      });
      node.append(button, source);
    } else try { const url = new URL(card.source_url); if (['http:', 'https:'].includes(url.protocol)) {
      const link = el('a', 'Open source'); link.href = url.href; link.target = '_blank'; link.rel = 'noopener noreferrer'; node.append(link);
    } } catch { /* An invalid source URL is shown as non-link text only. */ }
    node.append(el('p', 'Reference material, not an assessment of your values.', 'muted'));
  } else if (card.kind === 'reconciliation') node.append(el('p', card.text || 'No estimate is available.'));
  else node.append(el('p', 'This card type is not supported by this version.', 'warning'));
  if (card.statistic) {
    const statistic = card.statistic.replaceAll('_', ' ');
    node.append(el('p', card.kind === 'comparison'
      ? 'Method: ' + statistic + '. Coverage counts the days used in each average. Missing days are skipped.'
      : statistic, 'muted'));
  }
  for (const warning of card.warning_text || []) node.append(el('p', warning, 'warning'));
  return node;
}
function collapseClarifications(label, reply = '') {
  for (const block of document.querySelectorAll('.clarification')) {
    const details = el('details', null, 'completed-clarification');
    details.append(el('summary', label), el('p', reply || 'Start a new question to choose another scope.'));
    block.replaceWith(details);
  }
}
function clarification(response) {
  const form = response.clarification;
  if (!form || form.version !== 1) return el('p', 'Type the missing details in the question box.', 'notice');
  const block = el('section', null, 'clarification'), selected = {};
  const translations = {
  "en": [
    "Let\u2019s make it specific",
    "Your dates, metric, or correction",
    "Confirm scope",
    "Cancel",
    "Clarification cancelled"
  ],
  "it": [
    "Specifica la richiesta",
    "Date, metrica o correzione",
    "Conferma",
    "Annulla",
    "Richiesta annullata"
  ],
  "es": [
    "Aclara tu consulta",
    "Fechas, m\u00e9trica o correcci\u00f3n",
    "Confirmar",
    "Cancelar",
    "Consulta cancelada"
  ],
  "fr": [
    "Pr\u00e9cisez votre demande",
    "Dates, mesure ou correction",
    "Confirmer",
    "Annuler",
    "Demande annul\u00e9e"
  ],
  "zh": [
    "\u8bf7\u8865\u5145\u4fe1\u606f",
    "\u65e5\u671f\u3001\u6307\u6807\u6216\u66f4\u6b63",
    "\u786e\u8ba4",
    "\u53d6\u6d88",
    "\u5df2\u53d6\u6d88"
  ]
};
  const [title, placeholder, submit, cancelText, cancelled] = translations[form.language] || translations.en;
  block.append(el('h3', title));
  const custom = el('input'); custom.placeholder = placeholder; custom.setAttribute('aria-label', placeholder);
  const confirm = el('button', submit, 'primary'); confirm.type = 'button'; confirm.disabled = true;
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
  const cancel = el('button', cancelText); cancel.type = 'button'; cancel.addEventListener('click', () => { endRequest(cancelled); collapseClarifications(cancelled); $('question').value = ''; });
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
function evidencePlot(card) {
  const points = (card.rows || []).map(row => ({
    date: row.date, value: Number(row.value), raw: row.value, quality: row.quality,
  }));
  const section = el('section');
  section.append(el('h4', providerLabel(card.provider)), el('p', card.statistic || card.unit));
  if (points.length === 1) section.append(el('strong', card.rows[0].display));
  else {
    const kinds = [...new Set((card.rows || []).filter(row => row.quality === 'value').map(row => row.kind))];
    for (const kind of (kinds.length ? kinds : [null])) {
      const series = points.map((point, i) => card.rows[i].kind === kind ? point : {...point, quality:'none'});
      if (kinds.length > 1) section.append(el('p', kind.replaceAll('_',' ')));
      section.append(chart([{provider:card.provider, unit:card.unit, points:series}], card.title, card.metric === 'steps'));
    }
  }
  section.append(el('small', points.filter(p => p.quality === 'value').length + ' days with values · ' +
    points.filter(p => p.quality === 'unusable').length + ' unusable · ' +
    points.filter(p => p.quality === 'none').length + ' without records'));
  return section;
}

function evidenceCharts(cards, target) {
  const daily = cards.filter(c => c.kind === 'daily_table' && typeof c.metric === 'string' && c.metric);
  const metrics = [...new Set(daily.map(c => c.metric))];
  if (!metrics.length) return;
  const select = el('select');
  select.setAttribute('aria-label', 'Metric');
  for (const metric of metrics) {
    const option = el('option', metric.replaceAll('_', ' ')); option.value = metric; select.append(option);
  }
  const panel = el('div');
  const refresh = () => panel.replaceChildren(...daily.filter(c => c.metric === select.value).map(evidencePlot));
  select.addEventListener('change', refresh);
  if (metrics.length > 1) target.append(select);
  target.append(panel); refresh();
}

function pairedPlot(series) {
  const section = el('section');
  section.append(el('h4', providerLabel(series.provider) + ' · ' + series.metric));
  const points = (series.points || []).map(p => ({...p,x:p.x ?? p.hours,y:p.y ?? p.ms}));
  const xlabel = (series.x_metric || "Sleep duration") + " (" + (series.x_unit || "h") + ")";
  const ylabel = (series.y_metric || "HRV") + " (" + (series.y_unit || "ms") + ")";
  if (!points.length) return section;
  const node = svg('svg', {viewBox:'0 0 600 210', class:'plot paired-plot', role:'img',
    'aria-label':xlabel+' versus '+ylabel});
  const bounds = values => {
    const min = Math.min(...values), max = Math.max(...values);
    const pad = Math.max((max - min) * 0.15, 0.2);
    return [Math.max(0,min-pad), max+pad];
  };
  const [xmin,xmax] = bounds(points.map(p => p.x));
  const [ymin,ymax] = bounds(points.map(p => p.y));
  for (let i = 0; i <= 4; i++) {
    const fraction = i/4, x = 64+490*fraction, y = 156-125*fraction;
    node.append(svg('line',{x1:64,x2:554,y1:y,y2:y,class:'grid'}),
      svg('text',{x:52,y:y+3,'text-anchor':'end'},(ymin+(ymax-ymin)*fraction).toFixed(1)),
      svg('text',{x,y:176,'text-anchor':'middle'},(xmin+(xmax-xmin)*fraction).toFixed(1)));
  }
  node.append(svg('text',{x:10,y:16},ylabel),svg('text',{x:310,y:198,'text-anchor':'middle'},xlabel));
  for (const p of points) {
    const label = p.date+' · '+xlabel+' '+formatNumber(p.x)+' · '+(p.y_date || p.date)+' · '+ylabel+' '+formatNumber(p.y);
    const dot = svg('circle',{cx:64+490*(p.x-xmin)/(xmax-xmin),cy:156-125*(p.y-ymin)/(ymax-ymin),
      r:3.5,fill:'#157575',tabindex:0,'aria-label':label});
    dot.append(svg('title',{},label)); node.append(dot);
  }
  const details = el('details');
  details.append(el('summary', 'Paired observations'));
  const table = el('table'), header = el('tr');
  for (const heading of ['Date', xlabel, 'Date', ylabel]) header.append(el('th', heading));
  table.append(header);
  for (const point of points) {
    const row = el('tr');
    for (const value of [point.date,formatNumber(point.x),point.y_date || point.date,formatNumber(point.y)]) row.append(el('td',String(value)));
    table.append(row);
  }
  details.append(table); section.append(node, details); return section;
}

function renderAnswer(response, target) {
  const preview = comparisonPreview(response);
  target.replaceChildren(el('p', preview || response.answer || 'No answer was returned.', 'answer-text'));
  for (const day of new Set((response.journal_evidence || []).map(row => row.day))) {
    const link = el('a', day + ' · Workouts & meals'); link.href = '#journal';
    link.onclick = () => { $('jday').value = day; };
    target.append(link);
  }
  if(response.journal_receipt){
    const undo=el('button','Undo','quiet');
    undo.onclick=()=>{state.journalReceipt=response.journal_receipt; $('question').value='Undo my last entry'; ask();};
    target.append(undo);
  }
  const publicSource = response.public_reference;
  if (publicSource?.status === 'used' && /^https:\/\/(en\.wikipedia\.org\/wiki\/|www\.cdc\.gov\/)/.test(publicSource.url)) {
    const link = el('a', publicSource.title); link.href = publicSource.url; target.append(link);
  }
  if (response.status === 'needs_clarification') { target.append(clarification(response)); return; }
  target.append(el('p', explanationLabel(response), 'answer-meta'));
  if (response.completion_status === 'incomplete') target.append(el('p', 'Some requested information was not covered.', 'warning'));
  if (response.cards?.length) {
    evidenceCharts(response.cards, target);
    for (const series of response.paired_analysis?.series || []) target.append(pairedPlot(series));
    if (response.paired_analysis?.reference === "https://en.wikipedia.org/wiki/Heart_rate_variability") {
      if (response.paired_analysis.definition) target.append(el("p",response.paired_analysis.definition));
      const link = el("a", "Background: heart rate variability (Wikipedia)"); link.href = response.paired_analysis.reference; target.append(link);
    }
    if (response.paired_analysis?.wikipedia_status && !response.paired_analysis.reference) {
      const status = response.paired_analysis.wikipedia_status;
      target.append(el('p',status === 'unavailable' ? 'Wikipedia lookup unavailable.' :
        status === 'no_extract' ? 'Wikipedia returned no matching definition.' :
        'Wikipedia lookup status unavailable.', 'muted'));
    }
    const review = response.paired_analysis?.further_reading;
    if (review && /^https:\/\/pubmed\.ncbi\.nlm\.nih\.gov\/\d+\/$/.test(review)) {
      const link = el('a','Further reading: indexed review on PubMed'); link.href = review; target.append(link);
    }
    const referencesOnly = response.cards.every(card => card.kind === 'reference');
    const details = el('details', null, 'answer-sources');
    details.append(el('summary', `${referencesOnly ? 'Sources' : 'Evidence and sources'} (${response.cards.length})`));
    response.cards.forEach(card => details.append(renderCard(card))); target.append(details);
  }
  const details = el('details'); details.append(el('summary', 'Answer details'), el('p', `Data status: ${(response.status || 'unknown').replaceAll('_', ' ')}`));
  if (response.model?.name) details.append(el('p', `Routing and tools: ${response.model.name}`, 'muted'));
  if (response.narrative_model?.name) {
    const label = response.narrative_status === 'generated' ? 'Answer writer' : 'Configured writer';
    details.append(el('p', `${label}: ${response.narrative_model.name}`, 'muted'));
  }
  if (response.narrative_status) {
    const referenceOnly = response.cards?.length && response.cards.every(card => card.kind === 'reference');
    const status = response.narrative_status === 'not_eligible'
      ? (referenceOnly ? 'Not used — this answer quotes source material directly.' : 'Not used for this answer type.')
      : response.narrative_status.replaceAll('_', ' ');
    const label = response.narrative_status === 'not_eligible' ? 'Writer' : 'Writer status';
    details.append(el('p', `${label}: ${status}`, 'muted'));
    const reason = fallbackReason(response);
    if (reason) details.append(el('p', reason, 'muted'));
  }
  if (preview) details.append(el('h4', 'Full checked summary'), el('p', response.answer));
  if (response.disclaimer) details.append(el('p', response.disclaimer, 'muted'));
  target.append(details);
}
async function ask(event) {
  event?.preventDefault(); const question = $('question').value.trim();
  if (!state.user || !question || state.controller || state.preparing || Date.now() < state.retryAt) return;
  const beforeRefresh = state.epoch;
  state.preparing = true; setBusy(false);
  const refreshed = await refreshDemoWindow();
  state.preparing = false; setBusy(Boolean(state.controller));
  if (refreshed || !state.user || beforeRefresh !== state.epoch) return;
  const messageId = state.lastSubmission?.question === question ? state.lastSubmission.id : window.crypto.randomUUID();
  state.lastSubmission = {question, id:messageId};
  const body = { ...(state.journalReceipt ? {journal_receipt:state.journalReceipt} : {}), message_id: messageId, question, timezone: state.config.timezone, provider: $('provider').value || null, ...state.pending };
  state.pending = null;
  collapseClarifications('Submitted scope', question);
  const controller = new AbortController(); state.controller = controller; const epoch = state.epoch;
  const turn = el('article', null, 'turn'), user = el('div', question, 'user-question');
  user.append(el('small', providerLabel(body.provider))); const answer = el('div', 'Working with your records…', 'answer'); answer.dataset.waiting = 'true';
  turn.append(user, answer); $('turns').append(turn); $('question').value = ''; notice('ask-notice', ''); setBusy(true);
  // Slightly longer than the API's execution deadline and gateway timeout.
  const timeout = setTimeout(() => controller.abort('timeout'), requestTimeoutMs(state.config));
  try {
    const result = await api('/v1/assistant/ask', { body, signal: controller.signal });
    if (epoch !== state.epoch) return;
    state.lastSubmission=null;
    if(result.journal_receipt) state.journalReceipt=result.journal_receipt;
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
$('session-retry').addEventListener('click', connectDemo);
$('clear-history').addEventListener('click', () => {
  endRequest('Chat cleared.'); $('turns').replaceChildren(); $('question').value = ''; $('question').focus();
});
$('refresh').addEventListener('click', async () => { if (!await refreshDemoWindow()) await loadOverview(); });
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
window.addEventListener('hashchange', () => { route(); refreshDemoWindow(); });
document.addEventListener('visibilitychange', () => { if (!document.hidden) refreshDemoWindow(); });
window.addEventListener('focus', () => refreshDemoWindow());
window.setInterval(() => { if (!document.hidden) refreshDemoWindow(); }, 60_000);
let journalVersion = 0;
const entryDialog = $('journal-dialog');
const activityNames = new Map(Array.from($('entry-activity').options, option => [option.value, option.text]));
let selectedEntry = null;
function closeEntry() {
  selectedEntry = null;
  entryDialog.close();
  $('entry-form').reset();
  $('entry-description').textContent = '';
}
function entryItem(row) {
  const item = el('li');
  const details = el('div');
  const activity = activityNames.get(row.activity);
  const known = activity && row.activity !== 'unknown';
  const title = row.kind === 'meal' ? 'Meal' : known ? 'Workout · ' + activity : 'Workout';
  details.append(el('strong', title), el('div', journalEntryLabel(row)));
  if (row.kind === 'workout' && !known && !row.regions?.length) {
    details.append(el('small', 'No muscle match. Edit the activity to highlight a region.'));
  }
  item.append(details);
  if (row.id) {
    const actions = el('div', null, 'entry-actions');
    for (const action of ['Edit', 'Delete']) {
      const button = el('button', action, action === 'Delete' ? 'delete-entry' : '');
      button.setAttribute('aria-haspopup', 'dialog');
      button.onclick = () => openEntry(row, action === 'Delete');
      actions.append(button);
    }
    item.append(actions);
  }
  return item;
}
function openEntry(row, deleting) {
  selectedEntry = { row, deleting, activity: row.activity };
  const workout = row.kind === 'workout';
  $('entry-title').textContent = (deleting ? 'Delete ' : 'Edit ') + row.kind + (deleting ? '?' : '');
  $('entry-description').textContent = deleting
    ? row.day + ' · ' + journalEntryLabel(row) + '\nOnly this entry will be deleted. This cannot be undone.'
    : workout ? 'Change the note to detect a new activity on save. You can also choose an activity for a custom exercise.'
      : 'Changes apply to this meal only.';
  $('entry-fields').hidden = $('entry-fields').disabled = deleting;
  $('entry-day').value = row.day;
  $('entry-day').max = localDay(state.config.timezone);
  $('workout-fields').hidden = !workout;
  $('entry-activity').value = row.activity;
  $('entry-duration').value = row.duration_text || '';
  $('entry-note').value = row.note;
  $('entry-confirm').textContent = deleting ? 'Delete entry' : 'Save changes';
  $('entry-confirm').className = deleting ? 'delete-confirm' : 'primary';
  $('entry-confirm').disabled = $('entry-cancel').disabled = false;
  notice('entry-error', '');
  entryDialog.showModal();
  $(deleting ? 'entry-cancel' : 'entry-note').focus();
}
$('entry-cancel').onclick = closeEntry;
$('entry-note').oninput = event => {
  if (!selectedEntry || selectedEntry.row.kind !== 'workout' || selectedEntry.manual) return;
  const { row } = selectedEntry;
  $('entry-activity').value = event.target.value.trim() === row.note.trim() ? row.activity : 'unknown';
};
function simpleActivityLabel(value) {
  return value.trim().toLowerCase().replace(/[-\s\u2010-\u2015]+/g, ' ')
    .replace(/^(?:i )?train(?:ed)? (?:my )?| (?:training|day|workout)$/g, '')
    .replaceAll(' ', '').replace(/presses$/, 'press').replace(/s$/, '');
}
$('entry-activity').onchange = event => {
  // Keep a simple exercise label in sync without overwriting a user's detailed note.
  const note = $('entry-note');
  const previous = activityNames.get(selectedEntry.activity);
  const activity = event.target.value;
  selectedEntry.manual = activity !== 'unknown';
  if (selectedEntry.manual && previous && simpleActivityLabel(note.value) === simpleActivityLabel(previous)) {
    note.value = activityNames.get(activity);
  }
  selectedEntry.activity = activity;
};
entryDialog.oncancel = event => {
  event.preventDefault();
  if (!$('entry-confirm').disabled) closeEntry();
};
$('entry-form').onsubmit = async event => {
  event.preventDefault();
  const choice = selectedEntry;
  if (!choice || $('entry-confirm').disabled) return;
  const { row, deleting } = choice;
  const note = $('entry-note').value.trim();
  if (!deleting && !note) {
    notice('entry-error', 'Enter a note for this entry.');
    $('entry-note').focus();
    return;
  }
  const path = '/v1/journal/events/' + encodeURIComponent(row.id);
  const body = { day: $('entry-day').value, kind: row.kind, note,
    activity: $('entry-activity').value, duration_text: $('entry-duration').value.trim() || null };
  $('entry-confirm').disabled = $('entry-cancel').disabled = $('entry-fields').disabled = true;
  notice('entry-error', '');
  try {
    if (deleting) await api(path, { method: 'DELETE' });
    else await api(path + '?timezone=' + encodeURIComponent(state.config.timezone), { method: 'PUT', body });
    if (choice !== selectedEntry) return;
    closeEntry();
    $('jday').value = deleting ? row.day : body.day;
    await loadJournal(deleting ? 'Entry deleted.' : 'Changes saved.');
  } catch (error) {
    if (choice !== selectedEntry) return;
    if (error.status === 401) return clearIdentity();
    if (error.status === 404) {
      closeEntry();
      return loadJournal(error.message);
    }
    $('entry-confirm').disabled = $('entry-cancel').disabled = false;
    $('entry-fields').disabled = deleting;
    notice('entry-error', error.message);
  }
};
async function loadJournal(feedback = '') {
  if (!state.user) return;
  notice('jfeedback', feedback);
  $('jentries').replaceChildren();
  $('jstatus').textContent = 'Loading entries…';
  const version = ++journalVersion, token = state.token;
  const today = localDay(state.config.timezone);
  const input = $('jday');
  input.max = today;
  if (!input.value || input.value > today) input.value = today;
  const day = input.value;
  const preview = $('region-preview');
  preview.hidden = true;
  $('jmonth-label').textContent = new Date(day+'T12:00:00Z').toLocaleDateString('en-US', {
    month: 'long', year: 'numeric', timeZone: 'UTC'
  });
  const weekday = new Date(day+'T12:00:00Z').getUTCDay();
  const start = shiftDate(day,-((weekday+6)%7)), end = shiftDate(start,6);
  const first = day.slice(0,8)+'01';
  const last = shiftDate(shiftDate(first,32).slice(0,8)+'01',-1);
  const earliest = first < start ? first : start, latest = last > end ? last : end;
  try {
    const [events, days] = await Promise.all([api('/v1/journal/events?day='+day),api('/v1/journal/days?start='+earliest+'&end='+latest)]);
    if (version !== journalVersion || token !== state.token) return;
    function dateButton(date,label){
      const marked=days.includes(date);
      const button=el('button',label,marked?'has-entry':'');
      button.disabled=date>today; button.setAttribute('aria-pressed',String(date===day));
      button.setAttribute('aria-label',date+(marked?' · recorded':''));
      button.onclick=()=>{input.value=date; loadJournal();};
      return button;
    }
    $('jweek').replaceChildren(...Array.from({length:7},(_,i)=>{
      const date=shiftDate(start,i); return dateButton(date,date.slice(5));
    }));
    $('jmonth').replaceChildren(...['Mon','Tue','Wed','Thu','Fri','Sat','Sun'].map(name=>el('span',name)));
    for(let i=0;i<(new Date(first+'T12:00:00Z').getUTCDay()+6)%7;i++) $('jmonth').append(el('span'));
    for(let date=first;date<=last;date=shiftDate(date,1)) $('jmonth').append(dateButton(date,String(Number(date.slice(8)))));
    const rows = events.map(row => ({...row, regions: row.display_regions ?? row.regions}));
    const matching = region => region ? rows.filter(row=>row.regions.includes(region)) : rows;
    const describe = journalEntryLabel;
    const show = region => {
      const matches = matching(region);
      if (version !== journalVersion || token !== state.token) return;
      $('jentries').replaceChildren(...matches.map(entryItem));
      $('jstatus').textContent=(region ? region+' · ' : '')+matches.length+' '+(matches.length===1?'entry':'entries');
    };
    function showPreview(target, region) {
      if (!target) { preview.hidden = true; return; }
      preview.textContent = matching(region).map(describe).join('\n');
      preview.hidden = false;
      const area = preview.parentElement.getBoundingClientRect();
      const part = target.getBoundingClientRect();
      preview.style.left = Math.max(4, Math.min(area.width - preview.offsetWidth - 4,
        part.left - area.left + (part.width - preview.offsetWidth) / 2)) + 'px';
      preview.style.top = Math.max(4, part.top - area.top - preview.offsetHeight - 4) + 'px';
    }
    drawBody($('jfront'),$('jback'),rows,show,showPreview); show(null);
  } catch(error) {
    if(version===journalVersion && token===state.token){
      for(const id of ['jfront','jback','jweek','jmonth','jentries']) $(id).replaceChildren();
      $('jstatus').textContent=error.message;
    }
  }
}
$('jday').onchange = () => loadJournal();
route(); connectDemo();
