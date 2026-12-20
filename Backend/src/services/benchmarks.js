/**
 * Peer statistics for one metric within one sector. Pure functions: no database.
 * A benchmark is only stated for five or more companies; below that the answer is "insufficient peers".
 *
 * Decision (20 Dec 2026): benchmarks and summaries are computed live from esg.public_metrics on every
 * request, with no materialized view. Public reads are cached at the CDN for two minutes (app.js,
 * cachePolicy), which covers the cost; a stored copy would keep showing a figure or flag after a
 * reviewer changed it, and would take database space the page text and snapshots need.
 */
export const MIN_PEERS = 5;

/** One spelling per sector: "IT", "Information Technology" and "information technology " are the same peer group. */
const ALIASES = {
  it: 'information technology', 'it services': 'information technology', software: 'information technology',
  fmcg: 'fast moving consumer goods', 'consumer staples': 'fast moving consumer goods',
  'oil and gas': 'oil gas and consumable fuels', 'oil gas': 'oil gas and consumable fuels', energy: 'oil gas and consumable fuels',
  pharma: 'healthcare', pharmaceuticals: 'healthcare', 'health care': 'healthcare',
  banking: 'financial services', banks: 'financial services', financials: 'financial services', nbfc: 'financial services',
  telecom: 'telecommunication', telecommunications: 'telecommunication',
  auto: 'automobile and auto components', automobile: 'automobile and auto components', automobiles: 'automobile and auto components',
  metals: 'metals and mining', mining: 'metals and mining', steel: 'metals and mining',
  cement: 'construction materials', utilities: 'power',
};

export function sectorKey(name) {
  const k = String(name || '').toLowerCase().replace(/&/g, ' and ').replace(/[^a-z0-9]+/g, ' ').trim().replace(/\s+/g, ' ');
  return ALIASES[k] || k;
}

function quantile(sorted, q) {
  const pos = (sorted.length - 1) * q;
  const lo = Math.floor(pos);
  const hi = Math.ceil(pos);
  return sorted[lo] + (sorted[hi] - sorted[lo]) * (pos - lo);
}

/**
 * @param rows [{ slug, name, value, fiscal_year }] one per company
 * @returns { n, insufficient } or { n, median, p25, p75, min, max, companies: rows + rank and percentile (share of peers at or below) }
 */
export function benchmark(rows) {
  const valid = rows.filter((r) => r.value != null && Number.isFinite(Number(r.value))).map((r) => ({ ...r, value: Number(r.value) }));
  const n = valid.length;
  if (n < MIN_PEERS) return { n, insufficient: true, min_peers: MIN_PEERS };
  const sorted = valid.map((r) => r.value).sort((a, b) => a - b);
  const companies = [...valid]
    .sort((a, b) => a.value - b.value || a.name.localeCompare(b.name))
    .map((r, i) => ({ ...r, rank: i + 1, percentile: Math.round((sorted.filter((v) => v <= r.value).length / n) * 100) }));
  return { n, insufficient: false, median: quantile(sorted, 0.5), p25: quantile(sorted, 0.25), p75: quantile(sorted, 0.75), min: sorted[0], max: sorted[n - 1], companies };
}
