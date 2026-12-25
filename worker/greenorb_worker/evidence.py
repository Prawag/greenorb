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
from .metrics import METRICS, ONE_PLACE, is_part, match_metric
from .numbers import find_periods, parse_number
from .share import KEYS as SHARES, row_verdict, sentence_verdict
from .units import SCALED_LABELS, UnitMatch, match_row_unit, match_unit, scale_label

VERSION = 1          # raise when the questions change: stored answers are then asked again

ROW, CAPTION, SIBLING, PAGE, NONE, CONFLICT = "row", "caption", "sibling", "page", "none", "conflict"
HEADING, NEARBY, RELATIVE, REPORT, COVER, INFERRED, CLAIMED = "heading", "nearby", "relative", "report", "cover", "inferred", "claimed"


@dataclass
class Look:
    line: int | None = None                 # the row's line in the page text; None when it cannot be found
    label: str = "unknown"                  # total | extra (words left over) | part (says it is something else)
    whole: bool = True                      # False: other rows or columns of the page look just like this one, for parts of the company
    left: list[str] = field(default_factory=list)
    unit: str = NONE                        # row | caption | sibling | page | none | conflict
    year: str = NONE                        # heading | nearby | relative | report (the page's only year) | cover (the report's year) | inferred | claimed (not seen again) | none | conflict
    value: float | None = None              # what the value would be with the printed unit, when that differs
    near: bool = False                      # that unit stands in the row, or in the heading block right above it
    fiscal_year: int | None = None          # the year printed over the column, when that differs
    metric: str | None = None               # the measure its words name, when the metric has two (renewable energy, renewable electricity)
    why: dict[str, str] = field(default_factory=dict)

    @property
    def proven(self) -> bool:
        """The label is the total, and both the unit and the year are printed where they belong."""
        return self.label == "total" and self.whole and self.unit in (ROW, CAPTION, PAGE) and self.year in (HEADING, NEARBY, RELATIVE)

    def note(self) -> str:
        """Short form kept with the figure: "label total; unit caption; year heading"."""
        return f"label {self.label if self.whole else self.label + ' of a part?'}; unit {self.unit}; year {self.year}"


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


# ── a line of text, read as a row ─────────────────────────────────────────────────────────────
_DATA = re.compile(r"^[-–(]?[$€£₹]?(?:\d{1,3}(?:[.,'’]\d{2,3})+(?:[.,]\d+)?|\d+[.,]\d+|\d{3,}|\d{1,2})\)?[%]?$")
_BLANK = re.compile(r"^(?:[-–—•*]+|n/?a|n\.a\.?|nil|nd|n\.d\.?|%|not|✓|x)$", re.I)
_UNIT_WORDS = frozenset("""t kt mt gt kg kgs mio mil million millions thousand thousands tonne tonnes ton tons metric tco2 tco2e tco2eq tco2-e tco2-eq mtco2 mtco2e mtco2eq ktco2 ktco2e ktco2eq kgco2e mmt
mmtco2e co2 co2e co2eq co2-e co2-eq eq equivalent equivalents gco2 kwh mwh gwh twh gj tj pj mj m3 m³ kl kls ml megalitres megaliters kilolitres kiloliters litres liters gallons cubic meters metres toe tce ktoe mmbtu 000 000s 1,000 1.000 10,000 number no count
""".split())


def _bare(token: str) -> str:
    return _MARKS.sub("", token.strip("()[]{}:;,*†‡")).replace("₂", "2").lower()


def _kinds(tokens: list[str]) -> list[str]:
    """"n" a figure, "y" a bare year, "u" a unit or an empty cell, "w" a word, for each token of a line. The digits of
    "Scope 1 and 2" are words."""
    out: list[str] = []
    for k, tok in enumerate(tokens):
        b, before = _bare(tok), _bare(tokens[k - 1]) if k else ""
        if re.fullmatch(r"[1-3](?:[+&/,-][1-3])*", b) and (before in ("scope", "scopes", "and", "&", "+", ",", "/", "category") or (out and out[-1] == "w" and re.search(r"scopes?\W*[1-3]?\W*(?:and|&|\+|,|/)?\W*$", " ".join(tokens[max(0, k - 3): k]), re.I))):
            out.append("w")
        elif re.fullmatch(r"(?:19|20)\d\d", b):
            out.append("y")
        elif _BLANK.match(tok.strip()) or b in _UNIT_WORDS:
            out.append("u")
        elif _DATA.match(_MARKS.sub("", tok.strip())):
            out.append("n")
        else:
            out.append("w")
    return out


