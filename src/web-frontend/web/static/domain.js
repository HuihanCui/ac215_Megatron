// Pure presentation rules mirrored from HealthOpsCore/DailySeries and AnswerPresentation.
export const METRICS = [
  { id: 'steps', label: 'Steps' },
  { id: 'resting_heart_rate', label: 'Resting heart rate' },
  { id: 'sleep_duration', label: 'Sleep duration' },
  { id: 'heart_rate', label: 'Heart rate' },
  { id: 'hrv_sdnn', label: 'HRV · SDNN' },
  { id: 'hrv_rmssd', label: 'HRV · RMSSD' },
  { id: 'active_energy', label: 'Active energy' },
  { id: 'exercise_duration', label: 'Exercise duration' },
];
export function displaySourceNames(text) {
  return String(text).replace(/\b(?:Apple\s+)?HealthKit\b/gi, 'Apple Health').replace(/\bgoogle_health\b/gi, 'Google Health');
}

export function providerLabel(value) {
  return ({ healthkit: 'Apple Health', google_health: 'Google Health' })[value] || value || 'All sources';
}
export function shiftDate(value, days) {
  const d = new Date(`${value}T12:00:00Z`);
  if (!Number.isFinite(d.getTime())) throw new Error('Choose a valid date.');
  d.setUTCDate(d.getUTCDate() + days);
  return d.toISOString().slice(0, 10);
}
export function seriesFrom(response) {
  return (response.providers || []).map(channel => ({
    provider: channel.provider, unit: response.unit,
    points: (channel.days || []).map(day => {
      const records = ['sample_count', 'daily_summary_count', 'daily_total_count',
        'interval_total_count', 'unaligned_count', 'unsupported_count']
        .reduce((sum, k) => sum + (day[k] || 0), 0);
      const raw = response.metric_class === 'point'
        ? day.sample_mean ?? day.daily_summary
        : day.daily_total ?? day.interval_total_sum;
      const value = raw == null || !Number.isFinite(Number(raw)) ? null : Number(raw);
      return { date: day.date, raw, value, records,
        quality: value !== null ? 'value' : records ? 'unusable' : 'none', warnings: day.warnings || [] };
    }),
  }));
}
export function segments(points) {
  const runs = []; let current = [];
  for (const p of points) {
    if (p.quality === 'value') current.push(p);
    else if (current.length) { runs.push(current); current = []; }
  }
  if (current.length) runs.push(current);
  return runs;
}
// Displayed numbers carry at most two decimals; the API keeps its full precision for the tools.
export function formatNumber(raw, places = 2) {
  if (raw == null || !Number.isFinite(Number(raw))) return 'No data';
  return Number(raw).toFixed(places).replace(/\.?0+$/, '');
}
export function formatValue(raw, unit) {
  if (raw == null || !Number.isFinite(Number(raw))) return 'No data';
  const n = Number(raw);
  if (unit === 's') return `${Math.floor(n / 3600)} h ${Math.floor(n % 3600 / 60)} min`;
  return `${formatNumber(raw)} ${unit === 'count' ? 'steps' : unit}`;
}
export function explanationLabel(response) {
  const eligible = ['answered', 'insufficient_data'].includes(response.status);
  if (eligible && response.narrative_status === 'fallback' && response.explanation_status === 'verified')
    return 'AI explanation unavailable · checked data summary shown';
  if (response.status === 'answered' && response.explanation_status === 'verified')
    return response.cards?.some(c => c.kind === 'reference')
      ? 'Source match checked · not a safety review' : 'Explanation checked against the evidence cards';
  if (eligible && response.explanation_status === 'model_generated') return 'AI answer · review the evidence';
  const known = ['answered','insufficient_data','refused','needs_clarification','no_tool_answer','tool_error','budget_exceeded','model_error'];
  if (known.includes(response.status) && response.explanation_status === 'not_applicable') return 'No explanation step';
  return 'Explanation not verified · read the evidence cards';
}
export function clarificationReply(form, selected, custom) {
  const parts = form.fields.map(field => (field.options || [])
    .filter(option => selected[field.id]?.has(option.id)).map(option => option.reply_text).join(', ')).filter(Boolean);
  if (custom.trim()) parts.push(`Additional details or correction: ${custom.trim()}`);
  return parts.join('; ');
}

// Keep the browser beyond the gateway deadline, including the portable CPU deployment.
export function requestTimeoutMs(config) {
  const value = config?.request_timeout_ms;
  return Number.isSafeInteger(value) && value >= 6000 && value <= 1805000 ? value : 155000;
}

// The selected journal day already supplies the date. Keep the stored excerpt intact.
export function journalEntryLabel(row) {
  const date = /(?<![\p{L}\p{N}])(?:(?:on\s+)?\d{4}-\d{2}-\d{2}|yesterday|today|last (?:Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday)|ayer|hoy|ieri|oggi|hier|aujourd['’]hui)(?![\p{L}\p{N}])|\u6628\u5929|\u4eca\u5929|\u4e0a\u5468[\u4e00\u4e8c\u4e09\u56db\u4e94\u516d\u65e5\u5929]/giu;
  const label = row.note.replace(date, '').replace(/^[\s,，:：-]+|[\s,，:：-]+$/gu, '').replace(/\s{2,}/g, ' ').trim() || row.note;
  return row.duration_text && !label.includes(row.duration_text) ? label + ' · ' + row.duration_text : label;
}
