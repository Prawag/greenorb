"""The turnover behind every reported intensity.

"Water intensity per rupee of turnover 65.84" is an amount of its own page divided by the year's turnover. The amount and
the intensity together say which turnover the company divided by, so each of these rows can be checked against the others
of the year, against the turnover printed in the form, and against the years next to it:

  Birlasoft    3,585 t and 0.000000068 t per rupee are a turnover of 5,272 crore; the form says 2,822, and the year before 2,737
  Dixon        20,963 t and 0.03 t per million are 69,877 crore; the form says 6,411
  Devyani      22,956 kl and 0.86 are 26,693, last year's 10,610 kl and 0.57 are 18,614: the 18,523.72 in the form is last year's
  Coal India   30.5 Mt and 227.86 t per crore are 138,253 crore; the "turnover" of 187,456 counts the levies as well

An intensity is worth no more than its amount: where the amount beside it is a part of the company's, or was replaced by a
later report, so is the intensity.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from math import log, log10
from typing import Callable, Iterable

SCOPE2 = ("ghg_scope2", "ghg_scope2_location", "ghg_scope2_market")
AMOUNT_OF = {"intensity_energy_revenue": ("energy_total",), "intensity_water_revenue": ("water_consumption", "water_withdrawal"),
             "intensity_waste_revenue": ("waste_generated",), "intensity_ghg_revenue": ("ghg_scope12_total",)}
# Rules that say an amount is not the company's of that year (and not only that its scale is lost or its page leaves a question open).
_NOT_ITS_OWN = ("label", "rivals", "series", "two_series", "total_vs_parts", "second", "year")
_SCALE_LOST = ("floor", "scale", "scale_step")

SAME = log(1.25)          # two turnovers of one year this near are one: with or without other income, rounded
NEARLY = log(1.15)        # further from two that agree with each other than this, it is another turnover
GROWTH = log(1.6)         # no company here grows or shrinks by more in a year
UNIT = 2.5                # further apart than this, the unit printed beside the intensity is wrong
_FROM = {"own": "amount on its page", "mild": "water withdrawn", "far": "amount of the year"}


@dataclass
class Voice:
    """One statement of a year's turnover, in crore rupees."""
    kind: str                       # the intensity it was worked out from, or "printed"
    report: int | None
    year: int
    turnovers: tuple[float, ...]    # more than one where the page gives several amounts it can have been worked out from
    slack: float                    # how far the rounding of the printed number lets it be off, as a share
    id: int
    row: tuple = ()
    free: bool = False              # its scale was lost, only its digits count
    force: str = "own"              # "own": the amount on its page; "mild": the page gives only the other flow of water; "far": an amount from elsewhere
    others: list["Voice"] = field(default_factory=list)      # the other years of the same row

    def off(self, o: "Voice") -> float:
        """How far apart two statements are (natural logarithm), beyond what rounding explains."""
        best = 99.0
        for a in self.turnovers:
            for b in o.turnovers:
                d = log(a / b)
                if self.free or o.free:
                    d -= round(d / log(10)) * log(10)
                best = min(best, abs(d))
        return max(0.0, best - self.slack - o.slack)

    def near(self, o: "Voice") -> float:
        """Its turnover, the one nearest to the other statement."""
        return min(self.turnovers, key=lambda t: min(abs(log(t / b)) for b in o.turnovers))


def slack(raw: object) -> float:
    """0.02 can stand for anything from 0.015 to 0.025; 227.86 for hardly anything else."""
    m = re.search(r"\d[\d,]*(?:\.(\d+))?", str(raw or ""))
    n = float(m.group(0).replace(",", "")) if m else 0.0
    return min(0.5, 0.5 * 10 ** -len(m.group(1) or "") / n) if n and m else 0.5


