"""Scratch: what the second look says about every public figure on the live database. Reads only."""
import collections
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from greenorb_worker import db
from greenorb_worker.evidence import look
from greenorb_worker.owner import core, whose

SH = {"ghg_scope1": "S1", "ghg_scope2": "S2", "ghg_scope2_location": "S2L", "ghg_scope2_market": "S2M", "ghg_scope3": "S3", "ghg_scope12_total": "S12",
      "energy_total": "EN", "water_withdrawal": "WW", "water_consumption": "WC", "waste_generated": "WS"}
part = sys.argv[1] if len(sys.argv) > 1 else "stats"
conn = db.connect(os.environ["DATABASE_URL"])
t0 = time.time()
rows = [r for r in db.audit_rows(conn) if r["metric"] in SH]
public = [r for r in rows if not r["held_reason"]]
print(f"{len(rows)} figures, {len(public)} public, {time.time() - t0:.0f}s")

if part in ("stats", "unit", "year", "label"):
    texts = db.page_texts(conn, {(r["report_id"], r["page"]) for r in public if r["page"]})
    print(f"{len(texts)} pages, {sum(map(len, texts.values())) / 1e6:.1f} MB, {time.time() - t0:.0f}s")
    looks = {}
    for r in public:
        looks[r["id"]] = look(r, texts.get((r["report_id"], r["page"]), ""), company=r["name"])
    print(f"looked in {time.time() - t0:.0f}s")
    c = collections.Counter((l.label, l.unit, l.year) for l in looks.values())
    for k, n in c.most_common(40):
        print(f"  {n:6} label {k[0]:8} unit {k[1]:9} year {k[2]}")
    for i, what in enumerate(("label", "unit", "year")):
        print(what, dict(collections.Counter(getattr(l, what) for l in looks.values())))
    print("proven", sum(l.proven for l in looks.values()), "of", len(looks), "| line not found", sum(l.line is None for l in looks.values()))
    print("by method", {m: f"{sum(looks[r['id']].proven for r in public if r['method'] == m)}/{sum(r['method'] == m for r in public)}" for m in {r['method'] for r in public}})
    groups = collections.OrderedDict()
    for r in public:
        l = looks[r["id"]]
        if part == "unit" and l.unit == "conflict" or part == "year" and l.year == "conflict" or part == "label" and l.label in ("part", "extra"):
            groups.setdefault((r["company_id"], r["report_id"], r["page"], r["metric"], (r["quote"] or "")[:60]), []).append((r, l))
    print(part, "groups", len(groups))
    for (cid, rid, page, metric, q), xs in groups.items():
        r, l = xs[0]
        if part == "unit":
            vals = ", ".join(f"{str(a['fiscal_year'])[2:]}={a['value']:.5g}->{b.value if b.value is None else format(b.value, '.5g')}" for a, b in xs[:2])
            print(f"U {r['name'][:22]}|{SH[metric]}|{r['method'][:7]}|{vals}|{r['raw_value']}|{r['raw_unit']}|{l.why['unit'][-46:]}|{q[:52]}")
        elif part == "year":
            vals = ", ".join(f"{a['fiscal_year']}->{b.fiscal_year}:{a['raw_value']}" for a, b in xs[:4])
            print(f"Y {r['name'][:22]}|{SH[metric]}|{r['method'][:7]}|{vals}|{(r['period_label'] or '')[:18]}|{(r['quote'] or '')[-60:]}")
        else:
            print(f"L {r['name'][:20]}|{SH[metric]}|{l.label}|{(r['quote'] or '').split(' | ')[0][:90]}|{l.why['label'][-60:]}")

if part == "owner":
    names = conn.execute("SELECT id, name, aliases FROM esg.companies").fetchall()
    directory = [(n["name"], core(n["name"])) for n in names]
    alias = {n["id"]: n["aliases"] for n in names}
    have = {r["report_id"]: r["company_id"] for r in public}
    counts = collections.Counter(r["report_id"] for r in public)
    title = {r["id"]: (r["title"], r["file_name"], r["fiscal_year"]) for r in conn.execute("SELECT id, title, file_name, fiscal_year FROM esg.reports").fetchall()}
    cname = {n["id"]: n["name"] for n in names}
    verdicts = collections.Counter()
    ids = sorted(have)
    for i in range(0, len(ids), 200):
        batch = ids[i:i + 200]
        got = collections.defaultdict(list)
        for r in conn.execute("SELECT report_id, page, array_agg(content ORDER BY ord) AS parts FROM esg.chunks WHERE report_id = ANY(%s) GROUP BY 1, 2", (batch,)).fetchall():
            got[r["report_id"]].append(db.stitch(r["parts"]))
        for rid in batch:
            o = whose(cname[have[rid]], got[rid], directory, aliases=alias[have[rid]], title=title[rid][0])
            verdicts[o.verdict] += 1
            if o.verdict in ("other", "unseen") or o.verdict == "own" and o.other_pages > o.own:
                print(f"O {o.verdict:6}|{cname[have[rid]][:34]}|fy{title[rid][2]}|r{rid}|n{counts[rid]}|own {o.own} weak {o.weak} of {o.pages}|{', '.join(f'{a[:26]} {b}' for a, b in o.others[:3])}|{(title[rid][0] or '')[:50]}")
    print(verdicts, f"{time.time() - t0:.0f}s")
