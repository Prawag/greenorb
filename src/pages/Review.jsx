import { Link } from 'react-router-dom';
import React from 'react';
import { useSearchParams } from 'react-router-dom';
import { useApi } from '../hooks/useApi.js';
import { useCrumbs } from '../components/Frame.jsx';
import FlagItem from '../components/FlagItem.jsx';
import { useReviewer } from '../components/Reviewer.jsx';
import { Empty, ErrorNotice, Notice, PageHead, Pager, Panel, SkelRows } from '../components/ui.jsx';
import { FLAG_LABELS, READER_CODES, SIGNAL_CODES } from '../format.js';

const STATUS = [['open', 'Open'], ['confirmed', 'Confirmed'], ['dismissed', 'Dismissed'], ['all', 'All']];

export default function Review() {
  useCrumbs([{ label: 'Review queue' }]);
  const [params, setParams] = useSearchParams();
  const reviewer = useReviewer();
  const status = params.get('status') || 'open';
  const severity = params.get('severity') || '';
  const code = params.get('code') || '';
  // Reader notes (problems in our own reading) are a reviewer's worklist; the public list holds signals only.
  const notes = reviewer.isReviewer && params.get('show') === 'notes';
  const page = Number(params.get('page') || 1);
  const limit = 20;
  const set = (patch) => {
    const n = new URLSearchParams(params);
    Object.entries(patch).forEach(([k, v]) => (v ? n.set(k, v) : n.delete(k)));
    if (!('page' in patch)) n.delete('page');
    setParams(n, { replace: true });
  };
  const qs = new URLSearchParams({ status, page, limit });
  if (severity) qs.set('severity', severity);
  if (code) qs.set('code', code);
  if (notes) qs.set('audience', 'reader');
  const { data, error, loading, reload } = useApi(`/flags?${qs}`);
  const types = notes ? READER_CODES : SIGNAL_CODES;
  const counts = data?.open_by_severity || {};

  return (
    <div className="content">
      <PageHead title="Review queue" actions={<Link className="btn" to="/pipeline">Pipeline summary</Link>}>
        A flag is raised only for something in a company’s own numbers or claims: a jump over the last year, a total that does not equal its parts, a figure restated between reports, or a climate claim that rests on offsets or has no nearer milestone. Each shows the page it comes from. Figures we could not read, and what a report leaves out, are not flags.
      </PageHead>
      {!reviewer.isReviewer && (
        <Notice tone="info" action={<button className="btn btn-sm" onClick={reviewer.open}>Reviewer sign-in</button>}>You can browse flags. Sign in as a reviewer to confirm or dismiss them.</Notice>
      )}
      <ErrorNotice error={error} onRetry={reload} />

      <Panel flush>
        <div className="toolbar">
          {reviewer.isReviewer && (
            <div className="segmented" role="group" aria-label="List">
              <button className={!notes ? 'on' : ''} aria-pressed={!notes} onClick={() => set({ show: '', code: '' })}>Company flags</button>
              <button className={notes ? 'on' : ''} aria-pressed={notes} onClick={() => set({ show: 'notes', code: '' })}>Reader notes</button>
            </div>
          )}
          <div className="segmented" role="group" aria-label="Status">
            {STATUS.map(([v, l]) => <button key={v} className={status === v ? 'on' : ''} aria-pressed={status === v} onClick={() => set({ status: v === 'open' ? '' : v })}>{l}</button>)}
          </div>
          <select className="select" value={severity} onChange={(e) => set({ severity: e.target.value })} aria-label="Severity">
            <option value="">Any severity</option>
            {[['high', 'High'], ['medium', 'Medium'], ['low', 'Low'], ['info', 'Note']].map(([v, l]) => <option key={v} value={v}>{l}{counts[v] ? ` (${counts[v]} open)` : ''}</option>)}
          </select>
          <select className="select" value={code} onChange={(e) => set({ code: e.target.value })} aria-label="Flag type">
            <option value="">Any type</option>
            {types.map((k) => <option key={k} value={k}>{FLAG_LABELS[k]}</option>)}
          </select>
          {(severity || code) && <button className="btn btn-sm btn-ghost" onClick={() => set({ severity: '', code: '' })}>Clear filters</button>}
        </div>
        {loading && !data ? <SkelRows rows={8} /> : data?.data?.length ? (
          data.data.map((f) => <FlagItem key={f.id} flag={f} showCompany onChange={() => reload(true)} />)
        ) : (
          <Empty title={status === 'open' ? (notes ? 'No reader notes' : 'No open flags') : 'No flags'}>{status === 'open' ? (notes ? 'No open notes on our own reading match these filters.' : 'No company has an open flag matching these filters.') : 'No flags match these filters.'}</Empty>
        )}
        {data && <Pager page={data.page} totalPages={data.totalPages} total={data.total} limit={limit} onChange={(p) => set({ page: String(p) })} />}
      </Panel>
    </div>
  );
}
