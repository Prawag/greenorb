/**
 * Integration tests against a real Postgres. Set TEST_DATABASE_URL (the schema `esg` is dropped
 * and recreated). Skipped when it is not set.
 */
import { afterAll, beforeAll, describe, expect, it } from 'vitest';
import request from 'supertest';
import { loadConfig } from '../src/config.js';
import { createDb } from '../src/db.js';
import { hasVectorColumn, migrate } from '../src/migrate.js';
import { createLlm } from '../src/services/llm.js';
import { cachePolicy, createApp } from '../src/app.js';
import { csvCell } from '../src/routes/companies.js';
import { redactPaths } from '../src/redact.js';
import { checkPublicUrl } from '../src/routes/ingest.js';
import { joinPassages } from '../src/routes/reports.js';
import { balance, citedOnly, retrieve, toOrQuery } from '../src/services/ask.js';
import { benchmark, sectorKey } from '../src/services/benchmarks.js';
import { planQuestion, structuredAnswer } from '../src/services/askPlan.js';
import { checkCompanyCitations, comparisonAnswer } from '../src/services/askCompare.js';
import { verifyAnswer } from '../src/services/verify.js';
import { aggregateRegions } from '../src/services/regions.js';
import { buildCoverage, integrityChecks } from '../src/services/coverage.js';
import { buildSeries, deriveIntensity } from '../src/services/trends.js';
import { nameKey, slugify } from '../src/http.js';
import { checked } from './helpers.js';

const url = checked(process.env.TEST_DATABASE_URL);
const TOKEN = 'test-reviewer-token-0123456789';
const auth = { authorization: `Bearer ${TOKEN}` };
const PDF = Buffer.from('%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF');

describe('pure helpers', () => {
  it('slugifies and normalises company names', () => {
    expect(slugify('Tata Steel Ltd.')).toBe('tata-steel-ltd');
    expect(nameKey('TATA STEEL LIMITED')).toBe(nameKey('Tata Steel Ltd.'));
    expect(slugify('Procter & Gamble')).toBe('procter-and-gamble');
  });
  it('blocks private and malformed URLs', () => {
    expect(checkPublicUrl('https://example.com/r.pdf')).toBeNull();
    for (const bad of ['http://localhost/a.pdf', 'http://127.0.0.1/a', 'http://10.0.0.5/a', 'http://169.254.169.254/latest', 'file:///etc/passwd', 'http://user:pw@example.com/', 'http://intranet/a', 'http://[::1]/a']) {
      expect(checkPublicUrl(bad)).not.toBeNull();
    }
  });
});

describe('cache headers', () => {
  const run = (method, path, headers = {}) => {
    const set = {};
    const req = { method, path, get: (h) => headers[h.toLowerCase()] };
    const res = { set: (k, v) => { set[k] = v; } };
    cachePolicy(req, res, () => {});
    return set['Cache-Control'];
  };
  it('lets the CDN keep public reads and never stores private or failed ones', () => {
    expect(run('GET', '/globe')).toMatch(/s-maxage=\d+, stale-while-revalidate/);
    expect(run('GET', '/flags')).toMatch(/s-maxage=30/);
    expect(run('GET', '/globe', { authorization: 'Bearer x' })).toBe('private, no-store');
    expect(run('GET', '/auth/check')).toBe('private, no-store');
    expect(run('GET', '/jobs/3')).toBe('private, no-store');
    expect(run('POST', '/ask')).toBe('no-store');
  });
});

describe('exports and redaction', () => {
  it('writes safe CSV cells', () => {
    expect(csvCell('Tata Steel Ltd')).toBe('Tata Steel Ltd');
    expect(csvCell('Steel, wire "rods"')).toBe('"Steel, wire ""rods"""');
    expect(csvCell('=HYPERLINK("http://x")')).toBe(`"'=HYPERLINK(""http://x"")"`);
    expect(csvCell(-12.5)).toBe('-12.5');
    expect(csvCell(null)).toBe('');
  });
  it('keeps only file names from local paths', () => {
    expect(redactPaths('Registered local file C:\\Users\\someone\\Desktop\\GreenOrb\\Backend\\downloaded_reports\\tata_2024.pdf'))
      .toBe('Registered local file tata_2024.pdf');
    expect(redactPaths({ logs: [{ message: 'read /home/runner/work/x/report.pdf ok' }] })).toEqual({ logs: [{ message: 'read report.pdf ok' }] });
    expect(redactPaths('https://www.ril.com/sites/default/files/r.pdf')).toBe('https://www.ril.com/sites/default/files/r.pdf');
  });
});

describe('trends', () => {
  const pt = (fy, value, extra = {}) => ({ fiscal_year: fy, value, unit: 'tCO2e', boundary: null, ...extra });
  it('computes year-on-year change and compound growth', () => {
    const s = buildSeries([pt(2024, 121), pt(2022, 100), pt(2023, 110)]);
    expect(s.points.map((p) => [p.fiscal_year, p.yoy_pct, p.yoy_reason])).toEqual([[2022, null, null], [2023, 10, null], [2024, 10, null]]);
    expect(s.cagr).toEqual({ from: 2022, to: 2024, years: 2, pct: 10 });
    expect(s.latest).toEqual({ fiscal_year: 2024, value: 121, unit: 'tCO2e' });
  });
  it('gives a reason instead of a number when years are not comparable', () => {
    const gap = buildSeries([pt(2021, 100), pt(2023, 90), pt(2024, 81)]);
    expect(gap.points.map((p) => p.yoy_reason)).toEqual([null, 'gap', null]);
    expect(gap.cagr.pct).toBeCloseTo(-6.78, 2);
    const boundary = buildSeries([pt(2023, 100, { boundary: 'standalone' }), pt(2024, 300, { boundary: 'Consolidated' })]);
    expect(boundary.points[1]).toMatchObject({ yoy_pct: null, yoy_reason: 'boundary_changed' });
    expect(boundary.cagr_reason).toBe('boundary_changed');
    expect(buildSeries([pt(2023, 100, { boundary: 'consolidated' }), pt(2024, 110)]).points[1].yoy_pct).toBe(10);
    expect(buildSeries([pt(2023, 0), pt(2024, 50)]).points[1]).toMatchObject({ yoy_pct: null, yoy_reason: 'zero_base', yoy_abs: 50 });
    expect(buildSeries([pt(2023, 100), pt(2024, 110)]).cagr_reason).toBe('too_few_years');
    expect(buildSeries([pt(2023, 1, { unit: 't' }), pt(2024, 2)]).points[1].yoy_reason).toBe('unit_changed');
  });
  it('treats shares as percentage points and keeps nil rows out of the maths', () => {
    const share = buildSeries([pt(2023, 20, { unit: '%' }), pt(2024, 26.5, { unit: '%' })], { kind: 'share' });
    expect(share.points[1]).toMatchObject({ yoy_pct: null, yoy_abs: 6.5 });
    expect(share.cagr_reason).toBe('share');
    const nil = buildSeries([pt(2022, 100), pt(2023, null), pt(2024, 144)], { restated: new Set([2024]) });
    expect(nil.points.map((p) => [p.yoy_pct, p.yoy_reason, p.restated])).toEqual([[null, null, false], [null, null, false], [null, 'gap', true]]);
    expect(nil.cagr).toEqual({ from: 2022, to: 2024, years: 2, pct: 20 });
    expect(buildSeries([]).latest).toBeNull();
  });
});

describe('ask across companies', () => {
  const f = (id, metric, fy, value, page, extra = {}) => ({ id, metric, fiscal_year: fy, value, unit: 'tCO2e', boundary: null, report_id: id * 10, page, quote: `q${id}`, ...extra });
  const cos = [
    { slug: 'alpha', name: 'Alpha Steel Ltd', facts: [f(1, 'ghg_scope1', 2024, 900, 11), f(2, 'ghg_scope1', 2025, 1000, 12), f(3, 'ghg_scope2_market', 2025, 300, 12)] },
    { slug: 'beta', name: 'Beta Metals Limited', facts: [f(4, 'ghg_scope1', 2024, 5000, 40), f(5, 'ghg_scope2_location', 2024, 700, 41)] },
    { slug: 'gamma', name: 'Gamma Alloys', facts: [f(6, 'energy_total', 2025, 10, 5, { unit: 'MWh' })] },
  ];
  it('ranks each company on its own sourced figure and says what is missing', () => {
    const a = comparisonAnswer(planQuestion('Compare scope 1 emissions'), cos);
    expect(a.answer).toBe('Scope 1 emissions, latest year reported:\n1. Beta Metals Limited: FY2024 5,000 tCO2e [2]\n2. Alpha Steel Ltd: FY2025 1,000 tCO2e (+11.11% on FY2024) [1]');
    expect(a.sources.map((s) => [s.n, s.company_slug, s.page])).toEqual([[1, 'alpha', 12], [2, 'beta', 40]]);
    expect(a.rows.every((r) => a.sources.find((s) => s.n === r.n).company_slug === r.company.slug)).toBe(true);
    expect(a.missing).toEqual([{ company: 'Gamma Alloys', what: 'Scope 1 emissions', why: expect.any(String) }]);
    expect(a.notes[0]).toContain('latest years differ');
  });
  it('compares one named year and flags different Scope 2 methods', () => {
    const y = comparisonAnswer(planQuestion('Scope 1 emissions in FY2024?'), cos);
    expect(y.rows.map((r) => [r.company.slug, r.fiscal_year, r.value])).toEqual([['beta', 2024, 5000], ['alpha', 2024, 900]]);
    const s2 = comparisonAnswer(planQuestion('Compare scope 2 emissions'), cos);
    expect(s2.rows.map((r) => r.metric)).toEqual(['ghg_scope2_location', 'ghg_scope2_market']);
    expect(s2.notes.join(' ')).toContain('different methods');
    expect(comparisonAnswer(planQuestion('Compare waste generated'), cos)).toBeNull();
  });
  it('rejects a sentence about a company that cites only another company', () => {
    const sources = [{ n: 1, company_slug: 'alpha' }, { n: 2, company_slug: 'beta' }];
    const claim = (text, ns) => ({ text, verified: true, reason: null, citations: ns.map((n) => ({ n })) });
    const out = checkCompanyCitations([
      claim('Alpha Steel has limited assurance from DNV [1].', [1]),
      claim('Beta Metals has no assurance statement [1].', [1]),
      claim('Alpha Steel and Beta Metals both report under BRSR [1][2].', [1, 2]),
      claim('Neither sets an interim target.', []),
    ], sources, cos);
    expect(out.map((c) => c.verified)).toEqual([true, false, true, true]);
    expect(out[1]).toMatchObject({ reason: 'citation_not_from_company', companies_without_source: ['Beta Metals Limited'] });
  });
});

describe('ask retrieval', () => {
  it('adds synonyms to the search terms', () => {
    const q = toOrQuery('Who assured the GHG data and what is the net-zero target?').split(' | ');
    expect(q).toEqual(expect.arrayContaining(['assurance', 'verified', 'greenhouse', 'emissions', 'goal', 'net', 'zero']));
    expect(q).not.toContain('netzero');
    expect(toOrQuery('the and of')).toBe('');
  });
  it('takes passages from each report in turn, years asked about first', () => {
    const p = (id, report, fy, score) => ({ id, report_id: report, fiscal_year: fy, score });
    const all = [p(1, 10, 2025, 9), p(2, 10, 2025, 8), p(3, 10, 2025, 7), p(4, 11, 2024, 6), p(5, 12, 2023, 5), p(6, 11, 2024, 4)];
    expect(balance(all, 4).map((x) => x.id)).toEqual([1, 4, 5, 2]);
    expect(balance(all, 3, [2023]).map((x) => x.id)).toEqual([5, 1, 4]);
    expect(balance([], 8)).toEqual([]);
  });
});

