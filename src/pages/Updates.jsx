import React, { useMemo, useState } from 'react';
import { CalendarClock, ExternalLink } from 'lucide-react';
import { useCrumbs } from '../components/Frame.jsx';
import { PageHead } from '../components/ui.jsx';
import { DEADLINES, UPDATES, UPDATES_CHECKED } from '../data/updates.js';

const parts = (d) => d.split('-').map(Number);
const asDate = (d) => {
  const [y, m, day] = parts(d);
  return new Date(Date.UTC(y, m - 1, day || 1));
};
const fmtWhen = (d) => {
  const [, , day] = parts(d);
  return asDate(d).toLocaleDateString('en-GB', { ...(day ? { day: 'numeric' } : {}), month: 'short', year: 'numeric', timeZone: 'UTC' });
};
const monthKey = (d) => d.slice(0, 7);
const monthLabel = (k) => asDate(`${k}-01`).toLocaleDateString('en-GB', { month: 'long', year: 'numeric', timeZone: 'UTC' });

const REGION_TONE = {
  India: '#f2b54d',
  'European Union': '#7fb8f0',
  'United States': '#f27466',
  'United Kingdom': '#c79cf0',
  'Asia-Pacific': '#5fd0c0',
  Global: '#c6f36b',
};

function daysUntil(d, today) {
  return Math.round((asDate(d) - today) / 86400000);
}

function Countdown({ date, today }) {
  const n = daysUntil(date, today);
  const [, , day] = parts(date);
  if (n < 0) return <span className="faint">Passed</span>;
  if (!day) return <span>{n < 31 ? 'This month' : `In about ${Math.round(n / 30)} month${Math.round(n / 30) === 1 ? '' : 's'}`}</span>;
  if (n === 0) return <span>Today</span>;
  if (n < 60) return <span>In {n} day{n === 1 ? '' : 's'}</span>;
  return <span>In about {Math.round(n / 30)} months</span>;
}

export default function Updates() {
  useCrumbs([{ label: 'Overview', to: '/' }, { label: 'What’s changing' }], { title: 'What’s changing in sustainability reporting (2026)', description: 'BRSR Core, CSRD and ESRS, ISSB, California SB 253, CBAM, UK SRS and more: the 2026 rules and deadlines that change what companies disclose.' });
  const today = useMemo(() => {
    const t = new Date();
    return new Date(Date.UTC(t.getUTCFullYear(), t.getUTCMonth(), t.getUTCDate()));
  }, []);
  const regions = useMemo(() => ['All', ...new Set(UPDATES.map((u) => u.region))], []);
  const topics = useMemo(() => ['All topics', ...[...new Set(UPDATES.map((u) => u.topic))].sort()], []);
  const [region, setRegion] = useState('All');
  const [topic, setTopic] = useState('All topics');

  const items = useMemo(
    () =>
      UPDATES.filter((u) => (region === 'All' || u.region === region) && (topic === 'All topics' || u.topic === topic)).sort((a, b) =>
        b.date.localeCompare(a.date),
      ),
    [region, topic],
  );
  const months = useMemo(() => {
    const m = new Map();
    for (const u of items) (m.get(monthKey(u.date)) || m.set(monthKey(u.date), []).get(monthKey(u.date))).push(u);
    return [...m.entries()];
  }, [items]);
  const upcoming = DEADLINES.filter((d) => daysUntil(d.date, today) >= -1 && (region === 'All' || d.region === region)).slice(0, 6);
  const regionCount = new Set(UPDATES.map((u) => u.region)).size;

  return (
    <div className="content">
      <PageHead title="What’s changing">
        {UPDATES.length} developments since late 2025 across {regionCount} regions: the rules, standards and markets that change what sustainability
        reports must disclose, and how each shows up in GreenOrb.
      </PageHead>

      {upcoming.length > 0 && (
        <section className="upcoming" aria-label="Coming up">
          <h2 className="upcoming-title"><CalendarClock aria-hidden /> Coming up</h2>
          <div className="upcoming-row">
            {upcoming.map((d) => (
              <a key={`${d.date}-${d.ref}-${d.what}`} className="deadline" href={`#${d.ref}`}>
                <span className="deadline-date">
                  <b>{parts(d.date)[2] || asDate(d.date).toLocaleDateString('en-GB', { month: 'short', timeZone: 'UTC' })}</b>
                  <span>{asDate(d.date).toLocaleDateString('en-GB', parts(d.date)[2] ? { month: 'short', year: 'numeric', timeZone: 'UTC' } : { year: 'numeric', timeZone: 'UTC' })}</span>
                </span>
                <span className="deadline-body">
                  <span className="deadline-what">{d.what}</span>
                  <span className="deadline-meta">
                    <span className="region-dot" style={{ background: REGION_TONE[d.region] }} />
                    {d.region} · <Countdown date={d.date} today={today} />
                  </span>
                </span>
              </a>
            ))}
          </div>
        </section>
      )}

      <div className="updates-filters">
        <div className="segmented scroll-x" role="group" aria-label="Region">
          {regions.map((r) => (
            <button key={r} type="button" className={region === r ? 'on' : ''} aria-pressed={region === r} onClick={() => setRegion(r)}>
              {r !== 'All' && <span className="region-dot" style={{ background: REGION_TONE[r] }} />}
              {r}
            </button>
          ))}
        </div>
        <select className="select" value={topic} onChange={(e) => setTopic(e.target.value)} aria-label="Topic">
          {topics.map((t) => <option key={t}>{t}</option>)}
        </select>
        <span className="small muted">{items.length} shown</span>
      </div>

      <div className="timeline">
        {months.map(([k, list]) => (
          <section key={k} className="timeline-month" aria-label={monthLabel(k)}>
            <h2 className="timeline-label">{monthLabel(k)}</h2>
            {list.map((u) => (
              <article key={u.id} id={u.id} className="panel update" style={{ '--tone': REGION_TONE[u.region] || 'var(--lime)' }}>
                <div className="update-top">
                  <time dateTime={u.date}>{fmtWhen(u.date)}</time>
                  <span className="tag"><span className="region-dot" style={{ background: REGION_TONE[u.region] }} />{u.region}</span>
                  <span className="tag tag-quiet">{u.topic}</span>
                </div>
                <h3 className="update-title">{u.title}</h3>
                <p className="update-summary">{u.summary}</p>
                <p className="update-green"><b>In GreenOrb:</b> {u.inGreenOrb}</p>
                <div className="update-sources">
                  {u.sources.map((s) => (
                    <a key={s.url} href={s.url} target="_blank" rel="noopener noreferrer">
                      {s.label} <ExternalLink aria-hidden />
                    </a>
                  ))}
                </div>
              </article>
            ))}
          </section>
        ))}
      </div>
      <p className="small faint" style={{ marginTop: 18 }}>
        Last reviewed {fmtWhen(UPDATES_CHECKED)}. Summaries are GreenOrb’s; follow the sources for the full text.
      </p>
    </div>
  );
}
