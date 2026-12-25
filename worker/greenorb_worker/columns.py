"""Which year stands over a number, told from the page's text alone.

The table reader finds a number's column by where things stand on the page. This module checks it by counting: the
heading "2024 2023 2022" has three columns, the row "Scope 1 | 190,984 178,001 179,211" three figures, so 178,001 is
2023's. Most mistakes about years (a base-year column, a heading of the table next door, a "Previous year" that was not)
show up as a count that does not fit.

Headings are untidy, and so are rows. Years carry footnotes ("20242" is 2024 with note 2), two tables share one line of
text, notes and changes in percent stand beside the figures. What is known about these is written down here, once.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, replace
from functools import lru_cache

from .numbers import find_periods, parse_number

REACH = 45                       # lines above a row in which its heading can stand

_DASHES = str.maketrans("‐‑‒–—−", "------")
_PREFIX = r"\b(?:[FCPR]\.?Y\.?|fiscal|financial\s+year)\s*[-'’]?\s*"
_RANGE = re.compile(rf"(?:{_PREFIX})?(?<![\d.,])(?:(?:19|20)\d{{2}}|\d{{2}})\s*[-/]\s*'?(?:(?:19|20)\d{{2}}|\d{{2}}(?:\d{{1,2}})?)(?![\d.,]\d|\d)", re.I)      # "FY 2021-2225": 2021-22, note 25
_NAMED = re.compile(rf"{_PREFIX}((?:19|20)\d{{2}}|\d{{2}})(\d)?(?![\d,.]*\d)", re.I)
_SHORT = re.compile(r"\bF\s?'?(\d{2})(?!\d)")                                                    # "F21 F22 F23"
_YEAR = re.compile(r"(?<![\d.,/\-])((?:19[89]|20[0-4])\d)([1-9]\d?)?(?!\d|,\d|\.\d|\s*[-/]\s*\d{2,4}\b)")
# "2030 target", "target 2030", "by 2030", "2019 Goals": one column, and not a year reported on.
_AIMS = (re.compile(r"\b(?:by|targets?|goals?|ambition)\s*(?:for\s+|by\s+|:\s*)?20[1-5]\d\b", re.I), re.compile(r"\b20[1-5]\d\s*(?:targets?|goals?|ambitions?)\b", re.I),
         re.compile(r"\b(?:vs\.?|versus|compared\s+(?:to|with)|since|from)\s*(?:FY\s?)?20[0-5]\d(?:\s*(?:to|-)\s*20[0-5]\d)?\b", re.I))
# "Metric Target 2021 2020 2019": a column of targets and three years. "Target 2025 2024 2023" stays the target of 2025.
_TARGET_THEN_YEARS = re.compile(r"(?i:targets?|goals?|ambition)\s+(?!20\d[05])(20[0-4]\d)\s+(?:20[0-4]\d\s*){1,}")
_CHANGE = re.compile(
    r"%\s*(?:change|chg|var\w*)|(?:%|percent\w*)?\s*(?:change|variance|variation|difference|deviation|trend|evolution|growth|yoy|y-o-y|cagr)\b(?:\s*\(?%\)?)?"
    r"|\btargets?\b|\bgoals?\b|\bstatus\b|[Δ∆]|\(\+/-\)|\+/-", re.I)
_GAP_WORDS = (r"current|previous|prior|last|this|reporting|comparative|base(?:line)?|reference|restated|revised|updated|audited|unaudited|assured|financial|fiscal|calendar|"
              r"years?|yr|fy|cy|py|actuals?|total|metric|tonnes?|tons?|mt|kwh|mwh|gwh|gj|tj|kl|m3|ml|units?|k?t?co2-?(?:e|eq)?|mt?co2-?(?:e|eq)?|scopes?|data|value|amount|consumption|emissions?|"
              r"in\s+(?:[gtpm]j|[gmkt]wh|kl|mt|tonnes?|t?co2e?|rs\.?|inr|lakhs?|crores?|millions?|thousands?|%)|mj|pj|ended|ending|as|at|on|the|"
              r"jan\w*|feb\w*|mar\w*|apr\w*|may|jun\w*|jul\w*|aug\w*|sep\w*|oct\w*|nov\w*|dec\w*|\d{1,2}(?:st|nd|rd|th)?|note|notes|kpmg|[ivx]{1,5}|[a-z]")
_GAP = re.compile(rf"^(?:[\s*†‡§#^|()\[\]{{}}·•,;:/.%'’\"+-]|\b(?:{_GAP_WORDS})\b|\d\)?)*$", re.I)


@dataclass(frozen=True)
class Column:
    start: int
    end: int
    year: int | None             # None: a change, a trend or a target


@lru_cache(maxsize=50_000)
def columns(line: str) -> tuple[Column, ...]:
    """The columns a heading names, from left to right."""
    t = line.translate(_DASHES)
    found: list[Column] = []

    def add(a: int, b: int, year: int | None) -> None:
        if all(b <= c.start or a >= c.end for c in found):
            found.append(Column(a, b, year))

    # "2020 | Target 2025" is 2025's target; "2019 Goals | 2020 Goals" are the goals of 2019 and 2020.
    ahead, behind = [m for m in _AIMS[0].finditer(t) if not _TARGET_THEN_YEARS.match(t, m.start())], list(_AIMS[1].finditer(t))
    for m in (behind if len(behind) > len(ahead) else ahead):
        add(*m.span(), None)
    for pat in _AIMS[1:]:
        for m in pat.finditer(t):
            add(*m.span(), None)
    spans: dict[tuple[int, int], set[int]] = {}
    for m in _RANGE.finditer(t):
        if (p := find_periods(m.group(0))):
            add(*m.span(), p[0][0])
            spans[m.span()] = {int(y) for y in re.findall(r"(?<!\d)(?:19|20)\d\d(?!\d)", m.group(0))}
    for m in _NAMED.finditer(t):
        y = int(m.group(1))
        year = y if y >= 1900 else 2000 + y if y <= 50 else None
        if year and (m.group(2) is None or y >= 1900):
            add(*m.span(), year)
    plain = [(m, int(m.group(1))) for m in _YEAR.finditer(t)]
    several = len(plain) >= 2
    for m, year in plain:
        if m.group(2) is None or several:
            add(*m.span(), year)
    short = list(_SHORT.finditer(t))
    if len(short) >= 2:
        for m in short:
            add(*m.span(), 2000 + int(m.group(1)))
    for m in _CHANGE.finditer(t):
        add(*m.span(), None)
    # "RY-2023 RY-2022 RY-2021 2022-2023": years that have columns of their own; between them, the change.
    single = {c.year for c in found if (c.start, c.end) not in spans}
    found = [replace(c, year=None) if len(ys := spans.get((c.start, c.end), set())) == 2 and ys <= single else c for c in found]
    return tuple(sorted(found, key=lambda c: c.start))


_TAG = re.compile(r"^\W*[A-Za-zÀ-ÿ]+(?:\W+[A-Za-zÀ-ÿ]+)?\W*$")
_LINKS = frozenset("and to in from of the vs versus by compared with than or for at on until through between was were is are as our we".split())


def _tagged(line: str, found: tuple[Column, ...]) -> bool:
    """Every year has a short name behind it that says whose column it is: "2020 TR 2021 TR 2022 TR 2022 RO 2022 Total"."""
    gaps = [line[a.end: b.start] for a, b in zip(found, found[1:])]
    words = {w for g in gaps for w in re.findall(r"[a-zà-ÿ]+", g.lower())}
    return len(found) >= 3 and None not in {c.year for c in found} and len(line.split()) <= 24 and not words & _LINKS and all(len(g) <= 20 and _TAG.match(g) for g in gaps)


@lru_cache(maxsize=50_000)
def titled_runs(line: str) -> tuple[tuple[tuple[int | None, ...], str], ...]:
    """The headings on a line that stand together, each with the words in front of it: "Emissions (tCO2e) 2024 2025 | GHG
    intensity 2024 2025" is two tables. A sentence that mentions years ("in 2021, compared with 2020") has none."""
    out: list[tuple[list[int | None], str]] = []
    last: Column | None = None
    every = columns(line)
    if _tagged(line, every):
        return ((tuple(c.year for c in every), line[: every[0].start].strip()),)
    apart = True                          # so far, each year of this run has the title in front of it
    for c in every:
        gap = line[last.end if last else 0: c.start].translate(_DASHES)
        again = last is not None and apart and len(gap.split()) >= 2 and out[-1][1].lower().endswith(gap.strip().lower())      # "Emission profile for FY 23 | Emission profile for FY 24"
        if last is not None and (again or len(gap) <= 60 and _GAP.match(gap)):
            out[-1][0].append(c.year)
            apart = again
        else:
            out.append(([c.year], gap.strip()))
            apart = True
        last = c
    return tuple((tuple(r), title) for r, title in out if len({y for y in r if y is not None}) >= 2)


