"""Scratch: what the new checks would do on the live database. Reads only."""
import collections
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from greenorb_worker import db
from greenorb_worker.audit import settle
from greenorb_worker.directory import aliases_of
from greenorb_worker import evidence as ev
from greenorb_worker.columns import years_in
from greenorb_worker.evidence import look


def shape(r, text):
    """The years of the headings above a figure and the cells of its row: numbers only."""
    lines = ev.clean_lines(text) if hasattr(ev, "clean_lines") else text.split("\n")
    quote, raw = r["quote"] or "", str(r["raw_value"] or "").strip()
    i = ev.find_row(lines, quote, raw)
    if i is None:
        return "not found"
    table = r["method"] in ("table", "table+llm") and " | " in quote
    parts = quote.split(" | ")
    line_row = ev.row_in_line(lines[i], raw)
    cells, spots = ev._row_cells(lines, i, raw, table, parts, line_row)
    spot = ev._stand(lines, i, raw, table, parts, line_row, int(r["fiscal_year"]))
    heads = [(i - u, years_in(lines[u])) for u in range(i - 1, max(-1, i - 46), -1) if len(set(years_in(lines[u]))) >= 2][:2]
    one = [(i - u, years_in(lines[u])) for u in range(i - 1, max(-1, i - 25), -1) if len(set(years_in(lines[u]))) == 1][:2]
    return f"{spot.kind if spot else None}|cells {' '.join(cells)[:90]}|at {spots}|line {len(line_row[1]) if line_row else None}|{heads}|{one}"

def once_more(r, text):
    """The other reader again, with what an eye would set aside: percentages, the numbers of notes, a heading on two lines,
    a number printed twice. True when a heading (or, for a lone figure, the nearest year) puts it under its stored year."""
    lines = text.split("\n")
    raw = str(r["raw_value"] or "").strip()
    q = (r["quote"] or "")
    words = {w for w in _re.findall(r"[a-z]{3,}", q.lower())}
    nums = set(_re.findall(r"\d[\d.,]*\d", q))
    year = int(r["fiscal_year"])
    ranked = sorted(((len(words & set(_re.findall(r"[a-z]{3,}", l.lower()))) + 2 * len(nums & set(_re.findall(r"\d[\d.,]*\d", l))), -i) for i, l in enumerate(lines) if raw and raw in l), reverse=True)
    if not ranked:
        return "no line"
    i = -ranked[0][1]
    toks = _re.sub(r"(?<=\d)(?=[A-Za-z]{3,})|(?<=[a-z)])(?=\d{1,3}(?:,\d{3})+)", " ", lines[i]).split()
    strip = lambda t: _re.sub(r"[*†‡#^§]+$", "", t.strip("();:"))
    spots = [k for k, t in enumerate(toks) if strip(t).rstrip("%") == strip(raw).rstrip("%")]
    if not spots:
        return "glued"
    verdicts = []
    for at in spots:
        a = b = at
        while a and CELL.match(toks[a - 1]) and not (_re.fullmatch(r"\d", strip(toks[a - 1])) and a >= 2 and _re.search(r"scope|and|&|\+|,$|category", toks[a - 2], _re.I)):
            a -= 1
        while b + 1 < len(toks) and CELL.match(toks[b + 1]):
            b += 1
        run = list(range(a, b + 1))
        plain = [k for k in run if k == at or not toks[k].endswith(("%", "%)"))]
        small = lambda k: _re.fullmatch(r"\(?\d{1,2}(?:,\d{1,2})*\)?", toks[k]) is not None and k != at
        options = [run, plain]
        big = [k for k in plain if len(_re.sub(r"\D", "", toks[k])) >= 3]
        if len(big) >= 1 and at in big:
            cut = plain[:]
            while cut and small(cut[0]):
                cut = cut[1:]
            options.append(cut)
            cut2 = cut[:]
            while cut2 and small(cut2[-1]):
                cut2 = cut2[:-1]
            options += [cut2, [k for k in plain if not small(k)]]
        options = [o for o in options if at in o]
        if any(len(o) == 1 for o in options[1:2]):
            own = {y for y in years_plain(lines[i]) if 1990 <= y <= 2030}
            if own == {year}:
                return "ok"
            for u in range(i - 1, max(-1, i - 13), -1):
                ys = {y for y in years_plain(lines[u]) if 1990 <= y <= 2026}
                if ys:
                    verdicts.append("ok" if ys == {year} else f"lone:{sorted(ys)[:4]}")
                    break
            else:
                verdicts.append("lone:none")
            continue
        heads = []
        for u in range(i - 1, max(-1, i - 46), -1):
            ys = years_plain(lines[u])
            if len(set(ys)) >= 2:
                heads.append((u, ys))
                for v in (u - 1, u - 2, u + 1):
                    if 0 <= v < i and v != u and (more := years_plain(lines[v])) and not set(more) & set(ys):
                        heads.append((u, sorted(ys + more, reverse=ys[0] > ys[-1])))
            if len(heads) >= 6:
                break
        got = None
        for u, ys in heads:
            for o in options:
                if len(ys) == len(o):
                    got = "ok" if ys[o.index(at)] == year else f"year:{ys[o.index(at)]}"
                    break
                if len(ys) == 2 * len(o) and ys[:len(o)] == ys[len(o):]:
                    got = "ok" if ys[o.index(at)] == year else f"year:{ys[o.index(at)]}"
                    break
            if got:
                break
        verdicts.append(got or f"no count {[len(o) for o in options][:3]} {[len(y) for _, y in heads][:3]}")
    return "ok" if "ok" in verdicts else verdicts[0]


