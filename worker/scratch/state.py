"""Scratch: totals of the copy; no names, no values."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from greenorb_worker import db

c = db.connect(os.environ["DATABASE_URL"])
one = lambda q: list(c.execute(q).fetchone().values())
print("STATE", sys.argv[1], "| public figures", *one("SELECT count(*) AS n, count(DISTINCT company_id) AS c FROM esg.public_metrics"),
      "| all", *one("SELECT count(*) AS n FROM esg.metrics"), "| held", *one("SELECT count(*) AS n FROM esg.metrics WHERE held_reason IS NOT NULL"),
      "| flags open", *one("SELECT count(*) AS n FROM esg.flags WHERE status = 'open'"), "| reports", *one("SELECT count(*) AS n FROM esg.reports"),
      "| companies", *one("SELECT count(*) AS n FROM esg.companies"))
print("STATE", sys.argv[1], "| twice for one company, measure and year", *one("SELECT count(*) AS n FROM (SELECT 1 FROM esg.public_metrics GROUP BY company_id, metric, fiscal_year HAVING count(*) > 1) t"),
      "| primary twice", *one("SELECT count(*) AS n FROM (SELECT 1 FROM esg.metrics WHERE is_primary GROUP BY report_id, metric, fiscal_year HAVING count(*) > 1) t"),
      "| db size", *one("SELECT pg_size_pretty(pg_database_size(current_database())) AS s"))
