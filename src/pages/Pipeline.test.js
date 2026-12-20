import { describe, expect, it } from 'vitest';
import { EMPTY, FAILURES, STAGES, shares, workerState } from './Pipeline.jsx';

describe('pipeline summary', () => {
  it('turns counts into shares', () => {
    expect(shares([{ reason: 'no_keywords', n: 3 }, { reason: 'llm_missed', n: 1 }], 'reason')).toEqual([{ key: 'no_keywords', n: 3, pct: 75 }, { key: 'llm_missed', n: 1, pct: 25 }]);
    expect(shares([], 'code')).toEqual([]);
  });
  it('has plain words for every stored reason', () => {
    for (const k of ['fetch_http', 'fetch_transient', 'fetch_blocked', 'too_large', 'not_pdf', 'encrypted', 'unreadable_pdf', 'no_text', 'missing_file', 'no_source', 'crash', 'error']) expect(FAILURES[k]).toBeTruthy();
    for (const k of ['no_keywords', 'keywords_no_tables', 'llm_missed', 'values_rejected', 'scanned_no_ocr', 'truncated']) expect(EMPTY[k]).toBeTruthy();
  });
  it('describes worker states and names every stage', () => {
    expect(workerState({ alive: true, state: 'working' })).toBe('Reading a report');
    expect(workerState({ alive: true, state: 'idle' })).toBe('Waiting for work');
    expect(workerState({ alive: false, state: 'working' })).toBe('Not responding');
    expect(workerState({ alive: false, state: 'stopped' })).toBe('Stopped');
    for (const k of ['fetch', 'parse', 'tables', 'llm', 'checks', 'index', 'snapshots']) expect(STAGES[k]).toBeTruthy();
  });
});