SH = {"ghg_scope1": "S1", "ghg_scope2": "S2", "ghg_scope2_location": "S2L", "ghg_scope2_market": "S2M", "ghg_scope3": "S3", "ghg_scope12_total": "S12",
      "energy_total": "EN", "energy_renewable_pct": "RE", "electricity_renewable_pct": "REL", "water_withdrawal": "WW", "water_consumption": "WC", "waste_generated": "WS"}
part = sys.argv[1] if len(sys.argv) > 1 else "audit"
import re as _re
YR = _re.compile(r"(?<![\d.,/])(?:(?:FY|CY|RY|PY)\s?'?-?\s?)?((?:19|20)\d\d)(?:\s?[-–/]\s?((?:20)?\d\d)(?!\d))?(?!\d|[.,]\d)|\b(?:FY|CY|RY|F|Y)\s?'?-?(\d\d)(?:\s?[-–/]\s?(\d\d))?(?!\d|[.,]\d)", _re.I)


def years_plain(line):
    out = []
    for m in YR.finditer(line):
        if m.group(1):
            y = int(m.group(2)) if m.group(2) else int(m.group(1))
            y = y if y >= 1900 else 2000 + y
            y = y if abs(y - int(m.group(1))) <= 1 else int(m.group(1))
        else:
            y = 2000 + int(m.group(4) or m.group(3))
        out.append(y)
    return out


CELL = _re.compile(r"^\(?[-–]?[$€£₹]?\d[\d.,'’]*\)?[%*†‡#^§]*$|^[-–—]$|^(?:n/?a|n\.a\.?|nil|nr|na)$", _re.I)


def other_reader(r, text):
    """A second way to find the year, written apart from the product's: the nearest line above with as many years as the row has cells."""
    lines = text.split("\n")
    raw = str(r["raw_value"] or "").strip()
    q = (r["quote"] or "")
    words = {w for w in _re.findall(r"[a-z]{3,}", q.lower())}
    nums = set(_re.findall(r"\d[\d.,]*\d", q))
    best, score = None, -1
    for i, l in enumerate(lines):
        if raw and raw in l:
            s = len(words & set(_re.findall(r"[a-z]{3,}", l.lower()))) + 2 * len(nums & set(_re.findall(r"\d[\d.,]*\d", l)))
            if s > score:
                best, score = i, s
    if best is None:
        return "NOLINE", None, None
    toks = lines[best].split()
    strip = lambda t: _re.sub(r"[*†‡#^§]+$", "", t.strip("();:"))
    at = next((k for k, t in enumerate(toks) if strip(t) == strip(raw) or strip(t).rstrip("%") == strip(raw).rstrip("%")), None)
    if at is None:
        return "GLUED", None, None
    a = b = at
    while a and CELL.match(toks[a - 1]) and not (_re.fullmatch(r"\d", strip(toks[a - 1])) and a >= 2 and _re.search(r"scope|and|&|\+|,$|category", toks[a - 2], _re.I)):
        a -= 1
    while b + 1 < len(toks) and CELL.match(toks[b + 1]):
        b += 1
    n, k = b - a + 1, at - a
    if n == 1:
        near = [set(years_plain(lines[u])) for u in range(max(0, best - 12), best + 1)]
        ys = {y for s_ in near for y in s_ if 1990 <= y <= 2026}
        return ("ONE", ys, n)
    skipped = 0
    for u in range(best - 1, max(-1, best - 46), -1):
        ys = years_plain(lines[u])
        if len(set(ys)) >= 2:
            if len(ys) == n:
                return ("OK" if ys[k] == int(r["fiscal_year"]) else "YEAR", ys[k], skipped)
            extra = n - len(ys)
            if extra > 0:                       # changes or notes behind the years
                left, right = ys[k] if k < len(ys) else None, ys[k - extra] if k >= extra else None
                if left == right == int(r["fiscal_year"]):
                    return ("OK", left, skipped)
                if skipped == 0 and int(r["fiscal_year"]) not in (left, right):
                    return ("YEAR?", (left, right), skipped)
            skipped += 1
    return ("NOHEAD" if not skipped else "NOCOUNT", None, skipped)


