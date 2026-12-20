import React from 'react';
import { describe, expect, it } from 'vitest';
import { renderToStaticMarkup } from 'react-dom/server';
import { MemoryRouter } from 'react-router-dom';
import Statement, { statementRows } from './Statement.jsx';

const pt = (fy, value, extra = {}) => ({ fiscal_year: fy, value, unit: 'tCO2e', boundary: null, restated: false, yoy_pct: null, yoy_abs: null, yoy_reason: null,
  source: { report_id: 9, page: 41, quote: 'Scope 1 | 1,000' }, ...extra });
const series = {
  first_year: 2022, last_year: 2025,
  metrics: [
    { key: 'ghg_scope1', label: 'Scope 1 emissions', unit: 'tCO2e', kind: 'absolute', years: 3, cagr: { from: 2022, to: 2025, years: 3, pct: -6.78 },
      points: [pt(2022, 1000), pt(2024, 1250000, { restated: true, yoy_reason: 'gap' }), pt(2025, 810000, { yoy_pct: -35.2 })] },
    { key: 'ghg_scope2_location', label: 'Scope 2', unit: 'tCO2e', kind: 'absolute', years: 1, cagr: null, points: [pt(2025, 5000)] },
    { key: 'energy_renewable_pct', label: 'Renewable', unit: '%', kind: 'share', years: 2, cagr: null, points: [pt(2024, 20, { unit: '%' }), pt(2025, 26.5, { unit: '%', yoy_abs: 6.5 })] },
  ],
  derived: [{ key: 'derived_ghg_intensity_revenue', label: 'x', unit: 'tCO2e/INR crore', kind: 'derived', years: 1, cagr: null,
    points: [{ fiscal_year: 2025, value: 8, unit: 'tCO2e/INR crore', yoy_pct: null, sources: [{ report_id: 9, page: 41, quote: 'q' }] }] }],
};

describe('Statement', () => {
  it('shows optional rows only when they have figures', () => {
    const labels = statementRows(series).map((r) => r.label || r.group);
    expect(labels).toContain('Scope 3 (value chain)');          // core row, even when empty
    expect(labels).toContain('Scope 1 + 2 per ₹ crore');
    expect(labels).toContain('Intensity per revenue');
    expect(labels).not.toContain('Revenue (turnover)');
    expect(labels).not.toContain('Size of the business');
  });
  it('renders a column per year with linked figures, changes and marks', () => {
    const html = renderToStaticMarkup(<MemoryRouter><Statement series={series} /></MemoryRouter>);
    for (const y of [2022, 2023, 2024, 2025]) expect(html).toContain(`FY${y}`);
    expect(html).toContain('href="/reports/9/pages/41?q=Scope%201%20%7C%201%2C000"');
    expect(html).toContain('810K');
    expect(html).toContain('−35%');
    expect(html).toContain('delta-down');                        // a fall in emissions is the good direction
    expect(html).toContain('+6.5 pts');
    expect(html).toContain('class="restated"');
    expect(html).toContain('location-based');
    expect(html).toContain('derived from sourced figures');
    expect(html).toContain('Not found in reports');
    expect(html).toContain('<svg class="spark"');
    expect(renderToStaticMarkup(<Statement series={null} />)).toContain('skel');
  });
});
