/**
 * The one rule for figures shown to the public (see migrations 004 and 005, view esg.public_metrics):
 * sourced, not rejected, not a v3 import, not a target year, not an implausibly small emission.
 * Every public read of a company's figures goes through these queries, so the company page, Ask and
 * the summaries can never disagree about what counts.
 */
const COLS = `m.id, m.metric, m.fiscal_year, m.period_label, m.value, m.unit, m.raw_value, m.raw_unit,
              m.boundary, m.page, m.quote, m.method, m.confidence, m.grounded, m.status, m.report_id`;

/** Best public figure per (metric, year) for company $1: primary first, then verified, then confidence. */
export const PUBLIC_SERIES_SQL = `
  SELECT DISTINCT ON (m.metric, m.fiscal_year) ${COLS}
    FROM esg.public_metrics m
   WHERE m.company_id = $1
   ORDER BY m.metric, m.fiscal_year, m.is_primary DESC, (m.status = 'verified') DESC, m.confidence DESC, m.id DESC`;

/**
 * The company page's series: the public figures, plus rows a report printed as nil ("-", "NA") for a
 * metric and year that has no figure. A printed nil is a disclosure in itself, so it is kept.
 */
export const COMPANY_SERIES_SQL = `
  WITH pub AS (${PUBLIC_SERIES_SQL})
  SELECT * FROM pub
  UNION ALL
  SELECT ${COLS}
    FROM esg.metrics m
    JOIN esg.reports r ON r.id = m.report_id
   WHERE m.company_id = $1 AND m.value IS NULL AND m.status <> 'rejected' AND m.method <> 'legacy'
     AND m.fiscal_year <= LEAST(coalesce(r.fiscal_year, 9999), EXTRACT(YEAR FROM now())::int)
     AND NOT EXISTS (SELECT 1 FROM pub p WHERE p.metric = m.metric AND p.fiscal_year = m.fiscal_year)
   ORDER BY metric, fiscal_year, id`;
