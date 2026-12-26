"""A second, blind reading of a page by a language model.

The checks in evidence.py ask whether a page's text proves a figure. For about a quarter of the figures the text leaves a
question open: words of the next column stand before the row's name, a table is printed for the parent and for the group,
no unit is in sight. A careful reader could still tell. So a language model is shown the page and asked which figures on
it are the whole company's totals. It is not told what was stored, only which measures to look for.

  yes       it names the same number, for the same measure and year, as the company's total
  part      it says that number is one part's (and whose)
  year      it says that number is another year's
  measure   it says that number is another measure's
  other     it gives a different number for this measure and year
  absent    it lists nothing for this measure and year

A "yes" answers what the page left open; a "no" of any kind keeps a figure from being shown even when the page seemed to
prove it: two readers have to agree. The model never supplies a number: what it says is only compared with what was read.

On 25 December 2026, asked about 58 figures the checks had passed, it confirmed 47 and objected to 7, six of them rightly
(a parent company's own column taken for the group's; a year taken from a sentence about "the prior year").
"""
from __future__ import annotations

import logging
import re

from .columns import years_in
from .evidence import Look, page_style, stated_unit
from .llm import LLMClient, LLMUnavailable
from .metrics import METRICS
from .numbers import parse_number
from .share import KEYS as SHARES
from .units import SCALED_LABELS, match_row_unit, scale_label

log = logging.getLogger(__name__)
VERSION = 1
PAGE_CHARS = 11_000

SYSTEM = ("You read one page of a company's sustainability or annual report for an audit tool. You report only what is printed. "
          "Accuracy matters more than completeness: leave out what you cannot tell. Respond with JSON only.")

MEASURES = {
    "ghg_scope1": "total Scope 1 (direct) greenhouse-gas emissions",
    "ghg_scope2_location": "total Scope 2 emissions, location-based",
    "ghg_scope2_market": "total Scope 2 emissions, market-based",
    "ghg_scope2": "total Scope 2 emissions where the page does not say which method",
    "ghg_scope3": "total Scope 3 emissions (all categories together)",
    "ghg_scope12_total": "Scope 1 and Scope 2 emissions added together, as printed",
    "energy_total": "total energy consumption",
    "energy_renewable_pct": "renewable energy as a percentage of all energy used",
    "electricity_renewable_pct": "renewable electricity as a percentage of the electricity used",
    "water_withdrawal": "total water withdrawal",
    "water_consumption": "total water consumption",
    "waste_generated": "total waste generated",
}

PROMPT = """The company: {name}

Measures to look for:
{measures}

List every figure on the page for these measures, one entry for each reporting year:
{{"measure": "<key from the list>", "year": 2023, "value": "<exactly as printed>", "unit": "<as printed, with its scale>", "covers": "company" or "part", "part": "<which part, or null>"}}

Rules:
1. "covers" is "company" when the figure is for the whole company or group. It is "part" when it is for one subsidiary, country, site, business, source, product or category, or for the parent company alone where the group is given beside it. Then name the part.
2. "year" is the year in which the reporting period ends (FY2023-24 is 2024). Count the columns: the first figure of a row belongs to the first year of the heading, and so on.
3. "unit" includes the scale of the table: "thousand tonnes CO2e", "million m3", "GJ". The scale often stands in the heading ("in thousands", "kt", "'000"). Use null if no unit is printed.
4. Leave out intensities (per unit of revenue or product), targets, percentages of change and single categories of Scope 3.
5. Never calculate, convert or guess. If the text is too jumbled to tell which year or measure a figure belongs to, leave it out.

Return {{"figures": [...]}}

The page, as text (columns that stand side by side in the report can share a line here):
=====
{page}
====="""


def _digits(raw: object) -> str:
    return re.sub(r"\D", "", re.sub(r"[*†‡#^§]+$|\s*%$", "", str(raw or "").strip())).lstrip("0")


def _same_number(a: object, b: object, style: str | None) -> bool:
    """The same number as printed. A footnote digit that one reader kept ("136,0162") does not make it another."""
    x, y = _digits(a), _digits(b)
    if len(x) >= 4 and x == y:
        return True
    if len(x) != len(y) and len(x.rstrip("0")) >= 3 and x.rstrip("0") == y.rstrip("0"):
        return True                                  # "758,000" and "758 (thousand tonnes)"
    p, q = parse_number(str(a), style or "us"), parse_number(str(b), style or "us")
    return p is not None and q is not None and p != 0 and abs(p - q) <= 1e-6 * abs(p)


def _kind(metric: str) -> str:
    return "scope2" if metric.startswith("ghg_scope2") else metric