def _own_amounts(r: dict, at: dict[tuple, list[dict]], taken: Callable[[dict], bool] = lambda o: True, scaled: Callable[[dict], bool] = lambda o: True) -> list[tuple[float, list[dict]]]:
    """[(amount, its rows)] printed with this intensity: on its page, or where the table runs over, on the one before or after.
    Water per rupee is counted from what was consumed; what was withdrawn is taken only where the page gives nothing else,
    or next to nothing: "131" beside 5,387 withdrawn is a slip (Cartrade), unless one of the two lost its scale (`scaled`)."""
    for page in (r["page"], r["page"] - 1, r["page"] + 1):
        rows = [o for o in at.get((r["report_id"], page, r["fiscal_year"]), []) if o["value"] > 0 and taken(o)]
        of = lambda *ms: [o for o in rows if o["metric"] in ms]      # noqa: B023, E731
        if r["metric"] == "intensity_ghg_revenue":
            out = [(t["value"], [t]) for t in of("ghg_scope12_total")]
            out += [(a["value"] + b["value"], [a, b]) for a in of("ghg_scope1") for b in of(*SCOPE2)]
        elif r["metric"] == "intensity_water_revenue":
            drawn = max((o["value"] for o in of("water_withdrawal")), default=0.0)
            used = [o for o in of("water_consumption") if o["value"] >= 0.05 * drawn or not scaled(o)]
            out = [(o["value"], [o]) for o in used or of("water_withdrawal")]
        else:
            out = [(o["value"], [o]) for o in of(*AMOUNT_OF[r["metric"]])]
        if out:
            return out
    return []


def _place(rows: Iterable[dict]) -> dict[tuple, list[dict]]:
    at: dict[tuple, list[dict]] = {}
    for r in rows:
        if r.get("page") and r.get("report_id") is not None:
            at.setdefault((r["report_id"], r["page"], r["fiscal_year"]), []).append(r)
    return at


def with_their_amounts(rows: list[dict], found: dict[int, tuple[str, str]]) -> dict[int, str]:
    """Intensities worked out from an amount of their page that is not the company's: "Water intensity per rupee of turnover
    65.84" under the 1,092,241 kl of Exide's plants in water-stressed areas, or tonnes that a later report replaced."""
    at, out = _place(rows), {}
    for r in rows:
        if r["metric"] not in AMOUNT_OF or r["id"] in found or r.get("verified") or not r.get("page"):
            continue
        amounts = _own_amounts(r, at)
        if amounts and all(any(p["id"] in found and found[p["id"]][0] in _NOT_ITS_OWN for p in parts) for _, parts in amounts):
            bad = next(p for p in amounts[0][1] if p["id"] in found and found[p["id"]][0] in _NOT_ITS_OWN)
            out[r["id"]] = f"It is worked out from an amount on its page that is held itself: {found[bad['id']][1]}"
    return out


def _elsewhere(r: dict, rows: list[dict], found: dict[int, tuple[str, str]]) -> list[tuple[float, list[dict]]]:
    """The company's amount for the year where the page of the intensity gives none: of the same report if it has one."""
    live = [o for o in rows if o["id"] not in found and o["fiscal_year"] == r["fiscal_year"] and o["value"] > 0]
    of = lambda *ms: sorted((o for o in live if o["metric"] in ms), key=lambda o: (o.get("report_id") == r["report_id"], tuple(o.get("rank") or ())), reverse=True)[:1]      # noqa: E731
    if r["metric"] != "intensity_ghg_revenue":
        return [(o["value"], [o]) for o in of(AMOUNT_OF[r["metric"]][0])]
    if (t := of("ghg_scope12_total")):
        return [(t[0]["value"], t)]
    a, b = of("ghg_scope1"), next((x for m in SCOPE2 if (x := of(m))), [])
    return [(a[0]["value"] + b[0]["value"], [*a, *b])] if a and b else []