def runs(line: str) -> tuple[tuple[int | None, ...], ...]:
    return tuple(r for r, _ in titled_runs(line))


def years_in(text: str) -> list[int]:
    """Every year a text names, in order."""
    return [c.year for c in columns(text) if c.year is not None]


# ── the row ────────────────────────────────────────────────────────────────────────────────────
_MARKS = re.compile(r"[*†‡#^§]+$")
_BARE_YEAR = re.compile(r"^(?:19|20)\d\d$")
_SMALL = re.compile(r"^\(?\d{1,2}(?:,\d{1,2})*\)?$")          # the number of a note, or of two: "1,2"


_EMPTY = re.compile(r"^(?:[-–—/•]|n/?a|n\.a\.?|nil)$", re.I)


def join_percent(cells: list[str]) -> list[str]:
    """"770 %" is one cell."""
    out: list[str] = []
    for c in cells:
        if c in ("%", "%)", "％") and out and re.search(r"\d", out[-1]):
            out[-1] += "%"
        else:
            out.append(c)
    return out


def _value(cell: str) -> float | None:
    t = _MARKS.sub("", cell)
    return parse_number(t, "us") if re.search(r"\d", t) and not t.endswith("%") else None


def _variants(cells: list[str], at: int) -> list[tuple[list[str], int, bool]]:
    """The row's cells as they can be meant, and where the figure stands in each: all of them; without the years of the
    next table's heading; without note numbers on either side; without changes at the end. The last member says whether
    the variant is as good as the row itself: a row with note numbers or percentages in it is not to be counted as it is."""
    whole = abs(_value(cells[at]) or 0)
    noted = whole >= 100 and any(_SMALL.match(_MARKS.sub("", c)) for c in (cells[0], cells[-1]))
    mixed = not cells[at].endswith("%") and any(c.endswith("%") for c in cells)
    out = [(cells, at, not noted and not mixed)]

    def without(keep: list[bool], base: tuple[list[str], int], strong: bool = False) -> tuple[list[str], int]:
        c, k = base
        if all(keep) or not keep[k]:
            return base
        new = ([x for x, ok in zip(c, keep) if ok], k - keep[:k].count(False))
        out.append((*new, strong))
        return new

    base = (cells, at)
    n_years = sum(1 for c in cells if _BARE_YEAR.match(_MARKS.sub("", c)))
    if n_years >= 2:
        base = without([not _BARE_YEAR.match(_MARKS.sub("", c)) for c in cells], base, True)
    if mixed:
        base = without([not c.endswith("%") for c in base[0]], base, not noted)          # changes and shares, wherever they stand
    big = abs(_value(base[0][base[1]]) or 0)

    def ends(c: list[str], drop) -> tuple[int, int]:
        a, b = 0, len(c)
        while a < b and drop(c[a]):
            a += 1
        while b > a and drop(c[b - 1]):
            b -= 1
        return a, b

    first = _MARKS.sub("", base[0][0])
    if big < 100 and base[1] > 0 and re.fullmatch(r"\(?[1-9]\)?", first) and all(re.search(r"\d[.,]\d", c) for c in base[0][1:]):
        base = without([k > 0 for k in range(len(base[0]))], base)                        # "Scope 2 | 1 14.21 15.00": note 1
    if big >= 100:
        a, b = ends(base[0], lambda x: bool(_SMALL.match(_MARKS.sub("", x))))
        for lo, hi in ((a, len(base[0])), (0, b), (a, b)):
            without([lo <= k < hi for k in range(len(base[0]))], base)
    if big >= 10:
        def slight(x: str) -> bool:
            v = _value(x)
            return x.endswith("%") or x.startswith(("+", "(<", "<")) or (v is not None and abs(v) < 100 and abs(v) * 10 < big) or x in ("-", "–", "—")
        b = len(base[0])
        while b > base[1] + 1 and slight(base[0][b - 1]):
            b -= 1
            without([k < b for k in range(len(base[0]))], base)
        a, _ = ends(base[0], lambda x: bool(_SMALL.match(_MARKS.sub("", x))))
        if a and b < len(base[0]):
            without([a <= k < b for k in range(len(base[0]))], base)
    return out


