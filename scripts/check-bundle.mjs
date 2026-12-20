// Bundle-size budget, run after `npm run build` (CI does). Sizes are gzip, in kB.
// A budget is a ceiling with room above today's size, so a new dependency in the wrong chunk fails the build.
import { readdirSync, readFileSync } from 'node:fs';
import { gzipSync } from 'node:zlib';

const BUDGETS = [
  [/^index-/, 30, 'first load: app shell and overview'],
  [/^react-/, 70, 'first load: React and the router'],
  [/^Earth-/, 600, 'the globe (three.js), loaded after the overview paints'],
  [/./, 12, 'a page or shared piece'],
];
const dir = new URL('../dist/assets/', import.meta.url);
let failed = 0;
let first = 0;
for (const f of readdirSync(dir).filter((x) => x.endsWith('.js')).sort()) {
  const kb = gzipSync(readFileSync(new URL(f, dir))).length / 1024;
  const [, limit, what] = BUDGETS.find(([re]) => re.test(f));
  if (/^(index|react)-/.test(f)) first += kb;
  if (kb > limit) { failed += 1; console.error(`OVER  ${f}  ${kb.toFixed(1)} kB gzip > ${limit} kB (${what})`); }
}
console.log(`first-load JavaScript: ${first.toFixed(1)} kB gzip`);
if (failed) { console.error(`${failed} chunk(s) over budget.`); process.exit(1); }
console.log('bundle sizes within budget');
