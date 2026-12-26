"""Deterministic extraction of metric values from table-like rows.

For every visual row that carries numbers, we
  1. resolve its label (own text, or wrapped label lines just above / below it),
  2. map each number to a reporting period by x-alignment with the nearest
     header row above it ("FY2023-24", "FY23 (Current Financial Year)", "2022 2023"),
  3. find the unit (unit cell, label, or a caption between the header and the row),
  4. normalise to canonical units.
Every value produced here is grounded by construction: it was read from the page.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field, replace
from datetime import date

from .columns import years_in
from .metrics import METRICS, match_intensity, match_metric, not_a_figure, reads_as_sentence
from .numbers import find_periods, is_null_token, parse_number
from .pdf import Cell, Page, Row
from .units import SCALED_LABELS, UnitMatch, match_row_unit, match_unit, plausible, plausible_for, ratio_unit, scale_label
from .units import TOTAL_MIN, credible_total


@dataclass
class Candidate:
    metric: str
    fiscal_year: int
    value: float | None
    unit: str
    raw_value: str
    raw_unit: str | None
    page: int
    quote: str
    method: str = "table"
    confidence: float = 0.8
    grounded: bool = True
    period_label: str | None = None
    boundary: str | None = None
    unit_ambiguous: bool = False
    notes: list[str] = field(default_factory=list)
    status: str = "extracted"   # extracted | rejected

    @property
    def key(self) -> tuple:
        return (self.metric, self.fiscal_year, self.boundary or "")


_METRIC_WORDS = re.compile(r"scope|emission|energy|water|waste|ghg|withdraw|consum|generated|renewable|total", re.I)
_CURRENT = re.compile(r"current\s+(?:financial\s+|reporting\s+)?year|\bcurrent\s+fy|reporting\s+year", re.I)
_PREVIOUS = re.compile(r"previous\s+(?:financial\s+|reporting\s+)?year|\bprevious\s+fy|prior\s+year", re.I)
_BOUNDARY = re.compile(r"\b(standalone|consolidated|subsidiar(?:y|ies))\b", re.I)
_FY_LIKE = re.compile(
    r"(?:\bF\.?Y\.?\s*'?)?(?<!\d)(?:19|20)\d{2}\s*[-–/]\s*(?:19|20)?\d{2}(?!\d)|\bF\.?Y\.?\s*'?(?:(?:19|20)\d{2}|\d{2})(?![\d\-–/])|\bCY\s*20\d{2}"
    r"|\b[FPC]\.?Y\.?\s*'?\d{2}\s*[-–/]\s*'?\d{2}(?!\d)",  # FY 23-24, PY 22-23
    re.I,
)
_RATIO = re.compile(r"/\s*$|/\s*\w|\bper\b|intensity|revenue|turnover|\bk?g\s+of\s+co2", re.I)
_PLAIN_YEAR = re.compile(r"^\(?(?:FY|CY|RY)?\s*-?\s*((?:19|20)\d{2})\)?\s*(?:[*†‡^¹²³⁴⁵⁶⁷⁸⁹]+|\(?base(?:line)?(?:\s+year)?\)?)?$", re.I)
_NOTED_YEAR = re.compile(r"^((?:19|20)\d{2})[1-9]$")            # "20242": 2024 with note 2, when the other cells are years
_TAGGED_YEAR = re.compile(r"^(?:FY|CY)?\s*((?:19|20)\d{2})\s+([A-Za-zÀ-ÿ(][A-Za-zÀ-ÿ()+&./ -]{0,24})$")      # "2022 TR", "2022 RO", "2022 Total (TR+RO)": whose column it is
_ALL_OF_THEM = re.compile(r"\b(?:total|group|consolidated|overall|global|all)\b", re.I)
_TWO_YEARS = re.compile(r"^\s*((?:19|20)\d{2})\s*[-–/]\s*((?:19|20)\d{2})\s*$")
_HEADS = re.compile(r"\b(?:units?|kpis?|metrics?|indicators?|parameters?|particulars|descriptions?|disclosures?)\b", re.I)


def _is_value_cell(c: Cell) -> bool:
    t = c.text.strip()
    if is_null_token(t):
        return True
    return parse_number(t) is not None or parse_number(t.replace(" ", "")) is not None


# First line of a unit that wraps onto the next row ("Metric" / "tonnes"): a unit, not a label.
_UNIT_FRAGMENT = re.compile(r"^(?:k?g\s+of\s+co2\w*|metric|mt|tonnes?|kilo\s*-?\s*litres?|kl|gj|mwh|kwh|giga\s*joules?|cubic|m3|units?)\b[\w\s.]{0,12}$", re.I)


_SCOPE_LABEL = re.compile(r"\bscope\s*[123]\b|\bemissions?\b.*\(", re.I)


def _is_unit_cell(c: Cell) -> bool:
    if _UNIT_FRAGMENT.match(c.text.strip()):
        return True
    # "Scope 1 emissions (in tons CO2e)" is a label that carries its unit, not a unit cell.
    if _SCOPE_LABEL.search(c.text) and len(c.text.split()) >= 3:
        return False
    if _METRIC_WORDS.search(c.text) and not re.search(r"co2|equivalent", c.text, re.I):
        return False
    return any(match_unit(c.text, fam) for fam in ("ghg", "energy", "water", "waste")) and len(c.text) < 60


@dataclass
class HeaderCol:
    xc: float
    year: int
    label: str
    explicit: bool
    part: bool = False           # a column of one part of the company, or of a change: what stands under it is not the year's total


def _header_columns(row: Row, doc_year: int | None) -> list[HeaderCol]:
    cols: list[HeaderCol] = []
    plain: list[tuple[Cell, int]] = []
    noted: list[tuple[Cell, int]] = []
    tagged = [(c, int(m.group(1)), m.group(2)) if (m := _TAGGED_YEAR.match(c.text.strip())) and len(c.text.split()) <= 4 else (c, int(p.group(1)), "")
              for c in row.cells if (m := _TAGGED_YEAR.match(c.text.strip())) or (p := _PLAIN_YEAR.match(c.text.strip()))]
    if sum(1 for *_, tag in tagged if tag) >= 2 and len(tagged) >= 3 and not any(_CHANGES.search(tag) for *_, tag in tagged):
        many = {y for _, y, _ in tagged if sum(1 for _, z, _ in tagged if z == y) > 1}
        return [HeaderCol(c.xc, y, str(y), True, part=y in many and not _ALL_OF_THEM.search(tag)) for c, y, tag in tagged]
    singles = {int(m.group(1)) for c in row.cells if (m := _PLAIN_YEAR.match(c.text.strip()))}
    for c in row.cells:
        t = c.text
        if (m := _TWO_YEARS.match(t)) and {int(m.group(1)), int(m.group(2))} <= singles:
            cols.append(HeaderCol(c.xc, int(m.group(2)), t.strip(), True, part=True))          # "2023 | 2022 | 2021 | 2022-2023": the change
            continue
        if _FY_LIKE.search(t) or re.search(r"(?:19|20)\d{2}\s*[-–/]\s*\d{2}", t):
            found = find_periods(t)
            if found:
                # One cell can hold several merged headers ("FY2024-25 FY2023-24"): spread them evenly.
                step = (c.x1 - c.x0) / len(found)
                for k, (year, label) in enumerate(found):
                    xc = c.xc if len(found) == 1 else c.x0 + step * (k + 0.5)
                    cols.append(HeaderCol(xc, year, label, True))
                continue
        m = _PLAIN_YEAR.match(t.strip())
        if m:
            plain.append((c, int(m.group(1))))
            continue
        if (m := _NOTED_YEAR.match(t.strip())):
            noted.append((c, int(m.group(1))))
            continue
        if doc_year and _CURRENT.search(t) and not _FY_LIKE.search(t):
            cols.append(HeaderCol(c.xc, doc_year, "Current year", False))
        elif doc_year and _PREVIOUS.search(t) and not _FY_LIKE.search(t):
            cols.append(HeaderCol(c.xc, doc_year - 1, "Previous year", False))
    if noted and plain:
        both = sorted([*plain, *noted], key=lambda cy: cy[0].x0)
        if {abs(a[1] - b[1]) for a, b in zip(both, both[1:])} == {1}:
            plain = both
    if len(plain) >= 2 and _runs_as_a_heading([y for _, y in plain], doc_year):
        cols.extend(HeaderCol(c.xc, y, str(y), True) for c, y in plain)
    elif len(plain) == 1 and not cols and len(row.cells) <= 4 and row.cells[-1] is plain[0][0] and _HEADS.search(" ".join(c.text for c in row.cells[:-1])):
        cols.append(HeaderCol(plain[0][0].xc, plain[0][1], str(plain[0][1]), True))            # "Parameter | 2023"
    return cols


_CHANGES = re.compile(r"\b(?:change|chg|var\w*|vs|versus|target|goal|to|and)\b|%", re.I)


def _names_years(row: Row, lo: float, hi: float) -> bool:
    """A line of column headings that could not be read: two or more of its cells over these values name a year. The table
    below it has its own columns, so a heading further up is another table's."""
    return sum(1 for c in row.cells if lo <= c.xc <= hi and len(c.text.split()) <= 5 and years_in(c.text)) >= 2


