import { Router } from 'express';
import { rateLimit } from 'express-rate-limit';
import { z } from 'zod';
import { HttpError, isAdmin, notFound, parse, requireAdmin } from '../http.js';
import { answerQuestion } from '../services/ask.js';
import { MAX_COMPANIES, compareCompanies } from '../services/askCompare.js';
import { sectorAsked, sectorKey } from '../services/benchmarks.js';
import { issueSession, visitorKey } from '../security.js';
import { findCompany } from './companies.js';

export function statsRouter({ db }) {
  const r = Router();
  r.get('/', async (_req, res) => {
    const [totals, sectors, recentFlags, recentReports, flagCodes, coverage, movers] = await Promise.all([
      db.one(`SELECT
          (SELECT count(*) FROM esg.companies) AS companies,
          (SELECT count(*) FROM esg.public_metrics) AS metrics_public,
          (SELECT count(*) FROM esg.reports WHERE status = 'processed') AS reports_processed,
          (SELECT count(*) FROM esg.reports WHERE status IN ('queued','processing')) AS reports_pending,
          (SELECT count(*) FROM esg.reports WHERE status = 'failed') AS reports_failed,
          (SELECT count(*) FROM esg.metrics WHERE method <> 'legacy' AND status <> 'rejected') AS metrics_extracted,
          (SELECT count(*) FROM esg.metrics WHERE method <> 'legacy' AND grounded AND status <> 'rejected') AS metrics_grounded,
          (SELECT count(*) FROM esg.metrics WHERE status = 'verified') AS metrics_verified,
          (SELECT count(*) FROM esg.metrics WHERE method = 'legacy') AS metrics_legacy,
          (SELECT count(*) FROM esg.metrics WHERE held_reason IS NOT NULL AND status = 'extracted') AS metrics_held,
          (SELECT count(*) FROM esg.public_flags WHERE status = 'open') AS open_flags,
          (SELECT count(*) FROM esg.public_flags WHERE status = 'open' AND severity IN ('high','medium')) AS open_material_flags,
          (SELECT count(DISTINCT company_id) FROM esg.public_flags WHERE status = 'open') AS companies_flagged`),
      db.query(`SELECT coalesce(c.sector, 'Unclassified') AS sector, count(*)::int AS companies
                  FROM esg.companies c WHERE EXISTS (SELECT 1 FROM esg.metrics m WHERE m.company_id = c.id AND m.method <> 'legacy')
                 GROUP BY 1 ORDER BY 2 DESC, 1 LIMIT 12`),
      db.query(`SELECT f.id, f.code, f.severity, f.title, f.created_at, f.report_id, c.slug AS company_slug, c.name AS company_name
                  FROM esg.public_flags f JOIN esg.companies c ON c.id = f.company_id
                 WHERE f.status = 'open'
                 ORDER BY CASE f.severity WHEN 'high' THEN 0 WHEN 'medium' THEN 1 WHEN 'low' THEN 2 ELSE 3 END, f.created_at DESC
                 LIMIT 8`),
      db.query(`SELECT r.id, r.title, r.file_name, r.fiscal_year, r.status, r.processed_at, r.created_at, r.assurance_level,
                       c.slug AS company_slug, c.name AS company_name,
                       (SELECT count(*) FROM esg.public_metrics m WHERE m.report_id = r.id) AS metric_count
                  FROM esg.reports r JOIN esg.companies c ON c.id = r.company_id
                 WHERE r.status NOT IN ('legacy', 'misfiled')
                 ORDER BY coalesce(r.processed_at, r.created_at) DESC LIMIT 6`),
      db.query(`SELECT code, count(*)::int AS n FROM esg.public_flags WHERE status = 'open' GROUP BY code ORDER BY n DESC`),
      // What GreenOrb can show of the companies with figures, for their latest year.
      db.one(`SELECT count(*)::int AS companies,
                     count(scope1)::int AS scope1, count(scope2)::int AS scope2, count(scope3)::int AS scope3,
                     count(energy_mwh)::int AS energy, count(water_m3)::int AS water, count(waste_t)::int AS waste,
                     count(*) FILTER (WHERE assurance_level IN ('limited', 'reasonable'))::int AS assured,
                     (percentile_cont(0.5) WITHIN GROUP (ORDER BY disclosure_score))::int AS median_disclosure
                FROM esg.company_summary WHERE latest_year IS NOT NULL`),
      // Largest changes in Scope 1 between a company's two latest consecutive years. A list of extremes finds every
      // mistake there is, so both years must stand in the same printed row. Left out: a change of boundary between the
      // years, a base under 1,000 t, and jumps of three times or more.
      db.query(`WITH s AS (
                  SELECT DISTINCT ON (company_id, fiscal_year) company_id, fiscal_year, value, boundary, report_id, page, quote
                    FROM esg.public_metrics WHERE metric = 'ghg_scope1'
                   ORDER BY company_id, fiscal_year, is_primary DESC, (status = 'verified') DESC, confidence DESC, id DESC
                ), pair AS (
                  SELECT a.company_id, a.fiscal_year, a.value AS now, b.value AS prev, round(((a.value - b.value) / b.value * 100)::numeric, 1)::float AS pct
                    -- both years as one report prints them, so the boundary and the method are the same
                    FROM s a JOIN s b ON b.company_id = a.company_id AND b.fiscal_year = a.fiscal_year - 1
                         AND b.report_id = a.report_id AND b.page IS NOT DISTINCT FROM a.page AND b.quote IS NOT DISTINCT FROM a.quote
                   WHERE a.fiscal_year = (SELECT max(x.fiscal_year) FROM s x WHERE x.company_id = a.company_id)
                     AND b.value >= 1000 AND a.value > 0 AND a.value < 3 * b.value AND b.value < 3 * a.value
                     AND NOT (a.boundary IS NOT NULL AND b.boundary IS NOT NULL AND lower(a.boundary) <> lower(b.boundary))
                ), ranked AS (
                  SELECT p.*, row_number() OVER (ORDER BY p.pct) AS down, row_number() OVER (ORDER BY p.pct DESC) AS up FROM pair p WHERE abs(p.pct) >= 0.5
                )
                SELECT c.slug, c.name, c.sector, r.fiscal_year, r.now, r.prev, r.pct
                  FROM ranked r JOIN esg.companies c ON c.id = r.company_id
                 WHERE r.down <= 4 OR r.up <= 4 ORDER BY r.pct`),
    ]);
    totals.companies_with_data = coverage.companies; // the companies the directory lists as having figures
    res.json({ totals, sectors, recent_flags: recentFlags, recent_reports: recentReports, open_flags_by_code: flagCodes, coverage, movers });
  });
  return r;
}

