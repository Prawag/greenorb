import { fmtCompact } from '../format.js';

export const C = { lime: '#c6f36b', amber: '#f2b54d', red: '#f27466', white: '#e9eee6', green: '#5fbf73' };

export function placeStyle(p, layer, maxTotal) {
  if (layer === 'flags') {
    const c = p.material > 0 ? C.red : p.open > 0 ? C.amber : C.lime;
    return { color: c, value: p.open ? `${p.open} flag${p.open === 1 ? '' : 's'}` : 'no flags' };
  }
  if (layer === 'disclosure') {
    const c = p.score == null ? C.white : p.score >= 70 ? C.lime : p.score >= 40 ? C.amber : C.white;      // little proven yet: our gap, no fault of theirs
    return { color: c, value: p.score == null ? 'no score' : `${p.score}/100` };
  }
  if (layer === 'assurance') {
    const c = p.assuredPct == null ? C.white : p.assuredPct >= 50 ? C.lime : p.assuredPct > 0 ? C.amber : C.white;
    return { color: c, value: `${p.assured || 0} of ${p.count} assured` };
  }
  // Marker size follows the chosen measure (Scope 1 + 2 by default); a place with no such figure stays small and says so.
  const v = p.measure === undefined ? p.total : p.measure;
  if (v == null) return { color: C.white, value: 'no figure', size: 6 };
  const rel = maxTotal ? Math.log10(1 + v) / Math.log10(1 + maxTotal) : 0;
  return { color: C.white, value: `${fmtCompact(v)} ${p.measureUnit || 't'}`, size: 8 + rel * 10 };
}

// On a phone only this many places carry a label; the rest are dots until tapped, so the labels of a
// crowded region (Europe, the Gulf) no longer pile on top of each other.
export const PHONE_LABELS = 6;

/** The places that carry a label on a phone: the largest first, skipping any within 12° of one already
 *  labelled (London and Zurich, Delhi and Mumbai at that zoom), up to PHONE_LABELS. */
export function phoneLabels(places, sizeOf) {
  const out = [];
  for (const p of [...places].sort((a, b) => sizeOf(b) - sizeOf(a))) {
    if (out.length >= PHONE_LABELS) break;
    if (out.some((q) => Math.hypot(q.lat - p.lat, (q.lng - p.lng) * Math.cos((p.lat * Math.PI) / 180)) < 12)) continue;
    out.push(p);
  }
  return new Set(out.map((p) => p.key));
}