def row_in_line(line: str, raw: str) -> tuple[str, list[str], str] | None:
    """(label, the run of figures it stands before, the units among them) of the row a printed number belongs to, when
    one line of page text holds several ("Scope 1 12,345 11,002 Water withdrawal 88,120"). None when it is not there."""
    tokens = re.sub(r"(?<=\d)(?=[A-Z][a-z]{2,})", " ", line).split()          # "625,294.6032Scope 2)": the next column, glued on
    want = [_MARKS.sub("", t) for t in raw.split()]
    if not want:
        return None
    at = next((k for k in range(len(tokens) - len(want) + 1)
               if [_MARKS.sub("", t.strip("()[]{}:;")).rstrip(".,") or t for t in tokens[k: k + len(want)]] == [w.rstrip(".,") for w in want]), None)
    if at is None:
        return None
    kinds = _kinds(tokens)
    for k in range(at, at + len(want)):
        kinds[k] = "n"
    a = at
    while a and kinds[a - 1] in "nuy":
        a -= 1
    b = at + len(want)
    while b < len(tokens) and kinds[b] in "nuy":
        b += 1
    start = a
    while start and kinds[start - 1] != "n":
        start -= 1
    label = " ".join(tokens[start:a])
    if not re.search(r"[A-Za-z]{3}", label):           # nothing but a unit between two runs of figures: one row
        if start == 0 or not any(k == "w" for k in kinds[:start]):
            return label, [tokens[k] for k in range(a, b) if kinds[k] == "n"], " ".join(tokens[k] for k in range(a, b) if kinds[k] == "u")
        while start and kinds[start - 1] != "w":
            start -= 1
        a = start
        while start and kinds[start - 1] != "n":
            start -= 1
        label = " ".join(tokens[start:a])
    return label, [tokens[k] for k in range(a, b) if kinds[k] == "n"], " ".join(tokens[k] for k in range(a, b) if kinds[k] == "u")


def _numbers(cells: list[str]) -> list[float]:
    out = []
    for c in cells:
        t = _MARKS.sub("", c)
        if not t.endswith("%") and re.search(r"\d", t):
            n = parse_number(t, "us")
            if n is not None:
                out.append(n)
    return out


def adds_up(cells: list[str]) -> bool:
    """The first or the last number of a row is the sum of the others: its columns are parts of a whole (segments,
    regions, sources), not years. "522 458 690 5 1,675"."""
    n = _numbers(cells)
    if len(n) < 3 or max(n) < 100:
        return False
    return any(abs(total - sum(rest)) <= max(1.0, 0.0005 * total) and sum(1 for r in rest if r > 0.001 * total) >= 2
               for total, rest in ((n[-1], n[:-1]), (n[0], n[1:])))


def repeats(lines: list[str], i: int, label: str, raw: str, metric: str) -> int:
    """How many other rows of the page carry this very label with other numbers of a like size: a table repeated for
    each country, segment or site, in which no row is known to be the company's."""
    mine = words_of(label)
    if not mine:
        return 0
    here = row_in_line(lines[i], raw)
    own = set(_numbers(here[1])) if here else set()
    n0 = parse_number(raw, "us") or 0.0
    found = 0
    for j, line in enumerate(lines):
        if j == i or mine[0] not in line.lower():
            continue
        tokens = line.split()
        kinds = _kinds(tokens)
        first = next((k for k, x in enumerate(kinds) if x == "n"), None)
        if first is None or words_of(" ".join(tokens[:first])) != mine:
            continue
        there = _numbers([t for t, x in zip(tokens, kinds) if x == "n"])
        if not there or own & set(there) or not n0 or not (1 / 300 < (there[0] or 1e-9) / n0 < 300):
            continue
        found += 1
    if found == 1 and metric.startswith("ghg_scope2") and re.search(r"location", " ".join(lines), re.I) and re.search(r"market", " ".join(lines), re.I):
        return 0                       # the location- and the market-based block, each with its "Scope 2" row
    return found


_QUESTION = re.compile(r"^\s*(?:q\.?\s*)?\(?\d{1,2}\s*[.)]\s+[A-Z]")
_STRESS = re.compile(r"\bwater[\s-]*stress|\bstressed\s+(?:area|region)|\bareas?\s+(?:of|with)\s+(?:high\s+)?(?:water\s+)?stress|\bwater[\s-]scarce", re.I)
_ALL_ENERGY = re.compile(r"\(?\s*a\s*\+\s*b\s*\+\s*c\s*\+\s*d\s*\+\s*e\s*\+\s*f", re.I)
_FIRST_THREE = re.compile(r"\(\s*a\s*\+\s*b\s*\+\s*c\s*\)", re.I)