def _runs_as_a_heading(years: list[int], doc_year: int | None) -> bool:
    """Years that read as a heading and not as figures: one after the other, or in order with a base year or a target
    beside them ("2012 2022 2023 2024", "2024 2023 2019 2030"). Left out until 25 Dec 2026, a base year's column was
    taken for the year next to it."""
    if {abs(a - b) for a, b in zip(years, years[1:])} <= {1}:
        return True
    latest = max(doc_year or 0, date.today().year)
    if not all(1985 <= y <= 2060 for y in years):
        return False
    past = [y for y in years if y <= latest]                      # a year to come is a target's column
    return len(past) >= 2 and len(set(past)) == len(past) and past in (sorted(past), sorted(past, reverse=True)) and latest - max(past) <= 12


def _stack(upper: Row, lower: Row) -> Row:
    """Two header lines read as one: each lower cell joins the upper cell it sits under ("FY 2024-" over "25")."""
    cells: list[Cell] = []
    used: set[int] = set()
    for u in upper.cells:
        text, x0, x1 = u.text, u.x0, u.x1
        for i, c in enumerate(lower.cells):
            if i in used:
                continue
            overlap = min(u.x1, c.x1) - max(u.x0, c.x0)
            if overlap > 0 or abs(u.xc - c.xc) <= max(8.0, (u.x1 - u.x0) / 2):
                text, x0, x1 = f"{text} {c.text}", min(x0, c.x0), max(x1, c.x1)
                used.add(i)
        cells.append(Cell(x0, x1, text))
    cells += [c for i, c in enumerate(lower.cells) if i not in used]
    return Row(y=lower.y, cells=sorted(cells, key=lambda c: c.x0))


