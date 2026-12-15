// Local file paths from the laptop loader (e.g. C:\Users\name\...\report.pdf) say who ran it and how
// their machine is laid out. Public responses show only the file name.
const WIN = /[A-Za-z]:\\(?:[^\\\s"'<>|]+\\)*([^\\\s"'<>|]+)/g;
const NIX = /(?<![\w.:/])\/(?:home|Users|mnt|sessions|tmp|var|root)\/(?:[^/\s"'<>]+\/)*([^/\s"'<>]+)/g;

export function redactPaths(value) {
  if (typeof value === 'string') return value.replace(WIN, '$1').replace(NIX, '$1');
  if (Array.isArray(value)) return value.map(redactPaths);
  if (value && typeof value === 'object' && !(value instanceof Date)) {
    return Object.fromEntries(Object.entries(value).map(([k, v]) => [k, redactPaths(v)]));
  }
  return value;
}

/** Provenance as shown publicly: the PDF's author field names a person, so only reviewers see it. */
export function publicProvenance(provenance, reviewer) {
  if (!provenance || reviewer) return provenance ?? null;
  const { pdf = {}, ...rest } = provenance;
  const { author: _author, ...pdfPublic } = pdf;
  return { ...rest, pdf: pdfPublic };
}
