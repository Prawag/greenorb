import React, { useState } from 'react';
import { Link, useNavigate, useParams } from 'react-router-dom';
import { Check, Clock, Minus } from 'lucide-react';
import { useApi } from '../hooks/useApi.js';
import { useCrumbs } from '../components/Frame.jsx';
import AskPanel from '../components/AskPanel.jsx';
import Statement from '../components/Statement.jsx';
import FlagItem from '../components/FlagItem.jsx';
import { ProductsPanel } from '../components/Products.jsx';
import { Assurance, Empty, ErrorNotice, Notice, Panel, Skel, StatusTag } from '../components/ui.jsx';
import { fmtDate } from '../format.js';

const CHECKS = [
  ['Scope 1', (s) => s.scope1 != null, 20, /^ghg_scope1$/],
  ['Scope 2', (s) => s.scope2 != null, 20, /^ghg_scope2/],
  ['Scope 3', (s) => s.scope3 != null, 15, /^ghg_scope3$/],
  ['Energy', (s) => s.energy_mwh != null, 10, /^energy_total$/],
  ['Water', (s) => s.water_m3 != null, 10, /^water_/],
  ['Waste', (s) => s.waste_t != null, 10, /^waste_generated$/],
  ['External assurance', (s) => ['limited', 'reasonable'].includes(s.assurance_level), 15],
];

/**
 * What GreenOrb can show for the company's latest year. A gap has two causes that must not look alike: the figure was read
 * but its page does not prove it yet, or none was found. Neither says that the company leaves it out of its report.
 */
export const coverageChecks = (summary, held = {}) => CHECKS.map(([label, ok, pts, keys]) => ({
  label, pts, state: ok(summary) ? 'shown' : keys && Object.entries(held).some(([k, year]) => keys.test(k) && year >= (summary.latest_year ?? 0)) ? 'held' : 'none',
}));

/** " for FY2024", or ", FY2020 to FY2024": the years in the table, five at most. */
const yearsShown = (series, latest) => {
  const last = series?.last_year ?? latest;
  const first = series ? Math.max(series.first_year, last - 4) : last;
  return first === last ? ` for FY${last}` : `, FY${first} to FY${last}`;
};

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

  // A company of which only an intensity or its turnover is proven has no year in the directory, but it has a table to show.
  const latest = data?.summary?.latest_year ?? series.data?.last_year ?? null;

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
          ) : data.held_figures > 0 ? (
            <Empty title="No proven figures yet" action={<Link to={`/ingest?company=${company.slug}`} className="btn">Add another report</Link>}>
              GreenOrb read {data.held_figures.toLocaleString()} figure{data.held_figures === 1 ? '' : 's'} in this company’s reports, but nothing proves {data.held_figures === 1 ? 'it' : 'them'} yet.
              A figure appears here as soon as its page or a second reading confirms it.
            </Empty>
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
            hint={`As reported${yearsShown(series.data, latest)}. Each figure links to the page it was read from.`}
            flush
          >
            <Statement series={series.data} held={data.held_metrics} />
          </Panel>

          <div style={{ display: 'grid', gap: 20, alignContent: 'start' }}>
            {summary?.disclosure_score != null && <Panel title="Data coverage" hint={`What GreenOrb can show for FY${latest}`}>
              <div className="score">
                <div className="score-value">{summary.disclosure_score}</div>
                <div style={{ flex: 1 }}>
                  <div className="small muted">out of 100</div>
                  <div className="score-bar"><span style={{ width: `${summary.disclosure_score}%` }} /></div>
                </div>
              </div>
              <ul className="checklist" style={{ marginTop: 14 }}>
                {coverageChecks(summary, data.held_metrics).map(({ label, pts, state }) => (
                  <li key={label}>
                    {state === 'shown' ? <Check size={15} className="yes" aria-label="Shown" />
                      : state === 'held' ? <Clock size={15} className="no" aria-label="Read, not proven yet" />
                      : <Minus size={15} className="no" aria-label="Not found" />}
                    <span style={{ color: state === 'shown' ? 'var(--ink)' : 'var(--muted)' }}>{label}</span>
                    <span>{state === 'held' ? 'not proven yet' : `${pts} pts`}</span>
                  </li>
                ))}
              </ul>
              <p className="small muted" style={{ marginTop: 12 }}>This scores how much GreenOrb can show with proof, not how sustainable the company is. A gap does not mean that the company leaves it out.</p>
            </Panel>}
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
          {shown.length ? shown.map((f) => <FlagItem key={f.id} flag={f} onChange={() => reload(true)} />) : <Empty>No {showReviewed ? '' : 'open '}flags. A flag is raised only for a jump over the last year, a restated figure or a climate claim that rests on offsets.</Empty>}
          {(data.disclosure?.length > 0 || (data.held_figures > 0 && latest)) && (
            <div className="small muted" style={{ padding: '10px 16px', borderTop: '1px solid var(--line)' }}>
              {data.disclosure?.some((d) => d.code === 'NO_ASSURANCE') && <div>The latest report says that no outside firm checked its emissions data.</div>}
              {data.held_figures > 0 && latest && <div>{data.held_figures.toLocaleString()} more figure{data.held_figures === 1 ? ' was' : 's were'} read from these reports and {data.held_figures === 1 ? 'is' : 'are'} not shown, because nothing proves {data.held_figures === 1 ? 'it' : 'them'} yet.</div>}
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
