/**
 * What a company's reports cover, metric by metric and year by year, and structured integrity checks.
 * Pure functions: no database.
 *
 * Cell states:
 *   reported   a public figure exists
 *   nil        the report prints the metric as "-", "NA" or "Nil"
 *   rejected   a value was read but rejected (not on the page, or by a reviewer)
 *   not_found  nothing was read for that metric and year
 */
const CORE = ['ghg_scope1', 'ghg_scope2', 'ghg_scope3', 'energy_total', 'water_withdrawal', 'water_consumption', 'waste_generated'];
const SCOPE2 = ['ghg_scope2_market', 'ghg_scope2_location', 'ghg_scope2'];
const RANK = { reported: 3, nil: 2, rejected: 1, not_found: 0 };

/**
 * @param publicRows best public row per (metric, fiscal_year): { metric, fiscal_year, value, unit, boundary, report_id, page }
 * @param otherRows  rows that are not public figures: { metric, fiscal_year, value, status, report_id, page }
 * @param catalog    [{ key, label, kind }]
 */
export function buildCoverage(publicRows, otherRows, catalog, { maxYears = 6 } = {}) {
  const cells = new Map();
  const put = (metric, fy, state, extra) => {
    const k = `${metric}|${fy}`;
    const cur = cells.get(k);
    if (!cur || RANK[state] > RANK[cur.state]) cells.set(k, { state, ...extra });
  };
  for (const r of publicRows) put(r.metric, r.fiscal_year, 'reported', { value: r.value, unit: r.unit, report_id: r.report_id, page: r.page });
  for (const r of otherRows) put(r.metric, r.fiscal_year, r.status === 'rejected' ? 'rejected' : r.value == null ? 'nil' : 'rejected', { report_id: r.report_id, page: r.page });
  const all = [...new Set(publicRows.map((r) => r.fiscal_year))].sort((a, b) => a - b);
  const years = all.slice(-maxYears);
  const cell = (metric, fy) => {
    if (metric === 'ghg_scope2') {
      // Scope 2 counts as covered by either method.
      return SCOPE2.map((k) => cells.get(`${k}|${fy}`)).filter(Boolean).sort((a, b) => RANK[b.state] - RANK[a.state])[0] || { state: 'not_found' };
    }
    return cells.get(`${metric}|${fy}`) || { state: 'not_found' };
  };
  const rows = catalog
    .filter((m) => !SCOPE2.includes(m.key) || m.key === 'ghg_scope2')
    .map((m) => ({ key: m.key, label: m.key === 'ghg_scope2' ? 'Scope 2 emissions (either method)' : m.label, kind: m.kind, core: CORE.includes(m.key), cells: years.map((fy) => ({ fiscal_year: fy, ...cell(m.key, fy) })) }))
    .filter((row) => row.core || row.cells.some((c) => c.state !== 'not_found'));
  const completeness = years.map((fy, i) => {
    const core = rows.filter((r) => r.core);
    const reported = core.filter((r) => r.cells[i].state === 'reported').length;
    return { fiscal_year: fy, reported, of: core.length, pct: Math.round((reported / core.length) * 100) };
  });
  return { years, rows, completeness };
}

/**
 * Structured integrity checks over the public series. Each item: { code, severity, fiscal_year, metric, detail, values }.
 * @param byKey metric -> points sorted or unsorted: { fiscal_year, value, unit, boundary }
 * @param restated Map metric -> Set(fiscal years)
 */
export function integrityChecks(byKey, restated = new Map()) {
  const get = (k) => [...(byKey.get(k) || [])].filter((p) => p.value != null).sort((a, b) => a.fiscal_year - b.fiscal_year);
  const out = [];
  // 1. A reported Scope 1 + 2 total that is not the sum of its parts.
  for (const total of get('ghg_scope12_total')) {
    const s1 = get('ghg_scope1').find((p) => p.fiscal_year === total.fiscal_year);
    const s2s = SCOPE2.map((k) => get(k).find((p) => p.fiscal_year === total.fiscal_year)).filter(Boolean);
    if (s1 && s2s.length && s2s.every((s2) => Math.abs(total.value - (s1.value + s2.value)) > 0.02 * total.value)) {
      out.push({ code: 'scope_sum', severity: 'medium', metric: 'ghg_scope12_total', fiscal_year: total.fiscal_year,
        detail: 'The reported Scope 1 + 2 total differs from Scope 1 plus Scope 2 by more than 2%.', values: { total: total.value, scope1: s1.value, scope2: s2s.map((x) => x.value) } });
    }
  }
  for (const [metric] of byKey) {
    const pts = get(metric);
    for (let i = 1; i < pts.length; i += 1) {
      const [a, b] = [pts[i - 1], pts[i]];
      if (b.fiscal_year - a.fiscal_year !== 1) continue;
      const [x, y] = [a.boundary, b.boundary].map((v) => (v ? String(v).toLowerCase() : null));
      // 2. The stated boundary changes between consecutive years.
      if (x && y && x !== y) {
        out.push({ code: 'boundary_switch', severity: 'low', metric, fiscal_year: b.fiscal_year, detail: `FY${a.fiscal_year} is ${x}, FY${b.fiscal_year} is ${y}: the two years are not comparable.`, values: { from: x, to: y } });
        continue;
      }
      // 3. A jump of about 1,000 times usually means a unit or scale was read differently in one year.
      const ratio = a.value > 0 && b.value > 0 ? b.value / a.value : null;
      if (ratio && (ratio >= 500 || ratio <= 1 / 500)) {
        out.push({ code: 'scale_jump', severity: 'medium', metric, fiscal_year: b.fiscal_year, detail: `FY${b.fiscal_year} is ${ratio >= 1 ? Math.round(ratio) : `1/${Math.round(1 / ratio)}`} times FY${a.fiscal_year}: check the unit on both pages.`, values: { from: a.value, to: b.value } });
      }
    }
  }
  // 4. The same year reported differently by two reports.
  for (const [metric, years] of restated) for (const fy of years) out.push({ code: 'restatement', severity: 'low', metric, fiscal_year: fy, detail: `Two reports give figures for FY${fy} that differ by more than 5%.`, values: {} });
  const order = { medium: 0, low: 1 };
  return out.sort((a, b) => order[a.severity] - order[b.severity] || b.fiscal_year - a.fiscal_year || a.metric.localeCompare(b.metric));
}
