"""A second look at a stored figure, on the text of the page it was read from.

The table reader works from where things stand on the page and can be fooled by the layout: a unit printed three lines
above the row, a base-year column ("2012 | 2022 | 2023 | 2024"), a label shared with the next column. This module never
sees the layout. It has the lines of text the database keeps for every cited page, and asks three questions again:

  unit    What unit is printed in the row, or nearest above it? Does the stored value follow from it?
  year    Which year is printed over this number, counting the columns of the nearest heading?
  label   Is every word of the row's label accounted for (labels.py)?

Two readings that agree are evidence; two that disagree mean one of them is wrong. `Look` says which, and what the
second reading would be. audit.py decides what to do about it.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from .labels import contradiction, left_over, words_of
from .metrics import METRICS, is_part, match_metric
from .numbers import find_periods, parse_number
from .units import SCALED_LABELS, UnitMatch, match_row_unit, match_unit, scale_label

VERSION = 1          # raise when the questions change: stored answers are then asked again

ROW, CAPTION, SIBLING, PAGE, NONE, CONFLICT = "row", "caption", "sibling", "page", "none", "conflict"
HEADING, NEARBY, RELATIVE, INFERRED = "heading", "nearby", "relative", "inferred"


@dataclass
class Look:
    line: int | None = None                 # the row's line in the page text; None when it cannot be found
    label: str = "unknown"                  # total | extra (words left over) | part (says it is something else)
    left: list[str] = field(default_factory=list)
    unit: str = NONE                        # row | caption | sibling | page | none | conflict
    year: str = NONE                        # heading | nearby | relative | inferred | none | conflict
    value: float | None = None              # what the value would be with the printed unit, when that differs
    near: bool = False                      # that unit stands in the row, or in the heading block right above it
    fiscal_year: int | None = None          # the year printed over the column, when that differs
    why: dict[str, str] = field(default_factory=dict)

    @property
    def proven(self) -> bool:
        """The label is the total, and both the unit and the year are printed where they belong."""
        return self.label == "total" and self.unit in (ROW, CAPTION, PAGE) and self.year in (HEADING, NEARBY, RELATIVE)

    def note(self) -> str:
        """Short form kept with the figure: "label total; unit caption; year heading"."""
        return f"label {self.label}; unit {self.unit}; year {self.year}"


# ── finding the row ────────────────────────────────────────────────────────────────────────────
_NUM = re.compile(r"(?<![\w.,])[-–(]?\d[\d.,]*\d\)?|(?<![\w.,])[-–(]?\d\)?(?![\w.,]*\d)")
_MARKS = re.compile(r"[*†‡#^§]+$")


def _tokens(line: str) -> list[str]:
    return [_MARKS.sub("", t) for t in line.split()]


def find_row(lines: list[str], quote: str, raw: str) -> int | None:
    """The line of the page text the figure was read from: the one with the most of the row's numbers and words."""
    raw = _MARKS.sub("", raw.strip())
    parts = quote.split(" | ")
    numbers = {_MARKS.sub("", t) for t in parts[-1].split() if re.search(r"\d", t)}
    words = {w for w in words_of(" ".join(parts[:-1]) if len(parts) > 1 else quote) if len(w) > 2}
    best, score = None, 0
    for i, line in enumerate(lines):
        if raw not in line:
            continue
        toks = set(_tokens(line))
        s = (3 if raw in toks else 1) + 2 * len(numbers & toks) + len(words & set(words_of(line)))
        if s > score:
            best, score = i, s
    return best


# ── units ──────────────────────────────────────────────────────────────────────────────────────
_RATIO = re.compile(r"\bper\b|/\s*(?:€|\$|£|₹|[a-z])|\bintensity\b", re.I)
_YEARISH = re.compile(r"(?<!\d)(?:19|20)\d\d(?!\d)")


def _figures(line: str) -> int:
    """How many numbers a line prints that are not years, footnotes or part of a unit ("1,000 tonnes")."""
    t = re.sub(r"(?<![\d,.])(?:1[,. ]?000|10[,.]?000|0?00s?)(?=\s*(?:metric|t\b|ton|tco|m3|cubic|kl|mwh|gj|kwh))", " ", line, flags=re.I)
    t = _YEARISH.sub(" ", t)
    return sum(1 for m in _NUM.finditer(t) if len(re.sub(r"\D", "", m.group(0))) >= 3 or re.search(r"\d[.,]\d", m.group(0)))