def _header_at(rows: list[Row], k: int, doc_year: int | None) -> tuple[list[HeaderCol], int]:
    """Period columns of the header that ends at row k, and the index of its first line.

    A header cell often wraps: "FY 2024-" over "25", or "Current Financial Year" over "(2024-25)". When
    row k alone gives no periods (or fewer than the lines above it would), the one or two lines right
    above it are read together with it."""
    best, top = _header_columns(rows[k], doc_year), k
    merged = rows[k]
    for j in (k - 1, k - 2):
        if j < 0 or merged.y - rows[j].y > 16 * (k - j) or len(rows[j].cells) > 12:
            break
        merged = _stack(rows[j], merged)
        cols = _header_columns(merged, doc_year)
        explicit = sum(c.explicit for c in cols)
        if explicit > sum(c.explicit for c in best):
            best, top = cols, j
    return best, top


@dataclass
class Tail:
    """The header of a table still open at the bottom of a page, for rows that continue on the next one."""
    page: int
    cols: list[HeaderCol]
    bcols: list[tuple[float, str]]
    caption: str  # header lines and the lines just above them, where the unit is usually stated


def table_tail(page: Page, doc_year: int | None, prev: "Tail | None" = None) -> "Tail | None":
    """The last period header on `page`, if its table runs to the bottom of the page.

    A page with no header of its own passes the previous page's header on, so a table can span three pages."""
    rows = page.rows
    for k in range(len(rows) - 1, -1, -1):
        cols, top = _header_at(rows, k, doc_year)
        if len(cols) < 2:
            continue
        last_value = max((i for i in range(k + 1, len(rows)) if any(_is_value_cell(c) for c in rows[i].cells[1:])), default=None)
        open_at_bottom = k >= len(rows) - 4 or (last_value is not None and last_value >= len(rows) - 4)
        if not open_at_bottom:
            return None
        bcols: list[tuple[float, str]] = []
        for kk in range(k, max(-1, top - 4), -1):
            if (b := _boundary_cols(rows[kk])):
                bcols = b
                break
        return Tail(page.number, cols, bcols, " ".join(r.text for r in rows[max(0, top - 3): k + 1]))
    if prev is not None and prev.page == page.number - 1 and rows:
        return Tail(page.number, prev.cols, prev.bcols, prev.caption)
    return None


def _boundary_cols(row: Row) -> list[tuple[float, str]]:
    return [(c.xc, m.group(1).lower()) for c in row.cells if (m := _BOUNDARY.search(c.text))]


def _continuation(text: str, before: str = "") -> bool:
    """Does `text` continue a wrapped label (rather than start a new one)?"""
    t = text.strip()
    if not t:
        return False
    b = before.strip()
    if b and (b[-1] in ",(-–/&" or b.count("(") > b.count(")")):
        return True
    # "Total Scope 1 and" / "… per rupee of": the label clearly runs on to the next line.
    if b and re.search(r"\b(?:and|or|of|per|in|from|to|for|by|the|with)$", b, re.I):
        return True
    return t[0].islower() or t[0] in "(-–,&" or len(t.split()) <= 2


_TRAILING_NUM = re.compile(r"^(?P<text>.*[A-Za-z)].*?)\s+(?P<num>[-–(]?\d[\d,.\s]*\d\)?|\d|-|–|—)$")


