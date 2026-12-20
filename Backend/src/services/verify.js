/**
 * Checks a written answer against the material it was given. Pure functions: no LLM, no database.
 *
 * Every sentence becomes a claim. A claim that states a figure is verified only when that figure is
 * printed in a passage the sentence cites, or is one of the sourced metrics handed to the model.
 * Unverified claims are taken out of the answer and returned separately, so nothing a reader sees as
 * fact lacks a page behind it.
 */
const NUMBER = /(?<![\w.,])\d{1,3}(?:[,\u00a0 ]\d{2,3})+(?:\.\d+)?|(?<![\w.,])\d+(?:\.\d+)?/g;

function numbersIn(text) {
  const out = [];
  const clean = String(text)
    .replace(/\[\d{1,2}\]/g, ' ')                         // citation markers
    .replace(/\bscope\s*[-–]?\s*[123]\b/gi, ' ')          // "Scope 1"
    .replace(/\b(?:FY|CY)\s*'?\d{2,4}(?:\s*[-–/]\s*\d{2,4})?/gi, ' ') // "FY2024-25"
    .replace(/\b(?:19|20)\d{2}\s*[-–/]\s*\d{2,4}\b/g, ' ') // "2023-24"
    .replace(/\b(?:19|20)\d{2}\b/g, ' ')                  // years
    .replace(/\b(?:page|p\.|pp\.|report\s*#?|category|cat\.?|principle|section|sdg|gri|isae|iso)\s*\d+(?:[-–.]\d+)*/gi, ' ');
  for (const m of clean.matchAll(NUMBER)) {
    const v = Number(m[0].replace(/[,\u00a0 ]/g, ''));
    if (Number.isFinite(v)) out.push({ raw: m[0], value: v });
  }
  return out;
}

const close = (a, b) => a === b || Math.abs(a - b) <= 0.005 * Math.max(Math.abs(a), Math.abs(b));

function supported(n, haystacks) {
  // Small whole numbers ("3 plants", "2 years") are wording, not figures: only check real quantities.
  if (Number.isInteger(n.value) && n.value < 100) return true;
  return haystacks.some((nums) => nums.some((h) => close(h, n.value)));
}

export function splitClaims(answer) {
  return String(answer).split(/(?<=[.!?])\s+(?=[A-Z0-9“"(])|\n+/).map((s) => s.trim()).filter(Boolean);
}

/**
 * @param answer text with [n] markers
 * @param sources [{ n, report_id, page, text }] text = the full passage
 * @param facts numeric values of the sourced metrics the model was given
 */
export function verifyAnswer(answer, sources, facts = []) {
  const byN = new Map(sources.map((s) => [s.n, s]));
  const sourceNums = new Map(sources.map((s) => [s.n, numbersIn(s.text || '').map((x) => x.value)]));
  const claims = splitClaims(answer).map((text) => {
    const cited = [...new Set([...text.matchAll(/\[(\d{1,2})\]/g)].map((m) => Number(m[1])))].filter((n) => byN.has(n));
    const numbers = numbersIn(text);
    const haystacks = [...cited.map((n) => sourceNums.get(n)), facts];
    const bad = numbers.filter((n) => !supported(n, haystacks));
    const reason = bad.length ? 'figure_not_in_sources' : null;
    return { text, citations: cited.map((n) => ({ n, report_id: byN.get(n).report_id, page: byN.get(n).page })), verified: !bad.length, reason,
      ...(bad.length ? { unverified_figures: bad.map((b) => b.raw) } : {}) };
  });
  const kept = claims.filter((c) => c.verified);
  return { answer: kept.map((c) => c.text).join(' '), claims, removed: claims.filter((c) => !c.verified).length };
}
