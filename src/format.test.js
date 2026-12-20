import { describe, expect, it } from 'vitest';
import { fmtCompact, fmtUnit } from './format.js';

describe('figures', () => {
  it('formats totals compactly and small ratios with three significant figures', () => {
    expect(fmtCompact(856434)).toBe('856.43K');
    expect(fmtCompact(19.06)).toBe('19.06');
    expect(fmtCompact(0.04)).toBe('0.04');
    expect(fmtCompact(0.0000123456)).toBe('0.0000123');
    expect(fmtCompact(null)).toBe('–');
  });
  it('writes ratio units readably', () => {
    expect(fmtUnit('tCO2e')).toBe('tCO₂e');
    expect(fmtUnit('tCO2e/INR crore')).toBe('tCO₂e / ₹ crore');
    expect(fmtUnit('m3/INR crore')).toBe('m³ / ₹ crore');
    expect(fmtUnit(undefined)).toBe('');
  });
});
