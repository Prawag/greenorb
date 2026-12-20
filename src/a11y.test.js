// Contrast of the text colours, computed from the tokens in global.css (WCAG 2.1, relative luminance).
import { readFileSync } from 'node:fs';
import { describe, expect, it } from 'vitest';

const css = readFileSync(new URL('./styles/global.css', import.meta.url), 'utf8');
const token = (name) => css.match(new RegExp(`--${name}:\\s*(#[0-9a-fA-F]{6})`))[1];
const rgb = (h) => [1, 3, 5].map((i) => parseInt(h.slice(i, i + 2), 16));
const lum = (c) => { const f = (v) => { const x = v / 255; return x <= 0.03928 ? x / 12.92 : ((x + 0.055) / 1.055) ** 2.4; }; return 0.2126 * f(c[0]) + 0.7152 * f(c[1]) + 0.0722 * f(c[2]); };
export const contrast = (a, b) => { const [x, y] = [lum(a), lum(b)].sort((p, q) => q - p); return (x + 0.05) / (y + 0.05); };
const over = (fg, alpha, bg) => fg.map((v, i) => Math.round(v * alpha + bg[i] * (1 - alpha)));

const ground = rgb(token('bg'));
const panel = over([17, 25, 19], 0.68, ground);       // --glass over the page ground
const card = over([255, 255, 255], 0.045, panel);     // --card inside a panel

describe('colour contrast', () => {
  it('computes the reference ratios', () => {
    expect(contrast([255, 255, 255], [0, 0, 0])).toBeCloseTo(21, 5);
    expect(contrast([119, 119, 119], [255, 255, 255])).toBeCloseTo(4.48, 2);
  });
  it('keeps every text colour at 4.5:1 or more on the ground, panels and cards', () => {
    for (const name of ['ink', 'text', 'muted', 'faint', 'lime', 'good', 'amber', 'red', 'blue']) {
      for (const [where, bg] of [['ground', ground], ['panel', panel], ['card', card]]) {
        expect(contrast(rgb(token(name)), bg), `--${name} on ${where}`).toBeGreaterThanOrEqual(4.5);
      }
    }
  });
  it('keeps text on the lime accent readable', () => {
    expect(contrast(rgb(token('lime-ink')), rgb(token('lime')))).toBeGreaterThanOrEqual(7);
  });
  it('declares the panel surface the test assumes', () => {
    expect(css).toMatch(/--glass:\s*rgba\(17,\s*25,\s*19,\s*0?\.68\)/);
    expect(css).toMatch(/--card:\s*rgba\(255,\s*255,\s*255,\s*0?\.045\)/);
  });
});
