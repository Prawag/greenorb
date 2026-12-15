import React, { useState } from 'react';
import { Check, Copy } from 'lucide-react';
import { Panel } from './ui.jsx';
import { fmtDate } from '../format.js';

const CDN = /(?:akamai|akamaized|cloudfront|azureedge|fastly|cdn|blob\.core\.windows\.net|amazonaws|googleusercontent|storage\.googleapis)/i;

function registrable(host = '') {
  const parts = host.toLowerCase().replace(/^www\./, '').split('.');
  const two = ['co', 'com', 'net', 'org', 'gov', 'ac', 'edu', 'nic'];
  return parts.length > 2 && two.includes(parts[parts.length - 2]) ? parts.slice(-3).join('.') : parts.slice(-2).join('.');
}

/** Who published the file, as far as the web address can tell. */
export function hostKind(host, company) {
  if (!host) return null;
  if (CDN.test(host)) return { tone: 'tag-medium', label: 'Content delivery network', detail: 'A file-hosting service; check the company’s site links to it.' };
  let site = null;
  try {
    site = company?.website ? registrable(new URL(company.website).hostname) : null;
  } catch {
    site = null;
  }
  const domain = registrable(host);
  const words = (company?.name || '').toLowerCase().replace(/\b(ltd|limited|inc|plc|corp|corporation|company|co|group|holdings?|the|of|and|india)\b/g, ' ').match(/[a-z0-9]{3,}/g) || [];
  const squashed = domain.split('.')[0];
  if ((site && site === domain) || (words.length && words.every((w) => squashed.includes(w))) || (words[0] && squashed.startsWith(words[0]))) {
    return { tone: 'tag-ok', label: 'Company website', detail: `Published on ${domain}.` };
  }
  return { tone: 'tag-quiet', label: 'Other website', detail: `Published on ${domain}, which isn’t obviously the company’s own site.` };
}

function CopyHash({ value }) {
  const [done, setDone] = useState(false);
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(value);
      setDone(true);
      setTimeout(() => setDone(false), 1500);
    } catch {
      /* clipboard blocked: the value is visible to select by hand */
    }
  };
  return (
    <span className="hash">
      <code title={value}>{value.slice(0, 16)}…{value.slice(-8)}</code>
      <button type="button" className="btn btn-sm btn-ghost icon-btn" onClick={copy} aria-label="Copy SHA-256 fingerprint">{done ? <Check /> : <Copy />}</button>
    </span>
  );
}

const when = (iso) => (iso ? fmtDate(iso) : null);

/** Where this PDF came from: source, server dates, the file's own metadata and its fingerprint. */
export function ProvenancePanel({ report }) {
  const p = report.provenance;
  if (!p) {
    return (
      <Panel title="Where this PDF came from">
        <p className="small muted">
          Not recorded yet. It is filled in the next time the background loader runs.
          {report.source_url && <> Linked from <a href={report.source_url} target="_blank" rel="noopener noreferrer" className="break">{report.source_url}</a>.</>}
        </p>
      </Panel>
    );
  }
  const s = p.source || {};
  const pdf = p.pdf || {};
  const host = s.final_host || s.host;
  const kind = s.kind === 'url' ? hostKind(host, report.company) : null;
  const rows = [];
  if (s.kind === 'url') {
    rows.push(['Source', <><a href={s.url} target="_blank" rel="noopener noreferrer" className="break">{s.url}</a>{kind && <span className={`tag ${kind.tone}`} style={{ marginLeft: 8 }} title={kind.detail}>{kind.label}</span>}</>]);
    if (s.final_url) rows.push(['Redirected to', <a href={s.final_url} target="_blank" rel="noopener noreferrer" className="break">{s.final_url}</a>]);
    if (s.http?.last_modified) rows.push(['Last changed on the server', when(s.http.last_modified)]);
    if (s.fetched_at) rows.push(['Downloaded by GreenOrb', when(s.fetched_at)]);
  } else if (s.kind === 'upload') {
    rows.push(['Source', <>Uploaded by a reviewer{s.file_name ? <> as <b>{s.file_name}</b></> : null}</>]);
    if (s.uploaded_at) rows.push(['Uploaded', when(s.uploaded_at)]);
  } else if (s.kind === 'local') {
    rows.push(['Source', <>GreenOrb’s report archive{s.folder ? <> ({s.folder})</> : null}: <b>{s.file_name}</b></>]);
    rows.push(['Original web address', <span className="faint">Not recorded when this file was collected</span>]);
  }
  if (pdf.title) rows.push(['Title in the file', pdf.title]);
  if (pdf.created) rows.push(['File created', when(pdf.created)]);
  if (pdf.modified && pdf.modified !== pdf.created) rows.push(['File last edited', when(pdf.modified)]);
  if (pdf.creator || pdf.producer) rows.push(['Made with', [pdf.creator, pdf.producer].filter(Boolean).filter((v, i, a) => a.indexOf(v) === i).join(' → ')]);
  if (pdf.author) rows.push(['Author field', pdf.author]);
  if (pdf.pages) rows.push(['Pages', pdf.pages]);
  if (p.file?.size) rows.push(['Size', `${(p.file.size / 1048576).toFixed(p.file.size < 10485760 ? 1 : 0)} MB`]);
  if (pdf.encrypted) rows.push(['Protection', 'The file is encrypted (copying or printing may be restricted)']);
  if (p.file?.sha256) rows.push(['SHA-256 fingerprint', <CopyHash value={p.file.sha256} />]);

  return (
    <Panel title="Where this PDF came from" hint="Read from the file itself and from the server that delivered it." flush>
      <table className="table kv">
        <tbody>{rows.map(([k, v]) => <tr key={k}><td className="muted nowrap">{k}</td><td>{v}</td></tr>)}</tbody>
      </table>
      <div className="panel-foot small faint">The fingerprint identifies this exact file: anyone with a copy can check it’s the same document.</div>
    </Panel>
  );
}