def _voices(rows: list[dict], found: dict[int, tuple[str, str]], unsure: set[int], other: set[int]) -> list[Voice]:
    at = _place(rows)
    rule = lambda r: found.get(r["id"], ("",))[0]       # noqa: E731
    out: list[Voice] = []
    by_row: dict[tuple, list[Voice]] = {}
    for r in rows:
        if r["value"] <= 0:
            continue
        if r["metric"] == "revenue" and not rule(r):
            out.append(Voice("printed", r.get("report_id"), r["fiscal_year"], (r["value"],), 0.0, r["id"]))
        elif r["metric"] in AMOUNT_OF and rule(r) in ("", *_SCALE_LOST) and r.get("page"):
            row = (r["report_id"], r["page"], r["metric"], r.get("quote"))
            # A part of the company beside the total ("Total energy from renewable sources"), or a row that may be anything, says nothing.
            own = _own_amounts(r, at, lambda o: rule(o) != "label" and (not rule(o) or o["id"] not in other), lambda o: o["id"] not in unsure and rule(o) not in _SCALE_LOST)
            amounts = own or _elsewhere(r, rows, found)
            if not amounts:
                continue
            force = "far" if not own else "mild" if any(p["metric"] == "water_withdrawal" for _, parts in amounts for p in parts) else "own"
            lost = bool(rule(r)) or r["id"] in unsure or any(rule(p) in _SCALE_LOST or p["id"] in unsure for _, parts in amounts for p in parts)
            v = Voice(r["metric"], r["report_id"], r["fiscal_year"], tuple(sorted({a / r["value"] for a, _ in amounts})), slack(r.get("raw_value")), r["id"], row, lost, force)
            out.append(v)
            by_row.setdefault(row, []).append(v)
    firm = [v for v in out if not v.free and v.force == "own"]
    for vs in by_row.values():
        for v in vs:
            v.others = [o for o in vs if o.year != v.year]
        # A row whose amounts lost their scale ("2,833.05" lakh cubic metres): one of its years beside a firm turnover shows which.
        if all(v.free for v in vs):
            for v in vs:
                if (o := next((o for o in firm if o.year == v.year and o.kind != v.kind and o.off(v) <= 0.03), None)):
                    k = 10.0 ** round(log10(o.turnovers[0] / v.turnovers[0]))
                    for w in vs:
                        w.turnovers, w.free = tuple(t * k for t in w.turnovers), False
                    break
    return out


