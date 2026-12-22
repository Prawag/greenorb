-- Flag rules version 4 (worker/greenorb_worker/flags.py RULES_VERSION), and signals that follow their figure.
--
-- A check of every public figure on 22 Dec found signals raised on misread rows: a year-on-year "swing" on a
-- row labelled "Scope 2 (tCO2e) Category 7 - Employee commuting", a "total does not match its parts" on a
-- total read from "Category 1: Purchased products and services". A signal about a figure is only as good as
-- the figure. From this migration on:
--   1. A stored signal below version 4 leaves public pages until the worker's `reflag` has judged it again.
--      Version 4 files a signal as a reader note when its figure is held or its row label does not read as
--      the metric, and counts a restatement from 25% (it was 5%: 184 of the 265 public ones were under 25%,
--      the ordinary correction of a method or a boundary).
--   2. An open signal whose figure is held (esg.metrics.held_reason, migration 018) is not public, whenever
--      the hold was placed. It comes back by itself if the hold is lifted.
-- Nothing is deleted and no table is rewritten. esg.company_summary reads its counts through this view.

CREATE OR REPLACE VIEW esg.public_flags AS
SELECT f.*
  FROM esg.flags f
 WHERE esg.flag_audience(f.code) = 'signal'
   AND (f.status <> 'open'
        OR (f.rules_version >= 4
            AND NOT EXISTS (SELECT 1 FROM esg.metrics m
                             WHERE m.id = f.metric_id AND m.held_reason IS NOT NULL AND m.status <> 'verified')));