def unit_factor(unit: str | None, metric: str) -> float | None:
    """What the unit the model names is worth in the stored unit."""
    if metric in SHARES:
        return 1.0
    family = METRICS[metric].family
    u = match_row_unit(unit, family) if unit else None
    if u is None:
        return None
    return u.factor if u.label in SCALED_LABELS else u.factor * scale_label(unit)[0]


def compare(row: dict, figures: list[dict], style: str | None, times: int = 1) -> dict:
    """What the second reading says about one stored figure. `times` is how often the page prints its number."""
    metric, year, raw = row["metric"], int(row["fiscal_year"]), row.get("raw_value")
    mine = [f for f in figures if _same_number(f.get("value"), raw, style)]
    here = [f for f in mine if _kind(str(f.get("measure"))) == _kind(metric)]
    exact = [f for f in here if f.get("year") == year]
    # The method of a Scope 2 has to agree when both name one.
    named = [f for f in exact if f["measure"] == metric or "ghg_scope2" in (metric, f["measure"])]
    if (hit := next((f for f in named if f.get("covers") == "company"), None)):
        return {"says": "yes", "unit": hit.get("unit"), "measure": hit["measure"], "printed": hit.get("printed", True)}
    if (hit := next((f for f in exact if f.get("covers") == "part"), None)):
        return {"says": "part", "part": str(hit.get("part") or "")[:80]}
    if exact:
        return {"says": "measure", "measure": exact[0]["measure"]}
    if here:
        return {"says": "year", "year": here[0].get("year"), "printed": here[0].get("printed", True)}
    if mine and times < 2:                          # all water withdrawn was consumed: one number, printed for both
        return {"says": "measure", "measure": str(mine[0].get("measure"))[:40]}
    others = [f for f in figures if f.get("measure") == metric and f.get("year") == year and f.get("covers") == "company"]
    if others:
        return {"says": "other", "value": str(others[0].get("value"))[:24]}
    return {"says": "absent"}


def crop(page: str, raws: list[str], limit: int = PAGE_CHARS) -> str:
    """The page, or, when it is very long, the lines around the figures asked about with their headings."""
    if len(page) <= limit:
        return page
    lines = page.split("\n")
    keep: set[int] = set(range(0, 6))
    for i, line in enumerate(lines):
        if any(r and r in line for r in raws):
            keep |= set(range(max(0, i - 30), min(len(lines), i + 8)))
    text = "\n".join(lines[i] for i in sorted(keep))
    return text[:limit]


def read_page(client: LLMClient, name: str, page: str, rows: list[dict], notes: str = "") -> tuple[list[dict], str]:
    """(figures the model lists, which model). `rows` are the stored figures of the page; only their measures are named.
    `notes` are added to the question: reading a page again after a refusal (again.py) gives the reasons."""
    wanted = {r["metric"] for r in rows}
    if any(m.startswith("ghg_scope2") for m in wanted):
        wanted |= {"ghg_scope2", "ghg_scope2_location", "ghg_scope2_market"}
    measures = "\n".join(f"- {k}: {v}" for k, v in MEASURES.items() if k in wanted)
    answer, provider = client.chat_json(SYSTEM, PROMPT.format(name=name, measures=measures, page=crop(page, [str(r.get("raw_value") or "") for r in rows])) + notes, max_tokens=1600)
    figures = []
    for f in (answer or {}).get("figures") or []:
        if not isinstance(f, dict) or f.get("measure") not in MEASURES or f.get("value") in (None, ""):
            continue
        year = re.search(r"(?:19|20)\d\d", str(f.get("year") or ""))
        figures.append({**f, "year": int(year.group(0)) if year else None, "covers": "part" if str(f.get("covers")).lower().startswith("part") else "company"})
    model = next((p.model for p in client.providers if p.name == provider), "")
    return figures, f"{provider}:{model}"


def years_on(page: str) -> set[int]:
    """Every year a page prints, in any form."""
    return {y for line in page.split("\n") for y in years_in(line)} | {int(y) for y in re.findall(r"(?<!\d)(?:19|20)\d\d(?!\d)", page)}


