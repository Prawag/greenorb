import React, { useEffect, useState } from 'react';
import { Link, useNavigate, useSearchParams } from 'react-router-dom';
import { ArrowDown, ArrowUp, Download } from 'lucide-react';
import { download } from '../api.js';
import { companiesCsv, saveFile } from '../csv.js';
import { useApi } from '../hooks/useApi.js';
import { useCrumbs } from '../components/Frame.jsx';
import { Assurance, Empty, ErrorNotice, PageHead, Pager, Panel, SkelRows } from '../components/ui.jsx';
import { Sparkline, Delta } from '../components/Statement.jsx';
import CompareAsk from '../components/CompareAsk.jsx';
import { useReviewer } from '../components/Reviewer.jsx';
import { fmtCompact } from '../format.js';

// Every column the directory can show. `sort` is the API sort key; `fixed` columns cannot be hidden;
// `off` columns start hidden. The reader's choice is kept in this browser.
export const COLS = [
  { key: 'name', label: 'Company', sort: 'name', fixed: true },
  { key: 'year', label: 'Latest year', sort: 'year', num: true },
  { key: 'scope1', label: 'Scope 1', sort: 'scope1', num: true },
  { key: 'scope2', label: 'Scope 2', sort: 'scope2', num: true },
  { key: 'scope3', label: 'Scope 3', sort: 'scope3', num: true },
  { key: 'intensity', label: 'Intensity', sort: 'intensity', num: true, title: 'Scope 1 + 2 per ₹ crore of revenue, as the report prints it' },
  { key: 'peers', label: 'Among peers', title: 'Where Scope 1 sits among companies of the same sector with a figure (five or more)' },
  { key: 'trend', label: 'Scope 1 trend', title: 'Scope 1 over the last six fiscal years, and the change on the previous year' },
  { key: 'disclosure', label: 'Disclosure', sort: 'disclosure', num: true },
  { key: 'flags', label: 'Open flags', sort: 'flags', num: true },
  { key: 'assurance', label: 'Assurance' },
  { key: 'place', label: 'Based in', off: true },
  { key: 'reports', label: 'Reports', num: true, off: true },
];
const STORE = 'greenorb.directory.columns';

/** The columns to show, from a saved list of hidden keys; fixed columns always show and unknown keys are ignored. */
export function visibleColumns(hidden) {
  const off = new Set(Array.isArray(hidden) ? hidden : COLS.filter((c) => c.off).map((c) => c.key));
  return COLS.filter((c) => c.fixed || !off.has(c.key));
}

function loadHidden() {
  try { const v = JSON.parse(window.localStorage.getItem(STORE)); return Array.isArray(v) ? v : null; } catch { return null; }
}
function saveHidden(v) {
  try { window.localStorage.setItem(STORE, JSON.stringify(v)); } catch { /* private mode: the choice lasts for this visit */ }
}

/** "Lower than 60% of 12 peers": where a company's Scope 1 sits in its sector. Lower emissions read as better. */
export function peerText(pct, n) {
  if (pct == null || !n) return null;
  const lowerThan = 100 - pct;
  return { text: lowerThan >= 50 ? `Lower than ${lowerThan}% of peers` : `Higher than ${Math.max(0, pct - Math.round(100 / n))}% of peers`, pct, n };
}

function Peers({ pct, n }) {
  const p = peerText(pct, n);
  if (!p) return <span className="faint" title="Fewer than five peers with a Scope 1 figure">–</span>;
  return (
    <span className="peer" title={`${p.text} (${n} companies in this sector report Scope 1)`}>
      <span className="peer-track" aria-hidden><i style={{ left: `${Math.min(100, Math.max(0, pct))}%` }} /></span>
      <span className="small muted">{p.text}</span>
    </span>
  );
}

/** Change of the latest year on the year before it, when both are there and the earlier one is not zero. */
export function trendChange(trend) {
  const [prev, last] = trend.slice(-2);
  if (!prev || !last || last[0] - prev[0] !== 1 || !prev[1]) return null;
  return ((last[1] - prev[1]) / prev[1]) * 100;
}

