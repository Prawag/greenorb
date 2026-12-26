import React, { Suspense, lazy, useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Link, useNavigate, useSearchParams } from 'react-router-dom';
import { ArrowUpRight, X } from 'lucide-react';
import { useApi } from '../hooks/useApi.js';
import { useCrumbs } from '../components/Frame.jsx';
import { Empty, ErrorNotice, Skel } from '../components/ui.jsx';
import { fmtCompact, timeAgo } from '../format.js';
import { C, placeStyle } from '../components/places.js';


// three.js and the globe are ~2 MB of JavaScript: load them after the overview has painted.
import { isNarrow, useNarrow } from '../hooks/useNarrow.js';

const Earth = lazy(() => import('../components/Earth.jsx'));

// Emissions lead: what companies emit, by place. Flags come last, because few companies have one
// (a flag is raised only on evidence in the company's own numbers or claims).
const LAYERS = [
  { id: 'emissions', label: 'Emissions' },
  { id: 'disclosure', label: 'Coverage' },
  { id: 'assurance', label: 'Assurance' },
  { id: 'flags', label: 'Flags' },
];
export const DEFAULT_LAYER = 'emissions';

const s12 = (p) => (p.scope1 || 0) + (p.scope2 || 0);
const initials = (name = '') => name.replace(/\b(ltd|limited|inc|plc|corp|co)\b\.?/gi, '').trim().split(/\s+/).slice(0, 2).map((w) => w[0]).join('').toUpperCase();
const tco2 = (v) => `${fmtCompact(v)} t`;
const short = (v) => new Intl.NumberFormat('en-US', { notation: 'compact', maximumFractionDigits: v >= 1e9 ? 1 : 0 }).format(v);

// What the emissions layer measures. Emissions add up across a place; intensity is a ratio, so a place shows its median.
export const MEASURES = {
  s12: { label: 'Scope 1 + 2', unit: 't', of: (p) => (p.scope1 == null && p.scope2 == null ? null : (p.scope1 || 0) + (p.scope2 || 0)), sum: true },
  s3: { label: 'Scope 3', unit: 't', of: (p) => p.scope3 ?? null, sum: true },
  intensity: { label: 'Intensity', unit: 't per ₹ crore', of: (p) => p.intensity_ghg ?? null, sum: false },
};

/** The measure of a place: the sum of its companies' figures, or their median for a ratio. Null when none has one. */
export function measureOf(companies, key) {
  const m = MEASURES[key] || MEASURES.s12;
  const vals = companies.map(m.of).filter((v) => v != null).sort((a, b) => a - b);
  if (!vals.length) return null;
  if (m.sum) return vals.reduce((a, v) => a + v, 0);
  const mid = Math.floor(vals.length / 2);
  return vals.length % 2 ? vals[mid] : (vals[mid - 1] + vals[mid]) / 2;
}

/**
 * One marker per place. Companies placed at a city (from the address in their filing) share that city's
 * marker; companies known only by country share the country's, so nothing is drawn where it isn't.
 */
export function buildPlaces(points, measure = 's12') {
  const map = new Map();
  for (const p of points) {
    const byCountry = p.location_precision === 'country';
    const byCity = !byCountry && p.hq_city;
    const key = byCountry ? `k:${p.country}` : byCity ? `t:${p.country}|${p.hq_state || ''}|${p.hq_city}` : `c:${p.slug}`;
    const g = map.get(key) || {
      key, measureKey: measure, exact: !byCountry, city: byCity ? p.hq_city : null, state: byCity ? p.hq_state : null,
      label: byCountry ? p.country : byCity ? p.hq_city : p.name, country: p.country, lat: p.lat, lng: p.lng, companies: [],
    };
    g.companies.push(p);
    map.set(key, g);
  }
  return [...map.values()].map(summarise);
}

