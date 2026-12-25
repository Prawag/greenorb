import { createHmac, randomBytes, timingSafeEqual } from 'node:crypto';
import { ipKeyGenerator, rateLimit } from 'express-rate-limit';

/**
 * Who is asking, whether the request came through our own website, and how much one visitor may read.
 *
 * Requests arrive in two ways. Visitors open greenorb-gilt.vercel.app, whose proxy forwards /api/* here:
 * the connection is then Vercel's, and the visitor's address is in a header Vercel writes. Anyone can also
 * call the API server's own address and write that header themselves. ORIGIN_SECRET tells the two apart:
 * the website's proxy adds it to every request, and nobody else knows it.
 */
export function safeEqual(a, b) {
  const ab = Buffer.from(String(a));
  const bb = Buffer.from(String(b));
  return ab.length === bb.length && timingSafeEqual(ab, bb);
}

export const ORIGIN_HEADER = 'x-greenorb-origin';

/** True when the request carries the secret our website's proxy adds. */
export function fromSite(req, config) {
  const given = String(req.get(ORIGIN_HEADER) || '');
  return Boolean(config.ORIGIN_SECRET) && Boolean(given) && safeEqual(given, config.ORIGIN_SECRET);
}

/**
 * The address that opened the connection. Render sits behind Cloudflare, which writes it in
 * cf-connecting-ip and refuses requests that try to set that header themselves. Without this, req.ip is
 * one of Cloudflare's own addresses: one caller is counted as many, and many callers as one.
 */
export function connectionAddress(req, config) {
  const cf = config.BEHIND_CLOUDFLARE ? String(req.get('cf-connecting-ip') || '').trim() : '';
  return cf || req.ip || '';
}

/** The visitor's address: what our website's proxy says when it is really our proxy, else the connection. */
export function visitorAddress(req, config) {
  if (fromSite(req, config) || (!config.ORIGIN_SECRET && req.method === 'GET')) {
    const said = String(req.get('x-vercel-forwarded-for') || '').split(',')[0].trim() || String(req.get('x-real-ip') || '').trim();
    if (said) return said;
  }
  return connectionAddress(req, config);
}

export const visitorKey = (config) => (req) => ipKeyGenerator(visitorAddress(req, config));
export const connectionKey = (config) => (req) => ipKeyGenerator(connectionAddress(req, config));

// ── reviewer sessions ──────────────────────────────────────────────────────────────────────────
// The browser never keeps the reviewer token. It is exchanged once for a session that expires, is signed
// with a key made from the token, and stops working for everyone the moment ADMIN_TOKEN is changed.
const SESSION_HOURS = 12;
const PREFIX = 'gs1.';
const sign = (body, config) => createHmac('sha256', createHmac('sha256', config.ADMIN_TOKEN).update('greenorb-session-v1').digest()).update(body).digest('base64url');

export function issueSession(config, now = Date.now()) {
  const exp = now + SESSION_HOURS * 3600 * 1000;
  const body = Buffer.from(JSON.stringify({ exp, n: randomBytes(9).toString('base64url') })).toString('base64url');
  return { session: `${PREFIX}${body}.${sign(body, config)}`, expires_at: new Date(exp).toISOString() };
}

export function sessionValid(token, config, now = Date.now()) {
  if (!config.ADMIN_TOKEN || !token.startsWith(PREFIX)) return false;
  const [body, sig, extra] = token.slice(PREFIX.length).split('.');
  if (!body || !sig || extra !== undefined || !safeEqual(sig, sign(body, config))) return false;
  try {
    return JSON.parse(Buffer.from(body, 'base64url').toString()).exp > now;
  } catch {
    return false;
  }
}

/** What is weak about a reviewer token, or null. The token is all that stands between a stranger and the figures. */
export function weakToken(token) {
  if (!token) return null;
  if (token.length < 24) return `ADMIN_TOKEN is only ${token.length} characters long; use at least 32 random ones`;
  if (new Set(token).size < 10) return 'ADMIN_TOKEN repeats a few characters; use at least 32 random ones';
  return null;
}

// ── limits ─────────────────────────────────────────────────────────────────────────────────────
const MINUTE = 60 * 1000;
const DAY = 24 * 60 * MINUTE;
const base = { standardHeaders: 'draft-7', legacyHeaders: false };

/** One company, one report, one page of evidence: what someone copying the database asks for by the thousand. */
export const DETAIL = /^\/(?:companies\/(?!facets$|suggest$|export\.csv$)[^/]+(?:\/|$)|reports\/\d+)/;

/**
 * The limits every /api request passes, in order:
 *   1. wrong reviewer tokens, 10 per 15 minutes per connection, on every endpoint
 *   2. requests per minute per visitor
 *   3. requests per minute per connection, for requests not proven to come from our website: a made-up
 *      visitor header gives a new allowance under 2, never under this one
 *   4. company, report and evidence pages per visitor per day
 * A reviewer is only held to the first.
 */
export function limits(config, isAdmin) {
  const reviewer = (req) => Boolean(req.get('authorization')) && isAdmin(req, config);
  return [
    rateLimit({
      ...base, windowMs: 15 * MINUTE, limit: 10, keyGenerator: connectionKey(config),
      skip: (req) => !req.get('authorization') || isAdmin(req, config),
      message: { error: 'Too many sign-in attempts. Try again in 15 minutes.' },
    }),
    rateLimit({
      ...base, windowMs: MINUTE, limit: config.RATE_LIMIT_PER_MIN, keyGenerator: visitorKey(config),
      skip: reviewer,
      message: { error: 'Too many requests. Please slow down.' },
    }),
    rateLimit({
      ...base, windowMs: MINUTE, limit: config.RATE_LIMIT_PER_MIN * 5, keyGenerator: connectionKey(config),
      skip: (req) => fromSite(req, config) || reviewer(req),
      message: { error: 'Too many requests. Please slow down.' },
    }),
    rateLimit({
      ...base, windowMs: DAY, limit: config.DAILY_DETAIL_LIMIT, keyGenerator: visitorKey(config),
      skip: (req) => !DETAIL.test(req.path) || reviewer(req),
      message: { error: 'You have opened a very large number of companies and reports today. Please come back tomorrow.' },
    }),
  ];
}

/**
 * Refuses requests that did not come through our website, once ORIGIN_SECRET is set: the API server's own
 * address then only answers health checks and reviewers. Everything the website protects (its firewall, its
 * cache, its visitor addresses) cannot be stepped around by calling the API directly.
 */
export function originGuard(config, isAdmin) {
  return (req, res, next) => {
    if (!config.ORIGIN_SECRET || req.method === 'OPTIONS' || fromSite(req, config)) return next();
    if (/^\/health\/?$/.test(req.path) || /^\/auth\//.test(req.path) || isAdmin(req, config)) return next();
    if (config.PUBLIC_INGEST && /^\/ingest\/?$/.test(req.path)) return next(); // uploads are larger than the website's proxy takes
    res.set('Cache-Control', 'no-store');
    res.status(403).json({ error: 'This address is for the GreenOrb website only. Please use https://greenorb-gilt.vercel.app' });
  };
}
