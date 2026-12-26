import { Router } from 'express';
import { z } from 'zod';
import { HttpError, isAdmin, notFound, pageQuery, parse, requireAdmin, roughRow, slugify } from '../http.js';
import { METRICS } from '../metrics.js';
import { canonicalCountryName, resolveCountry } from '../countries.js';
import { COMPANY_SERIES_SQL, PUBLIC_SERIES_SQL } from '../publicMetrics.js';
import { redactPaths } from '../redact.js';
import { buildSeries, deriveIntensity } from '../services/trends.js';
import { benchmark, sectorAsked, sectorKey } from '../services/benchmarks.js';
import { MEASURES, aggregateRegions } from '../services/regions.js';
import { buildCoverage, integrityChecks } from '../services/coverage.js';
import { CATALOG } from '../metrics.js';

const SORTS = {
  name: 'c.name',
  scope1: 's.scope1',
  scope2: 's.scope2',
  scope3: 's.scope3',
  disclosure: 's.disclosure_score',
  flags: 's.open_flags',
  year: 's.latest_year',
  intensity: 'intensity_ghg',
  updated: 'c.updated_at',
};

const listQuery = pageQuery.extend({
  q: z.string().trim().max(120).optional(),
  sector: z.string().trim().max(120).optional(),
  country: z.string().trim().max(120).optional(),
  city: z.string().trim().max(120).optional(),
  has_data: z.enum(['true', 'false', 'all']).optional(),
  sort: z.enum(Object.keys(SORTS)).default('name'),
  order: z.enum(['asc', 'desc']).optional(),
});

const likeEscape = (s) => s.replace(/[\\%_]/g, (m) => `\\${m}`);

export async function findCompany(db, slugOrId) {
  if (String(slugOrId).includes('\u0000') || String(slugOrId).length > 200) return null;
  const isId = /^\d{1,15}$/.test(String(slugOrId));
  const found = await db.one(`SELECT * FROM esg.companies WHERE ${isId ? 'id = $1::bigint' : 'slug = $1'}`, [String(slugOrId)]);
  if (found || isId) return found;
  // An address from before two entries of one organisation were merged ("basf-se") leads to the entry that was kept.
  return db.one(`SELECT c.* FROM esg.companies c WHERE EXISTS (SELECT 1 FROM unnest(c.aliases) a WHERE esg.slugify(a) = $1) ORDER BY c.id LIMIT 1`, [String(slugOrId)]);
}