def _split_trailing_numbers(cells: list[Cell]) -> list[Cell]:
    """Tight tables can glue the first value onto the unit/label cell ("tCO2e 8,56,434"); split it off."""
    out: list[Cell] = []
    for c in cells:
        m = _TRAILING_NUM.match(c.text)
        # "Total Scope 1" / "Category 3" end in a number that is part of the label.
        if m and re.search(r"\b(?:scope|category|cat\.?|tier|phase|unit|plant|no\.?)$", m.group("text").strip(), re.I):
            m = None
        if m and not _is_value_cell(c) and (parse_number(m.group("num")) is not None or is_null_token(m.group("num"))):
            width = c.x1 - c.x0
            cut = c.x0 + width * len(m.group("text")) / max(1, len(c.text))
            out.append(Cell(c.x0, cut, m.group("text").strip()))
            out.append(Cell(cut + width * 0.02, c.x1, m.group("num").strip()))
        else:
            out.append(c)
    return out


def _starts_label(c: Cell) -> bool:
    t = c.text.strip()
    if _is_value_cell(c) or t.endswith("%") or _is_unit_cell(c) or _FY_LIKE.search(t):
        return False
    return len(re.findall(r"[A-Za-z]{2,}", t)) >= 2 or (len(t) >= 8 and t[0].isalpha())


def _split_side_by_side(rows: list[Row]) -> list[Row]:
    """Two tables printed side by side share baselines, so one visual row reads
    "Scope 1 | 8,56,434 | 7,90,112 | Water withdrawal | 4,11,000 | 4,56,789". Split such a row where a new
    label follows numbers and has numbers of its own, so each half keeps its own label and columns."""
    out: list[Row] = []
    for row in rows:
        cells = row.cells
        cuts = [0]
        seen_value = False
        for i, c in enumerate(cells):
            if _is_value_cell(c) and parse_number(c.text) is not None:
                seen_value = True
            elif seen_value and _starts_label(c) and any(parse_number(x.text) is not None for x in cells[i + 1:]):
                cuts.append(i)
                seen_value = False
        if len(cuts) == 1:
            out.append(row)
        else:
            out.extend(Row(y=row.y, cells=cells[a:b]) for a, b in zip(cuts, cuts[1:] + [len(cells)]))
    return out


_PERCENT_CELL = re.compile(r"^\s*(?:in\s+)?\(?(?:%|per\s?cent(?:age)?)\)?\s*$", re.I)      # "Renewable electricity | % | 61 74": a unit, not the row's name


def _row_parts(row: Row) -> tuple[list[Cell], list[Cell], list[Cell]]:
    """Split a row into label cells, unit cells and value cells (values are right of the label)."""
    cells = _split_trailing_numbers(row.cells)
    first_val = next((i for i, c in enumerate(cells) if _is_value_cell(c)), None)
    if first_val == 0 and len(cells) > 1 and not _is_value_cell(cells[1]):
        # "1 | Total Scope 1 emissions | 1,234" – a leading enumeration, not a value.
        first_val = next((i for i, c in enumerate(cells) if i > 1 and _is_value_cell(c)), None)
    if first_val is None:
        return cells, [], []
    head = cells[:first_val]
    values = [c for c in cells[first_val:] if _is_value_cell(c) or c.text.strip().endswith("%")]
    units = [c for c in head if _is_unit_cell(c) or (len(head) > 1 and _PERCENT_CELL.match(c.text))]
    labels = [c for c in head if c not in units]
    # The label is the cell nearest the numbers. Earlier cells only join it when they sit close
    # by; otherwise they are narrative text from another column sharing the baseline.
    if len(labels) > 1:
        keep = [labels[-1]]
        for c in reversed(labels[:-1]):
            if keep[0].x0 - c.x1 < 60 and len(c.text.split()) <= 8:
                keep.insert(0, c)
            else:
                break
        labels = keep
    # unit cells can also sit among the values ("tCO2e | 1,234 | 1,100")
    units += [c for c in cells[first_val:] if c not in values and _is_unit_cell(c)]
    return labels, units, values


_BARE_YEAR = re.compile(r"\s*\(?(?:19[5-9]\d|20\d\d)\)?\s*")


def _year_row(values: list[Cell], label: str, doc_year: int | None) -> bool:
    """True when a row's only numbers are years printed bare: a row of column heads ("Scope 1 | 2021 2022
    2023") or a date at the end of a sentence ("... in | 2024"), never a figure. A lone bare year counts
    as a date when it is near the report year, a round target year (2030, 2050), or follows a sentence."""
    nums = [c for c in values if not is_null_token(c.text)]
    if not nums or not all(_BARE_YEAR.fullmatch(c.text) for c in nums):
        return False
    years = [int(re.sub(r"\D", "", c.text)) for c in nums]
    if len(years) >= 2:
        return all(abs(b - a) == 1 for a, b in zip(years, years[1:]))
    y = years[0]
    return (doc_year is not None and abs(y - doc_year) <= 6) or (y >= 2025 and y % 5 == 0) or len(label) > 40