/** How the reading pipeline is doing: why jobs fail, why reports come back empty, and how old the queue is. Reviewers only. */
export function pipelineRouter({ db, config }) {
  const r = Router();
  r.get('/', requireAdmin(config), async (_req, res) => {
    const [queue, failures, zero, llm, recent, workers, timings, notes, held, unchecked] = await Promise.all([
      db.one(`SELECT count(*) FILTER (WHERE status = 'queued')::int AS queued,
                     count(*) FILTER (WHERE status = 'running')::int AS running,
                     count(*) FILTER (WHERE status = 'failed')::int AS failed,
                     count(*) FILTER (WHERE status = 'succeeded' AND finished_at > now() - interval '24 hours')::int AS succeeded_24h,
                     extract(epoch FROM now() - min(created_at) FILTER (WHERE status = 'queued' AND run_after <= now()))::int AS oldest_queued_s,
                     max(coalesce(locked_at, finished_at)) FILTER (WHERE attempts > 0) AS worker_last_seen
                FROM esg.jobs`),
      db.query(`SELECT coalesce(error_code, 'not recorded') AS code, count(*)::int AS n, max(updated_at) AS latest
                  FROM esg.reports WHERE status = 'failed' GROUP BY 1 ORDER BY n DESC`),
      db.query(`SELECT coalesce(r.zero_reason, 'not recorded') AS reason, count(*)::int AS n
                  FROM esg.reports r
                 WHERE r.status = 'processed' AND NOT EXISTS (SELECT 1 FROM esg.metrics m WHERE m.report_id = r.id AND m.status <> 'rejected' AND m.value IS NOT NULL)
                 GROUP BY 1 ORDER BY n DESC`),
      db.query(`SELECT coalesce(llm_status, 'not recorded') AS status, count(*)::int AS n FROM esg.reports WHERE status = 'processed' GROUP BY 1 ORDER BY n DESC`),
      db.query(`SELECT r.id, r.error_code, r.error, r.updated_at, c.name AS company_name, c.slug AS company_slug
                  FROM esg.reports r JOIN esg.companies c ON c.id = r.company_id
                 WHERE r.status = 'failed' ORDER BY r.updated_at DESC LIMIT 15`),
      // Heartbeats (migration 014). A worker silent for two minutes is not counted as alive.
      db.query(`SELECT id, version, state, mode, llm, jobs_done, started_at, last_seen,
                       (state <> 'stopped' AND last_seen > now() - interval '2 minutes') AS alive
                  FROM esg.workers WHERE last_seen > now() - interval '7 days' ORDER BY last_seen DESC LIMIT 12`).catch(() => []),
      // Median and slowest seconds per stage over the last 100 reports read.
      db.query(`SELECT t.key AS stage, count(*)::int AS reports,
                       round((percentile_cont(0.5) WITHIN GROUP (ORDER BY t.value::numeric))::numeric, 2)::float AS median_s,
                       round(max(t.value::numeric), 2)::float AS max_s
                  FROM (SELECT stats FROM esg.reports WHERE status = 'processed' AND stats ? 'timings' ORDER BY processed_at DESC LIMIT 100) r,
                       jsonb_each_text(r.stats->'timings') t
                 GROUP BY t.key ORDER BY median_s DESC`),
      // Notes on GreenOrb's own reading and disclosure facts: never shown as flags against a company.
      db.query(`SELECT code, esg.flag_audience(code) AS audience, count(*)::int AS n FROM esg.flags
                 WHERE status = 'open' AND esg.flag_audience(code) <> 'signal' GROUP BY code ORDER BY n DESC`),
      // Figures held back because they disagree with the same company's other figures (worker `audit`).
      db.one(`SELECT count(*)::int AS figures, count(DISTINCT company_id)::int AS companies, count(DISTINCT report_id)::int AS reports
                FROM esg.metrics WHERE held_reason IS NOT NULL AND status = 'extracted'`),
      // Signals raised under older rules, hidden until the worker's `reflag` has checked them. A signal hidden
      // because its figure is held is not waiting for anything: it returns if the hold is lifted.
      db.one(`SELECT count(*)::int AS n FROM esg.flags f
               WHERE f.status = 'open' AND esg.flag_audience(f.code) = 'signal' AND f.id NOT IN (SELECT id FROM esg.public_flags)
                 AND NOT EXISTS (SELECT 1 FROM esg.metrics m WHERE m.id = f.metric_id AND m.held_reason IS NOT NULL AND m.status <> 'verified')`),
    ]);
    res.json({
      reader_notes: notes, held_figures: held, signals_awaiting_recheck: unchecked.n,
      queue, failures_by_code: failures, empty_reports_by_reason: zero, llm_status: llm, recent_failures: recent,
      workers, workers_alive: workers.filter((w) => w.alive).length, stage_timings: timings,
      empty_reports: zero.reduce((a, x) => a + x.n, 0),
    });
  });
  return r;
}

