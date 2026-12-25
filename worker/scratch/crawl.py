"""Scratch: open every page the public API serves for the copy, and look for errors and for what must not be public."""
import collections
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request

BASE = "http://localhost:5055/api"
BAD = re.compile(r"[A-Za-z]:\\\\Users|/Users/|prawa\b|held_reason|second_read|\"owner\"|\"error\":\"|stack|\"notes\":\"", re.I)
codes, leaks, slow, sizes = collections.Counter(), collections.Counter(), [], collections.Counter()


def get(path):
    t = time.time()
    try:
        with urllib.request.urlopen(BASE + path, timeout=60) as r:
            body, code = r.read().decode(), r.status
    except urllib.error.HTTPError as e:
        body, code = e.read().decode(), e.code
    kind = re.sub(r"/[^/?]*\d[^/?]*|(?<=/companies)/[^/?]+|\?.*", "/x", path)
    codes[(kind, code)] += 1
    sizes[kind] += len(body)
    if (took := time.time() - t) > 1.5:
        slow.append((round(took, 1), kind))
    for m in BAD.finditer(body):
        leaks[(kind, m.group(0)[:24])] += 1
    return json.loads(body) if body[:1] in "[{" else body


first = get("/companies?limit=100")
companies = list(first["data"])
for p in range(2, first["totalPages"] + 1):
    companies += get(f"/companies?limit=100&page={p}")["data"]
print("CRAWL companies listed", len(companies), "with a figure", sum(1 for c in companies if c.get("scope1") or c.get("scope2") or c.get("scope3") or c.get("latest_year")))
for path in ("/health", "/stats", "/globe", "/globe/places", "/benchmarks", "/products", "/flags", "/metrics", "/pipeline", "/companies/facets", "/companies/suggest?q=tata", "/sitemap.xml", "/reports", "/reports?limit=100", "/companies?sort=scope1&order=desc", "/companies?country=India&sector=Banks"):
    get(path)
reports = set()
values = collections.defaultdict(dict)
for c in companies:
    if not (c.get("report_count") or c.get("latest_year")):
        continue
    d = get(f"/companies/{c['slug']}")
    for r in d.get("reports") or []:
        reports.add(r["id"])
    for m in (d.get("metrics") or d.get("series") or []):
        if isinstance(m, dict) and m.get("metric"):
            values[c["slug"]][(m["metric"], m.get("fiscal_year"))] = m.get("value")
for i, rid in enumerate(sorted(reports)):
    d = get(f"/reports/{rid}")
    if i % 4 == 0:
        for page in sorted({m.get("page") for m in d.get("metrics") or [] if m.get("page")})[:1]:
            get(f"/reports/{rid}/pages/{page}")
print("CRAWL answers", {f"{k} {c}": n for (k, c), n in sorted(codes.items())})
print("CRAWL must not be public", dict(leaks) or "nothing")
print("CRAWL slower than 1.5 s", len(slow), sorted(slow)[-3:], "| kB per answer", {k: round(v / 1024 / max(1, sum(n for (kk, _), n in codes.items() if kk == k)), 1) for k, v in sizes.items()})
sys.exit(1 if any(c >= 500 for _, c in codes) else 0)
