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