NAMED = _re.compile(r"(?:[A-Z][\w&.'’-]*[ ]){1,4}(?:Limited|Ltd|Inc|Corporation|Corp|Group|Company|Bank|plc|PLC|AG|N\.V|S\.A|SE|ASA|AB|Holdings|Industries)\b")
DANGER = _re.compile(r"\b(?:reductions?|reducing|reduced|savings?|saved|avoid\w*|offsets?|offsetting|credits?|removals?|remov\w+|sequest\w*|targets?|goals?|objectives?|planned|forecast\w*|project(?:ed|ions?)|expected|budget\w*|"
                     r"scenarios?|pro\s?forma|simulat\w+|estimat\w+|cumulative|accumulated|averages?|quarter\w*|months?|half[\s-]year|h[12]|q[1-4]|samples?|pilot|selected|examples?|case\s+stud\w+|of\s+which|"
                     r"financed|portfolio|clients?|customers?|tenants?|suppliers?|contractors?|investees?|peers?|benchmark\w*|industry|sector|competitors?|products?|lifecycle|life\s+cycle|"
                     r"intensit\w+|per\s+(?:tonne|ton|unit|employee|fte|million|m2|sqm|capita|square|\w+\s+of)|ratio|rate|biogenic|outside\s+of\s+scopes?|out\s+of\s+scopes?)\b", _re.I)


def words_around(r, text):
    """What stands above a figure that could make it something else, if its own label does not say so: for reading by eye."""
    lines = text.split("\n")
    raw = str(r["raw_value"] or "").strip()
    i = ev.find_row(lines, r["quote"] or "", raw)
    if i is None:
        return None
    label = ((r["quote"] or "").split(" | ")[0] + " " + lines[i]).lower()
    out, seen_rows = [], 0
    for u in range(i - 1, max(-1, i - 9), -1):
        hits = [m.group(0) for m in DANGER.finditer(lines[u]) if m.group(0).lower() not in label]
        if hits and len(lines[u].split()) <= 22:
            out.append((i - u, hits[0].lower(), " ".join(lines[u].split())[:86]))
        if len(set(years_plain(lines[u]))) >= 2:
            break
    if i + 1 < len(lines):
        for d in range(i + 1, min(len(lines), i + 3)):
            hits = [m.group(0) for m in _re.finditer(r"\b(?:reductions?|savings?|avoided|offsets?|total\s+reduction)\b", lines[d], _re.I) if m.group(0).lower() not in label]
            if hits and len(lines[d].split()) <= 16:
                out.append((i - d, hits[0].lower(), " ".join(lines[d].split())[:86]))
    return out[:2]


import re
FORM = re.compile(r"break\s*-?\s*up|\(?\s*A\s*\+\s*B|total\s+volume\s+of\s+water|\(\s*i\s*\+\s*ii|gross\s+(?:scope\s*[123]\s+ghg|location-based\s+scope|market-based\s+scope)|total\s+gross\s+indirect", re.I)
groups_kept = {}
UNITS = {}
SEEN = {}


def confirmed(r, rs, holds):
    """By what a figure that passes is confirmed besides its own page."""
    label = (r["quote"] or "").split(" | ")[0]
    say = []
    if r["method"] == "xbrl" or r.get("verified"):
        say.append("filed")
    if FORM.search(label):
        say.append("form")
    if any(o["id"] not in holds and o["report_id"] != r["report_id"] and o["metric"].split("_")[:2] == r["metric"].split("_")[:2] and o["fiscal_year"] == r["fiscal_year"]
           and (o.get("report_year") or 0) != (r.get("report_year") or 0) and abs(float(o["value"]) - float(r["value"])) <= 0.005 * max(abs(float(r["value"])), 1e-9) for o in rs):
        say.append("twin")
    return "+".join(say)
