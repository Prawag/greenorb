import { describe, expect, it } from 'vitest';
import { statusText } from './Frame.jsx';

describe('reader status', () => {
  it('does not call local-folder jobs a stalled reader', () => {
    expect(statusText({ stalled: false, running: 0, queued: 49, queued_local: 49 })).toBe('49 local reports waiting');
    expect(statusText({ stalled: false, running: 0, queued: 52, queued_local: 49 })).toBe('3 reports queued');
    expect(statusText({ stalled: true, running: 0, queued: 3, queued_local: 0 })).toBe('Reader not responding');
    expect(statusText({ stalled: false, running: 1, queued: 0 })).toBe('Reading a report');
    expect(statusText({ stalled: false, running: 0, queued: 0, queued_local: 0 })).toBe('All systems normal');
  });
});
