-- Only the company's own reports, and only figures their page proves.
--
-- A check of every public figure on 25 Dec 2026 found two things no earlier check could see:
--   1. About one report in ten was another organisation's. Reports were collected by searching for a company's
--      name, so "Bank of India" had BNY's report, "Consolidated Edison" had Edison International's and "ACC" had
--      Asia Cement of Taiwan's. Every figure in such a report is sound on its own and wrong for the company.
--   2. A third of the figures left a question open on their own page: a label with words nobody had accounted
--      for, no unit printed near it, a year taken from the report instead of the column's heading.
-- From here on:
--   reports.status 'misfiled'   the report belongs to somebody else. Nothing read from it is public, and it is not
--                               counted among the company's reports. Set by the worker (owner.py and the reviewed
--                               list data/report_owners.csv); a reviewer can overrule it on the report's page.
--   reports.owner               what the report's own pages say about whose it is (null: not looked at yet).
--   companies.audit_version     the version of the worker's checks this company's figures last went through. The
--                               scheduled run used to read every figure of every company from the database every
--                               30 minutes (about 13 GB a month); now it reads only companies that need it.
--   metrics.second_read         what a language model listed when it read the figure's page a second time, without being
--                               told what was stored (worker/greenorb_worker/second.py). Two readers have to agree.
-- Figures without proof are held with a reason, as before (metrics.held_reason, migration 018), and a new figure is held
-- until it has been checked. Nothing is deleted and no table is rewritten: the new columns have constant or no
-- defaults.

ALTER TABLE esg.reports ADD COLUMN IF NOT EXISTS owner JSONB;
ALTER TABLE esg.companies ADD COLUMN IF NOT EXISTS audit_version INT NOT NULL DEFAULT 0;
ALTER TABLE esg.metrics ADD COLUMN IF NOT EXISTS second_read JSONB;

-- Two measures stood under one name: the renewable share of all energy, and of electricity. A company that buys only
-- green electricity and burns gas has 100% of one and perhaps 30% of the other. Each now has its own row.
INSERT INTO esg.metric_defs (key, label, family, unit, kind, ord) VALUES
  ('electricity_renewable_pct', 'Renewable electricity share', 'pct', '%', 'share', 8)
ON CONFLICT (key) DO UPDATE SET label = EXCLUDED.label, family = EXCLUDED.family, unit = EXCLUDED.unit, kind = EXCLUDED.kind, ord = EXCLUDED.ord;
UPDATE esg.metric_defs d SET ord = n.ord
  FROM (VALUES ('water_withdrawal', 9), ('water_consumption', 10), ('waste_generated', 11), ('intensity_ghg_revenue', 12), ('intensity_energy_revenue', 13),
               ('intensity_water_revenue', 14), ('intensity_waste_revenue', 15), ('revenue', 16), ('employees_total', 17)) AS n(key, ord)
 WHERE d.key = n.key AND d.ord <> n.ord;
-- India's form counts "employees" and "workers" apart: Coal India's 15,138 employees stand beside more than 200,000 workers.
UPDATE esg.metric_defs SET label = 'Employees (without workers)' WHERE key = 'employees_total';

ALTER TABLE esg.reports DROP CONSTRAINT IF EXISTS reports_status_check;
ALTER TABLE esg.reports ADD CONSTRAINT reports_status_check
  CHECK (status IN ('queued', 'processing', 'processed', 'failed', 'legacy', 'misfiled'));

