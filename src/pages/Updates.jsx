import React, { useMemo, useState } from 'react';
import { ExternalLink } from 'lucide-react';
import { useCrumbs } from '../components/Frame.jsx';
import { PageHead } from '../components/ui.jsx';
import { UPDATES, UPDATES_CHECKED } from '../data/updates.js';

const fmtWhen = (d) => {
  const [y, m, day] = d.split('-').map(Number);
  const opts = day ? { day: 'numeric', month: 'short', year: 'numeric' } : { month: 'short', year: 'numeric' };
  return new Date(Date.UTC(y, m - 1, day || 1)).toLocaleDateString('en-GB', { ...opts, timeZone: 'UTC' });
};

export default function Updates() {
  useCrumbs([{ label: 'Overview', to: '/' }, { label: 'What’s changing' }]);
  const regions = useMemo(() => ['All', ...new Set(UPDATES.map((u) => u.region))], []);
  const [region, setRegion] = useState('All');
  const items = useMemo(
    () => UPDATES.filter((u) => region === 'All' || u.region === region).sort((a, b) => b.date.localeCompare(a.date)),
    [region],
  );

  return (
    <div className="content">
      <PageHead title="What’s changing">
        Rules and standards that change what sustainability reports must disclose, and how each one shows up in GreenOrb.
      </PageHead>
      <div className="toolbar" style={{ padding: 0, marginBottom: 16 }}>
        <div className="segmented" role="group" aria-label="Region">
          {regions.map((r) => (
            <button key={r} type="button" className={region === r ? 'on' : ''} aria-pressed={region === r} onClick={() => setRegion(r)}>
              {r}
            </button>
          ))}
        </div>
      </div>
      <div className="updates">
        {items.map((u) => (
          <article key={u.id} className="panel update">
            <div className="update-top">
              <time dateTime={u.date}>{fmtWhen(u.date)}</time>
              <span className="tag">{u.region}</span>
              <span className="tag tag-quiet">{u.topic}</span>
            </div>
            <h2 className="update-title">{u.title}</h2>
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
      </div>
      <p className="small faint" style={{ marginTop: 18 }}>
        Last reviewed {fmtWhen(UPDATES_CHECKED)}. Summaries are GreenOrb’s; follow the sources for the full text.
      </p>
    </div>
  );
}
