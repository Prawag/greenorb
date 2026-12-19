import { afterEach, describe, expect, it, vi } from 'vitest';
import { api, ApiError } from './api.js';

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
});
