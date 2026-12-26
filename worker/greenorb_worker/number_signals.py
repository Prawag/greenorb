"""The signals about a company's numbers, worked out from the figures that are public now.

They used to be written when a report was read and to keep the numbers of that day. A rehearsal on 26 December 2026 still
showed "Location-based Scope 2 is 5.00 tCO2e" (BHP: five million tonnes, corrected since), "Revenue for FY2022 differs" for
figures of two years, and the same jump twice where two reports print it. So a company's signals are worked out again every
time its figures are checked (db.audit_company), from what is shown and nothing else:

  YOY_SWING           the latest year against the one before, both printed side by side in one table: half as much again, or
                      half as much less. One for Scope 1 and one for Scope 2; older years are history, which the chart shows.
  RESTATEMENT         a year of the last four that a later report gives with another number, 25 to 50 % away; the latest such
                      year. Both numbers are proven, and counted the same way.
  MARKET_SCOPE2_ZERO  market-based Scope 2 of nothing beside a location-based one of 100 t or more, in the latest year.

SCOPE1_NIL (a dash printed for Scope 1) has no number to work it out from. It stays until a figure answers it. A total that
is not the sum of its parts (SCOPE_SUM_MISMATCH) is no longer a signal: the checks hold such a total, and what was left on
26 December was AMD's market-based total beside the one Scope 2 we show, the location-based.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from .flags import _fmt, prints_nil, RESTATED_MAX_RATIO, RESTATED_MIN, SPIKE_MAX_RATIO, SPIKE_MIN
from .metrics import METRICS

CODES = ("YOY_SWING", "RESTATEMENT", "MARKET_SCOPE2_ZERO", "SCOPE1_NIL", "SCOPE_SUM_MISMATCH")
NAMES = {"ghg_scope1": "Scope 1", "ghg_scope2": "Scope 2", "ghg_scope2_location": "Scope 2 (location-based)", "ghg_scope2_market": "Scope 2 (market-based)",
         "ghg_scope12_total": "Scope 1 + 2", "energy_total": "Energy use", "water_withdrawal": "Water withdrawal", "water_consumption": "Water consumption",
         "waste_generated": "Waste"}
SCOPE2 = ("ghg_scope2_location", "ghg_scope2", "ghg_scope2_market")
# Below this a restatement is small change: a holding company's 27 and 35 tonnes.
RESTATED_FROM = {"energy_total": 1_000.0, "water_withdrawal": 10_000.0, "water_consumption": 10_000.0, "waste_generated": 100.0}
REPLACED = "The company's reports give"            # audit.rival_holds: a proven figure that a later report replaced


def power_of_ten(ratio: float) -> bool:
    """True when two figures differ by about 10, 100, 1,000 ... times: the mark of a unit or scale read wrongly."""
    r = max(ratio, 1 / ratio) if ratio > 0 else 0
    return any(abs(r / t - 1) <= 0.03 for t in (10, 100, 1000, 1e4, 1e5, 1e6))


def spike_ok(metric: str, before: float, after: float) -> bool:
    """A year-on-year change worth showing: at least 1,000 t, up or down by half or more, and not so large that a misread
    unit is the likelier explanation."""
    if min(before, after) <= 0 or max(before, after) < 1000:
        return False
    ratio = after / before
    if max(ratio, 1 / ratio) >= SPIKE_MAX_RATIO or power_of_ten(ratio):
        return False
    if metric == "ghg_scope2_market" and ratio < 1:
        return False            # market-based Scope 2 falls when certificates are bought; MARKET_SCOPE2_ZERO covers the zero
    return abs(ratio - 1) >= SPIKE_MIN


def rounded_away(row: dict) -> bool:
    """A number printed with so few digits that rounding alone moves it by a tenth: Equinor's 0.3 and 0.1 million tonnes."""
    raw = re.sub(r"[^\d.,]", "", str(row.get("raw_value") or "")).strip(".,")
    cut = re.search(r"[.,](\d{1,2})$", raw)
    number = float(re.sub(r"\D", "", raw) or 0) / 10 ** (len(cut.group(1)) if cut else 0)
    return number > 0 and 0.5 / 10 ** (len(cut.group(1)) if cut else 0) / number > 0.1


def restatement_ok(now: float, earlier: float) -> bool:
    return min(now, earlier) > 0 and 1 + RESTATED_MIN < max(now, earlier) / min(now, earlier) <= RESTATED_MAX_RATIO


@dataclass
class Signal:
    code: str
    severity: str
    title: str
    detail: str
    metric_id: int
    report_id: int | None
    metric: str
    fiscal_year: int
    evidence: dict = field(default_factory=dict)

    @property
    def key(self) -> tuple[str, str, int]:
        return self.code, "ghg_scope2" if self.metric in SCOPE2 else self.metric, self.fiscal_year


