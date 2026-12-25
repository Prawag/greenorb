/**
 * Reads a question before any search: which metrics and years it names, and whether it asks for a
 * figure or a trend. Questions about figures are answered straight from the sourced series, with no
 * LLM call: the numbers are already page-verified, and a model can only add risk.
 */
import { METRICS } from '../metrics.js';
import { buildSeries } from './trends.js';

const METRIC_WORDS = [
  [/scope\s*[-–]?\s*(?:1|one|i)\b(?!\s*(?:and|&|\+)\s*(?:scope\s*)?(?:2|two|ii)\b)/i, ['ghg_scope1']],
  [/scope\s*[-–]?\s*(?:2|two|ii)\b/i, ['ghg_scope2_market', 'ghg_scope2_location', 'ghg_scope2']],
  [/scope\s*[-–]?\s*(?:3|three|iii)\b|value[\s-]chain emissions/i, ['ghg_scope3']],
  [/scope\s*[-–]?\s*(?:1|one)\s*(?:and|&|\+)\s*(?:scope\s*)?(?:2|two)\b/i, ['ghg_scope1', 'ghg_scope2_market', 'ghg_scope2_location', 'ghg_scope2', 'ghg_scope12_total']],
  [/\b(?:ghg|greenhouse gas|carbon)\s+emissions?\b|\bemissions\b(?!\s+intensity)/i, ['ghg_scope1', 'ghg_scope2_market', 'ghg_scope2_location', 'ghg_scope2', 'ghg_scope3']],
  [/renewable\s+(?:electricity|power)|(?:electricity|power)\b.{0,40}\brenewable/i, ['electricity_renewable_pct', 'energy_renewable_pct']],
  [/renewable(?!\s+(?:electricity|power))/i, ['energy_renewable_pct', 'electricity_renewable_pct']],
  [/(?<!renewable\s)\benergy\b(?!\s+intensity)/i, ['energy_total']],
  [/water\s+(?:withdraw\w*|drawn|abstract\w*)/i, ['water_withdrawal']],
  [/water\s+(?:consum\w*|use[ds]?)|\bwater\b(?!\s+(?:withdraw|intensity))/i, ['water_consumption', 'water_withdrawal']],
  [/\bwaste\b(?!\s+intensity)/i, ['waste_generated']],
  [/\b(?:revenue|turnover)\b/i, ['revenue']],
  [/\b(?:employees|headcount|workforce size)\b/i, ['employees_total']],
  [/(?:emissions?|ghg|carbon)\s+intensity/i, ['intensity_ghg_revenue']],
  [/energy\s+intensity/i, ['intensity_energy_revenue']],
  [/water\s+intensity/i, ['intensity_water_revenue']],
  [/waste\s+intensity/i, ['intensity_waste_revenue']],
];
// Questions that need the report's wording, not a number from the series.
const NARRATIVE = /\b(why|how (?:does|do|did|is|are|will)|explain|describe|target|goal|net[\s-]?zero|plan|strategy|initiative|assur|verif|audit|policy|risk|method|boundar|caus|reason|driver|commit)/i;
const TREND = /\b(?:trend|chang|over time|over the years|increas|decreas|reduc|grow|fall|fell|rose|rise|ris(?:en|ing)|compar|year[\s-]on[\s-]year|yoy|since|histor|cagr)/i;

