import React from 'react';
import { Link } from 'react-router-dom';
import { Empty, Panel, Source } from './ui.jsx';

const LCA = {
  yes: ['tag-ok', 'Conducted'],
  planned: ['tag-medium', 'Planned'],
  no: ['tag-quiet', 'Not conducted'],
  unclear: ['tag-quiet', 'See the report'],
};

export function Share({ pct, raw }) {
  if (pct == null) return <span className="faint">{raw || '–'}</span>;
  return (
    <span className="share" title={raw && raw !== String(pct) ? `Printed as “${raw}”` : undefined}>
      <span className="share-bar" aria-hidden><span style={{ width: `${Math.max(2, Math.min(100, pct))}%` }} /></span>
      <span className="share-num">{raw && /[≥>~<≈]/.test(raw) ? raw.replace(/\s+/g, '') : `${pct % 1 ? pct.toFixed(2).replace(/0$/, '') : pct}%`}</span>
    </span>
  );
}

export function LcaLine({ lca }) {
  if (!lca) return null;
  const [cls, label] = LCA[lca.status] || LCA.unclear;
  return (
    <div className="lca-line">
      <span className="small muted">Life-cycle assessment of products</span>
      <span className={`tag ${cls}`}>{label}</span>
      {lca.report_id && lca.page && <Source reportId={lca.report_id} page={lca.page} quote={lca.quote?.slice(0, 160)} />}
      {lca.quote && <q className="small muted lca-quote">{lca.quote.length > 220 ? `${lca.quote.slice(0, 220)}…` : lca.quote}</q>}
    </div>
  );
}

/** What the company sells: BRSR Section A, each line with its share of turnover and source page. */
export function ProductsPanel({ products = [], lca, className = '' }) {
  if (!products.length && !lca) return null;
  const year = products[0]?.fiscal_year;
  return (
    <Panel
      title="Products and services"
      hint={`As listed in the company’s BRSR${year ? ` for FY${year}` : ''}, with each line’s share of turnover.`}
      flush
      className={className}
    >
      {products.length ? (
        <div className="table-wrap">
          <table className="table stack-table">
            <thead><tr><th>Product or service</th><th>NIC code</th><th>Share of turnover</th><th>Source</th></tr></thead>
            <tbody>
              {products.map((p, i) => (
                <tr key={`${p.report_id}-${i}`}>
                  <td><div className="metric">{p.name}</div></td>
                  <td className="nowrap">
                    {p.nic_code ? <Link to={`/products?nic=${encodeURIComponent(p.nic_code.split('/')[0].slice(0, 4))}`} title="Other companies with this activity code">{p.nic_code}</Link> : <span className="faint">–</span>}
                  </td>
                  <td><Share pct={p.turnover_pct} raw={p.raw_pct} /></td>
                  <td><Source reportId={p.report_id} page={p.page} quote={p.name.slice(0, 80)} /></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : (
        <Empty>The latest report doesn’t list products and services in a table GreenOrb could read.</Empty>
      )}
      {lca && <div className="panel-foot"><LcaLine lca={lca} /></div>}
    </Panel>
  );
}