function cell(key, c) {
  const dash = <span className="faint">–</span>;
  switch (key) {
    case 'name': return (
      <>
        <Link className="name" to={`/companies/${c.slug}`}>{c.name}</Link>
        <div className="sub">{[c.sector, c.country].filter(Boolean).join(', ') || 'Sector and country not set'}</div>
      </>
    );
    case 'year': return c.latest_year ? `FY${c.latest_year}` : dash;
    case 'scope1': return fmtCompact(c.scope1);
    case 'scope2': return fmtCompact(c.scope2);
    case 'scope3': return fmtCompact(c.scope3);
    case 'intensity': return c.intensity_ghg != null ? <span title="tCO₂e per ₹ crore of revenue, as reported">{fmtCompact(c.intensity_ghg)}</span> : dash;
    case 'peers': return <Peers pct={c.scope1_percentile} n={c.scope1_peers} />;
    case 'trend': return c.scope1_trend?.length > 1 ? (
      <span className="row" style={{ gap: 8, flexWrap: 'nowrap' }}>
        <Sparkline points={c.scope1_trend.map(([fy, value]) => ({ fiscal_year: fy, value }))} label={`Scope 1, FY${c.scope1_trend[0][0]} to FY${c.scope1_trend[c.scope1_trend.length - 1][0]}`} />
        <span className="small"><Delta pct={trendChange(c.scope1_trend)} /></span>
      </span>
    ) : dash;
    case 'disclosure': return c.disclosure_score ?? dash;
    case 'flags': return c.open_flags ? <span style={{ color: c.open_material_flags ? 'var(--red)' : undefined }}>{c.open_flags}</span> : dash;
    case 'assurance': return c.latest_year ? <Assurance level={c.assurance_level} />
      : c.has_legacy_data ? <span className="tag tag-quiet" title="Only v3 figures without source pages, which are not shown">Needs a report</span>
      : c.report_count ? <span className="tag tag-info">Report queued</span> : dash;
    case 'place': return c.hq_city || dash;
    case 'reports': return c.report_count ?? dash;
    default: return null;
  }
}

