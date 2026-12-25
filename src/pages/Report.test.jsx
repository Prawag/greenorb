import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it } from 'vitest';
import { WhoseReport } from './Report.jsx';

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
