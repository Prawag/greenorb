-- Guards on public figures, for errors already stored before the worker fixes of 20 Dec 2026.
-- The figures stay in esg.metrics and on their report pages; they stop feeding public summaries,
-- series, benchmarks, the map and Ask until a report is read again or a reviewer verifies them.
--
-- 1. A bare year read as a figure: column headings ("2022 2023 2024") or a date ending a sentence
--    ("... in 2024"). Raw text that is only a year near the figure's own year, or a round target year
--    (2030, 2050), is not a measurement.
-- 2. Emissions above what any company reports (Scope 1 or 2 over 1 Gt, Scope 1 + 2 over 1.5 Gt,
--    Scope 3 over 3 Gt): a year or a misread "Mt" multiplied by a million.
-- 3. Reported intensity per INR crore above a ceiling the most intensive companies stay far below
--    (Coal India showed 2.44 billion tCO2e per crore for 244.10).
-- A figure a reviewer verified is always public.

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
       ));
