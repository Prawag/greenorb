-- Why a processed report has no figures, as a column the pipeline summary can count (see worker
-- pipeline.zero_reason). Filled from stats for reports read from now on; older reports stay NULL
-- until they are read again.
ALTER TABLE esg.reports ADD COLUMN IF NOT EXISTS zero_reason TEXT;
UPDATE esg.reports SET zero_reason = stats->>'zero_reason' WHERE zero_reason IS NULL AND stats ? 'zero_reason';
CREATE INDEX IF NOT EXISTS reports_zero_reason_idx ON esg.reports (zero_reason) WHERE zero_reason IS NOT NULL;
