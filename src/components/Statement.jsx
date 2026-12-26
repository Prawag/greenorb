import React from 'react';
import { Link } from 'react-router-dom';
import { delta, sparkline } from '../spark.js';
import { fmtCompact, fmtFull, fmtUnit } from '../format.js';
import { Skel, Source, evidenceHref } from './ui.jsx';
import { useNarrow } from '../hooks/useNarrow.js';

/** Inline trend line: one point per fiscal year, a gap where a year is missing, a dot on the latest year. */
export function Sparkline({ points, label, width = 72, height = 20 }) {
  const s = sparkline(points.map((p) => ({ x: p.fiscal_year, y: p.value })), width, height);
  if (!s.dots.length) return <span className="faint">–</span>;
  return (
    <svg className="spark" width={width} height={height} viewBox={`0 0 ${width} ${height}`} role="img" aria-label={label}>
      {s.segments.map((d) => <path key={d} d={d} />)}
      {s.dots.map((d) => <circle key={`${d.cx}-${d.cy}`} cx={d.cx} cy={d.cy} r={d.last ? 2.2 : 1.6} className={d.last ? 'last' : ''} />)}
    </svg>
  );
}

/** Change on the previous year. For emissions, energy, water and waste a fall is good; for shares a rise is. */
export function Delta({ pct, points = false, goodWhenUp = false, reason }) {
  const d = delta(pct, { points });
  if (!d.dir) return <span className="faint" title={REASONS[reason] || undefined}>{reason ? 'n/c' : '–'}</span>;
  const good = d.dir === 'flat' ? null : (d.dir === 'up') === goodWhenUp;
  return <span className={good == null ? 'muted' : good ? 'delta-down' : 'delta-up'}>{d.text}</span>;
}
const REASONS = {
  gap: 'Not comparable: the previous year has no figure.',
  boundary_changed: 'Not comparable: one year is standalone, the other consolidated.',
  unit_changed: 'Not comparable: the two years are stored in different units.',
  zero_base: 'The previous year is zero, so a percentage has no meaning.',
};

// Rows of the statement. A row may draw on several metric keys (Scope 2 methods): the first with figures is shown.
const ROWS = [
  { group: 'Greenhouse gas emissions' },
  { label: 'Scope 1 (direct)', keys: ['ghg_scope1'] },
  { label: 'Scope 2 (purchased energy)', keys: ['ghg_scope2_market', 'ghg_scope2_location', 'ghg_scope2'], notes: { ghg_scope2_market: 'market-based', ghg_scope2_location: 'location-based' } },
  { label: 'Scope 3 (value chain)', keys: ['ghg_scope3'] },
  { label: 'Scope 1 + 2, as reported', keys: ['ghg_scope12_total'] },
  { group: 'Energy, water and waste' },
  { label: 'Energy consumed', keys: ['energy_total'] },
  { label: 'Renewable share of energy', keys: ['energy_renewable_pct'], goodWhenUp: true },
  { label: 'Renewable share of electricity', keys: ['electricity_renewable_pct'], optional: true, goodWhenUp: true },
  { label: 'Water withdrawn', keys: ['water_withdrawal'] },
  { label: 'Water consumed', keys: ['water_consumption'] },
  { label: 'Waste generated', keys: ['waste_generated'] },
  { group: 'Size of the business', optional: true },
  { label: 'Revenue (turnover)', keys: ['revenue'], optional: true, neutral: true },
  { label: 'Employees (without workers)', keys: ['employees_total'], optional: true, neutral: true },
  { group: 'Intensity per revenue', optional: true },
  { label: 'Scope 1 + 2 per ₹ crore', keys: ['intensity_ghg_revenue', 'derived_ghg_intensity_revenue'], optional: true },
  { label: 'Energy per ₹ crore', keys: ['intensity_energy_revenue', 'derived_energy_intensity_revenue'], optional: true },
  { label: 'Water per ₹ crore', keys: ['intensity_water_revenue', 'derived_water_intensity_revenue'], optional: true },
  { label: 'Waste per ₹ crore', keys: ['intensity_waste_revenue', 'derived_waste_intensity_revenue'], optional: true },
];

