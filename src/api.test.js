import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { api, ApiError, baseFor, download, fileUrl, getToken, readUrl, signIn, signOut, upgradeToken } from './api.js';

const json = (status, body, headers = {}) => new Response(JSON.stringify(body), { status, headers: { 'content-type': 'application/json', ...headers } });

describe('api client', () => {
  afterEach(() => {
    vi.unstubAllGlobals();
    vi.useRealTimers();
  });

  it('retries a busy server and returns the answer', async () => {
    vi.useFakeTimers();
    const fetch = vi.fn()
      .mockResolvedValueOnce(new Response('<html>Too Many Requests</html>', { status: 429, headers: { 'retry-after': '2' } }))
      .mockResolvedValueOnce(json(200, { ok: true }));
    vi.stubGlobal('fetch', fetch);
    const p = api('/stats');
    await vi.advanceTimersByTimeAsync(2000);
    await expect(p).resolves.toEqual({ ok: true });
    expect(fetch).toHaveBeenCalledTimes(2);
  });

  it('gives a plain message when the server stays busy', async () => {
    vi.useFakeTimers();
    vi.stubGlobal('fetch', vi.fn().mockImplementation(async () => new Response('busy', { status: 429 })));
    const p = api('/stats').catch((e) => e);
    await vi.advanceTimersByTimeAsync(10000);
    const err = await p;
    expect(err).toBeInstanceOf(ApiError);
    expect(err.transient).toBe(true);
    expect(err.message).toMatch(/a lot of requests/);
  });

  it('never repeats a write', async () => {
    const fetch = vi.fn().mockResolvedValue(json(503, { error: 'Service unavailable' }));
    vi.stubGlobal('fetch', fetch);
    await expect(api('/ask', { method: 'POST', body: { q: 'x' } })).rejects.toThrow('Service unavailable');
    expect(fetch).toHaveBeenCalledTimes(1);
  });

  it('keeps the API message for ordinary errors', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(json(404, { error: 'Company not found' })));
    const err = await api('/companies/x').catch((e) => e);
    expect(err.message).toBe('Company not found');
    expect(err.transient).toBe(false);
  });

  it('does not keep asking after a daily limit', async () => {
    const fetch = vi.fn().mockImplementation(async () => json(429, { error: 'Please come back tomorrow.' }, { 'retry-after': '43200' }));
    vi.stubGlobal('fetch', fetch);
    const err = await api('/companies/x').catch((e) => e);
    expect(fetch).toHaveBeenCalledTimes(1);
    expect(err.message).toBe('Please come back tomorrow.');
    expect(err.transient).toBe(false);
  });
});

describe('reviewer sign-in', () => {
  const store = new Map();
  const RAW = 'the-reviewer-token-0123456789';
  const inAnHour = () => new Date(Date.now() + 3600e3).toISOString();
  beforeEach(() => {
    store.clear();
    vi.stubGlobal('localStorage', { getItem: (k) => store.get(k) ?? null, setItem: (k, v) => store.set(k, v), removeItem: (k) => store.delete(k) });
    vi.stubGlobal('window', { dispatchEvent: () => {} });
  });
  afterEach(() => vi.unstubAllGlobals());
  const kept = () => [...store.values()].join('');

  it('keeps a session, never the token', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(json(200, { session: 'gs1.a.b', expires_at: inAnHour() })));
    await signIn(RAW);
    expect(getToken()).toBe('gs1.a.b');
    expect(kept()).not.toContain(RAW);
    expect(getToken(Date.now() + 2 * 3600e3)).toBe(''); // it ends by itself
  });
  it('keeps nothing when the token is wrong', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(json(401, { error: 'A valid reviewer token is required.' })));
    await expect(signIn('nope')).rejects.toMatchObject({ status: 401 });
    expect(store.size).toBe(0);
  });
  it('swaps a token kept by an older version for a session', async () => {
    store.set('greenorb.reviewerToken', RAW);
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(json(200, { session: 'gs1.c.d', expires_at: inAnHour() })));
    await upgradeToken();
    expect(getToken()).toBe('gs1.c.d');
    expect(kept()).not.toContain(RAW);
    // A server that does not know sessions yet (404 while it is being updated) changes nothing.
    store.set('greenorb.reviewerToken', RAW);
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(json(404, { error: 'No route' })));
    await upgradeToken();
    expect(getToken()).toBe(RAW);
  });
  it('signs out when the server no longer accepts the session', async () => {
    store.set('greenorb.reviewerToken', JSON.stringify({ session: 'gs1.a.b', expires_at: inAnHour() }));
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(json(401, { error: 'A valid reviewer token is required.' })));
    await api('/pipeline').catch(() => {});
    expect(getToken()).toBe('');
    signOut();
  });
  it('sends visitors through the website and only reviewers to the API server', async () => {
    expect(baseFor('', true)).toBe('');
    expect(readUrl('/x')).toBe('/api/x');
    expect(fileUrl(7, 3)).toBe('/api/reports/7/file#page=3');
    const fetch = vi.fn().mockResolvedValue(json(401, { error: 'A valid reviewer token is required.' }));
    vi.stubGlobal('fetch', fetch);
    await expect(download('/companies/export.csv')).rejects.toMatchObject({ status: 401 });
    expect(fetch.mock.calls[0][1].headers).toEqual({});
  });
});
