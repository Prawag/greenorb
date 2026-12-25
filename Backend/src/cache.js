/**
 * Keeps the answers to public reads in memory for a minute.
 *
 * The database is small and the API runs on one free server, so a burst of the same question (a busy page, or
 * someone hammering an endpoint on purpose) must not become a burst of queries. Identical requests that arrive
 * together share one query. Parameters no route knows are left out of the key, so adding "?x=123" to get past
 * the web host's cache does not reach the database either.
 */
export const KNOWN_PARAMS = new Set([
  'page', 'limit', 'q', 'sector', 'country', 'city', 'has_data', 'sort', 'order', 'metric', 'fy', 'company', 'by', 'measure', 'nic',
  'status', 'severity', 'code', 'audience',
]);

const SKIP = /^\/(?:health|auth|jobs|ingest|pipeline|ask)(?:\/|$)|\/(?:file|image)$|export\.csv$/;

export function cacheKey(req) {
  const parts = [];
  for (const [k, v] of Object.entries(req.query || {})) if (KNOWN_PARAMS.has(k)) parts.push(`${k}=${JSON.stringify(v)}`);
  return `${req.path.replace(/\/+$/, '')}?${parts.sort().join('&')}`;
}

export function microCache({ ttlMs = 60_000, maxChars = 30_000_000, now = Date.now } = {}) {
  const kept = new Map(); // key → { at, text, headers }, oldest first
  const asking = new Map(); // key → promise of the entry (or null) an earlier identical request is fetching
  let chars = 0;

  const drop = (key) => {
    const e = kept.get(key);
    if (e) {
      chars -= e.text.length;
      kept.delete(key);
    }
  };
  const send = (res, e, how) => {
    res.set({ 'Content-Type': 'application/json; charset=utf-8', 'X-Cache-Local': how });
    if (e.policy) res.set('Cache-Control', e.policy);
    res.send(e.text);
  };

  const middleware = (req, res, next) => {
    if (req.method !== 'GET' || req.get('authorization') || SKIP.test(req.path)) return next();
    const key = cacheKey(req);
    const hit = kept.get(key);
    if (hit && now() - hit.at < ttlMs) return send(res, hit, 'hit');
    drop(key);
    const other = asking.get(key);
    if (other) return other.then((e) => (e ? send(res, e, 'shared') : next()));

    let settle;
    asking.set(key, new Promise((ok) => (settle = ok)));
    const finish = (e) => {
      if (!settle) return;
      asking.delete(key);
      settle(e);
      settle = null;
    };
    const json = res.json.bind(res);
    res.json = (body) => {
      if (res.statusCode !== 200) {
        finish(null);
        return json(body);
      }
      const e = { at: now(), text: JSON.stringify(body), policy: res.get('Cache-Control') };
      if (e.text.length < maxChars / 10) {
        kept.set(key, e);
        chars += e.text.length;
        for (const k of kept.keys()) {
          if (chars <= maxChars) break;
          drop(k);
        }
      }
      finish(e);
      return send(res, e, 'miss');
    };
    res.on('close', () => finish(null)); // an answer that was not JSON, or a visitor who left
    next();
  };
  /** After a reviewer changes something, the next read must show it. */
  middleware.clear = () => {
    kept.clear();
    chars = 0;
  };
  middleware.size = () => ({ entries: kept.size, chars });
  return middleware;
}