export function askRouter({ db, config, llm, features }) {
  const r = Router();
  const skip = (req) => isAdmin(req, config);
  const limit = (windowMs, n, error, keyGenerator = visitorKey(config)) =>
    rateLimit({ windowMs, limit: n, keyGenerator, standardHeaders: 'draft-7', legacyHeaders: false, skip, message: { error } });
  const DAY = 24 * 60 * 60 * 1000;
  // Each question uses the site's free AI allowance, which one visitor must not be able to spend for everyone.
  const limiter = [
    limit(60 * 1000, config.ASK_RATE_LIMIT_PER_MIN, 'Too many questions. Please wait a minute.'),
    limit(DAY, config.ASK_DAILY_LIMIT, 'You have asked a lot of questions today. Please come back tomorrow.'),
    limit(DAY, config.ASK_DAILY_TOTAL, 'GreenOrb has answered all the questions it can today. Please come back tomorrow.', () => 'site'),
  ];
  r.post('/', ...limiter, async (req, res) => {
    const b = parse(
      z.object({
        company: z.string().trim().min(1).max(120),
        question: z.string().trim().min(3).max(500),
        report_id: z.number().int().positive().optional(),
      }),
      req.body,
    );
    const company = await findCompany(db, b.company);
    if (!company) throw notFound('Company');
    try {
      const out = await answerQuestion({ db, llm, useVector: features.vector }, { company, question: b.question, reportId: b.report_id ?? null });
      res.json(out);
    } catch (err) {
      if (/LLM provider/.test(err.message)) throw new HttpError(503, 'The answer service is temporarily unavailable. Try again shortly.');
      throw err;
    }
  });
  // The same question put to several companies: named ones (2 to 8), or the companies of a sector with the most figures.
  r.post('/compare', ...limiter, async (req, res) => {
    const b = parse(
      z.object({
        question: z.string().trim().min(3).max(500),
        companies: z.array(z.string().trim().min(1).max(120)).min(2).max(MAX_COMPANIES).optional(),
        sector: z.string().trim().min(2).max(120).optional(),
      }).refine((x) => x.companies || x.sector, { message: 'Give two to eight companies, or a sector.' }),
      req.body,
    );
    let companies;
    if (b.companies) {
      const found = await Promise.all([...new Set(b.companies)].map((c) => findCompany(db, c)));
      if (found.some((c) => !c)) throw notFound('Company');
      companies = found;
    } else {
      const all = await db.query(
        `SELECT c.id, c.slug, c.name, c.sector, (SELECT count(*) FROM esg.public_metrics m WHERE m.company_id = c.id) AS figures
           FROM esg.companies c WHERE c.sector IS NOT NULL`,
      );
      const wanted = sectorKey(await sectorAsked(db, b.sector));
      companies = all.filter((c) => sectorKey(c.sector) === wanted && Number(c.figures) > 0).sort((x, y) => y.figures - x.figures || x.name.localeCompare(y.name)).slice(0, MAX_COMPANIES);
    }
    if (companies.length < 2) throw new HttpError(404, 'Fewer than two companies with figures match.');
    try {
      res.json(await compareCompanies({ db, llm, useVector: features.vector }, { companies, question: b.question }));
    } catch (err) {
      if (/LLM provider/.test(err.message)) throw new HttpError(503, 'The answer service is temporarily unavailable. Try again shortly.');
      throw err;
    }
  });
  return r;
}

