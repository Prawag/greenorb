export const METRIC_LABELS = {
  ghg_scope1: 'Scope 1',
  ghg_scope2_location: 'Scope 2 (location)',
  ghg_scope2_market: 'Scope 2 (market)',
  ghg_scope2: 'Scope 2',
  ghg_scope3: 'Scope 3',
  ghg_scope12_total: 'Scope 1+2 total',
  energy_total: 'Energy use',
  energy_renewable_pct: 'Renewable energy',
  electricity_renewable_pct: 'Renewable electricity',
  water_withdrawal: 'Water withdrawal',
  water_consumption: 'Water consumption',
  waste_generated: 'Waste generated',
};

export const FLAG_LABELS = {
  // Signals about the company itself: the only ones shown as flags.
  YOY_SWING: 'Jump over the last year',
  SCOPE_SUM_MISMATCH: 'Total does not add up',
  RESTATEMENT: 'Restated',
  MARKET_SCOPE2_ZERO: 'Market Scope 2 = 0',
  SCOPE1_NIL: 'Scope 1 printed as nil',
  NET_ZERO_NO_INTERIM: 'Net zero, no interim target',
  NEUTRALITY_VIA_OFFSETS: 'Neutrality through offsets',
  // What the report says about itself.
  NO_ASSURANCE: 'Not assured',
  // Notes on our own reading, for reviewers.
  NO_GHG_DATA: 'No figures read',
  ASSURANCE_NOT_FOUND: 'No assurance statement read',
  SCOPE1_NOT_FOUND: 'Scope 1 not read',
  SCOPE3_NOT_REPORTED: 'Scope 3 not read',
  SCOPE1_MISSING: 'Scope 1 not read',
  READING_CHECK: 'Readings to check',
  CLAIM_UNCONFIRMED: 'Claim not confirmed',
  CLAIM_REPEATED: 'Claim repeated in a later report',
  RESTATED_LATER: 'Restated in a later report',
  FIGURES_IN_CHART: 'Figures in charts',
  UNIT_AMBIGUOUS: 'Ambiguous unit',
  UNIT_SCALE_SUSPECT: 'Unit or scale to check',
  EXTRACTION_CONFLICT: 'Readings disagree',
  LEGACY_UNVERIFIED: 'Legacy data',
};

/** The flag types that say something about a company; everything else is a coverage fact or a reader note. */
export const SIGNAL_CODES = ['YOY_SWING', 'RESTATEMENT', 'MARKET_SCOPE2_ZERO', 'SCOPE1_NIL', 'NET_ZERO_NO_INTERIM', 'NEUTRALITY_VIA_OFFSETS'];
export const READER_CODES = ['NO_GHG_DATA', 'ASSURANCE_NOT_FOUND', 'SCOPE1_NOT_FOUND', 'SCOPE3_NOT_REPORTED', 'READING_CHECK', 'CLAIM_UNCONFIRMED', 'CLAIM_REPEATED', 'RESTATED_LATER', 'FIGURES_IN_CHART', 'UNIT_AMBIGUOUS', 'UNIT_SCALE_SUSPECT', 'EXTRACTION_CONFLICT'];

const compact = new Intl.NumberFormat('en-US', { notation: 'compact', maximumFractionDigits: 2 });
const full = new Intl.NumberFormat('en-US', { maximumFractionDigits: 2 });

/** "1.23M" style for tables/tiles; null-safe (renders an en dash). */
export function fmtCompact(v) {
  if (v === null || v === undefined || Number.isNaN(Number(v))) return '–';
  const n = Number(v);
  // Small ratios (reported intensities such as 0.04 t per ₹ crore) keep three significant figures.
  if (n !== 0 && Math.abs(n) < 1) return new Intl.NumberFormat('en-US', { maximumSignificantDigits: 3 }).format(n);
  return Math.abs(n) < 10000 ? full.format(n) : compact.format(n);
}
export function fmtFull(v) {
  if (v === null || v === undefined || Number.isNaN(Number(v))) return '–';
  return full.format(Number(v));
}
export function fmtUnit(unit) {
  if (!unit) return '';
  // "tCO2e/INR crore" -> "tCO₂e / ₹ crore"
  return unit.split('/').map((u) => ({ tCO2e: 'tCO₂e', m3: 'm³', 'INR crore': '₹ crore', people: '' }[u] ?? u)).join(' / ');
}
export function fmtDate(iso) {
  if (!iso) return '–';
  return new Date(iso).toLocaleDateString(undefined, { year: 'numeric', month: 'short', day: 'numeric' });
}
export function timeAgo(iso) {
  if (!iso) return 'never';
  const s = Math.round((Date.now() - new Date(iso).getTime()) / 1000);
  if (s < 60) return `${s}s ago`;
  if (s < 3600) return `${Math.floor(s / 60)} min ago`;
  if (s < 86400) return `${Math.floor(s / 3600)} h ago`;
  return `${Math.floor(s / 86400)} d ago`;
}
export const METHOD_LABELS = {
  table: 'Table parser',
  prose: 'Sentence reader',
  llm: 'LLM (grounded)',
  'table+llm': 'Table + LLM agree',
  manual: 'Manual',
  legacy: 'Legacy import',
  xbrl: 'Filed data (XBRL)',
};