export function planQuestion(question) {
  const q = String(question);
  // "emissions" alone means all scopes; once a scope is named, only the named ones are meant.
  const scoped = /scope\s*[-–]?\s*(?:[123]|one|two|three|i{1,3})\b/i.test(q);
  const metrics = [...new Set(METRIC_WORDS.filter(([re], i) => re.test(q) && !(scoped && i === 4)).flatMap(([, keys]) => keys))];
  const years = new Set();
  for (const m of q.matchAll(/\b(?:FY\s*'?)?((?:19|20)\d{2})\s*[-–/]\s*(\d{2,4})\b/gi)) years.add(m[2].length === 4 ? Number(m[2]) : Math.floor(Number(m[1]) / 100) * 100 + Number(m[2]));
  for (const m of q.replace(/((?:19|20)\d{2})\s*[-–/]\s*\d{2,4}/g, ' ').matchAll(/\b(?:FY\s*'?)?((?:19|20)\d{2})\b|\bFY\s*'?(\d{2})\b/gi)) years.add(m[1] ? Number(m[1]) : 2000 + Number(m[2]));
  const narrative = NARRATIVE.test(q);
  const intent = !metrics.length || narrative ? 'narrative' : TREND.test(q) ? 'trend' : 'value';
  return { metrics, years: [...years].sort(), intent };
}

const fmt = (v) => Number(v).toLocaleString('en-US', { maximumFractionDigits: 2 });

/**
 * A figure answer built only from sourced series.
 * @param facts rows of PUBLIC_SERIES_SQL
 * @returns { answer, figures, sources, missing } or null when no asked metric has a figure
 */
export function structuredAnswer(plan, facts, reportById = new Map()) {
  const byMetric = new Map();
  for (const f of facts) (byMetric.get(f.metric) || byMetric.set(f.metric, []).get(f.metric)).push(f);
  const sources = [];
  const cite = (f) => {
    let s = sources.find((x) => x.report_id === f.report_id && x.page === f.page);
    if (!s) {
      s = { n: sources.length + 1, chunk_id: `m${f.id}`, report_id: f.report_id, report_title: reportById.get(f.report_id)?.title || null,
        fiscal_year: reportById.get(f.report_id)?.fiscal_year ?? null, page: f.page, excerpt: f.quote || '' };
      sources.push(s);
    }
    return s.n;
  };
  const lines = [];
  const figures = [];
  const missing = [];
  const groups = new Map(); // Scope 2 methods answer one question
  for (const key of plan.metrics) groups.set(key.startsWith('ghg_scope2') ? 'ghg_scope2*' : key, [...(groups.get(key.startsWith('ghg_scope2') ? 'ghg_scope2*' : key) || []), key]);
  for (const [group, keys] of groups) {
    const present = keys.filter((k) => byMetric.has(k));
    if (!present.length) {
      missing.push({ what: group === 'ghg_scope2*' ? 'Scope 2 emissions' : METRICS[keys[0]].label, why: 'No sourced figure has been read from this company’s reports.' });
      continue;
    }
    for (const key of present) {
      const series = buildSeries(byMetric.get(key), { kind: METRICS[key].kind });
      let pts = series.points.filter((p) => p.value != null).reverse();
      if (plan.years.length) {
        for (const y of plan.years) if (!pts.some((p) => p.fiscal_year === y)) missing.push({ what: `${METRICS[key].label}, FY${y}`, why: 'No sourced figure for that year.' });
        pts = pts.filter((p) => plan.years.includes(p.fiscal_year));
      } else pts = pts.slice(0, plan.intent === 'trend' ? 6 : 2);
      if (!pts.length) continue;
      const parts = pts.map((p) => {
        const change = plan.intent === 'trend' && p.yoy_pct != null ? ` (${p.yoy_pct > 0 ? '+' : ''}${p.yoy_pct}% on FY${p.fiscal_year - 1})` : '';
        figures.push({ metric: key, label: METRICS[key].label, fiscal_year: p.fiscal_year, value: p.value, unit: p.unit, boundary: p.boundary || null,
          yoy_pct: p.yoy_pct, source: { report_id: p.report_id, page: p.page, quote: p.quote } });
        return `FY${p.fiscal_year} ${fmt(p.value)} ${p.unit}${change} [${cite(p)}]`;
      });
      const growth = plan.intent === 'trend' && series.cagr ? ` Compound change FY${series.cagr.from} to FY${series.cagr.to}: ${series.cagr.pct > 0 ? '+' : ''}${series.cagr.pct}% a year.` : '';
      lines.push(`${METRICS[key].label}: ${parts.join('; ')}.${growth}`);
    }
  }
  if (!lines.length) return null;
  return { answer: lines.join('\n'), figures, sources, missing };
}
