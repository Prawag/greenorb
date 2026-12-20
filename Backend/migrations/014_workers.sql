-- Worker heartbeat: which workers exist and when each was last alive, instead of inferring it from
-- job timestamps (a worker with an empty queue looked the same as no worker at all).
CREATE TABLE IF NOT EXISTS esg.workers (
  id         TEXT PRIMARY KEY,
  version    TEXT,
  started_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  last_seen  TIMESTAMPTZ NOT NULL DEFAULT now(),
  state      TEXT NOT NULL DEFAULT 'idle' CHECK (state IN ('idle', 'working', 'stopped')),
  jobs_done  INT NOT NULL DEFAULT 0,
  llm        TEXT,
  mode       TEXT
);
