"""Cross-checks of a company's stored figures against each other.

A figure read from one page can be wrong by a whole scale (a dropped "thousand", kilotonnes read as tonnes,
terajoules as megawatt-hours) and still look fine on its own. Set beside the same company's other years it
does not: 2,260 t of Scope 1 between years of 2,350,000 t is a misreading, not a change. This module finds
such figures so they can be held back from public pages until the report is read again or a reviewer
verifies them. A hold never changes or deletes a figure, and a verified figure is never held.

Two checks, both on public figures only:

  series         Within one metric, the years that agree with each other (within a factor of 8) form the
                 company's level. A figure 8 times or more away from it is held. When two groups of years
                 disagree and neither is larger, every figure of the series is held: showing either could
                 be showing the wrong one.
  total_vs_parts A Scope 1 + 2 total more than 1.5 times away from the sum of that year's Scope 1 and
                 Scope 2 is held; the sum of the parts is shown in its place.
  sector         Own-operations emissions no bank, insurer or software firm has: the largest banks in the
                 world report well under 0.2 Mt of Scope 1. A figure above the ceiling is financed emissions,
                 kilograms, or another company's number.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from statistics import median

FACTOR = 8.0                 # figures of one company and metric within this factor of each other agree
PAIR_FACTOR, PAIR_FLOOR = 50.0, 10_000.0    # two lone years this far apart, at this size, cannot both be right
SERIES_FLOOR = 1_000.0       # below this, a company's small totals do swing several-fold from year to year
TOTAL_FACTOR = 1.5

# "both": hold figures far above or far below the level. "high": hold only figures far above it, because a
# fall is real for these (market-based Scope 2 drops to almost nothing when certificates are bought).
SERIES_METRICS = {
    "ghg_scope1": "both", "ghg_scope2_location": "both", "ghg_scope12_total": "both", "energy_total": "both",
    "water_withdrawal": "both", "water_consumption": "both", "waste_generated": "both", "revenue": "both",
    "employees_total": "both", "ghg_scope2": "high", "ghg_scope2_market": "high",
}
SCOPE2 = ("ghg_scope2_market", "ghg_scope2_location", "ghg_scope2")

# Sectors that run offices and data centres, not furnaces, and the most their own operations emit (tCO2e).
OFFICE_SECTORS = re.compile(r"bank|financ|insur|asset\s+manag|capital\s+markets|software|it\s+services|information\s+technology", re.I)
OFFICE_CEILING = {"ghg_scope1": 1_000_000, "ghg_scope2": 3_000_000, "ghg_scope2_location": 3_000_000,
                  "ghg_scope2_market": 3_000_000, "ghg_scope12_total": 4_000_000}


@dataclass(frozen=True)
class Point:
    id: int
    year: int
    value: float
    verified: bool = False
    rank: tuple = ()          # higher sorts first when choosing a year's best figure


def _fold(ratio: float) -> str:
    r = ratio if ratio >= 1 else 1 / ratio
    return f"about {r:,.0f} times {'above' if ratio >= 1 else 'below'}"


def series_holds(points: list[Point], mode: str = "both") -> dict[int, str]:
    """{figure id: reason} for the figures of one company and metric that disagree with its other years."""
    pts = [p for p in points if p.value and p.value > 0]
    years = {p.year for p in pts}
    if len(years) < 2 or max(p.value for p in pts) < SERIES_FLOOR:
        return {}
    near = lambda a, b: a.value / b.value < FACTOR and b.value / a.value < FACTOR  # noqa: E731
    groups = [(len({q.year for q in pts if near(q, c)}), c) for c in pts]
    top = max(n for n, _ in groups)
    anchors = [p for p in pts if p.verified]
    if anchors:
        centre = anchors[0]                                   # a reviewer's figure is the level
        tie = False
    else:
        winners = sorted((c for n, c in groups if n == top), key=lambda c: c.value)
        tie = any(not near(a, b) for a in winners for b in winners)
        centre = winners[len(winners) // 2]
    members = [q for q in pts if near(q, centre)]
    outside = [q for q in pts if not near(q, centre)]
    if not outside:
        return {}
    lone_pair = len(years) == 2
    if tie or top < 2:
        hi, lo = max(p.value for p in pts), min(p.value for p in pts)
        if mode == "high" or (lone_pair and (hi / lo < PAIR_FACTOR or hi < PAIR_FLOOR)):
            return {}
        return {p.id: "This company's years disagree with each other by a scale and neither reading is the more common; "
                      "held until the report is checked." for p in pts if not p.verified}
    level = median(q.value for q in members)
    out = {}
    for p in outside:
        ratio = p.value / level
        if p.verified or (mode == "high" and ratio < 1):
            continue
        out[p.id] = f"{_fold(ratio)} this company's other years (around {level:,.0f}); probably read in the wrong unit or scale."
    return out


def total_holds(totals: list[Point], scope1: dict[int, float], scope2: dict[int, list[float]]) -> dict[int, str]:
    """{figure id: reason} for Scope 1 + 2 totals that are far from the sum of the same year's parts."""
    out = {}
    for t in totals:
        s1, options = scope1.get(t.year), scope2.get(t.year) or []
        if t.verified or not t.value or t.value <= 0 or not s1 or not options:
            continue
        ratios = [t.value / (s1 + s2) for s2 in options if s1 + s2 > 0]
        if ratios and all(r > TOTAL_FACTOR or r < 1 / TOTAL_FACTOR for r in ratios):
            best = min(ratios, key=lambda r: abs(r - 1))
            out[t.id] = (f"{_fold(best)} the sum of this year's Scope 1 and Scope 2 ({s1 + options[ratios.index(best)]:,.0f}); "
                         "the sum of the parts is shown instead.")
    return out


def sector_holds(points: list[Point], metric: str, sector: str | None) -> dict[int, str]:
    ceiling = OFFICE_CEILING.get(metric)
    if not ceiling or not sector or not OFFICE_SECTORS.search(sector):
        return {}
    return {p.id: f"{p.value:,.0f} t is more than any company in {sector} emits from its own operations; probably financed "
                  "emissions or another unit." for p in points if not p.verified and p.value > ceiling}


def company_holds(rows: list[dict], sector: str | None = None) -> dict[int, str]:
    """Holds for one company from its public figures: dicts with id, metric, fiscal_year, value, verified, rank."""
    by_metric: dict[str, list[Point]] = {}
    for r in rows:
        if r["value"] is None:
            continue
        by_metric.setdefault(r["metric"], []).append(
            Point(r["id"], r["fiscal_year"], float(r["value"]), bool(r.get("verified")), tuple(r.get("rank") or ())))
    holds: dict[int, str] = {}
    for metric in OFFICE_CEILING:
        holds.update(sector_holds(by_metric.get(metric, []), metric, sector))
    for metric, mode in SERIES_METRICS.items():
        # A figure already ruled out by its sector must not set the level the other years are judged against.
        holds.update(series_holds([p for p in by_metric.get(metric, []) if p.id not in holds], mode))

    def best(metric: str) -> dict[int, float]:
        out: dict[int, Point] = {}
        for p in by_metric.get(metric, []):
            if p.id not in holds and (p.year not in out or p.rank > out[p.year].rank):
                out[p.year] = p
        return {y: p.value for y, p in out.items()}

    scope2: dict[int, list[float]] = {}
    for key in SCOPE2:
        for y, v in best(key).items():
            scope2.setdefault(y, []).append(v)
    totals = [p for p in by_metric.get("ghg_scope12_total", []) if p.id not in holds]
    holds.update(total_holds(totals, best("ghg_scope1"), scope2))
    return holds