def _readings(run: tuple[int | None, ...]) -> list[tuple[list[int | None], bool]]:
    """The columns a heading can have: all it names; its years only; without a year that belongs to the title ("Indicator
    for 2020 | 2016 2017 2018 2019 2020"); with a column in front that it names in words ("baseline")."""
    years = [y for y in run if y is not None]
    ahead = next(k for k, y in enumerate(run) if y is not None)
    # "Variance | Variance | 2020 2021 2022": read out of order, the change columns stand at the end of the table.
    out: list[tuple[list[int | None], bool]] = [(list(run), not ahead)]
    if ahead:
        out.insert(0, ([*run[ahead:], *run[:ahead]], False))
    if len(years) != len(run):
        out.append((list(years), True))
    if len(years) > 2 and years[0] in years[1:]:
        out.append((list(years[1:]), True))
    if len(years) > 2 and years[-1] in years[:-1]:
        out.append((list(years[:-1]), True))
    return out


@dataclass(frozen=True)
class Place:
    kind: str                    # exact | agrees | names | other | parts | share | none
    year: int | None = None      # exact, share: the year counted (None under a change or target column)
    line: int | None = None      # the heading's line
    why: str = ""
    title: str = ""              # the words in front of the years
    pair: float | None = None    # parts: the figure in the other of two columns under the same year