export default function Directory() {
  const [hidden, setHidden] = useState(loadHidden);
  const shown = visibleColumns(hidden);
  const toggle = (key) => {
    const off = new Set(hidden ?? COLS.filter((c) => c.off).map((c) => c.key));
    if (off.has(key)) off.delete(key); else off.add(key);
    setHidden([...off]);
    saveHidden([...off]);
  };
  useCrumbs([{ label: 'Companies' }], { title: 'Company emissions and ESG data', description: 'Compare Scope 1, 2 and 3 emissions, disclosure scores and integrity flags across companies, read from their sustainability and BRSR reports. Download the table as CSV.' });
  const [params, setParams] = useSearchParams();
  const navigate = useNavigate();
  const q = params.get('q') || '';
  const sector = params.get('sector') || '';
  const country = params.get('country') || '';
  const city = params.get('city') || '';
  const hasData = params.get('has_data') ?? 'true';
  const sort = params.get('sort') || 'name';
  const order = params.get('order') || '';
  const page = Number(params.get('page') || 1);
  const [search, setSearch] = useState(q);
  const limit = 50;

  const update = (patch) => {
    const next = new URLSearchParams(params);
    Object.entries(patch).forEach(([k, v]) => (v === '' || v == null ? next.delete(k) : next.set(k, v)));
    if (!('page' in patch)) next.delete('page');
    setParams(next, { replace: true });
  };
  useEffect(() => setSearch(q), [q]);
  useEffect(() => {
    const t = setTimeout(() => search !== q && update({ q: search }), 350);
    return () => clearTimeout(t);
  }, [search]); // eslint-disable-line react-hooks/exhaustive-deps

  const qs = new URLSearchParams({ page, limit, sort });
  if (order) qs.set('order', order);
  if (q) qs.set('q', q);
  if (sector) qs.set('sector', sector);
  if (country) qs.set('country', country);
  if (city) qs.set('city', city);
  qs.set('has_data', hasData);
  const { data, error, loading, reload } = useApi(`/companies?${qs}`);
  const exportQs = new URLSearchParams([...qs].filter(([k]) => !['page', 'limit'].includes(k)));
  const facets = useApi('/companies/facets').data;
  const reviewer = useReviewer();
  const [saving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState(null);
  // A visitor saves the rows they are looking at. The whole directory in one file is for reviewers.
  const save = async () => {
    const name = `greenorb-companies-${new Date().toISOString().slice(0, 10)}.csv`;
    setSaveError(null);
    if (!reviewer.isReviewer) return saveFile(name, new Blob([companiesCsv(data.data, window.location.origin)], { type: 'text/csv;charset=utf-8' }));
    setSaving(true);
    try {
      saveFile(name, await download(`/companies/export.csv?${exportQs}`));
    } catch (err) {
      setSaveError(err);
    } finally {
      setSaving(false);
    }
    return undefined;
  };

  const dir = (key) => order || (key === 'name' ? 'asc' : 'desc');
  const clickSort = (key) => (sort === key ? update({ order: dir(key) === 'asc' ? 'desc' : 'asc' }) : update({ sort: key, order: '' }));
  const filtered = q || sector || country || city;

  return (
    <div className="content">
      <PageHead
        title="Companies"
        actions={
          <button className="btn" onClick={save} disabled={saving || !data?.data?.length} title={reviewer.isReviewer ? 'Every matching company, with all its columns' : 'The companies on this page'}>
            <Download aria-hidden /> {saving ? 'Preparing…' : reviewer.isReviewer ? 'Download all (CSV)' : 'Save this page (CSV)'}
          </button>
        }
      >
        Latest reported figures per company, in tonnes of CO₂-equivalent. This list shows them rounded; open a company for the exact figure and the page it was printed on.
      </PageHead>
      <ErrorNotice error={error || saveError} onRetry={error ? reload : undefined} />

      <Panel flush>
        <div className="toolbar">
          <input className="input" style={{ maxWidth: 280 }} placeholder="Filter by name or ticker" value={search} onChange={(e) => setSearch(e.target.value)} aria-label="Filter companies" />
          <select className="select" value={sector} onChange={(e) => update({ sector: e.target.value })} aria-label="Sector">
            <option value="">All sectors</option>
            {facets?.sectors?.map((s) => <option key={s.value} value={s.value}>{s.value} ({s.count})</option>)}
          </select>
          <select className="select" value={country} onChange={(e) => update({ country: e.target.value })} aria-label="Country">
            <option value="">All countries</option>
            {facets?.countries?.map((c) => <option key={c.value} value={c.value}>{c.value} ({c.count})</option>)}
          </select>
          <div className="segmented" role="group" aria-label="Show">
            {[['true', 'With figures'], ['false', 'Awaiting reports'], ['all', 'All']].map(([v, l]) => (
              <button key={v} className={hasData === v ? 'on' : ''} aria-pressed={hasData === v} onClick={() => update({ has_data: v })}>{l}</button>
            ))}
          </div>
          {city && <span className="tag tag-info">Based in {city}</span>}
          {filtered && <button className="btn btn-ghost btn-sm" onClick={() => { setSearch(''); setParams({ has_data: hasData }, { replace: true }); }}>Clear filters</button>}
          <span className="spacer" />
          <details className="col-menu">
            <summary className="btn btn-sm">Columns</summary>
            <div className="col-menu-list" role="group" aria-label="Columns to show">
              {COLS.filter((c) => !c.fixed).map((c) => (
                <label key={c.key}><input type="checkbox" checked={shown.some((x) => x.key === c.key)} onChange={() => toggle(c.key)} /> {c.label}</label>
              ))}
            </div>
          </details>
          {data && <span className="small muted">{data.total.toLocaleString()} {data.total === 1 ? 'company' : 'companies'}</span>}
        </div>

        {loading && !data ? <SkelRows rows={10} /> : data?.data?.length ? (
          <div className="table-wrap" style={{ opacity: loading ? 0.6 : 1 }}>
            <table className="table dense">
              <thead>
                <tr>
                  {shown.map((c) => (
                    <th key={c.key} className={c.num ? 'num' : ''} title={c.title} aria-sort={c.sort ? (sort === c.sort ? (dir(c.sort) === 'asc' ? 'ascending' : 'descending') : 'none') : undefined}>
                      {c.sort ? (
                        <button className={sort === c.sort ? 'sorted' : ''} onClick={() => clickSort(c.sort)}>
                          {c.label}
                          {sort === c.sort && (dir(c.sort) === 'asc' ? <ArrowUp size={12} aria-hidden /> : <ArrowDown size={12} aria-hidden />)}
                        </button>
                      ) : c.label}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {data.data.map((c) => (
                  <tr key={c.id} className="link" onClick={(e) => { if (!e.target.closest('a')) navigate(`/companies/${c.slug}`); }}>
                    {shown.map((col) => <td key={col.key} className={col.num ? 'num' : ''}>{cell(col.key, c)}</td>)}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <Empty title="No companies match">
            {hasData === 'true' ? 'Only companies with extracted figures are shown. Choose “All” to include companies still waiting for a report.' : 'Change the filters, or add a report for a new company.'}
          </Empty>
        )}
        {data && <Pager page={data.page} totalPages={data.totalPages} total={data.total} limit={limit} onChange={(p) => update({ page: p })} />}
      </Panel>
      <Panel title="Ask across companies" hint="One question, answered for each company from its own report pages" className="mt-20">
        <CompareAsk sector={sector} rows={data?.data} />
      </Panel>
    </div>
  );
}
