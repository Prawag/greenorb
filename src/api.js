// Thin client for the GreenOrb API. In dev, Vite proxies /api to the backend.
// In production the web host proxies /api to the API too (vercel.json), and its CDN caches public
// reads, so pages load even while the free API server is waking up. Writes (uploads, reviews, Ask)
// go straight to VITE_API_BASE (e.g. https://greenorb-api.onrender.com): the proxy caps request size.
export const API_BASE = (import.meta.env.VITE_API_BASE || '').replace(/\/$/, '');
const READS_VIA_HOST = import.meta.env.VITE_API_READS_DIRECT !== '1';
// Reviewers read straight from the API so they always see their own changes, never a CDN copy.
const baseFor = (method, token) => (method === 'GET' && READS_VIA_HOST && !token ? '' : API_BASE);

const TOKEN_KEY = 'greenorb.reviewerToken';
export function getToken() {
  try {
    return localStorage.getItem(TOKEN_KEY) || '';
  } catch {
    return '';
  }
}
export function setToken(token) {
  try {
    if (token) localStorage.setItem(TOKEN_KEY, token);
    else localStorage.removeItem(TOKEN_KEY);
  } catch {
    /* storage unavailable: token lives for this page only */
  }
  window.dispatchEvent(new Event('greenorb:token'));
}

// Busy or waking servers answer 429 (too many requests) or 502–504; these usually pass in seconds.
const TRANSIENT = new Set([429, 502, 503, 504]);

export class ApiError extends Error {
  constructor(status, message, details) {
    super(message);
    this.status = status;
    this.details = details;
  }

  /** True for errors worth retrying a little later: no connection, overload, a server waking up. */
  get transient() {
    return this.status === 0 || TRANSIENT.has(this.status);
  }
}

function friendlyMessage(status) {
  if (status === 429) return 'GreenOrb is getting a lot of requests right now. Try again in a minute.';
  if (status >= 502 && status <= 504) return 'The GreenOrb server is busy or waking up. Try again in a minute.';
  return `Request failed (${status})`;
}

function wait(ms, signal) {
  return new Promise((resolve, reject) => {
    const t = setTimeout(resolve, ms);
    signal?.addEventListener(
      'abort',
      () => {
        clearTimeout(t);
        reject(new DOMException('Aborted', 'AbortError'));
      },
      { once: true },
    );
  });
}

// How long to wait before retry n (0-based): the server's Retry-After if it gave one, capped.
function retryDelay(res, n) {
  const after = Number(res?.headers?.get('retry-after'));
  return Math.min(8000, after > 0 ? after * 1000 : [1500, 4000][n] ?? 4000);
}

export async function api(path, { method = 'GET', body, form, signal, auth = true } = {}) {
  const headers = {};
  const token = auth ? getToken() : '';
  if (token) headers.authorization = `Bearer ${token}`;
  let payload;
  if (form) payload = form;
  else if (body !== undefined) {
    headers['content-type'] = 'application/json';
    payload = JSON.stringify(body);
  }
  // Reads are retried twice on a passing failure; writes never (they might have gone through).
  const attempts = method === 'GET' ? 3 : 1;
  for (let n = 0; ; n++) {
    let res;
    try {
      res = await fetch(`${baseFor(method, token)}/api${path}`, { method, headers, body: payload, signal });
    } catch (err) {
      if (err.name === 'AbortError') throw err;
      if (n + 1 < attempts) {
        await wait(retryDelay(null, n), signal);
        continue;
      }
      throw new ApiError(0, 'Cannot reach the GreenOrb server right now. Check your connection and try again.');
    }
    if (TRANSIENT.has(res.status) && n + 1 < attempts) {
      await wait(retryDelay(res, n), signal);
      continue;
    }
    if (res.status === 204) return null;
    const data = await res.json().catch(() => null);
    if (!res.ok) {
      const msg = typeof data?.error === 'string' ? data.error : friendlyMessage(res.status);
      throw new ApiError(res.status, msg, data?.details);
    }
    return data;
  }
}

// A link the browser opens itself (downloads), routed like other reads.
export const readUrl = (path) => `${READS_VIA_HOST ? '' : API_BASE}/api${path}`;

export const fileUrl = (reportId, page) => `${API_BASE}/api/reports/${reportId}/file${page ? `#page=${page}` : ''}`;