describe('ask planning and verification', () => {
  it('reads metrics, years and intent from a question', () => {
    expect(planQuestion('What were Scope 1 and Scope 2 emissions in FY2023-24?')).toMatchObject({ years: [2024], intent: 'value' });
    expect(planQuestion('What were Scope 1 and Scope 2 emissions in FY2023-24?').metrics).toEqual(expect.arrayContaining(['ghg_scope1', 'ghg_scope2', 'ghg_scope12_total']));
    expect(planQuestion('How has water consumption changed since 2021?')).toMatchObject({ metrics: ['water_consumption', 'water_withdrawal'], years: [2021], intent: 'trend' });
    expect(planQuestion('How much renewable energy is used?').metrics).toEqual(['energy_renewable_pct', 'electricity_renewable_pct']);
    expect(planQuestion('What share of its electricity is renewable?').metrics[0]).toBe('electricity_renewable_pct');
    expect(planQuestion('What climate targets are set?').intent).toBe('narrative');
    expect(planQuestion('Who assured the emissions data?').intent).toBe('narrative');
    expect(planQuestion('Why did Scope 1 rise?').intent).toBe('narrative');
    expect(planQuestion('Revenue in FY25 and FY 24').years).toEqual([2024, 2025]);
  });
  const fact = (metric, fy, value, page = 12, extra = {}) => ({ id: fy, metric, fiscal_year: fy, value, unit: 'tCO2e', boundary: null, report_id: 7, page, quote: `q${fy}`, ...extra });
  it('builds a figure answer with sources, changes and what is missing', () => {
    const facts = [fact('ghg_scope1', 2023, 1000), fact('ghg_scope1', 2024, 1100), fact('ghg_scope1', 2025, 990, 14)];
    const a = structuredAnswer(planQuestion('How have scope 1 and scope 3 emissions changed?'), facts);
    expect(a.answer).toBe('Scope 1 emissions: FY2025 990 tCO2e (-10% on FY2024) [1]; FY2024 1,100 tCO2e (+10% on FY2023) [2]; FY2023 1,000 tCO2e [2]. Compound change FY2023 to FY2025: -0.5% a year.');
    expect(a.sources.map((s) => [s.n, s.page])).toEqual([[1, 14], [2, 12]]);
    expect(a.missing).toEqual([{ what: 'Scope 3 emissions', why: expect.any(String) }]);
    const year = structuredAnswer(planQuestion('Scope 1 emissions in FY2024 and FY2020?'), facts);
    expect(year.figures.map((f) => f.fiscal_year)).toEqual([2024]);
    expect(year.missing[0].what).toBe('Scope 1 emissions, FY2020');
    expect(structuredAnswer(planQuestion('Total waste?'), facts)).toBeNull();
  });
  it('removes statements whose figures are not in the cited passages', () => {
    const sources = [{ n: 1, report_id: 7, page: 17, text: 'Total Scope 1 emissions were 8,56,434 tCO2e in FY 2023-24, down from 9,01,200.' },
      { n: 2, report_id: 7, page: 30, text: 'We aim for net zero by 2040 and have 3 solar plants of 45.5 MW.' }];
    const v = verifyAnswer('Scope 1 was 856,434 tCO2e in FY2024 [1]. It fell from 950,000 tCO2e [1]. Net zero is targeted for 2040, with 45.5 MW of solar at 3 plants [2]. Energy use was 12,000 MWh.', sources, [12000]);
    expect(v.claims.map((c) => c.verified)).toEqual([true, false, true, true]);
    expect(v.claims[1]).toMatchObject({ reason: 'figure_not_in_sources', unverified_figures: ['950,000'] });
    expect(v.removed).toBe(1);
    expect(v.answer).not.toContain('950,000');
    expect(verifyAnswer('The reports do not state this.', sources).claims[0].verified).toBe(true);
    expect(verifyAnswer('Emissions were 77,000 tCO2e.', sources).answer).toBe('');
  });
});

describe('coverage and integrity checks', () => {
  const CAT = [['ghg_scope1', 'absolute'], ['ghg_scope2_location', 'absolute'], ['ghg_scope2_market', 'absolute'], ['ghg_scope2', 'absolute'], ['ghg_scope3', 'absolute'],
    ['energy_total', 'absolute'], ['water_withdrawal', 'absolute'], ['water_consumption', 'absolute'], ['waste_generated', 'absolute'], ['revenue', 'denominator']]
    .map(([key, kind]) => ({ key, label: key, kind }));
  const pub = (metric, fy, value, extra = {}) => ({ metric, fiscal_year: fy, value, unit: 'tCO2e', boundary: null, report_id: 1, page: 5, ...extra });
  it('states what each year covers', () => {
    const c = buildCoverage(
      [pub('ghg_scope1', 2024, 100), pub('ghg_scope1', 2025, 110), pub('ghg_scope2_market', 2025, 40), pub('energy_total', 2025, 9)],
      [{ metric: 'ghg_scope3', fiscal_year: 2025, value: null, status: 'extracted', report_id: 1, page: 6 },
        { metric: 'waste_generated', fiscal_year: 2025, value: 7, status: 'rejected', report_id: 1, page: 7 },
        { metric: 'ghg_scope1', fiscal_year: 2025, value: 999, status: 'rejected', report_id: 1, page: 8 }],
      CAT,
    );
    expect(c.years).toEqual([2024, 2025]);
    const state = (k) => c.rows.find((r) => r.key === k).cells.map((x) => x.state);
    expect(state('ghg_scope1')).toEqual(['reported', 'reported']);
    expect(state('ghg_scope2')).toEqual(['not_found', 'reported']); // either method counts
    expect(state('ghg_scope3')).toEqual(['not_found', 'nil']);
    expect(state('waste_generated')).toEqual(['not_found', 'rejected']);
    expect(c.rows.find((r) => r.key === 'revenue')).toBeUndefined(); // optional rows appear only when read
    expect(c.rows.find((r) => r.key === 'ghg_scope2_market')).toBeUndefined();
    expect(c.completeness).toEqual([{ fiscal_year: 2024, reported: 1, of: 7, pct: 14 }, { fiscal_year: 2025, reported: 3, of: 7, pct: 43 }]);
  });
  it('finds sums that do not add up, boundary switches, scale jumps and restatements', () => {
    const byKey = new Map([
      ['ghg_scope1', [pub('ghg_scope1', 2024, 100), pub('ghg_scope1', 2025, 100)]],
      ['ghg_scope2', [pub('ghg_scope2', 2025, 50)]],
      ['ghg_scope12_total', [pub('ghg_scope12_total', 2025, 400)]],
      ['water_withdrawal', [pub('water_withdrawal', 2024, 12.5), pub('water_withdrawal', 2025, 1250000)]],
      ['energy_total', [pub('energy_total', 2024, 10, { boundary: 'standalone' }), pub('energy_total', 2025, 90, { boundary: 'consolidated' })]],
    ]);
    const checks = integrityChecks(byKey, new Map([['ghg_scope3', new Set([2023])]]));
    expect(checks.map((c) => [c.code, c.metric, c.fiscal_year])).toEqual([
      ['scope_sum', 'ghg_scope12_total', 2025], ['scale_jump', 'water_withdrawal', 2025], ['boundary_switch', 'energy_total', 2025], ['restatement', 'ghg_scope3', 2023]]);
    expect(integrityChecks(new Map([['ghg_scope1', [pub('ghg_scope1', 2024, 100), pub('ghg_scope1', 2025, 140)]]]))).toEqual([]);
  });
});

describe('map regions', () => {
  const p = (country, state, s1, s2, extra = {}) => ({ country, hq_state: state, scope1: s1, scope2: s2, lat: 10, lng: 20, open_flags: 1, ...extra });
  it('sums emissions, gives a median only for five or more, and leaves country-only companies out of states', () => {
    const pts = [p('India', 'Maharashtra', 100, 50), p('India', 'Maharashtra', 300, null, { assurance_level: 'limited' }), p('India', null, 1000, 0), p('Japan', null, null, null)];
    const byCountry = aggregateRegions(pts);
    expect(byCountry[0]).toMatchObject({ region: 'India', companies: 3, with_figure: 3, sum: 1450, median: null, assured_pct: 33, open_flags: 3 });
    expect(byCountry[1]).toMatchObject({ region: 'Japan', companies: 1, with_figure: 0, sum: null });
    expect(aggregateRegions(pts, { by: 'state' })).toEqual([expect.objectContaining({ region: 'Maharashtra', country: 'India', companies: 2, sum: 450 })]);
    const five = Array.from({ length: 5 }, (_, i) => p('India', 'Gujarat', 0, 0, { intensity_ghg: (i + 1) * 10 }));
    expect(aggregateRegions(five, { by: 'state', measure: 'intensity' })[0]).toMatchObject({ median: 30, sum: null });
  });
});

describe('benchmarks', () => {
  const row = (name, value) => ({ slug: name.toLowerCase(), name, value, fiscal_year: 2025 });
  it('needs five peers and reports quartiles, rank and percentile', () => {
    expect(benchmark([row('A', 1), row('B', 2), row('C', 3), row('D', 4)])).toEqual({ n: 4, insufficient: true, min_peers: 5 });
    const b = benchmark([row('E', 50), row('A', 10), row('C', 30), row('B', 20), row('D', 40), row('Nil', null)]);
    expect(b).toMatchObject({ n: 5, insufficient: false, median: 30, p25: 20, p75: 40, min: 10, max: 50 });
    expect(b.companies.map((c) => [c.name, c.rank, c.percentile])).toEqual([['A', 1, 20], ['B', 2, 40], ['C', 3, 60], ['D', 4, 80], ['E', 5, 100]]);
  });
  it('groups spellings of one sector', () => {
    expect(sectorKey('Metals & Mining')).toBe(sectorKey('metals and mining '));
    expect(sectorKey('Oil, Gas & Consumable Fuels')).toBe(sectorKey('Oil Gas and Consumable Fuels'));
    expect(sectorKey('Chemicals')).not.toBe(sectorKey('Power'));
  });
});