export function healthRouter({ db, config, llm, features }) {
  const r = Router();
  r.get('/', async (req, res) => {
    // Which AI services and how large the database is are details for a reviewer, not for everyone.
    const reviewer = isAdmin(req, config);
    let dbOk = false;
    try {
      await db.one('SELECT 1 AS ok');
      dbOk = true;
    } catch {
      dbOk = false;
    }
    let worker = null;
    let dbSizeMb = null;
    if (dbOk) {
      if (reviewer) dbSizeMb = await db
        .one(`SELECT round(pg_database_size(current_database()) / 1048576.0)::int AS mb`)
        .then((x) => x.mb)
        .catch(() => null);
      worker = await db
        .one(`SELECT max(coalesce(locked_at, finished_at)) FILTER (WHERE attempts > 0) AS last_seen,
                     count(*) FILTER (WHERE status = 'queued') AS queued,
                     -- Files from a local folder: only the laptop worker can read them, the scheduled one never takes them.
                     count(*) FILTER (WHERE status = 'queued' AND payload ? 'local_path') AS queued_local,
                     count(*) FILTER (WHERE status = 'running') AS running,
                     extract(epoch FROM now() - min(created_at) FILTER (WHERE status = 'queued' AND run_after <= now()))::int AS oldest_queued_s,
                     extract(epoch FROM now() - min(created_at) FILTER (WHERE status = 'queued' AND run_after <= now() AND NOT (payload ? 'local_path')))::int AS oldest_cloud_s
                FROM esg.jobs`)
        .catch(() => null);
    }
    res.status(dbOk ? 200 : 503).json({
      status: dbOk ? 'ok' : 'degraded',
      database: dbOk,
      ...(reviewer ? { database_size_mb: dbSizeMb } : {}),
      version: '4.0.0',
      features: {
        ai_answers: llm.providers.length > 0,
        ...(reviewer ? { llm: llm.providers, embeddings: llm.embeddingsProvider, vector_search: features.vector } : {}),
        public_ingest: config.PUBLIC_INGEST,
        reviewer_enabled: Boolean(config.ADMIN_TOKEN),
        max_upload_mb: config.MAX_UPLOAD_MB,
      },
      worker: worker && {
        ...worker,
        queued: Number(worker.queued),
        queued_local: Number(worker.queued_local),
        // The scheduled worker runs every few hours (GitHub delays its 30-minute schedule), so it is only
        // "not responding" when a job it can take has waited over three hours. Local-folder jobs wait for the
        // laptop by design and never count.
        stalled: Boolean(worker.running === 0 && worker.oldest_cloud_s > 3 * 3600),
      },
    });
  });
  return r;
}

