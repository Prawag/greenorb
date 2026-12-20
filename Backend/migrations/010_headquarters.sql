-- Where a company is based, read from its own filing (BRSR Section A, "Registered office address" /
-- "Corporate address") and placed with the worker's bundled offline city list. No geocoding service.
--   hq_address  the address as printed
--   hq_state    the state or province the city is in
--   hq_source   {report_id, page, quote, kind: registered|corporate, matched: the city name found}
-- location_precision stays 'city' for these; 'exact' is reserved for coordinates a reviewer entered.
ALTER TABLE esg.companies ADD COLUMN IF NOT EXISTS hq_address TEXT;
ALTER TABLE esg.companies ADD COLUMN IF NOT EXISTS hq_state TEXT;
ALTER TABLE esg.companies ADD COLUMN IF NOT EXISTS hq_source JSONB;
CREATE INDEX IF NOT EXISTS companies_hq_city_idx ON esg.companies (country, hq_city) WHERE hq_city IS NOT NULL;