-- A figure becomes public only after the current checks have passed it. New figures wait for them, and only a worker that
-- knows these checks may lift a hold (it sets esg.checks for its transaction). Without this, an older copy of the worker,
-- on a laptop that has not been updated, would publish again what the new checks hold. A reviewer's decision (status
-- 'verified', method 'manual') is not touched, and a row the report prints as nil has no figure to hold.
CREATE OR REPLACE FUNCTION esg.keep_until_checked() RETURNS trigger AS $$
BEGIN
  IF NEW.held_reason IS NULL AND NEW.value IS NOT NULL AND NEW.status <> 'verified' AND NEW.method NOT IN ('legacy', 'manual')
     AND coalesce(current_setting('esg.checks', true), '') = '' THEN
    IF TG_OP = 'INSERT' THEN
      NEW.held_reason := 'Waiting for its check.';
      UPDATE esg.companies SET audit_version = 0 WHERE id = NEW.company_id AND audit_version <> 0;
    ELSE
      NEW.held_reason := OLD.held_reason;
    END IF;
  END IF;
  RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS metrics_keep_until_checked ON esg.metrics;
CREATE TRIGGER metrics_keep_until_checked BEFORE INSERT OR UPDATE OF held_reason ON esg.metrics
  FOR EACH ROW EXECUTE FUNCTION esg.keep_until_checked();

-- As in migration 018, without the figures of somebody else's report.
CREATE OR REPLACE VIEW esg.public_metrics AS
SELECT m.*
  FROM esg.metrics m
  JOIN esg.reports r ON r.id = m.report_id
 WHERE m.status <> 'rejected'
   AND r.status <> 'misfiled'                 -- somebody else's report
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

-- Products read from the company's own reports.
CREATE OR REPLACE VIEW esg.public_products AS
SELECT p.* FROM esg.products p JOIN esg.reports r ON r.id = p.report_id WHERE r.status <> 'misfiled'
   AND p.name !~ '^\s*\d{4,}';            -- the industry code of the row, read as its name ("28259 and")

-- "No Scope 3 total" meant that GreenOrb had not read one. That is a note on our reading, not a fact about the company's
-- report; that a report says itself it was not assured stays one.
CREATE OR REPLACE FUNCTION esg.flag_audience(code text) RETURNS text LANGUAGE sql IMMUTABLE AS $$
  SELECT CASE
    WHEN code IN ('YOY_SWING', 'SCOPE_SUM_MISMATCH', 'RESTATEMENT', 'MARKET_SCOPE2_ZERO', 'SCOPE1_NIL',
                  'NET_ZERO_NO_INTERIM', 'NEUTRALITY_VIA_OFFSETS') THEN 'signal'
    WHEN code = 'NO_ASSURANCE' THEN 'disclosure'
    ELSE 'reader' END
$$;

-- As in migration 021, without the signals of somebody else's report.
CREATE OR REPLACE VIEW esg.public_flags AS
SELECT f.*
  FROM esg.flags f
 WHERE esg.flag_audience(f.code) = 'signal'
   AND NOT EXISTS (SELECT 1 FROM esg.reports r WHERE r.id = f.report_id AND r.status = 'misfiled')
   AND (f.status <> 'open'
        OR (f.rules_version >= 6              -- an older one waits until the worker has judged it again
            AND NOT EXISTS (SELECT 1 FROM esg.metrics m
                             WHERE m.id = f.metric_id AND m.held_reason IS NOT NULL AND m.status <> 'verified')));