describe('derived intensity', () => {
  const p = (fy, value, unit, n, boundary = null) => ({ fiscal_year: fy, value, unit, boundary, source: { report_id: 1, page: n, quote: 'q' } });
  it('divides sourced figures by sourced revenue of the same year and keeps both sources', () => {
    const out = deriveIntensity({
      revenue: [p(2024, 1000, 'INR crore', 3), p(2025, 1250, 'INR crore', 3)],
      ghg_scope1: [p(2024, 8000, 'tCO2e', 40), p(2025, 9000, 'tCO2e', 40)],
      ghg_scope2_location: [p(2025, 1500, 'tCO2e', 40)],
      ghg_scope2_market: [p(2025, 1000, 'tCO2e', 40)],
      energy_total: [p(2025, 50000, 'MWh', 38)],
      intensity_ghg_revenue: [p(2025, 8.1, 'tCO2e/INR crore', 40)],
    });
    const ghg = out.find((d) => d.key === 'derived_ghg_intensity_revenue');
    expect(ghg.points).toHaveLength(1); // 2024 has no Scope 2, so no Scope 1 + 2 intensity
    expect(ghg.points[0]).toMatchObject({ fiscal_year: 2025, value: 8, derived: true, numerator: 10000, revenue: 1250, reported: { value: 8.1 }, mismatch: false });
    expect(ghg.points[0].sources.map((s) => s.page)).toEqual([40, 40, 3]);
    expect(out.find((d) => d.key === 'derived_energy_intensity_revenue').points[0].value).toBe(40);
    expect(out.find((d) => d.key === 'derived_water_intensity_revenue')).toBeUndefined();
  });
  it('prefers a reported Scope 1 + 2 total and refuses mismatched boundaries or missing revenue', () => {
    const tata = deriveIntensity({ revenue: [p(2025, 2024, 'INR crore', 8)], ghg_scope12_total: [p(2025, 84000000, 'tCO2e', 48)], intensity_ghg_revenue: [p(2025, 400, 'tCO2e/INR crore', 48)] });
    expect(tata).toEqual([]); // revenue misread as 2,024 crore: the company's own intensity does not give it back
    const own = { intensity_energy_revenue: [p(2025, 40, 'MWh/INR crore', 9)], energy_total: [p(2025, 4010, 'MWh', 9)] };
    const total = deriveIntensity({ ...own, revenue: [p(2025, 100, 'INR crore', 3)], ghg_scope12_total: [p(2025, 500, 'tCO2e', 9)], ghg_scope1: [p(2025, 1, 'tCO2e', 9)] });
    expect(total[0].points[0].value).toBe(5);
    expect(deriveIntensity({ ...own, revenue: [p(2025, 100, 'INR crore', 3, 'standalone')], waste_generated: [p(2025, 50, 't', 9, 'consolidated')] }).find((d) => d.key.includes('waste'))).toBeUndefined();
    // DLF's form: the parent's turnover of 3,243 crore, and emissions the company itself divides by the group's 6,375.
    expect(deriveIntensity({ revenue: [p(2024, 3242.58, 'INR crore', 8)], ghg_scope12_total: [p(2024, 357016, 'tCO2e', 40)], intensity_ghg_revenue: [p(2024, 56, 'tCO2e/INR crore', 40)], waste_generated: [p(2024, 244362, 't', 41)] })).toEqual([]);
    // Nothing the company prints says what it divides by.
    expect(deriveIntensity({ revenue: [p(2025, 100, 'INR crore', 3)], ghg_scope12_total: [p(2025, 500, 'tCO2e', 9)] })).toEqual([]);
    expect(deriveIntensity({ ghg_scope12_total: [p(2025, 500, 'tCO2e', 9)] })).toEqual([]);
    expect(deriveIntensity({ revenue: [p(2025, 0, 'INR crore', 3)], waste_generated: [p(2025, 50, 't', 9)] })).toEqual([]);
  });
});

describe('ask citations', () => {
  const src = (n, page) => ({ n, chunk_id: 100 + n, report_id: 1, page, excerpt: `passage ${n}` });
  const sources = [1, 2, 3, 4, 5, 6, 7, 8].map((n) => src(n, 10 + n));
  it('returns only cited passages, renumbered in order of appearance', () => {
    const out = citedOnly('Scope 1 fell [7]. Targets are set [2][7], see also [3, 8].', sources);
    expect(out.answer).toBe('Scope 1 fell [1]. Targets are set [2][1], see also [3][4].');
    expect(out.sources.map((s) => [s.n, s.page])).toEqual([[1, 17], [2, 12], [3, 13], [4, 18]]);
  });
  it('drops markers that point at no passage and keeps every shown marker resolvable', () => {
    const out = citedOnly('Net zero by 2040 [9]. Assured by DNV [1] [12].', sources);
    expect(out.answer).toBe('Net zero by 2040. Assured by DNV [1].');
    expect(out.sources).toHaveLength(1);
    for (const m of out.answer.matchAll(/\[(\d+)\]/g)) expect(out.sources.some((s) => s.n === Number(m[1]))).toBe(true);
  });
  it('expands ranges and returns no sources for an uncited answer', () => {
    expect(citedOnly('Stated on [1-3].', sources).sources).toHaveLength(3);
    expect(citedOnly('The reports do not say.', sources)).toEqual({ answer: 'The reports do not say.', sources: [] });
  });
});

describe('page text', () => {
  it('stitches overlapping passages back into one page', () => {
    const page = Array.from({ length: 40 }, (_, i) => `Row ${i}: Scope 1 emissions were ${(i * 7919) % 100003} tCO2e.`).join(' ');
    const parts = [page.slice(0, 900), page.slice(750, 1650)];
    expect(joinPassages(parts)).toBe(page.slice(0, 1650).trim());
    expect(joinPassages(['alpha beta', 'gamma delta'])).toBe('alpha beta\ngamma delta');
    expect(joinPassages([])).toBe('');
  });
});

