"""Scratch: what a second pass over the copy would still change. Names and page references only."""
import collections
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from greenorb_worker import db
from greenorb_worker.directory import tidy

c = db.connect(os.environ["DATABASE_URL"])
t = tidy(c, apply=False, force=True)
print("AGAIN directory", {k: v[:6] for k, v in t.items() if v and k in ("name", "report", "merge", "country", "aliases", "sector", "city")})
r = db.audit_company(c, None, apply=False)
print("AGAIN held", r["new"], "released", r["released"], "renamed", r["renamed"], "corrected", len(r["fixes"]), "years", r["moved"], r["years"])
names = {x["id"]: x["name"] for x in c.execute("SELECT id, name FROM esg.companies").fetchall()}
where = {x["id"]: (x["report_id"], x["page"], x["metric"], x["fiscal_year"], x["status"]) for x in c.execute("SELECT m.id, m.report_id, m.page, m.metric, m.fiscal_year, r.status FROM esg.metrics m LEFT JOIN esg.reports r ON r.id = m.report_id").fetchall()}
groups = collections.Counter()
for cid, mid, why in r["changes"]:
    rep, page, metric, year, status = where[mid]
    groups[(names[cid][:26], rep, status, (r["rule_of"].get(mid) or "released"), metric, (why or "")[:60])] += 1
for k, n in groups.most_common(45):
    print("AGAIN", n, k)
