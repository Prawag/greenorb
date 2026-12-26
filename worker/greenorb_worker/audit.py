"""Cross-checks of a company's stored figures against each other.

A figure read from one page can be wrong by a whole scale (a dropped "thousand", kilotonnes read as tonnes,
terajoules as megawatt-hours) and still look fine on its own. Set beside the same company's other years it
does not: 2,260 t of Scope 1 between years of 2,350,000 t is a misreading, not a change. This module finds
such figures so they can be held back from public pages until the report is read again or a reviewer
verifies them. A hold never changes or deletes a figure, and a verified figure is never held.

The checks, all on public figures only (company_checks runs them in this order):

  label          A table row whose label, read with today's rules, is not this metric ("Total energy delivered",
                 "Total waste directed to disposal", "Hydrofluorocarbons (Scope 1)", "Scope 1 + 2" kept as Scope 1).
  floor, ceiling A total of zero, energy under 100 MWh, emissions or energy above what any company reports.
                 Also a row for one source or place ("Scope 1 Fugitive Emissions", "Scope 1 UK"), running text beside
                 a number, a page number in a GRI index, and "Scope 1 and | 2" cut off at the 2.
  number         A footnote digit read as decimals ("136,0162" is 136,016 with footnote 2); a bare year ("2008") in a
                 report that prints thousands with a comma; "19.589" in a row of "38,834 34,332".
  scale          A model-read figure whose unit names a scale ("Thousand MT") that the stored value may lack, where
                 the printed number can be read two ways. Where it can be read one way only, the value is
                 corrected instead (value_fix), and the correction is kept only if the result passes every check.
                 Rows counted in ten thousands ("10,000 tonnes", 万) are corrected the same way for every method.
  same_year      The same number kept under two different metrics in one year.
  repeat         The same number kept for two different years of one metric: one of the years is a misreading.
  energy         Scope 2 above 1.5 t per MWh of all the energy used. No grid is that dirty, so one of the two is
                 wrong: the Scope 2 if another Scope 2 reading fits, the energy if Scope 1 disagrees with it too
                 or it is tiny, otherwise both.
  scale_step     A year exactly 1,000 or 1,000,000 times away from the company's level, where a fall alone is
                 not held (market-based Scope 2).

  series         Within one metric, the years that agree with each other (within a factor of 8; 100 for Scope 3,
                 which grows as categories are added) form the
                 company's level. A figure 8 times or more away from it is held. When two groups of years
                 disagree and neither is larger, every figure of the series is held: showing either could
                 be showing the wrong one.
  company        A file name filed as a company, or a report in US units (MMBtu, gallons) filed under an Indian company:
                 the parent's global report, whose figures are not the subsidiary's.
  total_vs_parts A Scope 1 + 2 total smaller than that year's Scope 1, or far from the sum of Scope 1 and Scope 2
                 (1.5 times with one Scope 2 reading, 10% when both methods are known), is held; the sum of
                 the parts is shown in its place.
  method         Scope 1 and 2 together, with the electricity counted by location in some years and by contract in others:
                 the method with more years stays, so that a change of method never reads as a change of emissions.
  two_series     One report prints two different series for a measure (the statutory form for the parent company, a
                 table for the group; both railways of a merger): one of them stays, whole.
  sector         Own-operations emissions no bank, insurer or software firm has: the largest banks in the
                 world report well under 0.2 Mt of Scope 1. A figure above the ceiling is financed emissions,
                 kilograms, or another company's number.
"""
from __future__ import annotations

import csv
import math
import re
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import date
from functools import lru_cache
from pathlib import Path
from statistics import median

from . import second
from .evidence import Look
from .metrics import METRICS, _BRSR_WASTE_TOTAL, _OTHER_BASIS, match_intensity, match_metric, not_a_figure, reads_as_sentence
from .numbers import parse_number
from .share import KEYS as SHARES
from .turnover import second_water_table, turnover_holds, with_their_amounts
from .units import BOUNDS, SCALED_LABELS, counted_in, credible_total, match_row_unit, plausible_for, scale_label, total_factor

VERSION = 2                  # raise when a check changes: every company is then checked again by the next scheduled run
FACTOR = 8.0                 # figures of one company and metric within this factor of each other agree
PAIR_FACTOR, PAIR_FLOOR = 50.0, 10_000.0    # two lone years this far apart, at this size, cannot both be right
SERIES_FLOOR = 1_000.0       # below this, a company's small totals do swing several-fold from year to year
TOTAL_FACTOR = 1.5           # one Scope 2 reading known: the total may use the other method
TOTAL_FACTOR_BOTH = 1.10     # location- and market-based both known: the total must be near one of the sums
ROW_FACTOR = 20.0            # further than this no company moves within a year: a slip in its own table ("10.79 0.22")
SCOPE3_FACTOR = 100.0        # Scope 3 grows many-fold as categories are added; a hundred-fold is another unit
HEADS_FACTOR = 3.0           # the form's "employees" can lose four fifths in a year when a company files most of its people as "workers" (Eicher)
GRID_MAX = 1.15              # tCO2e per MWh: above the dirtiest grids (about 1.0 to 1.1), and all energy is more than what was bought
COAL, GAS = 0.36, 0.18       # tCO2e per MWh of the dirtiest fuel and of the cleanest
CLEAN_GRID = 0.05            # tCO2e per MWh: France, Norway, Sweden
SCOPE1_PER_MWH_MAX = 3.0     # with Scope 2 also too high for the energy, the energy figure is the wrong one
NO_ZERO = ("energy_total", "water_withdrawal", "waste_generated")
# More than any company reports (tCO2e, MWh). Sector ceilings below are tighter for offices.
WORLD_CEILING = {"ghg_scope2": 6e7, "ghg_scope2_location": 6e7, "ghg_scope2_market": 6e7, "ghg_scope1": 5e8,
                 "ghg_scope12_total": 5e8, "energy_total": 1.5e9}
SAME_NUMBER = ("ghg_scope1", "ghg_scope2", "ghg_scope2_location", "ghg_scope2_market", "ghg_scope3", "ghg_scope12_total",
               "energy_total", "water_withdrawal", "water_consumption", "waste_generated")
_NOT_A_COMPANY = re.compile(r"^\s*(?:19|20)\d\d[\s_-]")     # "2024-santanderus", "2025 Q-1,2": a file name, not a company
_GLUED = re.compile(r"^\d{1,3},\d{4,5}$")
_SCALES = (1e3, 1e6, 1e9, 1e5, 1e7)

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
OFFICE_WATER = 15e6             # m3: Bank of America, with 213,000 people, uses 6 million
OFFICE_CEILING = {"ghg_scope1": 1_000_000, "ghg_scope2": 3_000_000, "ghg_scope2_location": 3_000_000,
                  "ghg_scope2_market": 3_000_000, "ghg_scope12_total": 4_000_000}
# The largest run data centres as well: Alphabet used 5.9 million tonnes of electricity by location in 2020, and 22 million m3.
DATA_CENTRES = re.compile(r"software|it\s+services|information\s+technology|\btechnology\b", re.I)


def office_ceiling(metric: str, sector: str | None) -> float | None:
    """The most a company of this sector can plausibly emit (or, for water, use); None where the sector says nothing."""
    if not sector or not OFFICE_SECTORS.search(sector):
        return None
    ceiling = OFFICE_WATER if metric in ("water_withdrawal", "water_consumption") else OFFICE_CEILING.get(metric)
    return ceiling * (1 if metric == "ghg_scope1" or not DATA_CENTRES.search(sector) else 10 if metric.startswith("ghg") else 5) if ceiling else None


@dataclass
class Settled:
    """What the checks decided for one company's figures, each by figure id."""
    holds: dict[int, tuple[str, str]]            # not shown: (rule, reason)
    values: dict[int, tuple[float, str]]         # corrected: (value, note)
    metrics: dict[int, str]                      # really another measure
    years: dict[int, int]                        # really another year's
    reports: dict[int, int]                      # by report id: the year the report covers, where the one noted cannot be right
    dated: set[int] = field(default_factory=set)      # those of `years` that only follow their report


@dataclass(frozen=True)
class Point:
    id: int
    year: int
    value: float
    verified: bool = False
    rank: tuple = ()          # higher sorts first when choosing a year's best figure
    row: tuple | None = None  # (report, page, quote): the figures of one row share a unit
    proven: bool = False      # its page proves label, unit and year


def _fold(ratio: float) -> str:
    r = ratio if ratio >= 1 else 1 / ratio
    if r < 2:
        return f"{abs(ratio - 1):.0%} {'above' if ratio >= 1 else 'below'}"
    return f"about {r:,.0f} times {'above' if ratio >= 1 else 'below'}"


def series_holds(points: list[Point], mode: str = "both", factor: float = FACTOR, floor: float = SERIES_FLOOR) -> dict[int, str]:
    """{figure id: reason} for the figures of one company and metric that disagree with its other years."""
    pts = [p for p in points if p.value and p.value > 0]
    years = {p.year for p in pts}
    if len(years) < 2 or max(p.value for p in pts) < floor:
        return {}
    near = lambda a, b: a.value / b.value < factor and b.value / a.value < factor  # noqa: E731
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
        if mode == "high" or (lone_pair and (hi / lo < PAIR_FACTOR or hi < min(PAIR_FLOOR, 10 * floor))):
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
    rows: dict[tuple, list[Point]] = {}
    for p in pts:
        if p.row is not None:
            rows.setdefault(p.row, []).append(p)
    for ps in rows.values():
        far, close = [p for p in ps if p.id in out], [p for p in ps if p.id not in out]
        if far and any(level / 3 < p.value < 3 * level for p in close):
            for p in far:                  # one row has one unit: "101 114 64 45 49 5,344" is what the company did, and "34 100 316 3,951"
                if p.proven and (mode == "high" or 1 / ROW_FACTOR < p.value / level < ROW_FACTOR):
                    del out[p.id]
        elif close and len(far) >= len(close):
            for p in close:
                if not p.verified:
                    out[p.id] = f"Its row is {_fold(median(q.value for q in ps) / level)} this company's other years (around {level:,.0f}); probably read in the wrong unit or scale."
    return out


def fewer_categories(points: list[Point], factor: float) -> dict[int, str]:
    """Scope 3 is counted category by category, and more of them every year: "8,443 t" is the business travel of a company
    whose next reports count 6.1 million. The small figure is then not its Scope 3. Both must be proven by their page, or
    one of them may have lost its scale (series_holds)."""
    pts = [p for p in points if p.value and p.value > 0]
    full = [p for p in pts if p.proven and any(p.value >= factor * q.value and p.year > q.year for q in pts)]
    if not full:
        return {}
    level = median(p.value for p in full)
    return {q.id: f"The company's later reports count about {level / q.value:,.0f} times as much: this covers only a few of the categories of Scope 3."
            for q in pts if not q.verified and q.value * factor <= level and any(p.year > q.year for p in full)}


def total_holds(totals: list[Point], scope1: dict[int, float], scope2: dict[int, list[float]]) -> dict[int, str]:
    """{figure id: reason} for Scope 1 + 2 totals that are far from the sum of the same year's parts."""
    out = {}
    for t in totals:
        s1, options = scope1.get(t.year), scope2.get(t.year) or []
        if t.verified or not t.value or t.value <= 0:
            continue
        if s1 and t.value < 0.98 * s1:
            out[t.id] = f"Smaller than this year's Scope 1 ({s1:,.0f}), which is part of it."
            continue
        # Location- and market-based Scope 2 differ, so a total under one of them can be right; under half of all is not.
        if options and t.value < 0.5 * min(options):
            out[t.id] = f"Less than half of this year's Scope 2 alone ({min(options):,.0f})."
            continue
        if not s1 or not options:
            continue
        ratios = [t.value / (s1 + s2) for s2 in options if s1 + s2 > 0]
        limit = TOTAL_FACTOR_BOTH if len(set(options)) >= 2 else TOTAL_FACTOR
        if ratios and all(r > limit or r < 1 / limit for r in ratios):
            best = min(ratios, key=lambda r: abs(r - 1))
            out[t.id] = (f"{_fold(best)} the sum of this year's Scope 1 and Scope 2 ({s1 + options[ratios.index(best)]:,.0f}); "
                         "the sum of the parts is shown instead.")
    return out


def restated_since(rows: list[dict], found: dict[int, tuple[str, str]]) -> dict[int, str]:
    """A Scope 1 + 2 whose two parts a later report has changed: 51,636 t = 14,843 + 36,793 in the report for 2023, and
    11,648 + 24,629 for the same year in the one after it. Beside the new parts the old total is wrong."""
    out: dict[int, str] = {}
    usable = [r for r in rows if r["value"] and (r["id"] not in found or found[r["id"]][0] == "rivals")]
    for t in usable:
        if t["metric"] != "ghg_scope12_total" or t["id"] in found or t.get("verified") or not t.get("report_year"):
            continue
        year = [r for r in usable if r["fiscal_year"] == t["fiscal_year"] and r["metric"] in ("ghg_scope1", *SCOPE2)]
        parts = lambda report: ([r for r in year if r.get("report_id") == report and r["metric"] == "ghg_scope1"], [r for r in year if r.get("report_id") == report and r["metric"] in SCOPE2])  # noqa: E731,B023
        mine = [(a, b) for a in parts(t.get("report_id"))[0] for b in parts(t.get("report_id"))[1] if _near(a["value"] + b["value"], t["value"])]
        if not mine:
            continue
        for later in {r.get("report_id") for r in year if (r.get("report_year") or 0) > t["report_year"]}:
            new = [(a, b) for a in parts(later)[0] for b in parts(later)[1] if a["id"] not in found and b["id"] not in found]
            if not new or any(abs(a["value"] + b["value"] - t["value"]) <= 0.03 * t["value"] for a, b in new):
                continue
            if any(not _near(a["value"], o["value"], 0.02) or (b["metric"] == p["metric"] and not _near(b["value"], p["value"], 0.02)) for a, b in new for o, p in mine):
                a, b = new[0]
                out[t["id"]] = f"A later report restates this year: its Scope 1 and Scope 2 add up to {a['value'] + b['value']:,.0f}."
    return out


_A_SOURCE = re.compile(r"\belectricity\s*$|\bsteam\s*$|\b(?:natural\s+)?gas\s*$|\bdiesel\s*$|\bfuels?\s*$|\bheat(?:ing)?\s*$|\brefrigerants?\s*$|\bvehicles?\s*$", re.I)


def all_three_scopes(rows: list[dict]) -> dict[int, str]:
    """A "Scope 1 + 2" that is the sum of all three: "Total scope emissions 20,614", where Scope 1 is 472, Scope 2 is
    20,112 and Scope 3 is 30. The parts come from the same report, shown or not."""
    out: dict[int, str] = {}
    for t in rows:
        if t["metric"] != "ghg_scope12_total" or not t["value"]:
            continue
        of = lambda *names: [o["value"] for o in rows if o["metric"] in names and o["fiscal_year"] == t["fiscal_year"] and o.get("report_id") == t.get("report_id") and o["value"] > 0]  # noqa: E731,B023
        near = lambda x: abs(t["value"] - x) <= max(1.0, 5e-6 * t["value"])  # noqa: E731,B023
        pairs = [(a, b) for a in of("ghg_scope1") for b in of(*SCOPE2)]
        if any(near(a + b) for a, b in pairs):
            continue
        if (c := next((c for a, b in pairs for c in of("ghg_scope3") if c > 2 and near(a + b + c)), None)) is not None:
            out[t["id"]] = f"The sum of all three scopes: with Scope 3 ({c:,.0f}) the parts add up to it, without it they do not."
    return out