describe.skipIf(!url)('API (Postgres)', () => {
  let db;
  let app;
  let llmCalls = 0;

  beforeAll(async () => {
    const config = loadConfig({ CACHE_TTL_MS: '0', DATABASE_URL: url, ADMIN_TOKEN: TOKEN, NODE_ENV: 'test', GROQ_API_KEY: 'k', RATE_LIMIT_PER_MIN: '10000', ASK_RATE_LIMIT_PER_MIN: '1000' });
    db = createDb(config);
    await db.query('DROP SCHEMA IF EXISTS esg CASCADE');
    await migrate(db, { log: () => {} });
    const fakeFetch = async () => {
      llmCalls++;
      return new Response(JSON.stringify({ choices: [{ message: { content: 'Scope 1 was 856,434 tCO2e in FY2024 [1].' } }] }), { status: 200 });
    };
    const llm = createLlm(config, { fetchImpl: fakeFetch });
    app = createApp({ db, config, llm, features: { vector: await hasVectorColumn(db) } });
  });
  afterAll(async () => db && db.close());

  it('reports health', async () => {
    const r = await request(app).get('/api/health');
    expect(r.status).toBe(200);
    expect(r.body.database).toBe(true);
    expect(r.body.features.reviewer_enabled).toBe(true);
  });

  it('requires a reviewer token to ingest', async () => {
    const r = await request(app).post('/api/ingest').field('company_name', 'Acme').field('url', 'https://example.com/a.pdf');
    expect(r.status).toBe(401);
  });

  it('rejects private URLs and non-PDF uploads', async () => {
    const a = await request(app).post('/api/ingest').set(auth).field('company_name', 'Acme').field('url', 'http://127.0.0.1/a.pdf');
    expect(a.status).toBe(400);
    const b = await request(app).post('/api/ingest').set(auth).field('company_name', 'Acme').attach('file', Buffer.from('hello'), 'x.pdf');
    expect(b.status).toBe(415);
  });

  let reportId;
  let companySlug;
  it('queues an uploaded PDF and de-duplicates resubmissions', async () => {
    const r = await request(app).post('/api/ingest').set(auth).field('company_name', 'Atul Ltd.').field('country', 'IN').attach('file', PDF, 'atul.pdf');
    expect(r.status).toBe(202);
    expect(r.body.company.slug).toBe('atul-ltd');
    reportId = r.body.report_id;
    companySlug = r.body.company.slug;
    expect((await request(app).get(`/api/jobs/${r.body.job_id}`)).status).toBe(401);
    const job = await request(app).get(`/api/jobs/${r.body.job_id}`).set(auth);
    expect(job.body.status).toBe('queued');
    const again = await request(app).post('/api/ingest').set(auth).field('company_name', 'ATUL LIMITED').attach('file', PDF, 'again.pdf');
    expect(again.status).toBe(200);
    expect(again.body.duplicate).toBe(true);
    expect(again.body.report_id).toBe(reportId);
    const company = await request(app).get(`/api/companies/${companySlug}`);
    expect(company.body.company.country).toBe('India');
  });

  it('serves the stored PDF for citations', async () => {
    const r = await request(app).get(`/api/reports/${reportId}/file`);
    expect(r.status).toBe(200);
    expect(r.headers['content-type']).toContain('application/pdf');
  });

  it('exposes metrics, primaries and the disclosure score', async () => {
    const c = await db.one(`SELECT id FROM esg.companies WHERE slug = $1`, [companySlug]);
    await db.query(`UPDATE esg.reports SET status = 'processed', fiscal_year = 2024, assurance_level = 'limited' WHERE id = $1`, [reportId]);
    await db.query(
      `INSERT INTO esg.metrics (company_id, report_id, metric, fiscal_year, value, unit, raw_value, page, quote, method, confidence, grounded)
       VALUES ($1,$2,'ghg_scope1',2024,856434,'tCO2e','8,56,434',17,'Total Scope 1 emissions | tCO2e | 8,56,434','table',0.87,true),
              ($1,$2,'ghg_scope1',2024,900000,'tCO2e','9,00,000',18,'alt','llm',0.6,true),
              ($1,$2,'ghg_scope2',2024,83179,'tCO2e','83,179',17,'Total Scope 2 emissions','table',0.87,true)`,
      [c.id, reportId],
    );
    await db.query(`INSERT INTO esg.chunks (report_id, company_id, page, content) VALUES ($1,$2,17,'Total Scope 1 emissions were 8,56,434 tCO2e in FY 2023-24 from fuel combustion.')`, [reportId, c.id]);
    await db.query(`SELECT esg.recompute_primary($1)`, [c.id]);
    const list = await request(app).get('/api/companies?q=atul');
    expect(list.body.total).toBe(1);
    expect(list.body.data[0].scope1).toBe(856000);      // a list gives its size; the exact figure is on the company's page
    expect(list.body.data[0].disclosure_score).toBe(20 + 20 + 10);
    const detail = await request(app).get(`/api/companies/${companySlug}`);
    const s1 = detail.body.metrics.find((m) => m.key === 'ghg_scope1');
    expect(s1.points).toHaveLength(1);
    expect(s1.points[0].page).toBe(17);
  });

  it('lets a reviewer verify a value, which then becomes primary', async () => {
    const alt = await db.one(`SELECT id FROM esg.metrics WHERE value = 900000`);
    const denied = await request(app).patch(`/api/metrics/${alt.id}`).send({ status: 'verified' });
    expect(denied.status).toBe(401);
    const ok = await request(app).patch(`/api/metrics/${alt.id}`).set(auth).send({ status: 'verified', note: 'checked p.18' });
    expect(ok.status).toBe(200);
    const list = await request(app).get('/api/companies?q=atul');
    expect(list.body.data[0].scope1).toBe(900000);
    const log = await db.one(`SELECT count(*) AS n FROM esg.audit_log WHERE entity = 'metric'`);
    expect(log.n).toBe(1);
  });

  it('reviews flags', async () => {
    const c = await db.one(`SELECT id FROM esg.companies WHERE slug = $1`, [companySlug]);
    const f = await db.one(
      `INSERT INTO esg.flags (company_id, report_id, code, severity, title, rules_version) VALUES ($1,$2,'YOY_SWING','medium','x',6) RETURNING id`,
      [c.id, reportId],
    );
    const open = await request(app).get('/api/flags');
    expect(open.body.total).toBe(1);
    const r = await request(app).post(`/api/flags/${f.id}/review`).set(auth).send({ status: 'dismissed', note: 'boundary change, note on p.40' });
    expect(r.status).toBe(200);
    expect((await request(app).get('/api/flags')).body.total).toBe(0);
  });

  it('shows as flags only checked signals about the company', async () => {
    const c = await db.one(`SELECT id FROM esg.companies WHERE slug = $1`, [companySlug]);
    const add = (code, severity, version) => db.one(
      `INSERT INTO esg.flags (company_id, report_id, code, severity, title, rules_version) VALUES ($1,$2,$3,$4,$3,$5) RETURNING id`,
      [c.id, reportId, code, severity, version]);
    const signal = await add('RESTATEMENT', 'low', 6);
    await add('NEUTRALITY_VIA_OFFSETS', 'low', 5);       // raised under older rules: hidden until re-checked
    // A signal about a held figure is not public (migration 021); it returns when the hold is lifted.
    const m = await db.one(
      `INSERT INTO esg.metrics (company_id, report_id, metric, fiscal_year, value, unit, method, page, confidence, grounded, is_primary, status, held_reason)
       VALUES ($1,$2,'ghg_scope3',2019,5,'tCO2e','table',3,0.9,true,false,'extracted','held by a check') RETURNING id`, [c.id, reportId]);
    await db.query(`INSERT INTO esg.flags (company_id, report_id, metric_id, code, severity, title, rules_version) VALUES ($1,$2,$3,'YOY_SWING','low','on a held figure',6)`,
      [c.id, reportId, m.id]);
    await add('NO_GHG_DATA', 'medium', 2);               // a note on our own reading
    await add('ASSURANCE_NOT_FOUND', 'low', 2);
    await add('SCOPE3_NOT_REPORTED', 'low', 2);          // not read: a note on our reading too, not a fact about the company
    await add('NO_ASSURANCE', 'info', 2);                // the report says so itself: a disclosure fact
    const open = await request(app).get('/api/flags');
    expect(open.body.data.map((x) => x.id)).toEqual([signal.id]);
    expect(open.body.open_by_code).toEqual([{ code: 'RESTATEMENT', n: 1 }]);
    const stats = (await request(app).get('/api/stats')).body;
    expect(Number(stats.totals.open_flags)).toBe(1);
    expect(Number(stats.totals.companies_flagged)).toBe(1);
    expect(stats.open_flags_by_code).toEqual([{ code: 'RESTATEMENT', n: 1 }]);
    expect(stats.recent_flags.map((x) => x.code)).toEqual(['RESTATEMENT']);
    const company = (await request(app).get(`/api/companies/${companySlug}`)).body;
    expect(company.flags.filter((x) => x.status === 'open').map((x) => x.code)).toEqual(['RESTATEMENT']);
    expect(Number(company.summary.open_flags)).toBe(1);
    expect(company.disclosure.map((x) => x.code)).toEqual(['NO_ASSURANCE']);
    const listed = (await request(app).get('/api/companies?q=atul')).body.data[0];
    expect(Number(listed.open_flags)).toBe(1);
    // Reader notes are for reviewers.
    expect((await request(app).get('/api/flags?audience=reader')).status).toBe(401);
    const notes = await request(app).get('/api/flags?audience=reader').set(auth);
    expect(notes.body.data.map((x) => x.code).sort()).toEqual(['ASSURANCE_NOT_FOUND', 'NO_GHG_DATA', 'SCOPE3_NOT_REPORTED']);
    const report = (await request(app).get(`/api/reports/${reportId}`)).body;
    expect(report.flags.filter((x) => x.status === 'open').map((x) => x.code)).toEqual(['RESTATEMENT']);
    const reviewed = (await request(app).get(`/api/reports/${reportId}`).set(auth)).body;
    expect(reviewed.flags.find((x) => x.code === 'NO_GHG_DATA').audience).toBe('reader');
    const pipeline = (await request(app).get('/api/pipeline').set(auth)).body;
    expect(pipeline.signals_awaiting_recheck).toBe(1);
    expect(pipeline.reader_notes.find((x) => x.code === 'NO_GHG_DATA')).toMatchObject({ audience: 'reader', n: 1 });
    await db.query(`DELETE FROM esg.flags WHERE company_id = $1 AND status = 'open'`, [c.id]);
    await db.query(`DELETE FROM esg.metrics WHERE id = $1`, [m.id]);
  });

  it('keeps held figures out of public figures and counts them', async () => {
    const c = await db.one(`SELECT id FROM esg.companies WHERE slug = $1`, [companySlug]);
    const before = (await request(app).get(`/api/companies/${companySlug}`)).body;
    const s1 = before.metrics.find((m) => m.key === 'ghg_scope1');
    expect(before.held_figures).toBe(0);
    const row = await db.one(
      `UPDATE esg.metrics SET held_reason = 'about 1,000 times below this company''s other years'
        WHERE id = (SELECT id FROM esg.metrics WHERE company_id = $1 AND metric = 'ghg_scope1' AND status = 'extracted' ORDER BY id LIMIT 1) RETURNING id, report_id`,
      [c.id]);
    const after = (await request(app).get(`/api/companies/${companySlug}`)).body;
    expect(after.held_figures).toBe(1);
    const points = (after.metrics.find((m) => m.key === 'ghg_scope1')?.points || []).map((p) => p.id);
    expect(points).not.toContain(row.id);
    expect(points.length).toBeLessThan(s1.points.length + 1);
    // The number itself never leaves the server for a visitor; a reviewer sees it with the reason.
    const report = (await request(app).get(`/api/reports/${row.report_id}`)).body;
    expect(report.metrics.map((m) => m.id)).not.toContain(row.id);
    expect(report.held_figures).toBe(1);
    const full = (await request(app).get(`/api/reports/${row.report_id}`).set(auth)).body;
    expect(full.metrics.find((m) => m.id === row.id).held_reason).toMatch(/other years/);
    expect(Number((await request(app).get('/api/stats')).body.totals.metrics_held)).toBe(1);
    // Lists of reports count what a visitor will find in the report.
    const listed = (await request(app).get('/api/reports')).body.data.find((r) => r.id === row.report_id);
    const shown = await db.one(`SELECT count(*)::int AS n FROM esg.public_metrics WHERE report_id = $1`, [row.report_id]);
    expect(Number(listed.metric_count)).toBe(shown.n);
    expect((await request(app).get('/api/pipeline').set(auth)).body.held_figures).toMatchObject({ figures: 1, companies: 1 });
    await db.query(`UPDATE esg.metrics SET held_reason = NULL WHERE id = $1`, [row.id]);
  });

  it('lists a company whose emissions are not proven yet by the figures that are', async () => {
    const c = await db.one(`INSERT INTO esg.companies (slug, name, country) VALUES ('bottler', 'Bottler Co', 'India') RETURNING id`);
    const r = await db.one(`INSERT INTO esg.reports (company_id, source_type, status, fiscal_year) VALUES ($1, 'upload', 'processed', 2024) RETURNING id`, [c.id]);
    const add = (metric, year, value, unit, held = null) => db.query(
      `INSERT INTO esg.metrics (company_id, report_id, metric, fiscal_year, value, unit, method, confidence, grounded, is_primary, page, quote, held_reason)
       VALUES ($1, $2, $3, $4, $5, $6, 'table', 0.9, true, true, 12, 'row', $7)`, [c.id, r.id, metric, year, value, unit, held]);
    await add('revenue', 2024, 900, 'INR crore');
    const page = async () => (await request(app).get('/api/companies/bottler')).body;
    expect((await page()).summary.latest_year).toBe(null); // its turnover alone is no ESG figure
    await add('water_withdrawal', 2024, 5000, 'm3');
    await add('ghg_scope1', 2024, 700, 'tCO2e', 'The page does not say which year.');
    await add('waste_generated', 2020, 70, 't', 'The page does not say which year.');
    const now = await page();
    expect(now.summary).toMatchObject({ latest_year: 2024, scope1: null, water_m3: 5000, disclosure_score: 10 });
    expect(now).toMatchObject({ held_figures: 2, held_metrics: { ghg_scope1: 2024, waste_generated: 2020 } }); // read, not proven: not "left out"
    expect((await request(app).get('/api/companies?q=Bottler')).body.data.map((x) => x.slug)).toEqual(['bottler']);
    const stats = (await request(app).get('/api/stats')).body;
    expect(Number(stats.totals.companies_with_data)).toBe(stats.coverage.companies);
    await add('ghg_scope2', 2022, 300, 'tCO2e'); // with emissions proven, their latest year leads
    expect((await page()).summary).toMatchObject({ latest_year: 2022, scope2: 300, water_m3: null });
    await db.query(`DELETE FROM esg.companies WHERE id = $1`, [c.id]);
  });

  it('answers narrative questions with cited, verified passages', async () => {
    const r = await request(app).post('/api/ask').send({ company: companySlug, question: 'Why did emissions from fuel change and what explains it?' });
    expect(r.status).toBe(200);
    expect(r.body.mode).toBe('generative');
    expect(r.body.sources[0].page).toBe(17);
    expect(r.body.claims[0]).toMatchObject({ verified: true, citations: [{ n: 1, page: 17 }] });
    expect(llmCalls).toBe(1);
  });

  it('answers figure questions from the sourced series without calling the LLM', async () => {
    const before = llmCalls;
    const r = await request(app).post('/api/ask').send({ company: companySlug, question: 'What were scope 1 emissions?' });
    expect(r.body.mode).toBe('structured');
    expect(llmCalls).toBe(before);
    expect(r.body.figures[0]).toMatchObject({ metric: 'ghg_scope1', unit: 'tCO2e' });
    expect(r.body.answer).toMatch(/^Scope 1 emissions: FY\d{4} [\d,.]+ tCO2e \[1\]/);
    expect(r.body.sources[0]).toMatchObject({ n: 1, page: r.body.figures[0].source.page });
    const none = await request(app).post('/api/ask').send({ company: companySlug, question: 'How much waste was generated in FY2019?' });
    expect(none.body.mode).not.toBe('structured'); // no sourced waste figure: falls back to the passages
  });

  it('treats hostile input as data', async () => {
    const r = await request(app).get(`/api/companies?q=${encodeURIComponent("x'; DROP SCHEMA esg CASCADE; --")}&sort=name`);
    expect(r.status).toBe(200);
    const bad = await request(app).get('/api/companies?sort=name;drop');
    expect(bad.status).toBe(400);
    expect((await request(app).get('/api/health')).body.database).toBe(true);
  });

  it('marks error responses as not cacheable', async () => {
    const r = await request(app).get('/api/companies/no-such-company');
    expect(r.status).toBe(404);
    expect(r.headers['cache-control']).toBe('no-store');
    const ok = await request(app).get('/api/stats');
    expect(ok.headers['cache-control']).toMatch(/public/);
  });

  it('returns JSON 404s', async () => {
    const r = await request(app).get('/api/nope');
    expect(r.status).toBe(404);
    expect(r.body.error).toMatch(/No route/);
  });
});

