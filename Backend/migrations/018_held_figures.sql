-- Figures held back because they disagree with the same company's other figures.
--
-- The live data check of 21 Dec 2026 compared every company's public figures with its own other years:
-- 204 figures in 90 companies sit 8 times or more away from the level the company's other years agree on
-- (3M's Scope 1 of 2,260 t between years of 2.35 Mt; 3i Group's 70,000,000 t), 52 series have two groups of
-- years that contradict each other, and 141 Scope 1 + 2 totals are more than 1.5 times away from their own
-- parts. In all, 144 of 406 companies showed at least one such figure.
--
-- esg.metrics.held_reason records why a figure is held (NULL: not held). The worker's `audit` sets and clears
-- it (worker/greenorb_worker/audit.py); a held figure stays on its report page for reviewers and leaves
-- esg.public_metrics, so it no longer feeds summaries, series, benchmarks, the map or Ask. A figure a
-- reviewer verified is never held. The column is nullable with no default: no table rewrite.
-- The view is otherwise exactly as in migration 016.

ALTER TABLE esg.metrics ADD COLUMN IF NOT EXISTS held_reason TEXT;

CREATE OR REPLACE VIEW esg.public_metrics AS
SELECT m.*
  FROM esg.metrics m
  JOIN esg.reports r ON r.id = m.report_id
 WHERE m.status <> 'rejected'
   AND m.method <> 'legacy'
   AND m.value IS NOT NULL
   AND m.fiscal_year <= LEAST(coalesce(r.fiscal_year, 9999), EXTRACT(YEAR FROM now())::int)
   AND NOT (m.metric LIKE 'ghg_%' AND m.value < 10)
   AND (m.status = 'verified' OR NOT (
         -- 1. bare years
         coalesce(m.raw_value, '') ~ '^\s*\(?(19[5-9][0-9]|20[0-9][0-9])\)?\s*$'
         AND (abs(regexp_replace(m.raw_value, '\D', '', 'g')::int - m.fiscal_year) <= 6
              OR (regexp_replace(m.raw_value, '\D', '', 'g')::int >= 2025 AND regexp_replace(m.raw_value, '\D', '', 'g')::int % 5 = 0))
       ))
   AND (m.status = 'verified' OR NOT (
         -- 2. emissions no company reaches
         (m.metric IN ('ghg_scope1', 'ghg_scope2', 'ghg_scope2_location', 'ghg_scope2_market') AND m.value > 1e9)
         OR (m.metric = 'ghg_scope12_total' AND m.value > 1.5e9)
         OR (m.metric = 'ghg_scope3' AND m.value > 3e9)
         -- 3. intensity per crore beyond any company
         OR (m.metric = 'intensity_ghg_revenue' AND m.value > 20000)
         OR (m.metric = 'intensity_energy_revenue' AND m.value > 200000)
         OR (m.metric = 'intensity_water_revenue' AND m.value > 5000000)
         OR (m.metric = 'intensity_waste_revenue' AND m.value > 100000)
       ))
   -- 4. held by the cross-check of the company's own figures
   AND (m.status = 'verified' OR m.held_reason IS NULL);
