import { describe, expect, it } from 'vitest';
import { compareTarget } from './CompareAsk.jsx';

describe('ask across companies', () => {
  const rows = [{ slug: 'a', latest_year: 2025 }, { slug: 'b', latest_year: null }, { slug: 'c', latest_year: 2024 }];
  it('uses the filtered sector, else the listed companies that have figures', () => {
    expect(compareTarget('Metals', rows)).toEqual({ body: { sector: 'Metals' }, label: 'companies in Metals' });
    expect(compareTarget('', rows)).toEqual({ body: { companies: ['a', 'c'] }, label: 'the first 2 companies listed' });
    expect(compareTarget('', rows.slice(0, 2))).toBeNull();
    expect(compareTarget('', Array.from({ length: 20 }, (_, i) => ({ slug: `s${i}`, latest_year: 2025 }))).body.companies).toHaveLength(8);
  });
});