/** Which rows to draw: every core row, optional rows only when they have figures, group heads only above shown rows. */
export function statementRows(series) {
  const byKey = Object.fromEntries([...(series?.metrics || []), ...(series?.derived || [])].map((m) => [m.key, m]));
  const rows = ROWS.map((r) => (r.keys ? { ...r, metric: r.keys.map((k) => byKey[k]).find((m) => m && m.years > 0) || null } : r));
  return rows.filter((r, i) => {
    if (!r.optional) return true;
    if (r.keys) return Boolean(r.metric);
    const next = rows.findIndex((x, j) => j > i && x.group);
    return rows.slice(i + 1, next === -1 ? undefined : next).some((x) => x.metric);
  });
}

/**
 * The company's figures as a statement: one column per fiscal year, the change on the previous year
 * under the latest figure, a trend line, compound growth, and the page each figure was read from.
 */
export default function Statement({ series, maxYears = 5, held = {} }) {
  const narrow = useNarrow();
  if (!series) return <div className="panel-body"><Skel h={220} /></div>;
  const last = series.last_year;
  const years = [];
  const span = narrow ? Math.min(3, maxYears) : maxYears;   // a phone shows the three latest years; the trend line keeps the rest
  for (let y = Math.max(series.first_year, last - span + 1); y <= last; y += 1) years.push(y);
  const rows = statementRows(series);
  return (
    <div className="table-wrap">
      <table className="table statement dense">
        <thead>
          <tr>
            <th>Metric</th>
            {years.map((y) => <th key={y} className="num">FY{y}</th>)}
            <th className="num" title="Change on the previous year">YoY</th>
            <th>Trend</th>
            <th className="num" title="Compound annual growth over the years shown in its tooltip">CAGR</th>
            <th>Source</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => {
            if (r.group) return <tr key={r.group} className="group"><td colSpan={years.length + 5}>{r.group}</td></tr>;
            const m = r.metric;
            const at = (y) => m?.points.find((p) => p.fiscal_year === y && p.value != null);
            const latest = m?.points.filter((p) => p.value != null).slice(-1)[0];
            const share = m?.kind === 'share';
            const src = latest?.source || latest?.sources?.[0];
            return (
              <tr key={r.label}>
                <td>
                  <div className="metric">{r.label}</div>
                  <div className="sub">
                    {m ? fmtUnit(m.unit) : r.keys.some((k) => k in held) ? 'Read, not proven yet' : 'Not found in reports'}
                    {m && r.notes?.[m.key] ? `, ${r.notes[m.key]}` : ''}
                    {m?.kind === 'derived' ? ', derived from sourced figures' : m?.kind === 'intensity' ? ', as reported' : ''}
                    {latest?.boundary ? `, ${latest.boundary}` : ''}
                  </div>
                </td>
                {years.map((y) => {
                  const p = at(y);
                  const s = p?.source || p?.sources?.[0];
                  return (
                    <td key={y} className="num">
                      {p ? (
                        <>
                          {s?.page ? <Link className="cell-link" to={evidenceHref(s.report_id, s.page, s.quote)} title={`${fmtFull(p.value)} ${fmtUnit(p.unit)}, page ${s.page}`}>{fmtCompact(p.value)}</Link>
                            : <span title={`${fmtFull(p.value)} ${fmtUnit(p.unit)}`}>{fmtCompact(p.value)}</span>}
                          {p.restated && <sup className="restated" title="An earlier report gave a different figure for this year">r</sup>}
                        </>
                      ) : <span className="faint">–</span>}
                    </td>
                  );
                })}
                <td className="num">
                  {latest ? (r.neutral
                    ? <span className="muted">{delta(latest.yoy_pct).text}</span>
                    : <Delta pct={share ? latest.yoy_abs : latest.yoy_pct} points={share} goodWhenUp={r.goodWhenUp} reason={latest.yoy_reason} />) : <span className="faint">–</span>}
                </td>
                <td>{m ? <Sparkline points={m.points.filter((p) => p.fiscal_year >= years[0])} label={`${r.label}, FY${years[0]} to FY${last}`} /> : null}</td>
                <td className="num">
                  {m?.cagr ? <span className="muted" title={`FY${m.cagr.from} to FY${m.cagr.to}`}>{delta(m.cagr.pct).text}</span> : <span className="faint">–</span>}
                </td>
                <td>{src ? <Source reportId={src.report_id} page={src.page} quote={src.quote} /> : null}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}
