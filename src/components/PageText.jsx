import React from 'react';

// A PDF's text layer is a flat list of lines. This turns it back into something readable: headings,
// numbered questions, paragraphs (wrapped lines joined) and table rows (a label, then figures in
// columns). Character offsets are kept for every piece, so highlights still land on the right text.

const NUM = /[-–(]?[₹$€£]?\d[\d,]*(?:\.\d+)?%?\)?/g;
const NUM_TOKEN = /^[-–(]?[₹$€£]?\d[\d,]*(?:\.\d+)?%?\)?$/;
const YEARISH = /^(?:19|20)\d{2}(?:-\d{2,4})?$/;

function lettersUpperShare(s) {
  const letters = s.replace(/[^A-Za-z]/g, '');
  if (letters.length < 3) return 0;
  return letters.replace(/[^A-Z]/g, '').length / letters.length;
}

function numericTokens(s) {
  return s.split(/\s+/).filter((t) => NUM_TOKEN.test(t) && !YEARISH.test(t) && /\d/.test(t));
}

function classify(line) {
  const t = line.trim();
  const nums = numericTokens(t);
  if (/^(section|principle)\b/i.test(t) && t.length <= 90) return 'heading';
  if (t.length <= 80 && lettersUpperShare(t) > 0.75 && nums.length <= 1) return 'heading';
  if (nums.length >= 2 || (nums.length === 1 && t.length <= 48 && /[A-Za-z]/.test(t))) return 'row';
  if (/^(?:\d{1,2}|[a-h]|[ivx]{1,4})[.)]\s+\S/i.test(t) && t.length > 18) return 'question';
  return 'text';
}

/** Lines with their offsets, grouped into blocks. */
export function structurePage(text) {
  const lines = [];
  let at = 0;
  for (const raw of text.split('\n')) {
    const lead = raw.length - raw.trimStart().length;
    const t = raw.trim();
    if (t) lines.push({ start: at + lead, end: at + lead + t.length, text: t, kind: classify(t) });
    else lines.push(null);
    at += raw.length + 1;
  }
  // A lone short figure line between table rows is a table row too.
  lines.forEach((l, i) => {
    if (l && l.kind === 'text' && numericTokens(l.text).length === 1 && (lines[i - 1]?.kind === 'row' || lines[i + 1]?.kind === 'row')) l.kind = 'row';
  });
  const blocks = [];
  for (const l of lines) {
    if (!l) {
      blocks.push(null);
      continue;
    }
    const prev = blocks[blocks.length - 1];
    const type = l.kind === 'row' ? 'table' : l.kind === 'text' ? 'para' : l.kind;
    // Wrapped text continues a paragraph or a question until a sentence ends.
    if (prev && type === 'para' && (prev.type === 'para' || (prev.type === 'question' && !/[?:]$/.test(prev.lines[prev.lines.length - 1].text)))) {
      prev.lines.push(l);
    } else if (prev && type === 'table' && prev.type === 'table') {
      prev.lines.push(l);
    } else {
      blocks.push({ type, lines: [l] });
    }
  }
  return blocks.filter(Boolean);
}

/** Split a table line into a label and its figures, keeping offsets. */
function cells(line) {
  const out = [];
  NUM.lastIndex = 0;
  let m;
  let firstNum = -1;
  while ((m = NUM.exec(line.text))) {
    const tok = m[0];
    const before = line.text[m.index - 1];
    const after = line.text[m.index + tok.length];
    if ((before && !/\s/.test(before)) || (after && !/\s/.test(after)) || YEARISH.test(tok)) continue;
    if (firstNum < 0) firstNum = m.index;
    out.push({ start: line.start + m.index, end: line.start + m.index + tok.length, num: true });
  }
  if (firstNum <= 0) return [{ start: line.start, end: line.end, num: false }];
  const label = { start: line.start, end: line.start + line.text.slice(0, firstNum).trimEnd().length, num: false };
  // Words between figures (units, or a second column's label) stay attached to the next figure.
  const merged = [label];
  let cursor = label.end;
  for (const c of out) {
    merged.push({ start: cursor === label.end ? c.start : cursor, end: c.end, num: true });
    cursor = c.end;
  }
  if (cursor < line.end) merged[merged.length - 1].end = line.end;
  return merged;
}

function Segment({ text, start, end, ranges }) {
  const parts = [];
  let pos = start;
  ranges.forEach(([a, b], i) => {
    if (b <= pos || a >= end) return;
    const s = Math.max(a, pos);
    const e = Math.min(b, end);
    if (s > pos) parts.push(text.slice(pos, s));
    parts.push(<mark key={`${i}-${s}`} className={i === 0 ? 'first' : ''}>{text.slice(s, e)}</mark>);
    pos = e;
  });
  if (pos < end) parts.push(text.slice(pos, end));
  return <>{parts}</>;
}

export function StructuredPage({ text, ranges = [] }) {
  const blocks = structurePage(text);
  return (
    <div className="doc">
      {blocks.map((b, i) => {
        if (b.type === 'heading') {
          return <h3 key={i} className="doc-h"><Segment text={text} start={b.lines[0].start} end={b.lines[b.lines.length - 1].end} ranges={ranges} /></h3>;
        }
        if (b.type === 'table') {
          const rows = b.lines.map(cells);
          const width = Math.max(...rows.map((r) => r.length));
          return (
            <div key={i} className="doc-table-wrap">
              <table className="doc-table">
                <tbody>
                  {rows.map((r, j) => (
                    <tr key={j}>
                      {r.map((c, k) => (
                        <td key={k} className={c.num ? 'n' : ''} colSpan={k === r.length - 1 && r.length < width ? width - r.length + 1 : undefined}>
                          <Segment text={text} start={c.start} end={c.end} ranges={ranges} />
                        </td>
                      ))}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          );
        }
        const Tag = b.type === 'question' ? 'p' : 'p';
        return (
          <Tag key={i} className={b.type === 'question' ? 'doc-q' : 'doc-p'}>
            {b.lines.map((l, j) => (
              <React.Fragment key={j}>
                {j > 0 && (b.lines[j - 1].text.endsWith('-') ? '' : ' ')}
                <Segment text={text} start={l.start} end={l.end} ranges={ranges} />
              </React.Fragment>
            ))}
          </Tag>
        );
      })}
    </div>
  );
}
