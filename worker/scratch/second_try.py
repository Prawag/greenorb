"""Scratch: try the second reader on pages of the live database. Reads the database only; prints short rows, no page text."""
import collections
import os
import random
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from greenorb_worker import db
from greenorb_worker.audit import settle
from greenorb_worker.config import Settings
from greenorb_worker.directory import aliases_of
from greenorb_worker.evidence import look
from greenorb_worker.llm import LLMClient, LLMUnavailable
from greenorb_worker.second import MEASURES, second_reading

n_held, n_kept = (int(x) for x in (sys.argv[1] if len(sys.argv) > 1 else "30,15").split(","))
s = Settings.from_env()
conn = db.connect(s.database_url)
client = LLMClient(s)
first = sys.argv[3] if len(sys.argv) > 3 else ""
if first == "gemini":
    client.providers.sort(key=lambda p: p.name != "gemini")
    g = client.providers[0]
    if len(sys.argv) > 4:
        g.fallbacks = [m for m in [g.model, *g.fallbacks] if m != sys.argv[4]]
        g.model = sys.argv[4]
    client.http.timeout = 45
print("order", [(p.name, p.model) for p in client.providers])
random.seed(int(sys.argv[2]) if len(sys.argv) > 2 else 1)
ids = [r["id"] for r in conn.execute("SELECT DISTINCT company_id AS id FROM esg.metrics WHERE method <> 'legacy' ORDER BY 1").fetchall()]
random.shuffle(ids)
held, kept = {}, {}
for i in range(0, len(ids), 60):
    if len(held) > 3 * n_held and len(kept) > 3 * n_kept:
        break
    rows = db.audit_rows(conn, ids[i:i + 60])
    texts = db.page_texts(conn, {(r["report_id"], r["page"]) for r in rows if r["report_id"] and r["page"]})
    mis = {k: o.reason() for k, o in db.misfiled_reports(rows).items()}
    by = {}
    for r in rows:
        by.setdefault(r["company_id"], []).append(r)
    for rs in by.values():
        done = settle(rs, sector=rs[0]["sector"], name=rs[0]["name"], country=rs[0]["country"], misfiled=mis,
                      look_at=lambda r: look(r, texts.get((r["report_id"], r["page"]), ""), company=rs[0]["name"], aliases=[*(rs[0].get("aliases") or []), *aliases_of(rs[0]["name"])], doc_year=r.get("report_year")))
        for r in rs:
            r["metric"], r["fiscal_year"] = done.metrics.get(r["id"], r["metric"]), done.years.get(r["id"], r["fiscal_year"])
            if r["id"] in done.values:
                r["value"] = done.values[r["id"]][0]
            hold = done.holds.get(r["id"])
            key = (r["report_id"], r["page"])
            if r["metric"] not in MEASURES or not texts.get(key):
                continue
            if hold is None:
                kept.setdefault(key, []).append((r, "KEPT", ""))
            elif hold[0] == "unproven":
                held.setdefault(key, []).append((r, "HELD", hold[1][33:150]))
picked = [(k, held[k]) for k in random.sample(sorted(held), min(n_held, len(held)))] + [(k, kept[k]) for k in random.sample(sorted(kept), min(n_kept, len(kept)))]
count = collections.Counter()
for (rid, page), items in picked:
    t0 = time.time()
    try:
        said = second_reading(client, items[0][0]["name"], texts_ := db.page_texts(conn, {(rid, page)})[(rid, page)], [r for r, _, _ in items])
    except LLMUnavailable as exc:
        print("UNAVAILABLE", str(exc)[:300])
        break
    for r, state, why in items:
        a = said.get(r["id"], {"says": "none"})
        count[(state, a["says"])] += 1
        print(f"S {state} #{r['id']} {r['name'][:22]}|{r['metric'].replace('ghg_', '')}|{r['fiscal_year']}|{r['raw_value']}={float(r['value']):.6g}|r{rid}:{page}|{a['says']}|{a.get('unit') or a.get('part') or a.get('year') or a.get('value') or a.get('measure') or ''}|{why}")
    print(f"T {time.time() - t0:.1f}s {len(texts_)} chars {next(iter(said.values()), {}).get('by')}")
print("COUNT", dict(count))
conn.close()
