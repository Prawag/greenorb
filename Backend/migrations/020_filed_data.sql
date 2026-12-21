-- Figures read from a company's filed XBRL data, not from its PDF (worker/greenorb_worker/xbrl.py).
--
-- A BRSR filed with an Indian exchange comes with an XBRL file that carries each figure as a tagged value with
-- its unit and period. A figure read from it is the company's own filed number, so it ranks above any reading
-- of a PDF for the same company, metric and year, after a reviewer's verification or manual entry.
--   metrics.method 'xbrl'      a figure from a filing's data file (no page: the filing is the source)
--   reports.source_type 'filing' the data file of a filing, kept as its own report
-- The CHECK constraints are swapped without rewriting the tables.

ALTER TABLE esg.metrics DROP CONSTRAINT IF EXISTS metrics_method_check;
ALTER TABLE esg.metrics ADD CONSTRAINT metrics_method_check
  CHECK (method IN ('table', 'prose', 'llm', 'table+llm', 'manual', 'legacy', 'xbrl'));

ALTER TABLE esg.reports DROP CONSTRAINT IF EXISTS reports_source_type_check;
ALTER TABLE esg.reports ADD CONSTRAINT reports_source_type_check
  CHECK (source_type IN ('url', 'upload', 'local', 'legacy', 'filing'));

CREATE OR REPLACE FUNCTION esg.recompute_primary(p_company_id BIGINT) RETURNS void AS $$
BEGIN
  UPDATE esg.metrics SET is_primary = false WHERE company_id = p_company_id AND is_primary;
  UPDATE esg.metrics m SET is_primary = true
  WHERE m.id IN (
    SELECT DISTINCT ON (x.metric, x.fiscal_year) x.id
    FROM esg.metrics x
    JOIN esg.reports r ON r.id = x.report_id
    WHERE x.company_id = p_company_id AND x.status <> 'rejected' AND x.value IS NOT NULL
    ORDER BY x.metric, x.fiscal_year,
      (x.status = 'verified') DESC,
      (x.method = 'manual') DESC,
      (x.method = 'xbrl') DESC,
      (x.method = 'legacy') ASC,
      CASE lower(coalesce(x.boundary, '')) WHEN 'consolidated' THEN 0 WHEN '' THEN 1 ELSE 2 END,
      r.fiscal_year DESC NULLS LAST,
      x.grounded DESC,
      x.confidence DESC,
      x.id DESC
  );
END;
$$ LANGUAGE plpgsql;
