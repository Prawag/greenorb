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