/** Totals a place card and its marker show, from the companies at that place. */
function summarise(g) {
  const cs = [...g.companies].sort((a, b) => s12(b) - s12(a));
  const scored = cs.filter((c) => c.disclosure_score != null);
  const assured = cs.filter((c) => ['limited', 'reasonable'].includes(c.assurance_level)).length;
  return {
    ...g,
    companies: cs,
    count: cs.length,
    total: cs.reduce((a, c) => a + s12(c), 0),
    measure: measureOf(cs, g.measureKey),
    measureUnit: (MEASURES[g.measureKey] || MEASURES.s12).unit,
    withMeasure: cs.filter((c) => (MEASURES[g.measureKey] || MEASURES.s12).of(c) != null).length,
    open: cs.reduce((a, c) => a + (c.open_flags || 0), 0),
    material: cs.reduce((a, c) => a + (c.open_material_flags || 0), 0),
    withMaterial: cs.filter((c) => c.open_material_flags > 0).length,
    score: scored.length ? Math.round(scored.reduce((a, c) => a + c.disclosure_score, 0) / scored.length) : null,
    assured,
    assuredPct: cs.length ? Math.round((assured / cs.length) * 100) : null,
  };
}

/** Degrees of latitude and longitude one marker stands for at a camera altitude: far out, cities merge into regions. */
export function cellFor(altitude) {
  if (altitude > 1.8) return 8;
  if (altitude > 1.1) return 4;
  if (altitude > 0.6) return 2;
  return 0;
}

/**
 * Merge nearby city markers into one regional marker when the globe is zoomed out. Country markers
 * (companies known only by country) are never merged with cities. A cluster sits at the centre of its
 * members weighted by company count, is named after its largest city, and lists every company.
 */
export function clusterPlaces(places, cell) {
  if (!cell) return places;
  const out = [];
  const cells = new Map();
  for (const p of places) {
    if (!p.exact) { out.push(p); continue; }
    const key = `g:${cell}:${p.country}:${Math.floor(p.lat / cell)}:${Math.floor(p.lng / cell)}`;
    (cells.get(key) || cells.set(key, []).get(key)).push(p);
  }
  for (const [key, members] of cells) {
    if (members.length === 1) { out.push(members[0]); continue; }
    const big = [...members].sort((a, b) => b.count - a.count || a.label.localeCompare(b.label))[0];
    const n = members.reduce((a, m) => a + m.count, 0);
    out.push(summarise({
      key, measureKey: big.measureKey, exact: true, cluster: true, city: null, state: null, country: big.country,
      label: `${big.label} +${members.length - 1}`,
      cities: members.map((m) => m.label),
      lat: members.reduce((a, m) => a + m.lat * m.count, 0) / n,
      lng: members.reduce((a, m) => a + m.lng * m.count, 0) / n,
      companies: members.flatMap((m) => m.companies),
    }));
  }
  return out;
}

const LEGENDS = {
  flags: [[C.red, 'Medium or high flags'], [C.amber, 'Low flags only'], [C.lime, 'No open flags']],
  disclosure: [[C.lime, '70 and above'], [C.amber, '40 to 69'], [C.white, 'Below 40']],
  assurance: [[C.lime, 'Half or more assured'], [C.amber, 'Some assured'], [C.white, 'No assurance found']],
  emissions: [[C.white, 'Marker size shows the measure chosen']],
};

/** Sectors on the map with how many companies each has, largest first. */
export function sectorCounts(points) {
  const m = new Map();
  for (const p of points) m.set(p.sector || 'Unclassified', (m.get(p.sector || 'Unclassified') || 0) + 1);
  return [...m.entries()].map(([sector, n]) => ({ sector, n })).sort((a, b) => b.n - a.n || a.sector.localeCompare(b.sector));
}