def _with_scale(text: str, u: UnitMatch) -> UnitMatch:
    if u.label in SCALED_LABELS:
        return u
    scale, name = scale_label(text)
    return UnitMatch(u.factor * scale, u.canonical, f"{name} {u.label}" if name else u.label) if name else u


def stated_unit(line: str, family: str) -> UnitMatch | None:
    """The unit a heading or caption states: in brackets, after "Unit:", or a short line of its own. A unit inside a
    sentence ("we cut 1.2 million tonnes") says nothing about a table."""
    spots = [m.group(1) for m in re.finditer(r"[\(\[（]([^()\[\]（）]{1,70})[\)\]）]", line)]
    spots += [m.group(1) for m in re.finditer(r"\bunits?\s*(?:of\s+measure\w*)?\s*[:：\-–]\s*([^|]{1,40})", line, re.I)]
    if len(line.split()) <= 12:
        spots.append(line)
    for s in spots:
        if _RATIO.search(re.sub(r"\bt\s?/\s?a\b", "t", s)):
            continue
        u = match_unit(s, family)
        if u:
            return _with_scale(s, u)
    return None


def unit_above(lines: list[str], i: int, family: str, reach: int = 40) -> tuple[str, UnitMatch, int] | None:
    """(kind, unit, line) of the unit stated nearest above line i: by a caption, or by another row of the table."""
    sibling = None
    for u in range(i - 1, max(-1, i - 1 - reach), -1):
        unit = stated_unit(lines[u], family)
        if unit is None:
            continue
        if _figures(lines[u]) < 2:
            return CAPTION, unit, u
        if sibling is None and i - u <= 8 and re.search(r"emission|scope|co2|ghg|energy|water|waste", lines[u], re.I):
            sibling = (SIBLING, unit, u)
    return sibling


def unit_of_page(lines: list[str], family: str) -> UnitMatch | None:
    """The one unit a page states for this family, wherever it stands. None when it states none, or two that differ."""
    found = {u.factor: u for line in lines if (u := stated_unit(line, family))}
    return next(iter(found.values())) if len(found) == 1 else None


# ── years ──────────────────────────────────────────────────────────────────────────────────────
_EXTRA_COLUMN = re.compile(r"%\s*(?:change|chg|var\w*)|(?:%|percent\w*)?\s*(?:change|variance|variation|difference|trend|evolution|growth|yoy|y-o-y|cagr)\b(?:\s*\(?%\)?)?|\btargets?\b|\bgoals?\b|\bstatus\b|Δ", re.I)
_PLAIN = re.compile(r"(?<![\d.,/\-–])((?:19[89]|20[0-4])\d)(?![\d,]|\.\d|\s*[-–/]\s*\d{2,4}\b)")
# "2030 target", "target 2030", "by 2030": one column, and not a year reported on.
_AIM = re.compile(r"(?:\b(?:by|targets?|goals?|ambition)\s*(?:for\s+|by\s+|:\s*)?(?:20[2-5]\d)\b|\b20[2-5]\d\s*(?:targets?|goals?|ambitions?)\b)", re.I)


def heading_columns(line: str) -> list[int | None]:
    """The columns a heading names, in order: a year, or None for a change, trend or target column."""
    found: list[tuple[int, int | None]] = []
    taken: list[tuple[int, int]] = []

    def free(a: int, b: int) -> bool:
        return all(b <= x or a >= y for x, y in taken)

    for m in _AIM.finditer(line):
        found.append((m.start(), None))
        taken.append(m.span())
    for m in re.finditer(r"(?:\b[FCP]\.?Y\.?\s*'?\s*)?(?<![\d.,])(?:(?:19|20)\d{2}|\d{2})\s*[-–/]\s*'?(?:(?:19|20)\d{2}|\d{2})(?![\d.,]\d|\d)|\b[FC]\.?Y\.?\s*'?\s*(?:(?:19|20)\d{2}|\d{2})(?![\d.,]*\d)", line, re.I):
        p = find_periods(m.group(0))
        if p and free(*m.span()):
            found.append((m.start(), p[0][0]))
            taken.append(m.span())
    for m in _PLAIN.finditer(line):
        if free(*m.span()):
            found.append((m.start(), int(m.group(1))))
            taken.append(m.span())
    for m in _EXTRA_COLUMN.finditer(line):
        if free(*m.span()):
            found.append((m.start(), None))
            taken.append(m.span())
    return [y for _, y in sorted(found, key=lambda x: x[0])]


