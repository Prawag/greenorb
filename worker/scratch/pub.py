"""Scratch: every public figure after the update, in the form of the dry run's G lines, and what is held that was public in the first run."""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from greenorb_worker import db
SH = {"ghg_scope1": "S1", "ghg_scope2": "S2", "ghg_scope2_location": "S2L", "ghg_scope2_market": "S2M", "ghg_scope3": "S3", "ghg_scope12_total": "S12",
      "energy_total": "EN", "energy_renewable_pct": "RE", "electricity_renewable_pct": "REL", "water_withdrawal": "WW", "water_consumption": "WC", "waste_generated": "WS"}
c = db.connect(os.environ["DATABASE_URL"])
groups = {}
for r in c.execute("""SELECT m.report_id, m.page, m.metric, m.fiscal_year, m.value, m.raw_value, m.quote, c.name FROM esg.public_metrics m JOIN esg.companies c ON c.id = m.company_id
                      ORDER BY c.name, m.report_id, m.metric, m.fiscal_year, m.id""").fetchall():
    groups.setdefault((r["report_id"], r["page"], r["metric"], (r["quote"] or "")[:80]), []).append(r)
for (rid, page, metric, q), rs in groups.items():
    lab = q.split(" | ")[0] if " | " in q else "…" + q[-60:]
    print(f"G {rid}:{page}|{SH.get(metric, metric)}|{','.join(str(r['fiscal_year'])[2:] for r in rs)}||{rs[0]['name'][:24]}|{lab[:60]}|{' '.join(format(float(r['value']), '.6g') for r in rs)} u:- r:{rs[0]['raw_value']} y:-")
for r in c.execute("""SELECT m.report_id, m.page, m.metric, m.fiscal_year, m.value, m.raw_value, m.raw_unit, m.held_reason, left(m.quote, 80) AS q, c.name FROM esg.metrics m JOIN esg.companies c ON c.id = m.company_id
                       WHERE m.held_reason IS NOT NULL AND m.id = ANY(%s)""", ([int(x) for x in open("/tmp/was_public.txt").read().split()],)).fetchall():
    print(f"H now|{r['name'][:22]}|{SH.get(r['metric'], r['metric'])}|r{r['report_id']}:{r['page']}|{str(r['fiscal_year'])[2:]}|{float(r['value']):.5g}|{r['raw_value']}|{r['raw_unit']}|{(r['q'] or '').split(' | ')[0]}|{r['held_reason'][:200]}")
