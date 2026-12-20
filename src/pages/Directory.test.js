import { describe, expect, it } from 'vitest';
import { trendChange } from './Directory.jsx';

describe('directory trend', () => {
  it('gives the change on the previous year only for consecutive years', () => {
    expect(trendChange([[2023, 1000], [2024, 1250], [2025, 1000]])).toBe(-20);
    expect(trendChange([[2022, 1000], [2025, 500]])).toBeNull();
    expect(trendChange([[2024, 0], [2025, 500]])).toBeNull();
    expect(trendChange([[2025, 500]])).toBeNull();
  });
});

describe('directory columns', () => {
  it('shows the default set, honours a saved choice and never hides the company', async () => {
    const { COLS, peerText, visibleColumns } = await import('./Directory.jsx');
    expect(visibleColumns(null).map((c) => c.key)).toEqual(COLS.filter((c) => !c.off).map((c) => c.key));
    expect(visibleColumns(['name', 'scope3', 'nonsense']).map((c) => c.key)).not.toContain('scope3');
    expect(visibleColumns(['name']).map((c) => c.key)).toContain('name');
    expect(visibleColumns([]).map((c) => c.key)).toEqual(COLS.map((c) => c.key));
    expect(peerText(20, 5).text).toBe('Lower than 80% of peers');
    expect(peerText(100, 5).text).toBe('Higher than 80% of peers');
    expect(peerText(null, 5)).toBeNull();
    expect(peerText(40, null)).toBeNull();
  });
});