def from_figures(rows: list[dict], holds: dict[int, tuple[str, str]]) -> list[Signal]:
    """The signals of one company. `rows` are its figures as they are stored after the checks (id, metric, fiscal_year, value,
    report_id, report_year, page, method, rank); `holds` says which of them are not shown, and why."""
    shown = [r for r in rows if r["id"] not in holds]
    best: dict[str, dict[int, dict]] = {}
    for r in shown:
        years = best.setdefault(r["metric"], {})
        if r["fiscal_year"] not in years or tuple(r.get("rank") or ()) > tuple(years[r["fiscal_year"]].get("rank") or ()):
            years[r["fiscal_year"]] = r
    last = max((r["fiscal_year"] for r in shown if r["metric"].startswith("ghg_")), default=0)
    out: list[Signal] = []
    for group in (("ghg_scope1",), SCOPE2):
        if (s := next((s for m in group if (s := _jump(m, shown, best.get(m, {}).get(last)))), None)):
            out.append(s)
    if not out and (s := _jump("ghg_scope12_total", shown, best.get("ghg_scope12_total", {}).get(last))):
        out.append(s)
    # A Scope 2 or a total that does not say how it was counted is compared only where the company never says it: otherwise one
    # report's can be by location and the next one's by contract.
    unnamed = set() if any(m in best for m in ("ghg_scope2_location", "ghg_scope2_market")) else {"ghg_scope2", "ghg_scope12_total"}
    restated = {}
    for name, group in {"one": ("ghg_scope1",), "two": SCOPE2, "both": ("ghg_scope12_total",), "energy": ("energy_total",), "water": ("water_withdrawal", "water_consumption"), "waste": ("waste_generated",)}.items():
        found = [s for m in group if (m in unnamed or m not in ("ghg_scope2", "ghg_scope12_total")) and (s := _restated(m, rows, holds, best.get(m, {})))]
        if found and not (name == "both" and {"one", "two"} & set(restated)):
            restated[name] = max(found, key=lambda s: s.fiscal_year)
    out += restated.values()
    market, location = best.get("ghg_scope2_market", {}), best.get("ghg_scope2_location", {})
    if market and (now := market[max(market)])["value"] == 0 and (beside := location.get(max(market))) and beside["value"] >= 100:
        out.append(Signal("MARKET_SCOPE2_ZERO", "low", "Market-based Scope 2 reported as zero",
                          f"FY{now['fiscal_year']}: location-based Scope 2 is {_fmt(beside['value'])}. A market-based figure of zero relies on renewable "
                          "certificates or supply contracts; check their quality and additionality.",
                          now["id"], now["report_id"], "ghg_scope2_market", now["fiscal_year"], {"page": now["page"], "location_based": beside["value"]}))
    return out


def _jump(metric: str, shown: list[dict], this: dict | None) -> Signal | None:
    """`this`: the figure shown for the company's latest year. The year before has to stand beside it in one table."""
    if this is None:
        return None
    year = this["fiscal_year"]
    beside = lambda now: next((r for r in shown if r["metric"] == metric and r["fiscal_year"] == year - 1 and (r["report_id"], r["page"]) == (now["report_id"], now["page"]) and r.get("method") == "table"), None)  # noqa: E731
    same = [r for r in shown if r["metric"] == metric and r["fiscal_year"] == year and r.get("method") == "table" and abs(r["value"] - this["value"]) <= 0.005 * this["value"]]
    for now in sorted(same, key=lambda r: tuple(r.get("rank") or ()), reverse=True):
        before = beside(now)
        if before is None or rounded_away(now) or rounded_away(before) or not spike_ok(metric, before["value"], now["value"]):
            continue
        change = now["value"] / before["value"] - 1
        return Signal("YOY_SWING", "medium" if change >= 1 else "low", f"{NAMES[metric]} {'rose' if change > 0 else 'fell'} by {abs(change):.0%} over the last year (FY{year - 1} to FY{year})",
                      f"FY{year - 1}: {_fmt(before['value'])}. FY{year}: {_fmt(now['value'])}. Both are printed in one table on page {now['page']}. A change this large usually has a "
                      "reason that the report gives, such as a business bought or sold, more sites counted or another method; look for it in its notes.",
                      now["id"], now["report_id"], metric, year, {"page": now["page"], "from": before["value"], "to": now["value"], "from_page": before["page"], "quote": now.get("quote")})
    return None


def _restated(metric: str, rows: list[dict], holds: dict[int, tuple[str, str]], series: dict[int, dict]) -> Signal | None:
    """The latest year whose number a later report changed. The earlier number has to be a proven one: shown as well, or held
    only because the later report replaced it. Anything else could be our own misreading."""
    for year in sorted((y for y in series if y >= max(series) - 3), reverse=True):
        now = series[year]
        if now.get("method") != "table" or now["value"] < RESTATED_FROM.get(metric, 1_000.0) or rounded_away(now):
            continue
        for old in sorted((r for r in rows if r["metric"] == metric and r["fiscal_year"] == year and 0 < (r.get("report_year") or 0) < (now.get("report_year") or 0)),
                          key=lambda r: r["report_year"], reverse=True):
            why = holds.get(old["id"])
            if (why and not (why[0] == "rivals" and why[1].startswith(REPLACED))) or old.get("method") != "table" or rounded_away(old) or not restatement_ok(now["value"], old["value"]):
                continue
            unit, change = METRICS[metric].unit, now["value"] / old["value"] - 1
            return Signal("RESTATEMENT", "low", f"{NAMES[metric]} for FY{year} was restated by {change:+.0%}",
                          f"The FY{old['report_year']} report gives {_fmt(old['value'], unit)} (page {old['page']}), the FY{now['report_year']} report {_fmt(now['value'], unit)} (page {now['page']}). "
                          "A restatement of this size should be explained in the later report.",
                          now["id"], now["report_id"], metric, year,
                          {"page": now["page"], "value": now["value"], "previous_value": old["value"], "previous_report_id": old["report_id"], "previous_page": old["page"]})
    return None


def still_nil(flag: dict, rows: list[dict], holds: dict[int, tuple[str, str]]) -> bool:
    """Whether a "Scope 1 printed as nil" still stands: the row prints it, no figure is shown for Scope 1 in that year, and
    one is for Scope 2."""
    if not prints_nil((flag.get("evidence") or {}).get("quote")):
        return False
    year = flag.get("fiscal_year")
    shown = {r["metric"] for r in rows if r["id"] not in holds and r["fiscal_year"] == year}
    return year is not None and "ghg_scope1" not in shown and bool(shown & set(SCOPE2))
