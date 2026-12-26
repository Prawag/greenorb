"""Scratch, on the copy only: what the new checks change against the live result, and how good the second attempt is.
Prints numbers of figures, reports and pages; never a page's text or a value."""
import collections, os, sys, time
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from greenorb_worker import db, second
from greenorb_worker.config import Settings
conn = db.connect(os.environ["DATABASE_URL"])
Q = "SELECT p.id, p.company_id, c.name, p.metric, p.fiscal_year, p.value, p.report_id, p.page, p.method FROM esg.public_metrics p JOIN esg.companies c ON c.id = p.company_id"
snap = lambda: {r["id"]: r for r in conn.execute(Q).fetchall()}
say = lambda tag, r, extra="": print(tag, r["id"], r["name"][:26], r["metric"], r["fiscal_year"], f"r{r['report_id']}:{r['page']}", extra)
count = lambda s: (len(s), len({r["company_id"] for r in s.values()}))
before = snap(); print("SHOWN on live now", count(before))
if sys.argv[1:] == ["audit"]:
    t = time.time(); res = db.audit_company(conn); after = snap()
    print("SHOWN with the new checks", count(after), f"{time.time() - t:.0f}s", "years moved", res["moved"], "values corrected", len(res["fixes"]))
    for i in after.keys() - before.keys(): say("NEW", after[i])
    for i in before.keys() - after.keys(): say("GONE", before[i], res["rule_of"].get(i, ""))
    for i in before.keys() & after.keys():
        a, b = before[i], after[i]
        if a["fiscal_year"] != b["fiscal_year"] or a["metric"] != b["metric"]: say("MOVED", b, f"was {a['metric']} {a['fiscal_year']}")
        elif float(a["value"]) != float(b["value"]): say("SCALED", b, f"x{float(b['value']) / float(a['value']):.4g}")
    two = db.audit_company(conn); print("a second run changes", two["new"], two["released"], len(two["fixes"]), two["moved"])
else:
    # what the second attempt found, read once more, blind, by a model that was told nothing
    rows = [r for r in conn.execute("SELECT m.*, c.name, m.held_reason FROM esg.metrics m JOIN esg.companies c ON c.id = m.company_id WHERE m.notes LIKE 'Found when the page was read again%'").fetchall()]
    print("FOUND", len(rows), "shown", sum(r["held_reason"] is None for r in rows))
    models, said = second.readers(Settings.from_env()), collections.Counter()
    for r in rows:
        text = db.page_texts(conn, {(r["report_id"], r["page"])}).get((r["report_id"], r["page"]))
        try: rec = second.read_until_agreed(models, r["name"], text, [r])[r["id"]]
        except second.LLMUnavailable: print("readers spent"); break
        v = second.verdict({**r, "second_read": rec})["says"]; said[(v, "held" if r["held_reason"] else "shown")] += 1
        say("AGAIN", r, f"{v} {'held: ' + r['held_reason'][:60] if r['held_reason'] else 'shown'}")
    print(said)
