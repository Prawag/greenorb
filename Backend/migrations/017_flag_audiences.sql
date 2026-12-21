-- Flags say something about a company, so only real signals are public.
--
-- Until now every row of esg.flags was shown as a flag against the company: 4,272 open on 21 Dec 2026, on 519
-- companies. Most were not about the company at all:
--   * notes on GreenOrb's own reading (no figures found: 757, no assurance statement found: 414, two readings
--     disagree: 185, ambiguous or suspect unit: 73, Scope 1 not found);
--   * plain disclosure facts (no Scope 3 total: 432, the report states no assurance: 68);
--   * signals raised on weak evidence (year-on-year "swings" of 10 to 1,000,000 times that are misread units;
--     "totals that do not add up" where the total was read as 2.00 t; "carbon-neutral" claims quoted from a
--     sentence about Europe's or China's goals; "no interim target" where the quote itself names one).
--
-- From here on:
--   esg.flag_audience(code)  'signal' (about the company, public), 'disclosure' (a coverage fact, shown as
--                            coverage, never counted as a flag) or 'reader' (a note for reviewers).
--   flags.rules_version      the version of the worker's rules a signal was raised or re-checked under.
--   esg.public_flags         the one definition of a public flag: a signal that passed the current rules, or
--                            one a reviewer has decided on. Everything public reads flags through this view.
-- Stored signals (rules_version 1) therefore disappear from public pages now and come back one by one as
-- `python -m greenorb_worker reflag --apply` re-checks them (it runs at the start of every queue run).
-- Nothing is deleted. No table is rewritten: the new column has a constant default.

CREATE OR REPLACE FUNCTION esg.flag_audience(code text) RETURNS text LANGUAGE sql IMMUTABLE AS $$
  SELECT CASE
    WHEN code IN ('YOY_SWING', 'SCOPE_SUM_MISMATCH', 'RESTATEMENT', 'MARKET_SCOPE2_ZERO', 'SCOPE1_NIL',
                  'NET_ZERO_NO_INTERIM', 'NEUTRALITY_VIA_OFFSETS') THEN 'signal'
    WHEN code IN ('SCOPE3_NOT_REPORTED', 'NO_ASSURANCE') THEN 'disclosure'
    ELSE 'reader' END
$$;

ALTER TABLE esg.flags ADD COLUMN IF NOT EXISTS rules_version INT NOT NULL DEFAULT 1;

-- "Scope 1 missing" was two things: printed as nil (a signal) and simply not found (a reader note).
UPDATE esg.flags SET code = CASE WHEN severity = 'medium' THEN 'SCOPE1_NIL' ELSE 'SCOPE1_NOT_FOUND' END
 WHERE code = 'SCOPE1_MISSING';

CREATE OR REPLACE VIEW esg.public_flags AS
SELECT f.*
  FROM esg.flags f
 WHERE esg.flag_audience(f.code) = 'signal'
   AND (f.rules_version >= 2 OR f.status <> 'open');

