import React, { useState } from 'react';
import { Link, useNavigate, useParams } from 'react-router-dom';
import { Check, Minus } from 'lucide-react';
import { useApi } from '../hooks/useApi.js';
import { useCrumbs } from '../components/Frame.jsx';
import AskPanel from '../components/AskPanel.jsx';
import Statement from '../components/Statement.jsx';
import FlagItem from '../components/FlagItem.jsx';
import { ProductsPanel } from '../components/Products.jsx';
import { Assurance, Empty, ErrorNotice, Notice, Panel, Skel, StatusTag } from '../components/ui.jsx';
import { FLAG_LABELS, fmtCompact, fmtDate, fmtFull } from '../format.js';

const CHECKS = [
  ['Scope 1', (s) => s.scope1 != null, 20],
  ['Scope 2', (s) => s.scope2 != null, 20],
  ['Scope 3', (s) => s.scope3 != null, 15],
  ['Energy', (s) => s.energy_mwh != null, 10],
  ['Water', (s) => s.water_m3 != null, 10],
  ['Waste', (s) => s.waste_t != null, 10],
  ['External assurance', (s) => ['limited', 'reasonable'].includes(s.assurance_level), 15],
];

export default function Company() {
  const { slug } = useParams();
  const navigate = useNavigate();
  const { data, error, loading, reload } = useApi(`/companies/${slug}`);
  const series = useApi(`/companies/${slug}/series`);
  const [showReviewed, setShowReviewed] = useState(false);
  const cname = data?.company?.name;
  useCrumbs([{ to: '/companies', label: 'Companies' }, { label: cname || '…' }], cname ? {
    title: `${cname}: emissions and ESG data`,
    description: `${cname}${data.company.country ? ` (${data.company.country})` : ''}: Scope 1, 2 and 3 emissions, energy, water, waste and products sold, read from its sustainability reports. Every figure links to the page it came from.`,
  } : {});

  const latest = data?.summary?.latest_year;

  if (loading && !data) {
    return <div className="content"><Skel h={28} w="35%" /><Skel w="50%" style={{ marginTop: 12 }} /><Skel h={320} style={{ marginTop: 24 }} /></div>;
  }
  if (error) return <div className="content"><ErrorNotice error={error} onRetry={reload} /></div>;
  if (!data) return null;

  const { company, summary, reports, flags } = data;
  const open = flags.filter((f) => f.status === 'open');
  const shown = showReviewed ? flags : open;

  return (
    <div className="content">
      <div className="page-head">
        <div>
          <h1>{company.name}</h1>
          <div className="facts">
            {company.sector && <span>Sector <b>{company.sector}</b></span>}
            {company.hq_city && <span title={company.hq_address || undefined}>Based in <b>{[company.hq_city, company.hq_state].filter(Boolean).join(', ')}</b>{company.hq_source?.page ? <> <Link className="src" to={`/reports/${company.hq_source.report_id}/pages/${company.hq_source.page}`}>p. {company.hq_source.page}</Link></> : null}</span>}
            {company.country && <span>Country <b>{company.country}</b></span>}
            {company.ticker && <span>Ticker <b>{company.ticker}</b></span>}
            <span>Reports <b>{summary?.report_count ?? 0}</b></span>
            {company.website && <a href={company.website} target="_blank" rel="noreferrer">Company website</a>}
          </div>
        </div>
        <div className="page-actions"><Link to={`/ingest?company=${company.slug}`} className="btn btn-primary">Add a report</Link></div>
      </div>

      {summary?.has_legacy_data && (
        <Notice tone="info">
          Older figures imported from GreenOrb v3 have no source page, so they are not shown here.
          {latest ? '' : ' Add this company’s sustainability report to read sourced figures.'}
        </Notice>
      )}

      {!latest ? (
        <Panel>
          {reports.some((r) => ['queued', 'processing'].includes(r.status)) ? (
            <Empty title="This company’s report is being read">Figures appear here once reading finishes. This usually takes under a minute after the worker picks it up.</Empty>
          ) : reports.some((r) => r.status === 'processed') ? (
            <Empty title="No figures found in these reports" action={<Link to={`/ingest?company=${company.slug}`} className="btn">Add another report</Link>}>
              GreenOrb read {reports.filter((r) => r.status === 'processed').length === 1 ? 'this company’s report' : 'this company’s reports'} but found no emissions, energy, water or waste tables.
              The figures may be in a separate data appendix, or only in charts.
            </Empty>
          ) : (
            <Empty title="No reports yet" action={<Link to={`/ingest?company=${company.slug}`} className="btn btn-primary">Add a report</Link>}>
              Add a sustainability report to extract this company’s figures with their source pages.
            </Empty>
          )}
        </Panel>
      ) : (
        <div className="grid grid-main">
          <Panel
            title="Key figures"
            hint={`As reported, FY${series.data ? Math.max(series.data.first_year, latest - 4) : latest} to FY${latest}. Each figure links to the page it was read from.`}
            flush
          >
            <Statement series={series.data} />
          </Panel>

          <div style={{ display: 'grid', gap: 20, alignContent: 'start' }}>
            <Panel title="Disclosure completeness" hint={`What FY${latest} covers`}>
              <div className="score">
                <div className="score-value">{summary.disclosure_score}</div>
                <div style={{ flex: 1 }}>
                  <div className="small muted">out of 100</div>
                  <div className="score-bar"><span style={{ width: `${summary.disclosure_score}%` }} /></div>
                </div>
              </div>
              <ul className="checklist" style={{ marginTop: 14 }}>
                {CHECKS.map(([label, ok, pts]) => {
                  const yes = ok(summary);
                  return (
                    <li key={label}>
                      {yes ? <Check size={15} className="yes" aria-label="Disclosed" /> : <Minus size={15} className="no" aria-label="Not disclosed" />}
                      <span style={{ color: yes ? 'var(--ink)' : 'var(--muted)' }}>{label}</span>
                      <span>{pts} pts</span>
                    </li>
                  );
                })}
              </ul>
              <p className="small muted" style={{ marginTop: 12 }}>This scores how complete the disclosure is, not how sustainable the company is.</p>
            </Panel>
            <Panel title="Assurance">
              <Assurance level={summary.assurance_level} />
              <p className="small muted" style={{ marginTop: 8 }}>Whether an independent firm checked the emissions data in the latest report.</p>
            </Panel>
          </div>
        </div>
      )}

      <ProductsPanel products={data.products || []} lca={data.lca} className="mt-20" />

      <div className="grid grid-2 mt-20">
        <Panel
          title="Flags"
          hint={open.length ? `${open.length} open` : 'Nothing open'}
          flush
          action={flags.length > open.length && <button className="btn btn-sm btn-ghost" onClick={() => setShowReviewed((v) => !v)}>{showReviewed ? 'Hide reviewed' : `Show reviewed (${flags.length - open.length})`}</button>}
        >
          {shown.length ? shown.map((f) => <FlagItem key={f.id} flag={f} onChange={() => reload(true)} />) : <Empty>No {showReviewed ? '' : 'open '}flags. A flag is raised only for a jump over the last year, numbers that do not add up, a restated figure or a climate claim that rests on offsets.</Empty>}
          {(data.disclosure?.length > 0 || data.held_figures > 0) && (
            <div className="small muted" style={{ padding: '10px 16px', borderTop: '1px solid var(--line)' }}>
              {data.disclosure?.length > 0 && <div>Not in the latest report: {data.disclosure.map((d) => FLAG_LABELS[d.code] || d.title).join(', ').toLowerCase()}.</div>}
              {data.held_figures > 0 && <div>{data.held_figures} figure{data.held_figures === 1 ? ' is' : 's are'} held back for checking because {data.held_figures === 1 ? 'it disagrees' : 'they disagree'} with this company’s other years.</div>}
            </div>
          )}
        </Panel>
        <Panel title="Ask about this company">
          {reports.some((r) => r.status === 'processed') ? <AskPanel company={company.slug} /> : <Empty>Available once a report has been read.</Empty>}
        </Panel>
      </div>

      <Panel title="Reports" flush className="mt-20">
        <div className="table-wrap">
          <table className="table stack-table">
            <thead><tr><th>Report</th><th>Year</th><th>Status</th><th>Assurance</th><th className="num">Figures</th><th className="num">Open flags</th><th>Added</th></tr></thead>
            <tbody>
              {reports.map((r) => (
                <tr key={r.id} className="link" onClick={(e) => { if (!e.target.closest('a')) navigate(`/reports/${r.id}`); }}>
                  <td>
                    <Link className="name" to={`/reports/${r.id}`}>{r.title || r.file_name || `Report ${r.id}`}</Link>
                    <div className="sub">{{ legacy: 'Imported from v3', url: 'From a link', local: 'Local file', upload: 'Uploaded file' }[r.source_type] || r.source_type}{r.page_count ? `, ${r.page_count} pages` : ''}</div>
                  </td>
                  <td className="nowrap">{r.fiscal_year ? `FY${r.fiscal_year}` : '–'}</td>
                  <td><StatusTag status={r.status} /></td>
                  <td>{r.status === 'processed' ? <Assurance level={r.assurance_level} provider={r.assurance_provider} /> : <span className="faint">–</span>}</td>
                  <td className="num" data-label="Figures">{r.metric_count}</td>
                  <td className="num" data-label="Open flags">{r.open_flags || <span className="faint">–</span>}</td>
                  <td className="nowrap muted" data-label="Added">{fmtDate(r.created_at)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Panel>
    </div>
  );
}