def far_from_the_other_method(rows: list[dict]) -> dict[int, str]:
    """A Scope 2 whose method is not said, a hundred times smaller than both the location- and the market-based one of the
    same year, or a hundred times larger: "Scope 2: 37.1275 tCO2e" beside 1,671,200."""
    out: dict[int, str] = {}
    for r in rows:
        if r["metric"] != "ghg_scope2" or not r["value"]:
            continue
        said = [o["value"] for o in rows if o["metric"] in ("ghg_scope2_location", "ghg_scope2_market") and o["fiscal_year"] == r["fiscal_year"] and o["value"]]
        if said and (min(said) >= 1_000 and r["value"] < min(said) / 100 or r["value"] > 100 * max(said) and r["value"] >= 100_000 and len(said) > 1):
            out[r["id"]] = f"The company's Scope 2 by {'either' if len(said) > 1 else 'the stated'} method is {said[0]:,.0f} t for this year: a scale was lost, or this is a part."
    return out


def energy_too_small(rows: list[dict]) -> dict[int, str]:
    """An energy total that cannot have caused the year's Scope 1: "Total Energy | TJ | 150" of one plant, on two pages, beside
    2.5 million tonnes from the kilns and the 13,643 TJ that another table prints. Fuel emits 0.2 to 0.4 t per MWh; with the
    gases of processes, landfills and mines it can be some tonnes, not dozens."""
    out: dict[int, str] = {}
    for year in {r["fiscal_year"] for r in rows if r["metric"] == "energy_total"}:
        direct = [r["value"] for r in rows if r["metric"] == "ghg_scope1" and r["fiscal_year"] == year and r["value"] and r["value"] > 1_000]
        energy = [r for r in rows if r["metric"] == "energy_total" and r["fiscal_year"] == year and r["value"] and r["value"] > 0]
        if not direct or not energy:
            continue
        rate = {r["id"]: min(direct) / r["value"] for r in energy}
        fits = any(x <= SCOPE1_PER_MWH_MAX for x in rate.values())
        for r in energy:
            if rate[r["id"]] > (8 if fits else 25) and not r.get("verified"):
                out[r["id"]] = f"Too small for this year's emissions: Scope 1 alone would be {rate[r['id']]:,.0f} t per MWh" + ("; another reading for the year fits it." if fits else ".")
    return out


# Kilns, wells, mines, pipes and landfills give off more than what they burn. "Metals & Mining" is the stock exchange's name
# for steel as well, and "Construction" its name for Holcim and CRH.
_NOT_ONLY_FUEL = re.compile(r"cement|building\s+(?:materials?|products?)|construction\s+materials?|\blime\b|\boil\b|\bgas(?:es)?\b|petrol|\bcoal\b|\bmin(?:ing|es|erals?)\b|\bwaste\b|agricult|\bagri|livestock|\bdairy|alumin"
                            r"|\bholcim\b|\bcrh\b|heidelberg|\bcemex\b|\bvicat\b|\bbuzzi\b|lafarge|\bacc\b|saint[\s-]gobain", re.I)
_METALS = re.compile(r"\bmetals?\s*(?:&|and)\s*mining\b", re.I)


_BURNS_WHAT_GREW = re.compile(r"sugar|\bchini\b|paper|\bpulp|\bwood|timber|forest|biomass|bio-?(?:fuel|energy)|ethanol|distill|renewable|hydro|\bsolar|\bwind\b|\bpalm\b|\bagro", re.I)


def energy_beside_its_emissions(rows: list[dict], sector: str | None, name: str | None) -> dict[int, str]:
    """An energy total that cannot belong to the year's emissions.

    Smaller than they need, even if all of it were coal and the grid the dirtiest there is: Sunflag's form adds up 2,441 TJ,
    with 24,457 TJ of fuel in the row above, beside 1.6 million tonnes of Scope 1; Endurance's leaves its fuel out. Of 774
    company-years with these figures, six companies without kilns, wells or mines are more than 1.6 times off, and the rest
    nearly always below 1.2.

    Or larger than they leave room for, even if all of it were gas and the grid nearly clean: CCL's form gives 14,142 TJ of
    "non-renewable" energy beside 54,301 t. Only sugar mills, paper mills and others that burn what grew are like that."""
    who = f"{_METALS.sub(' ', sector or '')} {name or ''}"
    out: dict[int, str] = {}
    by: dict[tuple[str, int], list[float]] = {}
    for r in rows:
        if r["value"] and r["value"] > 0:
            by.setdefault((r["metric"], r["fiscal_year"]), []).append(r["value"])
    for r in rows:
        if r["metric"] != "energy_total" or r.get("verified") or not r["value"] or r["value"] <= 0:
            continue
        year = r["fiscal_year"]
        one, bought = by.get(("ghg_scope1", year)), next((v for k in ("ghg_scope2_location", "ghg_scope2", "ghg_scope2_market") if (v := by.get((k, year)))), None)
        need = min(one or [0.0]) / COAL + min(bought or [0.0]) / GRID_MAX
        if min(one or [0.0]) + min(bought or [0.0]) >= 10_000 and need > 1.6 * r["value"] and not _NOT_ONLY_FUEL.search(who):
            out[r["id"]] = (f"Too small for this year's emissions: {min(one or [0.0]):,.0f} t of Scope 1 and {min(bought or [0.0]):,.0f} t of Scope 2 need {need:,.0f} MWh or more, "
                            "even if all of it were coal and the dirtiest grid.")
        elif one and bought and r["value"] >= 20_000 and r["value"] > 2.5 * (room := max(one) / GAS + max(bought) / CLEAN_GRID) and not _BURNS_WHAT_GREW.search(who):
            out[r["id"]] = (f"Too large for this year's emissions: {max(one):,.0f} t of Scope 1 and {max(bought):,.0f} t of Scope 2 leave room for {room:,.0f} MWh, "
                            "even if all of it were gas and a nearly clean grid.")
    return out


def above_the_location_based(rows: list[dict]) -> dict[int, str]:
    """A Scope 2 whose method is not said can be the market-based one, and that is at most about three times the location-based
    one. "0.044 million tonnes" in three reports and "436.72 (Location-based)" in a fourth, all for one year, contradict each
    other. What more reports say is kept; when it is one against one, neither."""
    out: dict[int, str] = {}
    for year in {r["fiscal_year"] for r in rows}:
        of = lambda name: [r for r in rows if r["metric"] == name and r["fiscal_year"] == year and r["value"] and r["value"] > 0]  # noqa: E731,B023
        unnamed, by_grid = of("ghg_scope2"), of("ghg_scope2_location")
        if not unnamed or not by_grid:
            continue
        low = max(r["value"] for r in by_grid)
        high = [r for r in unnamed if r["value"] >= 4 * low and r["value"] >= 1_000]
        if not high:
            continue
        reports = lambda rs: len({r.get("report_id") for r in rs})  # noqa: E731
        wrong = [] if reports(high) < reports(by_grid) else [*by_grid, *(r for r in of("ghg_scope2_market") if r["value"] <= 1.05 * low and r.get("report_id") in {o.get("report_id") for o in by_grid})]
        if reports(high) <= reports(by_grid):
            wrong += high
        for r in wrong:
            if not r.get("verified"):
                out[r["id"]] = f"The company's reports give {low:,.0f} (location-based) and {max(o['value'] for o in high):,.0f} for {year}: Scope 2 cannot be both."
    return out


_A_METHOD = re.compile(r"\b(?:location|market)\b|\b(?:LBM?|MBM?)\b", re.I)


def _method_of(r: dict) -> str | None:
    """"location" or "market" where the row's own label names one of the two ways to count bought electricity."""
    label = str(r.get("quote") or "").split(" | ")[0]
    said = {"location" if m.group(0)[0] in "lL" else "market" for m in _A_METHOD.finditer(label)} if not label.startswith("…") else set()
    return said.pop() if len(said) == 1 else None


def a_total_of_another_scope(rows: list[dict]) -> dict[int, str]:
    """A total from one report beside the two scopes from another, a tenth or more apart: Reliance's 45.8 million tonnes for
    itself "and other hydrocarbon entities", its form's 36.5 + 1.5. Where the company names how it counts Scope 2 the
    other way of counting explains the difference; where it does not, the two are not of the same thing."""
    out: dict[int, str] = {}
    of = lambda metric, year: [r for r in rows if r["metric"] == metric and r["fiscal_year"] == year and r["value"]]  # noqa: E731
    for t in rows:
        year = t["fiscal_year"]
        if t["metric"] != "ghg_scope12_total" or not t["value"] or t.get("verified") or any(of(m, year) for m in ("ghg_scope2_location", "ghg_scope2_market")):
            continue
        sums = [(a["value"] + b["value"], {a.get("report_id"), b.get("report_id")}) for a in of("ghg_scope1", year) for b in of("ghg_scope2", year)]
        if sums and all(t.get("report_id") not in reports and not 0.9 <= t["value"] / total <= 1.1 for total, reports in sums):
            nearest = min((total for total, _ in sums), key=lambda total: abs(total - t["value"]))
            out[t["id"]] = f"Another report of the company gives {nearest:,.0f} for this year's Scope 1 and Scope 2 together: the two cover different parts of the group."
    return out


def one_method_for_the_total(rows: list[dict], doubted: list[dict] = []) -> dict[int, str]:  # noqa: B006
    """Scope 1 and 2 together come in two totals, with the electricity counted by location or by contract. A company's
    years have to be counted one way, or the change of method reads as a change of emissions: Danaher's 335,510 t
    (location) of 2020 before 295,170 t (market) of 2021. The method with more years stays. `doubted` are figures that
    another reading of their year already replaced: AvalonBay's row without a method has 68,828 t for 2020, where the
    market-based total is 57,805 t, so its 80,402 t for 2019 is location-based."""
    shown = [r for r in rows if r["metric"] == "ghg_scope12_total" and r["value"] and not r.get("verified")]
    totals = shown + [r for r in doubted if r["metric"] == "ghg_scope12_total" and r["value"]]
    row_of = lambda r: (r.get("report_id"), r.get("page"), r.get("quote"))  # noqa: E731
    other = {"location": "market", "market": "location"}
    told: dict[tuple, set[str]] = {}
    for r in totals:
        if (how := _method_of(r)):
            told.setdefault(row_of(r), set()).add(how)
    named = {k: next(iter(v)) for k, v in told.items() if len(v) == 1}
    # A row that does not say is of the method whose numbers it repeats; beside another number of that year, of the other
    # one; and otherwise of the one its own report's Scope 1 and Scope 2 add up to.
    guessed: dict[tuple, set[str]] = {}
    for r in totals:
        if row_of(r) in named:
            continue
        beside = [(named[row_of(o)], o["value"]) for o in totals if row_of(o) in named and o["fiscal_year"] == r["fiscal_year"]]
        same = {how for how, v in beside if _near(r["value"], v, 0.001)}
        apart = {other[how] for how, v in beside if not _near(r["value"], v, 0.005)}
        if not beside:
            ones = [o["value"] for o in rows if o["metric"] == "ghg_scope1" and o["fiscal_year"] == r["fiscal_year"] and o.get("report_id") == r.get("report_id")]
            for how in other:
                if any(_near(a + o["value"], r["value"], 0.001) for a in ones for o in rows
                       if o["metric"] == f"ghg_scope2_{how}" and o["fiscal_year"] == r["fiscal_year"] and o.get("report_id") == r.get("report_id")):
                    same.add(how)
        guessed.setdefault(row_of(r), set()).update(same or apart)
    how_of = {**{k: next(iter(v)) for k, v in guessed.items() if len(v) == 1}, **named}
    years = {how: {r["fiscal_year"] for r in shown if how_of.get(row_of(r)) == how} for how in other}
    if not all(years.values()):
        return {}
    chosen = max(other, key=lambda how: (len(years[how]), max(years[how]), how == "market"))
    return {r["id"]: f"This total counts the electricity {other[chosen]}-based. The company's Scope 1 and 2 are shown {chosen}-based, so that every year is counted the same way."
            for r in shown if how_of.get(row_of(r)) == other[chosen]}


def two_series_in_a_report(rows: list[dict]) -> dict[int, str]:
    """One report, two series for one measure: NTPC's statutory form counts NTPC alone (313.8 Mt), its climate table the
    group (352.5 Mt); Canadian Pacific Kansas City prints both railways. One year of the first and the next of the second
    would read as a change. The series that adds up stays, then the one that more of the company's reports repeat, then the
    one with more years, then the larger: a part is smaller than the whole."""
    out: dict[int, str] = {}
    series: dict[tuple, dict[tuple, dict[int, dict]]] = {}
    for r in rows:
        if r["metric"] in METRICS and METRICS[r["metric"]].kind == "absolute" and r["value"] and r.get("page") and r.get("quote") and r.get("report_id") is not None:
            series.setdefault((r["report_id"], r["metric"]), {}).setdefault((r["page"], r["quote"]), {}).setdefault(r["fiscal_year"], r)
    for (report, metric), by_row in series.items():
        def strength(k: tuple, shared: list[int]) -> tuple:
            mine = by_row[k]                                                                        # noqa: B023
            adds = sum(1 for y in shared if metric == "ghg_scope12_total" and any(                   # noqa: B023
                _near(a["value"] + b["value"], mine[y]["value"], 0.001) for a in rows for b in rows
                if a["metric"] == "ghg_scope1" and _kind(b["metric"]) == "scope2" and a["fiscal_year"] == b["fiscal_year"] == y and a.get("report_id") == b.get("report_id") == report))   # noqa: B023
            repeats = {o["report_id"] for o in rows if o.get("report_id") != report and _kind(o["metric"]) == _kind(metric) and o["fiscal_year"] in shared          # noqa: B023
                       and _near(o["value"], mine[o["fiscal_year"]]["value"], 0.0005)}
            return adds, len(repeats), len(mine), sum(mine[y]["value"] for y in shared)
        keys = list(by_row)
        for i, a in enumerate(keys):
            for b in keys[i + 1:]:
                shared = [y for y in by_row[a] if y in by_row[b]]
                unlike = [y for y in shared if not _near(by_row[a][y]["value"], by_row[b][y]["value"], 0.005) and not _as_printed(by_row[a][y], by_row[b][y])]
                if not unlike:
                    continue
                best, less = sorted((a, b), key=lambda k: strength(k, unlike), reverse=True)        # noqa: B023
                y = max(unlike)
                why = f"The same report prints {by_row[best][y]['value']:,.0f} for {y} on page {best[0]}, in the series that is shown: this one counts a part of the company, or counts another way."
                for year, r in by_row[less].items():
                    if not r.get("verified") and (year in unlike or len(unlike) == len(shared)):
                        out.setdefault(r["id"], why)
    return out