export function companiesRouter({ db, config }) {
  const r = Router();

  r.get('/', async (req, res) => {
    const q = parse(listQuery, req.query);
    const order = q.order || (['name'].includes(q.sort) ? 'asc' : 'desc');
    const offset = (q.page - 1) * q.limit;
    const rows = await db.query(
      `WITH peer AS (
         -- Where each company's Scope 1 sits within its sector: the share of peers at or below it.
         SELECT ps.company_id, count(*) OVER (PARTITION BY pc.sector)::int AS n,
                round(100 * cume_dist() OVER (PARTITION BY pc.sector ORDER BY ps.scope1))::int AS pct
           FROM esg.company_summary ps JOIN esg.companies pc ON pc.id = ps.company_id
          WHERE ps.scope1 IS NOT NULL AND pc.sector IS NOT NULL
       )
       SELECT c.id, c.slug, c.name, c.ticker, c.sector, c.country, c.hq_city,
              s.latest_year, s.scope1, s.scope2, s.scope3, s.disclosure_score, s.data_confidence,
              s.open_flags, s.open_material_flags, s.report_count, s.assurance_level, s.has_legacy_data,
              CASE WHEN p.n >= 5 THEN p.pct END AS scope1_percentile, CASE WHEN p.n >= 5 THEN p.n END AS scope1_peers,
              -- Scope 1 + 2 per INR crore of revenue, as the latest report prints it.
              (SELECT pm.value FROM esg.public_metrics pm WHERE pm.company_id = c.id AND pm.metric = 'intensity_ghg_revenue'
                ORDER BY pm.fiscal_year DESC, pm.is_primary DESC, pm.confidence DESC LIMIT 1) AS intensity_ghg,
              -- Scope 1 by year, for the directory's trend line: the best public figure of each of the last six years.
              (SELECT json_agg(json_build_array(t.fiscal_year, t.value) ORDER BY t.fiscal_year)
                 FROM (SELECT DISTINCT ON (pm.fiscal_year) pm.fiscal_year, pm.value
                         FROM esg.public_metrics pm
                        WHERE pm.company_id = c.id AND pm.metric = 'ghg_scope1' AND pm.fiscal_year > s.latest_year - 6
                        ORDER BY pm.fiscal_year, pm.is_primary DESC, (pm.status = 'verified') DESC, pm.confidence DESC, pm.id DESC) t) AS scope1_trend,
              count(*) OVER () AS total
         FROM esg.companies c
         JOIN esg.company_summary s ON s.company_id = c.id
         LEFT JOIN peer p ON p.company_id = c.id
        WHERE ($1::text IS NULL OR c.name ILIKE '%' || $1 || '%' OR c.ticker ILIKE $1 OR EXISTS (
                SELECT 1 FROM unnest(c.aliases) a WHERE a ILIKE '%' || $1 || '%'))
          AND ($2::text IS NULL OR c.sector = coalesce(esg.sector_name($2), $2))
          AND ($3::text IS NULL OR c.country = $3)
          AND ($4::boolean IS NULL OR (s.latest_year IS NOT NULL) = $4)
          AND ($7::text IS NULL OR c.hq_city = $7)
        ORDER BY ${SORTS[q.sort]} ${order} NULLS LAST, c.name ASC
        LIMIT $5 OFFSET $6`,
      [
        q.q ? likeEscape(q.q) : null,
        q.sector || null,
        q.country || null,
        q.has_data === undefined || q.has_data === 'all' ? null : q.has_data === 'true',
        q.limit,
        offset,
        q.city || null,
      ],
    );
    const total = rows[0]?.total ?? 0;
    const reviewer = isAdmin(req, config);
    res.json({
      data: rows.map(({ total: _t, ...row }) => (reviewer ? row : roughRow(row))),
      page: q.page,
      limit: q.limit,
      total,
      totalPages: Math.max(1, Math.ceil(total / q.limit)),
    });
  });

  r.get('/facets', async (_req, res) => {
    const [sectors, countries] = await Promise.all([
      db.query(`SELECT sector AS value, count(*)::int AS count FROM esg.companies WHERE sector IS NOT NULL GROUP BY sector ORDER BY count DESC, sector`),
      db.query(`SELECT country AS value, count(*)::int AS count FROM esg.companies WHERE country IS NOT NULL GROUP BY country ORDER BY count DESC, country`),
    ]);
    res.json({ sectors, countries });
  });

  // Lightweight autocomplete for the ingest form.
  r.get('/suggest', async (req, res) => {
    const { q } = parse(z.object({ q: z.string().trim().min(1).max(80) }), req.query);
    const rows = await db.query(
      `SELECT id, slug, name, country FROM esg.companies
        WHERE name ILIKE $1 || '%' OR name ILIKE '% ' || $1 || '%'
        ORDER BY (name ILIKE $1 || '%') DESC, length(name) LIMIT 8`,
      [likeEscape(q)],
    );
    res.json(rows);
  });

  // The directory as a spreadsheet: same filters as the list, every matching company. The whole dataset in one
  // file is for reviewers; a visitor can save the rows on their screen from the page itself.
  r.get('/export.csv', requireAdmin(config), async (req, res) => {
    const q = parse(listQuery.omit({ page: true, limit: true }), req.query);
    const order = q.order || (['name'].includes(q.sort) ? 'asc' : 'desc');
    const rows = await db.query(
      `SELECT c.name, c.slug, c.ticker, c.sector, c.country, s.latest_year,
              s.scope1, s.scope2, s.scope3, s.scope12, s.energy_mwh, s.water_withdrawal_m3, s.water_consumption_m3, s.waste_t,
              s.disclosure_score, s.assurance_level, s.open_flags, s.open_material_flags, s.report_count,
              (SELECT string_agg(p.name, ' | ' ORDER BY p.ord) FROM esg.public_products p
                WHERE p.report_id = (SELECT report_id FROM esg.public_products WHERE company_id = c.id
                                      ORDER BY fiscal_year DESC NULLS LAST, report_id DESC LIMIT 1)) AS products
         FROM esg.companies c
         JOIN esg.company_summary s ON s.company_id = c.id
        WHERE ($1::text IS NULL OR c.name ILIKE '%' || $1 || '%' OR c.ticker ILIKE $1)
          AND ($2::text IS NULL OR c.sector = coalesce(esg.sector_name($2), $2))
          AND ($3::text IS NULL OR c.country = $3)
          AND ($4::boolean IS NULL OR (s.latest_year IS NOT NULL) = $4)
        ORDER BY ${SORTS[q.sort]} ${order} NULLS LAST, c.name ASC
        LIMIT 10000`,
      [
        q.q ? likeEscape(q.q) : null,
        q.sector || null,
        q.country || null,
        q.has_data === 'all' ? null : q.has_data !== 'false',
      ],
    );
    // Links point at the web app (the first https origin allowed to call this API).
    const web = config.ALLOWED_ORIGINS.find((o) => o.startsWith('https://')) || '';
    const cols = [
      ['Company', (r) => r.name], ['Ticker', (r) => r.ticker], ['Sector', (r) => r.sector], ['Country', (r) => r.country],
      ['Latest year', (r) => r.latest_year], ['Scope 1 (tCO2e)', (r) => r.scope1], ['Scope 2 (tCO2e)', (r) => r.scope2],
      ['Scope 3 (tCO2e)', (r) => r.scope3], ['Scope 1+2 (tCO2e)', (r) => r.scope12], ['Energy (MWh)', (r) => r.energy_mwh],
      ['Water withdrawn (m3)', (r) => r.water_withdrawal_m3], ['Water consumed (m3)', (r) => r.water_consumption_m3], ['Waste (t)', (r) => r.waste_t], ['Data coverage (0-100)', (r) => r.disclosure_score],
      ['Assurance', (r) => r.assurance_level], ['Open flags', (r) => r.open_flags], ['Medium or high flags', (r) => r.open_material_flags],
      ['Reports', (r) => r.report_count], ['Products and services', (r) => r.products],
      ['GreenOrb page', (r) => `${web}/companies/${r.slug}`],
    ];
    const lines = [cols.map(([h]) => csvCell(h)).join(',')];
    for (const row of rows) lines.push(cols.map(([, get]) => csvCell(get(row))).join(','));
    res.set('Content-Type', 'text/csv; charset=utf-8');
    res.set('Content-Disposition', `attachment; filename="greenorb-companies-${new Date().toISOString().slice(0, 10)}.csv"`);
    res.send('\uFEFF' + lines.join('\r\n') + '\r\n');
  });

  r.get('/:slug', async (req, res) => {
    const company = await findCompany(db, req.params.slug);
    if (!company) throw notFound('Company');
    const [summary, reports, flags, series, products, lca, disclosure, held] = await Promise.all([
      db.one(`SELECT * FROM esg.company_summary WHERE company_id = $1`, [company.id]),
      db.query(
        `SELECT id, title, file_name, fiscal_year, period_label, source_type, source_url, status, assurance_level,
                assurance_provider, page_count, frameworks, processed_at, created_at, error,
                (SELECT count(*) FROM esg.public_metrics m WHERE m.report_id = r.id) AS metric_count,
                (SELECT count(*) FROM esg.public_flags f WHERE f.report_id = r.id AND f.status = 'open') AS open_flags
           FROM esg.reports r WHERE company_id = $1 AND ($2::boolean OR r.status <> 'misfiled')
          ORDER BY fiscal_year DESC NULLS LAST, created_at DESC`,
        [company.id, isAdmin(req, config)],
      ),
      db.query(
        `SELECT id, report_id, metric_id, code, severity, title, detail, evidence, status, review_note, reviewed_at, created_at
           FROM esg.public_flags WHERE company_id = $1
          ORDER BY (status = 'open') DESC,
                   CASE severity WHEN 'high' THEN 0 WHEN 'medium' THEN 1 WHEN 'low' THEN 2 ELSE 3 END, created_at DESC`,
        [company.id],
      ),
      db.query(COMPANY_SERIES_SQL, [company.id]),
      // Products and services from the latest report that lists them (BRSR Section A).
      db.query(
        `SELECT p.name, p.nic_code, p.turnover_pct, p.raw_pct, p.page, p.report_id, p.fiscal_year
           FROM esg.public_products p
          WHERE p.report_id = (SELECT report_id FROM esg.public_products WHERE company_id = $1
                                ORDER BY fiscal_year DESC NULLS LAST, report_id DESC LIMIT 1)
          ORDER BY p.ord`,
        [company.id],
      ),
      db.one(
        `SELECT id AS report_id, fiscal_year, lca FROM esg.reports
          WHERE company_id = $1 AND lca IS NOT NULL AND status <> 'misfiled' ORDER BY fiscal_year DESC NULLS LAST, id DESC LIMIT 1`,
        [company.id],
      ),
      // What the latest report says about itself: that nobody outside checked its data (never counted as a flag).
      db.query(
        `SELECT f.code, f.title, f.detail, f.evidence, f.report_id FROM esg.flags f
          WHERE f.company_id = $1 AND f.status = 'open' AND esg.flag_audience(f.code) = 'disclosure'
            AND f.report_id = (SELECT id FROM esg.reports WHERE company_id = $1 AND status = 'processed'
                                ORDER BY fiscal_year DESC NULLS LAST, processed_at DESC NULLS LAST, id DESC LIMIT 1)
          ORDER BY f.code`,
        [company.id],
      ),
      // Figures held back because nothing proves them or something contradicts them: counted per measure, not shown.
      db.query(`SELECT m.metric, max(m.fiscal_year)::int AS year, count(*)::int AS n FROM esg.metrics m JOIN esg.reports r ON r.id = m.report_id
                 WHERE m.company_id = $1 AND m.held_reason IS NOT NULL AND m.status = 'extracted' AND r.status <> 'misfiled'
                 GROUP BY m.metric`, [company.id]),
    ]);
    const metrics = {};
    for (const row of series) {
      (metrics[row.metric] ||= { key: row.metric, ...METRICS[row.metric], points: [] }).points.push(row);
    }
    // Why a report could not be read is for reviewers: the text can hold a file path from the reading computer.
    const shown = isAdmin(req, config) ? reports : reports.map(({ error, ...x }) => redactPaths({ ...x, unreadable: Boolean(error) && x.status === 'failed' }));
    res.json({
      company, summary, reports: shown, flags, disclosure, metrics: Object.values(metrics), products,
      held_figures: held.reduce((a, h) => a + h.n, 0),
      // Read but not proven, with the newest year of each: the page must not say that the company leaves these out.
      held_metrics: Object.fromEntries(held.map((h) => [h.metric, h.year])),
      lca: lca ? { report_id: lca.report_id, fiscal_year: lca.fiscal_year, ...lca.lca } : null,
    });
  });

  // Multi-year series per metric with year-on-year change and compound growth, ready to draw.
  r.get('/:slug/series', async (req, res) => {
    const company = await findCompany(db, req.params.slug);
    if (!company) throw notFound('Company');
    const [rows, spread] = await Promise.all([
      db.query(PUBLIC_SERIES_SQL, [company.id]),
      // The same metric and year read from two reports with figures more than 5% apart: a restatement.
      db.query(
        `SELECT metric, fiscal_year FROM esg.public_metrics WHERE company_id = $1
          GROUP BY metric, fiscal_year
         HAVING count(DISTINCT report_id) > 1 AND max(value) - min(value) > 0.05 * max(value)`,
        [company.id],
      ),
    ]);
    const restated = new Map();
    for (const s of spread) (restated.get(s.metric) || restated.set(s.metric, new Set()).get(s.metric)).add(s.fiscal_year);
    const byMetric = new Map();
    for (const row of rows) {
      const { quote, page, report_id: reportId, raw_value: rawValue, raw_unit: rawUnit, period_label: periodLabel, id, metric, ...rest } = row;
      (byMetric.get(metric) || byMetric.set(metric, []).get(metric)).push({
        ...rest, metric_id: id, period_label: periodLabel, raw_value: rawValue, raw_unit: rawUnit, source: { report_id: reportId, page, quote },
      });
    }
    const metrics = Object.entries(METRICS)
      .filter(([key]) => byMetric.has(key))
      .map(([key, def]) => ({ key, ...def, ...buildSeries(byMetric.get(key), { kind: def.kind, restated: restated.get(key) }) }));
    const years = rows.map((x) => x.fiscal_year);
    res.json({
      company: { slug: company.slug, name: company.name, sector: company.sector, country: company.country },
      first_year: years.length ? Math.min(...years) : null,
      last_year: years.length ? Math.max(...years) : null,
      metrics,
      // Intensity computed here from two sourced figures; shown as "derived", after any figure the report prints itself.
      derived: deriveIntensity(byMetric),
    });
  });

  // Which metric is covered in which year (reported, printed as nil, rejected, not found), and integrity checks.
  r.get('/:slug/coverage', async (req, res) => {
    const company = await findCompany(db, req.params.slug);
    if (!company) throw notFound('Company');
    const [pub, other, spread] = await Promise.all([
      db.query(PUBLIC_SERIES_SQL, [company.id]),
      db.query(
        `SELECT m.metric, m.fiscal_year, m.value, m.status, m.report_id, m.page
           FROM esg.metrics m JOIN esg.reports r ON r.id = m.report_id
          WHERE m.company_id = $1 AND m.method <> 'legacy' AND r.status <> 'misfiled' AND (m.value IS NULL OR m.status = 'rejected')
            AND m.fiscal_year <= LEAST(coalesce(r.fiscal_year, 9999), EXTRACT(YEAR FROM now())::int)`,
        [company.id],
      ),
      db.query(
        `SELECT metric, fiscal_year FROM esg.public_metrics WHERE company_id = $1
          GROUP BY metric, fiscal_year HAVING count(DISTINCT report_id) > 1 AND max(value) - min(value) > 0.05 * max(value)`,
        [company.id],
      ),
    ]);
    const byKey = new Map();
    for (const row of pub) (byKey.get(row.metric) || byKey.set(row.metric, []).get(row.metric)).push(row);
    const restated = new Map();
    for (const s of spread) (restated.get(s.metric) || restated.set(s.metric, new Set()).get(s.metric)).add(s.fiscal_year);
    res.json({ company: { slug: company.slug, name: company.name }, ...buildCoverage(pub, other, CATALOG), checks: integrityChecks(byKey, restated) });
  });

  const companyBody = z.object({
    name: z.string().trim().min(2).max(200),
    ticker: z.string().trim().max(20).nullish(),
    sector: z.string().trim().max(120).nullish(),
    industry: z.string().trim().max(120).nullish(),
    country: z.string().trim().max(120).nullish(),
    hq_city: z.string().trim().max(120).nullish(),
    lat: z.number().min(-90).max(90).nullish(),
    lng: z.number().min(-180).max(180).nullish(),
    website: z.string().trim().url().max(300).nullish(),
    description: z.string().trim().max(2000).nullish(),
  });

  r.post('/', requireAdmin(config), async (req, res) => {
    const b = parse(companyBody, req.body);
    const slug = slugify(b.name);
    const exists = await db.one(`SELECT id FROM esg.companies WHERE slug = $1`, [slug]);
    if (exists) throw new HttpError(409, 'A company with this name already exists.');
    const row = await db.one(
      `INSERT INTO esg.companies (slug, name, ticker, sector, industry, country, hq_city, lat, lng, location_precision, website, description)
       VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12) RETURNING *`,
      [
        slug, b.name, b.ticker ?? null, b.sector ?? null, b.industry ?? null,
        canonicalCountryName(b.country) || b.country || null, b.hq_city ?? null,
        b.lat ?? null, b.lng ?? null, b.lat != null && b.lng != null ? 'exact' : null,
        b.website ?? null, b.description ?? null,
      ],
    );
    res.status(201).json(row);
  });

  r.patch('/:slug', requireAdmin(config), async (req, res) => {
    const company = await findCompany(db, req.params.slug);
    if (!company) throw notFound('Company');
    const b = parse(companyBody.partial(), req.body);
    if (b.country) b.country = canonicalCountryName(b.country) || b.country;
    if ((b.lat == null) !== (b.lng == null)) throw new HttpError(400, 'Provide both lat and lng.');
    if (b.lat != null) b.location_precision = 'exact';
    const fields = Object.entries(b).filter(([k]) => k !== 'name' || b.name);
    if (!fields.length) return res.json(company);
    const sets = fields.map(([k], i) => `${k} = $${i + 2}`).join(', ');
    const row = await db.one(`UPDATE esg.companies SET ${sets} WHERE id = $1 RETURNING *`, [company.id, ...fields.map(([, v]) => v)]);
    await db.query(`INSERT INTO esg.audit_log (actor, action, entity, entity_id, data) VALUES ($1,'update','company',$2,$3)`, [
      req.actor, company.id, JSON.stringify({ before: Object.fromEntries(fields.map(([k]) => [k, company[k] ?? null])), after: b }),
    ]);
    res.json(row);
  });

  return r;
}