def stands_under(lines: list[str], i: int, label: str, metric: str, page_text: str) -> str | None:
    """What the question or heading above the row says it is, when that is only part of the company.

    The BRSR form asks for water twice in the same words: for the whole company, and again for "areas of water stress".
    It also gives energy as (A+B+C) from renewable sources, (D+E+F) from the rest and (A+B+C+D+E+F) in all."""
    if metric.startswith("water") and re.search(r"total\s+volume\s+of\s+water", label, re.I):
        for u in range(i, max(-1, i - 45), -1):
            if re.search(r"\(\s*i\s*\+\s*ii\s*\+", lines[u], re.I):
                break                     # the main table's own formula: (i + ii + iii + iv + v)
            if _STRESS.search(lines[u]):
                return "sites in water-stressed areas only"
            if u < i and _QUESTION.match(lines[u]):
                break
    if metric == "energy_total" and _FIRST_THREE.search(label) and not _ALL_ENERGY.search(label) and _ALL_ENERGY.search(page_text):
        return "the renewable part"
    return None


def beside_another(line_label: str, label: str) -> str | None:
    """The words the number really stands beside, when they have nothing to do with the row's label: "Dividends paid to
    shareholders 2,431 939 1,479", read as "Scope 1+2 greenhouse-gas emissions" from the next column."""
    here = {w for w in words_of(line_label) if len(w) >= 3 and not w[0].isdigit()}
    mine = {w for w in words_of(label) if len(w) >= 3}
    if len(here) < 2 or here & mine or any(a.startswith(b[:5]) or b.startswith(a[:5]) for a in here for b in mine if len(a) >= 5 and len(b) >= 5):
        return None
    if all(w in _UNIT_WORDS or w in ("metric", "unit", "units") for w in here):
        return None
    return " ".join(line_label.split()[-8:])[:60]


# ── how the page prints its numbers ────────────────────────────────────────────────────────────
_US_MARK = re.compile(r"(?<![\d.,])\d{1,3}(?:,\d{3})+\.\d+(?![\d,])|(?<![\d.,])\d{1,3}(?:,\d{3}){2,}(?![\d.,]*\d)|(?<![\d.,])\d{1,2}(?:,\d{2})+,\d{3}(?![\d,])|(?<![\d.,])\d{1,3}\.\d{1,2}\s?%")
_EU_MARK = re.compile(r"(?<![\d.,])\d{1,3}(?:\.\d{3})+,\d+(?![\d.])|(?<![\d.,])\d{1,3}(?:\.\d{3}){2,}(?![\d.,]*\d)|(?<![\d.,])\d{1,3},\d{1,2}\s?%")
_COMMA_THREE = re.compile(r"(?<![\d.,])\d{1,3},\d{3}(?![\d.,]*\d)")
_POINT_THREE = re.compile(r"(?<![\d.,])\d{1,3}\.\d{3}(?![\d.,]*\d)")


def page_style(text: str) -> str | None:
    """"us" (1,234.5) or "eu" (1.234,5) when the page's numbers say so. "8,983" alone can be read both ways, and read
    the wrong way it hides a lost scale: 8,983 thousand tonnes stored as 8,983 t looks like 8.983 thousand tonnes."""
    us, eu = len(_US_MARK.findall(text)), len(_EU_MARK.findall(text))
    if us >= 3 * eu and us:
        return "us"
    if eu >= 3 * us and eu:
        return "eu"
    commas, points = len(_COMMA_THREE.findall(text)), len(_POINT_THREE.findall(text))
    return "us" if commas >= 3 and commas >= 3 * points else "eu" if points >= 3 and points >= 3 * commas else None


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
            if sibling is not None and sibling[1].factor != unit.factor:
                return sibling            # a row of the same table, nearer, prints another unit: the caption is not this table's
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
        alone = re.fullmatch(r"\W*[CF]\.?Y\.?\s*'?\s*(?:20)?(\d{2})", m.group(0), re.I)
        year = p[0][0] if p else 2000 + int(alone.group(1)) if alone and int(alone.group(1)) <= 50 else None
        if year and free(*m.span()):
            found.append((m.start(), year))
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
        # "Key performance indicator for 2020 | Unit | 2016 2017 2018 2019 2020": the title's year is not a column.
        for option in (cols, years, *([years[1:]] if years[0] in years[1:] else []), *([years[:-1]] if years[-1] in years[:-1] else [])):
            if len(option) == len(cells) and len({y for y in option if y is not None}) == len([y for y in option if y is not None]):
                return option[position], u, option
        # Percentages of change printed without a heading of their own stand at the end of the row.
        plain = [c for c in cells if not c.strip().endswith("%")]
        if len(plain) == len(years) == len(set(years)) and cells[: len(plain)] == plain and position < len(plain):
            return years[position], u, years
        return None
    return None