def beside_a_larger_total(rows: list[dict]) -> dict[int, str]:
    """A Scope 2 that is a fiftieth of the year's Scope 1 + 2, with no Scope 1 that makes up the rest: the offices of a
    company whose buildings emit 148,573 t."""
    out: dict[int, str] = {}
    for r in rows:
        if not r["metric"].startswith("ghg_scope2") or not r["value"]:
            continue
        same = lambda name: [o["value"] for o in rows if o["metric"] == name and o["fiscal_year"] == r["fiscal_year"] and o["value"]]  # noqa: E731,B023
        totals = same("ghg_scope12_total")
        if totals and not same("ghg_scope1") and r["value"] < min(totals) / 50 and not (r["metric"] == "ghg_scope2_market" and same("ghg_scope2_location")):
            out[r["id"]] = f"This year's Scope 1 and 2 together are {min(totals):,.0f} t, and nothing on the pages says that Scope 1 is the rest: it may be a part."
    return out


def less_than_its_total(rows: list[dict]) -> dict[int, str]:
    """"Market-based Scope 2 emissions - Electricity 68,973", where the same report prints a "Total (Market-Based Scope 2)"
    of 80,885 for the year: one source."""
    out: dict[int, str] = {}
    names = lambda r: str(r.get("quote") or "").split(" | ")[0]  # noqa: E731
    for r in rows:
        if not r["metric"].startswith("ghg_") or re.search(r"\btotal\b", names(r), re.I) or not _A_SOURCE.search(names(r)):
            continue
        whole = [o["value"] for o in rows if o["metric"] == r["metric"] and o["fiscal_year"] == r["fiscal_year"] and o.get("report_id") == r.get("report_id") and re.search(r"\btotal\b", names(o), re.I) and o["value"] > 1.01 * r["value"]]
        if whole:
            out[r["id"]] = f"One source: the same report gives {min(whole):,.0f} t for all of them."
    return out


_SURELY_A_PART = re.compile(r"\b(?:head|corporate|registered)\s*office\b|\bbiogeni|^Read on its page: (?!.*\b(?:another year|not known)\b)", re.I)


def a_part_elsewhere(rows: list[dict], found: dict[int, tuple[str, str]]) -> dict[int, str]:
    """Figures that another page of the company's reports prints as its head office's: "Greenhouse gas emissions of Head
    Office (Scope 2) 8,437.88" in the report for 2020 and the same number as plain Scope 2 in the one for 2021 (China
    Merchants Bank). The year after, with all branches, was 28 times as much."""
    parts: dict[tuple[str, int], list[dict]] = {}
    for r in rows:
        if r["id"] in found and found[r["id"]][0] == "label" and _SURELY_A_PART.search(found[r["id"]][1]) and r["value"]:
            parts.setdefault((_kind(r["metric"]), r["fiscal_year"]), []).append(r)
    out: dict[int, str] = {}
    for r in rows:
        if r["id"] in found or r.get("verified"):
            continue
        for o in parts.get((_kind(r["metric"]), r["fiscal_year"]), ()):
            if (o.get("report_id"), o.get("page")) != (r.get("report_id"), r.get("page")) and _near(r["value"], o["value"]) and _as_printed(r, o) and len(re.sub(r"\D", "", str(r.get("raw_value") or "")).strip("0")) >= 2:
                said = _SURELY_A_PART.search(found[o["id"]][1]).group(0)
                out[r["id"]] = (f"Another page of its reports prints this number as a part of the company "
                                f"({'its ' + said.lower() if 'office' in said.lower() else 'biogenic emissions' if 'biogen' in said.lower() else found[o['id']][1].removeprefix('Read on its page: ').rstrip('.')}).")
                break
    return out


_HEAD_OFFICE = re.compile(r"\bhead\s*-?\s*office|headoffice|\bcorporate\s*-?\s*office", re.I)


def beside_the_office_only(rows: list[dict], found: dict[int, tuple[str, str]]) -> dict[int, str]:
    """The rest of a form whose notes say "Head Office" under two of its tables or more (emissions and water, say): the
    page of the energy has no note, and 1,692 MWh are the head office's as well (Bandhan Bank, with 6,000 branches)."""
    marked: dict[tuple, dict[str, set[int]]] = {}
    for r in rows:
        if r["id"] in found and found[r["id"]][0] == "label" and _HEAD_OFFICE.search(found[r["id"]][1]) and r.get("page"):
            marked.setdefault((r.get("report_id"), r["fiscal_year"]), {}).setdefault(_family(r["metric"]), set()).add(r["page"])
    out: dict[int, str] = {}
    for r in rows:
        of = marked.get((r.get("report_id"), r["fiscal_year"]), {})
        if len(of) >= 2 and r["id"] not in found and not r.get("verified") and r.get("page") and METRICS[r["metric"]].kind == "absolute" and _family(r["metric"]) not in of \
                and any(abs(p - r["page"]) <= 5 for pages in of.values() for p in pages):
            out[r["id"]] = "The notes under the form's other tables say that they cover the head office only; this one says nothing else."
    return out


def one_of_the_parts(rows: list[dict], looks: dict[int, "Look"]) -> dict[int, str]:
    """A figure that the company's reports print under a total, as "of which": FinecoBank's page for its offices ends in
    "Total direct emissions - Scope 1 313", the group's on the next page in "Total Scope 1 344, of which FinecoBank offices 313"."""
    out: dict[int, str] = {}
    under: dict[tuple[str, int], list[tuple[dict, frozenset[str]]]] = {}
    for t in rows:
        if (k := looks.get(t["id"])) and k.parts and k.label != "part":
            under.setdefault((_kind(t["metric"]), t["fiscal_year"]), []).append((t, frozenset(k.parts)))
    digits = lambda x: re.sub(r"[^\d.]", "", str(x)).strip(".")  # noqa: E731
    for r in rows:
        for t, parts in under.get((_kind(r["metric"]), r["fiscal_year"]), ()):
            if t is not r and r["value"] < t["value"] and (t.get("report_id"), t.get("page"), t.get("quote")) != (r.get("report_id"), r.get("page"), r.get("quote")) \
                    and len(digits(r.get("raw_value")).replace(".", "").strip("0")) >= 2 and digits(r.get("raw_value")) in {digits(p) for p in parts}:
                out[r["id"]] = f"One of the parts: its reports print it as \"of which\" under a total of {t['value']:,.0f}."
                break
    return out


def one_year_twice(rows: list[dict]) -> dict[int, str]:
    """Two different figures of one row cannot be of one year: one of its columns was misread."""
    out: dict[int, str] = {}
    seen: dict[tuple, list[dict]] = {}
    for r in rows:
        if r.get("method") in ("table", "table+llm") and r.get("quote") and r.get("page"):
            seen.setdefault((r.get("report_id"), r["page"], r["metric"], r["quote"], r["fiscal_year"]), []).append(r)
    for (*_, year), rs in seen.items():
        if len({round(r["value"], 4) for r in rs}) > 1:
            for r in rs:
                out[r["id"]] = f"Its row gives two different figures for {year}: one of the columns is of another year."
    return out


def sector_holds(points: list[Point], metric: str, sector: str | None) -> dict[int, str]:
    ceiling = office_ceiling(metric, sector)
    if not ceiling:
        return {}
    return {p.id: f"{p.value:,.0f} t is more than any company in {sector} emits from its own operations; probably financed "
                  "emissions or another unit." for p in points if not p.verified and p.value > ceiling}


def _sig(value: float) -> int:
    """Significant digits of a stored value: 666,157 has six, 9,000,000 has one."""
    return len(f"{abs(value):.4f}".replace(".", "").strip("0"))


def _same(a: float, b: float) -> bool:
    return abs(a - b) <= 1e-6 * max(abs(a), abs(b))


def _family(metric: str) -> str:
    return METRICS[metric].family if metric in METRICS else ""


_US_NUMBER = re.compile(r"^\d{1,3}(?:,\d{2,3}){2,}(?:\.\d+)?$|^\d{1,3}(?:,\d{3})+\.\d+$|^\d+\.\d{1,2}$|^\d+\.\d{4,}$")
_EU_NUMBER = re.compile(r"^\d{1,3}(?:\.\d{3}){2,}(?:,\d+)?$|^\d{1,3}(?:\.\d{3})+,\d+$|^\d+,\d{1,2}$")
_EITHER = re.compile(r"^\d{1,3}[.,]\d{3}$")      # "45,611": forty-five thousand, or 45.611 in a decimal-comma document


def number_style(raw: str | None) -> str | None:
    """"us" or "eu" when the way a number is printed settles it ("1,234,567", "12.5" / "1.234.567", "12,5"), else None."""
    t = re.sub(r"[^\d.,]", "", str(raw or ""))
    return "us" if _US_NUMBER.match(t) else "eu" if _EU_NUMBER.match(t) else None


def _unscaled(row: dict) -> tuple[float, bool] | None:
    """(the figure with its printed scale applied, whether the printed number is unambiguous) for a model-read figure
    whose unit names a scale the stored value lacks; None when the stored value is right or nothing can be told."""
    metric, value = row["metric"], row.get("value")
    if row.get("method") != "llm" or row.get("verified") or not value or _family(metric) not in ("ghg", "energy", "water", "waste"):
        return None
    raw = re.sub(r"[^\d.,]", "", str(row.get("raw_value") or ""))
    factor = total_factor(row.get("raw_unit"), _family(metric))
    if not factor or not raw:
        return None
    counted = counted_in(row.get("raw_unit"))
    either = bool(_EITHER.match(raw)) and not counted       # reports that count in 万 print thousands with a comma
    scales = (10.0, *_SCALES) if counted else _SCALES
    for style in (("us", "eu") if either else (number_style(raw) or "us",)):
        n = parse_number(raw, style)
        if not n:
            continue
        right = n * factor
        if abs(float(value) - right) <= 0.01 * right:
            return None if not either else next(
                ((r, False) for r in [parse_number(raw, "us") * factor] if any(abs(float(value) * s - r) <= 0.01 * r for s in scales)), None)
        if any(abs(float(value) * s - right) <= 0.01 * right for s in scales):
            return right, not either
    return None


def _counted(row: dict) -> tuple[float | None, str] | None:
    """(right value or None, how it is counted) for a table row that says it counts in ten thousands or hundred
    millions, where the stored value does not say so. None as the value: the row's unit cannot be told exactly."""
    quote, value = row.get("quote") or "", row.get("value")
    if row.get("method") not in ("table", "table+llm") or row.get("verified") or not value or " | " not in quote \
            or _family(row["metric"]) not in ("ghg", "energy", "water", "waste"):
        return None
    parts = quote.split(" | ")
    label, cell = parts[0], " ".join(parts[1:-1])
    name = counted_in(cell) or counted_in(label)
    n = parse_number(row.get("raw_value"), "us")
    if not n:
        return None
    if not name:
        return _cell_scale(row, cell or label, parts[-1])
    text = cell if counted_in(cell) else label
    u = match_row_unit(text, _family(row["metric"])) or match_row_unit(label, _family(row["metric"]))
    if u is None or u.label == "Mt (megatonnes)":
        return None, name
    right = n * u.factor * (1.0 if u.label in SCALED_LABELS else scale_label(text)[0])
    if abs(float(value) - right) <= 0.01 * right:
        return None
    steps = [right * 10.0**k for k in range(-8, 9)]
    return (right, name) if any(abs(float(value) - x) <= 0.005 * x for x in steps) else (None, name)


def _cell_scale(row: dict, cell: str, values: str) -> tuple[float | None, str] | None:
    """_counted for the usual scales, where the row's own unit cell (or its label, when it has none) prints one ("1,000 MT CO2Eq", "million GJ") and
    the stored value lacks it. A number that reads two ways ("1,029") is settled by the others in its row, or left."""
    family, raw = _family(row["metric"]), re.sub(r"[^\d.,]", "", str(row.get("raw_value") or ""))
    factor = total_factor(cell, family) if cell else None
    plain = total_factor(re.sub(r"thousands?|\bths\.?|millions?|billions?|1[,.]000|['’`]?000s?|\bk(?=\s?-?ton)", " ", cell, flags=re.I), family) if factor else None
    if not factor or not plain or round(factor / plain) not in (1000, 1_000_000, 1_000_000_000):
        return None
    style = number_style(raw) or ("us" if "1,000" in cell else "eu" if "1.000" in cell else None)
    if style is None and _EITHER.match(raw):
        votes = {number_style(re.sub(r"[^\d.,]", "", t)) for t in values.split()} - {None}
        if len(votes) != 1:
            return None
        style = votes.pop()
    n = parse_number(raw, style or "us")
    right = (n or 0) * factor
    if not n or abs(float(row["value"]) - right) <= 0.01 * right or abs(float(row["value"]) - n * plain) > 0.01 * n * plain:
        return None                          # right already, or off by something else than exactly this scale
    return right, {1000: "thousand", 1_000_000: "million"}.get(round(factor / plain), "billion")


def states_scale(row: dict) -> bool:
    """The row's own unit cell prints a scale ("million metric tons") and the stored value has it applied."""
    quote, value = row.get("quote") or "", row.get("value")
    if row.get("method") not in ("table", "table+llm") or quote.count(" | ") < 2 or not value:
        return False
    parts = quote.split(" | ")
    factor = total_factor(" ".join(parts[1:-1]), _family(row["metric"])) if _family(row["metric"]) in ("ghg", "energy", "water", "waste") else None
    if not factor or factor < 1000:
        return False
    nums = {n for n in (parse_number(row.get("raw_value"), "us"), parse_number(row.get("raw_value"), "eu")) if n}
    return any(abs(float(value) - n * factor) <= 0.01 * n * factor for n in nums)


def unscaled_beside_stated(rows: list[dict]) -> dict[int, str]:
    """{figure id: reason} for figures of one metric a thousand or a million times below the ones whose row prints its
    scale. A row that says "million metric tons" outranks any number of rows that print no scale at all."""
    stated = [r for r in rows if r["value"] > 0 and states_scale(r)]
    if not stated:
        return {}
    level = median(r["value"] for r in stated)
    if any(max(r["value"] / level, level / r["value"]) >= FACTOR for r in stated):
        return {}                         # the rows that state a scale disagree themselves
    out = {}
    for r in rows:
        if r in stated or r["value"] <= 0 or r.get("verified"):
            continue
        fold = level / r["value"]
        if any(s / FACTOR < fold < s * FACTOR for s in (1e3, 1e6)) and fold >= 1000 / FACTOR:
            out[r["id"]] = (f"About {fold:,.0f} times below the figures whose row prints its scale (around {level:,.0f}); "
                            "this row prints none, so its scale was lost.")
    return out


