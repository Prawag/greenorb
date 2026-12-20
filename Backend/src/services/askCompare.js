/**
 * Questions across several companies: "Compare Scope 1 emissions of these steel makers",
 * "Which of them has assured data?". Every statement about a company must rest on a page of that
 * company's own report: figure answers are built from each company's sourced series, and written
 * answers are checked sentence by sentence, including that a sentence naming a company cites a
 * passage from that company.
 */
import { METRICS } from '../metrics.js';
import { PUBLIC_SERIES_SQL } from '../publicMetrics.js';
import { citedOnly, retrieve } from './ask.js';
import { planQuestion } from './askPlan.js';
import { buildSeries } from './trends.js';
import { verifyAnswer } from './verify.js';

export const MAX_COMPANIES = 8;
const fmt = (v) => Number(v).toLocaleString('en-US', { maximumFractionDigits: 2 });
const groupOf = (key) => (key.startsWith('ghg_scope2') ? 'ghg_scope2*' : key);
const groupLabel = (g) => (g === 'ghg_scope2*' ? 'Scope 2 emissions' : METRICS[g].label);

/**
 * A figure comparison built only from each company's sourced series. Pure.
 * @param plan from planQuestion
 * @param companies [{ slug, name, facts: rows of PUBLIC_SERIES_SQL }]
 * @returns { answer, rows, sources, missing, notes } or null when no company has any asked figure
 */
export function comparisonAnswer(plan, companies) {
  const sources = [];
  const cite = (c, f) => {
    let s = sources.find((x) => x.report_id === f.report_id && x.page === f.page);
    if (!s) {
      s = { n: sources.length + 1, chunk_id: `m${f.id}`, company_slug: c.slug, company_name: c.name, report_id: f.report_id, fiscal_year: f.fiscal_year, page: f.page, excerpt: f.quote || '' };
      sources.push(s);
    }
    return s.n;
  };
  const groups = [...new Set(plan.metrics.map(groupOf))];
  const rows = [];
  const missing = [];
  const notes = [];
  const lines = [];
  for (const g of groups) {
    const keys = plan.metrics.filter((k) => groupOf(k) === g);
    const picked = [];
    for (const c of companies) {
      // The first of the group's keys the company reports (for Scope 2: market-based, then location-based, then unspecified).
      const key = keys.find((k) => c.facts.some((f) => f.metric === k && f.value != null));
      if (!key) { missing.push({ company: c.name, what: groupLabel(g), why: 'No sourced figure in this company’s reports.' }); continue; }
      const series = buildSeries(c.facts.filter((f) => f.metric === key), { kind: METRICS[key].kind });
      const pts = series.points.filter((p) => p.value != null);
      const want = plan.years.length ? plan.years[plan.years.length - 1] : null;
      const p = want ? pts.find((x) => x.fiscal_year === want) : pts[pts.length - 1];
      if (!p) { missing.push({ company: c.name, what: `${groupLabel(g)}, FY${want}`, why: 'No sourced figure for that year.' }); continue; }
      picked.push({ company: { slug: c.slug, name: c.name }, metric: key, label: METRICS[key].label, fiscal_year: p.fiscal_year, value: p.value, unit: p.unit,
        boundary: p.boundary || null, yoy_pct: p.yoy_pct, source: { report_id: p.report_id, page: p.page, quote: p.quote }, n: cite(c, p) });
    }
    if (!picked.length) continue;
    picked.sort((a, b) => b.value - a.value);
    picked.forEach((r, i) => { r.rank = i + 1; });
    rows.push(...picked);
    const years = new Set(picked.map((r) => r.fiscal_year));
    const kinds = new Set(picked.map((r) => r.metric));
    if (years.size > 1) notes.push(`${groupLabel(g)}: the latest years differ between companies (FY${[...years].sort().join(', FY')}), so this is not a like-for-like year.`);
    if (kinds.size > 1) notes.push(`${groupLabel(g)}: companies report different methods (${[...kinds].map((k) => METRICS[k].label).join('; ')}).`);
    lines.push(`${groupLabel(g)}${plan.years.length ? `, FY${plan.years[plan.years.length - 1]}` : ', latest year reported'}:`);
    for (const r of picked) {
      const change = plan.intent === 'trend' && r.yoy_pct != null ? ` (${r.yoy_pct > 0 ? '+' : ''}${r.yoy_pct}% on FY${r.fiscal_year - 1})` : '';
      lines.push(`${r.rank}. ${r.company.name}: FY${r.fiscal_year} ${fmt(r.value)} ${r.unit}${change} [${r.n}]`);
    }
  }
  if (!rows.length) return null;
  return { answer: lines.join('\n'), rows, sources, missing, notes };
}