conn = db.connect(os.environ["DATABASE_URL"])
print("TLS", conn.pgconn.ssl_in_use, conn.info.get_parameters().get("sslmode"), conn.execute("SELECT 1 AS one").fetchone())
t0 = time.time()
from greenorb_worker import directory
from greenorb_worker import owner as OW
ALL = db.audit_rows(conn)
TRADE = {"ship": r"vessels?|seafarers?|bunker(?:ing)?|dry[- ]?dock\w*|tonne-?mile", "bank": r"branches|loans?|lending|mortgages?|depositors?|atms?|financed emissions", "insure": r"policyholders?|underwriting|insureds?|premiums?",
         "pharma": r"patients?|clinical|medicines?|plasma|drugs?|vaccines?|apis?", "oil": r"barrels?|refiner(?:y|ies)|lng|flaring|crude|upstream|boe", "cement": r"clinker|cement(?:itious)?|kilns?", "steel": r"steel|blast furnaces?|smelters?|aluminium|aluminum",
         "mine": r"tailings|ores?|mines?|mining", "power": r"turbines?|substations?|megawatts?|mw|nuclear|power plants?|transmission|grid losses", "retail": r"stores?|supermarkets?|shoppers?|merchandise", "estate": r"tenants?|gfa|landlords?|leas(?:ed|ing) area|buildings",
         "hotel": r"guests?|hotels?|rooms?|occupied room", "air": r"aircraft|jet fuel|passengers?|flights?|airports?", "tech": r"data cent(?:er|re)s?|cloud|software|semiconductors?|wafers?|chips?", "car": r"vehicles? produced|automobiles?|dealers?|batter(?:y|ies)|cars?|tyres?|tires?",
         "food": r"beverages?|sugar|dairy|cocoa|farmers?|crops?|breweries|beer|hectolit\w+", "chem": r"chemicals?|polymers?|fertili[sz]ers?|ammonia|resins?", "cloth": r"garments?|cotton|yarn|fabrics?|footwear|leather", "phone": r"subscribers?|base stations?|data traffic|network",
         "paper": r"pulp|paper mills?|timber|forestry", "build": r"construction sites?|concrete|contractors?|housing units"}
TRADE = {k: _re.compile(rf"\b(?:{v})\b", _re.I) for k, v in TRADE.items()}
COUNTS = {}
print("ROWS", len(ALL), f"{time.time() - t0:.0f}s")
companies = {c["id"]: c for c in conn.execute("SELECT id, name, country, hq_city, hq_state, sector, aliases FROM esg.companies").fetchall()}
DIRECTORY = [(c["name"], OW.core(c["name"])) for c in companies.values()]
todo = directory.plan(list(companies.values()))
into = {dup: keep for keep, _, dup, _ in todo["merge"]}
moves = {rid: to for rid, _, to, _ in directory.reports_to_move(conn)}
print("DIRECTORY", {k: len(v) for k, v in todo.items()}, "reports to move", len(moves))
country = {cid: new for cid, _, _, new in todo["country"]}
sector = {cid: new for cid, _, new in todo["sector"]}
have = {}
for r in ALL:
    have.setdefault(r["company_id"], set()).add(r["report_id"])
for r in ALL:
    r["was"] = r["company_id"]
    cid = moves.get(r["report_id"], r["company_id"])
    cid = into.get(cid, cid)
    if cid != r["company_id"]:
        c = companies[cid]
        r.update(company_id=cid, name=c["name"], sector=c["sector"], country=c["country"], aliases=c["aliases"])
    r["country"], r["sector"] = country.get(cid, r["country"]), r["sector"] or sector.get(cid)
rows_of = {}
for r in ALL:
    rows_of.setdefault(r["company_id"], []).append(r)
