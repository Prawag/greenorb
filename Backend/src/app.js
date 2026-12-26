import express from 'express';
import compression from 'compression';
import cors from 'cors';
import helmet from 'helmet';
import { microCache } from './cache.js';
import { HttpError, errorHandler, isAdmin } from './http.js';
import { limits, originGuard } from './security.js';
import { benchmarksRouter, companiesRouter, globeRouter, productsRouter } from './routes/companies.js';
import { metricsRouter, reportsRouter } from './routes/reports.js';
import { flagsRouter } from './routes/flags.js';
import { ingestRouter, jobsRouter } from './routes/ingest.js';
import { askRouter, authRouter, healthRouter, pipelineRouter, sitemapRouter, statsRouter } from './routes/misc.js';

export function createApp({ db, config, llm, features = { vector: false } }) {
  const app = express();
  const deps = { db, config, llm, features };

  app.disable('x-powered-by');
  app.set('trust proxy', config.TRUST_PROXY);
  app.use(helmet({ crossOriginResourcePolicy: { policy: 'cross-origin' } }));

  const devOrigin = /^http:\/\/(localhost|127\.0\.0\.1)(:\d+)?$/;
  app.use(
    cors({
      origin(origin, cb) {
        if (!origin) return cb(null, true); // same-origin / curl / server-to-server
        if (config.ALLOWED_ORIGINS.includes('*') || config.ALLOWED_ORIGINS.includes(origin)) return cb(null, true);
        if (!config.isProd && devOrigin.test(origin)) return cb(null, true);
        return cb(null, false);
      },
      methods: ['GET', 'POST', 'PATCH', 'DELETE'],
      allowedHeaders: ['content-type', 'authorization'],
      maxAge: 600,
    }),
  );

  app.use(compression());
  // Before anything is read or parsed: did this come through our website, and is this visitor within bounds?
  app.use('/api', originGuard(config, isAdmin));
  app.use('/api', ...limits(config, isAdmin));
  app.use(express.json({ limit: '256kb' }));
  app.use('/api', cachePolicy);
  const cache = microCache({ ttlMs: config.CACHE_TTL_MS });
  app.use('/api', (req, res, next) => {
    // A reviewer's change must show at once, so the kept answers go as soon as one succeeds.
    if (req.method !== 'GET' && req.get('authorization')) res.on('finish', () => res.statusCode < 400 && cache.clear());
    next();
  });
  app.use('/api', cache);

  app.use('/api/health', healthRouter(deps));
  app.use('/api/auth', authRouter(deps));
  app.use('/api/stats', statsRouter(deps));
  app.use('/api/pipeline', pipelineRouter(deps));
  app.use('/api/companies', companiesRouter(deps));
  app.use('/api/globe', globeRouter(deps));
  app.use('/api/benchmarks', benchmarksRouter(deps));
  app.use('/api/products', productsRouter(deps));
  app.use('/api/reports', reportsRouter(deps));
  app.use('/api/metrics', metricsRouter(deps));
  app.use('/api/flags', flagsRouter(deps));
  app.use('/api/ingest', ingestRouter(deps));
  app.use('/api/jobs', jobsRouter(deps));
  app.use('/api/ask', askRouter(deps));
  app.use('/api/sitemap.xml', sitemapRouter(deps));

  app.get('/', (_req, res) => res.json({ name: 'GreenOrb API', version: '4.0.0', health: '/api/health' }));
  app.use((req, _res, next) => next(new HttpError(404, `No route for ${req.method} ${req.path}`)));
  app.use(errorHandler(config));
  return app;
}

/**
 * Cache headers for GET responses. Public figures change only when a report is processed, so the
 * web host's CDN may keep them briefly and serve a stale copy while it refreshes: visitors get
 * a page at once even while the free API server is waking up. Anything that depends on who is
 * asking, or that a reviewer needs fresh, is never stored.
 */
export function cachePolicy(req, res, next) {
  if (req.method !== 'GET' && req.method !== 'HEAD') {
    res.set('Cache-Control', 'no-store');
    return next();
  }
  const p = req.path;
  let policy;
  if (req.get('authorization') || p.startsWith('/auth') || p.startsWith('/jobs') || p.startsWith('/ingest') || p.startsWith('/pipeline')) policy = 'private, no-store';
  else if (p.startsWith('/health')) policy = 'public, max-age=0, s-maxage=15, stale-while-revalidate=300';
  else if (p.startsWith('/flags')) policy = 'public, max-age=0, s-maxage=30, stale-while-revalidate=86400';
  else if (/^\/reports\/\d+\/file/.test(p)) policy = 'public, max-age=3600';
  else policy = 'public, max-age=0, s-maxage=120, stale-while-revalidate=86400';
  res.set('Cache-Control', policy);
  next();
}