_SCOPES = re.compile(r"\bscopes?\s*[-:–]?\s*([1-3](?:\s*(?:\+|&|and|,|/|[-–])\s*(?:scopes?\s*)?[1-3])*)", re.I)
_OF_METRIC = {"ghg_scope1": {1}, "ghg_scope2": {2}, "ghg_scope2_location": {2}, "ghg_scope2_market": {2}, "ghg_scope3": {3}, "ghg_scope12_total": {1, 2}}


def scopes_in(text: str) -> set[int]:
    found: set[int] = set()
    for m in _SCOPES.finditer(text):
        digits = [int(d) for d in re.findall(r"[1-3]", re.sub(r"scopes?", " ", m.group(1), flags=re.I))]
        found |= set(range(min(digits), max(digits) + 1)) if re.search(r"[1-3]\s*[-–]\s*[1-3]", m.group(1)) else set(digits)
    return found


def whole_label(lines: list[str], i: int, label: str) -> str:
    """The label with a bracket that opens on its line and closes on the next ones, or the other way round, made whole:
    "TOTAL (Total Scope 1 + Scope 2" continues "Market based + Scope 3)"."""
    if label.count("(") > label.count(")"):
        for line in lines[i + 1: i + 4]:
            head = line.split(")")[0] if ")" in line else line
            head = re.split(r"(?<![\w.,])\d[\d.,]{2,}", head)[0]
            if len(head.split()) > 12:
                break
            label = f"{label} {head.strip()}"
            if ")" in line:
                return label + ")"
    elif label.count(")") > label.count("("):
        for line in reversed(lines[max(0, i - 3): i]):
            if "(" in line:
                return f"{line[line.rindex('('):].strip()} {label}"
    return label