-- esg.company_summary exactly as in migration 012, with its flag counts read from esg.public_flags.
CREATE OR REPLACE VIEW esg.company_summary AS
WITH latest_year AS (
  -- Only figures read from a report page count. v3 imports without sources stay on their report
  -- page (marked unverified) but no longer feed directory values, scores or the map.
  SELECT company_id, max(fiscal_year) AS fiscal_year
  FROM esg.public_metrics
  WHERE metric LIKE 'ghg_%'
  GROUP BY company_id
),
latest AS (
  -- Best sourced value per metric for that year (the primary one unless the primary is a v3 import).
  SELECT DISTINCT ON (m.company_id, m.metric) m.company_id, m.metric, m.value, m.confidence, m.method
  FROM esg.public_metrics m
  JOIN latest_year ly ON ly.company_id = m.company_id AND ly.fiscal_year = m.fiscal_year
  ORDER BY m.company_id, m.metric, m.is_primary DESC, (m.status = 'verified') DESC, m.confidence DESC, m.id DESC
),
pivot AS (
  SELECT company_id,
    max(value) FILTER (WHERE metric = 'ghg_scope1')          AS scope1,
    max(value) FILTER (WHERE metric = 'ghg_scope2_location') AS scope2_location,
    max(value) FILTER (WHERE metric = 'ghg_scope2_market')   AS scope2_market,
    max(value) FILTER (WHERE metric = 'ghg_scope2')          AS scope2_unspecified,
    max(value) FILTER (WHERE metric = 'ghg_scope3')          AS scope3,
    max(value) FILTER (WHERE metric = 'ghg_scope12_total')   AS scope12_total,
    max(value) FILTER (WHERE metric = 'energy_total')        AS energy_mwh,
    max(value) FILTER (WHERE metric IN ('water_withdrawal', 'water_consumption')) AS water_m3,
    max(value) FILTER (WHERE metric = 'waste_generated')     AS waste_t,
    max(value) FILTER (WHERE metric = 'water_withdrawal')    AS water_withdrawal_m3,
    max(value) FILTER (WHERE metric = 'water_consumption')   AS water_consumption_m3,
    avg(confidence)                                          AS avg_confidence,
    bool_or(method = 'legacy')                               AS has_legacy
  FROM latest
  GROUP BY company_id
),
latest_report AS (
  SELECT DISTINCT ON (company_id) company_id, id AS report_id, assurance_level, fiscal_year, status
  FROM esg.reports
  WHERE status = 'processed'
  ORDER BY company_id, fiscal_year DESC NULLS LAST, processed_at DESC NULLS LAST, id DESC
),
open_flags AS (
  -- Only signals about the company itself, checked against the current rules (esg.public_flags).
  SELECT company_id,
    count(*) FILTER (WHERE status = 'open')                                AS open_flags,
    count(*) FILTER (WHERE status = 'open' AND severity IN ('high','medium')) AS open_material_flags,
    count(*) FILTER (WHERE status = 'confirmed')                           AS confirmed_flags
  FROM esg.public_flags GROUP BY company_id
),
report_counts AS (
  SELECT company_id, count(*) AS report_count FROM esg.reports GROUP BY company_id
)
SELECT
  c.id AS company_id,
  ly.fiscal_year AS latest_year,
  p.scope1,
  coalesce(p.scope2_market, p.scope2_location, p.scope2_unspecified) AS scope2,
  p.scope2_location,
  p.scope2_market,
  p.scope3,
  coalesce(p.scope12_total, CASE WHEN p.scope1 IS NOT NULL AND coalesce(p.scope2_market, p.scope2_location, p.scope2_unspecified) IS NOT NULL
    THEN p.scope1 + coalesce(p.scope2_market, p.scope2_location, p.scope2_unspecified) END) AS scope12,
  p.energy_mwh,
  p.water_m3,
  p.waste_t,
  round(p.avg_confidence::numeric, 2)::double precision AS data_confidence,
  EXISTS (SELECT 1 FROM esg.metrics lm WHERE lm.company_id = c.id AND lm.method = 'legacy') AS has_legacy_data,
  lr.report_id AS latest_report_id,
  coalesce(lr.assurance_level, 'unknown') AS assurance_level,
  coalesce(rc.report_count, 0) AS report_count,
  coalesce(f.open_flags, 0) AS open_flags,
  coalesce(f.open_material_flags, 0) AS open_material_flags,
  coalesce(f.confirmed_flags, 0) AS confirmed_flags,
  CASE WHEN ly.fiscal_year IS NULL THEN NULL ELSE (
      (CASE WHEN p.scope1 IS NOT NULL THEN 20 ELSE 0 END)
    + (CASE WHEN coalesce(p.scope2_market, p.scope2_location, p.scope2_unspecified) IS NOT NULL THEN 20 ELSE 0 END)
    + (CASE WHEN p.scope1 IS NULL AND coalesce(p.scope2_market, p.scope2_location, p.scope2_unspecified) IS NULL
             AND p.scope12_total IS NOT NULL THEN 20 ELSE 0 END)
    + (CASE WHEN p.scope3 IS NOT NULL THEN 15 ELSE 0 END)
    + (CASE WHEN p.energy_mwh IS NOT NULL THEN 10 ELSE 0 END)
    + (CASE WHEN p.water_m3 IS NOT NULL THEN 10 ELSE 0 END)
    + (CASE WHEN p.waste_t IS NOT NULL THEN 10 ELSE 0 END)
    + (CASE lr.assurance_level WHEN 'reasonable' THEN 15 WHEN 'limited' THEN 10 ELSE 0 END)
  ) END AS disclosure_score,
  p.water_withdrawal_m3,
  p.water_consumption_m3
FROM esg.companies c
LEFT JOIN latest_year ly ON ly.company_id = c.id
LEFT JOIN pivot p ON p.company_id = c.id
LEFT JOIN latest_report lr ON lr.company_id = c.id
LEFT JOIN open_flags f ON f.company_id = c.id
LEFT JOIN report_counts rc ON rc.company_id = c.id;
