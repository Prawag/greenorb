// The metric catalogue, read from metrics.catalog.json (identical to the worker's copy; a test compares
// them, and compares both with the esg.metric_defs table that migration 008 fills).
import { readFileSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const file = path.join(path.dirname(fileURLToPath(import.meta.url)), 'metrics.catalog.json');
export const CATALOG = JSON.parse(readFileSync(file, 'utf8')).metrics;

/** key -> { label, unit, group, kind }. `group` is the family (ghg, energy, water, waste, pct, intensity). */
export const METRICS = Object.fromEntries(CATALOG.map((m) => [m.key, { label: m.label, unit: m.unit, group: m.family, kind: m.kind, ...(m.of ? { of: m.of } : {}) }]));

export const METRIC_KEYS = Object.keys(METRICS);
export const METRIC_LABELS = Object.fromEntries(Object.entries(METRICS).map(([k, v]) => [k, v.label]));
