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
