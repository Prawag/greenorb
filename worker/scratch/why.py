"""Scratch: why were these stored figures kept? Reads the database only; prints numbers and page references, no page text."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from greenorb_worker import audit, db
from greenorb_worker.audit import _kind, _near, confirmations, open_questions, settle
from greenorb_worker.config import Settings
from greenorb_worker.directory import aliases_of
from greenorb_worker.evidence import look

want = {int(x) for x in sys.argv[1].split(",")}
conn = db.connect(Settings.from_env().database_url)
cids = [r["c"] for r in conn.execute("SELECT DISTINCT company_id AS c FROM esg.metrics WHERE id = ANY(%s)", (list(want),)).fetchall()]
rows = db.audit_rows(conn, cids)
texts = db.page_texts(conn, {(r["report_id"], r["page"]) for r in rows if r["report_id"] and r["page"]})
mis = {k: o.reason() for k, o in db.misfiled_reports(rows).items()}
by = {}
for r in rows:
    by.setdefault(r["company_id"], []).append(r)
for rs in by.values():
    before = {r["id"]: (r["fiscal_year"], r["value"], r.get("report_year")) for r in rs}
    seen = {}

    def at(r):
        k = look(r, texts.get((r["report_id"], r["page"]), ""), company=rs[0]["name"], aliases=[*(rs[0].get("aliases") or []), *aliases_of(rs[0]["name"])], doc_year=r.get("report_year"))
        seen[r["id"]] = k
        return k
    done = settle(rs, sector=rs[0]["sector"], name=rs[0]["name"], country=rs[0]["country"], misfiled=mis, look_at=at)
    for r in rs:
        r["metric"], r["fiscal_year"] = done.metrics.get(r["id"], r["metric"]), done.years.get(r["id"], r["fiscal_year"])
        if r["id"] in done.values:
            r["value"] = done.values[r["id"]][0]
        r["value"] = float(r["value"])
    rs2 = [r for r in rs if r["id"] not in done.holds]
    settled = confirmations(rs, seen)
    print("REPORT YEARS", rs[0]["name"], done.reports, sorted({(r["report_id"], r.get("report_year")) for r in rs if r["id"] in want}))
    for r in rs:
        if r["id"] not in want:
            continue
        k = seen.get(r["id"])
        print(f"W #{r['id']} {rs[0]['name'][:20]}|{r['metric']}|stored {before[r['id']][0]} now {r['fiscal_year']}|{r['raw_value']}={r['value']:.6g}|r{r['report_id']}:{r['page']}|{r.get('method')}|label={k.label} unit={k.unit} year={k.year} firm={k.firm} fy={getattr(k, 'fiscal_year', None)} whole={k.whole}|settled={sorted(settled.get(r['id'], ()))}|left={open_questions(k, settled.get(r['id'], set()))}|hold={done.holds.get(r['id'])}")
        for o in rs:
            if o is not r and _kind(o["metric"]) == _kind(r["metric"]) and _near(o["value"], r["value"]):
                q = seen.get(o["id"])
                print(f"   same number #{o['id']} {o['metric']}|{before[o['id']][0]}->{o['fiscal_year']}|{o['raw_value']}|r{o['report_id']}:{o['page']} (report {o.get('report_year')})|{o.get('method')}|label={q.label if q else None} unit={q.unit if q else None} year={q.year if q else None} whole={q.whole if q else None}|{'HELD ' + done.holds[o['id']][0] if o['id'] in done.holds else 'kept'}")
        for o in rs:
            if o is not r and o["fiscal_year"] == r["fiscal_year"] and o["metric"].startswith("ghg_scope") and o["report_id"] == r["report_id"] and r["metric"].startswith("ghg_scope"):
                q = seen.get(o["id"])
                print(f"   beside #{o['id']} {o['metric']}|{o['fiscal_year']}|{o['value']:.6g}|p{o['page']}|label={q.label if q else None} year={q.year if q else None}|{'HELD' if o['id'] in done.holds else 'kept'}")
conn.close()
