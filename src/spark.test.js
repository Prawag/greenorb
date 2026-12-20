import { describe, expect, it } from 'vitest';
import { delta, sparkline } from './spark.js';

describe('sparkline', () => {
  it('scales values into the box, highest at the top', () => {
    const s = sparkline([{ x: 2022, y: 100 }, { x: 2023, y: 200 }, { x: 2024, y: 150 }], 72, 20, 2);
    expect(s.segments).toEqual(['M2,18L36,2L70,10']);
    expect(s.dots).toEqual([{ cx: 70, cy: 10, last: true }]);
    expect([s.min, s.max]).toEqual([100, 200]);
  });
  it('breaks the line at a missing year and marks a lone year with a dot', () => {
    const s = sparkline([{ x: 2020, y: 5 }, { x: 2022, y: 7 }, { x: 2023, y: 9 }, { x: 2024, y: null }]);
    expect(s.segments).toHaveLength(1);
    expect(s.dots.map((d) => d.last)).toEqual([false, true]);
  });
  it('handles flat, single and empty series', () => {
    expect(sparkline([{ x: 2023, y: 4 }, { x: 2024, y: 4 }], 72, 20).segments).toEqual(['M2,10L70,10']);
    expect(sparkline([{ x: 2024, y: 4 }], 72, 20).dots).toEqual([{ cx: 36, cy: 10, last: true }]);
    expect(sparkline([{ x: 2024, y: null }])).toEqual({ segments: [], dots: [], min: null, max: null });
  });
});

describe('delta', () => {
  it('formats changes', () => {
    expect(delta(8.44)).toEqual({ text: '+8.4%', dir: 'up' });
    expect(delta(-12.6)).toEqual({ text: '−13%', dir: 'down' });
    expect(delta(0.2)).toEqual({ text: 'no change', dir: 'flat' });
    expect(delta(6.5, { points: true })).toEqual({ text: '+6.5 pts', dir: 'up' });
    expect(delta(null)).toEqual({ text: '–', dir: null });
  });
});
