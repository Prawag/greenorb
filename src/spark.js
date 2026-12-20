// Geometry for inline trend lines. Pure, so it can be tested without a browser.

/**
 * Points of a sparkline. `series` is [{ x, y }] (y may be null for a missing year); x is the fiscal year,
 * so a gap in years shows as a gap in the line rather than being drawn as continuous.
 * @returns { segments: string[] (SVG path data, one per unbroken run), dots: [{ cx, cy, last }], min, max }
 */
export function sparkline(series, width = 72, height = 20, pad = 2) {
  const pts = series.filter((p) => p.y != null && Number.isFinite(p.y));
  if (!pts.length) return { segments: [], dots: [], min: null, max: null };
  const xs = series.map((p) => p.x);
  const [x0, x1] = [Math.min(...xs), Math.max(...xs)];
  const [min, max] = [Math.min(...pts.map((p) => p.y)), Math.max(...pts.map((p) => p.y))];
  const sx = (x) => (x1 === x0 ? width / 2 : pad + ((x - x0) / (x1 - x0)) * (width - 2 * pad));
  const sy = (y) => (max === min ? height / 2 : height - pad - ((y - min) / (max - min)) * (height - 2 * pad));
  const r = (v) => Math.round(v * 10) / 10;
  const segments = [];
  let run = [];
  let prevX = null;
  for (const p of pts) {
    if (prevX != null && p.x - prevX > 1 && run.length) { segments.push(run); run = []; }
    run.push(`${r(sx(p.x))},${r(sy(p.y))}`);
    prevX = p.x;
  }
  if (run.length) segments.push(run);
  const last = pts[pts.length - 1];
  return {
    segments: segments.filter((s) => s.length > 1).map((s) => `M${s.join('L')}`),
    dots: pts.filter((p, i) => p === last || segments.some((s) => s.length === 1 && s[0] === `${r(sx(p.x))},${r(sy(p.y))}`) || i === -1).map((p) => ({ cx: r(sx(p.x)), cy: r(sy(p.y)), last: p === last })),
    min, max,
  };
}

/** "+8.4%", "−12%", "no change"; percentage points for shares. Returns { text, dir } with dir up | down | flat | null. */
export function delta(pct, { points = false } = {}) {
  if (pct == null || !Number.isFinite(pct)) return { text: '–', dir: null };
  if (Math.abs(pct) < 0.5) return { text: 'no change', dir: 'flat' };
  const n = Math.abs(pct);
  return { text: `${pct > 0 ? '+' : '−'}${n.toFixed(n < 10 ? 1 : 0)}${points ? ' pts' : '%'}`, dir: pct > 0 ? 'up' : 'down' };
}
