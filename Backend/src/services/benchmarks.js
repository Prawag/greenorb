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

/** "Metals & Mining" and "metals and mining " are one sector. Different names for one sector are put right in the
 *  database (esg.sector_name, migration 022). */
export function sectorKey(name) {
  return String(name || '').toLowerCase().replace(/&/g, ' and ').replace(/[^a-z0-9]+/g, ' ').trim().replace(/\s+/g, ' ');
}

/** The sector a visitor asks for, by the name it has now: an old link can still say "Banking". */
export async function sectorAsked(db, name) {
  if (!name) return null;
  return (await db.one(`SELECT coalesce(esg.sector_name($1), $1) AS sector`, [name])).sector;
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