/* ── Place card ────────────────────────────────────────────────────── */
function PlaceCard({ place, layer, sector, onClose }) {
  const st = placeStyle(place, layer, place.total);
  const [pos, setPos] = useState(null);
  useEffect(() => {
    const g = document.querySelector('.home-globe');
    if (!g) return;
    const r = g.getBoundingClientRect();
    // The globe flies the place to the centre; the card sits to its left so the marker label stays visible.
    const mobile = window.matchMedia('(max-width: 900px)').matches;
    setPos(mobile ? {} : { left: Math.max(94, r.width / 2 - 384), top: Math.max(84, r.height / 2 - 190) });
  }, [place.key]);
  useEffect(() => {
    const onKey = (e) => e.key === 'Escape' && onClose();
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [onClose]);
  if (!pos) return null;
  return (
    <section className="panel place-card" style={pos} aria-label={`${place.label} companies`}>
      <div className="pc-head">
        <div style={{ flex: 1, minWidth: 0 }}>
          <span className="tag" style={{ color: st.color, background: 'rgba(255,255,255,.07)' }}>
            <span className="status-dot" style={{ background: st.color }} />
            {place.material ? `${place.withMaterial} with medium or high flags` : place.open ? `${place.open} low-severity flags` : 'No open flags'}
          </span>
          <h3 style={{ marginTop: 10 }}>{place.label}</h3>
          <div className="small muted">
            {place.count} compan{place.count === 1 ? 'y' : 'ies'} with figures{place.cluster ? ` across ${place.cities.length} cities: ${place.cities.slice(0, 4).join(', ')}${place.cities.length > 4 ? '…' : ''}. Zoom in to separate them` : place.city ? `, based in ${[place.city, place.state].filter(Boolean).join(', ')} per their filings` : place.exact ? '' : ', placed at the country'}
          </div>
        </div>
        <button className="btn btn-sm icon-btn" onClick={onClose} aria-label="Close"><X /></button>
      </div>
      <div className="row small faint" style={{ padding: '0 18px 6px', justifyContent: 'space-between' }}>
        <span>Company</span><span>Scope 1 + 2, latest year</span>
      </div>
      <ul className="place-list">
        {place.companies.slice(0, 8).map((c) => (
          <li key={c.slug}>
            <Link to={`/companies/${c.slug}`}>
              <span className="nm">{c.name}</span>
              <span className="vl">{s12(c) ? tco2(s12(c)) : '–'}</span>
              <span className="meta">
                <span className={`sev ${c.open_material_flags ? 'sev-high' : c.open_flags ? 'sev-medium' : ''}`} style={!c.open_flags ? { background: C.lime } : undefined} />
                {c.open_flags ? `${c.open_flags} open flag${c.open_flags === 1 ? '' : 's'}` : 'No open flags'}
              </span>
              <span className="meta" style={{ justifyContent: 'flex-end' }}>FY{c.latest_year}{c.disclosure_score != null ? `, ${c.disclosure_score}/100` : ''}</span>
            </Link>
          </li>
        ))}
      </ul>
      <div className="pc-foot">
        {place.exact && place.count === 1 ? (
          <Link className="btn btn-primary" to={`/companies/${place.companies[0].slug}`}>Open company</Link>
        ) : place.cluster ? (
          <Link className="btn btn-primary" to={`/companies?country=${encodeURIComponent(place.country)}${sector ? `&sector=${encodeURIComponent(sector)}` : ''}`}>See companies in {place.country}</Link>
        ) : place.exact ? (
          <Link className="btn btn-primary" to={`/companies?country=${encodeURIComponent(place.country)}&city=${encodeURIComponent(place.city)}${sector ? `&sector=${encodeURIComponent(sector)}` : ''}`}>
            {place.count > 8 ? `See all ${place.count} in ${place.label}` : `Compare companies in ${place.label}`}
          </Link>
        ) : (
          <Link className="btn btn-primary" to={`/companies?country=${encodeURIComponent(place.country)}`}>
            {place.count > 8 ? `See all ${place.count} in ${place.label}` : `Compare companies in ${place.label}`}
          </Link>
        )}
      </div>
    </section>
  );
}

/* ── At a glance ───────────────────────────────────────────────────── */
/** Rows of the coverage table: for how many of the companies with figures each item is shown for their latest year. */
export function coverageRows(c) {
  if (!c?.companies) return [];
  const row = (label, n) => ({ label, n, pct: Math.round((n / c.companies) * 100) });
  return [row('Scope 1', c.scope1), row('Scope 2', c.scope2), row('Scope 3', c.scope3), row('Energy', c.energy), row('Water', c.water), row('Waste', c.waste), row('Assured data', c.assured)];
}

function Overview({ stats, delay }) {
  const t = stats?.totals;
  const cov = stats?.coverage;
  const facts = t ? [
    ['Companies with figures', fmtCompact(t.companies_with_data), `of ${fmtCompact(t.companies)} tracked`, '/companies'],
    ['Reports read', fmtCompact(t.reports_processed), Number(t.reports_pending) ? `${t.reports_pending} waiting` : 'none waiting', null],
    ['Figures shown', fmtCompact(t.metrics_public ?? t.metrics_grounded), Number(t.metrics_held) ? `${fmtCompact(t.metrics_held)} held until proven` : 'each with its page', null],
    ['Checked by a reviewer', fmtCompact(t.metrics_verified), Number(t.open_flags) ? `${t.open_flags} flags open` : 'no flags open', '/review'],
    ['Median data coverage', cov?.median_disclosure ?? '–', 'out of 100, latest year', '/companies?sort=disclosure'],
  ] : [];
  return (
    <section className="panel reveal" style={{ animationDelay: `${delay}ms` }}>
      <div className="panel-head">
        <div><h2>At a glance</h2><div className="hint">Latest reported year for each company</div></div>
        <Link to="/companies" className="btn btn-sm icon-btn" aria-label="All companies"><ArrowUpRight /></Link>
      </div>
      {!t ? <div className="panel-body"><Skel h={150} /></div> : (
        <>
          <table className="table dense glance">
            <tbody>
              {facts.map(([label, value, note, to]) => (
                <tr key={label}>
                  <th scope="row">{to ? <Link to={to}>{label}</Link> : label}</th>
                  <td className="num strong">{value}</td>
                  <td className="muted">{note}</td>
                </tr>
              ))}
            </tbody>
          </table>
          {cov?.companies > 0 && (
            <table className="table dense glance" aria-label="What GreenOrb can show">
              <thead><tr><th>Shown for the latest year</th><th className="num">Companies</th><th className="num">Share</th><th aria-hidden /></tr></thead>
              <tbody>
                {coverageRows(cov).map((r) => (
                  <tr key={r.label}>
                    <th scope="row">{r.label}</th>
                    <td className="num">{r.n.toLocaleString()}</td>
                    <td className="num">{r.pct}%</td>
                    <td className="bar-cell"><div className="score-bar"><span style={{ width: `${r.pct}%` }} /></div></td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </>
      )}
    </section>
  );
}

/** Largest falls and rises in Scope 1 on the previous year. */
function Movers({ stats, delay }) {
  const rows = stats?.movers || [];
  if (stats && !rows.length) return null;
  return (
    <section className="panel reveal" style={{ animationDelay: `${delay}ms` }}>
      <div className="panel-head">
        <div><h2>Largest changes in Scope 1</h2><div className="hint">On the previous year, both years printed in one row. Jumps of three times or more are left to review.</div></div>
      </div>
      {!stats ? <div className="panel-body"><Skel h={120} /></div> : (
        <table className="table dense glance">
          <tbody>
            {rows.map((m) => (
              <tr key={m.slug}>
                <th scope="row"><Link to={`/companies/${m.slug}`}>{m.name}</Link><div className="sub">{m.sector || 'Sector not set'}</div></th>
                <td className="num muted" title={`FY${m.fiscal_year - 1}: ${fmtCompact(m.prev)} t, FY${m.fiscal_year}: ${fmtCompact(m.now)} t`}>FY{m.fiscal_year}</td>
                <td className={`num ${m.pct < 0 ? 'delta-down' : 'delta-up'}`}>{m.pct > 0 ? '+' : '−'}{Math.abs(m.pct).toFixed(Math.abs(m.pct) < 10 ? 1 : 0)}%</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </section>
  );
}

function ReviewCard({ delay }) {
  const { data } = useApi('/flags?status=all&limit=1', { poll: 60000, cache: true });
  const sev = data?.open_by_severity || {};
  const open = Object.values(sev).reduce((a, n) => a + n, 0);
  const all = data?.total || 0;
  const reviewed = Math.max(0, all - open);
  const on = all ? Math.round((reviewed / all) * 10) : 0;
  const pct = all ? Math.round((reviewed / all) * 100) : 0;
  return (
    <section className="panel reveal" style={{ animationDelay: `${delay}ms` }}>
      <div className="panel-body" style={{ paddingTop: 18 }}>
        <div className="row" style={{ alignItems: 'flex-start' }}>
          <div>
            <div className="small muted">Review queue</div>
            <div style={{ color: 'var(--ink)', fontSize: 18, fontWeight: 600, marginTop: 2 }}>{data ? `${open} open flag${open === 1 ? '' : 's'}` : <Skel w={120} h={20} />}</div>
          </div>
          <span className="spacer" />
          <Link to="/review" className="btn btn-sm">Open queue</Link>
        </div>
        <div className="row small" style={{ marginTop: 10, gap: 6 }}>
          {['high', 'medium', 'low', 'info'].filter((k) => sev[k]).map((k) => (
            <span key={k} className={`tag tag-${k === 'info' ? 'quiet' : k}`}>{sev[k]} {k === 'info' ? 'notes' : k}</span>
          ))}
        </div>
        <div className="row small muted" style={{ marginTop: 14, justifyContent: 'space-between' }}>
          <span>Reviewed {reviewed} of {all}</span><span>{pct}%</span>
        </div>
        <div className="blocks" aria-hidden>{Array.from({ length: 10 }, (_, i) => <i key={i} className={i < on ? 'on' : ''} />)}</div>
      </div>
    </section>
  );
}

function Activity({ stats, delay }) {
  const rows = stats?.recent_reports || [];
  return (
    <section className="panel reveal" style={{ animationDelay: `${delay}ms` }}>
      <div className="panel-head">
        <h2>Recently read</h2>
        <Link to="/ingest" className="btn btn-sm btn-ghost">Add a report</Link>
      </div>
      <div className="panel-body">
        {!stats ? <Skel h={120} /> : rows.length ? (
          <ul className="activity">
            {rows.map((r) => {
              const failed = r.status === 'failed';
              const busy = r.status === 'queued' || r.status === 'processing';
              const n = Number(r.metric_count);
              return (
                <li key={r.id}>
                  <Link to={`/reports/${r.id}`}>
                    <span className={`avatar${failed ? ' bad' : busy ? ' warn' : ''}`} aria-hidden>{initials(r.company_name)}</span>
                    <span style={{ minWidth: 0 }}>
                      <span className="t" style={{ display: 'block' }}>{r.company_name}</span>
                      <span className="d" style={{ display: 'block' }}>
                        {failed ? 'Could not be read' : busy ? 'Being read now' : n ? `${n} figure${n === 1 ? '' : 's'}${r.fiscal_year ? ` for FY${r.fiscal_year}` : ''}` : 'Read, no figure proven yet'}
                      </span>
                    </span>
                    <time dateTime={r.processed_at || r.created_at}>{timeAgo(r.processed_at || r.created_at).replace(' ago', '')}</time>
                  </Link>
                </li>
              );
            })}
          </ul>
        ) : (
          <p className="small muted">No reports read yet.</p>
        )}
      </div>
    </section>
  );
}

/* ── Bottom charts ─────────────────────────────────────────────────── */
function ScopeMix({ points, delay }) {
  const tot = { s1: 0, s2: 0, s3: 0 };
  for (const p of points) { tot.s1 += p.scope1 || 0; tot.s2 += p.scope2 || 0; tot.s3 += p.scope3 || 0; }
  const sum = tot.s1 + tot.s2 + tot.s3;
  const rings = [
    { k: 's1', label: 'Scope 1', color: C.lime, r: 62 },
    { k: 's2', label: 'Scope 2', color: C.green, r: 50 },
    { k: 's3', label: 'Scope 3', color: C.white, r: 38 },
  ];
  return (
    <section className="panel reveal" style={{ animationDelay: `${delay}ms` }}>
      <div className="panel-head"><div><h2>Scope mix</h2><div className="hint">All mapped companies, latest year</div></div></div>
      <div className="panel-body">
        {sum ? (
          <div className="mix">
            <svg width="128" height="128" viewBox="0 0 150 150" role="img" aria-label={`Total ${fmtCompact(sum)} tonnes CO2e`}>
              {rings.map((g) => (
                <g key={g.k} transform="rotate(-90 75 75)">
                  <circle cx="75" cy="75" r={g.r} fill="none" stroke="rgba(255,255,255,.06)" strokeWidth="8" />
                  <circle cx="75" cy="75" r={g.r} fill="none" stroke={g.color} strokeWidth="8" strokeLinecap="round" pathLength="100" strokeDasharray={`${Math.max(1, (tot[g.k] / sum) * 100)} 100`} />
                </g>
              ))}
              <text x="75" y="78" textAnchor="middle" className="mix-center">{short(sum)}</text>
              <text x="75" y="90" textAnchor="middle" className="mix-sub">tCO₂e</text>
            </svg>
            <ul className="mix-legend">
              {rings.map((g) => (
                <li key={g.k}><i style={{ background: g.color }} />{g.label}<b>{Math.round((tot[g.k] / sum) * 100)}%</b></li>
              ))}
            </ul>
          </div>
        ) : <p className="small muted">No emissions figures yet.</p>}
      </div>
    </section>
  );
}

function niceMax(v) {
  if (v <= 0) return 1;
  const p = 10 ** Math.floor(Math.log10(v));
  return [1, 2, 2.5, 5, 10].map((m) => m * p).find((m) => m >= v);
}

function SectorChart({ points, delay }) {
  const [scope, setScope] = useState('s12');
  const [hover, setHover] = useState(null);
  const navigate = useNavigate();
  const rows = useMemo(() => {
    const m = new Map();
    for (const p of points) {
      const k = p.sector || 'Unclassified';
      const v = scope === 's12' ? s12(p) : p.scope3 || 0;
      const g = m.get(k) || { sector: k, v: 0, n: 0 };
      g.v += v;
      g.n += 1;
      m.set(k, g);
    }
    return [...m.values()].filter((g) => g.v > 0).sort((a, b) => b.v - a.v).slice(0, 10);
  }, [points, scope]);
  const max = niceMax(Math.max(0, ...rows.map((r) => r.v)));
  const top = rows[0]?.sector;
  const shown = hover ?? top;
  const narrow = useNarrow();
  const open = (sector) => navigate(sector === 'Unclassified' ? '/companies' : `/companies?sector=${encodeURIComponent(sector)}`);

  return (
    <section className="panel reveal" style={{ animationDelay: `${delay}ms` }}>
      <div className="panel-head">
        <div><h2>Emissions by sector</h2><div className="hint">tCO₂e, latest year per company</div></div>
        <div className="segmented" role="group" aria-label="Scope">
          <button className={scope === 's12' ? 'on' : ''} onClick={() => setScope('s12')}>Scope 1 + 2</button>
          <button className={scope === 's3' ? 'on' : ''} onClick={() => setScope('s3')}>Scope 3</button>
        </div>
      </div>
      <div className="panel-body">
        {rows.length && narrow ? (
          // On a phone, ten columns leave each label a few letters ("Po…"); bars across keep the whole name.
          <ul className="hbars" aria-label="Emissions by sector">
            {rows.map((r) => (
              <li key={r.sector}>
                <button className="hbar" onClick={() => open(r.sector)} aria-label={`${r.sector}: ${fmtCompact(r.v)} tonnes from ${r.n} companies`}>
                  <span className="hbar-label">{r.sector}<span className="muted"> · {r.n} co.</span></span>
                  <span className="hbar-value">{fmtCompact(r.v)} t</span>
                  <span className="hbar-track"><span className="hbar-fill" style={{ width: `${(r.v / max) * 100}%` }} /></span>
                </button>
              </li>
            ))}
          </ul>
        ) : rows.length ? (
          <div className="cols">
            <div className="cols-axis" aria-hidden>{[1, 0.75, 0.5, 0.25, 0].map((f) => <span key={f}>{fmtCompact(max * f)}</span>)}</div>
            <div className="cols-plot" onMouseLeave={() => setHover(null)}>
              {rows.map((r) => (
                <button
                  key={r.sector}
                  className={`col${shown === r.sector ? ' on' : ''}`}
                  onMouseEnter={() => setHover(r.sector)}
                  onFocus={() => setHover(r.sector)}
                  onClick={() => open(r.sector)}
                  aria-label={`${r.sector}: ${fmtCompact(r.v)} tonnes from ${r.n} companies`}
                >
                  <span className="col-track" />
                  <span className="col-bar" style={{ height: `${(r.v / max) * 100}%` }}>
                    {shown === r.sector && <span className="col-tip">{fmtCompact(r.v)} t, {r.n} co.</span>}
                  </span>
                  <span className="col-label" title={r.sector}>{r.sector.split(/[ &,]/)[0]}</span>
                </button>
              ))}
            </div>
          </div>
        ) : <p className="small muted">No {scope === 's12' ? 'Scope 1 or 2' : 'Scope 3'} figures yet.</p>}
      </div>
    </section>
  );
}

/* ── Places as a table ─────────────────────────────────────────────── */
const PLACE_SORTS = {
  place: (p) => p.label, companies: (p) => p.count, measure: (p) => p.measure ?? -1, flags: (p) => p.open, disclosure: (p) => p.score ?? -1, assured: (p) => p.assuredPct ?? -1,
};

/** Places in the order a column asks for; text ascending, numbers descending, ties by name. */
export function sortPlaces(places, key = 'measure') {
  const get = PLACE_SORTS[key] || PLACE_SORTS.measure;
  return [...places].sort((a, b) => (key === 'place' ? String(get(a)).localeCompare(String(get(b))) : get(b) - get(a)) || a.label.localeCompare(b.label));
}

/** The map's places as rows: the same figures the markers carry, sortable, each row selecting its place on the globe. */
function PlaceTable({ places, measure, fy, selectedKey, onSelect }) {
  const [sort, setSort] = useState('measure');
  const m = MEASURES[measure];
  const rows = useMemo(() => sortPlaces(places, sort), [places, sort]);
  const head = (key, label, num) => (
    <th className={num ? 'num' : ''} aria-sort={sort === key ? (key === 'place' ? 'ascending' : 'descending') : 'none'}>
      <button className={sort === key ? 'sorted' : ''} onClick={() => setSort(key)}>{label}</button>
    </th>
  );
  return (
    <section className="panel place-table" aria-label="Places on the map">
      <div className="panel-head">
        <div><h2>Places</h2><div className="hint">{rows.length} places, {fy ? `FY${fy}` : 'latest year per company'}. {m.sum ? 'Emissions are summed' : 'Intensity is the median'} across each place's companies.</div></div>
      </div>
      <div className="table-wrap place-table-scroll">
        <table className="table dense">
          <thead><tr>{head('place', 'Place')}{head('companies', 'Companies', true)}{head('measure', `${m.label} (${m.unit})`, true)}{head('flags', 'Open flags', true)}{head('disclosure', 'Coverage', true)}{head('assured', 'Assured', true)}</tr></thead>
          <tbody>
            {rows.map((p) => (
              <tr key={p.key} className={p.key === selectedKey ? 'selected' : ''}>
                <td>
                  <button type="button" className="row-btn" onClick={() => onSelect(p.key)} aria-pressed={p.key === selectedKey}>{p.label}</button>
                  <div className="sub">{p.city ? [p.state, p.country].filter(Boolean).join(', ') : p.exact ? p.country : 'placed at the country'}</div>
                </td>
                <td className="num">{p.count}</td>
                <td className="num" title={p.withMeasure < p.count ? `${p.withMeasure} of ${p.count} companies have this figure` : undefined}>{p.measure == null ? <span className="faint">–</span> : fmtCompact(p.measure)}</td>
                <td className="num">{p.open ? <span style={{ color: p.material ? 'var(--red)' : undefined }}>{p.open}</span> : <span className="faint">–</span>}</td>
                <td className="num">{p.score ?? <span className="faint">–</span>}</td>
                <td className="num">{p.assuredPct == null ? <span className="faint">–</span> : `${p.assuredPct}%`}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}

/* ── Page ──────────────────────────────────────────────────────────── */
export default function Home() {
  useCrumbs([{ label: 'Overview' }]);
  const stats = useApi('/stats', { poll: 60000, cache: true });
  // The map's state lives in the address (?layer=&measure=&fy=&sector=&place=&view=), so a view can be shared or reopened.
  const [params, setParams] = useSearchParams();
  const globe = useApi(`/globe${/^\d{4}$/.test(params.get('fy') || '') ? `?fy=${params.get('fy')}` : ''}`, { cache: true });
  const layer = LAYERS.some((l) => l.id === params.get('layer')) ? params.get('layer') : DEFAULT_LAYER;
  const sector = params.get('sector') || '';
  const selKey = params.get('place');
  const setParam = useCallback((patch) => setParams((prev) => {
    const next = new URLSearchParams(prev);
    Object.entries(patch).forEach(([k, v]) => (v ? next.set(k, v) : next.delete(k)));
    return next;
  }, { replace: true }), [setParams]);
  const measure = MEASURES[params.get('measure')] ? params.get('measure') : 's12';
  const fy = /^\d{4}$/.test(params.get('fy') || '') ? params.get('fy') : '';
  const showTable = params.get('view') === 'table';
  // On a phone the table opens far below the globe: once it is drawn, take the reader to it.
  const jumpToTable = useRef(false);
  useEffect(() => {
    if (showTable && jumpToTable.current) {
      jumpToTable.current = false;
      document.querySelector('.place-table')?.scrollIntoView({ behavior: 'smooth', block: 'start' });
    }
  }, [showTable]);
  const setLayer = (id) => setParam({ layer: id === DEFAULT_LAYER ? '' : id });
  const setSelKey = (k) => setParam({ place: k });
  const all = globe.data?.points || [];
  const sectors = useMemo(() => sectorCounts(all), [all]);
  // A sector filter narrows the map and every panel fed by it, so the charts describe what the map shows.
  const points = useMemo(() => (sector ? all.filter((p) => (p.sector || 'Unclassified') === sector) : all), [all, sector]);
  // Zoomed out, nearby cities share one marker; zooming in separates them.
  const [cell, setCell] = useState(4);
  const onAltitude = useCallback((alt) => setCell(cellFor(alt)), []);
  const cities = useMemo(() => buildPlaces(points, measure), [points, measure]);
  const places = useMemo(() => clusterPlaces(cities, cell), [cities, cell]);
  const selected = places.find((p) => p.key === selKey) || null;
  const onSelect = useCallback((k) => setParam({ place: k }), [setParam]);
  const empty = stats.data && !Number(stats.data.totals.companies_with_data);

  return (
    <div className="home">
      <h1 className="sr-only">Overview</h1>
      <Suspense fallback={<div className="home-globe placeholder" aria-hidden />}>
        <Earth places={places} layer={layer} selected={selected} onSelect={onSelect} onAltitude={onAltitude} />
      </Suspense>

      <div className="map-legend" aria-label="Map legend">
        {LEGENDS[layer].map(([c, t]) => <span key={t}><span className="status-dot" style={{ background: c }} />{t}</span>)}
      </div>
      <div className="layers" role="group" aria-label="Colour the map by">
        {LAYERS.map((l) => (
          <button key={l.id} className={`layer-btn${layer === l.id ? ' on' : ''}`} onClick={() => setLayer(l.id)} aria-pressed={layer === l.id}>{l.label}</button>
        ))}
        {layer === 'emissions' && (
          <select className="select layer-select" value={measure} onChange={(e) => setParam({ measure: e.target.value === 's12' ? '' : e.target.value })} aria-label="Measure shown by marker size">
            {Object.entries(MEASURES).map(([k, m]) => <option key={k} value={k}>{m.label}</option>)}
          </select>
        )}
        {(globe.data?.years?.length || 0) > 1 && (
          <select className="select layer-select" value={fy} onChange={(e) => setParam({ fy: e.target.value, place: '' })} aria-label="Fiscal year shown">
            <option value="">Latest year per company</option>
            {globe.data.years.map((y) => <option key={y} value={y}>FY{y}</option>)}
          </select>
        )}
        <button
          className={`layer-btn${showTable ? ' on' : ''}`}
          onClick={() => {
            jumpToTable.current = !showTable && isNarrow();
            setParam({ view: showTable ? '' : 'table' });
          }}
          aria-pressed={showTable}
        >Table</button>
        {sectors.length > 1 && (
          <select className="select layer-select" value={sector} onChange={(e) => setParam({ sector: e.target.value, place: '' })} aria-label="Show one sector on the map">
            <option value="">All sectors ({all.length})</option>
            {sectors.map((x) => <option key={x.sector} value={x.sector}>{x.sector} ({x.n})</option>)}
          </select>
        )}
      </div>

      {selected && <PlaceCard place={selected} layer={layer} sector={sector} onClose={() => setSelKey('')} />}

      <aside className="home-side">
        {(globe.stale || stats.stale) && !(globe.error || stats.error) && (
          <p className="small muted stale-note" role="status">Showing the most recent figures we have. Refreshing…</p>
        )}
        {(globe.error || stats.error) && <ErrorNotice error={globe.error || stats.error} onRetry={() => { globe.reload(); stats.reload(); }} />}
        {empty ? (
          <section className="panel reveal">
            <Empty title="No reports read yet" action={<Link className="btn btn-primary" to="/ingest">Add a report</Link>}>
              Add a sustainability or annual report and GreenOrb will place the company here with its figures.
            </Empty>
          </section>
        ) : (
          <>
            <Overview stats={stats.data} delay={120} />
            <Movers stats={stats.data} delay={160} />
            <ReviewCard delay={200} />
            <Activity stats={stats.data} delay={280} />
          </>
        )}
      </aside>

      {!empty && (showTable ? (
        <div className="home-bottom home-table">
          <PlaceTable places={cities} measure={measure} fy={fy} selectedKey={selKey} onSelect={onSelect} />
        </div>
      ) : (
        <div className="home-bottom">
          <ScopeMix points={points} delay={340} />
          <SectorChart points={points} delay={400} />
        </div>
      ))}
    </div>
  );
}
