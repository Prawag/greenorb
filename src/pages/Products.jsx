import React, { useEffect, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { useApi } from '../hooks/useApi.js';
import { useCrumbs } from '../components/Frame.jsx';
import { Empty, ErrorNotice, PageHead, Panel, SkelRows, Source } from '../components/ui.jsx';
import { Share } from '../components/Products.jsx';

const EXAMPLES = ['Steel', 'Cement', 'Air conditioners', 'Pharmaceutical', 'Power', 'Plastic', 'Crude oil', 'Textile'];

export default function Products() {
  useCrumbs([{ label: 'Products' }]);
  const [params, setParams] = useSearchParams();
  const q = params.get('q') || '';
  const nic = params.get('nic') || '';
  const [search, setSearch] = useState(q);
  useEffect(() => setSearch(q), [q]);
  useEffect(() => {
    const t = setTimeout(() => search !== q && setParams(search ? { q: search } : {}, { replace: true }), 350);
    return () => clearTimeout(t);
  }, [search]); // eslint-disable-line react-hooks/exhaustive-deps

  const qs = new URLSearchParams({ limit: 100 });
  if (q) qs.set('q', q);
  if (nic) qs.set('nic', nic);
  const { data, error, loading, reload } = useApi(q.length >= 2 || nic ? `/products?${qs}` : null);
  const rows = data?.data || [];

  return (
    <div className="content">
      <PageHead title="Products">
        Who sells what, from the products and services table in each company’s latest BRSR. Every line links to the page it was read from.
      </PageHead>
      <ErrorNotice error={error} onRetry={reload} />
      <Panel flush>
        <div className="toolbar">
          <input className="input" style={{ maxWidth: 320 }} placeholder="Search products, e.g. steel or cement" value={search}
            onChange={(e) => setSearch(e.target.value)} aria-label="Search products" autoFocus />
          {nic && (
            <span className="tag">
              NIC code starts with {nic}
              <button type="button" className="btn btn-sm btn-ghost" onClick={() => setParams(q ? { q } : {}, { replace: true })} aria-label="Remove NIC filter">×</button>
            </span>
          )}
          <span className="spacer" />
          {data && <span className="small muted">{rows.length === 100 ? 'First 100 matches' : `${rows.length} match${rows.length === 1 ? '' : 'es'}`}</span>}
        </div>
        {!q && !nic ? (
          <div className="panel-body">
            <p className="small muted" style={{ marginBottom: 10 }}>Try one of these:</p>
            <div className="suggest">
              {EXAMPLES.map((e) => <button key={e} className="btn btn-sm" onClick={() => setParams({ q: e.toLowerCase() })}>{e}</button>)}
            </div>
          </div>
        ) : loading && !data ? <SkelRows rows={8} /> : rows.length ? (
          <div className="table-wrap" style={{ opacity: loading ? 0.6 : 1 }}>
            <table className="table">
              <thead><tr><th>Product or service</th><th>Company</th><th>NIC code</th><th>Share of turnover</th><th>Source</th></tr></thead>
              <tbody>
                {rows.map((p, i) => (
                  <tr key={`${p.report_id}-${i}`}>
                    <td><div className="metric">{p.name}</div>{p.fiscal_year && <div className="sub">FY{p.fiscal_year}</div>}</td>
                    <td>
                      <Link to={`/companies/${p.company_slug}`}>{p.company_name}</Link>
                      <div className="sub">{[p.sector, p.country].filter(Boolean).join(', ')}</div>
                    </td>
                    <td className="nowrap">{p.nic_code || <span className="faint">–</span>}</td>
                    <td><Share pct={p.turnover_pct} /></td>
                    <td><Source reportId={p.report_id} page={p.page} quote={p.name.slice(0, 80)} /></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <Empty title="No products match">
            Products come from the BRSR table of what each company sells, so companies without a BRSR aren’t listed yet.
          </Empty>
        )}
      </Panel>
    </div>
  );
}