def year_above(lines: list[str], i: int, cells: list[str], position: int, reach: int = 45) -> tuple[int | None, int, list[int | None]] | None:
    """(year over the cell at `position`, heading line, columns) from the nearest heading that names two or more years,
    when it has exactly as many columns as the row has cells. None when the columns cannot be counted."""
    for u in range(i - 1, max(-1, i - 1 - reach), -1):
        cols = heading_columns(lines[u])
        years = [c for c in cols if c is not None]
        if len(set(years)) < 2:
            continue
        for option in (cols, years):
            if len(option) == len(cells) and len({y for y in option if y is not None}) == len([y for y in option if y is not None]):
                return option[position], u, option
        # Percentages of change printed without a heading of their own stand at the end of the row.
        plain = [c for c in cells if not c.strip().endswith("%")]
        if len(plain) == len(years) == len(set(years)) and cells[: len(plain)] == plain and position < len(plain):
            return years[position], u, years
        return None
    return None


# ── the look itself ────────────────────────────────────────────────────────────────────────────
_CELLS = re.compile(r"\s+")


def _cells(values: str) -> list[str]:
    """The row's value cells. "10 040" printed with a space is one number, not two."""
    toks = [t for t in _CELLS.split(values.strip()) if t]
    out: list[str] = []
    for t in toks:
        if out and re.fullmatch(r"\d{3}(?:[.,]\d+)?[*†‡#]*", t) and re.fullmatch(r"\d{1,3}(?: \d{3})*", out[-1]) and any(re.fullmatch(r"\d{1,3}(?: \d{3})+", o) for o in [f"{out[-1]} {t}"]):
            out.append(t)                     # kept apart here; joined only if the printed figure itself has spaces
        else:
            out.append(t)
    return out


def _join_spaced(cells: list[str], raw: str) -> list[str]:
    """Rows printed with spaces in their numbers ("577 549 622 185"), joined when the figure itself is printed so."""
    if not re.fullmatch(r"\d{1,3}(?:[ \u00a0\u202f]\d{3})+(?:[.,]\d+)?", raw.strip()):
        return cells
    out: list[str] = []
    for c in cells:
        if out and re.fullmatch(r"\d{3}(?:[.,]\d+)?[*†‡#]*", c) and re.fullmatch(r"\d{1,3}(?: \d{3})*", out[-1]) and len(out[-1].replace(" ", "")) < 9:
            out[-1] = f"{out[-1]} {c}"
        else:
            out.append(c)
    return out