def turnover_holds(rows: list[dict], found: dict[int, tuple[str, str]], unsure: set[int] = frozenset(), other: set[int] = frozenset()) -> dict[int, str]:
    """{figure id: reason} for the intensities and the turnovers that do not go together. `unsure` are the figures whose
    unit is in doubt, `other` those whose label is not surely the total's."""
    out: dict[int, str] = {}
    held = {r["id"] for r in rows if r["id"] in found or r.get("verified")}
    every = _voices(rows, found, set(unsure), set(other))
    say = lambda v, o: f"{v.near(o):,.0f}"        # noqa: E731
    gone = lambda v: v.id in out                  # noqa: E731

    def drop(v: Voice, why: str) -> None:
        out.setdefault(v.id, why)

    # The turnover of the year before: the form asks for it to decide whether the law on social spending applies.
    for p in [v for v in every if v.kind == "printed"]:
        mine = [v for v in every if v.kind != "printed" and v.report == p.report and v.slack <= 0.02 and v.force == "own"]
        now, before = [v for v in mine if v.year == p.year], [v for v in mine if v.year == p.year - 1]
        if now and before and min(v.off(p) for v in before) <= 0.007 and min(v.off(p) for v in now) > 0.03:
            drop(p, f"It is the turnover of the year before: this report's own intensities are worked out with it for {p.year - 1}, and with another for {p.year}.")

    for _ in range(6):
        n = len(out)
        years: dict[int, list[Voice]] = {}
        for v in every:
            if not gone(v):
                years.setdefault(v.year, []).append(v)
        # Tens or thousands of times apart, the unit printed beside one of them is wrong, and beside all of its report
        # ("GJ per rupee" for GJ per thousand rupees): what more sources say is right.
        for year, vs in years.items():
            firm = [v for v in vs if not v.free and v.force != "mild"]
            source = lambda v: "printed" if v.kind == "printed" else v.report      # noqa: E731
            for v in firm:
                near, far = {source(o) for o in firm if o.off(v) <= log(3)}, [o for o in firm if o.off(v) > log(8)]
                if v.kind != "printed" and (against := {source(o) for o in far} - {source(v)}) and len(against) > len(near) and all(o.off(far[0]) <= log(3) for o in far):
                    drop(v, f"With the {_FROM[v.force]} it gives a turnover of {say(v, far[0])} crore for {year}, where the company's other figures give {say(far[0], v)}: the unit printed beside it is wrong.")
        years = {y: [v for v in vs if not gone(v)] for y, vs in years.items()}
        # Two that agree with each other outweigh a third.
        for year, vs in years.items():
            for v in vs:
                rest = [o for o in vs if o.kind != v.kind]
                if any(o.off(v) <= NEARLY for o in rest):
                    continue
                pair = next(((a, b) for a in rest for b in rest if a.kind < b.kind and not a.free and not b.free and a.off(b) <= 0.03), None)
                if pair is None:
                    continue
                if v.kind == "printed":
                    drop(v, f"Another turnover than the one the company's own intensities for {year} are worked out with ({say(*pair)} crore).")
                elif v.force != "mild" and all(o.off(v) > SAME for o in rest):
                    drop(v, f"With the {_FROM[v.force]} it gives a turnover of {say(v, pair[0])} crore; the company's other figures for {year} give {say(*pair)}.")
        if len(out) > n:
            # Its row is worked out with another turnover in the other years too, unless something speaks for them.
            for v in [v for vs in years.values() for v in vs if v.row and not gone(v) and any(gone(o) for o in v.others)]:
                if not any(o.kind != v.kind and not gone(o) and o.off(v) <= SAME for o in years[v.year]):
                    drop(v, f"The same row's figure for {next(o.year for o in v.others if gone(o))} does not go with that year's turnover, and nothing confirms this one.")
            continue
        # One against one.
        for year, vs in years.items():
            for v in vs:
                if v.kind == "printed" or v.free or v.force == "mild" or gone(v):
                    continue
                rest = [o for o in vs if o.kind != v.kind and not o.free and o.force == "own" and not gone(o)]
                beside = [o for o in v.others if abs(o.year - year) == 1]
                steady = not beside or any(v.off(o) <= GROWTH for o in beside)
                if rest and not any(o.off(v) <= SAME for o in rest):
                    o = min(rest, key=lambda o: o.off(v))       # noqa: B023
                    if o.kind == "printed":
                        ratio = max(v.near(o) / o.near(v), o.near(v) / v.near(o))
                        if ratio > UNIT or not steady or v.force == "far":
                            drop(v, f"With the {_FROM[v.force]} it gives a turnover of {say(v, o)} crore for {year}; the company states {say(o, v)}.")
                        else:
                            drop(o, f"Another turnover than the one the company's own intensity for {year} is worked out with ({say(v, o)} crore).")
                    elif v.force == "far":
                        drop(v, f"With the {_FROM[v.force]} it gives a turnover of {say(v, o)} crore for {year}; the company's other intensity gives {say(o, v)}.")
                    else:
                        next_ = [x for x in o.others if abs(x.year - year) == 1]
                        calm = not next_ or any(o.off(x) <= GROWTH for x in next_)
                        for w, fine in ((v, steady and not calm), (o, calm and not steady)):
                            if not fine:
                                drop(w, f"The company's own intensities for {year} are worked out with two turnovers, {say(v, o)} and {say(o, v)} crore: one of the two is wrong.")
                    continue
                near = [o for y in (year - 1, year + 1) for o in years.get(y, []) if not o.free and o.force == "own" and o.row != v.row and not gone(o)]
                if not rest and near and not any(o.off(v) <= log(2.5) for o in near):
                    drop(v, f"With the {_FROM[v.force]} it gives a turnover of {say(v, near[0])} crore for {year}; the company's other years are around {say(near[0], v)}.")
        if len(out) == n:
            break
    # What is wrong with one year of a row, its unit most often, is wrong with the years that nothing speaks for.
    for v in [v for v in every if v.row and not gone(v) and any(gone(o) for o in v.others)]:
        if not any(o.kind != v.kind and o.year == v.year and not gone(o) and o.off(v) <= SAME for o in every):
            drop(v, f"The same row's figure for {next(o.year for o in v.others if gone(o))} does not go with that year's turnover, and nothing confirms this one.")
    return {i: why for i, why in out.items() if i not in held}


