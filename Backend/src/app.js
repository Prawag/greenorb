import express from 'express';
import compression from 'compression';
import cors from 'cors';
import helmet from 'helmet';
import rateLimit, { ipKeyGenerator } from 'express-rate-limit';
import { HttpError, errorHandler } from './http.js';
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
  app.use(express.json({ limit: '256kb' }));
  // Says which address the rate limit counted (not the address itself), so a shared key is easy to spot.
  app.use('/api', (req, res, next) => {
    res.set('X-RateLimit-Key', keySource(req)[0]);
    next();
  });
  app.use(
    '/api',
    rateLimit({
      windowMs: 60 * 1000,
      limit: config.RATE_LIMIT_PER_MIN,
      standardHeaders: 'draft-7',
      legacyHeaders: false,
      keyGenerator: clientKey,
      message: { error: 'Too many requests. Please slow down.' },
    }),
  );
  app.use('/api', cachePolicy);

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
 * Where a request's rate-limit key comes from. Public reads reach us through the web host's proxy
 * (vercel.json), so the connecting address is a proxy's that many visitors share; Vercel puts the
 * visitor's own address in x-vercel-forwarded-for (and x-real-ip). Only GETs trust those: writes
 * and sign-in checks are always keyed on the real connection.
 */
export function keySource(req) {
  if (req.method === 'GET') {
    const vercel = String(req.get('x-vercel-forwarded-for') || '').split(',')[0].trim();
    if (vercel) return ['visitor', vercel];
    const real = String(req.get('x-real-ip') || '').trim();
    if (real) return ['real-ip', real];
  }
  return ['connection', req.ip || ''];
}

export function clientKey(req) {
  return ipKeyGenerator(keySource(req)[1]);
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