def value_fix(row: dict) -> tuple[float, str] | None:
    """(corrected value, note) for a model-read figure whose unit names a scale that was not applied.

    "537.85" with the unit "million GJ" was stored as 537.85 GJ; it is 537.85 million. The correction is made only
    when the stored value is exactly the printed number without the named scale, and the printed number can be
    read one way only. "45,611" can be forty-five thousand or 45.611, so such a figure is held instead (scale_hold)."""
    metric = row["metric"]
    lo, hi = BOUNDS.get(METRICS[metric].unit, (0.0, float("inf"))) if metric in METRICS else (0.0, float("inf"))
    if (counted := _counted(row)):
        right = counted[0]
        if right is None or not (lo <= right <= hi and plausible_for(metric, right)):
            return None
        return round(right, 4), f"Corrected from {float(row['value']):,.6g}: the row is counted in {counted[1]}s, and that had not been applied."
    found = _unscaled(row)
    if not found or not found[1]:
        return None
    right = found[0]
    if not (lo <= right <= hi and plausible_for(metric, right)):
        return None
    return round(right, 4), (f"Corrected from {float(row['value']):,.4g}: the unit printed beside it is "
                             f"'{str(row.get('raw_unit'))[:40]}', and that scale had not been applied.")


def look_fix(row: dict, look: "Look | None") -> tuple[float, str] | None:
    """(corrected value, note) where the unit printed in the row, or in the heading block right above it, is not the one
    the stored value was worked out with: "36,000" under "Emissions in thousand metric tons CO2e" stored as 36,000 t."""
    if look is None or look.value is None or not look.near or row.get("verified") or not row["value"] or row["metric"] not in METRICS:
        return None
    lo, hi = BOUNDS.get(METRICS[row["metric"]].unit, (0.0, float("inf")))
    if not (lo <= look.value <= hi and plausible_for(row["metric"], look.value)):
        return None
    return round(look.value, 4), f"Corrected from {float(row['value']):,.6g}: {look.why.get('unit', 'the unit printed beside it is another one')}, and that had not been applied."


SHORT_TON = 0.90718474
_FOOTNOTE_MARKS = re.compile(r"[*†‡#^§]+")
_SAYS_TONS = re.compile(r"\bshort\s+tons?\b|(?<!metric )\btons\b", re.I)


def tons_or_tonnes(rows: list[dict], by_page: dict[int, float] | None = None) -> dict[int, tuple[float, str]]:
    """{figure id: (its value in tonnes, why)} where the company's reports print one year's figure in both units. `by_page`
    is what the unit on a figure's own page would make of it, where that is not what is stored. "Total
    Waste Generation 62,174" and "Total Waste Produced (Tons) 68,535" (Church & Dwight) differ by exactly a short ton: the
    first is in tonnes, whatever the caption above it says, and the second in short tons, with every other year of its
    row. Where one number stands under "metric tons" in most reports and under "short tons" in one (Adobe), most are right."""
    row_of = lambda r: (r.get("report_id"), r.get("page"), r["metric"], r.get("quote"))  # noqa: E731
    reads = lambda r: float((by_page or {}).get(r["id"], r["value"]))  # noqa: E731
    printed: dict[int, float] = {}
    for r in rows:
        if r["metric"] in METRICS and METRICS[r["metric"]].unit in ("t", "tCO2e") and METRICS[r["metric"]].kind == "absolute" and r["value"] and r.get("page") \
                and (n := parse_number(_FOOTNOTE_MARKS.sub("", str(r.get("raw_value") or "")))) and n >= 500 and any(_near(float(r["value"]), n * f, 0.001) for f in (1, SHORT_TON)):
            printed[r["id"]] = n
    years: dict[tuple[str, int], list[dict]] = {}
    for r in rows:
        if r["id"] in printed:
            years.setdefault((_kind(r["metric"]), r["fiscal_year"]), []).append(r)
    says: dict[tuple, dict[str, int]] = {}
    pairs: dict[tuple, int] = {}
    for same in years.values():
        for a in same:
            for b in same:
                if row_of(a) != row_of(b) and printed[a["id"]] >= 2_000 and abs(printed[b["id"]] * SHORT_TON - printed[a["id"]]) <= 1.0:
                    key = (row_of(a), row_of(b))
                    pairs[key] = pairs.get(key, 0) + 1
                    if pairs[key] == 2 or pairs[key] == 1 and _SAYS_TONS.search(f"{b.get('quote') or ''} {b.get('raw_unit') or ''}"):
                        says.setdefault(row_of(a), {})["tonnes"] = 1
                        says.setdefault(row_of(b), {})["short tons"] = 1
    unit = {k: next(iter(v)) for k, v in says.items() if len(v) == 1}
    # The same number under both units: what the rows decided above say, else what more reports say.
    for same in years.values():
        by_number: dict[float, list[dict]] = {}
        for r in same:
            by_number.setdefault(printed[r["id"]], []).append(r)
        for n, rs in by_number.items():
            now = {row_of(r): "tonnes" if _near(reads(r), n, 0.001) else "short tons" for r in rs}
            told = {unit[k] for k in now if k in unit}
            if len(set(now.values())) < 2 and not told:
                continue
            if not told:
                reports = {u: {k[0] for k, w in now.items() if w == u} for u in ("tonnes", "short tons")}
                most = max(reports, key=lambda u: len(reports[u]))
                told = {most} if len(reports[most]) >= 2 and len(reports[most]) > len(reports["tonnes" if most != "tonnes" else "short tons"]) else set()
            if len(told) == 1:
                for k in now:
                    unit.setdefault(k, next(iter(told)))
    return {r["id"]: (printed[r["id"]] * (1 if unit[row_of(r)] == "tonnes" else SHORT_TON),
                      f"the company's reports print this figure in tonnes and in short tons, and this row is in {unit[row_of(r)]}")
            for r in rows if r["id"] in printed and row_of(r) in unit and not r.get("verified")}


def year_fix(row: dict, look: "Look | None") -> int | None:
    """The year a table figure really belongs to, where the heading right above it has exactly as many columns as the row
    has figures and says another year over this one: "FY 2023-24 | FY 2022-23" read as "current" and "previous" year of
    the wrong report, or a base-year column taken for the year after it."""
    if look is None or look.year != "conflict" or not look.counted or not look.fiscal_year or row.get("verified") or look.label == "part" \
            or (row.get("method") not in ("table", "table+llm") and METRICS[row["metric"]].kind != "denominator") or abs(look.fiscal_year - int(row["fiscal_year"])) > 12:
        return None
    return look.fiscal_year


def true_report_years(rows: list[dict], looks: dict[int, "Look"], today: int) -> dict[int, int]:
    """{report id: the year it covers} where the year noted for a report cannot be right: later than this year ("Vision
    2047" on the cover), earlier than a year its own tables report on ("Companies Act, 2013"), or one year behind the
    headings of its tables: a file called "..._2024.pdf" that is India's form for 2024-25, with 2023-24 beside it. Its
    turnover, its head count and whatever else takes its year from the report would be filed a year too early."""
    newest, headed = newest_year(rows, looks), headed_until(rows, looks, today)
    seen: dict[int, int] = {}
    noted: dict[int, int | None] = {}
    for r in rows:
        rid = r.get("report_id")
        if rid is not None:
            noted[rid] = r.get("report_year")
            k = looks.get(r["id"])
            if k and k.year in ("heading", "relative") and r["fiscal_year"] == newest.get(rid):
                seen[rid] = seen.get(rid, 0) + 1
    out = {rid: newest[rid] for rid, y in noted.items() if y and rid in newest and seen.get(rid, 0) >= 2 and newest[rid] <= today and (y > today or y < newest[rid])}
    return {**{rid: top for rid, top in headed.items() if (y := noted.get(rid)) and y < top <= y + 2}, **out}


def shifted_reports(rows: list[dict], looks: dict[int, "Look"]) -> dict[int, int]:
    """{report id: how many years its reporting year is off}. "Current financial year" is the report's year, so when the
    headings show that one such row belongs to the year after the one stored, every figure of that report that takes its
    year from the report does."""
    seen: dict[int, set[int]] = {}
    for r in rows:
        k = looks.get(r["id"])
        if k is None or r.get("report_id") is None or not re.search(r"^(?:current|previous)\s+year$", str(r.get("period_label") or "").strip(), re.I):
            continue
        if k.year == "conflict" and k.counted and k.fiscal_year:
            seen.setdefault(r["report_id"], set()).add(k.fiscal_year - int(r["fiscal_year"]))
        elif k.year == "heading":
            seen.setdefault(r["report_id"], set()).add(0)
    return {rid: next(iter(d)) for rid, d in seen.items() if len(d) == 1 and abs(next(iter(d))) == 1}


def scale_hold(row: dict) -> str | None:
    """Why a model-read figure is held for its scale: the unit names one, the stored value may lack it, and the
    printed number does not say which reading is right."""
    if (counted := _counted(row)):
        return f"The row is counted in {counted[1]}s, and the stored value does not follow from that."
    found = _unscaled(row)
    if not found or found[1]:
        return None
    return (f"The unit beside it is '{str(row.get('raw_unit'))[:40]}', and {row.get('raw_value')} can be read two ways: "
            f"the stored value may be missing that scale.")


@lru_cache(maxsize=1)
def _read_ones() -> dict[tuple[int, str], list[tuple[int, int, str, str, int]]]:
    """data/figure_reviews.csv: {(report, file): [(first page, last page, measure or *, what the figure is, year or 0 for every year)]}."""
    out: dict[tuple[int, str], list[tuple[int, int, str, str, int]]] = {}
    with (Path(__file__).resolve().parent / "data" / "figure_reviews.csv").open(encoding="utf-8") as fh:
        for r in csv.DictReader(line for line in fh if line.strip() and not line.startswith("#")):
            first, _, last = r["page"].strip().partition("-")
            out.setdefault((int(r["report"]), r["file"].strip().lower()), []).append((int(first), int(last or first), r["metric"].strip(), r["what_it_is"].strip(), int((r.get("year") or "0").strip() or 0)))
    return out


def read_as_part(row: dict) -> str | None:
    """Why a figure that somebody has read on its page is not the whole company's."""
    here = _read_ones().get((int(row.get("report_id") or 0), str(row.get("file_name") or "").strip().lower()), ())
    page = int(row.get("page") or 0)
    what = next((w for first, last, metric, w, year in here if first <= page <= last and metric in ("*", row["metric"]) and year in (0, row.get("fiscal_year"))), None)
    return f"Read on its page: {what}." if what else None


_TWO_ROWS = re.compile(r"^\W*total\s+(?:volume\s+of\s+water|energy\s+consum\w+|waste\s+generat\w+)\b[^()]*\([^()]*\).*\bintensity\b", re.I)


def label_hold(row: dict) -> str | None:
    """Why a table row's own label, read with today's rules, is not this metric; None when it is (or cannot be told).
    The quote of a table reading is "label | unit | values", so the label that was matched is its first part."""
    metric, quote = row["metric"], row.get("quote") or ""
    if row.get("method") not in ("table", "table+llm") or " | " not in quote or metric not in METRICS:
        return None
    if METRICS[metric].kind == "intensity":
        label = " ".join(quote.split(" | ")[0].split())
        if _TWO_ROWS.search(label):
            return f"Two rows run together (\"{label[:70]}\"): the figure may be the amount, not what it is per rupee."
        return f"Another intensity: \"{label[:70]}\"." if _OTHER_BASIS.search(label) and match_intensity(label) is None else None
    if METRICS[metric].kind != "absolute" or _family(metric) not in ("ghg", "energy", "water", "waste"):
        return None
    label = quote.split(" | ")[0].strip()
    if not label or (metric == "waste_generated" and _BRSR_WASTE_TOTAL.search(label)):
        return None
    if "raw_value" in row:
        raw = row.get("raw_value")
        count = len([t for t in quote.split(" | ")[-1].split() if parse_number(t, "us") is not None])
        if reads_as_sentence(label, raw, count=count, unit_cell=quote.count(" | ") >= 2):
            return f"Read from running text (\"{label[:70]}\"), not from a row of a table."
        if (why := not_a_figure(label, raw, count, bool(row.get("raw_unit")), metric)):
            return f"Not a figure of this metric: {why}."
    now = match_metric(label)
    if now == metric or (now and now.startswith("ghg_scope2") and metric.startswith("ghg_scope2")):
        return None
    if now is None:
        return f"The row is labelled \"{label[:70]}\", which is not {METRICS[metric].label.lower()}."
    return f"The row is labelled \"{label[:70]}\", which reads as {METRICS[now].label.lower()}."


_BARE_YEAR = re.compile(r"^(?:19[89]\d|20[0-4]\d)$")
_SEPARATED = re.compile(r"\d,\d{3}\b")


def number_hold(row: dict, separated: bool) -> str | None:
    """Why the printed number cannot be the figure as it was read. `separated`: this report prints thousands with a comma."""
    raw, value = str(row.get("raw_value") or "").strip(), row["value"]
    if _family(row["metric"]) not in ("ghg", "energy", "water", "waste"):
        return None
    if _GLUED.match(raw) and value < 1000:
        return f"Printed as {raw}: a number in the thousands with a footnote mark, read as a decimal."
    if separated and _BARE_YEAR.match(raw):
        return f"\"{raw}\" is a year: this report prints its thousands with a comma."
    if re.match(r"^\d{1,3}\s\d{3},\d{3}$", raw):
        return f"Printed as {raw}: the digits are grouped in two ways, so the size is not certain."
    if re.match(r"^\d{1,3}\.\d{3}$", raw) and row.get("method") in ("table", "table+llm"):
        row_values = (row.get("quote") or "").split(" | ")[-1].split()
        if any(re.match(r"^\d{1,3}(?:,\d{3})+$", t) for t in row_values):
            return f"Printed as {raw} in a row of numbers like {next(t for t in row_values if ',' in t)}: probably {raw.replace('.', ',')}."
    return None


def row_hold(row: dict, separated: bool = False) -> tuple[str, str] | None:
    """(rule, reason) for a figure that is wrong on its own, whatever the company's other figures say."""
    metric, value = row["metric"], row["value"]
    if (why := read_as_part(row) or label_hold(row)):
        return "label", why
    if (why := scale_hold(row)):
        return "scale", why
    if value == 0 and metric in NO_ZERO:
        return "floor", "A total of zero: the row read is not the company's total."
    if not credible_total(metric, value):
        return "floor", f"{value:,.4g} {METRICS[metric].unit} is less than one household uses in a year; a scale or the unit was lost."
    if metric in WORLD_CEILING and value > WORLD_CEILING[metric]:
        return "ceiling", f"{value:,.0f} {METRICS[metric].unit} is more than any company reports; probably another unit or another row."
    if (why := number_hold(row, separated)):
        return "number", why
    return None


