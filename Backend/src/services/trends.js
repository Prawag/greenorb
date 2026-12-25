/**
 * Year-on-year change and compound growth for one metric's series. Pure functions: no database.
 *
 * A change is only stated when the two figures are comparable. Otherwise it is null with a reason:
 *   gap                the previous fiscal year has no figure
 *   boundary_changed   one year is standalone and the other consolidated
 *   unit_changed       the two figures are stored in different units
 *   zero_base          the earlier figure is zero, so a percentage has no meaning
 * Shares (percentages) change in percentage points, not per cent.
 */

const round = (v, dp = 2) => (v == null || !Number.isFinite(v) ? null : Math.round(v * 10 ** dp) / 10 ** dp);
const norm = (b) => (b ? String(b).toLowerCase() : null);

/** Two stated boundaries must agree; an unstated one is taken to match its neighbour. */
export function comparable(a, b) {
  const [x, y] = [norm(a.boundary), norm(b.boundary)];
  if (x && y && x !== y) return 'boundary_changed';
  if (a.unit !== b.unit) return 'unit_changed';
  return null;
}

/**
 * @param points rows for ONE metric: { fiscal_year, value, unit, boundary, ... }, any order; rows without a value are kept but never compared
 * @param opts.kind 'share' for percentages
 * @param opts.restated Set of fiscal years whose figure differs between reports
 */
export function buildSeries(points, { kind = 'absolute', restated = new Set() } = {}) {
  const share = kind === 'share';
  const sorted = [...points].sort((a, b) => a.fiscal_year - b.fiscal_year);
  const withValue = sorted.filter((p) => p.value != null);
  const byYear = new Map(withValue.map((p) => [p.fiscal_year, p]));

  const out = sorted.map((p) => {
    const base = { ...p, restated: restated.has(p.fiscal_year), yoy_pct: null, yoy_abs: null, yoy_reason: null };
    if (p.value == null) return base;
    const prev = byYear.get(p.fiscal_year - 1);
    if (!prev) return { ...base, yoy_reason: withValue[0] === p ? null : 'gap' };
    const why = comparable(prev, p);
    if (why) return { ...base, yoy_reason: why };
    const abs = p.value - prev.value;
    if (share) return { ...base, yoy_abs: round(abs) };
    if (prev.value === 0) return { ...base, yoy_abs: round(abs, 4), yoy_reason: 'zero_base' };
    return { ...base, yoy_abs: round(abs, 4), yoy_pct: round((abs / prev.value) * 100) };
  });

  // Compound annual growth between the latest figure and the earliest one comparable with it, two or more years apart.
  let cagr = null;
  let cagrReason = null;
  const last = withValue[withValue.length - 1];
  if (share) cagrReason = 'share';
  else if (!last || withValue.length < 2) cagrReason = 'too_few_years';
  else {
    const first = withValue.find((p) => p !== last && !comparable(p, last) && p.value > 0);
    const years = first ? last.fiscal_year - first.fiscal_year : 0;
    if (!first) cagrReason = withValue.some((p) => p !== last && comparable(p, last)) ? 'boundary_changed' : 'zero_base';
    else if (years < 2) cagrReason = 'too_few_years';
    else if (last.value <= 0) cagrReason = 'zero_base';
    else cagr = { from: first.fiscal_year, to: last.fiscal_year, years, pct: round(((last.value / first.value) ** (1 / years) - 1) * 100) };
  }

  return {
    points: out,
    latest: last ? { fiscal_year: last.fiscal_year, value: last.value, unit: last.unit } : null,
    first_year: withValue[0]?.fiscal_year ?? null,
    years: withValue.length,
    cagr,
    cagr_reason: cagr ? null : cagrReason,
  };
}

/**
 * Intensity per revenue computed from two sourced figures of the same fiscal year: value / revenue.
 * It is always labelled "derived" and carries both sources. Where the report prints its own intensity
 * for that year, `reported` holds it, and the reported figure is the one to show first.
 *
 * India's form states the parent company's turnover in one place and the group's emissions in another, so a turnover
 * is divided by only when one of the intensities the company prints for that year, of any measure, gives it back.
 *
 * @param byKey Map or object: metric key -> points [{ fiscal_year, value, unit, boundary, source }]
 */
const SAME_TURNOVER = 0.05;
const SCOPE2_ORDER = ['ghg_scope2_market', 'ghg_scope2_location', 'ghg_scope2'];
const DERIVED = [
  { key: 'derived_ghg_intensity_revenue', label: 'Scope 1 + 2 per revenue (derived)', unit: 'tCO2e/INR crore', reported: 'intensity_ghg_revenue', of: 'ghg' },
  { key: 'derived_energy_intensity_revenue', label: 'Energy per revenue (derived)', unit: 'MWh/INR crore', reported: 'intensity_energy_revenue', of: ['energy_total'] },
  { key: 'derived_water_intensity_revenue', label: 'Water consumed per revenue (derived)', unit: 'm3/INR crore', reported: 'intensity_water_revenue', of: ['water_consumption'] },
  { key: 'derived_waste_intensity_revenue', label: 'Waste per revenue (derived)', unit: 't/INR crore', reported: 'intensity_waste_revenue', of: ['waste_generated'] },
];

export function deriveIntensity(byKey) {
  const get = (k) => (byKey instanceof Map ? byKey.get(k) : byKey[k]) || [];
  const at = (k, fy) => get(k).find((p) => p.fiscal_year === fy && p.value != null) || null;
  const partsOf = (d, fy) => {
    if (d.of !== 'ghg') return at(d.of[0], fy) ? [at(d.of[0], fy)] : null;
    const total = at('ghg_scope12_total', fy);
    const s1 = at('ghg_scope1', fy);
    const s2 = SCOPE2_ORDER.map((k) => at(k, fy)).find(Boolean);
    return total ? [total] : s1 && s2 ? [s1, s2] : null;
  };
  const sum = (parts) => parts.reduce((a, p) => a + p.value, 0);
  const divided = (fy, rev) => DERIVED.some((d) => {
    const printed = at(d.reported, fy);
    const parts = printed?.value > 0 ? partsOf(d, fy) : null;
    return Boolean(parts) && Math.abs(sum(parts) / printed.value / rev.value - 1) <= SAME_TURNOVER;
  });
  const out = [];
  for (const d of DERIVED) {
    const points = [];
    for (const rev of get('revenue')) {
      const fy = rev.fiscal_year;
      const parts = rev.value > 0 && divided(fy, rev) ? partsOf(d, fy) : null;
      // Revenue is the consolidated or standalone turnover the filing states; a numerator on another stated boundary is not divided by it.
      if (!parts || parts.some((p) => comparable(p, { ...rev, unit: p.unit }))) continue;
      const numerator = sum(parts);
      const reported = at(d.reported, fy);
      points.push({
        fiscal_year: fy,
        value: round(numerator / rev.value, 4),
        unit: d.unit,
        derived: true,
        numerator,
        revenue: rev.value,
        sources: [...parts.map((p) => p.source), rev.source].filter(Boolean),
        reported: reported ? { value: reported.value, source: reported.source } : null,
        // More than three times apart: one of the inputs (usually revenue) or the reported figure was misread.
        mismatch: reported ? reported.value / (numerator / rev.value) > 3 || reported.value / (numerator / rev.value) < 1 / 3 : false,
      });
    }
    if (points.length) out.push({ key: d.key, label: d.label, unit: d.unit, kind: 'derived', ...buildSeries(points, { kind: 'absolute' }) });
  }
  return out;
}
