import { METRIC_LABELS } from '../metrics.js';
import { PUBLIC_SERIES_SQL } from '../publicMetrics.js';
import { planQuestion, structuredAnswer } from './askPlan.js';
import { verifyAnswer } from './verify.js';

const STOP = new Set(
  `a an and are as at be by did do does for from has have how in is it its of on or that the their this to was were what when where which who why will with
   company companys report reports please tell me about our we they them there these those than then into over under per total year years fy`.split(/\s+/),
);

// Reports use several words for one thing; a search for one should find the others.
const SYNONYMS = [
  ['ghg', 'greenhouse', 'emissions', 'carbon', 'co2'],
  ['assured', 'assurance', 'verified', 'verification', 'audited', 'assessment'],
  ['target', 'targets', 'goal', 'goals', 'commitment', 'ambition', 'netzero'],
  ['renewable', 'renewables', 'solar', 'wind'],
  ['water', 'withdrawal', 'effluent', 'discharge'],
  ['waste', 'recycled', 'recycling', 'landfill', 'hazardous'],
  ['supplier', 'suppliers', 'vendors', 'chain'],
  ['employees', 'workforce', 'workers'],
];

/** Turn a natural-language question into an OR tsquery of meaningful terms and their synonyms. */
export function toOrQuery(question) {
  const words = String(question)
    .toLowerCase()
    .replace(/net[\s-]?zero/g, 'netzero net zero')
    .replace(/scope\s*([123])/g, 'scope$1 scope')
    .split(/[^a-z0-9]+/)
    .filter((w) => w.length > 1 && !STOP.has(w));
  const terms = new Set(words.slice(0, 16));
  for (const group of SYNONYMS) if (group.some((w) => terms.has(w))) group.forEach((w) => terms.add(w));
  terms.delete('netzero');
  return [...terms].slice(0, 28).join(' | ');
}

/**
 * Passages for a question. Across several reports the best passages of each report are taken in turn,
 * so a question about three years is not answered from one year's report; when the question names
 * years, the reports for those years come first.
 */
export async function retrieve(db, { companyId, reportId = null, question, embedding = null, useVector = false, limit = 8, years = [] }) {
  const tsq = toOrQuery(question);
  const ranked = new Map();
  const add = (rows, weight) =>
    rows.forEach((r, i) => {
      const cur = ranked.get(r.id) || { ...r, score: 0 };
      cur.score += weight / (60 + i + 1);
      ranked.set(r.id, cur);
    });

  if (tsq) {
    const rows = await db.query(
      `SELECT id, report_id, page, content, fiscal_year FROM (
         SELECT c.id, c.report_id, c.page, c.content, r.fiscal_year, ts_rank_cd(c.tsv, q, 32) AS rank,
                row_number() OVER (PARTITION BY c.report_id ORDER BY ts_rank_cd(c.tsv, q, 32) DESC, c.id) AS rn
           FROM esg.chunks c JOIN esg.reports r ON r.id = c.report_id, to_tsquery('english', $1) q
          WHERE c.company_id = $2 AND ($3::bigint IS NULL OR c.report_id = $3) AND r.status <> 'misfiled' AND c.tsv @@ q
       ) x WHERE rn <= 6 ORDER BY rank DESC LIMIT 40`,
      [tsq, companyId, reportId],
    );
    add(rows, 1);
  }
  if (useVector && embedding) {
    const rows = await db.query(
      `SELECT c.id, c.report_id, c.page, c.content, r.fiscal_year
         FROM esg.chunks c JOIN esg.reports r ON r.id = c.report_id
        WHERE c.company_id = $1 AND ($2::bigint IS NULL OR c.report_id = $2) AND r.status <> 'misfiled' AND c.embedding IS NOT NULL
        ORDER BY c.embedding <=> $3::vector
        LIMIT 20`,
      [companyId, reportId, `[${embedding.join(',')}]`],
    );
    add(rows, 1.2);
  }
  return balance([...ranked.values()].sort((a, b) => b.score - a.score), limit, years);
}

