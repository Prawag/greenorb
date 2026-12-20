-- A fourth way a figure can be read: 'prose', a deterministic reading of a sentence such as
-- "Scope 1 emissions were 45,000 tCO2e in FY 2023-24" (worker prose.py). Kept apart from 'table'
-- so the page says honestly how each figure was read.
ALTER TABLE esg.metrics DROP CONSTRAINT IF EXISTS metrics_method_check;
ALTER TABLE esg.metrics ADD CONSTRAINT metrics_method_check CHECK (method IN ('table', 'prose', 'llm', 'table+llm', 'manual', 'legacy'));
