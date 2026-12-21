import React from 'react';
import { Link } from 'react-router-dom';
import { useApi } from '../hooks/useApi.js';
import { useCrumbs } from '../components/Frame.jsx';
import { useReviewer } from '../components/Reviewer.jsx';
import { Empty, ErrorNotice, Notice, PageHead, Panel, Skel } from '../components/ui.jsx';
import { FLAG_LABELS, timeAgo } from '../format.js';

// Plain words for the stored reason codes (Backend/migrations/007 and worker pipeline.zero_reason).
export const FAILURES = {
  fetch_http: 'The source refused or no longer has the file (HTTP 4xx)',
  fetch_transient: 'The source was busy or unreachable after every retry',
  fetch_blocked: 'The address is not allowed (private or malformed)',
  too_large: 'The file is over the download limit',
  not_pdf: 'The address did not lead to a PDF',
  encrypted: 'The PDF is password-protected',
  unreadable_pdf: 'The PDF is corrupt or unsupported',
  no_text: 'No text layer, and OCR could not read it',
  missing_file: 'A local file the worker could not open',
  no_source: 'Neither a stored file nor an address',
  crash: 'The worker stopped on every attempt',
  error: 'Another error',
  'not recorded': 'Failed before reasons were recorded',
};
export const EMPTY = {
  no_keywords: 'No page mentions emissions, energy, water or waste',
  keywords_no_tables: 'The topics are there, but no figure could be read (often charts)',
  llm_missed: 'Figures may be in prose, and no AI reader was available',
  values_rejected: 'Readings were found, but none had a unit, a period and a place on the page',
  scanned_no_ocr: 'Most pages are images that OCR did not read',
  truncated: 'The report is longer than the page limit',
  'not recorded': 'Read before reasons were recorded',
};
const LLM = { used: 'Read with the AI reader', unavailable: 'AI reader unavailable at the time', not_configured: 'No AI reader configured', 'not recorded': 'Not recorded' };

export const STAGES = { fetch: 'Download', parse: 'Read the PDF layout', tables: 'Read tables', llm: 'AI reader', checks: 'Assurance, targets and flags', index: 'Page text for Ask', snapshots: 'Page snapshots' };
export const workerState = (w) => (!w.alive ? (w.state === 'stopped' ? 'Stopped' : 'Not responding') : w.state === 'working' ? 'Reading a report' : 'Waiting for work');

/** Rows of a count table with each row's share of the total, largest first. */
export function shares(rows, key) {
  const total = rows.reduce((a, r) => a + r.n, 0);
  return rows.map((r) => ({ key: r[key], n: r.n, pct: total ? Math.round((r.n / total) * 100) : 0 }));
}

/** The two accuracy counts in words: figures held back, and stored signals not yet re-checked. */
export function accuracyLine(data) {
  const h = data.held_figures || { figures: 0, companies: 0 };
  return {
    held: h.figures ? `${h.figures.toLocaleString()} in ${h.companies.toLocaleString()} compan${h.companies === 1 ? 'y' : 'ies'}` : 'None',
    waiting: data.signals_awaiting_recheck ? data.signals_awaiting_recheck.toLocaleString() : 'None',
  };
}