def repeat_holds(rows: list[dict]) -> dict[int, str]:
    """{figure id: reason} where one metric carries the same number for two different years.

    A company's total is never the same to four digits two years running, so one of the years was read from
    the wrong column. The year with the better evidence (more reports, a printed period, higher confidence)
    keeps it; when the evidence is equal, neither year is shown."""
    groups: dict[float, list[dict]] = {}
    for r in rows:
        if r["value"] >= 100 and _sig(r["value"]) >= 4:
            groups.setdefault(round(r["value"], 4), []).append(r)
    out: dict[int, str] = {}
    for value, rs in groups.items():
        years = sorted({r["fiscal_year"] for r in rs})
        if len(years) < 2:
            continue

        def evidence(year: int) -> tuple:
            mine = [r for r in rs if r["fiscal_year"] == year]
            printed = any(not re.search(r"inferred|report year", str(r.get("period_label") or ""), re.I) for r in mine)
            return (any(r.get("verified") for r in mine), len({r.get("report_id") for r in mine}), printed,
                    round(max(float(r.get("confidence") or 0) for r in mine), 1))
        ranked = sorted(years, key=evidence, reverse=True)
        keep = ranked[0] if evidence(ranked[0]) > evidence(ranked[1]) else None
        for r in rs:
            if r["fiscal_year"] != keep and not r.get("verified"):
                others = ", ".join(str(y) for y in years if y != r["fiscal_year"])
                out[r["id"]] = (f"The same figure ({value:,.0f}) is also kept for {others}"
                                + (f"; {keep} has the better evidence." if keep else "; which year it belongs to is not certain."))
    return out


def scale_step_holds(points: list[Point]) -> dict[int, str]:
    """{figure id: reason} for years exactly a thousand or a million times off the company's level. Used where
    a fall alone is not held (market-based Scope 2 falls for real, but not by exactly 1,000)."""
    pts = [p for p in points if p.value and p.value > 0]
    if len({p.year for p in pts}) < 3:
        return {}
    level = median(p.value for p in pts)
    out = {}
    for p in pts:
        fold = max(p.value / level, level / p.value)
        if not p.verified and max(p.value, level) >= PAIR_FLOOR and any(abs(fold / s - 1) <= 0.08 for s in (1e3, 1e6)):
            out[p.id] = f"{_fold(p.value / level)} this company's other years (around {level:,.0f}): a lost or added scale."
            continue
        # A hundred-fold fall that is undone the year after is a misreading: a real one lasts.
        before, after = [q.value for q in pts if q.year < p.year], [q.value for q in pts if q.year > p.year]
        if not p.verified and before and after and min(min(before), min(after)) >= 100 * p.value and level >= PAIR_FLOOR:
            out[p.id] = f"A hundred times or more below every year before and after it (around {level:,.0f}); a real fall would last."
    return out


# ── what is not proven is not shown ────────────────────────────────────────────────────────────
_WAITING = "Not shown until it is confirmed: "


def _near(a: float, b: float, tolerance: float = 0.005) -> bool:
    return abs(a - b) <= tolerance * max(abs(a), abs(b))


def _kind(metric: str) -> str:
    return "scope2" if metric.startswith("ghg_scope2") else metric


def _as_printed(r: dict, o: dict) -> bool:
    """The same number in print, to the digits of the shorter one: "0.044" million and 43,672. Not 1,534 and 1,537: two
    years of one company are often that close, so only the same number says that the year is the same too."""
    digits = lambda x: len(re.sub(r"\D", "", str(x.get("raw_value") or "")).lstrip("0")) or 9  # noqa: E731
    a, b, n = abs(r["value"]), abs(o["value"]), max(2, min(digits(r), digits(o)))
    return a == b or bool(a and b) and abs(a - b) <= 1.01 * 10 ** (math.floor(math.log10(max(a, b))) - n + 1)


def headed_until(rows: list[dict], looks: dict[int, "Look"], today: int | None = None) -> dict[int, int]:
    """{report id: the latest year in the headings of its tables}, where nearly all of them say so. The figures of that
    year itself may be missing: a report filed a year too early was read without them."""
    heads: dict[int, dict[tuple, int]] = {}
    for r in rows:
        if r.get("report_id") is not None and (k := looks.get(r["id"])) and k.newest:
            heads.setdefault(r["report_id"], {})[(r.get("page"), r["metric"], r.get("quote"))] = k.newest
    out = {}
    for rid, of in heads.items():
        top = max(of.values())
        if top <= (today or date.today().year) and sum(1 for y in of.values() if y == top) >= max(2, 0.8 * len(of)):
            out[rid] = top
    return out


def newest_year(rows: list[dict], looks: dict[int, "Look"]) -> dict[int, int]:
    """{report id: the latest year its own tables have a column for}. A "2024 Global Impact Report" can end in 2023; then
    a figure without a year of its own is 2023's, whatever the cover says."""
    out: dict[int, int] = {}
    for r in rows:
        k = looks.get(r["id"])
        if k and k.year in ("heading", "relative") and k.label != "part" and r.get("report_id") is not None:
            out[r["report_id"]] = max(out.get(r["report_id"], 0), int(r["fiscal_year"]))
    for rid, year in headed_until(rows, looks).items():
        out[rid] = max(out.get(rid, 0), year)
    return out


def named_after_its_year(rows: list[dict], newest: dict[int, int]) -> bool:
    """The company's reports carry the year their figures end in: every one of them whose tables show it, and at least
    one. Then the year in the name of a report without such a table is the year of its figures as well. Where one does
    not (3M's "2024 Global Impact Report" ends in 2023), the name says nothing."""
    noted = {r["report_id"]: r.get("report_year") for r in rows if r.get("report_id") in newest and r.get("report_year")}
    return bool(noted) and all(newest[rid] == year for rid, year in noted.items())


def confirmations(rows: list[dict], looks: dict[int, "Look"], everyone: list[dict] | None = None) -> dict[int, set[str]]:
    """{figure id: which of "label", "unit" and "year" other readings settle} for one company.

    A figure's own page can leave a question open: a label shared with the next column, no unit in sight, a year taken
    from the report. Then something else must answer it:

      another reading   the same metric and year, read from another page or report that proves all three, is the same number
      its row           another year of the same row is confirmed that way, so the row is the total and in this unit
      the sum           Scope 1 + Scope 2 = the total printed in the same report, so all three are what they are called
      the energy        Scope 1 + 2 per MWh of the energy used is what fuel and grids emit, so no scale was lost
      its neighbours    a proven figure of the same measure, up to three years away, is at the same level: the same unit
    """
    out: dict[int, set[str]] = {r["id"]: second.settles(r) for r in rows}        # a second, blind reading of the page (second.py)
    newest = newest_year(everyone or rows, looks)           # a table that lost a comparison still says which year its report covers
    usual = named_after_its_year(everyone or rows, newest)
    for r in rows:
        k = looks.get(r["id"])
        if k and k.year in ("report", "cover") and (r["fiscal_year"] in (newest.get(r.get("report_id")), r.get("headed")) or r.get("report_id") not in newest and usual and r["fiscal_year"] == r.get("report_year") and METRICS[r["metric"]].kind != "denominator"):
            out[r["id"]].add("year")
    good = {r["id"] for r in rows if r.get("method") == "xbrl" or (r["id"] in looks and not open_questions(looks[r["id"]], out[r["id"]]))}      # filed data is its own proof
    for _ in range(2):
        proven: dict[tuple[str, int], list[dict]] = {}
        for r in rows:
            if r["id"] in good:
                proven.setdefault((_kind(r["metric"]), r["fiscal_year"]), []).append(r)
        place = lambda r: (r.get("report_id"), r.get("page"))  # noqa: E731
        twins = {r["id"]: [o for o in proven.get((_kind(r["metric"]), r["fiscal_year"]), []) if place(o) != place(r) and _near(o["value"], r["value"])
                           and (o["metric"] == r["metric"] or r["metric"] == "ghg_scope2" or o["metric"] == "ghg_scope2")] for r in rows}
        twin = {i: bool(t) for i, t in twins.items()}
        in_row: dict[tuple, list[dict]] = {}
        for r in rows:
            in_row.setdefault((*place(r), r["metric"], r.get("quote")), []).append(r)
        for r in rows:
            if twin[r["id"]]:
                # Where the page names two scales, another report with the same slip does not say which one is right.
                k = looks.get(r["id"])
                # Words of the next column in a label are settled by a figure that is nearly the same. A label that does not
                # name the measure needs the very number: 352,909 of electricity stands beside 353,716 of all of Scope 2 (Adient).
                if not (k and "does not name this metric" in k.why.get("label", "")) or any(_as_printed(r, o) or _near(r["value"], o["value"], 0.0005) for o in twins[r["id"]]):
                    out[r["id"]].add("label")
                if not (k and k.unit == "conflict" and "two ways" not in k.why.get("unit", "")):
                    out[r["id"]].add("unit")
                if any(_as_printed(r, o) for o in twins[r["id"]]):
                    out[r["id"]].add("year")
                # Next year's report repeats the segment's row as well: "Sugar | Scope 2 | 142". Only one that says so is the group's.
                if any(o.get("method") == "xbrl" or _WHOLE.search((o.get("quote") or "").split(" | ")[0]) for o in twins[r["id"]]):
                    out[r["id"]].add("whole")
            elif any(twin[o["id"]] for o in in_row[(*place(r), r["metric"], r.get("quote"))] if o is not r):
                out[r["id"]] |= {"label"} if (k := looks.get(r["id"])) and k.unit == "conflict" and "two ways" not in k.why.get("unit", "") else {"label", "unit"}
        # A year that is only seen above the row is settled when another year's report gives the same number for it, or
        # when others confirm two figures of the row: then its columns were read in the right places.
        for r in rows:
            k = looks.get(r["id"])
            if k is None or k.firm or k.year not in ("heading", "nearby"):
                continue
            if any(o.get("report_year") and o.get("report_year") != r.get("report_year") and _near(o["value"], r["value"], 0.0005) and o["fiscal_year"] == r["fiscal_year"]
                   and _kind(o["metric"]) == _kind(r["metric"]) and (q := looks.get(o["id"])) and q.year in ("heading", "nearby") for o in rows if o is not r):
                out[r["id"]].add("year")
            elif sum(1 for o in in_row[(*place(r), r["metric"], r.get("quote"))] if o is not r and twin[o["id"]]) >= 2:
                out[r["id"]].add("year")
        # Scope 1 + Scope 2 = the total, within one report.
        by_year: dict[tuple, dict[str, list[dict]]] = {}
        for r in rows:
            if r["metric"].startswith("ghg_scope") and r["metric"] != "ghg_scope3":
                by_year.setdefault((r.get("report_id"), r["fiscal_year"]), {}).setdefault(_kind(r["metric"]), []).append(r)
        for group in by_year.values():
            for t in group.get("ghg_scope12_total", []):
                for a in group.get("ghg_scope1", []):
                    for b in group.get("scope2", []):
                        if min(a["value"], b["value"]) < 0.005 * t["value"] or t["value"] < 10 or not _near(a["value"] + b["value"], t["value"]):
                            continue
                        three = [looks.get(x["id"]) for x in (t, a, b)]
                        if any(k and (k.label == "part" or not k.whole) for k in three):
                            continue            # every country's and every segment's scopes add up too
                        settled = {"label"}
                        if any(k and k.unit in ("row", "caption", "page") for k in three):
                            settled.add("unit")
                        if any(k and k.year in ("heading", "nearby") and k.firm for k in three):
                            settled.add("year")
                        for x in (t, a, b):
                            out[x["id"]] |= settled
        good |= {r["id"] for r in rows if r["id"] in looks and not open_questions(looks[r["id"]], out[r["id"]])}
    # A scale is lost by the thousand, and gigajoules for megawatt-hours are 3.6 times as many: a figure at the level of the
    # company's proven ones of the years around it is in their unit, though its own page prints none beside it.
    level: dict[str, list[dict]] = {}
    for r in rows:
        if r["id"] in good and r["value"] > 0 and METRICS[r["metric"]].kind == "absolute":
            level.setdefault(_kind(r["metric"]), []).append(r)
    for r in rows:
        k = looks.get(r["id"])
        if k and k.unit in ("none", "sibling") and r["value"] > 0 and "unit" not in out[r["id"]]:
            most = 1.5 if r["metric"] == "energy_total" else 2.5
            if any(abs(o["fiscal_year"] - r["fiscal_year"]) <= 3 and 1 / most <= r["value"] / o["value"] <= most for o in level.get(_kind(r["metric"]), []) if o is not r):
                out[r["id"]].add("unit")
    energy = {}
    for r in rows:
        if r["metric"] == "energy_total" and r["id"] in good and r["value"] > 0:
            energy.setdefault(r["fiscal_year"], r["value"])
    if energy:
        for r in rows:
            e = energy.get(r["fiscal_year"])
            if e and r["metric"] in ("ghg_scope1", "ghg_scope2", "ghg_scope2_location", "ghg_scope12_total") and 0.02 <= r["value"] / e <= GRID_MAX:
                out[r["id"]].add("unit")
    return out


def _looked_at(metric: str) -> bool:
    """The metrics whose figures must be proven by their page: company totals and renewable shares."""
    return metric in SHARES or (metric in METRICS and METRICS[metric].kind in ("intensity", "denominator")) or (
        _family(metric) in ("ghg", "energy", "water", "waste") and METRICS[metric].kind == "absolute")


def open_questions(look: "Look", settled: set[str]) -> list[str]:
    """Which of the three questions neither the page nor another reading has answered."""
    left = []
    if look.label == "part" or (not look.whole and "whole" not in settled) or (look.label != "total" and "label" not in settled):
        left.append("label")
    if look.unit not in ("row", "caption", "page") and "unit" not in settled:
        left.append("unit")
    # Seen somewhere above the row is not enough: until 25 Dec 2026 a figure that slipped one column to the left kept its
    # wrong year that way ("Scope 3 - 76,923,524 78,263,847": the dash is a year's cell as well).
    if (look.year not in ("heading", "nearby", "relative") or not look.firm) and "year" not in settled:
        left.append("year")
    return left


def unproven_holds(rows: list[dict], looks: dict[int, "Look"], everyone: list[dict] | None = None) -> dict[int, tuple[str, str]]:
    """{figure id: (rule, reason)} for figures whose page leaves a question open that nothing else answers."""
    settled = confirmations(rows, looks, everyone)
    out: dict[int, tuple[str, str]] = {}
    for r in rows:
        look = looks.get(r["id"])
        if look is None or r.get("verified") or r.get("method") == "xbrl" or not _looked_at(r["metric"]):
            continue
        left = open_questions(look, settled[r["id"]])
        if not left:
            continue
        if look.label == "part":
            why = look.why.get("label") or "part of the total"
            out[r["id"]] = ("label", f"Not read as the company's own renewable share: {why}." if r["metric"] in SHARES else
                            f"Not read as the company's {METRICS[r['metric']].label.lower()}: {why}." if METRICS[r["metric"]].kind == "denominator" else
                            f"The row's label says it is {why}, not the company's total.")
            continue
        say = []
        if "label" in left and not look.whole and "whole" not in settled[r["id"]]:
            say.append(look.why.get("whole", "parts of the company are listed beside it") + ", and nothing says this one is the whole company's")
        elif "label" in left:
            say.append(f"the row's label has words that do not fit a company total ({', '.join(look.left[:5])})" if look.left else "the row's label could not be read with certainty")
        if "unit" in left:
            say.append(look.why["unit"] + ", and the stored value does not follow from it" if look.unit == "conflict" else
                       "only another row of the table prints a unit" if look.unit == "sibling" else "no unit is printed near it")
        if "year" in left:
            newest = newest_year(rows, looks).get(r.get("report_id"))
            say.append(look.why.get("year") or (f"no year is printed with it, and the report's own tables end in {newest}" if look.year in ("report", "cover") and newest else
                                                "its column could not be counted, so its year is not certain" if look.year in ("heading", "nearby") else "the year is not printed over it"))
        out[r["id"]] = ("unproven", _WAITING + "; ".join(say) + ".")
    return out


