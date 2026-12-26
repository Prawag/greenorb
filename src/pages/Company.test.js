import { describe, expect, it } from 'vitest';
import { coverageChecks } from './Company.jsx';

describe('data coverage', () => {
  const summary = { latest_year: 2024, scope1: null, scope2: 300, scope3: null, energy_mwh: null, water_m3: 5000, waste_t: null, assurance_level: 'unknown' };
  const state = (held) => Object.fromEntries(coverageChecks(summary, held).map((c) => [c.label, c.state]));

  it('tells a figure that is read but not proven from one that was not found', () => {
    expect(state({ ghg_scope1: 2024, ghg_scope3: 2021, waste_generated: 2025 })).toEqual({
      'Scope 1': 'held', 'Scope 2': 'shown', 'Scope 3': 'none', Energy: 'none', Water: 'shown', Waste: 'held', 'External assurance': 'none',
    });
    expect(state()['Scope 1']).toBe('none');
  });
});