function Counts({ rows, labels, name, unit = 'Reports' }) {
  if (!rows.length) return <Empty>Nothing to show.</Empty>;
  return (
    <table className="table dense">
      <thead><tr><th>{name}</th><th className="num">{unit}</th><th className="num">Share</th><th aria-hidden /></tr></thead>
      <tbody>
        {rows.map((r) => (
          <tr key={r.key}>
            <td><div className="metric">{labels[r.key] || r.key}</div><div className="sub">{r.key}</div></td>
            <td className="num">{r.n.toLocaleString()}</td>
            <td className="num">{r.pct}%</td>
            <td style={{ width: '30%' }}><div className="score-bar"><span style={{ width: `${r.pct}%` }} /></div></td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

export default function Pipeline() {
  useCrumbs([{ to: '/review', label: 'Review' }, { label: 'Pipeline' }]);
  const reviewer = useReviewer();
  const { data, error, reload } = useApi(reviewer.isReviewer ? '/pipeline' : null, { poll: 60000 });
  if (!reviewer.isReviewer) {
    return <div className="content"><PageHead title="Pipeline">How report reading is going.</PageHead>
      <Notice tone="info" action={<button className="btn btn-sm" onClick={reviewer.open}>Reviewer sign-in</button>}>Sign in as a reviewer to see the pipeline summary.</Notice></div>;
  }
  const q = data?.queue;
  return (
    <div className="content">
      <PageHead title="Pipeline">Why reports fail, why some come back without figures, and how long the queue has waited.</PageHead>
      <ErrorNotice error={error} onRetry={reload} />
      {!data ? <Skel h={240} /> : (
        <>
          <Panel flush>
            <table className="table dense">
              <thead><tr><th>Waiting</th><th>Being read</th><th>Read in the last 24 hours</th><th>Failed</th><th>Oldest waiting</th><th>Worker last seen</th></tr></thead>
              <tbody><tr>
                <td className="strong">{q.queued}</td><td>{q.running}</td><td>{q.succeeded_24h}</td><td>{q.failed}</td>
                <td>{q.oldest_queued_s != null ? `${Math.round(q.oldest_queued_s / 60)} min` : '–'}</td>
                <td>{q.worker_last_seen ? timeAgo(q.worker_last_seen) : 'never'}</td>
              </tr></tbody>
            </table>
          </Panel>
          <div className="grid grid-2 mt-20">
            <Panel title="Workers" hint={`${data.workers_alive} alive now. A worker counts as alive for two minutes after its last heartbeat.`} flush>
              {data.workers.length ? (
                <table className="table dense">
                  <thead><tr><th>Worker</th><th>State</th><th className="num">Reports read</th><th>Last heartbeat</th></tr></thead>
                  <tbody>
                    {data.workers.map((w) => (
                      <tr key={w.id} className={w.alive ? '' : 'dim'}>
                        <td><div className="metric">{w.id}</div><div className="sub">{[w.mode, w.version && `v${w.version}`, w.llm].filter(Boolean).join(', ')}</div></td>
                        <td><span className={`tag ${w.alive ? (w.state === 'working' ? 'tag-info' : 'tag-ok') : 'tag-quiet'}`}>{workerState(w)}</span></td>
                        <td className="num">{w.jobs_done}</td>
                        <td className="nowrap muted">{timeAgo(w.last_seen)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              ) : <Empty>No worker has reported in yet. Workers report after they update to this version.</Empty>}
            </Panel>
            <Panel title="Where the time goes" hint="Seconds per stage over the last 100 reports read" flush>
              {data.stage_timings.length ? (
                <table className="table dense">
                  <thead><tr><th>Stage</th><th className="num">Median</th><th className="num">Slowest</th><th className="num">Reports</th></tr></thead>
                  <tbody>
                    {data.stage_timings.map((t) => (
                      <tr key={t.stage}><td className="metric">{STAGES[t.stage] || t.stage}</td><td className="num">{t.median_s} s</td><td className="num">{t.max_s} s</td><td className="num">{t.reports}</td></tr>
                    ))}
                  </tbody>
                </table>
              ) : <Empty>No timings yet. They are recorded for reports read from this version on.</Empty>}
            </Panel>
          </div>
          <div className="grid grid-2 mt-20">
            <Panel title="Accuracy checks" hint="Run at the start of every queue run and after every report" flush>
              <table className="table dense">
                <tbody>
                  <tr><td><div className="metric">Figures held back</div><div className="sub">They disagree with the same company’s other years or with their own parts. Hidden from public pages until read again or verified.</div></td>
                    <td className="num strong">{accuracyLine(data).held}</td></tr>
                  <tr><td><div className="metric">Signals waiting for a re-check</div><div className="sub">Raised under older rules. Hidden until the worker has checked them against the current ones.</div></td>
                    <td className="num strong">{accuracyLine(data).waiting}</td></tr>
                </tbody>
              </table>
            </Panel>
            <Panel title="Reader notes" hint="Problems in our own reading and facts about coverage. Never shown as flags against a company." flush
              action={<Link className="btn btn-sm btn-ghost" to="/review?show=notes">Open the list</Link>}>
              <Counts rows={shares((data.reader_notes || []).map((n) => ({ code: n.code, n: n.n })), 'code')} labels={FLAG_LABELS} name="Note" unit="Notes" />
            </Panel>
          </div>
          <div className="grid grid-2 mt-20">
            <Panel title="Reports read without figures" hint={`${data.empty_reports.toLocaleString()} processed reports hold no figure`} flush>
              <Counts rows={shares(data.empty_reports_by_reason, 'reason')} labels={EMPTY} name="Reason" />
            </Panel>
            <Panel title="Failed reports" flush><Counts rows={shares(data.failures_by_code, 'code')} labels={FAILURES} name="Reason" /></Panel>
          </div>
          <div className="grid grid-2 mt-20">
            <Panel title="AI reader" hint="Reports read while it was unavailable are read again automatically" flush>
              <Counts rows={shares(data.llm_status, 'status')} labels={LLM} name="State" />
            </Panel>
            <Panel title="Latest failures" flush>
              {data.recent_failures.length ? (
                <table className="table dense"><tbody>
                  {data.recent_failures.map((f) => (
                    <tr key={f.id}>
                      <td><Link className="name" to={`/reports/${f.id}`}>{f.company_name}</Link><div className="sub">{FAILURES[f.error_code] || f.error || 'No reason recorded'}</div></td>
                      <td className="nowrap muted">{timeAgo(f.updated_at)}</td>
                    </tr>
                  ))}
                </tbody></table>
              ) : <Empty>No failed reports.</Empty>}
            </Panel>
          </div>
        </>
      )}
    </div>
  );
}
