import { describe, expect, it, vi } from 'vitest';
import { NARROW_QUERY, isNarrow } from './useNarrow.js';

describe('phone layout', () => {
  it('follows the phone breakpoint', () => {
    vi.stubGlobal('window', { matchMedia: (q) => ({ matches: q === NARROW_QUERY }) });
    expect(isNarrow()).toBe(true);
    vi.stubGlobal('window', { matchMedia: () => ({ matches: false }) });
    expect(isNarrow()).toBe(false);
    vi.stubGlobal('window', {});
    expect(isNarrow()).toBe(false);
    vi.unstubAllGlobals();
  });
});

describe('globe labels on a phone', () => {
  it('labels the largest places and skips close neighbours', async () => {
    const { phoneLabels } = await import('../components/places.js');
    const P = (key, lat, lng, total) => ({ key, lat, lng, total });
    const places = [P('uk', 51.5, -0.1, 60), P('ch', 47.4, 8.5, 75), P('mumbai', 19, 72.9, 210), P('delhi', 28.6, 77.2, 90), P('tokyo', 35.7, 139.7, 40), P('ny', 40.7, -74, 100)];
    const got = phoneLabels(places, (p) => p.total);
    expect([...got].sort()).toEqual(['ch', 'mumbai', 'ny', 'tokyo']);
  });
});
