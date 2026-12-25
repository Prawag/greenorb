// Thin client for the GreenOrb API. In dev, Vite proxies /api to the backend.
// In production the web host proxies /api to the API too (vercel.json): it checks and caches what visitors
// ask for, and the API server only answers requests that come through it. Reviewers are the exception: they
// call the API server itself (VITE_API_BASE), so they always see their own changes, never a cached copy, and
// can upload files larger than the proxy accepts.
export const API_BASE = (import.meta.env.VITE_API_BASE || '').replace(/\/$/, '');
const VIA_HOST = import.meta.env.VITE_API_READS_DIRECT !== '1';
export const baseFor = (token, viaHost = VIA_HOST) => (viaHost && !token ? '' : API_BASE);

// A reviewer signs in with a token and the server returns a session that expires. Only the session is kept in
// the browser: a copy of it stops working within hours, and the token itself is never stored.
const TOKEN_KEY = 'greenorb.reviewerToken';
const SESSION = /^gs1\./;
export function getToken(now = Date.now()) {
  try {
    const kept = localStorage.getItem(TOKEN_KEY) || '';
    if (!kept.startsWith('{')) return kept; // a token kept by an older version, until upgradeToken swaps it
    const { session, expires_at: until } = JSON.parse(kept);
    return session && Date.parse(until) > now ? session : '';
  } catch {
    return '';
  }
}
function keep(value) {
  try {
    if (value) localStorage.setItem(TOKEN_KEY, value);
    else localStorage.removeItem(TOKEN_KEY);
  } catch {
    /* storage unavailable: signed in for nothing longer than this call */
  }
  window.dispatchEvent(new Event('greenorb:token'));
}
export const signOut = () => keep('');

/** Exchange the reviewer token for a session and keep that. Throws when the token is not accepted. */
export async function signIn(token) {
  const res = await fetch(`${API_BASE}/api/auth/session`, { method: 'POST', headers: { authorization: `Bearer ${token.trim()}` } });
  const data = await res.json().catch(() => null);
  if (!res.ok || !data?.session) throw new ApiError(res.status, data?.error || friendlyMessage(res.status));
  keep(JSON.stringify(data));
}

/** Older versions kept the token itself. Swap it for a session the first time the page opens. */
export async function upgradeToken() {
  const kept = getToken();
  if (!kept || SESSION.test(kept)) return;
  try {
    await signIn(kept);
  } catch (err) {
    if (err.status === 401 || err.status === 503) signOut();
  }
}

// Busy or waking servers answer 429 (too many requests) or 502–504; these usually pass in seconds.
const TRANSIENT = new Set([429, 502, 503, 504]);

// A wait longer than this is a daily limit, not a busy minute: trying again soon would not help.
const SOON_S = 90;
const waitAsked = (res) => Number(res?.headers?.get('retry-after')) || 0;

export class ApiError extends Error {
  constructor(status, message, details, waitS = 0) {
    super(message);
    this.status = status;
    this.details = details;
    this.waitS = waitS;
  }

  /** True for errors worth retrying a little later: no connection, overload, a server waking up. */
  get transient() {
    return (this.status === 0 || TRANSIENT.has(this.status)) && this.waitS <= SOON_S;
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
  const after = waitAsked(res);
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
      res = await fetch(`${baseFor(token)}/api${path}`, { method, headers, body: payload, signal });
    } catch (err) {
      if (err.name === 'AbortError') throw err;
      if (n + 1 < attempts) {
        await wait(retryDelay(null, n), signal);
        continue;
      }
      throw new ApiError(0, 'Cannot reach the GreenOrb server right now. Check your connection and try again.');
    }
    if (TRANSIENT.has(res.status) && n + 1 < attempts && waitAsked(res) <= SOON_S) {
      await wait(retryDelay(res, n), signal);
      continue;
    }
    if (res.status === 204) return null;
    const data = await res.json().catch(() => null);
    // The session ended (or the token was changed on the server): sign out here too, so the page says so.
    if (res.status === 401 && token) signOut();
    if (!res.ok) {
      const msg = typeof data?.error === 'string' ? data.error : friendlyMessage(res.status);
      throw new ApiError(res.status, msg, data?.details, waitAsked(res));
    }
    return data;
  }
}

/** A file only reviewers may have: fetched with their session, returned as a blob to save. */
export async function download(path) {
  const token = getToken();
  const res = await fetch(`${baseFor(token)}/api${path}`, { headers: token ? { authorization: `Bearer ${token}` } : {} });
  if (!res.ok) throw new ApiError(res.status, (await res.json().catch(() => null))?.error || friendlyMessage(res.status));
  return res.blob();
}

// Links the browser opens itself carry no sign-in, so they go through the web host like any visitor's read.
export const readUrl = (path) => `${baseFor('')}/api${path}`;

export const fileUrl = (reportId, page) => readUrl(`/reports/${reportId}/file${page ? `#page=${page}` : ''}`);
