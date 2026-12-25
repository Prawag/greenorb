import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it } from 'vitest';
import { WhoseReport, place } from './Report.jsx';

const draw = (report) => renderToStaticMarkup(<WhoseReport report={{ id: 1, company: { name: 'Bank of Somewhere' }, ...report }} onChange={() => {}} />);

describe('whose report is this', () => {
  it('says so when it is somebody else’s, and offers to put it back', () => {
    const html = draw({ status: 'misfiled', owner: { by: 'list', other: 'Bank of Elsewhere' } });
    expect(html).toContain('Bank of Elsewhere');
    expect(html).toContain('Visitors see nothing of it');
    expect(html).toContain('It is Bank of Somewhere’s');
  });
  it('offers to hide a report that is filed wrongly', () => {
    expect(draw({ status: 'processed', owner: { by: 'count', pages: 40 } })).toContain('It is somebody else’s');
    expect(draw({ status: 'processed' })).toContain('own report');
  });
  it('stays away while a report is being read', () => {
    expect(draw({ status: 'queued' })).toBe('');
  });
});

describe('the order of a report’s figures', () => {
  it('puts emissions first and ratios last', () => {
    const order = ['intensity_waste_revenue', 'revenue', 'energy_total', 'ghg_scope3', 'ghg_scope1'].sort((a, b) => place(a) - place(b));
    expect(order.slice(0, 3)).toEqual(['ghg_scope1', 'ghg_scope3', 'energy_total']);
  });
});