_WHOLE = re.compile(r"\b(?:total|group|consolidated|overall|company[\s-]?wide|global|gross)\b", re.I)


_USED = re.compile(r"\bconsum\w+|\buse[ds]?\b|\busage\b", re.I)      # a share of what was used, before a share of what was bought


def _clusters(rows: list[dict], factor: float) -> list[list[dict]]:
    """Rows of one metric and year sorted into groups whose values are within `factor` of each other."""
    out: list[list[dict]] = []
    for r in sorted(rows, key=lambda r: r["value"]):
        if out and r["value"] <= factor * max(out[-1][0]["value"], 1e-9):
            out[-1].append(r)
        else:
            out.append([r])
    return out


def _the_parents_form(c: list[dict], clusters: list[list[dict]]) -> bool:
    """The rows of `c` are the statutory form's, and a table of the company's own gives at least 1.3 times as much: Adani
    Enterprises' form for 2024 has 61,204 t of Scope 2 for 2023 (the parent alone), its report for 2023 had 167,163 t."""
    year = lambda rs: max(r.get("report_year") or 0 for r in rs)  # noqa: E731
    return all(_FORM_ROW.search(r.get("quote") or "") for r in c) and any(
        o is not c and not any(_FORM_LIKE.search(r.get("quote") or "") for r in o) and min(r["value"] for r in o) >= 1.3 * max(r["value"] for r in c) and 0 < year(o) < year(c) for o in clusters)