# ── the change a row prints ────────────────────────────────────────────────────────────────────
_PERCENT = re.compile(r"^[(\[]?([+-]|[▲▼△↑↓])?\(?(\d{1,4}(?:[.,]\d{1,2})?)\)?%[)\]]?$")
_FALLS = re.compile(r"(?<![\w.,%])-\s?\d{1,3}(?:[.,]\d{1,2})?\s?%|\(\d{1,3}(?:[.,]\d{1,2})?\s?%?\)\s?%?|[▼▽△↓]\s?\d")
_MILESTONES = re.compile(r"\b(?:milestones?|targets?|goals?|ambitions?|objectives?)\b", re.I)


def _change_of(cell: str) -> tuple[float, float, bool] | None:
    """(change in percent, half of its last digit, whether a sign was printed) of "-5.03%", "(4%)", "+2%", "8%"."""
    t = cell.translate(_DASHES).replace("％", "%")
    if not (m := _PERCENT.match(t)):
        return None
    number = m.group(2).replace(",", ".")
    step = 0.5 * 10 ** -(len(number.split(".")[1]) if "." in number else 0)
    down = m.group(1) in ("-", "▼", "△", "↓") or "(" in t
    return (-1 if down else 1) * float(number), step, down or m.group(1) is not None


def _printed_step(cell: str) -> float:
    """Half of the last printed digit: 2.49 is anything from 2.485 to 2.495."""
    m = re.search(r"\.(\d+)\D*$", cell)
    return 0.5 * 10 ** -len(m.group(1)) if m and len(m.group(1)) != 3 else 0.5


def pair_of_change(cells: list[str], signs: bool) -> tuple[int, int, int] | None:
    """(newer, older, the change's cell) of the two figures whose change the row itself prints: in "475,415 323,154
    306,884 -5.03%" 306,884 is 5.03% less than 323,154, so it is the later of the two. `signs`: the page prints its
    falls with a sign, so a change without one is a rise. None when no pair fits, or when either order would."""
    for p, cell in enumerate(cells):
        change = _change_of(cell)
        if change is None or p < 2:
            continue
        c, step, signed = change
        for x, y in ((p - 2, p - 1), (p - 3, p - 2)):
            if x < 0 or cells[x].endswith("%") or cells[y].endswith("%"):
                continue
            a, b = _value(cells[x]), _value(cells[y])
            if not a or not b or a <= 0 or b <= 0:
                continue
            if y == p - 2:                               # "2.49 2.65 -0.16 -5.8%": the difference stands between
                d = _value(cells[p - 1].translate(_DASHES).lstrip("(+-").rstrip(")"))
                if d is None or abs(abs(a - b) - d) > 0.011 * max(a, b):
                    continue
            slack = step + 100 * (_printed_step(cells[x]) / b + a * _printed_step(cells[y]) / b ** 2) + 1e-6
            readings = {c} if signed or signs else {c, -c}
            orders = {(x, y) for r in readings if abs((a / b - 1) * 100 - r) <= slack} | {(y, x) for r in readings if abs((b / a - 1) * 100 - r) <= slack}
            if len(orders) == 1:
                return (*orders.pop(), p)
    return None