/** Take passages report by report, best first within each; reports for the years asked about go first. */
export function balance(passages, limit, years = []) {
  const byReport = new Map();
  for (const p of passages) (byReport.get(p.report_id) || byReport.set(p.report_id, []).get(p.report_id)).push(p);
  const wanted = (list) => (years.includes(list[0].fiscal_year) ? 0 : 1);
  const queues = [...byReport.values()].sort((a, b) => wanted(a) - wanted(b) || b[0].score - a[0].score);
  const out = [];
  for (let round = 0; out.length < limit && queues.some((q) => q[round]); round += 1) {
    for (const q of queues) if (q[round] && out.length < limit) out.push(q[round]);
  }
  return out;
}

/**
 * Keep only the passages the answer actually cites, renumbered in the order they first appear, and
 * rewrite the answer's [n] markers to match. A marker that points at no passage is removed, so every
 * [n] a reader sees has a source under it.
 */
export function citedOnly(answer, sources) {
  const byN = new Map(sources.map((s) => [s.n, s]));
  const order = [];
  const renumber = (n) => {
    if (!byN.has(n)) return null;
    if (!order.includes(n)) order.push(n);
    return order.indexOf(n) + 1;
  };
  const text = String(answer)
    .replace(/\[(\d{1,2}(?:\s*[,;–-]\s*\d{1,2})*)\]/g, (_m, inner) => {
      const nums = [];
      for (const part of inner.split(/\s*[,;]\s*/)) {
        const range = part.split(/\s*[–-]\s*/).map(Number);
        const [a, b] = range.length === 2 && range[1] >= range[0] && range[1] - range[0] < 10 ? range : [range[0], range[0]];
        for (let n = a; n <= b; n += 1) nums.push(n);
      }
      const kept = [...new Set(nums.map(renumber).filter(Boolean))];
      return kept.length ? kept.map((n) => `[${n}]`).join('') : '';
    })
    .replace(/[ \t]+([.,;:])/g, '$1')
    .replace(/[ \t]{2,}/g, ' ')
    .trim();
  return { answer: text, sources: order.map((n, i) => ({ ...byN.get(n), n: i + 1 })) };
}

function fmt(v) {
  return Number(v).toLocaleString('en-US', { maximumFractionDigits: 2 });
}

