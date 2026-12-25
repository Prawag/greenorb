"""Scratch: reports with figures whose stored pages never name the company. Reads only; prints names, no page text."""
import collections
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from greenorb_worker import db, owner
from greenorb_worker.config import Settings
from greenorb_worker.directory import aliases_of

SEEN = {78,92,93,95,94,124,107,122,111,121,117,119,167,197,196,195,193,235,234,236,272,271,270,268,360,383,392,414,415,467,465,463,464,476,529,550,557,558,632,727,725,753,754,786,803,801,821,831,830,920,928,935,934,1003,1020,1039,1047,1086,1085,1106,1147,1225,1236,1237,1254,1262,1296,1317,1349,1350,1401,1860,1462,1464,1475,1487,1503,1504,1525,1534,1559,1556,1568,1573,1595,1617,1618,1616,1636,1726,1725,1733,1739,1738,1778,1792,1807,1866,1864,1876,1877,1927,1940,1963,1980,2002,2004,2005,2006,2007,2008,2033,2030,2034,2035,2037,2038,2065,2064,2090,2091,2092,2188,2206,2209,2208,2218,2239,2270,2289,2329,2349,2504,2544,2545,143,2614,2664,2780,2880,2884,2913,2914,2916,2917,2937,2936,2990,2987,2988,2989,3020,3024,3025,3045,3048,3062,3077,3098,3099,3119,3138,3140,3184,3185,3241,3256,3257,3267,3286,3316,3317,3322,3323,154}
conn = db.connect(Settings.from_env().database_url)
rows = conn.execute("""SELECT r.id, r.file_name, r.title, r.fiscal_year, c.name, c.aliases, c.id AS cid, count(m.id) AS n,
                              count(m.id) FILTER (WHERE m.held_reason IS NULL AND m.status <> 'rejected') AS live
                         FROM esg.reports r JOIN esg.companies c ON c.id = r.company_id JOIN esg.metrics m ON m.report_id = r.id
                        WHERE m.method <> 'legacy' GROUP BY r.id, c.id""").fetchall()
print("REPORTS with figures", len(rows))
settled = {r["id"]: v for r in rows if (v := owner.reviewed(r["id"], r["file_name"], r["name"]))}
print("SETTLED by the list", collections.Counter(v.verdict for v in settled.values()))
ask = []
for r in rows:
    if r["id"] in settled and settled[r["id"]].verdict != "own":
        continue
    pats = {owner.core(r["name"]).strip(), *(owner.core(a).strip() for a in [*(r["aliases"] or []), *aliases_of(r["name"])])}
    pats = {p for p in pats if len(p.split()) > 1 or p.replace(" ", "") not in owner.GENERIC}        # the whole name only: "galaxy" is also a telephone
    a = owner.acronym(r["name"])
    pats |= {a.lower()} if a else set()
    ask.append((r["id"], [p for p in pats if len(p) >= 3]))
ids = [i for i, ps in ask for _ in ps]
ps = ["\\m" + r"\W*".join(map(re.escape, p.split())) + "\\M" for _, qs in ask for p in qs]
print("ASKING", len(ask), "reports,", len(ids), "names")
own = collections.Counter()
for i in range(0, len(ids), 1500):
    for x in conn.execute("""SELECT w.report_id, count(DISTINCT c.page) AS n FROM unnest(%s::bigint[], %s::text[]) AS w(report_id, p)
                               JOIN esg.chunks c ON c.report_id = w.report_id WHERE lower(c.content) ~ w.p GROUP BY 1""", (ids[i:i + 1500], ps[i:i + 1500])).fetchall():
        own[x["report_id"]] += x["n"]
none = [r for r in rows if r["id"] in {i for i, _ in ask} and not own[r["id"]]]
print("NEVER NAMED IN FULL", len(none), "of them with public figures", sum(1 for r in none if r["live"]))
directory = [(c["name"], owner.core(c["name"])) for c in conn.execute("SELECT name FROM esg.companies").fetchall()]
NAME = re.compile(r"\b((?:[A-Z][\w&'’.-]+ ){0,4}[A-Z][\w&'’-]+),? (?:Inc|Ltd|Limited|PLC|plc|AG|SE|S\.?A\.?|N\.?V\.?|Group|Corporation|Corp|Holdings|Co|Bank|Company)\b")
for r in sorted(none, key=lambda r: r["name"].lower()):
    texts = [x["text"] for x in conn.execute("SELECT page, string_agg(content, E'\n' ORDER BY ord) AS text FROM esg.chunks WHERE report_id = %s GROUP BY page", (r["id"],)).fetchall()]
    v = owner.whose(r["name"], texts, directory, aliases=[*(r["aliases"] or []), *aliases_of(r["name"])], title=r["title"])
    names = collections.Counter(m.group(0) for t in texts for m in NAME.finditer(t))
    heads = [h[:60] for h, _ in owner.running_heads(texts)][:2]
    if r["id"] in SEEN:
        continue
    print(f"O {r['id']}|{r['name'][:34]}|{(r['file_name'] or '-')[:70]}|{v.verdict}|{'read' if r['id'] in settled else ''}|{len(texts)}p {sum(map(len, texts))}c|live {r['live']}|own {v.own}/{v.pages} others {v.others[:3]}|{'; '.join(f'{k} {n}' for k, n in names.most_common(4))[:160]}|{heads}|{(r['title'] or '')[:50]}")
conn.close()