def by_change(lines: list[str], i: int, cells: list[str], at: int, stored: int, report_year: int | None, reach: int = REACH) -> Place | None:
    """The year over cells[at] when the columns cannot be counted but the row prints a change that tells which of its
    figures is the latest: those two are this year and the year before, and the others follow the heading from there.
    `stored` is the year the figure was given; None when nothing certain can be said."""
    cells = join_percent(cells)
    page = "\n".join(lines[max(0, i - reach): i + 25]).translate(_DASHES)
    found = pair_of_change(cells, bool(_FALLS.search(page)))
    if found is None or at >= len(cells):
        return None
    newer, older, p = found
    plain = [k for k, c in enumerate(cells) if not c.endswith("%") and _change_of(c) is None and not (p - k == 1 and max(newer, older) == p - 2)]
    if at not in plain:
        return None
    n, o, me = plain.index(newer), plain.index(older), plain.index(at)
    top = next((u for u in range(i - 1, max(-1, i - 1 - reach), -1) if len(set(years_in(lines[u]))) >= 2), None)
    if top is None:
        return None
    seen: dict[tuple[int, int], list[int]] = {}
    for u in range(top, max(-1, top - 4), -1):
        years = years_in(lines[u])
        for h in range(len(years) - 1):
            a, b = (years[h], years[h + 1]) if n < o else (years[h + 1], years[h])
            if a - b == 1:
                seen.setdefault((a, (h if n < o else h + 1) - n), years)
    if not seen:
        years = years_in(lines[top])
        near = {int(y) for y in re.findall(r"(?<!\d)(?:19|20)\d\d(?!\d)", " ".join(lines[max(0, top - 3): top + 2]))}
        both = sorted(set(years))
        if len(both) == 2 and me in (n, o):
            return Place("exact", both[1] if me == n else both[0], top)
        if n < len(years) and years[n] - 1 in near and years[n] - 1 not in years:       # "2023 | 2024 (base year) % 2025 2030": the year before stands on a line of its own
            seen[(years[n], 0)] = [*years[:o], years[n] - 1, *years[o:]]
        else:
            return None
    fits = [k for k in seen if k[0] == report_year] or [k for k in seen if k[1] == 0] if len(seen) > 1 else list(seen)
    if len(fits) != 1:
        return None
    (latest, shift), years = fits[0], seen[fits[0]]
    later = {y for u in range(max(0, top - 2), min(i, top + 3)) if len(lines[u].split()) <= 12 for y in years_in(lines[u]) if latest < y <= (report_year or latest) and y not in years}      # not the targets
    if later:
        # "Unit 2021 2022" with "2023 (%) 2022R*" on the next line (National Bank of Greece): the pair is 2023 and 2022.
        last = max(later)
        return Place("exact", last if me == n else last - 1, top) if me in (n, o) and last - latest == 1 and last == report_year else None
    if me in (n, o):
        return Place("exact", latest if me == n else latest - 1, top)
    year = years[me + shift] if 0 <= me + shift < len(years) else None
    if year is None:
        return Place("agrees", None, top, "it stands under a column whose year is not printed there")
    if year > latest:
        based = stored < latest - 1 and re.search(rf"(?<!\d){stored}(?!\d)", " ".join(lines[max(0, top - 4): top + 2]))      # a base year, printed on a line of its own
        return None if based else Place("agrees", None, top, f"it stands under {year}, a year to come: a target")
    return Place("agrees", year, top)


def latest_by_changes(lines: list[str], i: int, cells: list[str]) -> int | None:
    """The cell that holds the latest figure of a row, when the changes it prints say so: in "16,169 12,824 20,463 18,545
    44.61% -9.38%" 18,545 is 44.61% more than 12,824 and 9.38% less than 20,463. None when they do not agree."""
    cells = join_percent(cells)
    values = [(k, v) for k, c in enumerate(cells) if not c.endswith("%") and _change_of(c) is None and (v := _value(c)) and v > 0]
    changes = [c for cell in cells if cell.endswith(("%", "%)")) and (c := _change_of(cell))]
    if len(values) < 2 or not changes or any(_EMPTY.match(c) or _value(c) == 0 for c in cells):
        return None                       # "2,817.3 2,696.3 2,505.9 0,0 8%": the first of two changes is not printed
    signs = bool(_FALLS.search("\n".join(lines[max(0, i - REACH): i + 25]).translate(_DASHES)))
    newer: set[int] = set()
    older: set[int] = set()
    for c, step, signed in changes:
        pairs = set()
        for x, a in values:
            for y, b in values:
                slack = step + 100 * (_printed_step(cells[x]) / b + a * _printed_step(cells[y]) / b ** 2) + 1e-6
                if x != y and any(abs((a / b - 1) * 100 - r) <= slack for r in ({c} if signed or signs else {c, -c})):
                    pairs.add((x, y))
        if len(pairs) != 1 or abs(c) < 1:
            return None
        x, y = pairs.pop()
        newer.add(x)
        older.add(y)
    left = newer - older
    return left.pop() if len(left) == 1 else None


_HEADS = re.compile(r"\b(?:units?|kpis?|metrics?|indicators?|restate\w*|parameters?|particulars|description|disclosures?)\b", re.I)
_TOPIC = re.compile(r"\b(?:emissions?|energy|water|waste|ghg|co2\w*|scopes?|environment\w*|performance|fiscal|financial|year)\b", re.I)      # "Emissions 2022"
_TELLS = re.compile(r"\b(?:in|to|from|since|until|than|was|were|we|our|vs|versus|compared|against|reduc\w+|achiev\w+|targets?|goals?|base\w*|by\s+(?:19|20)\d\d)\b", re.I)
_AMOUNT = re.compile(r"(?<![\w.,])(?:\d{3,}|\d[\d.,]*[.,]\d+)(?![\w%]*\d)")