/** Peer benchmarks: how a metric is distributed across the companies of one sector. */
export function benchmarksRouter({ db }) {
  const r = Router();
  r.get('/', async (req, res) => {
    const q = parse(
      z.object({
        sector: z.string().trim().min(2).max(120),
        metric: z.enum(Object.keys(METRICS)),
        fy: z.coerce.number().int().min(1990).max(2100).optional(),
        company: z.string().trim().max(120).optional(),
      }),
      req.query,
    );
    const key = sectorKey(await sectorAsked(db, q.sector));
    const sectors = (await db.query(`SELECT DISTINCT sector FROM esg.companies WHERE sector IS NOT NULL`)).map((x) => x.sector).filter((x) => sectorKey(x) === key);
    // One figure per company: the requested year, or else its latest within the two most recent years the sector has.
    const rows = sectors.length
      ? await db.query(
          `WITH best AS (
             SELECT DISTINCT ON (m.company_id, m.fiscal_year) m.company_id, m.fiscal_year, m.value, m.unit, m.boundary
               FROM esg.public_metrics m JOIN esg.companies c ON c.id = m.company_id
              WHERE m.metric = $1 AND c.sector = ANY($2) AND ($3::int IS NULL OR m.fiscal_year = $3)
              ORDER BY m.company_id, m.fiscal_year, m.is_primary DESC, (m.status = 'verified') DESC, m.confidence DESC, m.id DESC
           ), recent AS (SELECT max(fiscal_year) AS y FROM best)
           SELECT DISTINCT ON (b.company_id) c.slug, c.name, b.value, b.unit, b.boundary, b.fiscal_year
             FROM best b JOIN esg.companies c ON c.id = b.company_id, recent
            WHERE b.fiscal_year >= recent.y - 1
            ORDER BY b.company_id, b.fiscal_year DESC`,
          [q.metric, sectors, q.fy ?? null],
        )
      : [];
    const stats = benchmark(rows);
    const years = [...new Set(rows.map((x) => x.fiscal_year))].sort();
    const mine = q.company && !stats.insufficient ? stats.companies.find((c) => c.slug === q.company) || null : null;
    res.json({
      sector: sectors[0] || q.sector,
      sector_spellings: sectors,
      metric: { key: q.metric, ...METRICS[q.metric] },
      fiscal_years: years,
      basis: q.fy ? `FY${q.fy}` : 'latest year per company, within the two most recent years',
      ...stats,
      company: q.company ? mine : undefined,
    });
  });
  return r;
}

