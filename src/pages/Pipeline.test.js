import { describe, expect, it } from 'vitest';
import { EMPTY, FAILURES, STAGES, accuracyLine, shares, workerState } from './Pipeline.jsx';
import { FLAG_LABELS, READER_CODES, SIGNAL_CODES } from '../format.js';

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
  it('puts the accuracy checks in words', () => {
    expect(accuracyLine({ held_figures: { figures: 1204, companies: 144 }, signals_awaiting_recheck: 2300 })).toEqual({ held: '1,204 in 144 companies', waiting: '2,300' });
    expect(accuracyLine({ held_figures: { figures: 1, companies: 1 } })).toEqual({ held: '1 in 1 company', waiting: 'None' });
    expect(accuracyLine({})).toEqual({ held: 'None', waiting: 'None' });
  });
  it('names every flag type, and keeps signals apart from reader notes', () => {
    for (const k of [...SIGNAL_CODES, ...READER_CODES, 'SCOPE3_NOT_REPORTED', 'NO_ASSURANCE']) expect(FLAG_LABELS[k]).toBeTruthy();
    expect(SIGNAL_CODES.filter((k) => READER_CODES.includes(k))).toEqual([]);
    // The reading problems that used to be shown against companies are not signals.
    for (const k of ['NO_GHG_DATA', 'ASSURANCE_NOT_FOUND', 'EXTRACTION_CONFLICT', 'UNIT_AMBIGUOUS', 'UNIT_SCALE_SUSPECT']) expect(SIGNAL_CODES).not.toContain(k);
  });
});