# Upper bounds for a reported intensity per INR crore of revenue. The most intensive Indian companies are
# near 1,500 tCO2e, 4,000 MWh, 50,000 m3 and 5,000 t per crore; anything far above is a misread scale.
INTENSITY_MAX = {"ghg": 20_000.0, "energy": 200_000.0, "water": 5_000_000.0, "waste": 100_000.0}


_HALF_LABEL = re.compile(r"scope\s*1\s*(?:\band|&|\+)\s*$", re.I)


def _rejoin(labels: list[Cell], units: list[Cell], values: list[Cell]) -> tuple[list[Cell], list[Cell], list[Cell]]:
    """"Scope 1 and | 2 1,688 1,697": the 2 (or 2 with a footnote digit) belongs to the label. Joined again, the row
    is the Scope 1 + 2 total it was printed as, not Scope 1."""
    if len(values) >= 2 and labels and re.fullmatch(r"2\d?", values[0].text.strip()) and _HALF_LABEL.search(" ".join(c.text for c in labels)):
        return [*labels, replace(values[0], text="2")], units, values[1:]
    return labels, units, values


_ENERGY_UNIT = re.compile(r"\b(?:[kMGT]Wh|[GTP]J|MMBtu)\b|kilowatt|megawatt|gigajoule", re.I)
_GHG_UNIT = re.compile(r"co2|\bghg\b|carbon\s+dioxide", re.I)


def _other_measure(text: str, family: str) -> bool:
    """The row's own label and unit cell name a unit of another kind and none of this metric's kind."""
    if family == "ghg":
        return bool(_ENERGY_UNIT.search(text)) and match_unit(_ENERGY_UNIT.sub(" ", text), "ghg") is None
    if family == "energy":
        return bool(_GHG_UNIT.search(text)) and match_unit(text, "energy") is None
    return False


def _intensity_plausible(family: str, per_crore: float) -> bool:
    return 0 < per_crore <= INTENSITY_MAX.get(family, float("inf"))


def _first_number(cells: list[Cell], locale: str) -> float | None:
    return next((v for c in cells if (v := parse_number(c.text, locale)) is not None), None)


def _section_scale(rows, parts, has_values, i: int, header_idx: int | None, family: str, locale: str):
    """(scale, name, caption) when row i is the total of the rows under a caption that states a scale.

    Coal India's BRSR heads its water table "Water withdrawal by source (in Lakh kiloliters)" but labels the
    total row "(in kilolitres)": the parts (152.87 + 5,716.99 + 22.34) add up to the total (5,892.20), so the
    total is in lakh too. The scale is applied only when that sum holds to 0.5%."""
    total = _first_number(parts[i][2], locale)
    if not total:
        return None
    start = header_idx if header_idx is not None else max(0, i - 12)
    for k in range(i - 1, start - 1, -1):
        if has_values[k]:
            continue
        caption = rows[k].text
        name_scale = scale_label(caption)
        if not name_scale[1] or not match_unit(caption, family):
            continue
        part_values = [v for m in range(k + 1, i) if has_values[m] and (v := _first_number(parts[m][2], locale)) is not None]
        if len(part_values) >= 2 and abs(sum(part_values) - total) <= 0.005 * abs(total):
            return name_scale[0], name_scale[1], caption
        return None
    return None


_BARE_TOTAL = re.compile(r"^\W*(?:sub\W?|grand\s+)?totals?\W*$", re.I)
_BLOCK_NAME = re.compile(r"^[^\w(]*scope\s*[1-3]\b(?![^a-z]*(?:and|&|\+))[^0-9]{0,60}$", re.I)


def _their_sums(assigned: list[tuple[Cell, HeaderCol | None]], locale: str) -> list[tuple[Cell, HeaderCol | None]]:
    """Of three or more figures under one year, the one that is the sum of the others is the company's: "Parent 56,265 |
    Subsidiaries 1,551 | Group 57,816"."""
    out = []
    for year in {h.year for _, h in assigned if h is not None}:
        mine = [(c, h, v) for c, h in assigned if h is not None and h.year == year and (v := parse_number(c.text, locale)) is not None]
        if len(mine) >= 3:
            top = max(mine, key=lambda x: x[2])
            if top[2] > 0 and abs(2 * top[2] - sum(v for *_, v in mine)) <= 0.005 * top[2]:
                out += [c for c, h, _ in mine if c is not top[0]]
    return [(c, None if any(c is x for x in out) else h) for c, h in assigned]


