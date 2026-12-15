-- What each company sells, and where each PDF came from.
--
-- esg.products: the BRSR table "Products/Services sold by the entity (accounting for 90% of the
-- entity's Turnover)", one row per line, with the page it was read from.
-- esg.reports.lca: the report's answer to BRSR Principle 2's life-cycle assessment question.
-- esg.reports.provenance: the PDF's own metadata (title, producer, created/modified dates, pages),
-- its SHA-256, and the source: the web address and HTTP headers that delivered it, the uploaded
-- file name, or the archive file name for reports loaded from a local folder.

CREATE TABLE IF NOT EXISTS esg.products (
  id            BIGSERIAL PRIMARY KEY,
  company_id    BIGINT NOT NULL REFERENCES esg.companies(id) ON DELETE CASCADE,
  report_id     BIGINT NOT NULL REFERENCES esg.reports(id) ON DELETE CASCADE,
  fiscal_year   INT CHECK (fiscal_year BETWEEN 1990 AND 2100),
  ord           INT NOT NULL DEFAULT 0,
  name          TEXT NOT NULL CHECK (length(name) BETWEEN 2 AND 400),
  nic_code      TEXT,
  turnover_pct  DOUBLE PRECISION CHECK (turnover_pct IS NULL OR turnover_pct BETWEEN 0 AND 100),
  raw_pct       TEXT,
  page          INT,
  quote         TEXT,
  created_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS products_company_idx ON esg.products (company_id, fiscal_year DESC, ord);
CREATE INDEX IF NOT EXISTS products_report_idx ON esg.products (report_id);
CREATE INDEX IF NOT EXISTS products_nic_idx ON esg.products (nic_code);
CREATE INDEX IF NOT EXISTS products_name_fts ON esg.products USING gin (to_tsvector('simple', name));

ALTER TABLE esg.reports ADD COLUMN IF NOT EXISTS lca JSONB;
ALTER TABLE esg.reports ADD COLUMN IF NOT EXISTS provenance JSONB;