def _in_order(heading: list[int | None]) -> bool:
    """The years run one way. "FY2021 FY2022 FY2023 FY2020" was read out of order from two lines of heading."""
    years = [y for y in heading if y is not None]
    return years == sorted(years) or years == sorted(years, reverse=True)


_TO_COME = 2028          # no report has figures of these years yet


def _out_of_order(heading: list[int | None]) -> bool:
    """"FY 2022-23 | FY 2021-22 | FY 2023-24": the text of the heading was not taken in the order of its columns. A base
    year in front ("2019 | 2024 2023"), or a year given twice, is in order."""
    years = [y for y in heading if y is not None]
    if any(y >= _TO_COME for y in years):
        # "2024 | 2023 | base year | 2025 2030 2050": what stands behind the years is a row of milestones.
        run = next((k for k in range(len(years), 1, -1) if _in_order(years[:k]) and max(years[:k]) < _TO_COME), 1)
        years = [y for k, y in enumerate(years) if y < _TO_COME and not (k >= run and y > max(years[:run]))]
    if len(set(years)) != len(years) or len(years) < 3 or _in_order(years):
        return False
    return not (_in_order(years[1:]) and years[0] < min(years[1:]))


def place(lines: list[str], i: int, cells: list[str], at: int, year: int, reach: int = REACH, elsewhere: int | None = None) -> Place:
    """_place, with the title of the heading it settled on."""
    out = _place(lines, i, cells, at, year, reach, elsewhere)
    if out.kind in ("names", "none") and at < len(cells) and any(_EMPTY.match(c) for c in cells) and not _EMPTY.match(cells[at]):
        # "- 25,108 25,793" under two years: the dash is a note's or a unit's column.
        full = [c for c in cells if not _EMPTY.match(c)]
        less = _place(lines, i, full, at - sum(1 for c in cells[:at] if _EMPTY.match(c)), year, reach, elsewhere)
        out = replace(less, kind="agrees") if less.kind in ("exact", "agrees") and less.year == year else out
    if out.line is None:
        return out
    titled = titled_runs(lines[out.line])
    named = [t for r, t in titled if (out.year or year) in r] or [t for _, t in titled]
    # The same years over two tables: the row stands under the first when nothing says otherwise.
    return replace(out, title=named[0] if len(set(named)) == 1 else "") if named else out


def _same_heading(a: str, b: str) -> bool:
    """Two headings of one table: the same words around other years."""
    x, y = ({w.lower() for w in re.findall(r"[A-Za-z]{2,}", re.sub(_PREFIX, " ", t, flags=re.I))} for t in (a, b))
    return bool(x) and x == y