export function globeRouter({ db, config }) {
  const r = Router();
  const query = z.object({
    sector: z.string().trim().max(120).optional(),
    country: z.string().trim().max(120).optional(),
    fy: z.coerce.number().int().min(1990).max(2100).optional(),
  });

  /** Companies with figures and a place. Latest year per company, or one fiscal year when ?fy= is given. */
  async function load(q) {
    const all = await db.query(
      `SELECT c.slug, c.name, c.sector, c.country, c.hq_city, c.hq_state, c.lat, c.lng, c.location_precision,
              coalesce(v.fy, s.latest_year) AS latest_year,
              CASE WHEN $1::int IS NULL THEN s.scope1 ELSE v.scope1 END AS scope1,
              CASE WHEN $1::int IS NULL THEN s.scope2 ELSE v.scope2 END AS scope2,
              CASE WHEN $1::int IS NULL THEN s.scope3 ELSE v.scope3 END AS scope3,
              s.open_flags, s.open_material_flags, s.disclosure_score, s.assurance_level,
              (SELECT pm.value FROM esg.public_metrics pm WHERE pm.company_id = c.id AND pm.metric = 'intensity_ghg_revenue'
                  AND ($1::int IS NULL OR pm.fiscal_year = $1)
                ORDER BY pm.fiscal_year DESC, pm.is_primary DESC, pm.confidence DESC LIMIT 1) AS intensity_ghg
         FROM esg.companies c JOIN esg.company_summary s ON s.company_id = c.id
         LEFT JOIN (
           SELECT company_id, $1::int AS fy,
                  max(value) FILTER (WHERE metric = 'ghg_scope1') AS scope1,
                  coalesce(max(value) FILTER (WHERE metric = 'ghg_scope2_market'), max(value) FILTER (WHERE metric = 'ghg_scope2_location'),
                           max(value) FILTER (WHERE metric = 'ghg_scope2')) AS scope2,
                  max(value) FILTER (WHERE metric = 'ghg_scope3') AS scope3
             FROM esg.public_metrics WHERE fiscal_year = $1 AND is_primary AND metric LIKE 'ghg_%' GROUP BY company_id
         ) v ON v.company_id = c.id
        WHERE s.latest_year IS NOT NULL AND ($1::int IS NULL OR v.company_id IS NOT NULL)`,
      [q.fy ?? null],
    );
    const wanted = sectorKey(await sectorAsked(db, q.sector));
    const rows = all.filter((x) => (!q.sector || sectorKey(x.sector) === wanted) && (!q.country || x.country === q.country));
    const points = [];
    for (const row of rows) {
      let { lat, lng } = row;
      let precision = row.location_precision;
      if (lat == null || lng == null) {
        const country = resolveCountry(row.country);
        if (!country) continue;
        ({ lat, lng } = country);
        precision = 'country';
      }
      points.push({ ...row, lat, lng, location_precision: precision });
    }
    return { points, unplaced: rows.length - points.length };
  }

  // ?sector= narrows the map to one sector (spellings grouped as in the benchmarks), ?country= to one country,
  // ?fy= to the figures of one fiscal year instead of each company's latest.
  r.get('/', async (req, res) => {
    const q = parse(query, req.query);
    const [data, years] = await Promise.all([
      load(q),
      db.query(`SELECT DISTINCT fiscal_year FROM esg.public_metrics WHERE metric LIKE 'ghg_%' ORDER BY fiscal_year DESC LIMIT 12`),
    ]);
    const points = isAdmin(req, config) ? data.points : data.points.map(roughRow);
    res.json({ ...data, points, fiscal_year: q.fy ?? null, years: years.map((y) => y.fiscal_year) });
  });

  // Totals by country or state for one measure: count, sum (for emissions), median (five or more companies).
  r.get('/regions', async (req, res) => {
    const q = parse(query.extend({ by: z.enum(['country', 'state']).default('country'), measure: z.enum(Object.keys(MEASURES)).default('scope12') }), req.query);
    const { points } = await load(q);
    res.json({ by: q.by, measure: q.measure, fiscal_year: q.fy ?? null, basis: q.fy ? `FY${q.fy}` : 'latest year per company', regions: aggregateRegions(points, q) });
  });
  return r;
}