const core = (name) => String(name).toLowerCase().replace(/\b(ltd|limited|inc|plc|corp|corporation|co|company|group|holdings?)\b\.?/g, ' ').replace(/[^a-z0-9]+/g, ' ').trim();

/**
 * A sentence that names a company must cite a passage from that company's own report. Pure.
 * @returns claims with verified=false and reason 'citation_not_from_company' where that fails
 */
export function checkCompanyCitations(claims, sources, companies) {
  const bySource = new Map(sources.map((s) => [s.n, s.company_slug]));
  return claims.map((c) => {
    if (!c.verified) return c;
    const text = ` ${core(c.text)} `;
    const named = companies.filter((co) => core(co.name).length >= 3 && text.includes(` ${core(co.name)} `));
    const cited = new Set(c.citations.map((x) => bySource.get(x.n)));
    const uncovered = named.filter((co) => !cited.has(co.slug));
    return uncovered.length ? { ...c, verified: false, reason: 'citation_not_from_company', companies_without_source: uncovered.map((co) => co.name) } : c;
  });
}

export async function compareCompanies({ db, llm, useVector = false }, { companies, question }) {
  const plan = planQuestion(question);
  const withFacts = await Promise.all(companies.map(async (c) => ({ ...c, facts: await db.query(`${PUBLIC_SERIES_SQL} LIMIT 200`, [c.id]) })));
  const names = companies.map((c) => ({ slug: c.slug, name: c.name }));
  if (plan.intent !== 'narrative') {
    const direct = comparisonAnswer(plan, withFacts);
    if (direct) return { ...direct, mode: 'structured', plan, companies: names, claims: direct.answer.split('\n').map((text) => ({ text, verified: true, reason: null })) };
  }
  // Written comparison: a few passages from each company, so none is answered from another's report.
  const per = Math.max(1, Math.min(3, Math.floor(12 / companies.length)));
  const passages = [];
  for (const c of companies) {
    const got = await retrieve(db, { companyId: c.id, question, useVector, limit: per, years: plan.years });
    passages.push(...got.map((p) => ({ ...p, company: c })));
  }
  const sources = passages.map((p, i) => ({ n: i + 1, chunk_id: p.id, company_slug: p.company.slug, company_name: p.company.name, report_id: p.report_id,
    fiscal_year: p.fiscal_year ?? null, page: p.page, excerpt: p.content.length > 700 ? `${p.content.slice(0, 700)}…` : p.content }));
  const silent = companies.filter((c) => !passages.some((p) => p.company.slug === c.slug));
  const missing = silent.map((c) => ({ company: c.name, what: 'Report text on this question', why: 'No stored passage of this company’s reports matches it.' }));
  if (!passages.length) return { answer: 'None of these companies has stored report text that matches the question.', mode: 'empty', sources: [], claims: [], missing, companies: names, plan };
  if (!llm.configured) {
    return { answer: 'No LLM provider is configured, so here are the most relevant passages from each company’s reports.', mode: 'extractive', sources, claims: [], missing, companies: names, plan };
  }
  const system =
    'You are GreenOrb, a careful ESG analyst comparing companies. Use ONLY the report passages provided. ' +
    'Every sentence about a company must end with the passage number(s) from THAT company, as [n]. ' +
    'If a company’s passages do not answer the question, say so for that company. Never invent numbers, years or targets. Under 220 words.';
  const context = sources.map((s) => `[${s.n}] ${s.company_name}, FY${s.fiscal_year ?? '?'} report, page ${s.page}:\n${s.excerpt}`).join('\n\n');
  const out = await llm.chat({ system, user: `Companies: ${companies.map((c) => c.name).join('; ')}\n\nReport passages:\n${context}\n\nQuestion: ${question}`, maxTokens: 800, temperature: 0.1 });
  const full = new Map(passages.map((p, i) => [i + 1, p.content]));
  const facts = withFacts.flatMap((c) => c.facts.map((f) => f.value)).filter((v) => v != null);
  const checked = verifyAnswer(out.text.trim(), sources.map((s) => ({ ...s, text: full.get(s.n) })), facts);
  const claims = checkCompanyCitations(checked.claims, sources, companies);
  const kept = claims.filter((c) => c.verified).map((c) => c.text).join(' ');
  const cited = citedOnly(kept, sources);
  const removed = claims.filter((c) => !c.verified).length;
  if (removed) missing.push({ company: null, what: `${removed} statement${removed === 1 ? '' : 's'} removed`, why: 'A figure was not in the cited passage, or a company was described without a passage from its own report.' });
  return {
    answer: cited.answer || 'The retrieved passages do not support a verified comparison. Open the sources below, or ask about a specific figure.',
    mode: 'generative', provider: out.provider, model: out.model, sources: cited.answer ? cited.sources : sources, claims, missing, companies: names, plan,
  };
}