def second_reading(client: LLMClient, name: str, page: str, rows: list[dict], heard: list[tuple[list[dict], str]] | None = None) -> dict[int, dict]:
    """{figure id: record} for the stored figures of one page: what the model lists about each one's number and about
    its measure and year. The record holds what was read and not a verdict, so it stays true when a figure is moved to
    another year later. Stored in esg.metrics.second_read. `heard` receives everything the model listed."""
    figures, by = read_page(client, name, page, rows)
    if heard is not None:
        heard.append((figures, by))
    style, years = page_style(page), years_on(page)
    figures = [{**f, "printed": f.get("year") in years} for f in figures]          # a year the page does not print was guessed
    out = {}
    for r in rows:
        about = [f for f in figures if _same_number(f.get("value"), r.get("raw_value"), style)
                 or (_kind(str(f["measure"])) == _kind(r["metric"]) and f.get("year") == int(r["fiscal_year"]))]
        raw = str(r.get("raw_value") or "").strip()
        out[r["id"]] = {"v": VERSION, "by": by, "style": style, "listed": len(figures), "times": page.count(raw) if raw else 0,
                        "figures": [{k: (str(f[k])[:80] if isinstance(f[k], str) else f[k]) for k in ("measure", "year", "printed", "value", "unit", "covers", "part") if f.get(k) is not None}
                                    for f in about[:8]]}
    return out


OBJECTS = ("part", "year", "measure", "other")


def readers(settings) -> list[LLMClient]:
    """One client for each provider. A light model with a large free allowance reads first; the others are asked only
    about what it objects to."""
    out = []
    for p in LLMClient(settings).providers:
        one = LLMClient(settings)
        one.providers = [q for q in one.providers if q.name == p.name]
        if p.name == "gemini":
            q = one.providers[0]
            q.fallbacks = [LIGHT, *(m for m in [q.model, *q.fallbacks] if m != LIGHT)]
            q.model = q.fallbacks.pop(0)
        out.append(one)
    return sorted(out, key=lambda c: c.providers[0].name != "gemini")


LIGHT = "gemini-3.5-flash-lite"


def read_until_agreed(clients: list[LLMClient], name: str, page: str, rows: list[dict], heard: list[tuple[list[dict], str]] | None = None) -> dict[int, dict]:
    """The records of the first reader that answers; where it objects to a figure, another one is asked, and an objection
    stands only when both have one. In a trial on 210 public figures the light model confirmed 194 and objected to 13,
    four of them rightly: a second opinion keeps the four and gives most of the others back."""
    records: dict[int, dict] = {}
    last: LLMUnavailable | None = None
    for client in clients:
        doubted = [r for r in rows if r["id"] not in records or verdict({**r, "second_read": records[r["id"]]})["says"] in OBJECTS]
        if not doubted:
            break
        try:
            new = second_reading(client, name, page, rows, heard)
        except LLMUnavailable as exc:
            last = exc
            continue
        if not records:
            records = new
            continue
        for r in doubted:
            if verdict({**r, "second_read": new[r["id"]]})["says"] == "yes":
                records[r["id"]] = {**new[r["id"]], "against": records[r["id"]]["by"]}
            else:
                records[r["id"]]["seconded"] = new[r["id"]]["by"]
        break
    if not records and last:
        raise last
    return records


def verdict(row: dict) -> dict | None:
    """What the stored second reading says about a figure as it stands now; None when there is none."""
    record = row.get("second_read")
    if not record or record.get("v") != VERSION:
        return None
    return compare(row, record.get("figures") or [], record.get("style"), int(record.get("times") or 1))


def settles(row: dict) -> set[str]:
    """Which open questions of a figure its second reading answers. Not whether it is the whole company's: a table titled
    "U.S. rental facilities" looks like a total to both readers."""
    said = verdict(row)
    if not said or said["says"] != "yes":
        return set()
    done = {"label", "year"} if said.get("printed", True) else {"label"}
    factor = unit_factor(said.get("unit"), row["metric"])
    n = parse_number(str(row.get("raw_value")), (row["second_read"].get("style") or "us"))
    if factor and n and abs(float(row["value"]) - n * factor) <= 0.011 * abs(n * factor):
        done.add("unit")
    return done


def objection(row: dict, look: Look | None = None) -> str | None:
    """Why the second reading keeps a figure from being shown.

    Which column a number stands in is counted better than it is read: in the trials every objection about the year of a
    figure whose column had been counted was mistaken (a heading printed "2024 | 2020 2021 2022 2023", a year given
    twice, before and after a restatement), and every right one was about a figure whose column had not been."""
    said = verdict(row)
    if not said or (said["says"] == "year" and not said.get("printed", True)):
        return None
    if look is not None and look.firm and look.whole and look.label == "total" and said["says"] in ("year", "other"):
        return None
    label = METRICS[row["metric"]].label.lower()
    return {
        "part": f"A second reading of the page takes it for a part of the company{' (' + said['part'] + ')' if said.get('part') else ''}.",
        "year": f"A second reading of the page takes it for {said.get('year') or 'another year'}'s figure.",
        "measure": f"A second reading of the page takes it for another measure, not {label}.",
        "other": f"A second reading of the page finds {said.get('value')} as this year's {label}.",
    }.get(said["says"])