def rival_holds(rows: list[dict], settled: dict[int, set[str]] | None = None, looks: dict[int, "Look"] | None = None, apart: dict[int, float] | None = None,
                overtaken: dict[int, tuple[float, int]] | None = None) -> dict[int, str]:
    """{figure id: reason} where the company's reports give different numbers for one metric and year.

    Two rows of one report with the same name and different numbers are the company and one of its parts (a segment, a
    country, the parent company alone), and a label alone does not say which. The number that another report repeats,
    or that stands on more pages, or whose label says "total" or "group" when the other's does not, is the company's;
    when nothing tells them apart neither is shown. Between reports the later one is the company's current statement,
    unless the two are more than three times apart; where its row also gives the years after, however far apart. A thousand times apart is one number that lost its scale: the row
    that prints the scale is right. The company alone and the company with its subsidiaries are not rivals.
    `apart` is filled with the figures that are three times or more away from the one that is right (or, when nothing
    tells which is, from the larger one), and by how much; `overtaken` with those that a later report's series replaces
    (how many times larger the newer figure is, and the year of the first report that has it), and with those of a statutory form for the parent
    company alone, where the group's own table gives half as much again or more (and 0)."""
    settled, looks = settled or {}, looks or {}
    out: dict[int, str] = {}
    groups: dict[tuple[str, int], list[dict]] = {}
    for r in rows:
        if r["value"] > 0 and r.get("report_id") is not None and (METRICS[r["metric"]].kind in ("absolute", "intensity") or r["metric"] in SHARES):
            groups.setdefault((r["metric"], r["fiscal_year"]), []).append(r)
    by_metric_year = {k: v for k, v in groups.items()}
    rows_of: dict[tuple, list[dict]] = {}
    for r in rows:
        rows_of.setdefault((r.get("report_id"), r.get("page"), r["metric"], r.get("quote")), []).append(r)
    for (metric, year), rs in groups.items():
        if len(rs) < 2:
            continue
        if metric == "ghg_scope2":
            # An unnamed Scope 2 can be the location- or the market-based one; a reading that says which settles both.
            named = [r["value"] for k in ("ghg_scope2_location", "ghg_scope2_market") for r in by_metric_year.get((k, year), [])]
            rs = [r for r in rs if not any(_near(r["value"], v, 0.02) for v in named)]
        if any((r.get("boundary") or "").lower() == "consolidated" for r in rs):
            rs = [r for r in rs if (r.get("boundary") or "").lower() != "standalone"]
        clusters = _clusters(rs, 1.02 if metric in SHARES else 1.3)
        if len(clusters) < 2:
            continue
        low, high = clusters[0], clusters[-1]
        fold = high[0]["value"] / low[-1]["value"]
        if len(clusters) == 2 and any(0.65 < fold / s < 1.5 for s in (1e3, 1e6)):
            stated = [any(k and k.unit in ("row", "caption") for r in c if (k := looks.get(r["id"]))) for c in (low, high)]
            lost = [low] if stated[1] and not stated[0] else [low, high]
            for c in lost:
                for r in c:
                    if apart is not None and len(lost) == 1:
                        apart[r["id"]] = fold
                    out[r["id"]] = (f"Another row gives about {fold:,.0f} times this for {year}" + (" and prints its scale; this one lost it." if len(lost) == 1 else
                                    ": one of the two has the wrong scale, and both print a unit."))
            continue

        # A row whose label the law defines covers the whole company: Sun Pharmaceutical's own report counts 38,729 t for its
        # plants in India on two pages, and its statutory form 156,242 t on one.
        lawful = [any(_FORM_ROW.search(r.get("quote") or "") for r in c) for c in clusters]
        by_law = high if lawful[-1] and sum(lawful) == 1 else None

        def restated(c: list[dict]) -> bool:
            """A later report prints this year again, in the row that is shown for the years after it: Deckers' report for
            2025 has "Scope 1 1,547 1,467 1,496 1,751 1,695 1,397 1,808" for 2019 to 2025, where the older ones had 417 for
            2019 and 273 for 2022. The older numbers before the newer ones would read as a jump that never was."""
            before = max((r.get("report_year") or 0 for o in clusters if o is not c for r in o), default=0)      # noqa: B023
            if _the_parents_form(c, clusters):                                                                   # noqa: B023
                return False
            for r in c:
                if (r.get("report_year") or 0) > before > 0 and " | " in (r.get("quote") or ""):
                    for x in rows_of.get((r["report_id"], r.get("page"), metric, r["quote"]), ()):                 # noqa: B023
                        if x["fiscal_year"] > year and all(max(o["value"], x["value"]) <= 1.3 * min(o["value"], x["value"]) for o in by_metric_year[(metric, x["fiscal_year"])]):      # noqa: B023
                            return True
            return False

        def score(c: list[dict]) -> tuple:
            # One report that is filed twice repeats nothing: the same row of the same year counts once.
            papers = {(r.get("report_year") or r["report_id"], r.get("quote")) for r in c}
            reports = {r["report_id"] for r in c} if len(papers) > 1 else {next(iter(papers))}
            pages = {(r["report_id"], r.get("page")) for r in c} if len(papers) > 1 else {next(iter(papers))}
            return (any(r.get("verified") for r in c), any(r.get("method") == "xbrl" for r in c), restated(c),
                    not _the_parents_form(c, clusters), c is by_law, len(reports),                                 # noqa: B023
                    len(pages), any(settled.get(r["id"], set()) & {"label", "whole"} for r in c),
                    any((_USED if metric in SHARES else _WHOLE).search((r.get("quote") or "").split(" | ")[0]) for r in c))
        ranked = sorted(clusters, key=score, reverse=True)
        best, next_ = ranked[0], ranked[1]
        same_report = {r["report_id"] for r in best} & {r["report_id"] for c in ranked[1:] for r in c}
        values = sorted({c[len(c) // 2]["value"] for c in ranked})
        shown = " and ".join(f"{v:,.0f}" for v in values[:3])
        # Three times larger, and on the very page: the one that wins may be a part that next year's report repeats (the
        # travel of Apple's staff, twice, against what its products emit, once), or the larger one a subsidiary's.
        here = {(r["report_id"], r.get("page")) for r in best}
        beside = metric not in ("ghg_scope2", "ghg_scope12_total") and METRICS[metric].kind == "absolute" and any(
            r["value"] >= 3 * best[-1]["value"] and r.get("page") and (r["report_id"], r["page"]) in here for c in ranked[1:] for r in c)
        # Scope 3 grows as categories are added: the latest report's figure is the fuller one when it is the largest.
        last = max(r.get("report_year") or 0 for r in rs)
        fuller = metric == "ghg_scope3" and values[-1] > 3 * values[0] and last > 0 and all((r.get("report_year") or 0) == last for r in high) and not any(
            (r.get("report_year") or 0) == last for c in clusters[:-1] for r in c)
        if fuller:
            best = high
        if fuller or not beside and score(best) > score(next_) or (not same_report and len(clusters) == 2 and values[-1] / values[0] <= 3):
            if not fuller and score(best) == score(next_):
                newest = max((r.get("report_year") or 0, r["report_id"]) for r in rs)
                best = next(c for c in clusters if any((r.get("report_year") or 0, r["report_id"]) == newest for r in c))
            since, first = max(r.get("report_year") or 0 for r in best), min(r.get("report_year") or 0 for r in best)
            for c in clusters:
                if c is not best:
                    for r in c:
                        out[r["id"]] = f"The company's reports give {shown} for {year}; the evidence is better for {best[len(best) // 2]['value']:,.0f}."
                        if overtaken is not None and restated(best):
                            overtaken[r["id"]] = (best[len(best) // 2]["value"] / r["value"], first)
                        elif overtaken is not None and best[0]["value"] >= 1.5 * r["value"] and (_the_parents_form(c, clusters) or (r.get("report_year") or 0) > since > 0):
                            overtaken[r["id"]] = (best[len(best) // 2]["value"] / r["value"], 0)       # the statutory form counts the parent company alone
                        if apart is not None and (r.get("report_year") or 0) <= since and (by := max(r["value"], best[0]["value"]) / min(r["value"], best[0]["value"])) >= 3:
                            apart[r["id"]] = by
        else:
            years = {r.get("report_year") or 0 for r in rs}
            for r in rs:
                out[r["id"]] = f"The company's reports give {shown} for {year}, and nothing on their pages says which is the whole company's."
                # The latest report is the company's current statement: what an older one says beside it is doubted first.
                if apart is not None and (by := values[-1] / r["value"]) >= 3 and (len(years) == 1 or (r.get("report_year") or 0) < max(years)):
                    apart[r["id"]] = by
    return {i: why for i, why in out.items() if not next(r for r in rows if r["id"] == i).get("verified")}


def two_series_on_a_page(rows: list[dict], found: dict[int, tuple[str, str]]) -> dict[int, str]:
    """Two rows of one page for the same measure, with other numbers in two years or more: "Scope 1 881 1,083 1,055 970" for
    the group and, under "UAE Emissions", "Scope 1 672 769 737". Where the years they share were held because nothing says
    which is the company's, the years that only one of them prints are no better. The total of Scope 1 and 2 comes in two
    methods, and a figure that another report repeats stands on its own."""
    row_of = lambda r: (r.get("report_id"), r.get("page"), r["metric"], r.get("quote"))  # noqa: E731
    pages: dict[tuple, dict[tuple, dict[int, dict]]] = {}
    for r in rows:
        if r.get("quote") and r.get("page") and r["value"] and METRICS[r["metric"]].kind == "absolute" and r["metric"] != "ghg_scope12_total" \
                and (r["id"] not in found or found[r["id"]][0] == "rivals"):
            pages.setdefault((r["report_id"], r["page"], r["metric"]), {}).setdefault(row_of(r), {})[r["fiscal_year"]] = r
    out: dict[int, str] = {}
    for by_row in pages.values():
        keys = list(by_row)
        for i, a in enumerate(keys):
            for b in keys[i + 1:]:
                both = [y for y in by_row[a] if y in by_row[b] and not _near(by_row[a][y]["value"], by_row[b][y]["value"], 0.02)]
                if len(both) < 2:
                    continue
                unnamed = a[2] == "ghg_scope2"           # a year or two apart they may be the two methods; which one is which, nothing says
                for mine, other in ((a, b), (b, a)):
                    if sum(1 for y in both if by_row[mine][y]["id"] in found) < 2 and not unnamed:
                        continue               # it won the comparison
                    for y, r in by_row[mine].items():
                        if r["id"] in found or r.get("verified") or any(o["metric"] == r["metric"] and o["fiscal_year"] == y and o.get("report_id") != r.get("report_id")
                                                                       and o["id"] not in found and _near(o["value"], r["value"]) for o in rows):
                            continue
                        out[r["id"]] = f"Another row of the page gives other numbers for {both[0]} and {both[1]}, and nothing says which of the two is the whole company's."
    return out


def water_out_of_scale(rows: list[dict], sector: str | None) -> dict[int, str]:
    """Water that cannot be the company's: 93.8 million m3 for the offices of a registrar (it read litres as kilolitres), or
    5,841 m3 for a miner that emits 30 million tonnes (it printed lakhs of kilolitres and did not say so)."""
    out: dict[int, str] = {}
    for r in rows:
        if r["metric"] not in ("water_withdrawal", "water_consumption") or not r["value"] or r.get("verified"):
            continue
        if (most := office_ceiling(r["metric"], sector)) and r["value"] > most:
            out[r["id"]] = f"{r['value']:,.0f} m3 is more than any company in {sector} uses: the unit is in doubt."
            continue
        emitted = max((o["value"] for o in rows if o["metric"] in ("ghg_scope12_total", "ghg_scope1") and abs(o["fiscal_year"] - r["fiscal_year"]) <= 1), default=0)
        if emitted >= 1_000_000 and r["value"] < 0.005 * emitted:
            out[r["id"]] = f"{r['value']:,.0f} m3 for a company that emits {emitted:,.0f} t: its scale was lost."
    return out


def doubtful_for_office(metric: str, value: float, sector: str | None) -> str | None:
    """A correction that makes a bank or software firm emit more than a third of its sector's ceiling is not made: the
    unit printed in the report is likelier wrong (Bank of Beijing: "177.6", counted in "10,000 tons", is 1.8 Mt)."""
    ceiling = office_ceiling(metric, sector)
    if ceiling and value > ceiling / 3:
        return f"With the printed unit applied it would be {value:,.0f} t, more than a company in {sector} is likely to emit; the unit is in doubt."
    return None


# A row of India's BRSR form or of Europe's ESRS tables: its label is defined by law, and every year's filing states two years.
_FORM_ROW = re.compile(r"\(\s*A\s*\+\s*B|\bbreak-?\s*up\s+of\s+the\s+GHG|\(\s*i\s*\+\s*ii|\btotal\s+volume\s+of\s+water\s+(?:withdrawal|consumption)|\btotal\s+energy\s+consum\w+\s*\(\s*A\s*(?:\+|\||$)", re.I)
# The same rows where the label was cut short or printed without the bracket: "Total Scope 2 emissions Metric tonnes of CO2 equivalent".
_FORM_LIKE = re.compile(_FORM_ROW.pattern + r"|\btotal\s+scope\s*[123]\s+emissions?\b[^|]*(?:\|\s*)?\s*metric\s+tonnes\s+of\s+co\s?2", re.I)


def counted_the_old_way(rows: list[dict], found: dict[int, tuple[str, str]], overtaken: dict[int, tuple[float, int]]) -> dict[int, str]:
    """The years that only the replaced series has. China Pacific Insurance's Scope 2 for 2020 (102,556 t) stands beside
    99,993 t for 2021, which the next report puts at 196,889 t: kept, the change of counting reads as twice the emissions
    in one year. The same for the other years of a statutory form that counts the parent company alone. The replaced years
    have to be half as much again apart, or more. A number that the newer report still prints stays, and so does one that
    makes no jump beside the newer figure of the year next to it: then the older report had only that one year wrong."""
    # A figure read from running text is quoted with the words around it, and the next year's with others.
    row_of = lambda r: (r.get("report_id"), r.get("page"), r["metric"], r.get("quote") if " | " in (r.get("quote") or "") else None)  # noqa: E731
    lost: dict[tuple, dict[int, tuple[float, int]]] = {}
    for r in rows:
        if r["id"] in overtaken:
            lost.setdefault(row_of(r), {})[r["fiscal_year"]] = overtaken[r["id"]]
    # Another year of the old row that the newer reports print again: they corrected one year, not the way of counting (Adobe's
    # waste of 2020, 1,802 t and then 803 t, with 1,850 t for 2019 in both).
    kept = {row_of(r) for r in rows if (years := lost.get(row_of(r))) and r["fiscal_year"] not in years and (first := max(y for _, y in years.values()))
            and any(o["metric"] == r["metric"] and o["fiscal_year"] == r["fiscal_year"] and (o.get("report_year") or 0) >= first and _near(o["value"], r["value"]) for o in rows)}
    lost = {k: v for k, v in lost.items() if k not in kept}
    old: dict[tuple[str, int], list[tuple[float, dict[int, tuple[float, int]], int]]] = {}
    for r in rows:
        years = lost.get(row_of(r), {})
        by = [b for b, _ in years.values()]
        if years and r["fiscal_year"] not in years and (min(by) > 1 or max(by) < 1) and max(median(by), 1 / median(by)) >= 1.5:
            near = min(years, key=lambda y: abs(y - r["fiscal_year"]))                               # noqa: B023
            next_ = next(o["value"] for o in rows if row_of(o) == row_of(r) and o["fiscal_year"] == near and o["id"] in overtaken) * years[near][0]
            if max(r["value"], next_) < 1.4 * min(r["value"], next_):
                continue                       # no jump: the older report had only that one year wrong
            old.setdefault((r["metric"], r["fiscal_year"]), []).append((r["value"], years, max(y for _, y in years.values())))
    out: dict[int, str] = {}
    for r in rows:
        if r["id"] in found or r.get("verified"):
            continue
        for value, years, newest in old.get((r["metric"], r["fiscal_year"]), ()):
            mine = lost.get(row_of(r)) is years
            if not (mine or newest and _near(r["value"], value, 0.001)):
                continue                       # a parent's form taints its own row only
            if newest and any(o["id"] not in found and o["metric"] == r["metric"] and o["fiscal_year"] == r["fiscal_year"] and (o.get("report_year") or 0) >= newest and _near(o["value"], r["value"]) for o in rows):
                continue
            by = median([b for b, _ in years.values()])
            when = " and ".join(map(str, sorted(years)))
            out[r["id"]] = (f"A later report gives {when} anew, {max(by, 1 / by):,.1f} times {'higher' if by > 1 else 'lower'} than the older one: {r['fiscal_year']} is still counted the old way here, and would read as a jump."
                            if newest else
                            f"The statutory form counts the parent company alone: for {when} the group's own table gives {by:,.1f} times as much."
                            if _FORM_ROW.search(r.get("quote") or "") else
                            f"This report counts less of the company: for {when} the one before gives {by:,.1f} times as much.")
            break
    return out


def beside_a_loser(rows: list[dict], found: dict[int, tuple[str, str]], apart: dict[int, float]) -> dict[int, str]:
    """The other years of a row that lost the comparison: "Consumed energy - mobile sources | Total energy consumed 26,096
    25,117 28,983", where another report gives fifty times the first of them. The row measures something else in every
    column, or was restated since. A year for which a row of another table gives the same number stands on its own. Scope
    2, and the total with it, differ by the method alone (location- or market-based), so they are not judged this way."""
    row_of = lambda r: (r.get("report_id"), r.get("page"), r["metric"], r.get("quote"))  # noqa: E731
    lost = {row_of(r): (r, apart[r["id"]]) for r in rows if r["id"] in apart}
    out: dict[int, str] = {}
    for r in rows:
        if r["id"] in found or r.get("verified") or r.get("method") == "xbrl" or not r.get("quote") or row_of(r) not in lost \
                or r["metric"] in ("ghg_scope2", "ghg_scope12_total") or METRICS[r["metric"]].kind != "absolute" or _FORM_ROW.search(r["quote"]):
            continue
        first, by = lost[row_of(r)]
        if not first["value"] or not 0.1 < r["value"] / first["value"] < 10:
            continue                       # not even of its size
        if any(row_of(o) not in lost and o["id"] not in found and o["metric"] == r["metric"] and o["fiscal_year"] == r["fiscal_year"] and _near(o["value"], r["value"]) for o in rows):
            continue
        out[r["id"]] = f"The same row's figure for {first['fiscal_year']} is {by:,.3g} times away from the company's: this row measures something else, or was restated since."
    return out


# A row that says itself that it counts the dry regions leaves the row beside it, which does not, as the whole company's.
_SAYS_DRY = re.compile(r"\bstress(?:ed)?\b|\bwater\s+risk\b|\bscar(?:ce|city)\b", re.I)


def same_table_holds(rows: list[dict], found: dict[int, tuple[str, str]]) -> dict[int, str]:
    """Water withdrawn and consumed stand in one table. When the withdrawal of a page turns out to be a part's (a table of
    the sites in water-stressed areas, one of two rival tables), so is the consumption beside it, and the other way round."""
    partial = {(r.get("report_id"), r.get("page")) for r in rows if r["metric"].startswith("water") and r["id"] in found
               and (found[r["id"]][0] in ("rivals", "series") or "water-stressed" in found[r["id"]][1] and not _SAYS_DRY.search((r.get("quote") or "")[:200]))}
    shown = {(r.get("report_id"), r.get("page")) for r in rows if r["metric"].startswith("water") and r["id"] not in found}
    return {r["id"]: "It stands in the same table as a water figure that is only a part of the company's, or lost its scale." for r in rows
            if r["metric"].startswith("water") and r["id"] not in found and r.get("page") and (r.get("report_id"), r.get("page")) in partial & shown}


def lost_shares(rows: list[dict]) -> dict[int, str]:
    """A renewable share of nil between years of real shares is a blank cell or another row, not a year without any."""
    out: dict[int, str] = {}
    for metric in SHARES:
        mine = [r for r in rows if r["metric"] == metric]
        level = median([r["value"] for r in mine if r["value"] > 0] or [0])
        out.update({r["id"]: f"Nil, while this company's other years are around {level:.0f}%." for r in mine if r["value"] == 0 and level >= 2 and not r.get("verified")})
    return out


# Per crore rupees of turnover. An asset manager uses 0.2 MWh and emits 0.05 t; a power station uses thousands. Outside
# these the unit printed beside the figure is wrong ("0.000126859 GJ per million rupees") or a scale was lost.
INTENSITY_RANGE = {"intensity_energy_revenue": (0.1, 1e5), "intensity_ghg_revenue": (0.01, 1e4), "intensity_water_revenue": (0.1, 5e4), "intensity_waste_revenue": (1e-4, 1e5)}
RUPEES_PER_HEAD = 1e5     # a company whose turnover is less than a lakh rupees per employee has lost the scale of one of the two
REVENUE_MIN = 10.0        # INR crore: nothing that files a BRSR sells less; a sum spent on a project does look like this
_INTENSITY_OF = {"intensity_ghg_revenue": ("ghg_scope12_total",), "intensity_energy_revenue": ("energy_total",),
                 "intensity_water_revenue": ("water_consumption", "water_withdrawal"), "intensity_waste_revenue": ("waste_generated",)}


def intensity_holds(rows: list[dict]) -> dict[int, str]:
    """Reported intensities that are not the amount divided by the turnover, where both are known for the year. "0.57
    litres per million rupees" is 0.57 kilolitres: the report printed the wrong unit."""
    best: dict[tuple[str, int], float] = {}
    for r in sorted(rows, key=lambda r: tuple(r.get("rank") or ())):
        best[(r["metric"], r["fiscal_year"])] = r["value"]
    out = {}
    for r in rows:
        revenue = best.get(("revenue", r["fiscal_year"]))
        if r["metric"] not in _INTENSITY_OF or not revenue or r["value"] <= 0 or r.get("verified"):
            continue
        amounts = [best[(m, r["fiscal_year"])] for m in _INTENSITY_OF[r["metric"]] if best.get((m, r["fiscal_year"]))]
        if r["metric"] == "intensity_ghg_revenue" and not amounts:
            s1, s2 = best.get(("ghg_scope1", r["fiscal_year"])), next((best[(k, r["fiscal_year"])] for k in SCOPE2 if (k, r["fiscal_year"]) in best), None)
            amounts = [s1 + s2] if s1 is not None and s2 is not None else []
        ratios = [r["value"] / (a / revenue) for a in amounts if a > 0]
        if ratios and all(x > 2.5 or x < 0.4 for x in ratios):
            out[r["id"]] = f"{_fold(ratios[0])} what this year's amount and turnover give; the unit printed beside it is probably wrong."
    return out


_US_UNITS = re.compile(r"mm\s?btu|\bbtu\b|\bgallons?\b|short\s+tons?", re.I)


# The wording of the BRSR form, lakh grouping, rupees, kilolitres.
_INDIAN = re.compile(r"break\s*-?\s*up|\(a\s*\+\s*b|\b\d{1,2},\d{2},\d{3}\b|₹|\binr\b|\blakh|\bcrore|kilo\s*-?\s*lit|\bkl\b", re.I)


def parent_reports(rows: list[dict], country: str | None) -> set:
    """Reports in US units filed under an Indian company. Indian filings give energy in joules or units of electricity
    and water in kilolitres; "14,043 thousand MMBtu" under Cummins India is Cummins Inc."""
    if (country or "").strip().lower() != "india":
        return set()
    foreign = {r.get("report_id") for r in rows if r.get("metric") in ("energy_total", "water_withdrawal", "water_consumption")
               and _US_UNITS.search(str(r.get("raw_unit") or ""))}
    if foreign:
        # The same folder of downloads: its other reports are the parent's too, unless something in them is Indian.
        text = lambda r: f"{r.get('raw_unit') or ''} {r.get('raw_value') or ''} {r.get('quote') or ''}"  # noqa: E731
        indian = {r.get("report_id") for r in rows if _INDIAN.search(text(r))}
        foreign |= {r.get("report_id") for r in rows} - indian
    return foreign


def company_checks(rows: list[dict], sector: str | None = None, name: str | None = None,
                   pre: dict[int, tuple[str, str]] | None = None, country: str | None = None, looks: dict[int, Look] | None = None,
                   misfiled: dict[int, str] | None = None) -> dict[int, tuple[str, str]]:
    """{figure id: (rule, reason)} for one company's public figures. Each row is a dict with id, metric, fiscal_year,
    value, verified and rank; the checks that read the source also use raw_value, raw_unit, quote, method,
    period_label, confidence and report_id when they are there. `looks` is the second look at each figure on its page's
    text (evidence.py): with it, a figure is shown only when its page proves it or another reading confirms it.
    `misfiled` names the reports that are another company's (owner.py).

    The checks run again until none finds anything new: a figure that is held gives its place to the next reading of
    that year, which has to pass the same checks."""
    rows = [r for r in rows if r["value"] is not None]
    for r in rows:
        r["value"] = float(r["value"])
    found: dict[int, tuple[str, str]] = dict(pre or {})     # holds decided by the caller (a correction that did not fit)

    def hold(rid: int, rule: str, why: str) -> None:
        found.setdefault(rid, (rule, why))

    live = lambda: [r for r in rows if r["id"] not in found and not r.get("verified")]  # noqa: E731
    if name and _NOT_A_COMPANY.match(name):
        for r in live():
            hold(r["id"], "company", f"Filed under \"{name[:40]}\", which is a file name, not a company.")
    for r in live():
        if (why := (misfiled or {}).get(r.get("report_id"))):
            hold(r["id"], "owner", why)
    for r in live():
        if r.get("method") != "xbrl" and (why := second.objection(r, looks.get(r["id"]) if looks else None)):
            hold(r["id"], "second", why)
    foreign = parent_reports(rows, country)
    for r in live():
        if r.get("report_id") in foreign:
            hold(r["id"], "company", "This report prints US units (MMBtu, gallons): it is the parent's global report, not this Indian company's.")
    separated = {r.get("report_id") for r in rows if _SEPARATED.search(str(r.get("raw_value") or ""))}
    for r in live():
        if (hit := row_hold(r, r.get("report_id") in separated)):
            hold(r["id"], *hit)
        elif r["metric"] in INTENSITY_RANGE and not INTENSITY_RANGE[r["metric"]][0] <= r["value"] <= INTENSITY_RANGE[r["metric"]][1]:
            hold(r["id"], "floor", f"{r['value']:,.3g} {METRICS[r['metric']].unit} is outside what any company reports: the unit printed beside it is probably wrong.")
        elif r["metric"] == "ghg_scope3" and (own := max((o["value"] for o in rows if o["metric"] == "ghg_scope1" and abs(o["fiscal_year"] - r["fiscal_year"]) <= 1), default=0)) >= 50_000 and r["value"] < own / 10_000:
            hold(r["id"], "floor", f"{r['value']:,.4g} t for the whole value chain of a company whose own chimneys emit {own:,.0f} t: its scale was lost.")
        elif r["metric"] == "revenue" and r["value"] < REVENUE_MIN:
            hold(r["id"], "floor", f"{r['value']:,.2f} crore rupees is less than any company that files a BRSR sells: another amount was read.")

    for pid, why in second_water_table(rows, found).items():
        hold(pid, "label", why)

    def points(metric: str) -> list[Point]:
        return [Point(r["id"], r["fiscal_year"], r["value"], bool(r.get("verified")), tuple(r.get("rank") or ()),
                      (r.get("report_id"), r.get("page"), r["quote"]) if r.get("quote") and r.get("page") else None, bool(looks and (k := looks.get(r["id"])) and k.proven and k.firm))
                for r in rows if r["metric"] == metric and r["id"] not in found]

    def best(metric: str) -> dict[int, dict]:
        out: dict[int, dict] = {}
        for r in rows:
            if r["metric"] == metric and r["id"] not in found:
                y = r["fiscal_year"]
                if y not in out or tuple(r.get("rank") or ()) > tuple(out[y].get("rank") or ()):
                    out[y] = r
        return out

    read = lambda: [r for r in rows if found.get(r["id"], ("rivals",))[0] == "rivals"]  # noqa: E731
    apart: dict[int, float] = {}
    overtaken: dict[int, tuple[float, int]] = {}
    for _ in range(8):
        before = len(found)
        if looks:
            for pid, hit in unproven_holds(live(), looks, read()).items():
                hold(pid, *hit)
            for pid, why in energy_too_small(live()).items():       # before the readings of a year are compared with each other
                hold(pid, "energy", why)
            for pid, why in turnover_holds(rows, found, {i for i, k in looks.items() if k.unit not in ("row", "caption", "page")}, {i for i, k in looks.items() if k.label != "total" or not k.whole}).items():
                hold(pid, "turnover", why)
            for pid, why in rival_holds(live(), confirmations(live(), looks, read()), looks, apart, overtaken).items():
                hold(pid, "rivals", why)
            for pid, why in counted_the_old_way(rows, found, overtaken).items():
                hold(pid, "rivals", why)
            for pid, why in beside_a_loser(rows, found, apart).items():
                hold(pid, "rivals", why)
        for pid, why in same_table_holds(rows, found).items():
            hold(pid, "label", why)
        for pid, why in a_part_elsewhere(rows, found).items():
            hold(pid, "label", why)
        for pid, why in beside_the_office_only(rows, found).items():
            hold(pid, "label", why)
        if looks:
            for pid, why in one_of_the_parts(live(), looks).items():
                hold(pid, "label", why)
        for pid, why in one_year_twice(live()).items():
            hold(pid, "year", why)
        for pid, why in with_their_amounts(rows, found).items():
            hold(pid, "amount", why)
        for pid, why in all_three_scopes([r for r in rows if r["id"] in found or not r.get("verified")]).items():
            hold(pid, "label", why)
        for check, rule in ((far_from_the_other_method, "scale"), (beside_a_larger_total, "label"), (less_than_its_total, "label")):
            for pid, why in check(live()).items():
                hold(pid, rule, why)
        for pid, why in restated_since(rows, found).items():
            hold(pid, "total_vs_parts", why)
        for pid, why in two_series_on_a_page(rows, found).items():
            hold(pid, "rivals", why)
        for pid, why in water_out_of_scale(live(), sector).items():
            hold(pid, "scale", why)
        for metric in OFFICE_CEILING:
            for pid, why in sector_holds(points(metric), metric, sector).items():
                hold(pid, "sector", why)
        for metric in SAME_NUMBER:
            for pid, why in unscaled_beside_stated([r for r in live() if r["metric"] == metric]).items():
                hold(pid, "scale", why)
        for pid, why in fewer_categories(points("ghg_scope3"), SCOPE3_FACTOR).items():
            hold(pid, "series", why)
        for metric, mode in {**SERIES_METRICS, "ghg_scope3": "both"}.items():
            # A figure already ruled out must not set the level the other years are judged against.
            for pid, why in series_holds(points(metric), mode, {"ghg_scope3": SCOPE3_FACTOR, "employees_total": HEADS_FACTOR}.get(metric, FACTOR)).items():
                hold(pid, "series", why)
            if mode == "high":
                for pid, why in scale_step_holds(points(metric)).items():
                    hold(pid, "scale_step", why)
        for metric in INTENSITY_RANGE:
            for pid, why in series_holds(points(metric), "both", FACTOR, 0.0).items():
                hold(pid, "series", why)
        heads = best("employees_total")
        for y, r in best("revenue").items():
            if y in heads and r["value"] * 1e7 / heads[y]["value"] < RUPEES_PER_HEAD:
                hold(r["id"], "ratio", f"{r['value'] * 1e7 / heads[y]['value']:,.0f} rupees for each of {heads[y]['value']:,.0f} employees: a scale was lost.")
        for metric in SAME_NUMBER:
            for pid, why in repeat_holds([r for r in live() if r["metric"] == metric]).items():
                hold(pid, "repeat", why)

        # The same number under two metrics in one year: at most one of them is that number.
        shown = {m: best(m) for m in SAME_NUMBER}
        for year in sorted({y for b in shown.values() for y in b}):
            byv: dict[float, list[dict]] = {}
            for m in SAME_NUMBER:
                r = shown[m].get(year)
                if r and r["value"] >= 100 and _sig(r["value"]) >= 3:
                    byv.setdefault(round(r["value"], 4), []).append(r)
            for value, rs in byv.items():
                kinds = {"scope2" if r["metric"].startswith("ghg_scope2") else "water" if r["metric"].startswith("water") else r["metric"] for r in rs}
                if len(kinds) < 2:
                    continue        # location- and market-based Scope 2, or water withdrawn and consumed, can be equal
                total = next((r for r in rs if r["metric"] == "ghg_scope12_total"), None)
                if total and len(kinds) == 2:
                    part = next(k for k in kinds if k != "ghg_scope12_total")
                    other = shown["ghg_scope1"].get(year) if part == "scope2" else next(
                        (shown[k][year] for k in SCOPE2 if year in shown[k]), None)
                    if part in ("ghg_scope1", "scope2"):
                        if other and other["value"] > 0.02 * value:
                            hold(total["id"], "same_year", f"Equal to this year's {'Scope 1' if part == 'ghg_scope1' else 'Scope 2'} alone, "
                                                           "though the other scope is not nil.")
                        continue
                for r in rs:
                    labels = ", ".join(sorted(METRICS[x["metric"]].label for x in rs if x is not r))
                    hold(r["id"], "same_year", f"The same number ({value:,.0f}) is also kept as {labels} for {year}.")

        # Scope 2 against all the energy used.
        energy_rows = [r for r in live() if r["metric"] == "energy_total" and r["value"] > 0]
        too_small: list[float] = []
        for e in energy_rows:
            year = e["fiscal_year"]
            s2 = [b[year] for b in (best(k) for k in SCOPE2) if year in b]
            failing = [s for s in s2 if s["value"] / e["value"] > GRID_MAX]
            if not failing:
                continue
            s1 = best("ghg_scope1").get(year)
            rate = max(s["value"] for s in failing) / e["value"]
            if len(failing) < len(s2):
                for s in failing:
                    hold(s["id"], "energy", f"{rate:,.1f} t per MWh of the energy reported for {year}; another Scope 2 reading for the year fits it.")
            elif (s1 and s1["value"] / e["value"] > SCOPE1_PER_MWH_MAX) or e["value"] < SERIES_FLOOR:
                hold(e["id"], "energy", f"Too small for this year's emissions: Scope 2 alone would be {rate:,.1f} t per MWh, more than any grid.")
                too_small.append(e["value"])
            else:
                hold(e["id"], "energy", f"Scope 2 for {year} would be {rate:,.1f} t per MWh of this, more than any grid: one of the two is wrong.")
                for s in failing:
                    hold(s["id"], "energy", f"{rate:,.1f} t per MWh of the energy reported for {year}, more than any grid: one of the two is wrong.")
        for pid, why in above_the_location_based(live()).items():
            hold(pid, "rivals", why)
        for pid, why in energy_beside_its_emissions(live(), sector, name).items():
            hold(pid, "energy", why)
        # Hardly any emissions for a lot of energy: "330 t" of Scope 2 beside 2.4 million MWh lost its "thousand".
        for e in energy_rows:
            year = e["fiscal_year"]
            if e["id"] in found or e["value"] < 20_000:
                continue
            s1, s2l, s2, s12 = (best(k).get(year) for k in ("ghg_scope1", "ghg_scope2_location", "ghg_scope2", "ghg_scope12_total"))
            for parts, least in (((s1, s2l), 0.004), ((s1, s2), 0.0006), ((s12,), 0.0006)):
                if all(parts) and 0 < sum(p["value"] for p in parts) / e["value"] < least:
                    total = sum(p["value"] for p in parts)
                    for r in (*parts, e):
                        hold(r["id"], "energy", f"Only {total:,.0f} t for {e['value']:,.0f} MWh of energy in {year}: one of the two has the wrong scale.")
        for e in energy_rows:
            if e["id"] not in found and any(e["value"] / v < FACTOR and v / e["value"] < FACTOR for v in too_small):
                hold(e["id"], "energy", "At the same level as a year of this company's energy that is too small for its emissions.")

        scope2: dict[int, list[float]] = {}
        for key in SCOPE2:
            for y, r in best(key).items():
                scope2.setdefault(y, []).append(r["value"])
        for pid, why in total_holds(points("ghg_scope12_total"), {y: r["value"] for y, r in best("ghg_scope1").items()}, scope2).items():
            hold(pid, "total_vs_parts", why)
        if len(found) == before:
            break
    for pid, why in intensity_holds(live()).items():
        hold(pid, "ratio", why)
    for pid, why in lost_shares(live()).items():
        hold(pid, "floor", why)
    # Last, because the two totals and the two series prove each other's parts until here.
    for pid, why in one_method_for_the_total(live(), [r for r in rows if found.get(r["id"], ("",))[0] in ("rivals", "total_vs_parts")]).items():
        hold(pid, "method", why)
    for pid, why in a_total_of_another_scope(live()).items():
        hold(pid, "method", why)
    for pid, why in two_series_in_a_report(live()).items():
        hold(pid, "two_series", why)
    return found


# A correction that fails one of these is not a correction: the corrected figure is out of proportion with the others.
# The other rules say nothing about its scale (a doubtful label, another company's report), so it stands and is held.
_SCALE_RULES = ("scale", "rivals", "series", "scale_step", "ceiling", "floor", "sector", "energy", "total_vs_parts", "number")


def settle(rows: list[dict], *, sector: str | None = None, name: str | None = None, country: str | None = None,
           look_at: Callable[[dict], Look] | None = None, misfiled: dict[int, str] | None = None, today: int | None = None) -> Settled:
    """Check one company's figures and decide which are shown, and which are corrected first.

    `look_at` takes the second look at a row (evidence.look on its page's text); it is asked again for a corrected
    value. Without it only the older checks run."""
    rows = [dict(r) for r in rows if r["value"] is not None]
    looks = {r["id"]: look_at(r) for r in rows} if look_at else {}
    renamed: dict[int, str] = {}
    for r in rows:
        k = looks.get(r["id"])
        if k and k.metric and k.metric != r["metric"] and not r.get("verified"):
            r["metric"] = renamed[r["id"]] = k.metric
    years: dict[int, int] = {}
    dated: set[int] = set()
    off = shifted_reports(rows, looks)
    ends = headed_until(rows, looks, (today or date.today().year))
    for r in rows:
        r["headed"] = ends.get(r.get("report_id"))
    covers = true_report_years([{**r, "fiscal_year": year_fix(r, looks.get(r["id"])) or r["fiscal_year"]} for r in rows], looks, today or date.today().year)
    for r in rows:
        k = looks.get(r["id"])
        to = year_fix(r, k)
        if r.get("report_id") in covers:
            noted, r["report_year"] = r.get("report_year"), covers[r["report_id"]]
            if not to and int(r["fiscal_year"]) == noted and not r.get("verified") and k and k.year in ("report", "cover", "inferred", "relative"):
                to = r["report_year"]
                dated.add(r["id"])
            elif not to and look_at:
                looks[r["id"]] = look_at(r)             # its year may follow from the report's, which is another now
        if not to and r.get("report_id") in off and not r.get("verified") and (
                METRICS[r["metric"]].kind == "denominator" or (k and k.year in ("relative", "report", "cover", "inferred") and re.search(r"current|previous|inferred|report", str(r.get("period_label") or ""), re.I))):
            to = int(r["fiscal_year"]) + off[r["report_id"]]
            dated.add(r["id"])
        if to:
            r["fiscal_year"] = years[r["id"]] = to
            if look_at:
                looks[r["id"]] = look_at(r)
    fixes = {r["id"]: fix for r in rows if (fix := value_fix(r) or look_fix(r, looks.get(r["id"])))}
    tons = tons_or_tonnes(rows, {i: value for i, (value, _) in fixes.items()})
    for r in rows:
        if r["id"] in tons:
            right, why = tons[r["id"]]
            if _near(float(r["value"]), right, 0.001):
                fixes.pop(r["id"], None)
            else:
                fixes[r["id"]] = (round(right, 4), f"Corrected from {float(r['value']):,.6g}: {why}.")

    def checked(pre: dict[int, tuple[str, str]] | None = None) -> tuple[list[dict], dict[int, tuple[str, str]]]:
        fixed = [{**r, "value": fixes[r["id"]][0]} if r["id"] in fixes else dict(r) for r in rows]
        seen = {**looks, **{r["id"]: look_at(r) for r in fixed if r["id"] in fixes}} if look_at else None
        if seen:                              # its unit is settled by the other report, not by the caption
            seen.update({i: replace(seen[i], unit="row", value=None, near=False, why={k: v for k, v in seen[i].why.items() if k != "unit"}) for i in tons if i in seen})
        return fixed, company_checks([dict(r) for r in fixed], sector, name, pre=pre, country=country, looks=seen, misfiled=misfiled)

    fixed, checks = checked()
    # Another company's figure is held, not corrected. A correction is kept only when the corrected figure passes every
    # check of its size. Otherwise the stored value stays as it is and the figure is held: its scale is in doubt.
    fixes = {i: f for i, f in fixes.items() if checks.get(i, ("",))[0] not in ("company", "owner")}
    unfit = {i: ("scale", f"The unit beside it names a scale the stored value lacks, but with it applied: {checks[i][1]}")
             for i in fixes if checks.get(i, ("",))[0] in _SCALE_RULES}
    for r in fixed:
        if r["id"] in fixes and r["id"] not in unfit and (why := doubtful_for_office(r["metric"], r["value"], sector)):
            unfit[r["id"]] = ("scale", why)
    # One doubtful unit puts the report's other figures counted the same way in doubt too.
    shaky = {r["report_id"] for r in rows if r["id"] in unfit and "in doubt" in unfit[r["id"]][1]}
    unfit.update({r["id"]: ("scale", "The unit printed in this report is in doubt: another of its figures would be out of proportion with it.")
                  for r in rows if r["id"] in fixes and r["id"] not in unfit and r.get("report_id") in shaky})
    if unfit:
        fixes = {i: f for i, f in fixes.items() if i not in unfit}
        _, checks = checked(unfit)
    # Only a figure that is then shown is corrected: one that is held for its label or its year keeps what was read.
    return Settled(checks, {i: f for i, f in fixes.items() if i not in checks}, renamed, {i: y for i, y in years.items() if i not in checks}, covers, dated)


def company_holds(rows: list[dict], sector: str | None = None, name: str | None = None) -> dict[int, str]:
    """{figure id: reason} for one company: see company_checks."""
    return {rid: why for rid, (_, why) in company_checks([dict(r) for r in rows], sector, name).items()}
