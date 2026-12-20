-- Revenue and headcount, read from BRSR Section A with their page, so intensity can be derived
-- from two sourced figures (see Backend/src/services/trends.js, deriveIntensity).
INSERT INTO esg.metric_defs (key, label, family, unit, kind, ord) VALUES
  ('revenue', 'Revenue (turnover)', 'money', 'INR crore', 'denominator', 15),
  ('employees_total', 'Employees', 'count', 'people', 'denominator', 16)
ON CONFLICT (key) DO UPDATE SET label = EXCLUDED.label, family = EXCLUDED.family, unit = EXCLUDED.unit, kind = EXCLUDED.kind, ord = EXCLUDED.ord;