describe.skipIf(!url)('evidence pages and company merging (Postgres)', () => {
  let db;
  let app;
  beforeAll(async () => {
    const config = loadConfig({ CACHE_TTL_MS: '0', DATABASE_URL: url, ADMIN_TOKEN: TOKEN, NODE_ENV: 'test', RATE_LIMIT_PER_MIN: '10000' });
    db = createDb(config);
    await migrate(db, { log: () => {} });
    app = createApp({ db, config, llm: createLlm(config), features: { vector: false } });
  });
  afterAll(async () => db && db.close());

  it('serves the stored text of a cited page', async () => {
    const c = await db.one(`INSERT INTO esg.companies (slug, name) VALUES ('page-co', 'Page Co') RETURNING id`);
    const r = await db.one(`INSERT INTO esg.reports (company_id, source_type, status, fiscal_year) VALUES ($1, 'local', 'processed', 2024) RETURNING id`, [c.id]);
    const text = Array.from({ length: 60 }, (_, i) => `Line ${i}: total Scope 1 emissions ${(i * 104729) % 999983} metric tonnes.`).join(' ');
    for (const [ord, part] of [[0, text.slice(0, 1100)], [1, text.slice(950, 2050)], [2, text.slice(1900)]]) {
      await db.query(`INSERT INTO esg.chunks (report_id, company_id, page, ord, content) VALUES ($1, $2, 7, $3, $4)`, [r.id, c.id, ord, part]);
    }
    await db.query(`INSERT INTO esg.chunks (report_id, company_id, page, ord, content) VALUES ($1, $2, 9, 0, 'Next page text that is long enough to keep.')`, [r.id, c.id]);
    const res = await request(app).get(`/api/reports/${r.id}/pages/7`);
    expect(res.status).toBe(200);
    expect(res.body.text).toBe(text.trim());
    expect(res.body.next_page).toBe(9);
    expect(res.body.prev_page).toBeNull();
    expect(res.body.report.has_file).toBe(false);
    const missing = await request(app).get(`/api/reports/${r.id}/pages/3`);
    expect(missing.body.has_text).toBe(false);
    expect((await request(app).get('/api/reports/999999/pages/1')).status).toBe(404);
  });

  it('keeps v3 imports out of public summaries', async () => {
    const c = await db.one(`INSERT INTO esg.companies (slug, name) VALUES ('legacy-only', 'Legacy Only Co') RETURNING id`);
    const r = await db.one(`INSERT INTO esg.reports (company_id, source_type, status, fiscal_year) VALUES ($1, 'legacy', 'legacy', 2023) RETURNING id`, [c.id]);
    await db.query(`INSERT INTO esg.metrics (company_id, report_id, metric, fiscal_year, value, unit, method, confidence, grounded, is_primary)
                    VALUES ($1, $2, 'ghg_scope1', 2023, 123456789, 'tCO2e', 'legacy', 0.3, false, true)`, [c.id, r.id]);
    const s = await db.one(`SELECT latest_year, scope1, has_legacy_data FROM esg.company_summary WHERE company_id = $1`, [c.id]);
    expect(s.latest_year).toBeNull();
    expect(s.scope1).toBeNull();
    expect(s.has_legacy_data).toBe(true);
    const list = await request(app).get('/api/companies?q=Legacy%20Only&has_data=true');
    expect(list.body.data).toHaveLength(0);
    const health = await request(app).get('/api/health').set(auth);
    expect(typeof health.body.database_size_mb).toBe('number');
  });

  it('shows a new figure only after the checks, whoever stored it', async () => {
    const anybody = createDb(loadConfig({ DATABASE_URL: process.env.TEST_DATABASE_URL, ADMIN_TOKEN: TOKEN, NODE_ENV: 'test' }));
    try {
      const c = await db.one(`INSERT INTO esg.companies (slug, name, audit_version) VALUES ('waiting-co', 'Waiting Co', 7) RETURNING id`);
      const r = await db.one(`INSERT INTO esg.reports (company_id, source_type, status, fiscal_year) VALUES ($1, 'upload', 'processed', 2024) RETURNING id`, [c.id]);
      const m = await anybody.one(`INSERT INTO esg.metrics (company_id, report_id, metric, fiscal_year, value, unit, method, confidence, grounded, is_primary, page, quote)
        VALUES ($1, $2, 'ghg_scope1', 2024, 1234, 'tCO2e', 'table', 0.9, true, true, 3, 'Scope 1 | 1,234') RETURNING id, held_reason`, [c.id, r.id]);
      expect(m.held_reason).toBe('Waiting for its check.');
      expect((await db.one(`SELECT audit_version FROM esg.companies WHERE id = $1`, [c.id])).audit_version).toBe(0);
      const page = async () => (await request(app).get('/api/companies/waiting-co')).body;
      expect((await page()).metrics).toEqual([]);
      expect((await page()).held_figures).toBe(1);
      await anybody.query(`UPDATE esg.metrics SET held_reason = NULL WHERE id = $1`, [m.id]);       // an old copy of the worker lets it go
      expect((await page()).metrics).toEqual([]);
      await db.query(`UPDATE esg.metrics SET held_reason = NULL WHERE id = $1`, [m.id]);            // the checks let it go
      expect((await page()).metrics[0].points[0].value).toBe(1234);
      // A reviewer's word counts at once; taken back, the figure waits again.
      await request(app).patch(`/api/metrics/${m.id}`).set(auth).send({ status: 'verified' }).expect(200);
      expect((await page()).metrics[0].points[0].value).toBe(1234);
      await db.query(`UPDATE esg.companies SET audit_version = 7 WHERE id = $1`, [c.id]);
      const back = await request(app).patch(`/api/metrics/${m.id}`).set(auth).send({ status: 'extracted' });
      expect(back.body.held_reason).toBe('Waiting for its check.');
      expect((await page()).metrics).toEqual([]);
      expect((await db.one(`SELECT audit_version FROM esg.companies WHERE id = $1`, [c.id])).audit_version).toBe(0);
    } finally {
      await anybody.close();
    }
  });

  it('shows nothing of a report that is somebody else’s, until a reviewer says otherwise', async () => {
    const c = await db.one(`INSERT INTO esg.companies (slug, name, sector) VALUES ('misfiled-co', 'Misfiled Co', 'Banks') RETURNING id`);
    const own = await db.one(`INSERT INTO esg.reports (company_id, source_type, status, fiscal_year, title) VALUES ($1, 'upload', 'processed', 2022, 'Its own') RETURNING id`, [c.id]);
    const r = await db.one(`INSERT INTO esg.reports (company_id, source_type, source_url, status, fiscal_year, title, lca) VALUES ($1, 'url', 'https://example.com/other.pdf', 'processed', 2024, 'Another bank', '{"status":"yes"}') RETURNING id`, [c.id]);
    const add = (report, year, value) => db.query(
      `INSERT INTO esg.metrics (company_id, report_id, metric, fiscal_year, value, unit, method, confidence, grounded, page, quote)
       VALUES ($1, $2, 'ghg_scope1', $3, $4, 'tCO2e', 'table', 0.9, true, 3, 'Scope 1')`, [c.id, report, year, value]);
    await add(own.id, 2022, 5000);
    await add(r.id, 2022, 91000);
    await add(r.id, 2024, 93000);
    await db.query(`INSERT INTO esg.chunks (report_id, company_id, page, ord, content) VALUES ($1, $2, 3, 0, 'The zebra programme of another bank reached every branch.')`, [r.id, c.id]);
    await db.query(`INSERT INTO esg.products (company_id, report_id, fiscal_year, ord, name) VALUES ($1, $2, 2024, 0, 'Zebra loans')`, [c.id, r.id]);
    await db.query(`INSERT INTO esg.page_images (report_id, page, width, height, format, content) VALUES ($1, 3, 10, 10, 'webp', '\\x00')`, [r.id]);
    expect((await request(app).patch(`/api/reports/${r.id}/owner`).send({ theirs: false })).status).toBe(401);
    const said = await request(app).patch(`/api/reports/${r.id}/owner`).set(auth).send({ theirs: false, whose: 'Zebra Bank' });
    expect(said.body).toMatchObject({ status: 'misfiled', owner: { by: 'reviewer', verdict: 'other', other: 'Zebra Bank' } });
    const seen = (await request(app).get('/api/companies/misfiled-co')).body;
    expect(seen.reports.map((x) => x.title)).toEqual(['Its own']);
    expect(seen.metrics[0].points.map((p) => [p.fiscal_year, p.value])).toEqual([[2022, 5000]]);
    expect(seen.products).toEqual([]);
    expect(seen.lca).toBeNull();
    expect(seen.summary).toMatchObject({ latest_year: 2022, scope1: 5000 });
    expect(Number(seen.summary.report_count)).toBe(1);
    for (const path of ['', '/pages/3', '/pages/3/image', '/file']) expect((await request(app).get(`/api/reports/${r.id}${path}`)).status, path).toBe(404);
    expect((await request(app).get('/api/reports?status=misfiled')).body.data).toEqual([]);
    expect((await request(app).get('/api/products?q=Zebra')).body.data).toEqual([]);
    expect(await retrieve(db, { companyId: c.id, question: 'What is the zebra programme?' })).toEqual([]);
    // A reviewer still sees it, and can put it back.
    expect((await request(app).get(`/api/reports/${r.id}`).set(auth)).body.report.owner.other).toBe('Zebra Bank');
    expect((await request(app).get('/api/reports?status=misfiled').set(auth)).body.data).toHaveLength(1);
    expect((await request(app).get('/api/companies/misfiled-co').set(auth)).body.reports).toHaveLength(2);
    await request(app).patch(`/api/reports/${r.id}/owner`).set(auth).send({ theirs: true }).expect(200);
    expect((await request(app).get('/api/companies/misfiled-co')).body.metrics[0].points.map((p) => p.fiscal_year)).toEqual(expect.arrayContaining([2022, 2024]));
    const log = await db.query(`SELECT data FROM esg.audit_log WHERE entity = 'report' AND entity_id = $1 AND action = 'owner' ORDER BY id`, [r.id]);
    expect(log).toHaveLength(2);
    await db.query(`DELETE FROM esg.companies WHERE id = $1`, [c.id]);
  });

  it('has one name for each sector, whatever list a company came from', async () => {
    const name = async (sector, company = null) => (await db.one('SELECT esg.sector_name($1, $2) AS s', [sector, company])).s;
    // The 60 names in use on 25 Dec 2026.
    const used = ['Banking', 'Construction', 'Capital Goods', 'Diversified Financials', 'Financial Services', 'Chemicals', 'Materials', 'Consumer Durables', 'Insurance', 'Oil & Gas Operations',
      'Business Services & Supplies', 'Food, Drink & Tobacco', 'Utilities', 'Transportation', 'Retailing', 'Drugs & Biotechnology', 'IT Software & Services', 'Healthcare', 'Technology Hardware & Equipment',
      'Telecommunications Services', 'Automobile and Auto Components', 'Trading Companies', 'Consumer Services', 'Household & Personal Products', 'Information Technology', 'Fast Moving Consumer Goods',
      'Health Care Equipment & Services', 'Semiconductors', 'Media', 'Conglomerates', 'Food Markets', 'Technology', 'Metals & Mining', 'Power', 'Oil Gas & Consumable Fuels', 'Services', 'Aerospace & Defense',
      'Hotels, Restaurants & Leisure', 'Construction Materials', 'Realty', 'Telecommunication', 'Mining', 'Energy', 'Textiles', 'Automotive', 'Media Entertainment & Publication', 'Real Estate', 'Consumer Goods',
      'Diversified', 'Food Products', 'Agriculture', 'Financials', 'Food & Drink', 'Pharmaceuticals', 'Steel', 'Agricultural Chemicals', 'Agriculture & Food Products', 'Beverage', 'Consumer Goods and Retail', 'Engineering & Construction'];
    const names = new Set(await Promise.all(used.map((s) => name(s))));
    expect(names.size).toBe(25);
    for (const n of names) expect(await name(n), n).toBe(n);                       // naming twice changes nothing
    expect(await name('Financial Services', 'HDFC Bank Ltd.')).toBe('Banks');
    expect(await name('Diversified Financials', 'SBI Life Insurance Company Ltd.')).toBe('Insurance');
    expect(await name('Financials', 'Bajaj Finance Ltd.')).toBe('Financial services');
    expect(await name('Space Elevators')).toBe('Space Elevators');
    expect(await name('  ')).toBeNull();
    await db.query(`INSERT INTO esg.companies (slug, name, sector) VALUES ('sector-co', 'Sector Commerzbank', 'Diversified Financials')`);
    const list = await request(app).get('/api/companies?sector=Banking&q=Sector%20Commerz');        // an old link
    expect(list.body.data.map((c) => c.sector)).toEqual(['Banks']);
  });

  it('leads an address from before a merge to the company that was kept', async () => {
    const keep = await db.one(`INSERT INTO esg.companies (slug, name) VALUES ('merge-chemicals', 'Merge Chemicals') RETURNING id`);
    const dup = await db.one(`INSERT INTO esg.companies (slug, name) VALUES ('merge-chem-se', 'Merge Chem SE') RETURNING id`);
    await db.query(`SELECT esg.merge_company($1, $2)`, [keep.id, dup.id]);
    const res = await request(app).get('/api/companies/merge-chem-se');
    expect(res.status).toBe(200);
    expect(res.body.company).toMatchObject({ slug: 'merge-chemicals', aliases: ['Merge Chem SE'] });
    expect((await request(app).get('/api/companies/merge-nothing')).status).toBe(404);
  });

  it('ignores targets read as data and implausibly small emissions', async () => {
    const c = await db.one(`INSERT INTO esg.companies (slug, name) VALUES ('plausible-co', 'Plausible Co') RETURNING id`);
    const r = await db.one(`INSERT INTO esg.reports (company_id, source_type, status, fiscal_year) VALUES ($1, 'upload', 'processed', 2024) RETURNING id`, [c.id]);
    const add = (metric, year, value) => db.query(
      `INSERT INTO esg.metrics (company_id, report_id, metric, fiscal_year, value, unit, method, confidence, grounded, is_primary, page, quote)
       VALUES ($1, $2, $3, $4, $5, 'tCO2e', 'table', 0.9, true, true, 3, 'q')`, [c.id, r.id, metric, year, value]);
    await add('ghg_scope1', 2024, 51234);
    await add('ghg_scope1', 2030, 20000); // a 2030 target read from a table
    await add('ghg_scope2', 2024, 2); // an intensity or unit slip
    const s = await db.one(`SELECT latest_year, scope1, scope2 FROM esg.company_summary WHERE company_id = $1`, [c.id]);
    expect(s.latest_year).toBe(2024);
    expect(s.scope1).toBe(51234);
    expect(s.scope2).toBeNull();
    const detail = await request(app).get('/api/companies/plausible-co');
    const years = detail.body.metrics.find((m) => m.key === 'ghg_scope1').points.map((p) => p.fiscal_year);
    expect(years).toEqual([2024]);
    // The company page follows the same rule as the summary: the 2 tCO2e slip is not a public figure.
    expect(detail.body.metrics.find((m) => m.key === 'ghg_scope2')).toBeUndefined();
  });

  it('serves multi-year series with changes, growth and restatements', async () => {
    const c = await db.one(`INSERT INTO esg.companies (slug, name, sector) VALUES ('trend-co', 'Trend Co', 'Metals') RETURNING id`);
    const r1 = await db.one(`INSERT INTO esg.reports (company_id, source_type, status, fiscal_year) VALUES ($1, 'upload', 'processed', 2023) RETURNING id`, [c.id]);
    const r2 = await db.one(`INSERT INTO esg.reports (company_id, source_type, status, fiscal_year) VALUES ($1, 'upload', 'processed', 2025) RETURNING id`, [c.id]);
    const add = (report, metric, year, value, primary = true, unit = 'tCO2e') => db.query(
      `INSERT INTO esg.metrics (company_id, report_id, metric, fiscal_year, value, unit, method, confidence, grounded, is_primary, page, quote)
       VALUES ($1, $2, $3, $4, $5, $6, 'table', 0.9, true, $7, 12, 'Scope 1 | 1,000')`, [c.id, report, metric, year, value, unit, primary]);
    await add(r1.id, 'ghg_scope1', 2022, 1000);
    await add(r1.id, 'ghg_scope1', 2023, 1100, false); // restated by the later report
    await add(r2.id, 'ghg_scope1', 2023, 1250);
    await add(r2.id, 'ghg_scope1', 2024, 1000);
    await add(r2.id, 'ghg_scope1', 2025, 810);
    await add(r2.id, 'ghg_scope1', 2030, 400); // a target: not public
    await add(r2.id, 'energy_renewable_pct', 2025, 30, true, '%');
    const res = await request(app).get('/api/companies/trend-co/series');
    expect(res.status).toBe(200);
    expect(res.body).toMatchObject({ first_year: 2022, last_year: 2025, company: { slug: 'trend-co' } });
    const s1 = res.body.metrics.find((m) => m.key === 'ghg_scope1');
    expect(s1.points.map((p) => [p.fiscal_year, p.value, p.yoy_pct, p.restated])).toEqual([[2022, 1000, null, false], [2023, 1250, 25, true], [2024, 1000, -20, false], [2025, 810, -19, false]]);
    expect(s1.points[1].source).toEqual({ report_id: r2.id, page: 12, quote: 'Scope 1 | 1,000' });
    expect(s1.cagr).toEqual({ from: 2022, to: 2025, years: 3, pct: -6.78 });
    expect(res.body.metrics.find((m) => m.key === 'energy_renewable_pct').kind).toBe('share');
    expect((await request(app).get('/api/companies/no-such-co/series')).status).toBe(404);
    const stats = (await request(app).get('/api/stats')).body;
    expect(stats.movers.find((m) => m.slug === 'trend-co')).toMatchObject({ fiscal_year: 2025, now: 810, prev: 1000, pct: -19 });
    expect(stats.movers.every((m) => Math.abs(m.pct) < 400)).toBe(true);
    expect(stats.coverage.companies).toBeGreaterThan(0);
    expect(stats.coverage.scope1).toBeLessThanOrEqual(stats.coverage.companies);
    expect(stats.coverage).toHaveProperty('median_disclosure');
    const row = (await request(app).get('/api/companies?q=Trend%20Co')).body.data[0];
    expect(row.scope1_trend).toEqual([[2022, 1000], [2023, 1250], [2024, 1000], [2025, 810]]);
    const cov = await request(app).get('/api/companies/trend-co/coverage');
    expect(cov.body.years).toEqual([2022, 2023, 2024, 2025]);
    expect(cov.body.rows.find((x) => x.key === 'ghg_scope1').cells.every((x) => x.state === 'reported')).toBe(true);
    expect(cov.body.checks).toEqual([expect.objectContaining({ code: 'restatement', metric: 'ghg_scope1', fiscal_year: 2023 })]);
    expect(cov.body.completeness[3]).toMatchObject({ fiscal_year: 2025, reported: 1, of: 7 });
  });

  it('benchmarks a metric across the companies of a sector', async () => {
    const values = [100, 200, 300, 400, 500, 7]; // the last is below the public floor for emissions
    for (const [i, v] of values.entries()) {
      const c = await db.one(`INSERT INTO esg.companies (slug, name, sector) VALUES ($1, $2, $3) RETURNING id`, [`bench-${i}`, `Bench ${i}`, i % 2 ? 'Cement & Lime' : 'cement and lime']);
      const r = await db.one(`INSERT INTO esg.reports (company_id, source_type, status, fiscal_year) VALUES ($1, 'upload', 'processed', 2025) RETURNING id`, [c.id]);
      await db.query(`INSERT INTO esg.metrics (company_id, report_id, metric, fiscal_year, value, unit, method, confidence, grounded, is_primary, page, quote)
                      VALUES ($1, $2, 'ghg_scope1', $3, $4, 'tCO2e', 'table', 0.9, true, true, 3, 'q')`, [c.id, r.id, i === 0 ? 2024 : 2025, v]);
    }
    const res = await request(app).get('/api/benchmarks?sector=Cement%20%26%20Lime&metric=ghg_scope1&company=bench-1');
    expect(res.status).toBe(200);
    expect(res.body).toMatchObject({ n: 5, insufficient: false, median: 300, fiscal_years: [2024, 2025], sector_spellings: expect.arrayContaining(['Cement & Lime', 'cement and lime']) });
    expect(res.body.company).toMatchObject({ slug: 'bench-1', rank: 2, percentile: 40 });
    // The directory carries each company's place among its sector peers (exact sector spelling, five or more).
    await db.query(`UPDATE esg.companies SET sector = 'Cement & Lime' WHERE slug LIKE 'bench-%'`);
    const b3 = await db.one(`SELECT id FROM esg.companies WHERE slug = 'bench-3'`);
    await db.query(`INSERT INTO esg.metrics (company_id, report_id, metric, fiscal_year, value, unit, method, confidence, grounded, is_primary, page, quote)
                    SELECT $1, id, 'intensity_ghg_revenue', 2025, 19.06, 'tCO2e/INR crore', 'table', 0.87, true, true, 3, 'q' FROM esg.reports WHERE company_id = $1`, [b3.id]);
    const dir = (await request(app).get('/api/companies?q=Bench&sort=scope1&order=asc&limit=50')).body.data;
    expect(dir.filter((x) => x.scope1 != null).map((x) => [x.slug, x.scope1_percentile, x.scope1_peers])).toEqual([['bench-0', 20, 5], ['bench-1', 40, 5], ['bench-2', 60, 5], ['bench-3', 80, 5], ['bench-4', 100, 5]]);
    expect(dir.find((x) => x.slug === 'bench-3').intensity_ghg).toBe(19.1);
    expect((await request(app).get('/api/companies?q=Bench&sort=intensity')).body.data[0].slug).toBe('bench-3');
    const fy = await request(app).get('/api/benchmarks?sector=cement%20and%20lime&metric=ghg_scope1&fy=2025');
    expect(fy.body).toMatchObject({ n: 4, insufficient: true });
    expect((await request(app).get('/api/benchmarks?sector=Nowhere&metric=ghg_scope1')).body).toMatchObject({ n: 0, insufficient: true });
    expect((await request(app).get('/api/benchmarks?sector=Cement&metric=bogus')).status).toBe(400);
  });

  it('retrieves passages from every year a question spans', async () => {
    const c = await db.one(`INSERT INTO esg.companies (slug, name) VALUES ('multi-year-co', 'Multi Year Co') RETURNING id`);
    const ids = {};
    for (const fy of [2023, 2024, 2025]) {
      const r = await db.one(`INSERT INTO esg.reports (company_id, source_type, status, fiscal_year) VALUES ($1, 'upload', 'processed', $2) RETURNING id`, [c.id, fy]);
      ids[fy] = r.id;
      // The newest report repeats the topic far more often, so plain ranking would return only its passages.
      for (let i = 0; i < (fy === 2025 ? 12 : 1); i += 1) {
        await db.query(`INSERT INTO esg.chunks (report_id, company_id, page, ord, content) VALUES ($1, $2, $3, 0, $4)`,
          [r.id, c.id, 10 + i, `Independent assurance of greenhouse gas emissions for FY${fy} was ${'provided by the assurance provider '.repeat(fy === 2025 ? 4 : 1)}under ISAE 3000, passage ${i}.`]);
      }
    }
    const got = await retrieve(db, { companyId: c.id, question: 'Who verified the GHG data in each year?', limit: 6 });
    expect(new Set(got.map((p) => p.report_id))).toEqual(new Set(Object.values(ids)));
    const first = await retrieve(db, { companyId: c.id, question: 'Who verified the GHG data?', limit: 3, years: [2023] });
    expect(first[0].report_id).toBe(ids[2023]);
  });

  it('serves the city a company is based in to the map and the directory', async () => {
    const c = await db.one(`INSERT INTO esg.companies (slug, name, country, hq_city, hq_state, lat, lng, location_precision, hq_source)
                            VALUES ('city-co', 'City Co', 'India', 'Jamshedpur', 'Jharkhand', 22.8, 86.19, 'city', '{"report_id": 1, "page": 3}') RETURNING id`);
    const r = await db.one(`INSERT INTO esg.reports (company_id, source_type, status, fiscal_year) VALUES ($1, 'upload', 'processed', 2025) RETURNING id`, [c.id]);
    await db.query(`INSERT INTO esg.metrics (company_id, report_id, metric, fiscal_year, value, unit, method, confidence, grounded, is_primary, page, quote)
                    VALUES ($1, $2, 'ghg_scope1', 2025, 5000, 'tCO2e', 'table', 0.9, true, true, 4, 'q')`, [c.id, r.id]);
    const globe = await request(app).get('/api/globe');
    expect(globe.body.points.find((p) => p.slug === 'city-co')).toMatchObject({ hq_city: 'Jamshedpur', hq_state: 'Jharkhand', location_precision: 'city', lat: 22.8 });
    await db.query(`UPDATE esg.companies SET sector = 'Metals & Mining' WHERE slug = 'city-co'`);
    const metals = await request(app).get('/api/globe?sector=metals%20and%20mining');
    expect(metals.body.points.map((p) => p.slug)).toContain('city-co');
    expect(metals.body.points.every((p) => /metals/i.test(p.sector))).toBe(true);
    expect((await request(app).get('/api/globe?sector=No%20Such%20Sector')).body.points).toEqual([]);
    expect(metals.body.points[0]).toHaveProperty('assurance_level');
    expect(metals.body.years).toContain(2025);
    const y2025 = await request(app).get('/api/globe?fy=2025');
    expect(y2025.body.fiscal_year).toBe(2025);
    expect(y2025.body.points.find((p) => p.slug === 'city-co')).toMatchObject({ scope1: 5000, latest_year: 2025 });
    expect((await request(app).get('/api/globe?fy=1999')).body.points).toEqual([]);
    const regions = await request(app).get('/api/globe/regions?by=state&measure=scope1&sector=metals%20and%20mining');
    expect(regions.body.regions).toEqual([expect.objectContaining({ region: 'Jharkhand', country: 'India', companies: 1, sum: 5000, median: null })]);
    expect((await request(app).get('/api/globe/regions?measure=bogus')).status).toBe(400);
    const list = await request(app).get('/api/companies?city=Jamshedpur');
    expect(list.body.data.map((x) => x.slug)).toEqual(['city-co']);
    expect((await request(app).get('/api/companies/city-co')).body.company.hq_source.page).toBe(3);
  });

  it('serves the snapshot of a cited page with its figure boxes', async () => {
    const c = await db.one(`INSERT INTO esg.companies (slug, name) VALUES ('snap-co', 'Snap Co') RETURNING id`);
    const r = await db.one(`INSERT INTO esg.reports (company_id, source_type, status, fiscal_year) VALUES ($1, 'local', 'processed', 2025) RETURNING id`, [c.id]);
    const bytes = Buffer.from('RIFF\u0000\u0000\u0000\u0000WEBPVP8L', 'latin1');
    await db.query(`INSERT INTO esg.page_images (report_id, page, width, height, content, boxes) VALUES ($1, 41, 900, 1274, $2, $3)`,
      [r.id, bytes, JSON.stringify([{ metric: 'ghg_scope1', fiscal_year: 2025, raw: '8,56,434', rects: [[0.5, 0.13, 0.55, 0.14]] }])]);
    await db.query(`INSERT INTO esg.chunks (report_id, company_id, page, ord, content) VALUES ($1, $2, 41, 0, 'Total Scope 1 emissions 8,56,434 tCO2e for the year.')`, [r.id, c.id]);
    const page = await request(app).get(`/api/reports/${r.id}/pages/41`);
    expect(page.body.image).toMatchObject({ width: 900, height: 1274, format: 'webp', url: `/reports/${r.id}/pages/41/image` });
    expect(page.body.image.boxes[0].rects[0]).toEqual([0.5, 0.13, 0.55, 0.14]);
    const img = await request(app).get(`/api/reports/${r.id}/pages/41/image`).buffer(true).parse((res, cb) => { const b = []; res.on('data', (d) => b.push(d)); res.on('end', () => cb(null, Buffer.concat(b))); });
    expect(img.status).toBe(200);
    expect(img.headers['content-type']).toBe('image/webp');
    expect(img.headers['cache-control']).toContain('max-age=86400');
    expect(Buffer.compare(img.body, bytes)).toBe(0);
    expect((await request(app).get(`/api/reports/${r.id}/pages/42/image`)).status).toBe(404);
    expect((await request(app).get(`/api/reports/${r.id}/pages/42`)).body.image).toBeNull();
  });

  it('keeps water withdrawal and consumption apart in the summary and the export', async () => {
    const c = await db.one(`INSERT INTO esg.companies (slug, name, sector) VALUES ('water-co', 'Water Co', 'Beverages') RETURNING id`);
    const r = await db.one(`INSERT INTO esg.reports (company_id, source_type, status, fiscal_year) VALUES ($1, 'upload', 'processed', 2025) RETURNING id`, [c.id]);
    for (const [metric, value, unit] of [['ghg_scope1', 9000, 'tCO2e'], ['water_withdrawal', 500000, 'm3'], ['water_consumption', 120000, 'm3']]) {
      await db.query(`INSERT INTO esg.metrics (company_id, report_id, metric, fiscal_year, value, unit, method, confidence, grounded, is_primary, page, quote)
                      VALUES ($1, $2, $3, 2025, $4, $5, 'table', 0.9, true, true, 4, 'q')`, [c.id, r.id, metric, value, unit]);
    }
    const s = await db.one(`SELECT water_m3, water_withdrawal_m3, water_consumption_m3 FROM esg.company_summary WHERE company_id = $1`, [c.id]);
    expect(s).toEqual({ water_m3: 500000, water_withdrawal_m3: 500000, water_consumption_m3: 120000 });
    const csv = (await request(app).get('/api/companies/export.csv?q=Water%20Co').set(auth)).text;
    expect(csv).toContain('Water withdrawn (m3),Water consumed (m3)');
    expect(csv).toContain(',500000,120000,');
  });

  it('summarises the pipeline for reviewers only', async () => {
    expect((await request(app).get('/api/pipeline')).status).toBe(401);
    const c = await db.one(`INSERT INTO esg.companies (slug, name) VALUES ('pipe-co', 'Pipe Co') RETURNING id`);
    await db.query(`INSERT INTO esg.reports (company_id, source_type, status, error, error_code) VALUES ($1, 'url', 'failed', 'Download failed: HTTP 404.', 'fetch_http')`, [c.id]);
    await db.query(`INSERT INTO esg.reports (company_id, source_type, status, zero_reason, llm_status) VALUES ($1, 'url', 'processed', 'no_keywords', 'used'), ($1, 'url', 'processed', 'no_keywords', 'unavailable')`, [c.id]);
    await db.query(`INSERT INTO esg.workers (id, version, state, jobs_done, last_seen) VALUES ('laptop:1', '4.0.0', 'idle', 7, now()), ('old:2', '4.0.0', 'working', 3, now() - interval '3 hours')`);
    await db.query(`UPDATE esg.reports SET processed_at = now(), stats = '{"timings": {"parse": 2.5, "llm": 11, "tables": 0.4}}' WHERE company_id = $1 AND zero_reason = 'no_keywords' AND llm_status = 'used'`, [c.id]);
    const res = await request(app).get('/api/pipeline').set(auth);
    expect(res.status).toBe(200);
    expect(res.body.workers_alive).toBe(1);
    expect(res.body.workers.map((w) => [w.id, w.alive, w.jobs_done])).toEqual([['laptop:1', true, 7], ['old:2', false, 3]]);
    expect(res.body.stage_timings[0]).toMatchObject({ stage: 'llm', median_s: 11, max_s: 11 });
    expect(res.headers['cache-control']).toContain('no-store');
    expect(res.body.failures_by_code).toEqual(expect.arrayContaining([expect.objectContaining({ code: 'fetch_http', n: 1 })]));
    expect(res.body.empty_reports_by_reason.find((x) => x.reason === 'no_keywords').n).toBe(2);
    expect(res.body.llm_status).toEqual(expect.arrayContaining([expect.objectContaining({ status: 'unavailable', n: 1 })]));
    expect(res.body.recent_failures[0]).toMatchObject({ company_slug: 'pipe-co', error_code: 'fetch_http' });
    expect(res.body.queue).toHaveProperty('queued');
  });

  it('answers a comparison across named companies and across a sector', async () => {
    const res = await request(app).post('/api/ask/compare').send({ companies: ['bench-1', 'bench-2', 'bench-3'], question: 'Compare Scope 1 emissions' });
    expect(res.status).toBe(200);
    expect(res.body.mode).toBe('structured');
    expect(res.body.rows.map((r) => [r.company.slug, r.value, r.rank])).toEqual([['bench-3', 400, 1], ['bench-2', 300, 2], ['bench-1', 200, 3]]);
    expect(res.body.sources.every((s) => s.company_slug && s.page === 3)).toBe(true);
    const sector = await request(app).post('/api/ask/compare').send({ sector: 'Cement & Lime', question: 'Scope 1 emissions?' });
    expect(sector.body.companies.length).toBeGreaterThanOrEqual(5);
    expect((await request(app).post('/api/ask/compare').send({ companies: ['bench-1'], question: 'Compare Scope 1' })).status).toBe(400);
    expect((await request(app).post('/api/ask/compare').send({ question: 'Compare Scope 1' })).status).toBe(400);
    expect((await request(app).post('/api/ask/compare').send({ companies: ['bench-1', 'no-such-co'], question: 'Compare Scope 1' })).status).toBe(404);
    const text = await request(app).post('/api/ask/compare').send({ companies: ['bench-1', 'bench-2'], question: 'Why did their strategy change?' });
    expect(text.body.mode).toBe('empty'); // no stored passages for these companies
    expect(text.body.missing).toHaveLength(2);
  });

  it('keeps years, impossible emissions and impossible intensities out of public figures', async () => {
    const c = await db.one(`INSERT INTO esg.companies (slug, name) VALUES ('guard-co', 'Guard Co') RETURNING id`);
    const r = await db.one(`INSERT INTO esg.reports (company_id, source_type, status, fiscal_year) VALUES ($1, 'upload', 'processed', 2025) RETURNING id`, [c.id]);
    const add = (metric, fy, value, raw, status = 'extracted') => db.query(
      `INSERT INTO esg.metrics (company_id, report_id, metric, fiscal_year, value, unit, raw_value, method, confidence, grounded, is_primary, page, quote, status)
       VALUES ($1, $2, $3, $4, $5, 'tCO2e', $6, 'table', 0.9, true, true, 4, 'q', $7)`, [c.id, r.id, metric, fy, value, raw, status]);
    await add('ghg_scope1', 2023, 2023000000, '2023');          // Holcim: a column year times a million
    await add('ghg_scope1', 2024, 2024, '2024');                // Acciona: a year ending a sentence
    await add('ghg_scope1', 2025, 48500, '48,500');             // a real figure
    await add('ghg_scope3', 2025, 2050, '2050');                // a target year
    await add('ghg_scope2', 2025, 2065000000, '2065');          // CG Power: 'MtCO2e' read as megatonnes
    await add('waste_generated', 2025, 2040, '2,040');          // printed with a separator: a figure
    await add('intensity_ghg_revenue', 2025, 2441000000, '244.10'); // Coal India
    await add('intensity_energy_revenue', 2025, 36.99, '133.17');
    await add('ghg_scope12_total', 2024, 2024, '2024', 'verified'); // a reviewer said it is right
    const pub = await db.query(`SELECT metric, fiscal_year FROM esg.public_metrics WHERE company_id = $1 ORDER BY metric, fiscal_year`, [c.id]);
    expect(pub.map((x) => `${x.metric} ${x.fiscal_year}`)).toEqual(['ghg_scope1 2025', 'ghg_scope12_total 2024', 'intensity_energy_revenue 2025', 'waste_generated 2025']);
    const health = await request(app).get('/api/health');
    expect(health.body.worker).toHaveProperty('queued_local');
  });

  it('keeps the metric catalogue, its worker copy and esg.metric_defs identical', async () => {
    const { CATALOG, METRICS } = await import('../src/metrics.js');
    const { readFileSync, existsSync } = await import('node:fs');
    const rows = await db.query(`SELECT key, label, family, unit, kind FROM esg.metric_defs ORDER BY ord`);
    expect(rows).toEqual(CATALOG.map(({ key, label, family, unit, kind }) => ({ key, label, family, unit, kind })));
    const worker = new URL('../../worker/greenorb_worker/metrics_catalog.json', import.meta.url);
    if (existsSync(worker)) expect(readFileSync(worker, 'utf8')).toBe(readFileSync(new URL('../src/metrics.catalog.json', import.meta.url), 'utf8'));
    // Intensities are stored and served, but never count as an emissions figure or set the latest year.
    const c = await db.one(`INSERT INTO esg.companies (slug, name) VALUES ('intensity-co', 'Intensity Co') RETURNING id`);
    const r = await db.one(`INSERT INTO esg.reports (company_id, source_type, status, fiscal_year) VALUES ($1, 'upload', 'processed', 2025) RETURNING id`, [c.id]);
    await db.query(`INSERT INTO esg.metrics (company_id, report_id, metric, fiscal_year, value, unit, method, confidence, grounded, is_primary, page, quote)
                    VALUES ($1, $2, 'intensity_ghg_revenue', 2025, 3.2, 'tCO2e/INR crore', 'table', 0.87, true, true, 4, 'q')`, [c.id, r.id]);
    const s = await db.one(`SELECT latest_year, scope1 FROM esg.company_summary WHERE company_id = $1`, [c.id]);
    expect(s.latest_year).toBeNull();
    const detail = await request(app).get('/api/companies/intensity-co');
    const m = detail.body.metrics.find((x) => x.key === 'intensity_ghg_revenue');
    expect(m.kind).toBe('intensity');
    expect(m.points[0].value).toBe(3.2);
    expect(METRICS.intensity_ghg_revenue.unit).toBe('tCO2e/INR crore');
    await expect(db.query(`INSERT INTO esg.metrics (company_id, report_id, metric, fiscal_year, value, unit, method)
                           VALUES ($1, $2, 'not_a_metric', 2025, 1, 't', 'table')`, [c.id, r.id])).rejects.toThrow();
  });

  it('applies one rule for public figures on the company page and in Ask', async () => {
    const c = await db.one(`INSERT INTO esg.companies (slug, name) VALUES ('one-rule-co', 'One Rule Co') RETURNING id`);
    const legacy = await db.one(`INSERT INTO esg.reports (company_id, source_type, status, fiscal_year) VALUES ($1, 'legacy', 'legacy', 2023) RETURNING id`, [c.id]);
    const r = await db.one(`INSERT INTO esg.reports (company_id, source_type, status, fiscal_year) VALUES ($1, 'upload', 'processed', 2024) RETURNING id`, [c.id]);
    const add = (report, metric, year, value, method, primary) => db.query(
      `INSERT INTO esg.metrics (company_id, report_id, metric, fiscal_year, value, unit, method, confidence, grounded, is_primary, page, quote)
       VALUES ($1, $2, $3, $4, $5, 'tCO2e', $6, 0.9, true, $7, 3, 'q')`, [c.id, report, metric, year, value, method, primary]);
    await add(legacy.id, 'ghg_scope1', 2023, 777777, 'legacy', true); // a v3 import that is still marked primary
    await add(r.id, 'ghg_scope1', 2024, 51234, 'table', true);
    await add(r.id, 'ghg_scope1', 2035, 20000, 'table', true); // a target
    await add(r.id, 'ghg_scope3', 2024, null, 'table', false); // printed as "-"
    const detail = await request(app).get('/api/companies/one-rule-co');
    const s1 = detail.body.metrics.find((m) => m.key === 'ghg_scope1').points;
    expect(s1.map((p) => [p.fiscal_year, p.value, p.method])).toEqual([[2024, 51234, 'table']]);
    expect(detail.body.metrics.find((m) => m.key === 'ghg_scope3').points[0].value).toBeNull();

    const { answerQuestion } = await import('../src/services/ask.js');
    let prompt = '';
    const llm = { configured: true, embeddingsProvider: 'none', chat: async ({ user }) => { prompt = user; return { text: 'ok', provider: 'test', model: 'm', latencyMs: 1 }; } };
    await answerQuestion({ db, llm, useVector: false }, { company: { id: c.id, name: 'One Rule Co' }, question: 'Why did scope 1 emissions change?' });
    expect(prompt).toContain('51,234');
    expect(prompt).not.toContain('777,777');
    expect(prompt).not.toContain('FY2035');
  });

  it('shows products, LCA and provenance, hiding personal details publicly', async () => {
    const c = await db.one(`INSERT INTO esg.companies (slug, name, sector, country) VALUES ('gravita-test', 'Gravita Test Ltd', 'Metals', 'India') RETURNING id`);
    const r = await db.one(
      `INSERT INTO esg.reports (company_id, source_type, status, fiscal_year, file_name, lca, provenance)
       VALUES ($1, 'local', 'processed', 2024, 'gravita_2024.pdf', $2, $3) RETURNING id`,
      [c.id, { status: 'yes', page: 25, quote: 'Yes, LCA was conducted' },
       { pdf: { title: 'BRSR 2024', author: 'A. Person', producer: 'Adobe PDF Library 17.0', created: '2024-08-23T12:49:13+05:30' },
         file: { sha256: 'ab'.repeat(32), size: 1234 }, source: { kind: 'local', file_name: 'gravita_2024.pdf', folder: 'downloaded_reports' } }],
    );
    await db.query(
      `INSERT INTO esg.products (company_id, report_id, fiscal_year, ord, name, nic_code, turnover_pct, raw_pct, page, quote)
       VALUES ($1,$2,2024,0,'Lead','24203',92.09,'92.09',2,'1 Lead 24203 92.09'), ($1,$2,2024,1,'Aluminium','24202',2.22,'2.22',2,'2 Aluminium 24202 2.22')`,
      [c.id, r.id],
    );
    await db.query(`INSERT INTO esg.jobs (kind, payload, company_id, report_id, status, logs) VALUES ('ingest_report', '{}', $1, $2, 'succeeded', $3)`,
      [c.id, r.id, JSON.stringify([{ message: 'Registered local file C:\\Users\\someone\\Desktop\\gravita_2024.pdf' }])]);

    const detail = await request(app).get('/api/companies/gravita-test');
    expect(detail.body.products.map((p) => p.name)).toEqual(['Lead', 'Aluminium']);
    expect(detail.body.lca).toMatchObject({ status: 'yes', page: 25, report_id: r.id });

    const pub = await request(app).get(`/api/reports/${r.id}`);
    expect(pub.body.report.provenance.pdf.author).toBeUndefined();
    expect(pub.body.report.provenance.pdf.producer).toBe('Adobe PDF Library 17.0');
    expect(pub.body.products).toHaveLength(2);
    expect(JSON.stringify(pub.body.job)).not.toContain('Users');
    const rev = await request(app).get(`/api/reports/${r.id}`).set(auth);
    expect(rev.body.report.provenance.pdf.author).toBe('A. Person');

    const found = await request(app).get('/api/products?q=lead');
    expect(found.body.data[0]).toMatchObject({ name: 'Lead', company_slug: 'gravita-test', nic_code: '24203' });
    expect((await request(app).get('/api/products?nic=2420')).body.data).toHaveLength(2);
    const all = await request(app).get('/api/products');
    expect(all.status).toBe(200);
    expect(all.body.totals).toMatchObject({ products: 2, companies: 1 });

    const sm = await request(app).get('/api/sitemap.xml');
    expect(sm.headers['content-type']).toMatch(/xml/);
    expect(sm.text).toContain('<loc>https://');
    expect(sm.text).toContain('/updates</loc>');
  });

  it('exports the directory as CSV', async () => {
    const c = await db.one(`INSERT INTO esg.companies (slug, name, sector) VALUES ('csv-co', '=CSV Co', 'Metals') RETURNING id`);
    const r = await db.one(`INSERT INTO esg.reports (company_id, source_type, status, fiscal_year) VALUES ($1, 'upload', 'processed', 2024) RETURNING id`, [c.id]);
    await db.query(`INSERT INTO esg.metrics (company_id, report_id, metric, fiscal_year, value, unit, method, confidence, grounded, is_primary, page, quote)
                    VALUES ($1, $2, 'ghg_scope1', 2024, 4321, 'tCO2e', 'table', 0.9, true, true, 4, 'q')`, [c.id, r.id]);
    const res = await request(app).get('/api/companies/export.csv?sector=Metals').set(auth);
    expect(res.status).toBe(200);
    expect(res.headers['content-type']).toMatch(/text\/csv/);
    expect(res.headers['content-disposition']).toMatch(/attachment; filename="greenorb-companies-/);
    const lines = res.text.replace(/^\uFEFF/, '').trim().split('\r\n');
    expect(lines[0]).toMatch(/^Company,Ticker,Sector,Country,Latest year,Scope 1/);
    const row = lines.find((l) => l.includes('CSV Co'));
    expect(row.startsWith("'=CSV Co")).toBe(true);
    expect(row).toContain(',4321,');
  });

  it('merges spelling variants of the same company', async () => {
    const a = await db.one(`INSERT INTO esg.companies (slug, name, country) VALUES ('beta-industries-limited-formerly-beta', 'Beta Industries Limited (formerly Beta)', 'India') RETURNING id`);
    const b = await db.one(`INSERT INTO esg.companies (slug, name, sector) VALUES ('beta-industries-ltd', 'Beta Industries Ltd', 'Chemicals') RETURNING id`);
    const other = await db.one(`INSERT INTO esg.companies (slug, name, country) VALUES ('beta-industries-ltd-2', 'Beta Industries Ltd.', 'Germany') RETURNING id`);
    await db.query(`INSERT INTO esg.reports (company_id, source_type, status, file_sha256) VALUES ($1, 'local', 'processed', 'aaa'), ($2, 'local', 'processed', 'aaa'), ($2, 'local', 'processed', 'bbb')`, [a.id, b.id]);
    const merged = await db.one('SELECT esg.merge_duplicate_companies() AS n');
    expect(merged.n).toBe(0); // the spellings name two different countries: never merged
    await db.query(`DELETE FROM esg.companies WHERE id = $1`, [other.id]);
    expect((await db.one('SELECT esg.merge_duplicate_companies() AS n')).n).toBe(1);
    const kept = await db.one(`SELECT id, name, slug, aliases, sector, country FROM esg.companies WHERE esg.company_key(name) = 'beta-industries'`);
    expect(kept.name).toBe('Beta Industries Ltd');
    expect(kept.sector).toBe('Chemicals');
    expect(kept.country).toBe('India');
    expect(kept.aliases).toContain('Beta Industries Limited (formerly Beta)');
    const reports = await db.query(`SELECT file_sha256 FROM esg.reports WHERE company_id = $1 ORDER BY file_sha256`, [kept.id]);
    expect(reports.map((x) => x.file_sha256)).toEqual(['aaa', 'bbb']);
    expect((await db.one('SELECT esg.merge_duplicate_companies() AS n')).n).toBe(0);
  });
});
