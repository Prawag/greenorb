"""Scratch: every signal a visitor would see after the update."""
import collections
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from greenorb_worker import db

c = db.connect(os.environ["DATABASE_URL"])
rows = c.execute("""SELECT f.id, c.name, f.code, f.severity, f.title, f.detail, f.report_id, f.evidence, m.metric, m.fiscal_year, m.value, m.page, m.held_reason
                      FROM esg.public_flags f JOIN esg.companies c ON c.id = f.company_id LEFT JOIN esg.metrics m ON m.id = f.metric_id
                     WHERE f.status = 'open' ORDER BY f.code, c.name""").fetchall()
print("SIGNALS", len(rows), "companies", len({r["name"] for r in rows}), dict(collections.Counter(f"{r['code']}/{r['severity']}" for r in rows)))
for r in rows:
    print(f"SIG {r['code']}|{r['severity']}|{r['name'][:28]}|r{r['report_id']}:{r['page']}|{r['metric']} {r['fiscal_year']} {r['value']}|{'HELD' if r['held_reason'] else ''}|{r['title'][:110]}|{' '.join((r['detail'] or '').split())[:330]}" + ("|" + str((r['evidence'] or {}).get('page')) + "|" + ' '.join(str((r['evidence'] or {}).get('quote')).split())[:420] if r['code'] in ('NEUTRALITY_VIA_OFFSETS', 'NET_ZERO_NO_INTERIM', 'SCOPE1_NIL') else ''))

print("NOTES", {r["code"]: r["n"] for r in c.execute("SELECT code, count(*) AS n FROM esg.flags WHERE status = 'open' GROUP BY code ORDER BY n DESC").fetchall()})
print("SUMMARY", dict(c.execute("SELECT count(*) AS companies, count(latest_year) AS with_year, count(*) FILTER (WHERE latest_year IS NOT NULL AND scope1 IS NULL AND scope2 IS NULL AND scope3 IS NULL AND scope12 IS NULL) AS without_emissions, count(*) FILTER (WHERE latest_year IS NULL AND company_id IN (SELECT company_id FROM esg.public_metrics)) AS figures_but_no_year FROM esg.company_summary").fetchone()))
print("NIL", [tuple(r.values()) for r in c.execute("SELECT c.name, m.metric, m.fiscal_year, m.held_reason FROM esg.metrics m JOIN esg.companies c ON c.id = m.company_id WHERE m.value IS NULL AND m.held_reason IS NOT NULL LIMIT 10").fetchall()])
