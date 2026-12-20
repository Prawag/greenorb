import React from 'react';
import { describe, expect, it } from 'vitest';
import { renderToStaticMarkup } from 'react-dom/server';
import { PageImage, activeBoxes, locate } from './Evidence.jsx';

const image = { width: 900, height: 1274, url: '/reports/7/pages/41/image', boxes: [
  { metric: 'ghg_scope1', fiscal_year: 2025, raw: '8,56,434', rects: [[0.5, 0.13, 0.55, 0.14]] },
  { metric: 'ghg_scope2', fiscal_year: 2025, raw: '83,179', rects: [[0.5, 0.15, 0.55, 0.16], [0.7, 0.4, 0.75, 0.41]] },
  { metric: 'ghg_scope3', fiscal_year: 2025, raw: '5,000', rects: [] }] };

describe('evidence page image', () => {
  it('marks the figure whose value is in the quote', () => {
    expect(activeBoxes(image.boxes, 'Total Scope 1 emissions | tCO2e | 8,56,434 7,11,746').map((b) => b.active)).toEqual([true, false, false]);
    expect(activeBoxes(image.boxes, '').every((b) => !b.active)).toBe(true);
    expect(activeBoxes(undefined, 'x')).toEqual([]);
  });
  it('draws one box per place a figure is printed, in page fractions', () => {
    const html = renderToStaticMarkup(<PageImage image={image} quote="… 8,56,434 …" alt="Page 41" />);
    expect(html).toContain('src="/api/reports/7/pages/41/image"');
    expect(html.match(/class="page-box/g)).toHaveLength(3);
    expect(html).toContain('class="page-box on" style="left:50%;top:13%');
    expect(html.match(/page-box dim/g)).toHaveLength(2);
    expect(html).toContain('aspect-ratio:900 / 1274');
    expect(renderToStaticMarkup(<PageImage image={image} quote="" alt="x" />)).not.toContain('page-box dim');
  });
  it('still finds quotes in the page text', () => {
    expect(locate('Total Scope 1 emissions 8,56,434 tCO2e', 'Scope 1 emissions | 8,56,434')).toHaveLength(1);
  });
});
