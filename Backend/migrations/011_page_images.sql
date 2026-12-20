-- Image snapshots of the pages figures were read from, for the side-by-side evidence view.
--
-- Only cited pages are kept, as compressed WebP, within a per-report byte budget the worker enforces
-- (SNAPSHOT_BYTES, default 100 KB a report), so the evidence view works for every report without
-- storing whole PDFs or needing object storage. Served from this API, so the page CSP (img-src 'self')
-- needs no change.
--   boxes: [{metric, fiscal_year, raw, rects: [[x0, y0, x1, y1], ...]}] with coordinates as fractions
--          of the page (0 to 1), marking where each figure is printed.
CREATE TABLE IF NOT EXISTS esg.page_images (
  report_id  BIGINT NOT NULL REFERENCES esg.reports(id) ON DELETE CASCADE,
  page       INT NOT NULL,
  width      INT NOT NULL,
  height     INT NOT NULL,
  format     TEXT NOT NULL DEFAULT 'webp',
  content    BYTEA NOT NULL,
  boxes      JSONB NOT NULL DEFAULT '[]'::jsonb,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  PRIMARY KEY (report_id, page)
);
