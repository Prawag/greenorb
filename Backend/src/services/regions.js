/**
 * Regional totals for the map: companies grouped by country or by state, with the count, the sum and
 * the median of one measure. Pure. A median is only stated for five or more companies.
 */
export const MEASURES = {
  scope12: (p) => (p.scope1 == null && p.scope2 == null ? null : (p.scope1 || 0) + (p.scope2 || 0)),
  scope1: (p) => p.scope1 ?? null,
  scope3: (p) => p.scope3 ?? null,
  intensity: (p) => p.intensity_ghg ?? null,
  disclosure: (p) => p.disclosure_score ?? null,
};
const ADDITIVE = new Set(['scope12', 'scope1', 'scope3']);

function median(sorted) {
  const m = Math.floor(sorted.length / 2);
  return sorted.length % 2 ? sorted[m] : (sorted[m - 1] + sorted[m]) / 2;
}

export function aggregateRegions(points, { by = 'country', measure = 'scope12' } = {}) {
  const candidate = Object.prototype.hasOwnProperty.call(MEASURES, measure) ? MEASURES[measure] : null;
  const get = typeof candidate === 'function' ? candidate : MEASURES.scope12;
  const groups = new Map();
  for (const p of points) {
    if (by === 'state' && !p.hq_state) continue; // a company placed only by country belongs to no state
    const key = by === 'state' ? `${p.country}|${p.hq_state}` : p.country;
    if (!key) continue;
    const g = groups.get(key) || { region: by === 'state' ? p.hq_state : p.country, country: p.country, companies: 0, values: [], assured: 0, open_flags: 0, lat: 0, lng: 0 };
    g.companies += 1;
    const v = get(p);
    if (v != null && Number.isFinite(Number(v))) g.values.push(Number(v));
    if (['limited', 'reasonable'].includes(p.assurance_level)) g.assured += 1;
    g.open_flags += p.open_flags || 0;
    g.lat += p.lat; g.lng += p.lng;
    groups.set(key, g);
  }
  return [...groups.values()].map(({ values, lat, lng, ...g }) => {
    const sorted = values.sort((a, b) => a - b);
    return {
      ...g,
      lat: lat / g.companies, lng: lng / g.companies,
      with_figure: sorted.length,
      sum: ADDITIVE.has(measure) && sorted.length ? sorted.reduce((a, v) => a + v, 0) : null,
      median: sorted.length >= 5 ? median(sorted) : null,
      assured_pct: Math.round((g.assured / g.companies) * 100),
    };
  }).sort((a, b) => (b.sum ?? b.median ?? 0) - (a.sum ?? a.median ?? 0) || b.companies - a.companies || a.region.localeCompare(b.region));
}