ids = sorted(rows_of)
n = collections.Counter()
rules = collections.Counter()
keep, lost, lines, special = [], [], [], {}
cov = {"before": set(), "after": set()}
for i in range(0, len(ids), 80):
    rows = [r for c in ids[i:i + 80] for r in sorted(rows_of[c], key=lambda r: (r["metric"], r["fiscal_year"], r["id"]))]
    texts = db.page_texts(conn, {(r["report_id"], r["page"]) for r in rows if r["report_id"] and r["page"]})
    for (_r, _p), _t in texts.items():
        _n, _pages = COUNTS.get(_r, ({}, 0))
        for _k, _pat in TRADE.items():
            _n[_k] = _n.get(_k, 0) + len(_pat.findall(_t or ""))
        COUNTS[_r] = (_n, _pages + 1)
    n["chars"] += sum(map(len, texts.values()))
    mis = db.misfiled_reports(rows)
    by = {}
    for r in rows:
        by.setdefault(r["company_id"], []).append(r)
    PAGES_OF = {}
    for (rid_, pg_), t_ in texts.items():
        PAGES_OF.setdefault(rid_, []).append(t_)
    for cid, rs in by.items():
        seen = {}

        def look_at(r):
            seen[(r["id"], float(r["value"]))] = k = look(r, texts.get((r["report_id"], r["page"]), ""), company=rs[0]["name"], aliases=[*(rs[0].get('aliases') or []), *aliases_of(rs[0]['name'])], doc_year=r.get("report_year"))
            return k
        done = settle(rs, sector=rs[0]["sector"], name=rs[0]["name"], country=rs[0]["country"], look_at=look_at, misfiled={k: o.reason() for k, o in mis.items()})
        checks, fixes, renamed = done.holds, done.values, done.metrics
        # A second run on what the first one leaves must change nothing.
        after = [dict(r) for r in rs]
        for r in after:
            if r["id"] in fixes:
                r["value"] = fixes[r["id"]][0]
            r["metric"] = renamed.get(r["id"], r["metric"])
            if r["id"] in done.years:
                r["fiscal_year"], r["period_label"] = done.years[r["id"]], f"FY{done.years[r['id']]} ({'report year' if r['id'] in done.dated else 'its column heading'})"
            r["report_year"] = done.reports.get(r["report_id"], r["report_year"])
            r["held_reason"] = checks[r["id"]][1] if r["id"] in checks else None
        if after:
            two = settle(after, sector=rs[0]["sector"], name=rs[0]["name"], country=rs[0]["country"], misfiled={k: o.reason() for k, o in mis.items()},
                         look_at=lambda r: look(r, texts.get((r["report_id"], r["page"]), ""), company=rs[0]["name"], aliases=[*(rs[0].get('aliases') or []), *aliases_of(rs[0]['name'])], doc_year=r.get("report_year")))
            for r in after:
                new = two.holds.get(r["id"], (None, None))[1]
                if (new is None) != (r["held_reason"] is None) or r["id"] in two.values or r["id"] in two.metrics or r["id"] in two.years:
                    n["second pass"] += 1
                    lines.append(f"2 {rs[0]['name'][:22]}|{SH.get(r['metric'], r['metric'])}|{r['fiscal_year']}|{r['raw_value']}|{(r['held_reason'] or 'public')[:70]} -> {(new or 'public')[:90]}|{two.values.get(r['id'], '')}|{two.metrics.get(r['id'], '')}|{two.years.get(r['id'], '')}")
                elif new != r["held_reason"]:
                    n["second pass, other words"] += 1
            for rid, y in two.reports.items():
                n["second pass report years"] += 1
        for rid, y in done.reports.items():
            lines.append(f"Y r{rid} {rs[0]['name'][:24]} noted {next(r['report_year'] for r in rs if r['report_id'] == rid)} covers {y}")
        for r in rs:
            if r["id"] in done.years:
                n["years moved"] += 1
                lines.append(f"M {rs[0]['name'][:24]}|{SH.get(r['metric'], r['metric'])}|{r['fiscal_year']}->{done.years[r['id']]}|r{r['report_id']}:{r['page']}|{r['raw_value']}|{r['period_label']}|{(r['quote'] or '')[:90]}")
                r["fiscal_year"] = done.years[r["id"]]
            if r["metric"] == "energy_renewable_pct":
                c = checks.get(r["id"])
                lines.append(f"R {'-' if c else 'OK'}|{SH.get(renamed.get(r['id'], r['metric']))}|{rs[0]['name'][:22]}|{r['fiscal_year']}|r{r['report_id']}:{r['page']}|{r['method'][:6]}|{r['raw_value']}|{(r['quote'] or '').split(' | ')[0][:90]}|{(c[0] + ': ' + c[1][:110]) if c else ''}")
            if r["id"] in renamed:
                n["renamed " + r["metric"] + ">" + renamed[r["id"]]] += 1
                r["metric"] = renamed[r["id"]]
        for rid_ in sorted({r["report_id"] for r in rs if r["id"] not in checks}):
            o = OW.whose(rs[0]["name"], PAGES_OF.get(rid_, []), DIRECTORY, aliases=[*(rs[0].get("aliases") or []), *aliases_of(rs[0]["name"])])
            full_ = [OW.plain(t) for t in PAGES_OF.get(rid_, [])]
            mine_ = OW.core(rs[0]["name"])
            others_ = {}
            for nm, c in DIRECTORY:
                if len(c.strip()) >= 5 and c != mine_ and c.strip() not in mine_ and mine_.strip() not in c and c.strip().replace(" ", "-") not in OW._ORDINARY and not (len(c.split()) == 1 and c.strip() in OW.GENERIC):
                    k_ = sum(1 for p_ in full_ if c in p_)
                    if k_:
                        others_[nm] = k_
            n["reports shown"] += 1
            top = sorted(others_.items(), key=lambda kv: -kv[1])[:4]
            named_ = collections.Counter(" ".join(m_.group(0).split())[:44] for t in PAGES_OF.get(rid_, []) for m_ in NAMED.finditer(t))
            heads_ = [h_[:60] for h_, _n in OW.running_heads(PAGES_OF.get(rid_, []), 0.34)[:2]]
            edge = " / ".join(heads_) or " … ".join(" ".join(x.split())[:58] for x in ([y for y in (PAGES_OF.get(rid_) or [""])[0].split("\n") if len(y.split()) >= 2][:1] + [y for y in (PAGES_OF.get(rid_) or [""])[0].split("\n") if len(y.split()) >= 2][-1:]))
            if True:
                lines.append(f"P {rid_}|{rs[0]['name'][:30]}|own {o.own}+{o.weak}/{len(full_)}|{'; '.join(f'{a} {b}' for a, b in named_.most_common(3))}|{edge}")
            if not o.own or (top and top[0][1] >= max(2, o.own)) or len(others_) >= 4:
                lines.append(f"O {rid_}|{rs[0]['name'][:26]}|own {o.own}+{o.weak}/{len(full_)}|{len(others_)} others|{', '.join(f'{a[:22]} {b}' for a, b in top)}|{'moved' if rid_ in moves else ''}|{edge}")
        parts_ = [o for o in rs if o["id"] in checks and checks[o["id"]][0] == "label"]
        for r in rs:
            if r["id"] in checks or r["metric"] not in SH:
                continue
            v_ = float(fixes[r["id"]][0] if r["id"] in fixes else r["value"])
            for o in parts_:
                if o["fiscal_year"] == r["fiscal_year"] and (o["report_id"], o["page"]) != (r["report_id"], r["page"]) and o["metric"].split("_")[:2] == r["metric"].split("_")[:2] and v_ and abs(float(o["value"]) - v_) <= 0.0005 * abs(v_) and len(str(r["raw_value"]).replace(",", "").replace(".", "").strip("0")) >= 3:
                    n["a part elsewhere"] += 1
                    lines.append(f"Q {rs[0]['name'][:18]}|{SH[r['metric']]}|{r['fiscal_year']}|{r['report_id']}:{r['page']}|{r['raw_value']}|{(r['quote'] or '').split(' | ')[0][-50:]}|{o['report_id']}:{o['page']}|{(o['quote'] or '').split(' | ')[0][-50:]}|{checks[o['id']][1][:90]}")
                    break
        told_ = set()
        for r in rs:
            if r["id"] in checks or r["metric"] not in SH or " | " in (r["quote"] or "") and r["method"] in ("table", "table+llm"):
                continue
            t_ = " ".join((texts.get((r["report_id"], r["page"]), "") or "").split())
            raw_ = str(r["raw_value"] or "").strip()
            q_ = " ".join((r["quote"] or "").split())
            i_ = t_.find(q_[:60]) if len(q_) > 30 else -1
            j_ = t_.find(raw_, i_ if i_ >= 0 else 0)
            if j_ < 0 or (r["metric"], r["report_id"], r["page"], raw_) in told_:
                continue
            told_.add((r["metric"], r["report_id"], r["page"], raw_))
            n["read from sentences"] += 1
            lines.append(f"S {rs[0]['name'][:16]}|{SH[r['metric']]}|{r['fiscal_year']}|{r['report_id']}:{r['page']}|{confirmed(r, rs, checks)}|{t_[max(0, j_ - 125): j_]}[[{raw_}]]{t_[j_ + len(raw_): j_ + len(raw_) + 45]}")
        groups = collections.OrderedDict()
        for r in rs:
            was, now = r["held_reason"] is None, r["id"] not in checks
            n["rows"] += 1
            if was:
                cov["before"].add((cid, r["metric"], r["fiscal_year"]))
            if now:
                cov["after"].add((cid, r["metric"], r["fiscal_year"]))
            n["public before"] += was
            n["public after"] += now
            if not now and checks[r["id"]][0] == "unproven" and "column could not be counted" in checks[r["id"]][1]:
                lines.append(f"Z {r['id']}|{rs[0]['name'][:18]}|{SH.get(r['metric'], r['metric'])}|{r['fiscal_year']}|r{r['report_id']}:{r['page']}|{shape(r, texts.get((r['report_id'], r['page']), ''))}")
            if was and not now and checks[r["id"]][0] == "unproven":
                lost.append(r["id"])
                k = seen.get((r["id"], float(r["value"])))
                if k:
                    bits = [f"L:{','.join(k.left[:6]) or k.why.get('label', '')[:50]}" if k.label != "total" else "", f"W:{k.why.get('whole', '')[:60]}" if not k.whole else "",
                            f"U:{k.unit} {k.why.get('unit', '')[:60]}" if k.unit not in ("row", "caption", "page") else "", f"Y:{k.year} {k.why.get('year', '')[:70]}" if k.year not in ("heading", "nearby", "relative") else ""]
                    lines.append(f"U {r['id']} " + " ; ".join(b for b in bits if b))
            if now and (k := seen.get((r["id"], float(r["value"])))) and "text" in k.why:
                lines.append(f"B {r['id']}|{rs[0]['name'][:20]}|{SH.get(r['metric'], r['metric'])}|{r['fiscal_year']}|r{r['report_id']}:{r['page']}|{r['raw_value']}|{(r['quote'] or '').split(' | ')[0][-150:]}")
            if now and (r["metric"].startswith("intensity") or r["metric"] in ("revenue", "employees_total")):
                special.setdefault((r["metric"], rs[0]["name"][:24], r["report_id"], r["page"], (r["quote"] or "")[:75]), []).append(f"{str(r['fiscal_year'])[2:]}={r['raw_value']}→{float(r['value']):.5g}")
            if now:
                kk = seen.get((r["id"], float(r["value"])))
                SEEN[r["id"]] = f"{kk.seen or '-'}/{kk.year}" if kk else "-"
                if kk and r["metric"] in SH:
                    o = other_reader(r, texts.get((r["report_id"], r["page"]), ""))
                    n["other reader " + o[0] + ("" if o[0] != "ONE" else " same" if o[1] == {int(r["fiscal_year"])} else " several" if int(r["fiscal_year"]) in o[1] else " none" if not o[1] else " another")] += 1
                    if o[0] != "OK" and not (o[0] == "ONE" and o[1] == {int(r["fiscal_year"])}) and not confirmed(r, rs, checks):
                        two = once_more(r, texts.get((r["report_id"], r["page"]), ""))
                        n["other reader, second look " + ("ok" if two == "ok" else two.split(":")[0][:8])] += 1
                        if two != "ok":
                            lines.append(f"W {two[:34]}|{rs[0]['name'][:18]}|{SH.get(r['metric'], r['metric'])}|{r['fiscal_year']}|{r['report_id']}:{r['page']}|{r['raw_value']}|{kk.seen}|{kk.unit}|{(r['method'] or '')[:5]}|{float(fixes[r['id']][0] if r['id'] in fixes else r['value']):.6g}")
                    if o[0] in ("YEAR", "YEAR?") or (o[0] == "ONE" and o[1] and int(r["fiscal_year"]) not in o[1]):
                        lines.append(f"X {o[0]}|{rs[0]['name'][:20]}|{SH.get(r['metric'], r['metric'])}|{r['fiscal_year']}|r{r['report_id']}:{r['page']}|{r['raw_value']}|{str(o[1])[:40]}|{o[2]}|{kk.seen}/{kk.year}|{confirmed(r, rs, checks)}")
                if kk and r["metric"] in SH and (r["report_id"], r["page"], r["metric"], (r["quote"] or "")[:80]) not in groups_kept:
                    around = words_around(r, texts.get((r["report_id"], r["page"]), ""))
                    for d, word, line in (around or [])[:2]:
                        n["words around"] += 1
                        lines.append(f"T {word}|{d}|{SH[r['metric']]}|{rs[0]['name'][:18]}|{r['report_id']}:{r['page']}|{r['raw_value']}|{confirmed(r, rs, checks)}|{(r['quote'] or '').split(' | ')[0][-44:]}|{line}")
                UNITS[r["id"]] = (k.unit if (k := seen.get((r["id"], float(r["value"])))) else "-")
                groups_kept.setdefault((r["report_id"], r["page"], r["metric"], (r["quote"] or "")[:80]), []).append((r["id"], r["fiscal_year"], r["raw_value"], confirmed(r, rs, checks), rs[0]["name"], float(fixes[r["id"]][0] if r["id"] in fixes else r["value"])))
                keep.append(r["id"])
                n["company-metric-years after", ] += 0
            if r["id"] in fixes:
                k = seen.get((r["id"], float(r["value"])))
                lines.append(f"F {rs[0]['name'][:24]}|{SH.get(r['metric'], r['metric'])}|{r['fiscal_year']}|r{r['report_id']}:{r['page']}|{r['method'][:7]}|{r['raw_value']}|{r['raw_unit']}|{float(r['value']):.6g}->{fixes[r['id']][0]:.6g}|{(k.why.get('unit') or '')[:60] if k else ''}|{(r['quote'] or '').split(' | ')[0][:50]}")
            if r["id"] in checks:
                rules[checks[r["id"]][0]] += 1
            if was != now:
                rule = checks[r["id"]][0] if not now else "released"
                n[("new " if not now else "") + rule] += 1
                groups.setdefault((rule, r["report_id"], r["page"], r["metric"], (r["quote"] or "")[:70]), []).append(r)
        for (rule, rid, page, metric, q), xs in groups.items():
            if rule == "owner":
                continue
            r = xs[0]
            k = seen.get((r["id"], float(r["value"])))
            why = checks[r["id"]][1] if r["id"] in checks else ""
            qn = ("L" if "label" in why else "") + ("U" if "unit" in why else "") + ("Y" if "year" in why or "heading" in why or "column" in why else "") if rule == "unproven" else ""
            tail = f"{','.join(k.left[:5]) or (k.why.get('whole') or k.why.get('label') or '')[:60] if k else ''}|{k.unit if k else ''}{':' + k.why['unit'][-40:] if k and 'unit' in k.why else ''}|{k.year if k else ''}{':' + str(k.fiscal_year) if k and k.fiscal_year else ''}" if rule in ("unproven", "released", "label") else why[:260]
            if rule == "label" and tail.startswith("|"):
                tail = why[:200] + tail
            lines.append(f"H {rule[:8]}{'/' + qn if qn else ''}|{rs[0]['name'][:22]}|{SH.get(metric, metric)}|r{rid}:{page}|{','.join(str(x['fiscal_year'])[2:] for x in xs[:5])}|{' '.join(format(float(x['value']), '.5g') for x in xs[:4])}|{r['raw_value']}|{r['raw_unit'] or ''}|{(r['quote'] or '').split(' | ')[0][:80] if ' | ' in (r['quote'] or '') else '~' + (r['quote'] or '')[:80]}|{tail}")