def _place(lines: list[str], i: int, cells: list[str], at: int, year: int, reach: int, elsewhere: int | None) -> Place:
    """Where the figure cells[at] of the row on line i stands under the headings above it.

    exact    the nearest heading has as many columns as the row has figures: `year` is what it says over this one
    agrees   a heading has as many once notes, changes or a baseline are set aside, and it says the stored year
    names    a heading names the stored year, but the columns cannot be counted
    parts    each year stands over several columns: segments, regions, the parent and the group
    share    each year stands over an amount and its percentage, and this is the percentage
    other    the headings above name other years, and not the stored one
    none     no heading with two or more years stands above
    `elsewhere` is how many figures stand together with this one on the page, when the row as it was read has more."""
    cells = join_percent(cells)
    if at >= len(cells):
        return Place("none")
    if len(cells) == 2:
        # "Parameter | Unit | FY 2024-25 | Current year ... | FY 2023-24 | Previous year | 24,14,265 28,13,723"
        ones = [(u, next(iter(ys))) for u in range(max(0, i - 12), i) if len(ys := set(years_in(lines[u]))) == 1 and len(lines[u].split()) <= 6]
        if len(ones) == 2 and abs(ones[0][1] - ones[1][1]) == 1 and not any(len(set(years_in(lines[u]))) > 1 for u in range(ones[0][0], i)):
            y = ones[at][1]
            return Place("agrees" if y == year else "exact", y, ones[at][0])
    if len(cells) <= 2:
        # "KPI | Unit | 2023 | Restatement": a heading with one year over rows of one or two figures.
        for u in range(i - 1, max(-1, i - 16), -1):
            only = set(years_in(lines[u]))
            if len(only) > 1 or len(_AMOUNT.findall(lines[u])) > len(cells):
                break
            if len(only) == 1 and len(lines[u].split()) <= 9 and (_HEADS.search(lines[u]) or _TOPIC.search(lines[u]) and not _TELLS.search(lines[u])):
                y = next(iter(only))
                return Place("agrees", y, u) if y == year else Place("exact" if _HEADS.search(lines[u]) else "other", y, u, f"the heading above it names {y} and not {year}")
    variants = _variants(cells, at)
    above = [(u, found) for u in range(i - 1, max(-1, i - 1 - reach), -1) if (found := runs(lines[u]))]
    if not above:
        return Place("none")
    counted: Place | None = None          # the nearest heading that can be counted, when it says another year than the stored one
    weaker: Place | None = None           # the same once a note or a change was set aside in the row
    parts: Place | None = None
    garbled: set[int | None] | None = None
    for u, found in above:
        if counted is not None and counted.line - u > 12:
            break
        if counted is not None and sum(1 for w in lines[u].split() if w.isalpha() and w.islower()) >= 10:
            continue                      # a sentence with two years does not outweigh a heading that was counted
        baseline = bool(re.search(r"\bbase(?:line|\s+year)?\b", lines[u], re.I))
        every = tuple(years_in(lines[u]))
        whole_line = [(every, False)] if len(every) > max(map(len, found)) and len(lines[u].split()) <= 30 else []      # "2021 (incl. GV) 2021 (excl. GV) 2020 2019"
        for run, sure in [*((r, True) for r in found), *whole_line]:
            for full, plain in _readings(run):
                plain = plain and sure
                cut = _targets_from(lines, u, full)
                for row, k, strong in variants:
                    heading = full
                    if cut and len(row) == len(full):
                        if k >= cut:
                            parts = parts or Place("parts", None, u, "it stands in a column of targets, beside the years")
                            continue
                        row, heading = row[:cut], full[:cut]
                    if len(row) == len(heading):
                        if _out_of_order(heading):
                            garbled = garbled or set(heading)       # the same years in order further up say how it was meant
                            continue
                        y = heading[k]
                        if y is not None and heading.count(y) == 1 and (rest := _larger_group(heading, row, k)) is not None:
                            parts = parts or Place("parts", None, u, "the heading has two groups of columns with years of their own, and in the years both have, this group is the smaller", pair=rest)
                            continue
                        if y is not None and heading.count(y) > 1:
                            others = [abs(v) for j, h in enumerate(heading) if h == y and j != k and (v := _value(row[j])) is not None]
                            parts = parts or Place("parts", y if y == year else None, u, "each year stands over several columns, for parts of the company side by side", pair=max(others, default=None))
                        elif y == year:
                            near = counted is None and parts is None and u == above[0][0]
                            first = counted or weaker
                            if garbled is not None and garbled != set(heading):
                                return Place("names", None, u, "the years of its heading stand in no order, so its column is not certain")
                            # "FY2014 FY2015" over "(2015/3) (2016/3)" is one heading, and "2023 2022 2021 2020 ... 2024" the same years as further up, cut up.
                            same = first is weaker and first is not None and set(years_in(lines[first.line])) == set(heading)
                            if first is not None and first.line - u > 1 and not same:
                                # The nearest heading was counted and says another year. A table goes on under its second heading
                                # ("DESCRIPTION UNIT FY21 FY22 FY23", then "... CY20 CY21 CY22"); with other words it may be the
                                # heading of the table next door, and then nobody can tell.
                                return first if _same_heading(lines[first.line], lines[u]) else Place("names", None, first.line, f"two headings stand above it, and they put it under {first.year} and {y}")
                            return Place("exact" if strong and plain and near and _in_order(heading) else "agrees", y, u)
                        elif strong and plain and counted is None and parts is None and u == above[0][0] and _in_order(heading) and not any(year in r for r in found if r is not run):
                            counted = Place("exact", y, u)
                        elif y is not None and weaker is None and parts is None and u == above[0][0] and sure and _in_order(heading) and not any(year in r for r in found if r is not run):
                            weaker = Place("exact", y, u)
                    if baseline and len(row) == len(heading) + 1 and k >= 1 and heading[k - 1] == year and heading.count(year) == 1:
                        return Place("agrees", year, u)
    if counted is not None or parts is not None:
        return counted or parts
    if garbled is not None:
        return Place("names", None, above[0][0], "the years of its heading stand in no order, so its column is not certain")
    u, found = above[0]
    # "2019* 2023" over "Units 2020* 2021* 2022": one heading printed on two or three lines, its years in order.
    block = [years_in(lines[v]) for v in range(max(0, u - 2), min(i, u + 3))]
    apart = [y for ys in block for y in ys]
    if sum(1 for ys in block if ys) >= 2 and len(set(apart)) == len(apart):
        longest = max(block, key=len)
        ordered = sorted(apart, reverse=len(longest) >= 2 and longest[0] > longest[-1])
        for row, k, _ in variants:
            if len(row) == len(ordered):
                return Place("agrees", ordered[k], u)
    run = next((r for r in found if year in r), found[0])
    named = [y for y in run if y is not None]
    nearest = _uncounted(u, named, cells, at, year, elsewhere, alone=len(years_in(lines[u])) == len(named))
    if nearest.kind == "other" and (named := next((v for v, rs in above if any(year in r for r in rs)), None)) is not None:
        return Place("names", None, named)
    return nearest