export function authRouter({ config }) {
  const r = Router();
  // Wrong tokens are counted for every endpoint in security.js (10 per 15 minutes).
  r.get('/check', (req, res) => {
    res.json({ reviewer: isAdmin(req, config), enabled: Boolean(config.ADMIN_TOKEN) });
  });
  // The browser swaps the reviewer token for a session that expires, and keeps only the session.
  r.post('/session', requireAdmin(config), (_req, res) => {
    res.json(issueSession(config));
  });
  return r;
}

/** Sitemap for search engines: the main pages and every company with figures. */
export function sitemapRouter({ db, config }) {
  const r = Router();
  r.get('/', async (_req, res) => {
    const site = (config.ALLOWED_ORIGINS.find((o) => o.startsWith('https://')) || 'https://greenorb-gilt.vercel.app').replace(/\/$/, '');
    const companies = await db.query(
      `SELECT c.slug, greatest(c.updated_at, max(r.processed_at)) AS updated
         FROM esg.companies c
         JOIN esg.company_summary s ON s.company_id = c.id AND s.latest_year IS NOT NULL
         LEFT JOIN esg.reports r ON r.company_id = c.id AND r.status = 'processed'
        GROUP BY c.id, c.slug, c.updated_at
        ORDER BY c.slug
        LIMIT 45000`,
    );
    const esc = (v) => String(v).replace(/&/g, '&amp;').replace(/</g, '&lt;');
    const day = (d) => (d ? new Date(d).toISOString().slice(0, 10) : null);
    const urls = [
      { loc: `${site}/`, priority: '1.0', changefreq: 'daily' },
      { loc: `${site}/companies`, priority: '0.9', changefreq: 'daily' },
      { loc: `${site}/products`, priority: '0.7', changefreq: 'weekly' },
      { loc: `${site}/updates`, priority: '0.7', changefreq: 'weekly' },
      ...companies.map((c) => ({ loc: `${site}/companies/${c.slug}`, lastmod: day(c.updated), priority: '0.6', changefreq: 'monthly' })),
    ];
    const body = urls
      .map((u) => `  <url><loc>${esc(u.loc)}</loc>${u.lastmod ? `<lastmod>${u.lastmod}</lastmod>` : ''}<changefreq>${u.changefreq}</changefreq><priority>${u.priority}</priority></url>`)
      .join('\n');
    res.set('Content-Type', 'application/xml; charset=utf-8');
    res.set('Cache-Control', 'public, max-age=0, s-maxage=3600, stale-while-revalidate=86400');
    res.send(`<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n${body}\n</urlset>\n`);
  });
  return r;
}
