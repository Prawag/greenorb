/** A CSV cell: quoted when needed, and text a spreadsheet would run as a formula is made plain (as the API does). */
export function csvCell(v) {
  if (v === null || v === undefined) return '';
  if (typeof v === 'number') return Number.isFinite(v) ? String(v) : '';
  let s = String(v);
  if (/^[=+\-@\t\r]/.test(s)) s = `'${s}`;
  return /[",\r\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
}

const COLUMNS = [
  ['Company', 'name'], ['Sector', 'sector'], ['Country', 'country'], ['Latest year', 'latest_year'], ['Scope 1 (tCO2e)', 'scope1'],
  ['Scope 2 (tCO2e)', 'scope2'], ['Scope 3 (tCO2e)', 'scope3'], ['Data coverage (0-100)', 'disclosure_score'], ['Assurance', 'assurance_level'],
];

/** The companies on the reader's screen, as a file they can open in a spreadsheet. */
export function companiesCsv(rows, site = '') {
  const lines = [[...COLUMNS.map(([h]) => h), 'GreenOrb page'].map(csvCell).join(',')];
  for (const r of rows) lines.push([...COLUMNS.map(([, k]) => csvCell(r[k])), csvCell(`${site}/companies/${r.slug}`)].join(','));
  return `\uFEFF${lines.join('\r\n')}\r\n`;
}

export function saveFile(name, blob) {
  const url = URL.createObjectURL(blob);
  const a = Object.assign(document.createElement('a'), { href: url, download: name });
  document.body.append(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 10_000);
}