def _targets_from(lines: list[str], u: int, heading: list[int | None]) -> int | None:
    """Where the targets begin: "2018 2019 2020 2021 2022 2023 | 2023 2024" under a line that says "Targets Targets"."""
    if not any(re.search(r"\btargets?\W*$", x, re.I) for x in lines[max(0, u - 2): u + 1]):
        return None
    return next((j for j in range(2, len(heading)) if heading[j] is not None and heading[j] in heading[:j]), None)


def _larger_group(heading: list[int | None], row: list[str], k: int) -> float | None:
    """"Manufacturing 2020 2021 2022 2023 | Complete portfolio 2022 2023": a figure of 2020 stands in the first group, and
    where both groups have a year (2022, 2023) the first is the smaller. The other group's figure for the nearest year."""
    if any(y is None for y in heading) or len(set(heading)) == len(heading):
        return None
    groups, start = [], 0
    for j in range(1, len(heading) + 1):
        if j == len(heading) or heading[j] in heading[start:j]:
            groups.append(range(start, j))
            start = j
    mine = next(g for g in groups if k in g)
    if len(groups) != 2 or len(mine) < 2:
        return None
    other = groups[1] if mine is groups[0] else groups[0]
    both = [(_value(row[a]), _value(row[b]), abs(heading[a] - heading[k])) for a in mine for b in other if heading[a] == heading[b]]
    if len(both) < 2 or any(not x or not z or z <= 1.02 * x for x, z, _ in both):
        return None
    return min(both, key=lambda t: t[2])[1]


def _uncounted(u: int, years: list[int], cells: list[str], at: int, year: int, elsewhere: int | None, alone: bool = True) -> Place:
    """The nearest heading and the row have different numbers of columns. `alone`: its line names no other year."""
    distinct = list(dict.fromkeys(years))
    values = [_value(c) for c in cells]
    figures = [v for c, v in zip(cells, values) if v is not None and not _BARE_YEAR.match(_MARKS.sub("", c))]
    if alone and len(cells) == 2 * len(years) and len(distinct) == len(years):
        firsts, seconds = cells[0::2], cells[1::2]
        a, b = [abs(v or 0) for v in values[0::2]], [abs(v or 0) for v in values[1::2]]
        small_first = all(c.endswith("%") for c in firsts) or max(a) <= 100 < max(b)
        small_second = all(c.endswith("%") for c in seconds) or max(b) <= 100 < max(a)
        if small_first != small_second:                                  # "% | tCO2 | % | tCO2", or an amount and its intensity
            own = at % 2 == (1 if small_first else 0)
            return Place("agrees" if years[at // 2] == year else "names", year if years[at // 2] == year else None, u) if own else Place("share", years[at // 2], u)
        both = [(x, y) for x, y, p, q in zip(a, b, values[0::2], values[1::2]) if p is not None or q is not None]      # "- -": neither had any that year
        if both and all(min(x, y) >= 10 and 0.2 <= x / y <= 5 for x, y in both):
            return Place("parts", None, u, "two columns stand under each year (the parent company and the group, or two methods)", pair=values[at + 1 if at % 2 == 0 else at - 1])
    if alone and len(cells) == 3 * len(years) and len(distinct) == len(years) and None not in values:
        threes = [values[k: k + 3] for k in range(0, len(values), 3)]
        for whole in (2, 0):                             # "Company A | Company B | Together" under each year, or the sum in front
            if all(t[whole] > 0 and abs(sum(t) - 2 * t[whole]) <= 0.005 * t[whole] for t in threes):
                return Place("names" if at % 3 == whole else "parts", None, u, "three columns stand under each year, two parts and their sum", pair=None if at % 3 == whole else threes[at // 3][whole])
    count = min(len(figures), elsewhere) if elsewhere else len(figures)
    if len(years) > len(distinct) and count > len(distinct) and years.count(year) != 1:
        return Place("parts", None, u, "each year stands over several columns, for parts of the company side by side")
    if len(distinct) >= 2 and count >= 2 * len(distinct):
        return Place("parts", None, u, f"the row prints {count} figures under {len(distinct)} years")
    return Place("names", None, u) if year in years else Place("other", None, u, f"the heading above it names {', '.join(map(str, sorted(set(years))))} and not {year}")