/** CSV cell: quoted when needed; text that a spreadsheet would run as a formula is neutralised. */
export function csvCell(v) {
  if (v === null || v === undefined) return '';
  if (typeof v === 'number') return Number.isFinite(v) ? String(v) : '';
  let s = String(v);
  if (/^[=+\-@\t\r]/.test(s)) s = `'${s}`;
  return /[",\r\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
}

export function productsRouter({ db }) {
  const r = Router();
  // Who sells what: product and service lines from each company's latest BRSR.
  r.get('/', async (req, res) => {
    const q = parse(
      z.object({
        q: z.string().trim().max(120).optional(),
        nic: z.string().trim().regex(/^\d{1,5}$/).optional(),
        limit: z.coerce.number().int().min(1).max(200).default(50),
      }),
      req.query,
    );
    const browse = !q.q && !q.nic;
    const rows = await db.query(
      `WITH latest AS (
         SELECT DISTINCT ON (company_id) company_id, report_id
           FROM esg.public_products ORDER BY company_id, fiscal_year DESC NULLS LAST, report_id DESC
       )
       SELECT p.name, p.nic_code, p.turnover_pct, p.page, p.report_id, p.fiscal_year,
              c.slug AS company_slug, c.name AS company_name, c.sector, c.country
         FROM esg.public_products p
         JOIN latest l ON l.report_id = p.report_id
         JOIN esg.companies c ON c.id = p.company_id
        WHERE ($1::text IS NULL OR p.name ILIKE '%' || $1 || '%')
          AND ($2::text IS NULL OR p.nic_code LIKE $2 || '%')
        ORDER BY ${browse ? 'c.name, p.ord' : 'p.turnover_pct DESC NULLS LAST, c.name'}
        LIMIT $3`,
      [q.q ? likeEscape(q.q) : null, q.nic || null, q.limit],
    );
    const totals = await db.one(
      `SELECT count(*)::int AS products, count(DISTINCT company_id)::int AS companies FROM esg.public_products p
        WHERE p.report_id IN (SELECT DISTINCT ON (company_id) report_id FROM esg.public_products ORDER BY company_id, fiscal_year DESC NULLS LAST, report_id DESC)`,
    );
    res.json({ data: rows, totals });
  });
  return r;
}
