"""Scratch: every signal a visitor would see after the update."""
import collections
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from greenorb_worker import db

c = db.connect(os.environ["DATABASE_URL"])
rows = c.execute("""SELECT f.id, c.name, f.code, f.severity, f.title, f.detail, f.report_id, m.metric, m.fiscal_year, m.value, m.page, m.held_reason
                      FROM esg.public_flags f JOIN esg.companies c ON c.id = f.company_id LEFT JOIN esg.metrics m ON m.id = f.metric_id
                     WHERE f.status = 'open' ORDER BY f.code, c.name""").fetchall()
print("SIGNALS", len(rows), "companies", len({r["name"] for r in rows}), dict(collections.Counter(f"{r['code']}/{r['severity']}" for r in rows)))
for r in rows:
    print(f"SIG {r['code']}|{r['severity']}|{r['name'][:28]}|r{r['report_id']}:{r['page']}|{r['metric']} {r['fiscal_year']} {r['value']}|{'HELD' if r['held_reason'] else ''}|{r['title'][:110]}|{' '.join((r['detail'] or '').split())[:330]}")
