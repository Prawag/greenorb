import { fmtCompact } from '../format.js';

export const C = { lime: '#c6f36b', amber: '#f2b54d', red: '#f27466', white: '#e9eee6', green: '#5fbf73' };

export function placeStyle(p, layer, maxTotal) {
  if (layer === 'flags') {
    const c = p.material > 0 ? C.red : p.open > 0 ? C.amber : C.lime;
    return { color: c, value: p.open ? `${p.open} flag${p.open === 1 ? '' : 's'}` : 'no flags' };
  }
  if (layer === 'disclosure') {
    const c = p.score == null ? C.white : p.score >= 70 ? C.lime : p.score >= 40 ? C.amber : C.red;
    return { color: c, value: p.score == null ? 'no score' : `${p.score}/100` };
  }
  if (layer === 'assurance') {
    const c = p.assuredPct == null ? C.white : p.assuredPct >= 50 ? C.lime : p.assuredPct > 0 ? C.amber : C.red;
    return { color: c, value: `${p.assured || 0} of ${p.count} assured` };
  }
  const rel = maxTotal ? Math.log10(1 + p.total) / Math.log10(1 + maxTotal) : 0;
  return { color: C.white, value: `${fmtCompact(p.total)} t`, size: 8 + rel * 10 };
}
