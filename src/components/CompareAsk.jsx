import React, { useState } from 'react';
import { Link } from 'react-router-dom';
import { api } from '../api.js';
import { fmtFull, fmtUnit } from '../format.js';
import { Source } from './ui.jsx';

const SUGGESTIONS = ['Compare Scope 1 emissions', 'Compare Scope 3 emissions', 'How much renewable energy does each use?', 'Who has assured emissions data?'];

/** What the question will be put to: a sector when one is filtered, otherwise the first companies on the page. */
export function compareTarget(sector, rows, max = 8) {
  if (sector) return { body: { sector }, label: `companies in ${sector}` };
  const slugs = rows.filter((r) => r.latest_year).slice(0, max).map((r) => r.slug);
  return slugs.length >= 2 ? { body: { companies: slugs }, label: `the first ${slugs.length} companies listed` } : null;
}

/** One question put to several companies; every line of the answer cites a page of that company's own report. */
export default function CompareAsk({ sector, rows }) {
  const [q, setQ] = useState('');
  const [busy, setBusy] = useState(false);
  const [res, setRes] = useState(null);
  const [err, setErr] = useState(null);
  const target = compareTarget(sector, rows || []);
  const ask = async (text) => {
    const question = (text ?? q).trim();
    if (question.length < 3 || busy || !target) return;
    setBusy(true); setErr(null); setQ(question);
    try { setRes(await api('/ask/compare', { method: 'POST', body: { ...target.body, question } })); } catch (e) { setErr(e.message); setRes(null); } finally { setBusy(false); }
  };
  if (!target) return <p className="small muted">Filter to a sector, or list at least two companies with figures, to ask across them.</p>;
  return (
    <div style={{ display: 'grid', gap: 12 }}>
      <form className="row" style={{ flexWrap: 'nowrap' }} onSubmit={(e) => { e.preventDefault(); ask(); }}>
        <input className="input" placeholder={`Ask across ${target.label}`} value={q} onChange={(e) => setQ(e.target.value)} maxLength={500} aria-label="Question for several companies" />
        <button className="btn btn-primary" disabled={busy || q.trim().length < 3}>{busy ? 'Reading…' : 'Ask'}</button>
      </form>
      {!res && !err && <div className="suggest">{SUGGESTIONS.map((s) => <button key={s} type="button" className="btn btn-sm" onClick={() => ask(s)}>{s}</button>)}</div>}
      {err && <div className="small" role="alert" style={{ color: 'var(--red)' }}>{err}</div>}
      {res && (
        <div aria-live="polite">
          {res.rows?.length ? (
            <div className="table-wrap">
              <table className="table dense">
                <thead><tr><th className="num">#</th><th>Company</th><th>Metric</th><th className="num">Year</th><th className="num">Figure</th><th>Source</th></tr></thead>
                <tbody>
                  {res.rows.map((r) => (
                    <tr key={`${r.metric}-${r.company.slug}`}>
                      <td className="num muted">{r.rank}</td>
                      <td><Link className="name" to={`/companies/${r.company.slug}`}>{r.company.name}</Link></td>
                      <td className="muted">{r.label}</td>
                      <td className="num">FY{r.fiscal_year}</td>
                      <td className="num">{fmtFull(r.value)} <span className="figure-unit">{fmtUnit(r.unit)}</span></td>
                      <td><Source reportId={r.source.report_id} page={r.source.page} quote={r.source.quote} /></td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : <div className="ask-a" style={{ whiteSpace: 'pre-line' }}>{res.answer}</div>}
          {res.notes?.map((n) => <p key={n} className="small muted" style={{ marginTop: 8 }}>{n}</p>)}
          {res.missing?.length > 0 && (
            <ul className="ask-missing" aria-label="Not in the reports">
              {res.missing.map((m, i) => <li key={i}><b>{m.company ? `${m.company}, ${m.what}` : m.what}:</b> {m.why}</li>)}
            </ul>
          )}
          {!res.rows?.length && res.sources?.length > 0 && (
            <div className="ask-src" style={{ marginTop: 10 }}>
              <span className="muted">{res.mode === 'extractive' ? 'Most relevant passages' : 'Sources, each from the company it is cited for'}</span>
              {res.sources.map((s) => (
                <div key={s.chunk_id} className="row" style={{ gap: 6 }}>
                  <span className="muted">[{s.n}]</span>
                  <Source reportId={s.report_id} page={s.page} label={`${s.company_name}, p. ${s.page}`} />
                </div>
              ))}
            </div>
          )}
        </div>
      )}
    </div>
  );
}