def look(row: dict, page_text: str, *, company: str | None = None, doc_year: int | None = None, style: str | None = None) -> Look:
    """Ask the three questions of one stored figure. `row` has metric, fiscal_year, value, raw_value, raw_unit, quote,
    method and period_label; `style` is how the report prints numbers ("us" or "eu") when that is known."""
    metric, quote, raw = row["metric"], row.get("quote") or "", str(row.get("raw_value") or "").strip()
    family = METRICS[metric].family if metric in METRICS else ""
    out = Look()
    if family not in ("ghg", "energy", "water", "waste") or not raw or row.get("value") is None:
        return out
    lines = page_text.split("\n")
    out.line = find_row(lines, quote, raw)
    table = row.get("method") in ("table", "table+llm") and " | " in quote
    parts = quote.split(" | ")

    # The label: the row's own words, before its first number.
    label = parts[0] if table else ""
    unit_cell = " ".join(parts[1:-1]) if table else str(row.get("raw_unit") or "")
    if not table and out.line is not None:
        before = lines[out.line].split(raw, 1)[0]
        label = re.split(r"(?<![\w.,])\d[\d.,]{2,}", before)[-1] if re.search(r"[A-Za-z]{3}", re.split(r"(?<![\w.,])\d[\d.,]{2,}", before)[-1]) else before
        label = re.sub(r"(?:\s+[\d.,%\-–()]+)+\s*$", "", label)
    if label:
        out.left = left_over(f"{label} {unit_cell}" if table else label, metric, company)
        if (says := contradiction(f"{label} {unit_cell}", metric)) or is_part(label, metric):
            out.label = "part"
            out.why["label"] = says or "one source, place or business"
        elif out.left:
            out.label = "extra"
            out.why["label"] = "words not accounted for: " + ", ".join(out.left[:6])
        elif match_metric(label, page_text) is None and match_metric(f"{label} {unit_cell}", page_text) is None:
            out.label = "extra"
            out.why["label"] = "the label does not name this metric"
        else:
            out.label = "total"

    # The unit: the row's own, else the nearest one stated above it.
    value = float(row["value"])
    numbers = {n for s in ((style,) if style else ("us", "eu")) if (n := parse_number(raw, s))}
    own = None
    for text in ((unit_cell, label) if table else (str(row.get("raw_unit") or ""), label)):
        if text and (u := match_row_unit(text, family)):
            own = _with_scale(text, u)
            break
    where, unit, at = (ROW, own, out.line) if own else (NONE, None, None)
    if own is None and out.line is not None:
        if (above := unit_above(lines, out.line, family)):
            where, unit, at = above
        elif (u := unit_of_page(lines, family)):
            where, unit = PAGE, u
    if unit is not None and numbers:
        fits = lambda f: any(abs(value - n * f) <= 0.011 * n * f for n in numbers)  # noqa: E731
        # "Mt" is megatonnes in some reports and metric tonnes in others; either reading of it is accepted here.
        if fits(unit.factor) or (unit.label == "Mt (megatonnes)" and fits(1.0)):
            out.unit = where
        else:
            out.unit = CONFLICT
            out.why["unit"] = f"{'its own unit' if where == ROW else 'the only unit on the page' if where == PAGE else 'the unit printed above it'} is \"{unit.label}\""
            if len(numbers) == 1 and where in (ROW, CAPTION, PAGE) and unit.label != "Mt (megatonnes)":
                out.value = round(next(iter(numbers)) * unit.factor, 4)
                heading = next((u for u in range(out.line - 1, max(-1, out.line - 41), -1) if len({y for y in heading_columns(lines[u]) if y}) >= 2), None) if out.line is not None else None
                out.near = where == ROW or (where == CAPTION and (out.line - at <= 12 or (heading is not None and at >= heading - 3)))

    # The year: the heading over this column, counted.
    label_of_year = str(row.get("period_label") or "")
    guessed = bool(re.search(r"inferred|report\s+year", label_of_year, re.I))
    relative = bool(re.search(r"^(?:current|previous)\s+year$", label_of_year.strip(), re.I))
    year = int(row["fiscal_year"])
    if out.line is not None:
        cells = _join_spaced(_cells(parts[-1]), raw) if table else [m.group(0) for m in _NUM.finditer(lines[out.line])]
        bare = [_MARKS.sub("", c) for c in cells]
        spots = [k for k, c in enumerate(bare) if c == _MARKS.sub("", raw)]
        got = [g for k in spots if (g := year_above(lines, out.line, bare, k))]
        if got:
            years = {g[0] for g in got}
            if year in years:
                out.year = HEADING
            else:
                out.year = CONFLICT
                named = next(iter(years))
                out.fiscal_year = named if len(years) == 1 else None
                out.why["year"] = f"the heading over this number says {named}" if named else "it stands under a change or target column"
        else:
            near = " ".join(lines[max(0, out.line - 6): out.line + 1]) if guessed else lines[out.line]
            named = {y for y in heading_columns(re.sub(re.escape(raw), " ", near)) if y}
            if not guessed and not relative:
                out.year = HEADING if label_of_year and str(year)[2:] in label_of_year else INFERRED
            elif relative:
                out.year = RELATIVE
            elif named == {year}:
                out.year = NEARBY
            elif named and year not in named and len(named) == 1:
                out.year, out.fiscal_year = CONFLICT, next(iter(named))
                out.why["year"] = f"the only year printed near it is {out.fiscal_year}"
            else:
                out.year = INFERRED
    elif not guessed:
        out.year = RELATIVE if relative else HEADING
    else:
        out.year = INFERRED
    return out
