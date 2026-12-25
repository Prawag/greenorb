"""Integrity signals, disclosure facts and reader notes.

Three different things used to be called "flags". They are kept apart here, because only the first says
something about a company:

  signal      Something in the company's own numbers or claims: a jump over the last year, a total that does
              not equal its parts, a figure restated between reports, a zero market-based Scope 2, a
              carbon-neutral claim that rests on offsets, a distant net-zero pledge with no nearer milestone.
              Public. Raised only on evidence printed in the report, never on something GreenOrb failed to find.
  disclosure  A plain fact about what the report covers (no Scope 3 total, no external assurance). Public as
              coverage, never counted as a flag.
  reader      A note on GreenOrb's own reading (no figures found, two readings disagree, a unit looks wrong).
              For reviewers only: a reading problem is ours, not the company's.

Every rule is deterministic and attaches the evidence (pages, quotes, numbers) a reviewer needs.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from .signals import Assurance, Claims
from .tables import Candidate
from .units import SUSPECT_BELOW, suspiciously_small

SCOPE2_KEYS = ("ghg_scope2_market", "ghg_scope2_location", "ghg_scope2")

# Raise this when a signal's rule changes: stored signals from an older version stay hidden until `reflag`
# has checked them against the current rule (see esg.public_flags, migration 017).
# 3: claims need the company's own stated status or pledge; restatements only on the later report
# 4: a signal needs figures that pass the cross-checks (audit.py): not held, and under a row label that reads as
#    the metric. A restatement is a signal from 25%, not 5%.
# 5: the row label checks also cover part rows (one source, place or business), running text and index pages.
RULES_VERSION = 5

SIGNALS = frozenset({"YOY_SWING", "SCOPE_SUM_MISMATCH", "RESTATEMENT", "MARKET_SCOPE2_ZERO", "SCOPE1_NIL",
                     "NET_ZERO_NO_INTERIM", "NEUTRALITY_VIA_OFFSETS"})
DISCLOSURE = frozenset({"SCOPE3_NOT_REPORTED", "NO_ASSURANCE"})

# A real year-on-year change or restatement stays within these; beyond them one of the two figures was misread
# (a dropped "thousand", a ratio read as a total), which is a reader note, not a finding about the company.
SPIKE_MIN = 0.5          # +50% or -50% over the last year
SPIKE_MAX_RATIO = 5.0    # more than five-fold either way is a reading problem until a reviewer says otherwise
# Under a quarter, two reports differing is the ordinary correction of a method or a boundary, not a finding.
RESTATED_MIN, RESTATED_MAX_RATIO = 0.25, 1.5
SUM_TOLERANCE, SUM_MAX_RATIO = 0.02, 1.5
NET_ZERO_DISTANT = 2040  # a pledge for an earlier year is itself a near-term target
MIN_PAGES_FOR_ABSENCE = 20


def audience(code: str) -> str:
    return "signal" if code in SIGNALS else "disclosure" if code in DISCLOSURE else "reader"


def power_of_ten(ratio: float) -> bool:
    """True when two figures differ by about 10, 100, 1,000 ... times: the mark of a unit or scale read wrongly."""
    r = max(ratio, 1 / ratio) if ratio > 0 else 0
    return any(abs(r / t - 1) <= 0.03 for t in (10, 100, 1000, 1e4, 1e5, 1e6))


def spike_ok(metric: str, before: float, after: float, *, same_table: bool) -> bool:
    """A year-on-year change worth showing: both years printed side by side in one table, at least 1,000 t,
    up or down by half or more, and not so large that a misread unit is the likelier explanation."""
    if not same_table or min(before, after) <= 0 or max(before, after) < 1000 or metric == "ghg_scope3":
        return False            # Scope 3 jumps when categories are added, which is better disclosure
    ratio = after / before
    if max(ratio, 1 / ratio) >= SPIKE_MAX_RATIO or power_of_ten(ratio):
        return False
    change = ratio - 1
    if metric == "ghg_scope2_market" and change < 0:
        return False            # market-based Scope 2 falls when certificates are bought; rule 8 covers the zero case
    return abs(change) >= SPIKE_MIN


def sum_mismatch_ok(total: float, parts: float, *, same_table: bool) -> bool:
    """A printed Scope 1 + 2 total that is close to its parts but not equal to them."""
    if not same_table or total <= 0 or parts <= 0:
        return False
    ratio = total / parts
    return abs(ratio - 1) > SUM_TOLERANCE and 1 / SUM_MAX_RATIO <= ratio <= SUM_MAX_RATIO


def restatement_ok(now: float, earlier: float, *, both_tables: bool) -> bool:
    if not both_tables or min(now, earlier) <= 0:
        return False
    ratio = max(now, earlier) / min(now, earlier)
    return 1 + RESTATED_MIN < ratio <= RESTATED_MAX_RATIO


def net_zero_gap(claims: Claims) -> bool:
    """A net-zero pledge of the company's own for 2040 or later, in a document read in full, with no nearer
    target anywhere in it."""
    return bool(claims.net_zero_year and claims.net_zero_year >= NET_ZERO_DISTANT and not claims.has_interim_target
                and claims.pages_with_text >= MIN_PAGES_FOR_ABSENCE and claims.pages_with_text >= 0.6 * claims.pages_scanned)


@dataclass
class Flag:
    code: str
    severity: str  # info | low | medium | high
    title: str
    detail: str
    evidence: dict = field(default_factory=dict)
    metric: tuple[str, int] | None = None  # (metric, fiscal_year) to link to a stored metric row

    @property
    def audience(self) -> str:
        return audience(self.code)


def _fmt(v: float | None, unit: str = "tCO2e") -> str:
    if v is None:
        return "n/a"
    return f"{v:,.0f} {unit}" if abs(v) >= 100 else f"{v:,.2f} {unit}"


def _primary_by_key(cands: list[Candidate]) -> dict[tuple[str, int], Candidate]:
    """Best non-rejected value per (metric, year): consolidated > unspecified > standalone, then confidence."""
    best: dict[tuple[str, int], Candidate] = {}
    order = {"consolidated": 0, "": 1, "standalone": 2}
    for c in cands:
        if c.status == "rejected" or c.value is None:
            continue
        k = (c.metric, c.fiscal_year)
        cur = best.get(k)
        rank = (order.get(c.boundary or "", 1), -c.confidence)
        if cur is None or rank < (order.get(cur.boundary or "", 1), -cur.confidence):
            best[k] = c
    return best


def evaluate(
    cands: list[Candidate],
    *,
    report_year: int | None,
    assurance: Assurance,
    claims: Claims,
    conflicts: list[dict],
    history: dict[tuple[str, int], dict],
    chart_pages: list[int] | tuple = (),
) -> list[Flag]:
    """`history` maps (metric, year) -> {"value", "report_id", "page"} from the company's other reports."""
    flags: list[Flag] = []
    best = _primary_by_key(cands)
    years = sorted({y for (_, y) in best}, reverse=True)
    latest = report_year if report_year in years else (years[0] if years else report_year)
    has = lambda m, y=latest: (m, y) in best  # noqa: E731
    ghg_found = any(m.startswith("ghg_") for (m, _) in best)

    # 1. No GHG figures at all.
    if not ghg_found:
        flags.append(Flag("NO_GHG_DATA", "info", "No GHG emissions figures found",
                          "Neither the table parser nor the LLM found Scope 1/2/3 figures. The report may not disclose them, "
                          "or they sit in charts/images. Check the report manually."))

    # 1b. Pages about emissions or resources that are mostly charts, while no figure was read from them.
    cited = {c.page for c in best.values()}
    charts = [p for p in chart_pages if p not in cited]
    if charts and not ghg_found:
        flags.append(Flag("FIGURES_IN_CHART", "low", "Figures may be shown only in charts",
                          f"Page{'s' if len(charts) > 1 else ''} {', '.join(map(str, charts[:8]))} discuss emissions, energy, water or waste and are "
                          "mostly drawings or pictures. Numbers drawn as bars or lines cannot be read from the text layer; read them from the page.",
                          {"page": charts[0], "pages": charts[:8]}))

    # 2. Assurance. What the report states is a disclosure fact; a statement GreenOrb did not find is a reader note.
    if ghg_found and assurance.level == "none":
        flags.append(Flag("NO_ASSURANCE", "info", "Emissions data is not externally assured",
                          "The report states that no independent assessment or assurance was carried out.",
                          {"page": assurance.page, "quote": assurance.quote}))
    elif ghg_found and assurance.level == "unknown" and not assurance.provider:
        flags.append(Flag("ASSURANCE_NOT_FOUND", "info", "No assurance statement found",
                          "No limited or reasonable assurance statement covering environmental data was detected."))

    # 3. Scope 1 printed as nil while Scope 2 is reported (common in BRSR filings, e.g. "-" in the Scope 1 row).
    #    A Scope 1 that was simply not found is a reader note.
    for y in years[:1]:
        s2 = next((best[(k, y)] for k in SCOPE2_KEYS if (k, y) in best), None)
        nil_s1 = next((c for c in cands if c.metric == "ghg_scope1" and c.fiscal_year == y and c.value is None), None)
        if s2 and not has("ghg_scope1", y):
            if nil_s1:
                flags.append(Flag("SCOPE1_NIL", "low", "Scope 1 emissions printed as nil",
                                  f"Scope 2 is reported for FY{y} ({_fmt(s2.value)}) but Scope 1 is printed as '-' / nil. Almost every "
                                  "operating company has some direct emissions (fuel, refrigerants, vehicles).",
                                  {"page": nil_s1.page, "quote": nil_s1.quote}, ("ghg_scope1", y)))
            else:
                flags.append(Flag("SCOPE1_NOT_FOUND", "info", "Scope 1 emissions not found",
                                  f"Scope 2 was read for FY{y} ({_fmt(s2.value)}) but no Scope 1 figure was.",
                                  {"page": s2.page, "quote": s2.quote}))

    # 4. Scope 3 not reported.
    if latest and has("ghg_scope1") and not has("ghg_scope3"):
        flags.append(Flag("SCOPE3_NOT_REPORTED", "info", "Scope 3 emissions not reported",
                          f"Scope 1 and 2 are disclosed for FY{latest} but no Scope 3 total was found. For most sectors "
                          "Scope 3 is the largest share of the footprint."))

    # 5. A printed Scope 1 + 2 total that does not equal its parts. Counted against the company only when all
    #    three figures come from one table and the gap is one a real total could have; a total far from its
    #    parts was read from the wrong row or unit.
    for (m, y), tot in best.items():
        if m != "ghg_scope12_total" or not has("ghg_scope1", y) or not tot.value:
            continue
        s1 = best[("ghg_scope1", y)]
        options = [best[(k, y)] for k in SCOPE2_KEYS if (k, y) in best]
        if not options or any(abs(tot.value - (s1.value + o.value)) <= SUM_TOLERANCE * tot.value for o in options):
            continue
        s2 = min(options, key=lambda o: abs(tot.value - (s1.value + o.value)))
        same_table = all(c.page == tot.page and c.method == "table" for c in (tot, s1, s2))
        detail = (f"Reported total {_fmt(tot.value)} vs Scope 1 {_fmt(s1.value)} + Scope 2 "
                  + " / ".join(_fmt(o.value) for o in options) + ".")
        if sum_mismatch_ok(tot.value, s1.value + s2.value, same_table=same_table):
            flags.append(Flag("SCOPE_SUM_MISMATCH", "low", f"Scope 1 + 2 total does not add up (FY{y})", detail,
                              {"page": tot.page, "quote": tot.quote, "total": tot.value, "parts": s1.value + s2.value}, (m, y)))
        else:
            flags.append(Flag("READING_CHECK", "info", f"Scope 1 + 2 total and its parts need checking (FY{y})",
                              detail + " They were read from different places, or differ by more than a real total would.",
                              {"page": tot.page, "quote": tot.quote, "total": tot.value, "parts": s1.value + s2.value}, (m, y)))

    # 6. A jump over the last year: the report's latest year against the one before, as its own table prints them.
    for metric in ("ghg_scope1", *SCOPE2_KEYS, "ghg_scope3", "ghg_scope12_total"):
        series = sorted(((y, best[(metric, y)]) for (m, y) in best if m == metric), key=lambda t: t[0])
        for (y0, a), (y1, b) in zip(series, series[1:]):
            if y1 - y0 != 1 or not a.value or not b.value or max(a.value, b.value) < 1000 or min(a.value, b.value) <= 0:
                continue
            change = (b.value - a.value) / a.value
            if abs(change) < SPIKE_MIN:
                continue
            name = metric.replace("ghg_", "").replace("_", " ")
            same_table = a.page == b.page and a.method == "table" and b.method == "table"
            evidence = {"page": b.page, "quote": b.quote, "from": a.value, "to": b.value, "from_page": a.page}
            if y1 == series[-1][0] and spike_ok(metric, a.value, b.value, same_table=same_table):
                flags.append(Flag("YOY_SWING", "medium" if change >= 1 else "low",
                                  f"{'Increase' if change > 0 else 'Drop'} of {abs(change):.0%} in {name} (FY{y0}→FY{y1})",
                                  f"FY{y0}: {_fmt(a.value)} → FY{y1}: {_fmt(b.value)}, both as printed on page {b.page}. A change this large "
                                  "usually comes with a note on a boundary change, an acquisition or a change of method; check the report's notes.",
                                  evidence, (metric, y1)))
            elif metric != "ghg_scope3" and (max(b.value / a.value, a.value / b.value) >= SPIKE_MAX_RATIO or not same_table):
                flags.append(Flag("READING_CHECK", "info", f"{name.capitalize()} changes {abs(change):.0%} between FY{y0} and FY{y1}",
                                  f"FY{y0}: {_fmt(a.value)} (p.{a.page}) → FY{y1}: {_fmt(b.value)} (p.{b.page}). The two figures were read from "
                                  "different places or differ by more than a company changes in a year; one may be in another unit.",
                                  evidence, (metric, y1)))

    # 7. A figure that differs from what an earlier report printed for the same year. Between 5% and 50% apart it
    #    is a restatement; further apart, one of the two readings is in another unit.
    for (m, y), c in best.items():
        prev = history.get((m, y))
        if not prev or not prev.get("value") or not c.value:
            continue
        hi, lo = max(prev["value"], c.value), min(prev["value"], c.value)
        if lo <= 0 or hi / lo <= 1 + RESTATED_MIN:
            continue
        name = m.replace("ghg_", "").replace("_", " ").title()
        evidence = {"page": c.page, "previous_report_id": prev["report_id"], "previous_value": prev["value"], "value": c.value}
        both_tables = c.method == "table" and prev.get("method", "table") == "table"
        if restatement_ok(c.value, prev["value"], both_tables=both_tables):
            flags.append(Flag("RESTATEMENT", "low", f"{name} for FY{y} differs from an earlier report",
                              f"This report: {_fmt(c.value, c.unit)} (p.{c.page}). Earlier report #{prev['report_id']}: "
                              f"{_fmt(prev['value'], c.unit)}. Restatements should be explained in the report.", evidence, (m, y)))
        elif hi / lo > RESTATED_MAX_RATIO:
            flags.append(Flag("READING_CHECK", "info", f"{name} for FY{y} is read differently in two reports",
                              f"This report: {_fmt(c.value, c.unit)} (p.{c.page}). Earlier report #{prev['report_id']}: "
                              f"{_fmt(prev['value'], c.unit)}. Too far apart for a restatement; one reading is probably in another unit.",
                              evidence, (m, y)))

    # 8. Market-based Scope 2 of zero.
    for y in years[:1]:
        mk, loc = best.get(("ghg_scope2_market", y)), best.get(("ghg_scope2_location", y))
        if mk and mk.value == 0 and loc and loc.value > 0:
            flags.append(Flag("MARKET_SCOPE2_ZERO", "low", "Market-based Scope 2 reported as zero",
                              f"Location-based Scope 2 is {_fmt(loc.value)}. A zero market-based figure relies on renewable "
                              "certificates or PPAs; check their quality and additionality.", {"page": mk.page}, ("ghg_scope2_market", y)))

    # 9. The company's own net-zero pledge for 2040 or later with no nearer target anywhere in the document.
    if net_zero_gap(claims):
        flags.append(Flag("NET_ZERO_NO_INTERIM", "low", f"Net-zero by {claims.net_zero_year} without an interim target",
                          "The report commits the company to net zero, and no nearer milestone was found anywhere in it: no "
                          "percentage cut by a year before 2040, no interim or near-term target, no science-based target. "
                          "Long-dated pledges without milestones are a common greenwashing pattern.",
                          {"page": claims.net_zero_page, "quote": claims.net_zero_quote, "pages_read": claims.pages_with_text}))

    # 10. The company says it is carbon or climate neutral, and the same passage names offsets, credits or certificates.
    if claims.carbon_neutral_claim and claims.offsets_mentioned:
        flags.append(Flag("NEUTRALITY_VIA_OFFSETS", "low", "Carbon-neutral claim that rests on offsets or certificates",
                          "The report says the company is carbon or climate neutral, and the same passage names offsets, carbon "
                          "credits or renewable energy certificates. Check how much of the claim depends on them.",
                          {"page": claims.neutral_page, "quote": claims.neutral_quote}))

    # 11. Ambiguous units.
    amb = [c for c in best.values() if c.unit_ambiguous]
    if amb:
        c = amb[0]
        flags.append(Flag("UNIT_AMBIGUOUS", "info", "Unit 'MT' interpreted as metric tonnes",
                          f"'{c.raw_unit}' can mean metric tonnes or megatonnes. GreenOrb read it as metric tonnes "
                          f"(e.g. {c.metric} FY{c.fiscal_year} = {_fmt(c.value)}). Verify against the report.",
                          {"page": c.page, "quote": c.quote}, (c.metric, c.fiscal_year)))

    # 12. A company-wide total too small to be one: usually a dropped scale word or a ratio read as a total.
    small = [c for (m, y), c in sorted(best.items(), key=lambda kv: -kv[0][1]) if suspiciously_small(m, c.value)]
    for c in small[:3]:
        flags.append(Flag("UNIT_SCALE_SUSPECT", "info", f"{c.metric.replace('_', ' ')} for FY{c.fiscal_year} looks too small",
                          f"Read as {_fmt(c.value, c.unit)}, below {SUSPECT_BELOW[c.metric]:g} {c.unit} for a whole company. The table may state "
                          "its figures in thousands, lakh, crore or millions, or this row may be a ratio. Check the unit on the page.",
                          {"page": c.page, "quote": c.quote, "value": c.value}, (c.metric, c.fiscal_year)))

    # 12b. Too small for the workforce the same report states: a person drinks about 0.75 m3 of water a year
    # and an office uses about 1 MWh of energy per employee, so a whole company below these misread its unit.
    per_head = {"water_withdrawal": (1.0, "m³"), "water_consumption": (1.0, "m³"), "energy_total": (0.2, "MWh")}
    flagged = {c.metric for c in small}
    for (m, y), c in sorted(best.items(), key=lambda kv: -kv[0][1]):
        staff = best.get(("employees_total", y))
        if m not in per_head or m in flagged or not staff or not staff.value or c.value is None or staff.value < 50:
            continue
        floor, unit = per_head[m]
        if c.value / staff.value < floor:
            flagged.add(m)
            flags.append(Flag("UNIT_SCALE_SUSPECT", "info", f"{m.replace('_', ' ')} for FY{y} is too small for {staff.value:,.0f} employees",
                              f"Read as {_fmt(c.value, c.unit)}, which is {c.value / staff.value:.2g} {unit} per employee. The table probably states "
                              "its figures in lakh, thousands or millions. Check the unit on the page.",
                              {"page": c.page, "quote": c.quote, "value": c.value, "employees": staff.value}, (m, y)))

    # 13. Table parser and LLM disagree.
    for cf in conflicts[:5]:
        flags.append(Flag("EXTRACTION_CONFLICT", "info", f"Two readings disagree for {cf['metric']} FY{cf['fiscal_year']}",
                          f"Table parser: {_fmt(cf['table_value'], cf['unit'])} (p.{cf['table_page']}); "
                          f"LLM: {_fmt(cf['llm_value'], cf['unit'])} (p.{cf['llm_page']}). The table reading is used; please verify.",
                          cf, (cf["metric"], cf["fiscal_year"])))
    return flags
