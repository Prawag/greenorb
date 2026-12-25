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
    SEEN = set([83, 92, 93, 94, 95, 107, 111, 114, 115, 117, 122, 124, 125, 127, 134, 135, 137, 142, 143, 146, 148, 149, 168, 170, 171, 182, 189, 201, 208, 209, 210, 211, 212, 214, 223, 224, 243, 251, 252, 253, 254, 260, 265, 266, 268, 269, 270, 272, 277, 289, 290, 292, 303, 311, 313, 314, 320, 326, 335, 337, 363, 364, 366, 372, 377, 383, 425, 431, 432, 448, 450, 451, 461, 465, 481, 482, 511, 534, 535, 538, 547, 557, 558, 565, 586, 588, 593, 594, 595, 596, 599, 600, 601, 602, 604, 607, 632, 637, 660, 661, 665, 669, 678, 685, 706, 709, 725, 727, 756, 757, 790, 809, 814, 815, 816, 819, 821, 824, 829, 830, 831, 832, 833, 835, 836, 841, 842, 843, 877, 879, 904, 910, 916, 930, 948, 949, 964, 989, 1001, 1006, 1020, 1022, 1039, 1047, 1056, 1057, 1059, 1062, 1085, 1086, 1096, 1097, 1098, 1100, 1102, 1104, 1107, 1113, 1116, 1126, 1132, 1133, 1147, 1148, 1149, 1150, 1151, 1155, 1156, 1157, 1159, 1160, 1162, 1172, 1173, 1177, 1179, 1183, 1217, 1218, 1219, 1225, 1248, 1249, 1258, 1262, 1276, 1278, 1283, 1306, 1308, 1309, 1311, 1312, 1313, 1317, 1330, 1332, 1349, 1350, 1352, 1409, 1410, 1426, 1433, 1472, 1479, 1496, 1498, 1505, 1506, 1507, 1545, 1546, 1548, 1553, 1559, 1566, 1567, 1568, 1569, 1570, 1571, 1572, 1573, 1584, 1585, 1592, 1594, 1595, 1644, 1647, 1665, 1666, 1680, 1681, 1725, 1726, 1727, 1748, 1749, 1750, 1757, 1773, 1774, 1778, 1793, 1801, 1809, 1816, 1817, 1818, 1819, 1820, 1821, 1822, 1829, 1831, 1832, 1833, 1834, 1839, 1843, 1844, 1845, 1847, 1848, 1850, 1860, 1877, 1883, 1884, 1885, 1886, 1887, 1888, 1889, 1892, 1905, 1906, 1907, 1911, 1912, 1915, 1916, 1919, 1934, 1935, 1939, 1942, 1948, 1949, 1953, 1954, 1957, 1960, 1961, 1962, 1965, 1966, 1970, 1971, 1972, 1973, 1974, 1975, 1987, 1988, 2005, 2011, 2023, 2030, 2034, 2035, 2037, 2038, 2047, 2048, 2068, 2070, 2074, 2084, 2101, 2102, 2127, 2128, 2136, 2137, 2138, 2139, 2140, 2159, 2188, 2192, 2193, 2194, 2195, 2196, 2197, 2218, 2229, 2234, 2239, 2297, 2298, 2314, 2325, 2357, 2390, 2401, 2431, 2467, 2480, 2481, 2483, 2504, 2514, 2515, 2518, 2546, 2547, 2548, 2549, 2614, 2622, 2623, 2635, 2636, 2637, 2640, 2641, 2643, 2649, 2651, 2658, 2660, 2661, 2664, 2665, 2669, 2677, 2716, 2717, 2718, 2719, 2720, 2728, 2729, 2735, 2787, 2848, 2858, 2859, 2865, 2870, 2880, 2884, 2885, 2891, 2892, 2894, 2895, 2897, 2929, 2965, 2985, 3003, 3016, 3021, 3024, 3025, 3026, 3027, 3028, 3030, 3042, 3046, 3048, 3049, 3051, 3052, 3054, 3057, 3059, 3060, 3077, 3092, 3093, 3107, 3111, 3112, 3113, 3114, 3158, 3159, 3160, 3161, 3162, 3170, 3197, 3206, 3207, 3208, 3228, 3231, 3251, 3256, 3257, 3258, 3262, 3263, 3267, 3285, 3306, 3312, 3331, 3344])
    import math
    import re
    names = conn.execute("SELECT id, name, aliases FROM esg.companies").fetchall()
    cname = {n["id"]: n["name"] for n in names}
    have = {r["report_id"]: r["company_id"] for r in public}
    counts = collections.Counter(r["report_id"] for r in public)
    title = {r["id"]: (r["title"], r["file_name"], r["fiscal_year"]) for r in conn.execute("SELECT id, title, file_name, fiscal_year FROM esg.reports").fetchall()}
    tok = re.compile(r"\b[A-Z][A-Za-z]+(?:[&'’.-][A-Za-z]+)*\b|\b[A-Z][A-Z&0-9]{1,6}\b")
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
        if rid not in SEEN and mine and mine[0] > 0 and best[0][2] >= 1.25 * best[mine[0]][2] and best[0][2] >= 0.5 * pages:
            shown += 1
            print(f"N {cname[have[rid]][:30]}|fy{title[rid][2]}|r{rid}|n{counts[rid]}|p{pages}|{', '.join(f'{b[1]}:{b[2]:.0f}' for b in best[:6])}|{(title[rid][0] or '')[:36]}")
    print("shown", shown, "of", len(ids), f"{time.time() - t0:.0f}s")
conn.close()