def share_columns(lines: list[str], i: int, cells: list[str], position: int, reach: int = 45) -> tuple[int, bool] | None:
    """(year, whether the cell is a share) for a row with two figures under each year: "% tCO2 % tCO2", or an amount and
    its intensity. None when the row is not laid out that way."""
    for u in range(i - 1, max(-1, i - 1 - reach), -1):
        years = [c for c in heading_columns(lines[u]) if c is not None]
        if len(set(years)) < 2:
            continue
        if len(cells) != 2 * len(years):
            return None
        firsts, seconds = _numbers(cells[0::2]), _numbers(cells[1::2])
        marks = re.findall(r"%|\bt\s?co2\w*|\btonn?e?s?\b|\bton\b|\bmwh\b|\bgj\b|\bm3\b", " ".join(lines[u: i]).lower())
        if marks.count("%") >= len(years):
            share = 0 if marks[0] == "%" else 1
        elif firsts and seconds and max(firsts) <= 100 < max(seconds):
            share = 0
        elif firsts and seconds and max(seconds) <= 100 < max(firsts):
            share = 1
        else:
            return None
        return years[position // 2], position % 2 == share
    return None


_ONE_PART = re.compile(r"\b(?:divisions?|segments?|subsidiar\w+|joint\s+ventures?|rental|associates?|manufacturing\s+(?:sites?|plants?|only)|head\s*office|headquarters|domestic|overseas|standalone)\b|\bpart\s+of\s+the\s+group\b", re.I)
_BUILDINGS = re.compile(r"\b(?:HQ|headquarters?|head\s+office)\s+(?:office\s+)?buildings?\b", re.I)
_WHOLE_COMPANY = re.compile(r"\b(?:group|consolidated|total|global|worldwide|company[\s-]?wide|overall)\b|\bdomestic\s*(?:\+|&|and|/)\s*(?:overseas|international|foreign)|\bdivisions?\s+and\b", re.I)
_BRACKETS = re.compile(r"[(\[]([^()\[\]]{3,50})[)\]]")


def title_of_part(lines: list[str], u: int) -> str | None:
    """The part of the company that a table's title or heading (line u) names: "(PFRL Division)", "of Subsidiary HQ
    Buildings", "U.S. rental facilities and fleet". None when it names none."""
    for line in lines[max(0, u - 3): u + 1]:
        if (m := _BUILDINGS.search(line)):
            return m.group(0)
        for m in _BRACKETS.finditer(line):
            if (_ONE_PART.search(m.group(1)) or ONE_PLACE.search(m.group(1))) and not _WHOLE_COMPANY.search(m.group(1)):
                return m.group(1)
    for line in lines[max(0, u - 1): u + 1]:
        words = re.sub(r"(?<!\w)[\d.,%()–-]+(?!\w)", " ", line)
        if len(words.split()) <= 14 and not _WHOLE_COMPANY.search(words) and (_ONE_PART.search(words) or ONE_PLACE.search(words)):
            return " ".join(words.split())[:60]
    return None


def columns_of_parts(lines: list[str], i: int, cells: list[str], reach: int = 45) -> str | None:
    """Why a year over the column does not make the figure the company's: every year stands over several columns (one for
    each segment, region or entity), the row has more figures than the heading has years, or the table's own title or
    heading names one part of the company. None when nothing of the sort is seen."""
    figures = _numbers(cells)
    for u in range(i - 1, max(-1, i - 1 - reach), -1):
        cols = heading_columns(lines[u])
        years = [c for c in cols if c is not None]
        if len(set(years)) < 2:
            continue
        if len(years) > len(set(years)):
            if len(figures) >= len(years) - 1 and len(figures) > len(set(years)):
                return "each year stands over several columns, for parts of the company side by side"
            return None
        if len(figures) == 2 * len(years) and len(cells) == len(figures) and not any("%" in c for c in cells):
            pairs = list(zip(figures[0::2], figures[1::2]))
            if all(min(a, b) >= 10 and 0.2 <= a / b <= 5 for a, b in pairs):
                return "two columns stand under each year (the parent company and the group, or two methods)"
        if len(figures) > len(years) and len(figures) != 2 * len(years) and len(cells) != 2 * len(years) and len([c for c in cells if not c.endswith("%")]) > len(cols):
            return f"the row prints {len(figures)} figures under {len(years)} years"
        part = title_of_part(lines, u)
        return f"the table is headed \"{part}\"" if part else None
    return None


def headed_years(lines: list[str], i: int, reach: int = 45) -> tuple[int, set[int]] | None:
    """(line, years) of the nearest heading above line i that names two or more years."""
    for u in range(i - 1, max(-1, i - 1 - reach), -1):
        years = {c for c in heading_columns(lines[u]) if c is not None}
        if len(years) >= 2:
            return u, years
    return None


_LINKING = frozenset("the of in from for and to by at on with as per our was were is are total amounted reported approximately about value unit units method approach basis equivalent equivalents".split())


def word_beside(line_label: str, label: str) -> str | None:
    """The last word before the number, when the row's label does not have it: "Gas 6 327" read as "Scope 1"."""
    words = [w for w in words_of(line_label) if len(w) >= 3 and w not in _UNIT_WORDS and w not in _LINKING and not re.search(r"\d", w)]
    if not words:
        return None
    last, mine = words[-1], set(words_of(label))
    if last in mine or any(m.startswith(last[:5]) or last.startswith(m[:5]) for m in mine if len(m) >= 5 and len(last) >= 5):
        return None
    return last


def both_ways(lines: list[str], i: int, cells: list[str], position: int, reach: int = 45) -> int | None:
    """The year over a cell when the nearest heading has another number of columns than the row: counted from the left
    and from the right, and only when both ways agree on it (or the heading's years outnumber nothing on either side)."""
    for u in range(i - 1, max(-1, i - 1 - reach), -1):
        cols = heading_columns(lines[u])
        if len({c for c in cols if c is not None}) < 2:
            continue
        left = cols[position] if position < len(cols) else None
        back = len(cells) - position
        right = cols[-back] if back <= len(cols) else None
        return left if left is not None and left == right else None
    return None


_SAYS_SCOPE3 = re.compile(r"scopes?\W{0,3}(?:3|iii\b|three)|\bindirect\b|範圍三|范围三|스코프\s*3|スコープ\s*3", re.I)
_SINCE = re.compile(r"\b(?:since|founded|established|incorporated|until|before|by|from|copyright|©)\s+(?:in\s+)?(?:19|20)\d\d\b", re.I)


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


_CHANGE = re.compile(r"\b(?:reduc\w*|decreas\w*|increas\w*|sav(?:ed?|ings?)|avoid\w*|cut|fell|rose|dropp?\w*|lower\w*|down|up)\b[^.;]{0,40}\b(?:by|of|approximately|about|around|nearly|over)\s*$", re.I)


def changed_by(label: str) -> str | None:
    """"Scope 1 emissions were reduced by | 1,234": the number is the change."""
    return "a change, not the amount" if _CHANGE.search(label) else None


def _lost_scale(raw_unit: str | None, unit: UnitMatch, where: str, value: float, printed: float, family: str) -> bool:
    """The unit found is the one the value was worked out with, times a scale ("tonnes" read, "thousand tonnes" printed), or
    the row itself prints it and none was read. Another base unit in a caption (MWh above, GJ read) is a disagreement
    to settle, not a scale to apply; and a scale is never taken away: the first reading saw it somewhere."""
    if printed * unit.factor <= value:
        return False
    before = match_row_unit(str(raw_unit or ""), family)
    if before is None:
        return True
    fold = unit.factor / before.factor
    power = any(abs(fold / 10.0**k - 1) < 0.001 for k in range(1, 10))
    return power or where == ROW


def _share_label(out: Look, row: dict, lines: list[str], raw: str, table: bool, parts: list[str], line_row) -> None:
    """The label of a renewable share: a row whose every word belongs to the measure, or a sentence that ties the number
    to the company's use of renewable energy (share.py)."""
    verdict, why = None, "the number is not on the page"
    around = " ".join(lines[max(0, out.line - 2): out.line + 3]) if out.line is not None else ""
    if table:
        said = " ".join(parts[:-1])
        verdict, why = row_verdict(said, raw, parts[-1], around)
        if verdict and line_row and (other := beside_another(line_row[0], said)):
            verdict, why = None, f"on the page this number stands beside \"{other}\""
    elif line_row:
        verdict, why = row_verdict(f"{line_row[0]} {line_row[2]}", raw, " ".join(line_row[1]), around)
    if verdict is None and out.line is not None and not (table and len(parts[-1].split()) > 1):
        text = "\n".join(lines[max(0, out.line - 4): out.line + 5])
        first = sum(len(x) + 1 for x in lines[max(0, out.line - 4): out.line])
        number = re.sub(r"[%\s*~]+$|^[~\s]+", "", raw)
        at = text.find(number, first) if number else -1
        if at >= 0:
            verdict, why2 = sentence_verdict(text, at, at + len(number))
            why = why2 if not table or verdict else why
    out.metric = verdict
    out.label = "total" if verdict else "part"
    if not verdict:
        out.why["label"] = why or ""
    printed = " ".join([*parts[:-1], str(row.get("raw_unit") or "") if not table else "", raw, lines[out.line] if out.line is not None else ""])
    out.unit = ROW if re.search(r"%|percent|per\s+cent", printed, re.I) else NONE


def look(row: dict, page_text: str, *, company: str | None = None, aliases: list[str] | None = None, doc_year: int | None = None, style: str | None = None) -> Look:
    """Ask the three questions of one stored figure. `row` has metric, fiscal_year, value, raw_value, raw_unit, quote,
    method and period_label; `style` is how the report prints numbers ("us" or "eu") when that is known."""
    metric, quote, raw = row["metric"], row.get("quote") or "", str(row.get("raw_value") or "").strip()
    family = METRICS[metric].family if metric in METRICS else ""
    out = Look()
    if (family not in ("ghg", "energy", "water", "waste") and metric not in SHARES) or not raw or row.get("value") is None:
        return out
    lines = page_text.split("\n")
    out.line = find_row(lines, quote, raw)
    table = row.get("method") in ("table", "table+llm") and " | " in quote
    parts = quote.split(" | ")
    if metric in SHARES:
        here = lines[out.line] if out.line is not None else ""
        line_row = next((x for r in dict.fromkeys((raw, raw.rstrip("% "), f"{raw.rstrip('% ')}%")) if (x := row_in_line(here, r))), None) if here else None
        _share_label(out, row, lines, raw, table, parts, line_row)
        _look_at_year(out, row, lines, page_text, raw, table, parts, line_row, doc_year)
        return out

    # The label: the row's own words, before its first number.
    label = parts[0] if table else ""
    unit_cell = " ".join(parts[1:-1]) if table else str(row.get("raw_unit") or "")
    line_row = row_in_line(lines[out.line], raw) if out.line is not None else None
    if not table and line_row:
        label = line_row[0]
        for back in (1, 2):               # a label printed over two or three lines
            if match_metric(label) is not None or out.line - back < 0 or _figures(lines[out.line - back]) or len(lines[out.line - back].split()) > 14:
                break
            label = f"{lines[out.line - back].strip()} {label}"
    if label:
        said = f"{label} {unit_cell}" if table else label
        out.left = left_over(said, metric, company, aliases)
        if out.line is not None and label.count("(") != label.count(")"):
            whole = whole_label(lines, out.line, label)
            said = f"{whole} {unit_cell}" if table else whole
            if whole != label and scopes_in(whole) - _OF_METRIC.get(metric, scopes_in(whole)):
                out.why["scopes"] = f"the label goes on: \"{whole[-60:]}\""
        wants = _OF_METRIC.get(metric)
        beside = scopes_in(line_row[0]) if line_row else set()
        if wants and beside and (beside - wants or not beside & wants):
            out.why["scopes"] = f"the line it stands on is about Scope {' and '.join(map(str, sorted(beside)))}"
        says = contradiction(said, metric) or changed_by(label) or out.why.pop("scopes", None) or (stands_under(lines, out.line, label, metric, page_text) if out.line is not None else None)
        if says or is_part(label, metric):
            out.label = "part"
            out.why["label"] = says or "one source, place or business"
        elif table and line_row and (other := beside_another(line_row[0], said)):
            out.label = "part"
            out.why["label"] = f"another row: on the page this number stands beside \"{other}\""
        elif out.left:
            out.label = "extra"
            out.why["label"] = "words not accounted for: " + ", ".join(out.left[:6])
        elif match_metric(label, page_text) is None and match_metric(f"{label} {unit_cell}", page_text) is None:
            out.label = "extra"
            out.why["label"] = "the label does not name this metric"
        elif metric == "ghg_scope3" and not _SAYS_SCOPE3.search(said):
            out.label = "extra"            # "Total value chain emissions" can include the company's own
            out.why["label"] = "the label does not say Scope 3"
        elif table and line_row and (word := word_beside(line_row[0], said)):
            out.label = "extra"
            out.left = [word]
            out.why["label"] = f"on the page the number stands beside \"{word}\""
        else:
            out.label = "total"
        if out.label != "part" and out.line is not None:
            n = repeats(lines, out.line, line_row[0] if line_row else label, raw, metric)
            why = f"{n + 1} rows of the page carry this label with different numbers" if n else columns_of_parts(
                lines, out.line, _join_spaced(_cells(parts[-1]), raw) if table else line_row[1] if line_row else [])
            if why:
                out.whole = False
                out.why["whole"] = why

    # The unit: the row's own, else the nearest one stated above it.
    value = float(row["value"])
    style = style or page_style(page_text)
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
        if len(numbers) == 2 and unit.factor >= 1000 and unit.label != "Mt (megatonnes)" and fits(unit.factor):
            out.unit = CONFLICT
            out.why["unit"] = f"\"{raw}\" can be read two ways, a thousand times apart"
        elif fits(unit.factor) or (unit.label == "Mt (megatonnes)" and fits(1.0)):
            out.unit = where
        else:
            out.unit = CONFLICT
            out.why["unit"] = f"{'its own unit' if where == ROW else 'the only unit on the page' if where == PAGE else 'the unit printed above it'} is \"{unit.label}\""
            if len(numbers) == 1 and where in (ROW, CAPTION, PAGE) and unit.label != "Mt (megatonnes)" and _lost_scale(row.get("raw_unit"), unit, where, value, next(iter(numbers)), family):
                out.value = round(next(iter(numbers)) * unit.factor, 4)
                heading = next((u for u in range(out.line - 1, max(-1, out.line - 41), -1) if len({y for y in heading_columns(lines[u]) if y}) >= 2), None) if out.line is not None else None
                out.near = where == ROW or (where == CAPTION and (out.line - at <= 12 or (heading is not None and at >= heading - 3)))

    _look_at_year(out, row, lines, page_text, raw, table, parts, line_row, doc_year)
    return out


def _look_at_year(out: Look, row: dict, lines: list[str], page_text: str, raw: str, table: bool, parts: list[str], line_row, doc_year: int | None) -> None:
    """The year: the heading over this column, counted."""
    label_of_year = str(row.get("period_label") or "")
    guessed = bool(re.search(r"inferred|report\s+year", label_of_year, re.I))
    relative = bool(re.search(r"^(?:current|previous)\s+year$", label_of_year.strip(), re.I))
    named_by_label = bool(label_of_year) and str(int(row["fiscal_year"]))[2:] in label_of_year
    year = int(row["fiscal_year"])
    if out.line is not None:
        cells = _join_spaced(_cells(parts[-1]), raw) if table else line_row[1] if line_row else [m.group(0) for m in _NUM.finditer(lines[out.line])]
        bare = [_MARKS.sub("", c) for c in cells]
        spots = [k for k, c in enumerate(bare) if c == _MARKS.sub("", raw)]
        got = [g for k in spots if (g := year_above(lines, out.line, bare, k))]
        if adds_up(bare):
            out.year = CONFLICT
            out.why["year"] = "the row adds up to its own total, so its columns are parts and not years"
        elif spots and (pair := share_columns(lines, out.line, bare, spots[0])):
            if pair[1]:
                out.year = CONFLICT
                out.why["year"] = "it stands in the column of percentages, beside the amount"
            elif pair[0] == year:
                out.year = HEADING
            else:
                out.year, out.fiscal_year = CONFLICT, pair[0]
                out.why["year"] = f"the heading over this number says {pair[0]}"
        elif got:
            years = {g[0] for g in got}
            if year in years:
                out.year = HEADING
            else:
                out.year = CONFLICT
                named = next(iter(years))
                out.fiscal_year = named if len(years) == 1 else None
                out.why["year"] = f"the heading over this number says {named}" if named else "it stands under a change or target column"
        elif relative:
            out.year = RELATIVE
        elif table and not guessed and not named_by_label:
            out.year = INFERRED
        elif table and not guessed:                                   # the table reader saw the heading over the column: is it there?
            head = headed_years(lines, out.line)
            block = lines[max(0, (head[0] - 2) if head else out.line - 45): out.line + 1]
            if year in (head[1] if head else ()) or any(year in heading_columns(line) for line in block):
                out.year = HEADING
            else:
                out.year = CLAIMED
                out.why["year"] = (f"the heading above it names {', '.join(map(str, sorted(head[1])))} and not {year}" if head else f"{year} is not printed above it")
        else:
            # One figure, no columns to count: a year printed beside it or in the lines just above.
            after = re.split(r"(?<![\w.,])\d{1,3}(?:[,.]\d{3})+|[.;]\s", lines[out.line].split(raw, 1)[-1], maxsplit=1)[0] if raw in lines[out.line] else ""
            told = {y for y in heading_columns(after) if y}      # "26,682 metric tons of CO2e for CY22, 26,442 for CY21"
            near = _SINCE.sub(" ", " ".join(lines[max(0, out.line - 6): out.line + 1]))
            named = {y for y in heading_columns(re.sub(re.escape(raw), " ", lines[out.line])) if y} or {y for y in heading_columns(re.sub(re.escape(raw), " ", near)) if y}
            if len(told) == 1 and not table:
                out.year = NEARBY if told == {year} else CONFLICT
                if told != {year}:
                    out.fiscal_year = next(iter(told))
                    out.why["year"] = f"the text after it says {out.fiscal_year}"
            elif named == {year} and (doc_year is None or doc_year - 3 <= year <= doc_year):
                out.year = NEARBY
            elif not named and len(_numbers([c.rstrip("%") for c in bare])) == 1 and doc_year == year:
                # The only figure of its row, with no year near it: the report's year, if the page or the report's tables say so.
                out.year = REPORT if re.search(rf"(?<!\d){year}(?!\d)|(?<!\d){year - 1}\s*[-–/]\s*{str(year)[2:]}(?!\d)|\bFY\s?'?{str(year)[2:]}(?!\d)", page_text) else COVER
            elif named and year not in named and len(named) == 1:
                out.year, out.fiscal_year = CONFLICT, next(iter(named))
                out.why["year"] = f"the only year printed near it is {out.fiscal_year}"
            elif not guessed and named_by_label and spots and both_ways(lines, out.line, bare, spots[0]) == year:
                out.year = HEADING
            else:
                out.year = INFERRED if guessed or not named_by_label else CLAIMED
    elif not guessed:
        out.year = RELATIVE if relative else (HEADING if table and named_by_label else CLAIMED)
    else:
        out.year = INFERRED
