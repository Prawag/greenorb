-- The metric catalogue as a table, so new metrics no longer need the CHECK on esg.metrics rewritten.
--
-- esg.metric_defs mirrors Backend/src/metrics.catalog.json (a test compares them). kind:
--   absolute     a company-wide total (tCO2e, MWh, m3, t)
--   share        a percentage
--   intensity    a ratio the report itself prints, e.g. Scope 1 + 2 per rupee of turnover (BRSR Core).
--                Stored per INR crore of revenue; never computed by GreenOrb.
--   denominator  reserved for revenue and headcount
-- Intensity keys start with "intensity_", not "ghg_", so they never decide a company's latest
-- emissions year or count as an emissions figure in esg.public_metrics and esg.company_summary.

CREATE TABLE IF NOT EXISTS esg.metric_defs (
  key    TEXT PRIMARY KEY,
  label  TEXT NOT NULL,
  family TEXT NOT NULL,
  unit   TEXT NOT NULL,
  kind   TEXT NOT NULL CHECK (kind IN ('absolute', 'share', 'intensity', 'denominator')),
  ord    INT NOT NULL DEFAULT 0
);

INSERT INTO esg.metric_defs (key, label, family, unit, kind, ord) VALUES
  ('ghg_scope1', 'Scope 1 emissions', 'ghg', 'tCO2e', 'absolute', 0),
  ('ghg_scope2_location', 'Scope 2 emissions (location-based)', 'ghg', 'tCO2e', 'absolute', 1),
  ('ghg_scope2_market', 'Scope 2 emissions (market-based)', 'ghg', 'tCO2e', 'absolute', 2),
  ('ghg_scope2', 'Scope 2 emissions', 'ghg', 'tCO2e', 'absolute', 3),
  ('ghg_scope3', 'Scope 3 emissions', 'ghg', 'tCO2e', 'absolute', 4),
  ('ghg_scope12_total', 'Scope 1 + 2 emissions (reported total)', 'ghg', 'tCO2e', 'absolute', 5),
  ('energy_total', 'Total energy consumption', 'energy', 'MWh', 'absolute', 6),
  ('energy_renewable_pct', 'Renewable energy share', 'pct', '%', 'share', 7),
  ('water_withdrawal', 'Water withdrawal', 'water', 'm3', 'absolute', 8),
  ('water_consumption', 'Water consumption', 'water', 'm3', 'absolute', 9),
  ('waste_generated', 'Waste generated', 'waste', 't', 'absolute', 10),
  ('intensity_ghg_revenue', 'Scope 1 + 2 intensity per revenue (as reported)', 'intensity', 'tCO2e/INR crore', 'intensity', 11),
  ('intensity_energy_revenue', 'Energy intensity per revenue (as reported)', 'intensity', 'MWh/INR crore', 'intensity', 12),
  ('intensity_water_revenue', 'Water intensity per revenue (as reported)', 'intensity', 'm3/INR crore', 'intensity', 13),
  ('intensity_waste_revenue', 'Waste intensity per revenue (as reported)', 'intensity', 't/INR crore', 'intensity', 14)
ON CONFLICT (key) DO UPDATE SET label = EXCLUDED.label, family = EXCLUDED.family, unit = EXCLUDED.unit, kind = EXCLUDED.kind, ord = EXCLUDED.ord;

ALTER TABLE esg.metrics DROP CONSTRAINT IF EXISTS metrics_metric_check;
DO $$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'metrics_metric_fk' AND conrelid = 'esg.metrics'::regclass) THEN
    ALTER TABLE esg.metrics ADD CONSTRAINT metrics_metric_fk FOREIGN KEY (metric) REFERENCES esg.metric_defs(key);
  END IF;
END $$;
