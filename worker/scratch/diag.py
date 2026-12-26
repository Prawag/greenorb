"""Scratch, reads only: why the second attempt takes so little, and a blind check of the newly proven figures. Numbers and reasons only."""
import collections, os, re, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from greenorb_worker import again, db, second
from greenorb_worker.config import Settings
from greenorb_worker.directory import aliases_of
from greenorb_worker.evidence import look, page_style
from greenorb_worker.llm import LLMClient, LLMUnavailable
from greenorb_worker.metrics import METRICS
from greenorb_worker.numbers import parse_number
s = Settings.from_env(); conn = db.connect(s.database_url); llm = LLMClient(s)
short = lambda t: re.sub(r'"[^"]*"', '".."', re.sub(r"[\d.,]+", "#", str(t)))[:70]
c, why = collections.Counter(), collections.Counter()
for p in db.refused_pages(conn, 45):
    text = db.page_texts(conn, {(p["report_id"], p["page"])}).get((p["report_id"], p["page"]))
    if not text: c["page has no text"] += 1; continue
    try: figs, by = again.read_with_reasons(llm, p["name"], text, [(f, [f["held_reason"]]) for f in p["figures"]])
    except LLMUnavailable: print("spent"); break
    c["pages"] += 1; c["pages with an answer"] += bool(figs)
    held = {(f["metric"], f["fiscal_year"]) for f in p["figures"]}
    ctx = dict(company=p["name"], doc_year=p["report_year"], aliases=[*(p["aliases"] or []), *aliases_of(p["name"])])
    for f in figs:
        c["listed " + f["covers"]] += 1
        if f["covers"] != "company": continue
        if again.proven(f, text, page=p["page"], by=by, **ctx): c["proven"] += 1; c["proven, not stored before"] += (f["measure"], f["year"]) not in held; continue
        raw = str(f["value"]).strip(); lines = again._printed_on(text, raw)
        repeat = any(second._same_number(raw, x["raw_value"], page_style(text)) and x["metric"] == f["measure"] and x["fiscal_year"] == f["year"] for x in p["figures"])
        tag = "the refused figure again" if repeat else "another figure"
        if not lines: why[(tag, "number not on a line by itself")] += 1; continue
        n = parse_number(raw, page_style(text) or "us")
        k = look(dict(metric=f["measure"], fiscal_year=f["year"] or 0, value=n or 0, raw_value=raw, raw_unit=f.get("unit"), quote=lines[0].strip()[:300], method="llm", period_label=None), text, **ctx)
        why[(tag, f"label {k.label} whole {k.whole} unit {k.unit} year {k.year} firm {k.firm}")] += 1
        for key, val in k.why.items(): why[("why", key, short(val))] += 1
print(dict(c))
for k, v in why.most_common(60): print("D", v, k)
said = collections.Counter(); models = second.readers(s)
for r in conn.execute("SELECT m.*, c.name FROM esg.metrics m JOIN esg.companies c ON c.id = m.company_id WHERE m.id = ANY(%s)", ([20103,20104,20105,20106,14092,37783,38681,38682,37787,29982,29984,29986,32163,32164,32165,32166,32167,32168,32169,32170,30010,33880,20072,34284,22640],)).fetchall():
    text = db.page_texts(conn, {(r["report_id"], r["page"])}).get((r["report_id"], r["page"]))
    try: rec = second.read_until_agreed(models, r["name"], text, [r])[r["id"]]
    except LLMUnavailable: print("spent"); break
    v = second.verdict({**r, "second_read": rec})["says"]; said[v] += 1
    print("N", r["id"], r["name"][:24], r["metric"], r["fiscal_year"], f"r{r['report_id']}:{r['page']}", v)
print(said)