if part == "names":
    SEEN = set([83, 117, 143, 148, 149, 170, 171, 182, 189, 208, 209, 210, 211, 212, 214, 251, 252, 253, 254, 266, 268, 269, 270, 272, 303, 311, 313, 314, 320, 326, 337, 363, 364, 366, 372, 377, 431, 432, 448, 450, 451, 461, 481, 482, 547, 588, 593, 595, 596, 599, 600, 601, 602, 607, 637, 660, 661, 665, 669, 678, 685, 725, 727, 756, 757, 790, 814, 815, 816, 821, 832, 833, 835, 836, 841, 843, 877, 879, 910, 930, 948, 949, 964, 1001, 1006, 1020, 1047, 1056, 1057, 1059, 1062, 1085, 1096, 1097, 1098, 1113, 1116, 1126, 1132, 1133, 1147, 1148, 1155, 1156, 1157, 1159, 1160, 1162, 1172, 1173, 1179, 1217, 1218, 1219, 1248, 1249, 1258, 1262, 1278, 1283, 1306, 1308, 1311, 1317, 1409, 1410, 1426, 1433, 1505, 1506, 1507, 1545, 1546, 1548, 1553, 1559, 1567, 1568, 1569, 1570, 1573, 1592, 1594, 1595, 1644, 1647, 1665, 1666, 1725, 1726, 1757, 1778, 1793, 1801, 1809, 1819, 1820, 1821, 1822, 1831, 1832, 1833, 1834, 1839, 1843, 1845, 1847, 1848, 1850, 1877, 1905, 1907, 1915, 1916, 1939, 1949, 1953, 1954, 1957, 1960, 1965, 1966, 1970, 1987, 1988, 2011, 2023, 2030, 2035, 2037, 2038, 2068, 2127, 2128, 2188, 2192, 2195, 2196, 2197, 2218, 2229, 2297, 2298, 2314, 2325, 2390, 2401, 2431, 2480, 2481, 2483, 2504, 2515, 2546, 2547, 2614, 2622, 2623, 2635, 2636, 2637, 2640, 2641, 2643, 2649, 2651, 2658, 2660, 2661, 2664, 2669, 2716, 2717, 2719, 2720, 2735, 2787, 2858, 2859, 2865, 2870, 2884, 2885, 2891, 2892, 2894, 2895, 2897, 2965, 3016, 3021, 3024, 3028, 3030, 3042, 3046, 3048, 3092, 3158, 3170, 3197, 3206, 3207, 3208, 3228, 3231, 3251, 3256, 3257, 3258, 3262, 3263, 3267, 3285, 3306, 3312, 3331])
    import math
    import re
    names = conn.execute("SELECT id, name, aliases FROM esg.companies").fetchall()
    cname = {n["id"]: n["name"] for n in names}
    have = {r["report_id"]: r["company_id"] for r in public}
    counts = collections.Counter(r["report_id"] for r in public)
    title = {r["id"]: (r["title"], r["file_name"], r["fiscal_year"]) for r in conn.execute("SELECT id, title, file_name, fiscal_year FROM esg.reports").fetchall()}
    tok = re.compile(r"\b[A-Z][A-Za-z]+(?:[&'’.-][A-Za-z]+)*\b|\b[A-Z][A-Z&0-9]{1,6}\b")
    from greenorb_worker.owner import plain
    whole = {}
    ids, tf, df = sorted(have), {}, collections.defaultdict(set)
    for i in range(0, len(ids), 200):
        got = collections.defaultdict(list)
        for r in conn.execute("SELECT report_id, page, array_agg(content ORDER BY ord) AS parts FROM esg.chunks WHERE report_id = ANY(%s) GROUP BY 1, 2", (ids[i:i + 200],)).fetchall():
            got[r["report_id"]].append(db.stitch(r["parts"]))
        for rid, texts in got.items():
            c = collections.Counter()
            for t in texts + [title[rid][0] or ""]:
                found = collections.Counter(re.sub(r"['’]s$", "", w) for w in tok.findall(t))
                for w, n in found.items():
                    c[w] += 1 + min(n, 8) / 8
            tf[rid] = (c, len(texts))
            full = core(cname[have[rid]])
            whole[rid] = sum(1 for t in texts + [title[rid][0] or ""] if full in plain(t) or full.replace(" ", "") in plain(t).replace(" ", ""))
            for w in c:
                df[w].add(have[rid])
    N = len(set(have.values()))
    lowdf = collections.defaultdict(int)
    for w, cs in df.items():
        lowdf[w.lower()] = max(lowdf[w.lower()], len(cs))
    shown = 0
    for rid in ids:
        c, pages = tf.get(rid, (collections.Counter(), 0))
        best = sorted(((n * math.log(N / max(1, lowdf[w.lower()])), w, n) for w, n in c.items() if lowdf[w.lower()] < 0.06 * N), reverse=True)[:7]
        own = core(cname[have[rid]]).split()
        initials = "".join(w[0] for w in own if w not in ("of", "and", "the"))
        ok = any(b[1].lower() in own or b[1].lower().replace("-", "") in own or b[1].lower() == initials or any(len(o) > 3 and o in b[1].lower() for o in own if lowdf.get(o, 0) < 0.06 * N) for b in best[:4])
        mine = [k for k, b in enumerate(best) if b[1].lower() in own or b[1].lower() == initials or any(len(o) > 3 and o in b[1].lower() for o in own if lowdf.get(o, 0) < 0.06 * N)]
        if rid not in SEEN and whole.get(rid) == 0:
            shown += 1
            print(f"N {cname[have[rid]][:30]}|fy{title[rid][2]}|r{rid}|n{counts[rid]}|p{pages}|{', '.join(f'{b[1]}:{b[2]:.0f}' for b in best[:6])}|{(title[rid][0] or '')[:36]}")
    print("shown", shown, "of", len(ids), f"{time.time() - t0:.0f}s")
conn.close()