export async function answerQuestion({ db, llm, useVector }, { company, question, reportId = null }) {
  let embedding = null;
  if (useVector && llm.embeddingsProvider !== 'none') {
    try {
      [embedding] = (await llm.embed([question], { taskType: 'RETRIEVAL_QUERY' })) || [null];
    } catch (err) {
      console.warn('[ask] embedding failed, falling back to full-text:', err.message);
    }
  }
  const plan = planQuestion(question);
  const passages = await retrieve(db, { companyId: company.id, reportId, question, embedding, useVector, limit: 8, years: plan.years });
  const reports = await db.query(
    `SELECT id, title, fiscal_year, source_url FROM esg.reports WHERE company_id = $1`,
    [company.id],
  );
  const reportById = new Map(reports.map((r) => [r.id, r]));
  const facts = await db.query(`${PUBLIC_SERIES_SQL} LIMIT 120`, [company.id]);
  facts.sort((a, b) => b.fiscal_year - a.fiscal_year || a.metric.localeCompare(b.metric));

  // Figure questions are answered from the sourced series: no LLM, every number already has its page.
  if (plan.intent !== 'narrative' && !reportId) {
    const direct = structuredAnswer(plan, facts, reportById);
    if (direct) return { ...direct, mode: 'structured', plan, claims: direct.answer.split('\n').map((text) => ({ text, verified: true, reason: null })) };
  }

  const sources = passages.map((p, i) => ({
    n: i + 1,
    chunk_id: p.id,
    report_id: p.report_id,
    report_title: reportById.get(p.report_id)?.title || null,
    fiscal_year: reportById.get(p.report_id)?.fiscal_year || null,
    page: p.page,
    excerpt: p.content.length > 900 ? `${p.content.slice(0, 900)}…` : p.content,
  }));

  if (!passages.length && !facts.length) {
    return {
      answer: `GreenOrb has no processed report text for ${company.name} yet. Ingest a sustainability report first.`,
      mode: 'empty',
      sources: [],
      claims: [],
      missing: [{ what: 'Report text', why: 'No report has been read for this company.' }],
    };
  }

  if (!llm.configured) {
    return {
      answer:
        'No LLM provider is configured, so here are the most relevant passages from the reports. ' +
        'Set GROQ_API_KEY (or GEMINI_API_KEY / OLLAMA_BASE_URL) on the API to get written answers.',
      mode: 'extractive',
      sources,
      claims: [],
      missing: [],
    };
  }

  const factLines = facts
    .map(
      (f) =>
        `- ${METRIC_LABELS[f.metric] || f.metric}, FY${f.fiscal_year}: ${fmt(f.value)} ${f.unit}` +
        (f.page ? ` (report #${f.report_id}, page ${f.page})` : ''),
    )
    .join('\n');
  const context = sources
    .map((s) => `[${s.n}] ${s.report_title || 'Report'} (FY${s.fiscal_year ?? '?'}), page ${s.page}:\n${s.excerpt}`)
    .join('\n\n');

  const system =
    `You are GreenOrb, a careful ESG analyst. Answer questions about ${company.name} using ONLY the extracted ` +
    `metrics and report passages provided. Cite passages inline as [n]. If the answer is not in the material, ` +
    `say so plainly. Never invent numbers, years or targets. Keep answers under 200 words. ` +
    `Units: tCO2e = tonnes CO2-equivalent, MWh, m3, t.`;
  const user = `Extracted metrics (primary values):\n${factLines || '(none)'}\n\nReport passages:\n${context || '(none)'}\n\nQuestion: ${question}`;

  const out = await llm.chat({ system, user, maxTokens: 700, temperature: 0.1 });
  // Check the answer against the full passages it cites, drop what has no figure behind it, then keep only the cited passages.
  const full = new Map(passages.map((p, i) => [i + 1, p.content]));
  const checked = verifyAnswer(out.text.trim(), sources.map((s) => ({ ...s, text: full.get(s.n) })), facts.map((f) => f.value).filter((v) => v != null));
  const cited = citedOnly(checked.answer, sources);
  const renumber = new Map(cited.sources.map((s) => [s.chunk_id, s.n]));
  const chunkOf = new Map(sources.map((s) => [s.n, s.chunk_id]));
  const claims = checked.claims.map((c) => ({ ...c, citations: c.citations.map((x) => ({ ...x, n: renumber.get(chunkOf.get(x.n)) ?? null })) }));
  const missing = [];
  if (checked.removed) missing.push({ what: `${checked.removed} statement${checked.removed === 1 ? '' : 's'} removed`, why: 'A figure in it is not printed in the cited passages.' });
  if (/\b(?:not|no|cannot|unable|isn[’']t|aren[’']t|doesn[’']t|does not)\b[^.]{0,60}\b(?:state[ds]?|mention\w*|provid\w*|disclos\w*|found|available|in the (?:material|passages|reports?))/i.test(checked.answer)) {
    missing.push({ what: 'Part of the question', why: 'The retrieved report passages do not cover it.' });
  }
  return {
    answer: cited.answer || 'The retrieved passages do not support a verified answer. Open the sources below, or ask about a specific figure.',
    mode: 'generative', provider: out.provider, model: out.model, latency_ms: out.latencyMs, sources: cited.answer ? cited.sources : sources.slice(0, 4), claims, missing, plan,
  };
}