-- As in migration 017, with its report count without them.
CREATE OR REPLACE VIEW esg.company_summary AS
WITH latest_year AS (
  -- Only figures read from a report page count. v3 imports without sources stay on their report
  -- page (marked unverified) but no longer feed directory values, scores or the map.
  -- The latest year with emissions. Where none of a company's emissions is proven yet, the latest with energy, water or
  -- waste: without that, a company with proven figures (Coca-Cola, Micron) was shown as one without any.
  SELECT company_id, coalesce(max(fiscal_year) FILTER (WHERE metric LIKE 'ghg_%'), max(fiscal_year)) AS fiscal_year
  FROM esg.public_metrics
  WHERE metric NOT LIKE 'intensity_%' AND metric NOT IN ('revenue', 'employees_total')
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
  -- Another company's report filed here by mistake is not one of this company's reports.
  SELECT company_id, count(*) AS report_count FROM esg.reports WHERE status <> 'misfiled' GROUP BY company_id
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

-- One name for each sector. The companies came from three lists with three vocabularies ("Banking", "Financials" and
-- "Financial Services"; "Utilities" and "Power"; "Realty" and "Real Estate"), so the sector filter had 60 entries and a
-- company was compared with a third of its peers. Every writer goes through this function (the trigger below).
CREATE OR REPLACE FUNCTION esg.sector_name(p_sector TEXT, p_company TEXT DEFAULT NULL) RETURNS TEXT AS $$
DECLARE
  k TEXT := trim(regexp_replace(regexp_replace(lower(coalesce(p_sector, '')), '&', ' and ', 'g'), '[^a-z0-9]+', ' ', 'g'));
BEGIN
  IF k = '' THEN RETURN NULL; END IF;
  IF k IN ('financial services', 'diversified financials', 'financials', 'nbfc', 'finance') THEN
    RETURN CASE WHEN p_company ~* '\m(bank|banks|banc|bancorp|banca|banco|bancshares|bankshares|banque)\M|bank\M' THEN 'Banks'
                WHEN p_company ~* '\m(insurance|assurance|reinsurance|life)\M' AND p_company !~* '\m(amc|asset)\M' THEN 'Insurance'      -- Aditya Birla Sun Life AMC manages funds
                ELSE 'Financial services' END;
  END IF;
  RETURN CASE
    WHEN k IN ('banking', 'banks', 'bank') THEN 'Banks'
    WHEN k = 'insurance' THEN 'Insurance'
    WHEN k IN ('oil and gas operations', 'oil gas and consumable fuels', 'oil and gas', 'oil gas', 'energy') THEN 'Oil and gas'
    WHEN k IN ('utilities', 'power', 'power and utilities', 'renewable energy') THEN 'Power and utilities'
    WHEN k IN ('chemicals', 'agricultural chemicals') THEN 'Chemicals'
    WHEN k IN ('metals and mining', 'metals', 'mining', 'steel', 'materials', 'metals mining and materials', 'forest products', 'forestry', 'paper') THEN 'Metals, mining and materials'
    WHEN k IN ('construction', 'construction materials', 'cement', 'engineering and construction', 'construction and building materials') THEN 'Construction and building materials'
    WHEN k IN ('capital goods', 'manufacturing', 'manufacturing and construction equipment', 'industrials') THEN 'Capital goods'
    WHEN k IN ('automobile and auto components', 'automotive', 'auto', 'automobile', 'automobiles', 'automobiles and components') THEN 'Automobiles and components'
    WHEN k = 'consumer durables' THEN 'Consumer durables'
    WHEN k IN ('food drink and tobacco', 'food and drink', 'food products', 'beverage', 'beverages', 'agriculture', 'agriculture and food products', 'food processing', 'food product manufacturing') THEN 'Food, drink and tobacco'
    WHEN k IN ('household and personal products', 'fast moving consumer goods', 'fmcg', 'consumer staples', 'consumer goods', 'consumer goods and retail', 'textiles') THEN 'Consumer goods'
    WHEN k IN ('retailing', 'food markets', 'retail') THEN 'Retail'
    WHEN k IN ('healthcare', 'health care', 'health care equipment and services', 'drugs and biotechnology', 'pharmaceuticals', 'pharma', 'healthcare and pharmaceuticals') THEN 'Healthcare and pharmaceuticals'
    WHEN k IN ('it software and services', 'information technology', 'technology', 'it', 'it services', 'software', 'it and software') THEN 'IT and software'
    WHEN k IN ('technology hardware and equipment', 'semiconductors', 'technology hardware and semiconductors', 'office equipment') THEN 'Technology hardware and semiconductors'
    WHEN k IN ('telecommunications services', 'telecommunication', 'telecommunications', 'telecom') THEN 'Telecommunications'
    WHEN k IN ('media', 'media entertainment and publication', 'media and entertainment', 'entertainment') THEN 'Media and entertainment'
    WHEN k IN ('transportation', 'transport', 'logistics', 'transport and logistics', 'shipping') THEN 'Transport and logistics'
    WHEN k IN ('business services and supplies', 'services', 'business services') THEN 'Business services'
    WHEN k IN ('hotels restaurants and leisure', 'consumer services', 'travel and leisure') THEN 'Travel and leisure'
    WHEN k IN ('real estate', 'realty') THEN 'Real estate'
    WHEN k IN ('conglomerates', 'diversified', 'trading companies', 'conglomerates and trading companies') THEN 'Conglomerates and trading companies'
    WHEN k IN ('aerospace and defense', 'aerospace and defence', 'defence', 'defense') THEN 'Aerospace and defence'
    ELSE trim(p_sector) END;
END;
$$ LANGUAGE plpgsql IMMUTABLE;

CREATE OR REPLACE FUNCTION esg.name_sector() RETURNS trigger AS $$
BEGIN
  NEW.sector := esg.sector_name(NEW.sector, NEW.name);
  RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS companies_name_sector ON esg.companies;
CREATE TRIGGER companies_name_sector BEFORE INSERT OR UPDATE OF sector ON esg.companies
  FOR EACH ROW EXECUTE FUNCTION esg.name_sector();
UPDATE esg.companies SET sector = sector WHERE sector IS DISTINCT FROM esg.sector_name(sector, name);

-- As in migration 020, but a figure that is held, or read from somebody else's report, is only the company's primary
-- figure for a metric and year when there is no other.
CREATE OR REPLACE FUNCTION esg.recompute_primary(p_company_id BIGINT) RETURNS void AS $$
DECLARE
  best BIGINT[];
BEGIN
  SELECT coalesce(array_agg(t.id), '{}') INTO best FROM (
    SELECT DISTINCT ON (x.metric, x.fiscal_year) x.id
      FROM esg.metrics x
      JOIN esg.reports r ON r.id = x.report_id
     WHERE x.company_id = p_company_id AND x.status <> 'rejected' AND x.value IS NOT NULL
     ORDER BY x.metric, x.fiscal_year,
       (x.status = 'verified') DESC,
       (r.status = 'misfiled') ASC,
       (x.held_reason IS NULL) DESC,
       (x.method = 'manual') DESC,
       (x.method = 'xbrl') DESC,
       (x.method = 'legacy') ASC,
       CASE lower(coalesce(x.boundary, '')) WHEN 'consolidated' THEN 0 WHEN '' THEN 1 ELSE 2 END,
       r.fiscal_year DESC NULLS LAST,
       x.grounded DESC,
       x.confidence DESC,
       x.id DESC) t;
  -- Two steps, because only one row per metric and year may be primary at any moment; and only rows whose answer
  -- changes are written, because this runs for every company after a check.
  UPDATE esg.metrics SET is_primary = false WHERE company_id = p_company_id AND is_primary AND NOT (id = ANY(best));
  UPDATE esg.metrics SET is_primary = true WHERE id = ANY(best) AND NOT is_primary;
END;
$$ LANGUAGE plpgsql;

-- One organisation listed twice ("BASF" and "BASF SE", "Adani Transmission" and "Adani Energy Solutions").
-- esg.merge_company moves everything of one entry to the other. Until now only entries whose names differ by a legal
-- form were merged (migration 003), and that merge deleted the merged entry's products, which 003 did not know of yet.
CREATE OR REPLACE FUNCTION esg.merge_company(p_keep BIGINT, p_dup BIGINT) RETURNS void AS $$
BEGIN
  IF p_keep = p_dup THEN RETURN; END IF;
  UPDATE esg.companies k
     SET sector   = coalesce(k.sector, d.sector),
         industry = coalesce(k.industry, d.industry),
         country  = coalesce(nullif(k.country, 'Unknown'), d.country, k.country),
         ticker   = coalesce(k.ticker, d.ticker),
         isin     = coalesce(k.isin, d.isin),
         website  = coalesce(k.website, d.website),
         hq_city  = coalesce(k.hq_city, d.hq_city),
         lat      = coalesce(k.lat, d.lat),
         lng      = coalesce(k.lng, d.lng),
         location_precision = coalesce(k.location_precision, d.location_precision),
         audit_version = 0,
         aliases  = (SELECT coalesce(array_agg(DISTINCT a), '{}') FROM unnest(k.aliases || d.aliases || ARRAY[d.name]) a WHERE a <> k.name)
    FROM esg.companies d
   WHERE k.id = p_keep AND d.id = p_dup;

  -- The same PDF filed under both spellings: keep one copy.
  DELETE FROM esg.reports r
   WHERE r.company_id = p_dup AND r.file_sha256 IS NOT NULL
     AND EXISTS (SELECT 1 FROM esg.reports x WHERE x.company_id = p_keep AND x.file_sha256 = r.file_sha256);

  UPDATE esg.metrics  SET is_primary = false WHERE company_id = p_dup AND is_primary;
  UPDATE esg.reports  SET company_id = p_keep WHERE company_id = p_dup;
  UPDATE esg.metrics  SET company_id = p_keep WHERE company_id = p_dup;
  UPDATE esg.flags    SET company_id = p_keep WHERE company_id = p_dup;
  UPDATE esg.chunks   SET company_id = p_keep WHERE company_id = p_dup;
  UPDATE esg.jobs     SET company_id = p_keep WHERE company_id = p_dup;
  UPDATE esg.products SET company_id = p_keep WHERE company_id = p_dup;
  INSERT INTO esg.audit_log (actor, action, entity, entity_id, data)
    SELECT 'system', 'merge_company', 'company', p_keep, jsonb_build_object('merged_id', d.id, 'merged_name', d.name, 'merged_slug', d.slug)
      FROM esg.companies d WHERE d.id = p_dup;
  DELETE FROM esg.companies WHERE id = p_dup;
  PERFORM esg.recompute_primary(p_keep);
END;
$$ LANGUAGE plpgsql;

-- The heading of the table next door, and a note under the table, that ran into a product's name.
UPDATE esg.products
   SET name = regexp_replace(regexp_replace(name, '^description\s+of\s+(the\s+)?(main|business)\s+activit(y|ies)\s+', '', 'i'), '\s*\*+\s*(percentage|note|as (per|on)|based)\y.*$', '', 'i')
 WHERE name ~* '^description\s+of\s+(the\s+)?(main|business)\s+activit(y|ies)\s+\S' OR name ~* '\S\s*\*+\s*(percentage|note|as (per|on)|based)\y';

-- A report filed under the wrong company moves to its own, with everything that was read from it. Nothing moves when
-- that company has the same PDF already. Both companies go through the checks again.
CREATE OR REPLACE FUNCTION esg.move_report(p_report BIGINT, p_to BIGINT) RETURNS BOOLEAN AS $$
DECLARE
  v_from BIGINT;
  v_sha  TEXT;
BEGIN
  SELECT company_id, file_sha256 INTO v_from, v_sha FROM esg.reports WHERE id = p_report FOR UPDATE;
  IF v_from IS NULL OR v_from = p_to OR NOT EXISTS (SELECT 1 FROM esg.companies WHERE id = p_to)
     OR (v_sha IS NOT NULL AND EXISTS (SELECT 1 FROM esg.reports WHERE company_id = p_to AND file_sha256 = v_sha)) THEN
    RETURN false;
  END IF;
  UPDATE esg.metrics  SET is_primary = false WHERE report_id = p_report AND is_primary;
  UPDATE esg.reports  SET company_id = p_to, owner = NULL, status = CASE WHEN status = 'misfiled' THEN 'processed' ELSE status END WHERE id = p_report;
  UPDATE esg.metrics  SET company_id = p_to WHERE report_id = p_report;
  UPDATE esg.flags    SET company_id = p_to WHERE report_id = p_report;
  UPDATE esg.chunks   SET company_id = p_to WHERE report_id = p_report;
  UPDATE esg.jobs     SET company_id = p_to WHERE report_id = p_report;
  UPDATE esg.products SET company_id = p_to WHERE report_id = p_report;
  -- The address printed in it is not the first company's either.
  UPDATE esg.companies SET hq_city = NULL, hq_state = NULL, hq_address = NULL, hq_source = NULL, lat = NULL, lng = NULL, location_precision = NULL
   WHERE id = v_from AND (hq_source->>'report_id')::bigint = p_report AND location_precision IS DISTINCT FROM 'exact';
  UPDATE esg.companies SET audit_version = 0 WHERE id IN (v_from, p_to);
  INSERT INTO esg.audit_log (actor, action, entity, entity_id, data)
    VALUES ('system', 'move_report', 'report', p_report, jsonb_build_object('from', v_from, 'to', p_to));
  PERFORM esg.recompute_primary(v_from);
  PERFORM esg.recompute_primary(p_to);
  RETURN true;
END;
$$ LANGUAGE plpgsql;

CREATE OR REPLACE FUNCTION esg.merge_duplicate_companies() RETURNS INT AS $$
DECLARE
  g     RECORD;
  keep  BIGINT;
  dup   BIGINT;
  best  TEXT;
  n     INT := 0;
BEGIN
  FOR g IN
    SELECT esg.company_key(c.name) AS k,
           array_agg(c.id ORDER BY
             (SELECT count(*) FROM esg.metrics m WHERE m.company_id = c.id AND m.method <> 'legacy') DESC,
             (SELECT count(*) FROM esg.reports r WHERE r.company_id = c.id) DESC,
             (c.sector IS NOT NULL) DESC,
             (c.lat IS NOT NULL) DESC,
             length(c.name),
             c.id) AS ids
      FROM esg.companies c
     WHERE length(esg.company_key(c.name)) >= 2
     GROUP BY 1
    HAVING count(*) > 1
       -- never merge two organisations that say they are in different countries
       AND count(DISTINCT nullif(nullif(lower(trim(c.country)), ''), 'unknown')) <= 1
  LOOP
    keep := g.ids[1];
    -- Display name: the plainest spelling in the group (no notes in brackets, shortest, not all caps).
    SELECT c.name INTO best FROM esg.companies c WHERE c.id = ANY(g.ids)
     ORDER BY (c.name LIKE '%(%') ASC, (c.name = upper(c.name)) ASC, length(c.name), c.id LIMIT 1;
    FOREACH dup IN ARRAY g.ids[2:array_length(g.ids, 1)] LOOP
      PERFORM esg.merge_company(keep, dup);
      n := n + 1;
    END LOOP;
    UPDATE esg.companies k
       SET aliases = (SELECT coalesce(array_agg(DISTINCT a), '{}') FROM unnest(k.aliases || ARRAY[k.name]) a WHERE a <> best),
           name = best,
           slug = CASE WHEN EXISTS (SELECT 1 FROM esg.companies o WHERE o.slug = esg.slugify(best) AND o.id <> keep)
                       THEN k.slug ELSE esg.slugify(best) END
     WHERE k.id = keep AND k.name <> best;
  END LOOP;

  RETURN n;
END;
$$ LANGUAGE plpgsql;

-- Small notes the worker keeps between runs (the version of the directory facts it last applied, for one), so a
-- scheduled run can tell that there is nothing to do without reading a table.
CREATE TABLE IF NOT EXISTS esg.worker_state (
  key        TEXT PRIMARY KEY,
  value      JSONB NOT NULL,
  updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