def extract_page(page: Page, *, locale: str = "us", doc_year: int | None = None, prev: Tail | None = None) -> list[Candidate]:
    """Readings from one page. `prev` is the header of a table left open on the page before (see table_tail)."""
    rows = _split_side_by_side(page.rows)
    if prev is not None and prev.page != page.number - 1:
        prev = None
    # Rows above this page's first own header may belong to the table carried over from the previous page.
    first_header = next((k for k, r in enumerate(rows) if len(_header_columns(r, doc_year)) >= 2), len(rows)) if prev else 0
    parts = [_row_parts(r) for r in rows]
    parts = [_rejoin(*p) for p in parts]
    has_values = [bool(v) and any(parse_number(c.text, locale) is not None or is_null_token(c.text) for c in v) for _, _, v in parts]
    out: list[Candidate] = []

    for i, row in enumerate(rows):
        labels, units, values = parts[i]
        if not has_values[i]:
            continue
        own = " ".join(c.text for c in labels).strip()
        if _year_row(values, own, doc_year):
            continue

        # Label resolution: own text, else wrapped lines above (back to the previous value row), else below.
        # Only look at text in the label column (left of the numbers, right of any narrative column).
        col_left = labels[0].x0 - 30 if labels else 0.0
        col_right = values[0].x0 if values else row.cells[-1].x1

        def col_text(r: Row) -> str:
            return " ".join(c.text for c in r.cells if col_left <= c.xc < col_right)

        above: list[str] = []
        j = i - 1
        while j >= 0 and rows[j].y == row.y:
            j -= 1  # the other half of a side-by-side row
        while j >= 0 and not has_values[j] and len(above) < 3 and rows[i].y - rows[j].y < 40:
            t = col_text(rows[j])
            if t:
                above.insert(0, t)
            j -= 1
        nxt = next((k for k in range(i + 1, min(len(rows), i + 4)) if rows[k].y > row.y), None)
        below = col_text(rows[nxt]) if nxt is not None and not has_values[nxt] and rows[nxt].y - rows[i].y < 13 else ""

        # "Scope 1 | Gas 1,881 | Coal 1,275 | Total 4,381 | Scope 2 | ...": a bare "Total" closes the block above it. The next
        # line is the next block's name, not the rest of this label.
        if _BARE_TOTAL.match(own):
            title = next((rows[k].text for k in range(i - 1, max(-1, i - 14), -1) if not has_values[k] and _BLOCK_NAME.match(rows[k].text)), None)
            closed = any(has_values[k] and _BARE_TOTAL.match(" ".join(c.text for c in parts[k][0])) for k in range(max(0, i - 14), i)
                         if title is None or k > max(x for x in range(max(0, i - 14), i) if rows[x].text == title))
            if title and not closed:
                own, below = f"{title.strip()} {own}", ""
            elif _BLOCK_NAME.match(below):
                below = ""
        elif own and below and _BLOCK_NAME.match(below) and block_of_another_scope([r.text for r in rows], i, own, scopes_in(below)):
            below = ""                    # "Scope 2 | Electricity 5,037 | Scope 3 | Air travel 2,253": the next block's title

        # A short continuation line right below belongs to this label ("Total energy consumed from" /
        # "renewable sources (A+B+C)"), so match on the joined text first.
        own_full = f"{own} {below}".strip() if own and below and _continuation(below, own) else own
        ratio_text = " ".join(x for x in [*above, own, below] if x).strip() if (not own or _continuation(own, " ".join(above))) else f"{own} {below}".strip()
        early = match_intensity(own_full) if own_full else None
        early = early or match_intensity(ratio_text)
        metric = None if early else (match_metric(own_full, page.text) if own else None)
        label_text = own_full
        if metric is None and not early and (not own or _continuation(own, " ".join(above))):
            label_text = " ".join(above + [own]).strip()
            metric = match_metric(label_text, page.text)
        if metric is None and not early and below and (not own or _continuation(below)):
            label_text = " ".join(([own] if own else above[-1:]) + [below]).strip()
            metric = match_metric(label_text, page.text)
        intensity = False
        if metric is None:
            # A ratio the report prints itself ("... per rupee of turnover") is kept as a reported intensity.
            label_text = own_full if early and match_intensity(own_full or "") else ratio_text
            metric = early or match_intensity(label_text)
            if metric is None:
                continue
            intensity = True
        mdef = METRICS[metric]
        # Ratios hide in unit cells and wrapped continuations ("… (MnT)/ | Revenue from operations"),
        # so also read the label lines below this row, up to the start of the next label.
        trailing: list[str] = []
        for k in range(i + 2 if own_full != own else i + 1, min(len(rows), i + 5)):
            if has_values[k] or rows[k].y - row.y > 26:
                break
            t = col_text(rows[k])
            if re.match(r"\s*(?:total\b|scope\b|\d+\.|\([ivx]+\))", t, re.I) or match_metric(t, page.text):
                break
            trailing.append(t)
        context = " ".join([" ".join(c.text for c in units), below, *trailing])
        if not intensity and mdef.family != "pct" and (_RATIO.search(context) or _RATIO.search(own)):
            if not re.search(r"break-?up", own + label_text, re.I):
                continue

        # Header row above with period columns (search up to 30 rows / ~half a page).
        header: list[HeaderCol] = []
        header_idx = None
        bcols: list[tuple[float, str]] = []
        for k in range(i - 1, max(-1, i - 31), -1):
            if row.y - rows[k].y > 380:
                break
            cols, top = _header_at(rows, k, doc_year)
            # Side-by-side tables share rows: only use period headers that sit above these values.
            lo, hi = values[0].x0 - 70, values[-1].x1 + 70
            cols = [c for c in cols if lo <= c.xc <= hi]
            if cols and len(cols) >= min(2, len(values)):
                header, header_idx = cols, top
                under = [kk for kk in (k + 1, k + 2) if kk < i and not has_values[kk]]          # "FY 23 | FY 24" over "Standalone | Subsidiaries | Consolidated | ..."
                for kk in [*under, *range(k, max(-1, top - 4), -1)]:
                    if (b := _boundary_cols(rows[kk])):
                        bcols = b
                        break
                break
            if not cols and not has_values[k] and _names_years(rows[k], lo, hi):
                break
        # Same-row headers are rare but appear in charts ("2023 1,234"): ignore them.
        carried = False
        if not header and prev is not None and i < first_header:
            lo, hi = values[0].x0 - 70, values[-1].x1 + 70
            cols = [c for c in prev.cols if lo <= c.xc <= hi]
            xs = sorted(c.xc for c in cols)
            tol = max(25.0, min((b - a for a, b in zip(xs, xs[1:])), default=80.0) * 0.6)
            nums = [c for c in values if not is_null_token(c.text) and not c.text.strip().endswith("%")]
            # Every number must sit under one of the carried columns, or this is some other block of figures.
            if cols and nums and all(min(abs(h.xc - c.xc) for h in cols) <= tol for c in nums):
                header, bcols, carried = cols, prev.bcols, True

        # Unit: own row, label, then captions between the header and this row.
        unit: UnitMatch | None = None
        unit_src = None
        family = mdef.of if intensity else mdef.family
        if intensity:
            unit, denominator_from = ratio_unit(" ".join(c.text for c in units), " ".join([label_text, *trailing, below]), family, with_source=True)
            if unit is None:
                continue  # numerator or rupee denominator not stated: never guess a ratio
            unit_src = None
            first = next((parse_number(c.text, locale) for c in values if parse_number(c.text, locale) is not None), None)
            # BRSR labels every intensity row "per rupee of turnover", whatever the company divided by. A real
            # per-rupee figure is tiny (Scope 1 + 2 of the most intensive company is about 0.00003 t per rupee),
            # so a value of 0.01 or more under that wording is per lakh or per crore, and which is not stated.
            if denominator_from == "label" and unit.label.endswith("per rupee") and first is not None and first >= 0.01:
                continue
        if not intensity and _other_measure(f"{' '.join(c.text for c in units)} {label_text}", family):
            continue  # "Scope 2 from energy used | million kWh": the row is the electricity, not the emissions
        printed = [c for c in values if parse_number(c.text, locale) is not None]
        if not intensity and printed and reads_as_sentence(label_text, printed[0].text, count=len(printed), unit_cell=bool(units)):
            continue  # running text beside a number: the prose reader decides what it says
        for text in ([] if intensity else [" ".join(c.text for c in units), label_text, below]):
            if text and (u := match_row_unit(text, family)):
                unit, unit_src = u, text
                break
        if unit is None:
            # A caption above the table ("Energy consumption (GJ)"). Only text over this table counts: on a page laid
            # out in columns, a sentence in the next column that mentions "MWh" says nothing about this table's unit.
            lo = (labels[0].x0 if labels else values[0].x0) - 12
            hi = values[-1].x1 + 25
            start = header_idx - 3 if header_idx is not None else i - 8
            for k in range(i - 1, max(-1, start), -1):
                caption = " ".join(c.text for c in rows[k].cells if c.x1 >= lo and c.x0 <= hi)
                if caption and (u := match_unit(caption, family)):
                    unit, unit_src = u, caption
                    break
        if unit is None and carried and not intensity and (u := match_unit(prev.caption, family)):
            unit, unit_src = u, prev.caption
        if not intensity and printed and not_a_figure(label_text, printed[0].text, len(printed), unit is not None, metric):
            continue
        notes: list[str] = []
        conf = 0.82
        if carried:
            notes.append(f"Column headings are on page {prev.page}; this table continues from there.")
            conf -= 0.1
        if unit is None:
            if family == "pct":
                unit = UnitMatch(1.0, "%", "%")
            elif family in ("energy", "water"):
                continue  # GJ vs MWh vs kWh (or kL vs ML) differ by 1000x: never guess
            else:
                unit = UnitMatch(1.0, mdef.unit, f"assumed {mdef.unit}")
                notes.append(f"Unit not stated near the row; assumed {mdef.unit}.")
                conf -= 0.25
        # "in lakh kilolitres", "'000 GJ": a scale word next to the unit multiplies every value in the row.
        scale, scale_name = scale_label(unit_src) if unit_src and unit.label not in SCALED_LABELS else (1.0, None)
        if not scale_name and not intensity and unit.label not in SCALED_LABELS:
            section = _section_scale(rows, parts, has_values, i, header_idx, family, locale)
            if section:
                scale, scale_name, caption = section
                notes.append(f"The row says {unit.label}, but its parts are listed under \"{caption[:60]}\" and add up to it, "
                             f"so the {scale_name} scale applies.")
                conf -= 0.05
        if scale_name and not any("add up to it" in n for n in notes):
            notes.append(f"Values are stated in {scale_name} {unit.label}; multiplied by {scale:,.0f}.")
        if intensity and not _intensity_plausible(family, (first or 0) * unit.factor):
            continue

        numeric_vals = [c for c in values if not c.text.strip().endswith("%") or family == "pct"]
        if not numeric_vals:
            continue
        assigned: list[tuple[Cell, HeaderCol | None]] = []
        if header:
            xs = sorted(h.xc for h in header)
            spacing = min((b - a for a, b in zip(xs, xs[1:])), default=80.0)
            tol = max(25.0, spacing * 0.6)
            for c in numeric_vals:
                best = min(header, key=lambda h: abs(h.xc - c.xc))
                assigned.append((c, best if abs(best.xc - c.xc) <= tol else None))
        elif doc_year and len([c for c in numeric_vals if not is_null_token(c.text)]) == 1:
            c = next(c for c in numeric_vals if not is_null_token(c.text))
            assigned.append((c, HeaderCol(c.xc, doc_year, f"FY{doc_year} (inferred)", False)))
            notes.append("No column header found; period inferred from the report year.")
            conf -= 0.2
        else:
            continue

        if any(n.startswith("Unit not stated") for n in notes) and any(n.startswith("No column header") for n in notes):
            continue  # neither unit nor period on the page: too weak to keep (chart labels, page furniture)
        assigned = _their_sums(assigned, locale)
        quote = " | ".join(x for x in [label_text, " ".join(c.text for c in units), " ".join(c.text for c in values)] if x)[:300]
        seen_years: set[tuple[int, str]] = set()
        for c, h in assigned:
            if h is None or h.part:
                continue
            boundary = None
            if bcols:
                # Group headers ("Standalone", "Consolidated") are centred over their columns.
                boundary = min(bcols, key=lambda b: abs(b[0] - c.xc))[1]
                if boundary.startswith("subsidiar"):
                    continue              # the subsidiaries without their parent
            if (h.year, boundary or "") in seen_years:
                continue  # two numbers under one header (e.g. a % change column)
            seen_years.add((h.year, boundary or ""))
            raw = c.text.strip()
            num = parse_number(raw, locale)
            value = None if num is None else num * unit.factor * scale
            c_notes = []
            c_conf = conf + (0.05 if h.explicit else -0.05)
            if value is not None and unit.label == "Mt (megatonnes)" and not plausible_for(metric, value) and plausible_for(metric, num * scale):
                # "MtCO2e" in Indian filings often means metric tonnes. Read as megatonnes the figure would exceed any
                # company's emissions, so it is read as tonnes, said so, and left to review.
                value = num * scale
                c_notes.append("'Mt' read as metric tonnes: as megatonnes this would exceed any company's emissions.")
                c_conf -= 0.15
            if value is not None and (value < 0 or not plausible(value, unit.canonical) or not plausible_for(metric, value)):
                continue
            if not intensity and (not credible_total(metric, value) or (value == 0 and metric in TOTAL_MIN)):
                continue  # "Joule" printed for gigajoule, a footnote number, a dropped scale: not a company's total
            out.append(
                Candidate(
                    metric=metric,
                    fiscal_year=h.year,
                    period_label=h.label,
                    value=None if value is None else round(value, 4),
                    unit=unit.canonical,
                    raw_value=raw,
                    raw_unit=None if unit.label.startswith("assumed") else unit.label,
                    page=page.number,
                    quote=quote,
                    boundary=boundary,
                    unit_ambiguous=unit.ambiguous,
                    confidence=round(max(0.2, min(0.95, c_conf)), 2),
                    notes=list(notes) + c_notes,
                )
            )
    return out
