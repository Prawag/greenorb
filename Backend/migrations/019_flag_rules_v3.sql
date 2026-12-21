-- Flag rules version 3 (worker/greenorb_worker/flags.py RULES_VERSION).
--
-- Re-checking the climate claims against full PDFs on 21 Dec put 131 "carbon-neutral through offsets" and
-- 6 "net zero without an interim target" flags back on public pages, and about half of those sampled were not
-- the company's claim ("achieving carbon neutrality by 2050", "carbon-neutral goals", "support Canada in
-- achieving its net-zero target", "net zero globally by 2050"). Version 3 counts a carbon-neutral claim only
-- when the company says it is, was, achieved, maintained or is certified carbon neutral, with offsets named in
-- that sentence or the next; a net-zero pledge needs commitment words in the company's own sentence.
-- A restatement is now flagged only on the later of the two reports (it was flagged on both).
--
-- Every stored signal below version 3 leaves public pages until the worker's `reflag` has judged it again
-- (it runs at the start of every queue run). Nothing is deleted.

CREATE OR REPLACE VIEW esg.public_flags AS
SELECT f.*
  FROM esg.flags f
 WHERE esg.flag_audience(f.code) = 'signal'
   AND (f.rules_version >= 3 OR f.status <> 'open');

-- Rows converted from SCOPE1_MISSING by migration 017 kept the old title.
UPDATE esg.flags SET title = 'Scope 1 emissions printed as nil'
 WHERE code = 'SCOPE1_NIL' AND title <> 'Scope 1 emissions printed as nil';