KEPT = set(keep)
_public_of = collections.Counter(r["report_id"] for r in ALL if r["id"] in KEPT)
for _rid, (_n, _pages) in sorted(COUNTS.items()):
    _c = companies.get(next((r["company_id"] for r in ALL if r["report_id"] == _rid), None))
    if not _c:
        continue
    print(f"O {_rid}|{_c['name'][:40]}|{_c['sector'] or sector.get(_c['id'])}|{_c['country']}|{_public_of[_rid]}|" + " ".join(f"{k}:{v}" for k, v in sorted(_n.items(), key=lambda kv: -kv[1])[:4] if v) + f"|{_pages}")
gained = {}
for r in ALL:
    if r["report_id"] in moves and r["id"] in KEPT:
        gained[r["report_id"]] = gained.get(r["report_id"], 0) + 1
print("MOVED reports with figures shown", len(gained), "figures", sum(gained.values()), "companies", len({moves[k] for k in gained}))
for k, v in cov.items():
    print("COV", k, "company-metric-years", len(v), "companies", len({c for c, _, _ in v}), "with scope 1 or 1+2", len({c for c, m, _ in v if m in ("ghg_scope1", "ghg_scope12_total")}), dict(collections.Counter(SH.get(m, m) for _, m, _ in v).most_common(12)))
