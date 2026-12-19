-- Why a job failed, and whether a report was read with the LLM, as fields instead of free text.
--
-- esg.jobs.error_code / esg.reports.error_code: a short, stable reason next to the human message:
--   fetch_http       the source answered 4xx (gone, forbidden)
--   fetch_transient  the source was busy or unreachable (408, 425, 429, 5xx, DNS); retried
--   fetch_blocked    the URL is not allowed (private address, credentials, bad scheme)
--   too_large        over the download limit
--   not_pdf          the URL or linked file is not a PDF
--   encrypted        password-protected PDF
--   unreadable_pdf   corrupt or unsupported PDF
--   no_text          no text layer and OCR unavailable
--   missing_file     a local file the worker cannot open
--   no_source        neither a stored file nor a URL
--   crash            the worker stopped mid-job more times than the job allows
--   error            anything else
-- esg.reports.llm_status: used | unavailable | not_configured. Reports read while the LLM was
-- unavailable are read again by the queue once a provider works.

ALTER TABLE esg.jobs ADD COLUMN IF NOT EXISTS error_code TEXT;
ALTER TABLE esg.reports ADD COLUMN IF NOT EXISTS error_code TEXT;
ALTER TABLE esg.reports ADD COLUMN IF NOT EXISTS llm_status TEXT;

UPDATE esg.reports
   SET llm_status = CASE
         WHEN stats::text ~* 'LLM unavailable' THEN 'unavailable'
         WHEN stats::text ~* 'No LLM (provider )?configured' THEN 'not_configured'
         ELSE 'used' END
 WHERE llm_status IS NULL AND status = 'processed' AND stats ? 'llm_readings';

CREATE INDEX IF NOT EXISTS reports_llm_missed_idx ON esg.reports (processed_at) WHERE llm_status IN ('unavailable', 'not_configured');
CREATE INDEX IF NOT EXISTS jobs_error_code_idx ON esg.jobs (error_code) WHERE error_code IS NOT NULL;
