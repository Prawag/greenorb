import { describe, expect, it } from 'vitest';
import { companiesCsv, csvCell } from './csv.js';

describe('saving the companies on screen', () => {
  it('writes one row per company with the columns the page shows', () => {
    const csv = companiesCsv([{ slug: 'tata-steel', name: 'Tata Steel', sector: 'Metals, mining', country: 'India', latest_year: 2025, scope1: 78000000, scope2: null, scope3: 0, disclosure_score: 80, assurance_level: 'limited', internal: 'x' }], 'https://site');
    const [head, row, end] = csv.replace('\uFEFF', '').split('\r\n');
    expect(head.split(',')).toHaveLength(10);
    expect(row).toBe('Tata Steel,"Metals, mining",India,2025,78000000,,0,80,limited,https://site/companies/tata-steel');
    expect(end).toBe('');
  });
  it('makes text a spreadsheet would run plain', () => {
    for (const s of ['=1+1', '+1', '-1', '@x', '\tx']) expect(csvCell(s).replace(/^"/, '')[0]).toBe("'");
    expect(csvCell(-5)).toBe('-5');
  });
});