for k, v in sorted(n.items(), key=str):
    print("N", k, v)
print("RULES", dict(rules), f"{time.time() - t0:.0f}s")
for x in lines:
    print(x)
for (m, c, rid, pg, q), v in sorted(special.items()):
    print(f"I {m.replace('intensity_', 'i_')}|{c}|r{rid}:{pg}|{' '.join(v)}|{q}")
# An own row is as good as its best-confirmed figure: they stand in the same table.
review = []
for (rid, pg, m, q), xs in sorted(groups_kept.items(), key=lambda kv: str(kv[0])):
    how = max((x[3] for x in xs), key=len)
    print(f"G {rid}:{pg}|{SH.get(m, m)}|{','.join(str(x[1])[2:] for x in sorted(xs, key=lambda x: x[1]))}|{how}|{xs[0][4][:24]}|{q[:60]}|{' '.join(format(x[5], '.6g') for x in sorted(xs, key=lambda x: x[1]))} u:{UNITS.get(xs[0][0], '-')} r:{str(xs[0][2])[:16]} y:{','.join(sorted({SEEN.get(x[0], '-') for x in xs}))}")
    if not how:
        review.append(xs[0][0])
print("REVIEW groups", len(groups_kept), "not confirmed otherwise", len(review))
for i in range(0, len(review), 400):
    print("V", " ".join(map(str, review[i:i + 400])))
for i in range(0, len(lost), 400):
    print("L", " ".join(map(str, lost[i:i + 400])))
for i in range(0, len(keep), 400):
    print("K", " ".join(map(str, keep[i:i + 400])))
conn.close()