# The rows of the water question in India's form.
_WATER_ROW = re.compile(r"\btotal\s+volume\s+of\s+water\s+(?:withdrawal|consumption)|\bwater\s+intensity\s+per\s+(?:crore\s+|million\s+|lakh\s+)?rupees?\s+of\s+turnover", re.I)
_EMISSIONS_ROW = re.compile(r"break-?\s*(?:up|down)\s+of\s+the|\btotal\s+scope\s*1\s+and\s+scope\s*2\s+emissions?\s+(?:intensity\s+)?per\s+rupee", re.I)


_WASTE_ROW = re.compile(r"\(\s*A\s*\+\s*B\s*\+\s*C\s*\+\s*D\s*\+\s*E\s*\+\s*F\s*\+\s*G", re.I)


def second_water_table(rows: list[dict], found: dict[int, tuple[str, str]]) -> dict[int, str]:
    """India's form asks for water twice in the same words: for the whole company before emissions and waste, and for the
    sites in water-stressed areas after them. The heading of the second table is often on the page before, or lost between
    two columns (DLF, Dalmia Bharat, Persistent, Exide), but it always comes after the emissions."""
    emissions: dict[int, set[int]] = {}
    for r in rows:
        if r.get("page") and ((r["metric"] in ("ghg_scope1", "ghg_scope2", "intensity_ghg_revenue") and _EMISSIONS_ROW.search(r.get("quote") or ""))
                              or (r["metric"] == "waste_generated" and _WASTE_ROW.search(r.get("quote") or ""))):
            emissions.setdefault(r["report_id"], set()).add(r["page"])
    # Only the first table adds its sources up: "(i + ii + iii + iv + v)". A chapter on water can print it again anywhere.
    adds_up = {(r["report_id"], r["page"]) for r in rows if r["metric"] == "water_withdrawal" and r.get("page") and re.search(r"\(\s*i\s*\+\s*ii", r.get("quote") or "", re.I)}
    first: dict[tuple, list[dict]] = {}
    out: dict[int, str] = {}
    late = []
    for r in rows:
        if not r["metric"].startswith(("water_", "intensity_water")) or not r.get("page") or not _WATER_ROW.search(r.get("quote") or ""):
            continue
        pages = emissions.get(r["report_id"], ())
        # An assurance statement in front of the form lists the emissions too: the form's own still follow then.
        if (r["report_id"], r["page"]) not in adds_up and any(p < r["page"] <= p + 10 for p in pages) and not any(r["page"] <= p <= r["page"] + 10 for p in pages):
            late.append(r)
        else:
            first.setdefault((r["report_id"], r["metric"], r["fiscal_year"]), []).append(r)
    for r in late:
        if r["id"] in found or r.get("verified") or any(abs(o["value"] - r["value"]) <= 0.005 * r["value"] for o in first.get((r["report_id"], r["metric"], r["fiscal_year"]), ())):
            continue                       # every site of the company is in such an area
        out[r["id"]] = "The form's second water table, which follows emissions and waste: sites in water-stressed areas only."
    return out
