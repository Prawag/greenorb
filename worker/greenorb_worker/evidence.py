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
import unicodedata
from dataclasses import dataclass, field, replace
from functools import lru_cache

from .denominators import read_turnover
from .columns import REACH, Place, by_change, join_percent, latest_by_changes, place, runs, years_in
from .labels import _COMMON_WORDS, contradiction, left_over, words_of
from .metrics import METRICS, ONE_PLACE, is_part, match_metric
from .numbers import parse_number
from .share import KEYS as SHARES, is_final, row_verdict, sentence_verdict, under_plans
from .units import credible_total, match_row_unit, match_unit, plausible_for, scale_label, SCALED_LABELS, UnitMatch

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
    counted: bool = False                   # that year was counted: the heading has exactly as many columns as the row has figures
    firm: bool = False                      # the stored year was counted under its heading, or is printed right beside the figure; not only somewhere above it
    seen: str = ""                          # where the year was found: exact, agrees, row, beside, told, line, block, page ... (for listing the figures that rest on little)
    metric: str | None = None               # the measure its words name, when the metric has two (renewable energy, renewable electricity)
    parts: tuple[str, ...] = ()             # what the rows right under it print as "of which", in the figure's own column
    newest: int | None = None               # the latest year in the heading its column was counted under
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


_UNSEEN = re.compile(r"[\u200b-\u200f\u2060\ufeff\u00ad]")
_TWICE = re.compile(r"\b(FY\s?'?\d{2,4}|(?:19|20)\d\d)\1\b", re.I)                     # "FY20FY20": bold print that is laid down twice
_ASSURED = re.compile(r"(?<=\d)\s?[Δ∆◊]+(?!\s*\d)")                                       # "18,883Δ/83%": assured


_CIRCLED = re.compile(r"(?<=[\d%])\s?[\u24b6-\u24e9\u2713\u2714]+")                                # "31.2%Ⓐ 20.0%Ⓐ": assured
_CUT_NUMBER = re.compile(r"(?<![\d.,])(\d{1,3}(?:,\d{3})*)(?:,[ \u00a0]|[ \u00a0],)(\d{3})(?!\d|[.,]\d)")
_WITH_COMMA = re.compile(r"(?<![\d.,])\d{1,3},\d{3}(?!\d)")


_OPEN_YEAR = re.compile(r"(?<![\d.,/-])((?:19|20)\d\d|(?<=FY)\d\d|(?<=FY )\d\d|(?<=FY')\d\d)\s?[-–—](?=\s|$)")
_TAIL = re.compile(r"(?<![\w.,/-])(\d{4}|\d\d)(?=\)|\s|$)")


def join_wrapped_years(text: str) -> str:
    """"FY 2024- FY 2023-" over "25 24" is FY 2024-25 and FY 2023-24. Read as it stands, 2024-25 was taken for 2024: found by
    the exam on 26 December 2026 (golden.published), after the reader had it right and the check moved it back a year."""
    if not _OPEN_YEAR.search(text):
        return text
    lines = text.split("\n")
    for i in range(len(lines) - 1):
        opened = list(_OPEN_YEAR.finditer(lines[i]))
        if not opened:
            continue
        for j in range(i + 1, min(len(lines), i + 3)):
            if re.search(r"\d", lines[j]):
                break
        tails = list(_TAIL.finditer(lines[j]))
        if len(tails) != len(opened) or len(re.findall(r"\d+", lines[j])) != len(tails) or any((int(o.group(1)) + 1) % 100 != int(t.group(1)) % 100 for o, t in zip(opened, tails)):
            continue                          # "2019-" is also how an open range or a dash in a sentence looks
        for o, t in reversed(list(zip(opened, tails))):
            lines[i] = f"{lines[i][:o.start()]}{o.group(1)}-{t.group(1)}{lines[i][o.end():]}"
        lines[j] = _TAIL.sub("", lines[j])
    return "\n".join(lines)


def clean(text: str) -> str:
    """A page's text, or a stored quote, without what is printed but says nothing: marks nobody sees, a mark for
    assurance against a figure, headings printed twice, a space inside a number ("229,252 | 217, 975")."""
    text = join_wrapped_years(_CIRCLED.sub("", _ASSURED.sub("* ", _TWICE.sub(r"\1", _UNSEEN.sub("", text)))))
    if _CUT_NUMBER.search(text):           # only in a row that prints others like it: "sites 12, 150 and 200" is a list
        text = "\n".join(_CUT_NUMBER.sub(r"\1,\2", x) if _CUT_NUMBER.search(x) and _WITH_COMMA.search(x) else x for x in text.split("\n"))
    return text


def _tokens(line: str) -> list[str]:
    return [_MARKS.sub("", t) for t in line.split()]


def find_row(lines: list[str], quote: str, raw: str) -> int | None:
    """The line of the page text the figure was read from: the one with the most of the row's numbers and words."""
    raw = _MARKS.sub("", raw.strip())
    parts = quote.split(" | ")
    numbers = {_MARKS.sub("", t) for t in parts[-1].split() if re.search(r"\d", t)}
    words = {w for w in words_of(" ".join(parts[:-1]) if len(parts) > 1 else quote) if len(w) > 2}
    run = [_MARKS.sub("", t) for t in parts[-1].split()] if len(parts) > 1 else []
    best, score = None, 0
    for i, line in enumerate(lines):
        if raw not in line:
            continue
        toks = set(_tokens(line))
        s = (3 if raw in toks else 1) + 2 * len(numbers & toks) + len(words & set(words_of(line)))
        if len(run) >= 2 and f" {' '.join(run)} " in f" {' '.join(_MARKS.sub('', t) for t in line.split())} ":
            s += 3                         # "(Scope 2) [C] 8 7 7" and "(Scope 2) [D] 8 8 8": the same words and an 8 in both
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
        if before in ("category", "categories") and re.fullmatch(r"(?:[1-9]|1[0-5])", b):
            out.append("w")                # "Total scope 3 emissions – Category 6 | 30 71 100"
        elif re.fullmatch(r"[1-3](?:[+&/,-][1-3])*", b) and (before in ("scope", "scopes", "and", "&", "+", ",", "/", "category") or (out and out[-1] == "w" and re.search(r"scopes?\W*[1-3]?\W*(?:and|&|\+|,|/)?\W*$", " ".join(tokens[max(0, k - 3): k]), re.I))):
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


def adds_up(cells: list[str]) -> int | None:
    """Where the row's own total stands (first or last), when the row adds up to it: its columns are the parts of a whole
    (segments, regions, sources), not years. "522 458 690 5 1,675". None when it does not add up."""
    spots = [k for k, c in enumerate(cells) if _numbers([c])]
    n = _numbers(cells)
    if len(n) < 3 or max(n) < 100 or len(spots) != len(n):
        return None
    for total, rest, k in ((n[-1], n[:-1], spots[-1]), (n[0], n[1:], spots[0])):
        if abs(total - sum(rest)) <= max(1.0, 0.0005 * total) and sum(1 for r in rest if r > 0.001 * total) >= 2:
            return k
    return None


_SAME_IN_ANOTHER_UNIT = (3.6, 277.7778, 0.2777778, 1000.0, 1e6, 0.293071, 3.412142, 3.78541, 1.10231, 11.63)      # GJ/MWh, TJ/MWh, kt/t, MMBtu, gallons, short tons, toe


def _said(label: str) -> list[str]:
    """The words of a label without the units that stand before the first figure, and without the mark of a note:
    "Direct Scope 1 GHG emissions(c)"."""
    label = re.sub(r"\(\s*[a-z]\s*\)", " ", label)
    return [w for w in words_of(label) if w not in _UNIT_WORDS] or words_of(label)


def _block_title(lines: list[str], j: int) -> int | None:
    """The nearest line above a row that prints no figures: the name of the block of rows it belongs to."""
    for u in range(j - 1, max(-1, j - 14), -1):
        kinds = _kinds(lines[u].split())
        if kinds and "n" not in kinds and kinds.count("u") < 3 + sum(1 for t in lines[u].split() if _bare(t) in _UNIT_WORDS):
            return u
    return None


def is_their_sum(lines: list[str], i: int, label: str, raw: str, known: frozenset[str] = frozenset()) -> bool:
    """Of several rows with the same words, this one is the company's: it is what the others add up to, or its block carries
    the group's name (or none) while the others carry the names of parts."""
    mine = _said(label)
    values = lambda line: [t for t, k in zip(line.split(), _kinds(line.split())) if k == "n" or t in ("-", "–", "—")]  # noqa: E731
    here = values(lines[i])
    want = _MARKS.sub("", raw)
    at = next((k for k, c in enumerate(here) if _MARKS.sub("", c) == want), None)
    n = parse_number(raw, "us")
    if at is None or not n:
        return False
    back, summed, others = len(here) - at, 0.0, []
    for j, line in enumerate(lines):
        tokens = line.split()
        first = next((k for k, x in enumerate(_kinds(tokens)) if x == "n"), None)
        if j == i or first is None or _said(" ".join(t for t in tokens[:first] if t not in ("-", "–", "—"))) != mine:
            continue
        there = values(line)
        others.append(j)
        summed += (_numbers([there[-back]]) or [0.0])[0] if len(there) >= back else 0.0
    if len(others) >= 2 and abs(summed - n) <= 0.01 * n:
        return True

    def plain(j: int) -> bool:
        u = _block_title(lines, j)
        words = [w for w in words_of(lines[u]) if len(w) > 2 and not re.search(r"\d", w)] if u is not None else []
        return bool(_WHOLE_COMPANY.search(lines[u]) if u is not None else True) or all(w in known or w in _ALSO_IN_TITLES or w in _UNIT_WORDS for w in words)
    return bool(others) and plain(i) and not any(plain(j) for j in others)


def repeats(lines: list[str], i: int, label: str, raw: str, metric: str) -> int:
    """How many other rows of the page carry this very label with other numbers of a like size: a table repeated for
    each country, segment or site, in which no row is known to be the company's."""
    mine = _said(label)
    if not mine:
        return 0
    here = row_in_line(lines[i], raw)
    own = _numbers(here[1]) if here else []
    alone = bool(here) and not words_of(here[0])            # its label stands on a line of its own, with the first figure of the row
    n0 = parse_number(raw, "us") or 0.0
    found = 0
    if len(mine) and (text := " ".join(mine[0].split())) and len(text.split()) >= 2:
        # "Total energy 3 TJ | Total energy 150 TJ": two tables side by side, one line.
        each = re.findall(rf"(?<![a-z]){re.escape(text)}\W{{0,3}}(\d[\d.,]*)", " ".join(lines[i].lower().split()))
        found += 1 if len({x.rstrip(".,") for x in each}) >= 2 else 0
    for j, line in enumerate(lines):
        if j == i or mine[0] not in line.lower() or (alone and abs(j - i) <= 2):
            continue
        tokens = line.split()
        kinds = _kinds(tokens)
        first = next((k for k, x in enumerate(kinds) if x == "n"), None)
        if first is None or _said(" ".join(tokens[:first])) != mine:
            continue
        if (of := scopes_in(" ".join(tokens[:first]))) and (ours := scopes_in(label)) and of != ours:
            continue                   # "GHG emissions- scope1", "GHG emissions- scope2": the digit is no footnote
        there = _numbers([t for t, x in zip(tokens, kinds) if x == "n"])
        if not there or set(own) & set(there) or not n0 or not (1 / 300 < (there[0] or 1e-9) / n0 < 300):
            continue
        # (The line of one of them can go on with the table beside it: the columns that both have are compared.)
        if min(len(own), len(there)) >= 2 and own[0] and there[0] and any(all(b and abs(a / b / f - 1) < 0.02 or a and abs(b / a / f - 1) < 0.02 for a, b in zip(own, there) if a and b) for f in _SAME_IN_ANOTHER_UNIT):
            continue                   # the same row in another unit (gigajoules, then megawatt-hours)
        found += 1
    if found == 1 and metric.startswith("ghg_scope2") and re.search(r"location", " ".join(lines), re.I) and re.search(r"market", " ".join(lines), re.I):
        return 0                       # the location- and the market-based block, each with its "Scope 2" row
    return found


_PER_UNIT = re.compile(r"\bper\b|/\s*[a-z$€£₹]|\bintensit|\bnormali[sz]ed|\bratio\b|%", re.I)
_ONE_GAS = re.compile(r"\bmethane\b|\bch4\b|\bnitrous\b|\bn2o\b|\bhfcs?\b|\bpfcs?\b|\bsf6\b|\bnf3\b|\bbiogenic\b|\bcarbon\s+dioxide\b(?!\s*\(?(?:co2\)?\s*)?-?\s*eq)", re.I)
_CO2_ONLY = re.compile(r"\bcarbon\s+dioxide\b|\bco\s?2\b(?!\s*-?\s*(?:e\b|eq))", re.I)
_ALL_GASES = re.compile(r"\bghgs?\b|\bgreenhouse|\bco\s?2\s*-?\s*(?:e\b|eq)|\bequivalent|\beq\b", re.I)


@lru_cache(maxsize=32)
def _named_rows(page_text: str) -> tuple[tuple[int, str, str, tuple[float, ...]], ...]:
    """(line, label, metric, figures) of every row of a page that names a metric."""
    out = []
    for j, line in enumerate(page_text.split("\n")):
        tokens = line.split()
        kinds = _kinds(tokens)
        first = next((k for k, x in enumerate(kinds) if x == "n"), None)
        if first is None:
            continue
        label = " ".join(tokens[:first])
        if (m := match_metric(label)) and (figures := _numbers([t for t, x in zip(tokens, kinds) if x == "n"])):
            out.append((j, label, m, tuple(figures)))
    return tuple(out)


def rows_like(page_text: str, i: int, metric: str, raw: str) -> list[str]:
    """Labels of the page's other rows for the same metric with other numbers: "Busan Bank Indirect emissions (Scope 2)",
    "Kyongnam Bank Indirect emissions (Scope 2)". Three or more are a table with a row for each part of the group. The
    largest of them can be the group's own, and rows of another quantity (an intensity, one gas) are no rivals."""
    rows = [r for r in _named_rows(page_text) if r[2] == metric]
    mine = next((r for r in rows if r[0] == i), None)
    n = parse_number(raw, page_style(page_text) or "us")
    own = set(mine[3]) if mine else {n}
    seen: dict[tuple[float, ...], str] = {}
    for j, label, _, figures in rows:
        if j != i and not own & set(figures) and contradiction(label, metric) is None and not _PER_UNIT.search(label) and not _ONE_GAS.search(label):
            seen.setdefault(figures, label)
    return list(seen.values()) if n is not None and any(max(f) > n for f in seen) else []


_REST = re.compile(r"\b(?:from\s+)?(?:all\s+)?other\s+sources\b|\bremaining\s+(?:sources|emissions)\b", re.I)
_SOURCE = re.compile(r"\bgrid\b|\belectricity\b|\bpower\b|\bdiesel\b|\bfuels?\b|\bpetrol\b|\bgasoline\b|\b(?<!greenhouse )gas\b|\bsteam\b|\bheat\w*|\bcooling\b|\bcoal\b|\brefrigerants?\b|\blpg\b|\bfugitive\b|\bcombustion\b", re.I)


def adds_to_a_total(lines: list[str], i: int, label: str, raw: str) -> bool:
    """A row named after one source, followed by others that add up with it to a larger total: "Scope 2 | Grid electricity
    58,447 | Electricity bought from the exchange 39,499 | Total 97,947"."""
    values = lambda line: _numbers([t for t, k in zip(line.split(), _kinds(line.split())) if k == "n"])  # noqa: E731
    n = parse_number(raw, "us")
    here = values(lines[i])
    if not n or n not in here or not _SOURCE.search(re.sub(r"\([^()]*\)", " ", label)):
        return False
    if scopes_in(label) and len({w.lower() for w in _SOURCE.findall(label)}) >= 3:
        return False                                     # "purchased electricity, steam, heating, and cooling" is what Scope 2 means
    if (mine := scopes_in(label)) and not _METHOD.search(label):
        for j in (i - 1, i + 1):                         # "Scope 2 - electricity 70 | Scope 2 - district heating 1,200": one source each
            words = re.split(r"(?<!scope )(?<!scope)\d", lines[j], maxsplit=1, flags=re.I)[0] if 0 <= j < len(lines) else ""
            if scopes_in(words) == mine and _SOURCE.search(words) and not _METHOD.search(words) and not re.search(r"\btotal\b", f"{words} {label}", re.I) and len(values(lines[j])) == len(here):
                return True
    back = len(here) - here.index(n)                     # columns counted from the right: an early year can be blank
    summed, rows = n, 0
    for line in lines[i + 1: i + 9]:
        words = re.split(r"\d", line, maxsplit=1)[0]
        if scopes_in(re.split(r"(?<!scope )(?<!scope)\d", line, maxsplit=1, flags=re.I)[0]) - scopes_in(label):
            return False                                 # the next row is another scope: the total is that of them all (ASML)
        there = values(line)
        if len(there) < back:
            continue
        if re.match(r"\W*(?:sub[\s-]*)?total\b", words, re.I):
            return rows > 0 and there[-back] > 1.001 * n and abs(there[-back] - summed) <= 0.01 * summed
        summed += there[-back]
        rows += 1
    return False


def whole_row_beside(page_text: str, i: int, metric: str, label: str, raw: str) -> float | None:
    """The figure of a row that names the metric alone, where this row names one source of it: "Scope 1 GHG emissions from
    combustion of natural gas | 7,534" below "Scope 1 GHG emissions | 9,598"."""
    said = re.sub(r"\([^()]*\)", " ", label)
    if not re.search(r"\bfrom\b|\bdue\s+to\b|[-–:]\s*\w", said) or not _SOURCE.search(said):
        return None
    rows = [r for r in _named_rows(page_text) if r[2] == metric]
    mine = next((r[3] for r in rows if r[0] == i), None)
    if not mine:
        return None
    for j, other, _, figures in rows:
        if j != i and abs(j - i) <= 12 and len(figures) == len(mine) and not _SOURCE.search(re.sub(r"\([^()]*\)", " ", other)) and not _PER_UNIT.search(other) and not _ONE_GAS.search(other) \
                and contradiction(other, metric) is None and all(1.001 * a < b <= 20 * a for a, b in zip(mine, figures)):
            return figures[mine.index(n)] if (n := parse_number(raw, page_style(page_text) or "us")) in mine else figures[0]
    return None


_SAYS_TOTAL = re.compile(r"\b(?:total|overall|grand)\b", re.I)


def total_beside(page_text: str, i: int, metric: str, label: str, raw: str) -> float | None:
    """The larger figure of a row that calls itself the total of this very metric, where this row does not: Apple's
    "Scope 3 265,800 108,400 287,000" (its offices) above "Total gross scope 3 emissions (corporate and product)
    20,550,000 23,128,400 22,547,000"."""
    if _SAYS_TOTAL.search(label):
        return None
    rows = [r for r in _named_rows(page_text) if r[2] == metric]
    mine = next((r[3] for r in rows if r[0] == i), None)
    if not mine or len(mine) < 2:
        return None
    for j, other, _, figures in rows:
        if j == i or len(figures) != len(mine) or not _SAYS_TOTAL.search(other) or _PER_UNIT.search(other) or _ONE_GAS.search(other) or contradiction(other, metric) is not None:
            continue
        if len(other.split()) > 10 or re.search(r"(?:[+&]|\band)\W*$", other, re.I) or (metric in _OF_METRIC and scopes_in(other) != _OF_METRIC[metric]):
            continue                       # a sentence; "Total Scope 1 +" that goes on below with "Scope 2"
        if {m.lower() for m in _METHOD.findall(other)} != {m.lower() for m in _METHOD.findall(label)} and _METHOD.search(f"{other} {label}"):
            continue                       # location-based and market-based: two ways to count
        if not all(a and b > 1.02 * a for a, b in zip(mine, figures)):
            continue
        ratio = figures[0] / mine[0]
        if all(abs(b / a / ratio - 1) < 0.01 for a, b in zip(mine, figures)) and any(abs(ratio / f - 1) < 0.02 or abs(ratio * f - 1) < 0.02 for f in _SAME_IN_ANOTHER_UNIT):
            continue                       # the same row in another unit
        return figures[mine.index(n)] if (n := parse_number(raw, page_style(page_text) or "us")) in mine else figures[0]
    return None


_AMOUNT_STARTS = re.compile(r"(?<![\w.,])(?:\d{1,3}(?:[.,' ]\d{3})+|\d{3,}|\d+[.,]\d+|\d{1,2}(?=\s+\d))(?![\d.,]*\s?%)")
# "Emissions | from combustibles (Scope 1) 101,094 | from fuels (Scope 1) 6,065"
_FROM_SOURCE = re.compile(r"^\W*(?:arising\s+|resulting\s+)?from\s+(?!(?:our\s+|own\s+|all\s+|total\s+|company\W?s?\s+)*(?:own|operations?|activities|sources|company|group)\b)", re.I)


def longer_label(page_text: str, i: int, metric: str, label: str, raw: str) -> tuple[str, float] | None:
    """"Total Scope 3: Other relevant indirect emissions 23,043 16,314" beside "Total scope 3 183,509 179,180": the row whose
    label is another row's label and more is a part of it, when every figure is smaller."""
    if _PER_UNIT.search(label):
        return None
    words = lambda text: re.findall(r"[a-z0-9]+", text.lower())  # noqa: E731
    bare = lambda text: " ".join(re.sub(r"\([^()]*\bCO\s?2[^()]*\)", " ", _METHOD.sub(" ", text), flags=re.I).split())  # noqa: E731
    method = lambda text: {m.lower() for m in _METHOD.findall(text)}  # noqa: E731
    how, label = method(label), bare(label)
    mine_words = words(label)
    rows = [r for r in _named_rows(page_text) if r[2] == metric]
    mine = next((r[3] for r in rows if r[0] == i), None)
    if not mine or len(mine) < 2:
        return None
    for j, other, _, figures in rows:
        short = words(bare(other))
        if j == i or len(figures) != len(mine) or not 2 <= len(short) < len(mine_words) or mine_words[:len(short)] != short or method(other) != how:
            continue
        rest = re.match(r"\W*" + r"\W+".join(map(re.escape, short)), label, re.I)
        if rest and re.match(r"\s*(?:[:–—-]\s*|(?:from|of|in|by|for)\s+)[a-z]|\s*(?:purchased\s+)?(?:electricity|heat|steam|cooling)\b", label[rest.end():], re.I) and all(1.02 * a < b <= 50 * a for a, b in zip(mine, figures)):
            return " ".join(other.split()), figures[mine.index(n)] if (n := parse_number(raw, page_style(page_text) or "us")) in mine else figures[0]
    return None


_ELECTRIC = re.compile(r"\belectric\w*|\bpower\b", re.I)
_HEAT = re.compile(r"\bheat\w*|\bsteam\b|\bcool\w*|\bchilled\b", re.I)


def electricity_beside_heat(page_text: str, i: int, metric: str, label: str) -> str | None:
    """The other half of a Scope 2 that the page splits by what was bought: "from electricity (Scope 2) 98,825 107,160" above
    "from district heating (Scope 2) 325 455"; "Purchased Electricity 75,315 16,768" above "Purchased Heat 28,992 13,345"."""
    if not metric.startswith("ghg_scope2") or not _ELECTRIC.search(label) or _HEAT.search(label):
        return None
    lines = page_text.split("\n")
    cells = lambda j: _numbers([t for t, k in zip(lines[j].split(), _kinds(lines[j].split())) if k == "n"])  # noqa: E731
    mine = len(cells(i))
    for j in range(max(0, i - 3), min(len(lines), i + 5)):
        words = _AMOUNT_STARTS.split(lines[j], maxsplit=1)[0]
        hit = _HEAT.search(words)
        if j == i or not hit or _ELECTRIC.search(words) or match_unit(lines[j], "energy") or scopes_in(words) - {2} or len(words.split()) > 10 or not 0 < len(cells(j)) <= mine + 1:
            continue
        if scopes_in(words) or re.search(r"\bpurchased\b|\bfrom\b|\bemissions?\b", words, re.I):
            return " ".join(words.split())
    return None


def only_carbon_dioxide(page_text: str, i: int, metric: str, said: str, raw: str) -> bool:
    """The row is about CO2 alone where the page also prints all greenhouse gases: "Scope 1 carbon dioxide (CO2) | 1,283,269"
    under "Total Scope 1 greenhouse gas (GHG) emissions | 1,302,962"."""
    n = parse_number(raw, page_style(page_text) or "us")
    if not n or not _CO2_ONLY.search(said) or _ALL_GASES.search(said):
        return False
    named = _named_rows(page_text)
    if any(j != i and m == metric and _ALL_GASES.search(label) and not _PER_UNIT.search(label) and any(n < f <= 1.5 * n for f in figures) for j, label, m, figures in named):
        return True
    # "Direct Scope 1 CO2 emissions, million tonnes 41.2 | Indirect Scope 2 GHG emissions, million CO2-eq tonnes 0.7 |
    # Scope 3 GHG emissions, million CO2-eq tonnes 89.5": this table says CO2 when it means CO2.
    lines = page_text.split("\n")
    beside = {m[:10] for j, label, m, _ in named if j != i and abs(j - i) <= 6 and m[:10] != metric[:10] and m.startswith("ghg_") and re.search(r"\bghgs?\b|\bgreenhouse", label, re.I)}
    return len(beside) >= 2 and not _ALL_GASES.search(lines[i])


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
            if u < i and re.search(r"total\s+volume.*\(\s*i\s*\+\s*ii\s*\+", lines[u], re.I):
                break                     # the row before it: withdrawal (i + ii + iii + iv + v), then consumption
            if _STRESS.search(lines[u]):
                if any(re.search(r"disclosures?\s+related\s+to\s+water", x, re.I) for x in lines[max(0, u - 6): u + 1]):
                    break                 # the first table, with a remark: "the Urea plants are located in a water stressed state"
                return "sites in water-stressed areas only"
            if u < i and _QUESTION.match(lines[u]):
                break
    if metric == "energy_total" and _FIRST_THREE.search(label) and not _ALL_ENERGY.search(label) and _ALL_ENERGY.search(page_text):
        return "the renewable part"
    return None


_METHOD = re.compile(r"\b(location|market)[\s-]*based\b", re.I)


def _titled_above(lines: list[str], i: int, named) -> bool:
    """The row is one of several under a title that says it: "Scope 2 (location-based) | UK 86.6 93.8 | Rest of the world
    72.4 67.0 | Total 159.0 160.8 | Scope 2 (market-based) | UK ...". What stands under it begins the next block."""
    u = i - 1
    while u >= 0 and i - u <= 15 and _figures(lines[u]) and not named(u):
        u -= 1
    return 0 <= u < i - 1 and bool(named(u))


def method_below(lines: list[str], i: int) -> str | None:
    """"location" or "market" when the words that say so stand on the line under the row's figures: "Absolute indirect GHG
    emissions 815,627 806,232 | (Scope 2 - Location Based)". The line above it is then the end of the row before."""
    def named(j: int) -> str | None:
        if not 0 <= j < len(lines) or _figures(lines[j]) or len(lines[j].split()) > 9:
            return None
        found = {m.group(1).lower() for m in _METHOD.finditer(lines[j])}
        return found.pop() if len(found) == 1 else None
    if _METHOD.search(lines[i]) or not named(i + 1) or _titled_above(lines, i, named):
        return None
    if re.search(r"\bscope\b", lines[i + 1], re.I) and not re.match(r"\s*\(", lines[i + 1]):
        return None                       # "... Location Based | CO2e Emissions 155,100 | Scope 2 Indirect Purchased Energy Market Based": the next row's label
    top = i
    while named(top - 1) and top >= 2 and _figures(lines[top - 2]):
        top -= 2                          # figures, method, figures, method: which of the two comes first?
    if named(top - 1) or top >= 2 and not _figures(lines[top - 1]) and named(top - 2):
        return None                       # a label of two lines at the top: "Location-based Scope 2 | emissions (production | companies) 3.520"
    return named(i + 1)


def method_word(label: str) -> str | None:
    """"Scope 2 (location) — indirect", "Scope 2 MBM GHG Emissions": the method without the word "based"."""
    location, market = re.search(r"\b[Ll]ocation\b|\bLOCATION\b|\bLBM?\b", label), re.search(r"\b[Mm]arket\b|\bMARKET\b|\bMBM?\b", label)
    return None if bool(location) == bool(market) else "location" if location else "market"


def method_in_the_rest(lines: list[str], i: int, label: str) -> str | None:
    """The method where a label's bracket goes on behind the figures or on the next line: "Scope 2 emissions (metric tons of CO2
    equivalent, 197,717 179,818 | location based) Ultrasound (EU) landfill weight (kg) 938"."""
    if label.count("(") <= label.count(")") or re.search(r"\b(?:location|market)\b", label, re.I):
        return None                        # "(Market and | Location based)" is both
    for text in (lines[i], *lines[i + 1: i + 3]):
        head, closed, _ = text.partition(")") if text is not lines[i] else ("", "", "")
        found = {m.group(1).lower() for m in _METHOD.finditer(head if closed else text)}
        if found:
            return found.pop() if len(found) == 1 else None
    return None


# What stands between a table's title and its rows: the years, or the unit.
_HEADS_ROWS = re.compile(r"\b(?:FY\s*)?(?:19|20)\d\d\b.*\b(?:19|20)\d\d\b|\b(?:metric\s+)?(?:tonnes|tons|t)\s+(?:of\s+)?CO\s?2|\bt?CO\s?2\s?eq?\b|^\W*units?\b", re.I)


# "• Scope 2 market-based emissions include renewable electricity sourced from" is text beside the table, not its title.
_A_SENTENCE = re.compile(r"^\s*[•▪■●·]|\b(?:include[sd]?|are|is|was|were|means|refers?|calculated|sourced|using|we|our)\b", re.I)


def method_above(lines: list[str], i: int) -> str | None:
    """"location" or "market" when the title of the row's block says so: "GHG EMISSIONS (tCO2e) (MARKET-BASED) | Group Scope 2:
    electricity indirect emissions 3,912 101 114". Only rows stand between the two, and the line of the years or of the unit:
    "GHG emissions - Scopes 1 and 2 (location-based) | FY 2019 baseline FY 2020 | Metric tonnes CO2e, absolute emissions | Scope 1
    148,088 144,999 | Scope 2 455,126 441,696" (Becton Dickinson, whose market-based 320,209 looked like a restatement)."""
    if _METHOD.search(lines[i]):
        return None
    for u in range(i - 1, max(-1, i - 21), -1):
        if _figures(lines[u]):
            continue
        found = {m.group(1).lower() for m in _METHOD.finditer(lines[u])}
        if found or not _HEADS_ROWS.search(lines[u]) or len(lines[u].split()) > 12 or scopes_in(lines[u]):
            return found.pop() if len(found) == 1 and len(lines[u].split()) <= 10 and not _A_SENTENCE.search(lines[u]) else None
    return None


def method_begins_the_next(lines: list[str], i: int) -> str | None:
    """The label goes on in the next line, beside the text of another column: "SCOPE 2: 63.1 contractual agreements including |
    Location-based Thousand metric tons application of country or regionally specific" (Estée Lauder)."""
    if i + 1 >= len(lines) or _figures(lines[i + 1]) or _METHOD.search(lines[i]) or scopes_in(lines[i]) != {2}:
        return None
    first = re.match(r"\W*(location|market)[\s-]*based\b", lines[i + 1], re.I)
    return first.group(1).lower() if first and len({m.lower() for m in _METHOD.findall(lines[i + 1])}) == 1 else None


_ONE_SCOPE_WHOLE = re.compile(r"\bscope\s*[123]\s+(?:(?:co2e?|ghg|greenhouse\s+gas|carbon)\s+)?emissions?\b(?!\s*(?:and|&|\+|,)\s*(?:scope\s*)?[123]\b)(?!.*\bscope)", re.I)      # "Total Scope 1 emissions - including | fugitive emissions"
# "Scope 1 & 2 | EN16 | Total Scope 1 GHG emissions (1)": the group of the row, then the row (Airbus).
_THEN_ONE_SCOPE = re.compile(r"\bscopes?\s*1\s*(?:and|&|\+|,|/)\s*(?:scope\s*)?2\b.*\b(?:total|gross)\s+scope\s*(?P<n>[123])\b(?!\s*(?:and|&|\+|,|/)\s*(?:scope\s*)?[123]\b)(?!.*\bscope)", re.I)
_SCOPES_GO_ON = re.compile(r"\bscopes?\b.*(?:\band|&|\+|,)\s*$", re.I)
_SCOPE_1_AND = re.compile(r"\bscopes?\s*1\s*(?:and|&|\+)\s*$", re.I)


def scope_below(lines: list[str], i: int) -> set[int]:
    """The scope that the line under a row's figures names, when the scopes stand under their figures all the way down:
    "Greenhouse Gas 12,008.06 | Emissions (Scope 1) | Greenhouse Gas 57,598.90 | Emissions (Scope 2)"."""
    named = lambda j: scopes_in(lines[j]) if 0 <= j < len(lines) and not _figures(lines[j]) and len(lines[j].split()) <= 12 else set()  # noqa: E731
    if scopes_in(lines[i]) or not named(i + 1) or _titled_above(lines, i, named):
        return set()
    before = lambda j: next((u for u in range(j - 1, max(-1, j - 4), -1) if named(u)), None)  # noqa: E731
    above = before(i)
    while above is not None and above > 0 and _figures(lines[above - 1]) and not scopes_in(lines[above - 1]):
        over = before(above - 1)          # does the first of these rows have its scope above it as well?
        if over is None:
            return named(i + 1)
        above = over
    return set()


# "Scope 2 from 271,207 to 215,996": the first number is the earlier year's. "63 mtCO2e (waste generated in operations)": one category.
_FROM_TO = re.compile(r"^\W*(?:[a-z0-9₂.\-]+\s+){0,6}?to\s+(?:about\s+|around\s+|approximately\s+)?[\d]", re.I)
_CATEGORY = re.compile(r"^\W*(?:[a-z0-9₂.\-]+\s*){0,4}\(\s*(?:from\s+)?(waste\s+generated|business\s+(?:air\s+)?travel|(?:employee\s+)?commut\w+|purchased\s+goods|capital\s+goods|(?:up|down)stream\b|use\s+of\s+sold|"
                       r"end[\s-]of[\s-]life|investments?|leased\s+assets|franchises|fuel[\s-]and[\s-]energy|processing\s+of\s+sold|transportation)[^()]{0,60}\)", re.I)


def told_after(lines: list[str], i: int, raw: str, label: str, metric: str) -> str | None:
    """What the words right after the number say it is, when that is not this year's total."""
    _, found, rest = lines[i].partition(raw)
    if not found:
        return None
    if len(rest.split()) <= 3:
        rest = f"{rest} {lines[i + 1] if i + 1 < len(lines) else ''}"           # the sentence goes on below
    if re.match(r"[^\d]{0,40}\b(?:19|20)\d\d\b(?![\d.,]*\d)", rest):
        return None                       # "from 515,384 t in 2019 to ...": it says which year
    if re.search(r"\bfrom\W*$", label, re.I) and _FROM_TO.match(rest):
        return "the starting point of a change (\"from ... to ...\")"
    if metric == "ghg_scope3" and (m := _CATEGORY.match(rest)):
        return f"one category of Scope 3 ({m.group(1).lower()})"
    if metric == "ghg_scope3" and (m := next((m for x in lines[i + 1: i + 4] if (m := re.fullmatch(r"\s*\(\s*category\s+(\d{1,2})\s*\)\W*", x, re.I))), None)):
        return f"one category of Scope 3 (category {m.group(1)})"          # "Scope 3 Emissions 132 | arising from the end use of sold products | (Category 11)"
    return None


_A_UNIT = r"(?:(?:metric|short|tonnes?|tons?|t|mt|kt|tco\w*|mtco\w*|ktco\w*|co2\w*|e|eq|equivalents?|million|thousand|of|carbon|dioxide|emissions?|ghg|greenhouse|gas(?:es)?)\b\W*){1,8}"
_SCOPE_AFTER = re.compile(rf"^\W*{_A_UNIT}(?P<verb>(?:(?:were|was|are|is|in|from|for|under|as|to|being|correspond\w*|relat\w+|belong\w*|attribut\w+|classified|direct|indirect|our|the)\b\W*){{0,5}})"
                          r"scopes?\s*(?P<n>[123])\b(?!\s*(?:and|&|\+|,|/|-)\s*(?:scopes?\s*)?[123]\b)(?P<rest>[^.;,\d]{0,40})", re.I)


def scope_after(lines: list[str], i: int, raw: str) -> tuple[int, str | None] | None:
    """(scope, "market" or "location") when a sentence names the scope behind the number: "147,758 tCO2e were Scope 1, and
    25,035 tCO2e were Scope 2 market-based (156,753 tCO2e Scope 2 location-based)". In "Scope 1 98 t Scope 2 35 t" the
    word behind 98 t belongs to the next number: without a verb, it counts only inside brackets."""
    before, _, after = lines[i].partition(raw)
    rest = " ".join([after, *lines[i + 1: i + 3]])
    m = _SCOPE_AFTER.match(rest)
    if m is None or not (m.group("verb").strip() or re.match(r"[^()\d]*\)", rest[m.start("rest"):])):
        return None
    if re.search(r"\bscopes?\s*[123]\s*\)?\s*[:=]?\s*$", before, re.I) or re.match(r"[^()\d]*\)\s*[:=]?\s*\d", rest[m.start("rest"):]):
        return None                       # "GHG emissions (Scope 1) 28,383.13 tonnes CO2 equivalents GHG emissions (Scope 2) 240,987.49"
    if m.group("verb").strip().lower().rstrip(" ,") in ("our", "the", "direct", "indirect") or re.match(r"[^.;()]{0,25}\b(?:were|was|are|is|amounted|totall?ed|stood|of)\s+\d", rest[m.end("n"):], re.I):
        return None                       # "... tonnes. Our Scope 2 emissions were 35"
    how = _METHOD.search(m.group("rest"))
    return int(m.group("n")), how.group(1).lower() if how else None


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


def _own_words(line_label: str, label: str) -> str:
    """The words in front of a number without the end of a sentence from the next column: "including Scopes 1, 2, and 3
    (categories 1-4 only). Scope 1 MT CO2e 821,477" is the row "Scope 1"."""
    last = re.split(r"(?<=[a-z0-9)%])\.\s+(?=[A-Z])", line_label)[-1]
    return last if set(words_of(label)) <= set(words_of(last)) and scopes_in(last) else line_label


def label_elsewhere(lines: list[str], i: int, raw: str, label: str, wants: set[int] | None) -> bool:
    """A cell of two or three lines, printed level with its numbers: the label stands behind them ("Indirect Greenhouse
    600,682 572,613 Gas Emissions (Scope 2)"), or its first half on the line above ("Total direct GHG emissions |
    (Scope 1) 0.24 0.22")."""
    said = [w for w in words_of(label) if len(w) >= 3]
    if not wants:                             # a scope is named by its number, which no other row has; "water" is in many
        return False
    behind = re.sub(r"^[\s\d.,%–—*()-]+", "", lines[i].partition(raw)[2])        # after the last number of its run
    if said and not _figures(behind) and scopes_in(behind) == wants and len(set(words_of(behind)) & set(said)) >= 0.75 * len(set(said)):
        return True
    above = lines[i - 1] if i else ""
    own = lines[i].partition(raw)[0]
    return bool(said) and scopes_in(own) == wants and not _figures(above) and set(said) <= set(words_of(above))


# ── how the page prints its numbers ────────────────────────────────────────────────────────────
_US_MARK = re.compile(r"(?<![\d.,])\d{1,3}(?:,\d{3})+\.\d+(?![\d,])|(?<![\d.,])\d{1,3}(?:,\d{3}){2,}(?![\d.,]*\d)|(?<![\d.,])\d{1,2}(?:,\d{2})+,\d{3}(?![\d,])|(?<![\d.,])\d{1,3}\.\d{1,2}[ \t]?%"
                      r"|(?<![\d.,])0\.\d+(?![\d.,]*\d)")           # "0.496": nobody writes a thousand like that, so "1.986" beside it is two
_EU_MARK = re.compile(r"(?<![\d.,])\d{1,3}(?:\.\d{3})+,\d+(?![\d.])|(?<![\d.,])\d{1,3}(?:\.\d{3}){2,}(?![\d.,]*\d)|(?<![\d.,])\d{1,3},\d{1,2}[ \t]?%"
                      r"|(?<![\d.,])0,(?!000)\d+(?![\d.,]*\d)")
_DECIMAL_POINT = re.compile(r"(?<![\d.,])\d{1,4}\.\d{1,2}(?![\d.,]*\d)")
_DECIMAL_COMMA = re.compile(r"(?<![\d.,])\d{1,4},\d{1,2}(?![\d.,]*\d)")
_COMMA_THREE = re.compile(r"(?<![\d.,])\d{1,3},\d{3}(?![\d.,]*\d)")
_POINT_THREE = re.compile(r"(?<![\d.,])\d{1,3}\.\d{3}(?![\d.,]*\d)")


def page_style(text: str) -> str | None:
    """"us" (1,234.5) or "eu" (1.234,5) when the page's numbers say so. "8,983" alone can be read both ways, and read
    the wrong way it hides a lost scale: 8,983 thousand tonnes stored as 8,983 t looks like 8.983 thousand tonnes."""
    us, eu = len(_US_MARK.findall(text)), len(_EU_MARK.findall(text))
    commas, points = len(_COMMA_THREE.findall(text)), len(_POINT_THREE.findall(text))
    if us >= 3 * eu and us:
        return "us"
    if eu >= 3 * us and eu and not (commas >= 3 * max(1, points) and commas > eu):       # one "1,2 %" of footnotes among eighteen "8,327"
        return "eu"
    if commas >= 3 and commas >= 3 * points or points >= 3 and points >= 3 * commas:
        return "us" if commas > points else "eu"
    if us or eu:
        return None
    dot, comma = len(_DECIMAL_POINT.findall(text)), len(_DECIMAL_COMMA.findall(text))
    return "us" if dot >= 5 and dot >= 5 * comma else "eu" if comma >= 5 and comma >= 5 * dot else None


# ── units ──────────────────────────────────────────────────────────────────────────────────────
_RATIO = re.compile(r"\bper\b|/\s*(?:€|\$|£|₹|[a-z])|\bintensity\b", re.I)
_LEFT_OUT = re.compile(r"^\W*(?:excluding|excl\.|without|other\s+than|not\s+including)\s+(?!biogenic)[a-z]", re.I)


def leaves_out(lines: list[str], i: int) -> str | None:
    """The line under the row takes a part away: "Other indirect GHG emissions (Scope 3), 161.4 | excluding Category 15"."""
    below = lines[i + 1] if i + 1 < len(lines) else ""
    return " ".join(below.split()[:6]) if _LEFT_OUT.match(below) and not _figures(below) else None


def _ends_there(lines: list[str], i: int, own: str) -> bool:
    """The label ends on its line: neither "Total Scope 1 +" nor a next line that goes on with "Scope 2"."""
    below = lines[i + 1] if i + 1 < len(lines) else ""
    above = lines[i - 1] if i else ""
    return not re.search(r"(?:\+|&|/|,|\band)\s*$", own, re.I) and not re.match(r"\W*(?:\+|&|/|and\b)?\W*(?:scope\s*)?2\b(?![\d.,])", below, re.I) \
        and not re.search(r"\bscopes?\s*1\s*(?:(?:\+|&|and|,)|$)", above, re.I) and scopes_in(lines[i]) != {1, 2}


_YEARISH = re.compile(r"(?<!\d)(?:19|20)\d\d(?!\d)")


def _figures(line: str) -> int:
    """How many numbers a line prints that are not years, footnotes or part of a unit ("1,000 tonnes")."""
    t = re.sub(r"(?<![\d,.])(?:1[,. ]?000|10[,.]?000|0?00s?)(?=\s*(?:metric|t\b|ton|tco|mt|kt|co2|m3|cubic|kl|mwh|gj|kwh))", " ", line, flags=re.I)
    t = _YEARISH.sub(" ", t)
    return sum(1 for m in _NUM.finditer(t) if len(re.sub(r"\D", "", m.group(0))) >= 3 or re.search(r"\d[.,]\d", m.group(0)))


# "market-based method, we are reporting 783,000 tonnes of | Scope 3 807 814": the unit of an amount in the next column.
_AN_AMOUNT = re.compile(r"(?<![\w.,])(?!(?:1|10|100)[,. ]?000(?![\d,.]))\d{1,3}(?:[.,]\d{3})+(?:\.\d+)?\s*(?:million\s+|thousand\s+)?(?:metric\s+)?(?:tonnes?|tons?|mt|tco2\w*|t|mwh|gwh|kwh|gj|tj|m3|m³|kl)\b(?:\s+of\b)?", re.I)


def _with_scale(text: str, u: UnitMatch) -> UnitMatch:
    if u.label in SCALED_LABELS:
        return u
    scale, name = scale_label(text)
    return UnitMatch(u.factor * scale, u.canonical, f"{name} {u.label}" if name else u.label) if name else u


# Two columns on one line: "... facilities, t CO2 equivalents in thou. 2020 2019 2018 2017 ...".
_BEFORE_YEARS = re.compile(r"((?:[^\s\d]\S*\s+){1,6})(?:(?:FY\s?)?(?:19|20)\d\d[a-z*]?[\s,|]+){2,}", re.I)


_LIST_OF_TWO = re.compile(r"\b(categor\w+|sources?|types?|scopes?|activit\w+)\s*/\s*(categor\w+|sources?|types?|scopes?|activit\w+)\b", re.I)
_TITLE_WITH_UNIT = re.compile(r"\bemissions?\b[^.;]*,\s*((?:in\s+)?(?:(?:million|thousand|mn|mln)\s+)?(?:k|M)?t(?:onnes?|ons?)?\s?(?:of\s+)?CO\s?2\s?(?:eq|e)?)(?=\s|$|[,;)])")
# "Absolute energy is indicated in MWh and CO2 is indicated in metric tons": the note under a table says what it is in.
_SAID_IN = {
    "ghg": re.compile(r"\b(?:CO\s?2\w*|GHG|emissions?)(?:\s+emissions?)?\s+(?:(?:is|are)\s+)?(?:(?:indicated|stated|given|expressed|reported|shown|presented|measured)\s+)?in\s+((?:thousand\s+|million\s+|kilo)?(?:metric\s+)?(?:tonnes?|tons?)|[kM]?t\s?CO\s?2\w*)\b(?!\s*(?:per\b|/))", re.I),
    "energy": re.compile(r"\benergy(?:\s+(?:consumption|use))?\s+(?:(?:is|are)\s+)?(?:(?:indicated|stated|given|expressed|reported|shown|presented|measured)\s+)?in\s+([kMGT]Wh|GJ|TJ)\b(?!\s*(?:per\b|/))"),
}


def said_in_a_note(lines: list[str], family: str) -> tuple[UnitMatch, int] | None:
    """The unit a sentence of the page gives for all its amounts, when there is one such unit. The title of the next table
    ("GHG emissions in t CO2e") is no sentence: it has a verb, or names the units of two things."""
    pattern, found = _SAID_IN.get(family), {}
    for j, line in enumerate(lines) if pattern else ():
        for m in pattern.finditer(line):
            if not re.search(r"\b(?:is|are)\b", m.group(0), re.I) and not all(p.search(line) for p in _SAID_IN.values()):
                continue
            if (u := match_unit(m.group(1), family)):
                found[u.factor] = (_with_scale(m.group(1), u), j)
    return next(iter(found.values())) if len(found) == 1 else None


def unit_of_the_sum(lines: list[str], i: int, metric: str) -> UnitMatch | None:
    """The unit printed in the row that Scope 1 and Scope 2 add up to, year by year: "scope1 530 480 | scope2 500 490 | Total
    greenhouse gas emissions (thousand tonnes) 1,030 970" are thousands all three."""
    if metric != "ghg_scope1" and not metric.startswith("ghg_scope2"):
        return None
    rows = {}
    for j in range(max(0, i - 12), min(len(lines), i + 13)):
        tokens = lines[j].split()
        kinds = _kinds(tokens)
        first = next((k for k, x in enumerate(kinds) if x == "n"), None)
        if first is not None and len(figures := _numbers([t for t, x in zip(tokens, kinds) if x == "n"])) >= 2:
            rows[j] = (" ".join(tokens[:first]), figures)
    if i not in rows:
        return None
    mine, wanted = rows[i][1], {2} if metric == "ghg_scope1" else {1}
    for label, figures in rows.values():
        if scopes_in(re.sub(r"(?i)scope(\d)", r"scope \1", label)) != wanted or len(figures) != len(mine):
            continue
        for total, sums in rows.values():
            if len(sums) == len(mine) and re.search(r"\btotal\b|\+|&|\band\b", total, re.I) and not _RATIO.search(total) and all(b > 0 and abs(a + c - b) <= 0.002 * b + 0.51 * (b > 100) for a, c, b in zip(mine, figures, sums)) \
                    and (u := match_row_unit(total, "ghg")):
                return _with_scale(total, u)
    return None


def stated_unit(line: str, family: str) -> UnitMatch | None:
    """The unit a heading or caption states: in brackets, after "Unit:", or a short line of its own. A unit inside a
    sentence ("we cut 1.2 million tonnes") says nothing about a table."""
    before = _BEFORE_YEARS.search(line)
    if before and (u := match_unit(before.group(1), family)) and not _RATIO.search(before.group(1)):
        return _with_scale(before.group(1), u)      # "in t 2016 2017 2018 2019 2020 in kg": the table on the left is in tonnes
    line = _LIST_OF_TWO.sub(r"\1 \2", line)
    spots = [m.group(1) for m in re.finditer(r"[\(\[（]([^()\[\]（）]{1,70})[\)\]）]", line)]
    spots += [m.group(1) for m in re.finditer(r"\bunits?\s*(?:of\s+measure\w*)?\s*[:：\-–]\s*([^|]{1,40})", line, re.I)]
    if len(line.split()) <= 12:
        spots.append(line)
    if family == "ghg" and (title := _title_with_unit(line)):
        spots.append(title.group(1))                 # "GHG emissions structure, 2019–2021, million tCO2e GRI 305-5"
    for s in spots:
        if _RATIO.search(re.sub(r"\bt\s?/\s?a\b", "t", s)):
            continue
        u = match_unit(s, family)
        if u:
            return _with_scale(s, u)
    return None


_OTHER_AIR = re.compile(r"\b(?:significant|other|non[\s-]?ghg)\s+air\s+emissions?|\bair\s+pollut\w+|\b[ns]ox\b|\bvocs?\b|\bsul(?:ph|f)ur\b|\bnitrogen\s+oxides?|\bparticulate|\bdust\b|\bozone", re.I)


_GRI_CODE = re.compile(r"(?<![\d.,])[1-4]\d\d-\d{1,2}(?![\d.,])")


def _title_with_unit(line: str) -> re.Match | None:
    """A title that ends in its unit, whatever codes of a standard come after it; it prints no amounts itself."""
    m = _TITLE_WITH_UNIT.search(line)
    return m if m and not _figures(_YEARISH.sub(" ", m.group(0))) else None


def _of_other_air(lines: list[str], j: int) -> bool:
    """"305-7 Significant air emissions | (tons)": nitrogen oxides, sulphur and dust, not greenhouse gases."""
    here = f"{lines[j - 1] if j and not _figures(_GRI_CODE.sub(' ', lines[j - 1])) else ''} {lines[j]}"
    return bool(_OTHER_AIR.search(here)) and not re.search(r"\bt?co\s?2|\bghg|\bgreenhouse|\bcarbon|\bscope", here, re.I)


# "(THOUSAND | Scope 2 13 * 59.5 62.4 61.6 | METRIC TONS CO2 EQUIVALENT)": a table's side heading, cut up by its rows.
_OPEN_SCALE = re.compile(r"\(\s*(?:in\s+)?(millions?|mn|thousands?|thou|'?000s?)\b(?![^()]*\))", re.I)
_CUT_SCALE = re.compile(r"\(\s*(?:in\s+)?(millions?|mn|thousands?|thou|'?000s?)\b\.?(\s+metric)?\s*$", re.I)


def _named_scale(word: str) -> tuple[float, str]:
    return (1e6, "million tonnes") if word.lower().startswith("m") else (1e3, "thousand tonnes")


_TIMES = re.compile(r"\b(ten|10|hundred|100)\s*$", re.I)


def _with_open_scale(lines: list[str], u: int, unit: UnitMatch, family: str) -> UnitMatch:
    """Plain tonnes on line u, with the scale in a bracket that opened up to three lines before."""
    if u and unit.factor > 1.0 and re.match(r"\W*(?:thousands?|millions?)\b", lines[u], re.I) and (m := _TIMES.search(lines[u - 1])):
        k = 10 if m.group(1).lower() in ("ten", "10") else 100          # "Emissions (ten | thousand tons)"
        return UnitMatch(unit.factor * k, unit.canonical, f"{'ten' if k == 10 else 'hundred'} {unit.label}")
    if family not in ("ghg", "waste") or unit.factor != 1.0:
        return unit
    m = next((m for v in range(u, max(-1, u - 4), -1) if (m := _OPEN_SCALE.search(lines[v]))), None)
    return unit if m is None else UnitMatch(_named_scale(m.group(1))[0], unit.canonical, _named_scale(m.group(1))[1])


def unit_above(lines: list[str], i: int, family: str, reach: int = 40) -> tuple[str, UnitMatch, int] | None:
    """(kind, unit, line) of the unit stated nearest above line i: by a caption, or by another row of the table."""
    sibling = None
    for u in range(i - 1, max(-1, i - 1 - reach), -1):
        unit = stated_unit(lines[u], family)
        if unit is None or (family == "ghg" and _of_other_air(lines, u)):
            continue
        unit = _with_open_scale(lines, u, unit, family)
        if _figures(lines[u]) < 2 or family == "ghg" and _title_with_unit(lines[u]):
            if sibling is not None and sibling[1].factor != unit.factor:
                return sibling            # a row of the same table, nearer, prints another unit: the caption is not this table's
            return CAPTION, unit, u
        if sibling is None and i - u <= 8 and re.search(r"emission|scope|co2|ghg|energy|water|waste", lines[u], re.I):
            sibling = (SIBLING, unit, u)
    return sibling


def scaled_above(lines: list[str], i: int, family: str, own: UnitMatch) -> str | None:
    """A scale that the table's heading states and the row's own label does not: "Water withdrawal by source (in 000'
    kilolitres) | ... | Total volume of water withdrawal (in kilolitres) 13,079.5". One of the two is a slip. A row
    with a unit of its own ("Energy (MWh) | Total energy use (kWh) 1,871,618,198") says what it means."""
    for u in range(i - 1, max(-1, i - 11), -1):
        if _figures(re.sub(r"(?<!\d)0{3}(?!\d)", " ", lines[u])) or not re.search(r"\bwater\b|\bwaste\b|\benergy\b|\bemissions?\b", lines[u], re.I):
            continue
        said = stated_unit(lines[u], family)
        if said is not None:
            return said.label if said.label.endswith(" " + own.label) else None
    return None


def scale_over_two_lines(lines: list[str], i: int) -> tuple[float, str] | None:
    """A unit printed around the row, its scale above and its name below: "1,000 Metric | Indirect (Scope 2) GHG Emissions
    53 48 50 49 43 | Tonnes CO2e"."""
    if not 0 < i < len(lines) - 1 or _figures(lines[i + 1]) or not re.search(r"\b(?:tonnes?|tons?)\b", lines[i + 1], re.I):
        return None
    m = re.search(r"(?:^|\s|\()(1[,. ]?000|thousands?|millions?|mn)\s+metric\s*$", lines[i - 1], re.I)
    return None if m is None else (1e6, "million tonnes") if m.group(1).lower().startswith("m") else (1e3, "thousand tonnes")


def unit_around(lines: list[str], i: int, family: str) -> UnitMatch | None:
    """"Ten Thousand Tons of carbon dioxide | Scope 1 14,639.19 13,939.26 | equivalent (tCO2e)": the row's unit cell has three
    lines, and the scale stands on the first."""
    if not 0 < i < len(lines) - 1 or _figures(re.sub(r"\bCO\s?2\w*", " ", lines[i + 1])) or not re.match(r"\W*equivalents?\b", lines[i + 1], re.I):
        return None
    above = lines[i - 1].strip()
    if _figures(above) or len(above.split()) > 7 or not re.search(r"\bcarbon(?:\s+dioxide)?$|\bCO\s?2$", above, re.I):
        return None
    u = match_unit(above, family)
    return u if u and u.factor > 1.0 else None


def unit_of_page(lines: list[str], family: str) -> UnitMatch | None:
    """The one unit a page states for this family, wherever it stands. None when it states none, or two that differ. The
    unit of a ratio is not it: "GHG emissions intensity | (tons CO2 | equivalents/million $ sales" next to kilotons that
    the page does not name."""
    found: dict[float, UnitMatch] = {}
    for j, line in enumerate(lines):
        if not (u := stated_unit(line, family)):
            continue
        goes_on = " ".join(lines[j: j + 4]) if line.count("(") > line.count(")") else line
        if _RATIO.search(goes_on) or (j and _RATIO.search(lines[j - 1]) and not _figures(lines[j - 1])):
            continue
        if family == "ghg" and _of_other_air(lines, j):
            continue
        u = _with_open_scale(lines, j, u, family)
        found[u.factor] = u
    return next(iter(found.values())) if len(found) == 1 else None


_SCOPES = re.compile(r"\bscopes?\s*[-:–]?\s*([1-3](?:\s*(?:\+|&|and|,|、|/|[-–])\s*(?:scopes?\s*)?[1-3])*)", re.I)
_OF_METRIC = {"ghg_scope1": {1}, "ghg_scope2": {2}, "ghg_scope2_location": {2}, "ghg_scope2_market": {2}, "ghg_scope3": {3}, "ghg_scope12_total": {1, 2}}


_ROMAN = re.compile(r"\b((?i:scopes?))\s*[-:–]?\s*(I{1,3}(?:\s*(?:\+|&|and|,|/)\s*(?:(?i:scopes?)\s*)?I{1,3})*)\b")


def scopes_in(text: str) -> set[int]:
    found: set[int] = set()
    if "I" in text:                       # "Scope I and Scope II"
        text = _ROMAN.sub(lambda m: f"{m.group(1)} " + re.sub(r"I+", lambda n: str(len(n.group(0))), m.group(2)), text)
    for m in _SCOPES.finditer(text):
        digits = [int(d) for d in re.findall(r"[1-3]", re.sub(r"scopes?", " ", m.group(1), flags=re.I))]
        found |= set(range(min(digits), max(digits) + 1)) if re.search(r"[1-3]\s*[-–]\s*[1-3]", m.group(1)) else set(digits)
    return found


_CLOSES_BEHIND = re.compile(r"(?<=[\d%*\]])\s+([A-Za-z][^()\d]{0,60}\))")
_NOTE_BRACKET = re.compile(r"(?<![\w(])(?:\d{1,2}|[a-z*†‡])\)")


def _brackets_match(label: str) -> bool:
    """Whether every bracket of a label closes; the bracket of a note ("scope 2 6)", "(Scope 2) 1)") is not one of them."""
    bare = _NOTE_BRACKET.sub(" ", label)
    return bare.count("(") == bare.count(")")


def whole_label(lines: list[str], i: int, label: str) -> str:
    """The label with a bracket that opens on its line and closes on the next ones, or the other way round, made whole:
    "TOTAL (Total Scope 1 + Scope 2" continues "Market based + Scope 3)"."""
    if label.count("(") > label.count(")"):
        if (closes := _CLOSES_BEHIND.search(lines[i])):
            return f"{label} {closes.group(1)}"          # "(Tons of carbon 212,583.03 dioxide equivalent)"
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


_ONE_PART = re.compile(r"\b(?:divisions?|segments?|subsidiar\w+|joint\s+ventures?|rental|associates?|manufacturing\s+(?:sites?|plants?|only)|head\s*office|headquarters|domestic|overseas|standalone)\b|\bpart\s+of\s+the\s+group\b", re.I)
_BUILDINGS = re.compile(r"\b(?:HQ|headquarters?|head\s+office)\s+(?:office\s+)?buildings?\b", re.I)
_WHOLE_COMPANY = re.compile(r"\b(?:group|consolidated|total|global|worldwide|company[\s-]?wide|overall)\b|\bdomestic\s*(?:\+|&|and|/)\s*(?:overseas|international|foreign)|\bdivisions?\s+and\b", re.I)
_BRACKETS = re.compile(r"[(\[]([^()\[\]]{3,50})[)\]]")
_ALL_OF_IT = re.compile(r"\b(?:all\s+(?:operations|locations|sites|countries|entities|facilities)|total|group|consolidated|global|worldwide|company[\s-]?wide)\b", re.I)


_BY_PLACE = re.compile(r"(?<!caused )(?<!generated )(?<!produced )\bby\s+(?:countr(?:y|ies)|regions?|locations?|sites?|facilit(?:y|ies)|segments?|business(?:es|\s+(?:units?|lines?|areas?|segments?|divisions?))|divisions?|brands?|entit(?:y|ies)|subsidiar(?:y|ies)|geograph\w+|areas?|plants?)(?![a-z])", re.I)
_SUM_OF_PLACES = re.compile(r"\b(?:group|global|consolidated|overall|grand\s+total|worldwide|company[\s-]?wide|all\s+(?:sites|countries|regions|operations|locations|entities))\b|\btotal\b(?!\s+of\s+scopes?\b)", re.I)


# A title that says its table is not the whole company's, whatever else it says ("Total energy consumption at our Wiesbaden
# and Mainz head offices", "Worldwide manufacturing facility GHG emissions", "Energy - common area").
_SOME = re.compile(r"\bcommon\s+areas?\b|\bowned\s+(?:locations|sites|properties|buildings)\b|\bseparate\s+(?:financial\s+statements|basis)\b"
                   r"|\bmanufacturing\s+(?:facilit(?:y|ies)|sites?|plants?|locations?)\b(?!\s*(?:and|&|\+|,))|\b(?:at|for|in|of)\s+(?:our\s+|the\s+|its\s+)?(?:[\w-]+\s+){0,4}head\s*(?:offices?|quarters?)\b"
                   r"|\bdomestic\s+(?:operations|sites|workplaces)\b(?!\s*(?:and|&|\+))|\bdata\s+cent(?:re|er)s?\s+(?:energy|electricity|water|emissions|ghg|consumption)\b"
                   r"|\b(?:plants?|sites?|offices?|operations|facilit(?:y|ies)|manufacturing|production|bank|parent|company)\s+only\b|\b(?:mobile|stationary)\s+sources?\b|\bin\s+industrial\s+processes\b|\bpurchased\s+from\s+(?:energy\s+)?suppliers\b|\bEU\s+(?:ghg|co2|emissions|operations|sites)\b", re.I)
_BY_ROWS = re.compile(r"^\W*(?:country|region|site|plant|entity|subsidiary|segment|business\s+(?:unit|area|segment)|name\s+of\s+(?:the\s+)?(?:company|plant|site))\b", re.I)
_MEASURE = re.compile(r"\bemissions?\b|\bghg\b|\benergy\b|\bwater\b|\bwaste\b|\bco\s?2|\bfootprint\b", re.I)
_ENERGY_BLOCK = re.compile(r"\benergy\b.{0,40}\b(?:[gtpm]j|[kmgt]wh|(?:tera|giga|mega|peta)joules?|(?:kilo|mega|giga)watt)", re.I)
_ONE_WASTE = re.compile(r"\bnon[\s-]?hazardous\b|\bhazardous\b", re.I)
_WASTE_KPI = re.compile(r"\W*(?:KPI\s*)?A\s?1\.[34]\b", re.I)          # Hong Kong's list: A1.3 hazardous, A1.4 non-hazardous waste


_VERB = re.compile(r"\b(?:is|are|was|were|has|have|had|been|being|which|we|installed|implemented|covered|covers)\b", re.I)


def _some_part(line: str) -> re.Match | None:
    """_SOME in a title. "Corbin Russwin manufacturing facility in Berlin, Connecticut" is a picture's caption."""
    m = _SOME.search(line)
    return None if m and m.group(0).lower().startswith("manufacturing") and not _MEASURE.search(line) and not re.search(r"\bonly\b", line, re.I) else m


def _is_prose(line: str) -> bool:
    """A sentence, or a piece of one, that stands above the table by chance: "Also in our manufacturing plant we have"."""
    words = line.split()
    return len(words) >= 5 and (bool(_VERB.search(line)) or sum(1 for w in words if w.isalpha() and w.islower()) >= 9) or bool(re.search(r"\bfull\s+scope\b", line, re.I))


_BIOGENIC = re.compile(r"\bbiogen(?:ic|iques?|ic[oa]s?|e[nrs]?|isch\w*)\b", re.I)


def _unaccented(text: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c))


def block_title(lines: list[str], i: int, own: str, family: str = "ghg") -> str | None:
    """What the title of the row's own block says when that is a part. The title is the nearest line above that prints no
    figures and names what is measured, with the line before it: a table can hold one block for all operations and
    another for the plants."""
    for u in range(i - 1, max(-1, i - 14), -1):
        line = _unaccented(lines[u])                 # "Émissions biogéniques 2024 | Scope 1 (tCO2) 193,11"
        if len(re.findall(r"(?<!\S)[-–—](?!\S)", line)) >= 2:
            continue                                  # "Biogenic emissions — — — —": a row with nothing in it, not a title (Castellum)
        if _figures(line) or len(line.split()) > 16 or not (_MEASURE.search(line) or _BIOGENIC.search(line)) or _is_prose(line):
            continue
        for title in (line, lines[u - 1] if u and not _figures(lines[u - 1]) and len(lines[u - 1].split()) <= 16 else ""):
            if (m := _some_part(title)) and not _SOME.search(own) and not _is_prose(title):
                return " ".join(title[max(0, m.start() - 30): m.end()].split())
        if family == "ghg" and _BIOGENIC.search(line) and not (_BIOGENIC.search(_unaccented(own)) or re.search(r"\btotal\b", own, re.I)) and not re.search(r"\b(?:excluding|excl\.?|without|and|except|not\s+including|incl\w*)\b", line, re.I):
            return " ".join(line.split())[:60]        # "Biogenic emissions 2025 2024 | Scope 1 (tCO2) 173 193"
        if family == "ghg" and _ENERGY_BLOCK.search(line) and scopes_in(own) and not re.search(r"\bemissions?\b|\bghg\b|\bco\s?2", f"{line} {own}", re.I):
            return " ".join(line.split())[:60]        # "Energy use (terajoules) | Scope 1 | Scope 2 1,469 1,464"
        kinds = {k.lower().replace(" ", "").replace("-", "") for k in _ONE_WASTE.findall(line)} if family == "waste" else set()
        if re.search(r"\bwaste\b", line, re.I) and len(kinds) == 1 and not _ONE_WASTE.search(own) and re.search(r"\btotal\b", own, re.I) and (line.upper() == line or _WASTE_KPI.match(line)):
            return " ".join(line.split())[:60]        # "NON-HAZARDOUS WASTE AT OWNED LOCATIONS | Total waste generated 9,577"
        return None
    return None


_OFFICE_TITLE = re.compile(r"(?:\b(?:emissions?|energy|water|waste|performance|consumption|ghg)\b.{0,20}\s[-–—:]\s*|^\W*)(?:our\s+|corporate\s+|own\s+|company\s+)?(?:head\s*(?:quarters?|offices?)|own\s+offices?|corporate\s+offices?)\b\s*(?:\(\d+/\d+\))?\W*$", re.I)


_SITE_TITLE = re.compile(r"\b(?:emissions?|energy|electricity|water|waste|consumption)\b.{0,30}?\b(?:from|in|of|at|by)\s+(?:the\s+|our\s+)?((?:office|shore|terminal|warehouse|headquarters?|head\s*office|data\s+cent(?:er|re)|hotel|store|branch)\s*(?:buildings?|operations?|offices?|centres?|s)?)\b", re.I)


def page_of_an_office(lines: list[str], i: int) -> str | None:
    """The table's title is the head office: "Energy and GHG emissions – Headquarter (3/6) | Number of assets 1 | Total
    indirect GHG emissions (Scope 2) tCO2e 51,2 42,0" of a company with hundreds of buildings."""
    headings = 0
    for u in range(i - 1, max(-1, i - 45), -1):
        if _OFFICE_TITLE.search(lines[u]) and not _figures(lines[u]) and len(lines[u].split()) <= 12:
            return " ".join(lines[u].split())[:60]
        if (m := _SITE_TITLE.search(lines[u])) and re.search(r"\bstatistics\b|\btable\b|\bpast\s+\w+\s+years\b", lines[u], re.I) and not _figures(lines[u]) and len(lines[u].split()) <= 18:
            return m.group(1)              # "Statistics of greenhouse gas emissions from office building in the past 3 years"
        if len(_YEARISH.findall(lines[u])) >= 2:
            headings += 1
            if headings == 2:
                return None                # the title of another table
    return None


_IN_PLACE = re.compile(r"\b(?:in|for|of)\s+", re.I)
_A_PLACE = re.compile(r"(?:(?:South\s+African|Indian|Chinese|Japanese|Korean|Australian|Canadian|Brazilian|Mexican|Turkish|Egyptian|Spanish|French|German|Italian|Dutch|Swiss|Nigerian|Malaysian|Thai)\s+(?:operations|sites|business(?:es)?|entities)|South\s+Africa|Hong\s+Kong|Mainland\s+China|Taiwan|Singapore|Japan|Korea|South\s+Korea|India|Australia|New\s+Zealand|Canada|Mexico|Brazil|Chile|Spain|France|Germany|Italy|Portugal|Switzerland|Austria|"
                      r"Poland|Turkey|Türkiye|Ireland|the\s+(?:UK|US|USA|EU|United\s+(?:Kingdom|States)|Netherlands|Philippines)|UK|US|USA|EU)\b(?!\s*(?:and|&|,|\+|law|act|gaap))")


def measured_in_a_place(lines: list[str], i: int, own: str) -> str | None:
    """The title of the row's block measures one place: "KPI A1.2 Total greenhouse gas emissions in Hong Kong"."""
    for u in range(i - 1, max(-1, i - 8), -1):
        for m in re.finditer(r"\b(?:emissions?|consumption|footprint|waste|energy|water)\b\s+(?:generated\s+|used\s+|consumed\s+|produced\s+)?in\s+", lines[u], re.I):
            if (hit := _A_PLACE.match(lines[u][m.end():])) and not _figures(lines[u]) and len(lines[u].split()) <= 14 and not _A_PLACE.search(own):
                return " ".join(lines[u][m.start(): m.end() + hit.end()].split())
    return None


_OF_WHICH = re.compile(r"^\W*(?:of\s+which|thereof|whereof|davon|di\s+cui|dont)\b", re.I)


def parts_below(lines: list[str], i: int, raw: str) -> tuple[str, ...]:
    """The figures that the rows right under a total print as its parts, in the column of `raw`: "TOTAL SCOPE 1 344 399 367 |
    of which FinecoBank Offices 313 359 328 | of which Fineco Centers 31 40 39"."""
    numbers = lambda t: [_MARKS.sub("", m.group(0)) for m in _NUM.finditer(t)]  # noqa: E731
    own = numbers(lines[i])
    if _MARKS.sub("", raw) not in own:
        return ()
    k, out = len(own) - own.index(_MARKS.sub("", raw)), []
    for line in lines[i + 1: i + 9]:
        if not _OF_WHICH.match(line):
            break
        if len(theirs := numbers(line)) >= k:
            out.append(theirs[-k])
    return tuple(out)


def total_of_a_place(lines: list[str], i: int) -> str | None:
    """The table's total, a few rows below, is that of one country: "Total emissions generated by the Group in Spain"."""
    for line in lines[i + 1: i + 6]:
        words = re.split(r"(?<![\w.,])\d", line, maxsplit=1)[0]
        if re.match(r"\W*(?:grand\s+)?total\b", words, re.I) and _figures(line) and len(words.split()) <= 12:
            for m in _IN_PLACE.finditer(words):
                if (hit := _A_PLACE.match(words[m.end():])) and not _ALL_OF_IT.search(words[m.end():]):
                    return " ".join(words.split())
            return None
    return None


_OF_HEADINGS = frozenset("""key gri sasb tcfd esrs csrd cdp standard standards selected main our kpi kpis core esg annual historical trend trends figure figures chart unit units metric topic
category reference references indices index financial non social governance people planet general basic corporate company companywide year years fiscal calendar actual restated audited
assured verified progress goal goals net zero priority priorities material disclosure disclosures section part chapter contents highlights headline additional other further detailed
quantitative qualitative description parameter parameters item items type types subject aspect area areas focus footnote code response performance total group""".split())
_NAMED_HEADING = re.compile(r"^((?:[A-Z][A-Za-z&'-]+\s+){1,4}?)(?:(?:GHG|CO2e?|Carbon|Greenhouse\s+Gas|Energy|Water|Waste|Environmental)\s+){0,2}(?:Emissions?|Consumption|Footprint|Performance)\b", re.I)


def heading_of_another(line: str, known: frozenset[str]) -> str | None:
    """The name in front of what a table's heading measures, when it is neither the company's nor a word of such headings:
    "NORTHSTAR CLEAN ENERGY EMISSIONS 2005 2021 2022 2023"."""
    text = re.split(r"\b(?:FY\s?'?)?(?:19|20)\d\d", line, maxsplit=1)[0].strip()
    m = _NAMED_HEADING.match(text)
    if not m or text.upper() != text:
        return None
    said = [w for w in words_of(m.group(1)) if len(w) > 2]
    new = [w for w in said if w not in known and w not in _OF_HEADINGS and w not in _ALSO_IN_TITLES and w not in _COMMON_WORDS and w not in _UNIT_WORDS and w not in _LINKING]
    return " ".join(m.group(1).split()) if new and not any(w in known or w in _OF_HEADINGS for w in said) else None


def in_a_table_by_place(lines: list[str], u: int, label: str) -> str | None:
    """The table's title when it lists countries, regions or sites ("CO2 emissions by country") and the row does not say
    that it is all of them together."""
    if _SUM_OF_PLACES.search(label):
        return None
    if (m := _BY_ROWS.match(lines[u])) and len(set(years_in(lines[u]))) >= 2:
        return f"{m.group(0).strip()} | ..."           # "Country | Scope | 2018 2019 2020": every row is one country's
    for line in lines[max(0, u - 2): u + 1]:
        if (m := _BY_PLACE.search(line)) and len(line.split()) <= 30 and re.search(r"\bemissions?\b|\bghg\b|\benergy\b|\bwater\b|\bwaste\b|\bco2", line[max(0, m.start() - 60): m.start()], re.I):
            return " ".join(line[max(0, m.start() - 24): m.end()].split())
    return None


def _name_words(company: str, aliases) -> frozenset[str]:
    return frozenset(w for name in (company or "", *(aliases or [])) for w in re.findall(r"[a-z0-9&-]+", str(name).lower()))


_TITLE_OF = re.compile(r"\b(?:emissions?|ghg|energy|water|waste)\b.*\s[-–—]\s*([A-Z][A-Z&.' ]{3,30})\*?$", re.I)
_ALSO_IN_TITLES = frozenset("total group global summary overview data performance indicators indicator statement statements report reporting tables table scope scopes direct indirect location market based "
                            "location-based market-based absolute intensity continued emissions energy water waste consumption withdrawal targets target results review appendix annex management "
                            "greenhouse gas ghg carbon co2 co2e environment environmental sustainability climate metrics kpis operations operational".split())


# "Headquarters Branches | 2022 2023 2023": a column for each, and none for both.
_SIDE_BY_SIDE = re.compile(r"\b(?:head\s*office|headquarters?|HQ)\b\W+(?:branch(?:es)?|stores?|plants?|sites?|factor(?:y|ies)|subsidiaries|warehouses?|shops?|mills?)\b(?!.*\b(?:total|group|overall|all)\b)", re.I)
_OFFICE_ONLY = re.compile(r"\b(?:indicators?|figures?|data|emissions?|numbers|kpis?|metrics|calculations?|footprint|inventory|performance)\b[^.;:]{0,70}\b(?:cover\w*|relat\w+|refer\w*|pertain\w*|limited|restricted|calculated|reported|collected|are|is|for|of)\b[^.;:]{0,60}?"
                          r"\b(?:head\s*office|headquarters?|HQ|corporate\s+office|main\s+office)(?:\s+building)?\s+only\b", re.I)


# "indicators cover the Head Office and domestic tier-1 branches in 2022, and only cover the Head Office in 2020 and 2021"
_ONLY_THE_OFFICE = re.compile(r"\bonly\s+(?:cover(?:s|ed|ing)?|includ\w+|refers?|relat\w+|pertains?|counts?)\s+(?:to\s+)?(?:the\s+|our\s+|its\s+)?(?:head\s*office|headquarters?|HQ|corporate\s+office)\b(?!\s*(?:and\b|&|,|as\s+well))(?P<when>[^.;]{0,60})", re.I)
# "9. The statistics cover the Head Office", under a table headed "Information of resources and energy consumption9"
_THE_NOTE_SAYS_OFFICE = re.compile(r"(?:^|(?<=[.;]\s))\W*(?:notes?\W*)?(?:(?P<n>\d{1,2})\s*[.)]?\s*)?(?:the\s+)?(?:statistics|statistical\s+(?:scope|coverage)|data|figures|indicators)\s+(?:only\s+)?cover(?:s|ed)?\s+(?:only\s+)?(?:the\s+|our\s+|its\s+)?"
                                   r"(?:head\s*office|headquarters)\b(?!\s*(?:,|and\b|&|as\s+well))", re.I)


_NOTE_NUMBER = re.compile(r"(?:^\W*|(?<=[.;]\s)|\bnotes?\s*[:：]?\s*)(?:notes?\s*[:：]?\s*)?(\d{1,2})\s*[.:：)]\s*(?=[A-Z])", re.I | re.M)


def of_the_office_only(lines: list[str], year: int, i: int | None = None) -> str | None:
    """A note for the whole page: "These indicators cover the operations of ADCB-Egypt's Head office building only". "FY
    2021-22 data is for corporate office only" says so of that year; a note that begins with a mark, of the marked figures."""
    for j, line in enumerate(lines):
        above = f"{lines[j - 1] if j else ''} "
        both = above + line
        if re.search(r"\bonly\b", line, re.I) and (m := _OFFICE_ONLY.search(both)):
            begins = max((x.end() for x in re.finditer(r"[.;:]\s+(?=[A-Z*†‡#^])", both[: m.start()])), default=0)
            if m.start() >= len(above) and (re.match(r"\s*[*†‡#^]", line) or _figures(above)):
                begins = max(begins, len(above))                # the line above is a row of the table, not the beginning of this sentence
            sentence = both[begins: m.end()].strip()
            years = set(years_in(sentence))
            if not re.match(r"[*†‡#^]", sentence) and (not years or year in years):
                return " ".join(m.group(0).split())[-70:]
        heading = next((x for x in reversed(lines[max(0, i - 20): i]) if not _figures(x) and re.search(r"[a-z)]\s?\d{1,2}$", x.strip(), re.I)), "") if i is not None else ""
        numbered = lambda n: not n or bool(re.search(rf"[a-z)]\s?{int(n)}$", heading.strip(), re.I))  # noqa: E731,B023
        if (m := _ONLY_THE_OFFICE.search(both)) and m.end() > len(above):
            told = f"{above[:-1]}\n{line}"[: m.start()]
            opened = list(_NOTE_NUMBER.finditer(told))               # "Note 3: The statistics in 2019 only covered the headquarters": of the table marked 3, and of 2019
            clause = re.split(r"[.;]\s+(?=[A-Z])|,\s*and\b", told[opened[-1].end() if opened else 0:])[-1]
            years = set(years_in(m.group("when"))) or set(years_in(clause))
            if (not years or year in years) and numbered(opened[-1].group(1) if opened else None):
                return " ".join(m.group(0).split())[:70]
        if (m := _THE_NOTE_SAYS_OFFICE.search(line)) and numbered(m.group("n")):
            return " ".join(m.group(0).split())[:70]
    return None


def title_of_part(lines: list[str], u: int, known: frozenset[str] = frozenset()) -> str | None:
    """The part of the company that a table's title or heading (line u) names: "(PFRL Division)", "of Subsidiary HQ
    Buildings", "U.S. rental facilities and fleet". None when it names none."""
    for line in lines[max(0, u - 3): u + 1]:
        if (m := _SIDE_BY_SIDE.search(line)) and not _figures(line):
            return " | ".join(m.group(0).split())
        if (m := _BUILDINGS.search(line)) or (len(line.split()) <= 24 and (m := _some_part(line)) and not _figures(line) and not _is_prose(line)):
            return " ".join(m.group(0).split())
        # "TOTAL GHG EMISSIONS BY ORIGIN - BIOTEST*": a subsidiary's table, titled in capitals like the group's.
        if (m := _TITLE_OF.search(line.strip())) and m.group(1) == m.group(1).upper() and line.strip().upper() == line.strip():
            name = [w for w in re.findall(r"[a-z0-9&-]+", m.group(1).lower()) if len(w) > 2]
            if name and not any(w in known or w in _ALSO_IN_TITLES for w in name):
                return m.group(1).strip()
        for m in _BRACKETS.finditer(line):
            if (_ONE_PART.search(m.group(1)) or ONE_PLACE.search(m.group(1))) and not _WHOLE_COMPANY.search(m.group(1)):
                return m.group(1)
    for line in lines[max(0, u - 1): u + 1]:
        if _is_prose(line):
            continue
        words = re.sub(r"(?<!\w)[\d.,%()–-]+(?!\w)", " ", line)
        if len(words.split()) <= 14 and not _WHOLE_COMPANY.search(words) and not _ALL_OF_IT.search(words) and (_ONE_PART.search(words) or ONE_PLACE.search(words)):
            return " ".join(words.split())[:60]
    return None


_CAPITAL = re.compile(r"^[A-ZÀ-Þ]")


def _own_title(lines: list[str], u: int, known: frozenset[str]) -> str | None:
    """The line right above a table's heading, when it is a name and says nothing of what the table measures:
    "International Exploration and Production | Water consumption (million m3) 2017 2018 2019"."""
    if u < 1:
        return None
    line = lines[u - 1].strip()
    words = line.split()
    if not 1 <= len(words) <= 7 or _figures(line) or years_in(line) or re.search(r"[.;:]\s*$", line) or not all(_CAPITAL.match(w) or w.lower() in _LINKING or w in ("&", "–", "-") for w in words):
        return None
    said = [w for w in words_of(line) if len(w) > 2 and w not in _LINKING]
    if not said or any(w in known or w in _ALSO_IN_TITLES or w in _UNIT_WORDS or w in _COMMON_WORDS or re.search(r"emission|energy|water|waste|carbon|climat|environ|sustainab|perform|report|appendix|indicator|esg", w) for w in said):
        return None
    return " ".join(line.split())


def one_of_the_titled_tables(lines: list[str], u: int, label: str, known: frozenset[str] = frozenset()) -> str | None:
    """The part of the company a table is for, where the page prints a table for each part under its name."""
    mine = _own_title(lines, u, known)
    if mine is None or _SUM_OF_PLACES.search(label.replace("Total", "").replace("total", "")):
        return None
    others = {t for v in range(1, len(lines)) if v != u and len(set(years_in(lines[v]))) >= 2 and (t := _own_title(lines, v, known)) and t != mine}
    return mine if others else None


_NOTE_OF_PART = re.compile(r"\bonly\b|\bpertain\w*|\brestricted\s+to\b|\blimited\s+to\b|\b(?:corporate|head|registered)\s+offices?\b", re.I)
_NOTE_OF_PLACE = re.compile(r"\b(?:figures?|data|numbers?|values?|information|consumption|emissions?|performance)\b[^.;]{0,40}?\b(?:(?:is|are|was|were)\s+(?:only\s+)?(?:for|of|from|in)|covers?|represents?|relates?\s+to|refers?\s+to)\s+(?:only\s+)?(?:our\s+)?(?:the\s+)?"
                            r"(?:(?:operations|sites|offices|facilities|properties|business)\s+in\s+(?:the\s+)?)?"
                            r"(?:UAE|United\s+Arab\s+Emirates|Saudi\s+Arabia|Egypt|Qatar|Kuwait|Bahrain|Oman|Hong\s+Kong|(?:mainland\s+)?China|Taiwan|Singapore|Japan|(?:South\s+)?Korea|India|Malaysia|Thailand|Indonesia|Vietnam|Philippines|Australia|New\s+Zealand|"
                            r"South\s+Africa|Canada|Mexico|Brazil|Chile|Colombia|Argentina|Peru|Spain|France|Germany|Italy|Portugal|Switzerland|Austria|Poland|Turkey|Türkiye|Ireland|UK|United\s+Kingdom|US|USA|United\s+States|Netherlands|Belgium|Sweden|Norway|Finland|"
                            r"Denmark|Greece|Israel|EU|Europe)\b(?!\s*(?:and|&|,|\+|law|act|gaap))")
# "*Scope1andScope2emissionscoveronlyHeadOfficeandMegaProjectsoftheBank": a page whose text has lost its spaces.
_SQUASHED_PART = re.compile(r"only(?:the|our|its)?(?:head|corporate|registered)office|(?:atthe|coveronlythe)(?:head|corporate|registered)office|noother(?:sites|branch)|notcoverany(?:ofthe)?(?:branches|sites)", re.I)
# "* Our Scope 1 includes emissions from company-owned vehicles, diesel used in DG sets in our Head Office, HVAC systems",
# "*Water withdrawal includes city water & ground water only": what the total is made of.
_WHAT_IS_IN = re.compile(r"\b(?:includ\w+|compris\w+|consist\w*|constitut\w+)\b[^.;]{0,160}(?:\b(?:corporate|head|registered)\s+offices?(?!\s+only)|\b(?:water|gas|fuels?|electricity|diesel|petrol)\s+only\b)", re.I)
_NOT_ONLY = re.compile(r"\bnot\s+(?:only|limited)|\bnot\s+be\s+limited", re.I)


# "*** Scope 3 emissions are calculated for business travel and employee commute categories": two small ones of the fifteen.
_SMALL_CATEGORIES = re.compile(r"\bscope\s*3\b[^.;]{0,60}\b(?:calculated|measured|reported|limited|cover\w*|includ\w*|compris\w*|account\w*|consist\w*|represents?|relates?|refers?|only)\b[^.;]{0,40}\b(?:business\s+(?:air\w*\s+)?travel|(?:employee\s+)?commut\w+|waste)\b", re.I)
_LARGE_CATEGORIES = re.compile(r"\bpurchased\s+goods|\bcapital\s+goods|\buse\s+of\s+sold|\binvest\w+|\bfinanced|\bfranchis|\bleased|\btransport|\blogistic|\bdistribution|\bsuppl|\bupstream|\bdownstream|\bfuel[\s-]+(?:and|&|related)|\ball\s+(?:relevant|material|15|categories)|\bother\b|\betc", re.I)


def note_of_part(lines: list[str], i: int, raw_printed: str, metric: str | None = None, own: str = "") -> str | None:
    """What the note to a marked figure, or to a marked label, says when that is a part of the company: "18.46* ... *Data
    for the Mumbai corporate office only"; "Total energy consumed* 650.42 GWh ... *All figures mentioned are for UAE"."""
    raw = re.escape(_MARKS.sub("", raw_printed))
    after = re.search(rf"(?<![\w.,]){raw}\s?([*†‡#^]+)", lines[i])
    on_words = [m.group(2) for m in re.finditer(r"(\S*[\w)])\s?([*†‡#^]+)(?=\W|$)", own) if not re.fullmatch(r"[(]?\d[\d.,]*\d[)]?", m.group(1))]      # "5.307* 18.46": the mark is the first figure's
    for mark in {*([after.group(1)] if after else []), *on_words}:
        for line in lines[i + 1:]:
            for m in re.finditer(rf"(?:^|(?<=\s)){re.escape(mark)}\s?(?=[A-Za-z])([^*†‡#^]{{4,220}})", line):
                note = m.group(1)
                if re.search(r"\w{34,}", note) and (hit := _SQUASHED_PART.search(note)):
                    return hit.group(0)
                if metric == "ghg_scope3" and (small := _SMALL_CATEGORIES.search(note)) and not _LARGE_CATEGORIES.search(note):
                    return " ".join(small.group(0).split())
                if (hit := _NOTE_OF_PART.search(note) or _NOTE_OF_PLACE.search(note)) and not _NOT_ONLY.search(note) and not _WHAT_IS_IN.search(note) and (re.search(r"\bintensit", own, re.I) or not re.search(r"\bintensit", note, re.I)):
                    return " ".join(note[max(0, hit.start() - 40): hit.end() + 10].split())
    return None


_BARE_TOTAL = re.compile(r"^\W*(?:sub\W?|grand\s+)?totals?\W*$", re.I)


def total_of_another_scope(lines: list[str], i: int, own: str, wants: set[int]) -> str | None:
    """A row called just "Total" closes the block above it, whatever the next line begins with: "Scope 1 | Gas 1,881 |
    Coal 1,275 | Total 4,381 | Scope 2 | Purchased electricity 979"."""
    if not _BARE_TOTAL.match(own):
        return None
    above: set[int] = set()
    for u in range(i - 1, max(-1, i - 7), -1):
        if not _figures(lines[u]):
            break
        above |= scopes_in(re.split(r"(?<![\w.,])\d[\d.,]*\d", lines[u], maxsplit=1)[0])
    if len(above) >= 2:                   # "Scope 1 630,904 | Scope 2 2,080,878 | Total 2,711,782"
        return None if above == wants else f"the total of Scope {' and '.join(map(str, sorted(above)))}, whose rows stand above it"
    for u in range(i - 1, max(-1, i - 18), -1):
        words = _YEARISH.sub(" ", lines[u]).split(":")[0]
        found = scopes_in(words) if not re.match(r"\s*\(|.*\b(?:not\s+incl|excl|outside|other\s+than|scope\s*[12]\s+or)\b|[^(]*\)\W*$", words, re.I) else set()
        if found and not _figures(lines[u]) and len(words.split()) <= 9:
            return f"the total of Scope {' and '.join(map(str, sorted(found)))}, whose rows stand above it" if found != wants else None
        if _BARE_TOTAL.match(re.split(r"\d", lines[u], maxsplit=1)[0]) and _figures(lines[u]):
            return None                   # the block above has its own total: this one is of more than that
    return None


_SCOPE_TITLE = re.compile(r"^[^\w(]{0,2}scope\s*[1-3]\b[^0-9(]{0,50}(?:\([^)]*\))?\W*$", re.I)


def block_of_another_scope(lines: list[str], i: int, own: str, wants: set[int]) -> str | None:
    """The row's scope was taken from the title of the block that begins below it: "Scope 2 | Electricity 5,037 4,671 |
    Scope 3 | Air travel 2,253 810" is Scope 2's electricity."""
    if scopes_in(own) or i + 2 >= len(lines) or not _SCOPE_TITLE.match(lines[i + 1]) or not re.search(r"\d", lines[i + 2]) or scope_below(lines, i):
        return None
    for u in range(i - 1, max(-1, i - 14), -1):
        words = _YEARISH.sub(" ", lines[u])
        if _SCOPE_TITLE.match(words) and not _figures(words):
            found = scopes_in(words)
            return f"it stands in the block of Scope {' and '.join(map(str, sorted(found)))}" if found != wants else None
    return None


_OTHER_GAS = re.compile(r"\b(?:ch4|methane|n2o|nitrous\s+oxide|sf6|nf3|hfcs?|pfcs?)\b", re.I)
_ITS_GAS = re.compile(r"^\W*(?:ch4|methane|n2o|nitrous\s+oxide|sf6|nf3|hfcs?|pfcs?)\b\W*(?:\(|$|emissions?\b|t?co2|m?tonnes|metric)", re.I)
_CO2_ALONE = re.compile(r"(?:^\W*co\s?2|\bco\s?2\s+emissions?)\s*(?:\((?:metric|t(?:on|co)?)[^()]*\)?)?\W*$", re.I)


def one_gas(lines: list[str], i: int, own: str) -> str | None:
    """A row for one gas in a table that prints them one by one: "Direct CO2 emissions 1,347,000 | Direct CH4 emissions
    1,000 | Direct N2O emissions 1,000". Where the other gases print nothing, carbon dioxide is all there is."""
    if _ITS_GAS.match(own):
        return f"one gas only ({_OTHER_GAS.search(own).group(0)})"
    if scopes_in(own) == {1} and not re.search(r"\btotal\b", own, re.I):
        # Daikin: "Energy-induced CO2 830 860 | (Scope1) 220 220 | (Scope2) 620 640 | HFC (Scope1) 180 160 | PFC (Scope1) 290 300".
        split = lambda line: re.split(r"(?<![\w.,])(?<!scope )(?<!scope)(?=\d)", line, maxsplit=1, flags=re.I)  # noqa: E731
        amounts = lambda line: _numbers((split(line) + [""])[1].split())  # noqa: E731
        gases = [v for j in range(max(0, i - 8), min(len(lines), i + 9)) if j != i and scopes_in(split(lines[j])[0]) == {1} and _OTHER_GAS.search(split(lines[j])[0]) and (v := amounts(lines[j]))]
        mine = amounts(lines[i])
        if gases and mine and mine[0] < sum(v[0] for v in gases):
            return "carbon dioxide from energy only: the other gases have Scope 1 rows of their own"
    if not _CO2_ALONE.search(own):
        return None
    for j in range(max(0, i - 3), min(len(lines), i + 9)):
        words, *rest = re.split(r"(?<![\w.,])(?=\d)", lines[j], maxsplit=1)
        if j != i and _OTHER_GAS.search(words) and rest and re.search(r"[1-9]", rest[0]) and len(words.split()) <= 14:
            return "carbon dioxide only: the other gases have rows of their own"
    return None


_MAIN_SITES = re.compile(r"\b(?:at|for|of|from|in)\s+(?:our|its|the)\s+(?:main|major|key|largest|principal|most\s+important)\s+(?:(?:production|manufacturing|operating|own)\s+)?(?:sites?|plants?|facilities|factories|locations?)\b", re.I)
# "approximately 3.933 metric tonnes of waste was generated at the Head Office out of which 0.59 ..." (Aavas Financiers)
_AT_THE_OFFICE = re.compile(r"(?<!including )(?<!including those )\b(?:at|in|by|from)\s+(?:(?:our|its|the)\s+)?(?:head|corporate|registered|central)\s+office\b(?!\s*(?:,|and\b|&|as\s+well|or\b|/))", re.I)
_PART_OF = re.compile(r"\b\d{1,3}(?:\.\d+)?\s?%\s+of\s+(?:[\w'’-]+\s+){0,4}?(?:scopes?\b|emissions?\b|ghg\b)[^.;()]{0,40}\(\s*$"             # "77% of Scope 1 and 2 emissions (153,958 tCO2e)"
                      r"|\b(?:includ(?:es|ing|ed)|exclud(?:es|ing|ed))\s+(?:about\s+|approximately\s+|around\s+)?$", re.I)      # "Scope 1 emissions includes 40,000 MT of"
_AVOIDED = re.compile(r"\b(?:reductions?|savings?)\s+(?:resulting\s+|achieved\s+)?(?:from|through|by|due\s+to)\b[^.;]{0,60}?\b(?:reached|amount\w*|total(?:l?ed|s)?|were|was)\b|\b(?:emissions?|co2e?|carbon|ghg\))\s+(?:savings?|reductions?)\b[^.;]{0,60}?\b(?:reached|amount\w*|total(?:l?ed|s)?|were|was|equal\w*|estimated)\b|\breduction\s+effects?\b|\bavoidance\b|\b(?:emissions?|co2e?)\s+(?:savings?|avoided|reductions?)\s+of\b|\bsavings?\s+of\b", re.I)


_AVOIDED_TITLE = re.compile(r"\b(?:emissions?|co\s?2\w*|ghgs?)\s+(?:avoided|saved|prevented)\b|\bavoided\s+(?:emissions?|co\s?2\w*|ghgs?)\b", re.I)
_REDUCTION_TITLE = re.compile(r"\b(?:reductions?|savings?|avoided(?:\s+emissions)?)\b[^.;:\d]{0,25}\(\s*(?:in\s+)?(?:[kM]?t|mt|metric|tonnes?|tons?|thousands?|kilo\w*)\b[^)]*\)(?!\s*[-–—|]?\s*[\d(])", re.I)
_REDUCTION_SUM = re.compile(r"\btotal\s+(?:(?:ghg|co2e?|carbon|emissions?|of)\s+){0,3}(?:reductions?|savings?|avoided)\b[^\d%]{0,25}(\d[\d.,]*)(?!\s*%)", re.I)


def of_reductions(lines: list[str], i: int, raw: str) -> str | None:
    """The row says by how much, not how much: "Scope reduction (tCO2e) | Scope 1 122 | Scope 3 71,227 | TOTAL REDUCTION 71,349"
    (Bradesco), printed beside the table of the emissions themselves."""
    mine = parse_number(raw, "us")
    for d in range(i + 1, min(len(lines), i + 5)):
        if (m := _REDUCTION_SUM.search(lines[d])) and mine and (total := parse_number(m.group(1), "us")):
            others = [n for u in range(max(0, i - 6), d) for t in re.findall(r"\d[\d.,]*", lines[u]) if (n := parse_number(t.strip(".,"), "us"))]
            if any(abs(mine + n - total) <= 0.001 * total for n in [0.0, *others]):
                return " ".join(m.group(0).split())
    for u in range(i - 1, max(-1, i - 7), -1):
        if (m := _REDUCTION_TITLE.search(lines[u])):
            return " ".join(m.group(0).split())
        if len(_YEARISH.findall(lines[u])) >= 2 or (not _figures(lines[u]) and _MEASURE.search(lines[u]) and len(lines[u].split()) <= 12):
            return None                    # another table, or a title of its own
    return None


def two_methods(lines: list[str], i: int, cells: list[str]) -> bool:
    """"market-based location-based | 2023 Scope 2 8 296": two columns, one for each way to count purchased power."""
    if len(_numbers(cells)) != 2 or not _ROW_YEAR.match(lines[i]):
        return False
    above = " ".join(lines[max(0, i - 4): i])
    return bool(re.search(r"\bmarket", above, re.I) and re.search(r"\blocation", above, re.I)) and not any(len(set(years_in(x))) >= 2 for x in lines[max(0, i - 4): i])


def page_number(lines: list[str], i: int, raw: str, family: str) -> bool:
    """"Total water consumption 136 5,813,743 m3" in an index with a column "(page)": 136 is where to read about it."""
    if not re.fullmatch(r"\d{1,3}", raw):
        return False
    if re.search(rf"\b(?:pg|pgs|pp?|pages?)\b\.?\s*(?:\d+\s*[-–,&]\s*)?{raw}(?![\d.,]*\d|\s?%)", lines[i], re.I) and not re.search(rf"(?<![\d.,]){raw}(?![\d.,]*\d).*(?<![\d.,]){raw}(?![\d.,]*\d)", lines[i]):
        return True                       # "100% renewable electricity by 2027 | Pg. 41"
    tokens = lines[i].split()
    after = next((k for k, t in enumerate(tokens[:-2]) if t == raw), None)
    if after is None or not _DATA.match(tokens[after + 1]) or all(match_row_unit(" ".join(tokens[after + 2: after + 2 + k]), family) is None for k in (1, 2)):
        return False
    return any(re.search(r"(?:^|\W)pages?(?:\W|$)", x, re.I) and not _figures(x) for x in lines[:i])


_GROUP_TOTAL = re.compile(r"\b(?:group|grand|consolidated|company|overall)\s+total\b|\btotal\s+(?:group|consolidated)\b", re.I)


def less_than_the_group(lines: list[str], i: int, label: str, raw: str) -> float | None:
    """The figure of a row called "Group Total" right beside this one, with as many figures, each of them larger:
    "Fujifilm Group Total 86,200 88,700 | Fujifilm 74,300 78,300"."""
    values = lambda line: _numbers([t for t, k in zip(line.split(), _kinds(line.split())) if k == "n"])  # noqa: E731
    mine, n = values(lines[i]), parse_number(raw, page_style("\n".join(lines)) or "us")
    if len(mine) < 2 or n not in mine or _GROUP_TOTAL.search(lines[i]) or _GROUP_TOTAL.search(label):
        return None
    for j in range(max(0, i - 3), min(len(lines), i + 4)):
        there = values(lines[j]) if j != i and _GROUP_TOTAL.search(re.split(r"\d", lines[j], maxsplit=1)[0]) else []
        if len(there) == len(mine) and all(a < b <= 20 * a for a, b in zip(mine, there) if a) and any(mine):
            return there[mine.index(n)]
    return None


_RATIO_UNIT = re.compile(r"\(?\bunits?\s*[:：]\s*[^()]{0,40}(?:/|\bper\b)\s*(?:€|\$|£|₹|[a-z])[^()]{0,40}\)?\s*$", re.I)


_A_RATIO = r"(?:[kmgtp]?wh|[kmgtp]?j|k?g|k?t(?:onnes?|ons?)?|mt|m3|m³|k?l(?:it(?:re|er)s?)?|gallons?)(?:\s?(?:of\s)?CO2\s?-?(?:eq?)?\w*)?\s*(?:/|\bper\b)\s*(?!(?:year|yr|annum|a|month|day)\b)(?:sq\.?\s?(?:m|ft|feet|met)\w*|sqm|m2|m²|ft2|employee\w*|fte\w*|person|capita|tonne\w*|ton|unit\w*)"
_ONLY_RATIOS = re.compile(rf"^\W*(?:{_A_RATIO}\W*){{1,12}}$", re.I)


def in_ratios(lines: list[str], i: int) -> str | None:
    """The line that states the columns' unit states a ratio in each: "2022 2021 2020 | kWh per sqm kWh per sqm kWh per
    sqm | Electricity 90 104 * | Heating 66 75 * | Total energy consumption 157 178 *"."""
    for line in reversed(lines[max(0, i - 9): i]):
        if (m := _ONLY_RATIOS.match(line)) and line.count("(") == line.count(")") and len(re.findall(_A_RATIO, line, re.I)) >= 2:
            return " ".join(m.group(0).split()[:3])
        if any(stated_unit(line, f) for f in ("ghg", "energy", "water", "waste")) and not _figures(line) and len(line) < 60:
            return None
    return None


def under_a_ratio(lines: list[str], i: int) -> str | None:
    """The unit printed over the table is a ratio: "(Unit: tCO2e/Million TWD in revenue)"."""
    for u in range(i - 1, max(-1, i - 10), -1):
        if (m := _RATIO_UNIT.search(lines[u])) and not re.search(r"\bt\s?/\s?a\b|/\s*(?:year|yr|annum)\b", m.group(0), re.I):
            return " ".join(m.group(0).strip("() ").split())
        if re.search(r"\bunits?\s*[:：]", lines[u], re.I):
            return None
    return None


def share_below(lines: list[str], i: int) -> str | None:
    """The line under the row prints its share of the total: "Tonnes of CO2e 30,681 85,330 | % of total Scope 1 and 2
    emissions 3% 9%". The row is one of the parts."""
    for line in lines[i + 1: i + 3]:
        if re.match(r"\W*(?:%|percent\w*|share)\s+of\s+(?:the\s+)?(?:total|group|overall|all)\b", line, re.I):
            shares = [float(x) for x in re.findall(r"(\d{1,3}(?:\.\d+)?)\s?%", line)]
            return f"{max(shares):g}% of the total" if shares and max(shares) < 98 else None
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


_ONE_BUSINESS = re.compile(r"(?:^|\s)(cement|steel|mining|logistics|retail|hotels?|hospitality|chemicals?|textiles?|paper|packaging|upstream|downstream|refining|trading|agriculture|construction|real\s+estate|"
                           r"shipping|ports?|aviation|airports?|alumini?um|copper|u\.\s?s\.?(?:a\.?)?|usa?|u\.\s?k\.?|uk|eu|europe|asia(?:[\s-]pacific)?|americas?|(?:north|south|latin)\s+america|"
                           r"africa|middle\s+east|emea|apac|canada|india|china|japan|korea|germany|france|italy|spain|brazil|mexico|australia|singapore|international|domestic|overseas)$", re.I)


def name_before(line: str, line_label: str, label: str, known: frozenset[str]) -> str | None:
    """The business or the place that the page prints in front of the row's label: "Cement Total Scope 2 - Market-Based
    Approach 7,683", "U.S. Scope 1 emissions (tonnes CO2e) 12,835"."""
    at = line_label.lower().find(" ".join(label.split()[:2]).lower())
    if at <= 0 or not line.strip().startswith(line_label.strip()[:8]):
        return None
    m = _ONE_BUSINESS.search(line_label[:at].strip(" -–—:|"))
    return m.group(1) if m and not all(w in known for w in re.findall(r"[a-z0-9&-]+", m.group(1).lower())) else None


_INTENSITY_TITLE = re.compile(r"(?<!and )(?<!& )(?<!, )\bintensity\b(?:\W+\w+){0,2}\W*$", re.I)      # "Emissions intensity | Units | 2018 2019"; not "Energy use and intensity"
_SAYS_SCOPE3 = re.compile(r"scopes?\W{0,3}(?:3|iii\b|three)|\bindirect\b|範圍三|范围三|스코프\s*3|スコープ\s*3", re.I)
_BASE_YEAR = re.compile(r"\b(?:below|versus|vs\.?|against|compared\s+(?:to|with)|relative\s+to|reduction\s+from)\s+(?:the\s+|a\s+|our\s+)?(?:19|20)\d\d\b|\b(?:19|20)\d\d\s+(?:baseline|base\s+year|levels?)\b", re.I)
_SINCE = re.compile(r"\b(?:since|founded|established|incorporated|until|before|by|from|copyright|©)\s+(?:in\s+)?(?:19|20)\d\d\b", re.I)


_ALL_IN = re.compile(r"\b(?:all\s+)?(?:figures\s+|values\s+|data\s+)?in\s+(thousands?|millions?)\b(?!\s+(?:of\s+)?[a-z])|\(\s*(?:in\s+)?(thousands?|millions?)\s*\)", re.I)
_MONEY = re.compile(r"[$€£₹¥]|\b(?:usd|eur|inr|dollars?|euros?|rupees?|revenue|sales|turnover|shares?|people|employees?|square\s+f|sq\.?\s*f)", re.I)


def table_scale(lines: list[str], i: int, heading: int | None) -> tuple[float, str] | None:
    """(1000, "thousands") when the table's own heading says that all of it is in thousands: "In thousands, except rate
    data | 2017 2018 2019". Money and headcounts keep their own scale."""
    if heading is None:
        return None
    for line in lines[max(0, heading - 2): heading + 1]:
        if (m := _ALL_IN.search(line)) and not _MONEY.search(line):
            word = (m.group(1) or m.group(2)).lower()
            return (1e3, "thousands") if word.startswith("thousand") else (1e6, "millions")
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


_CHANGE = re.compile(r"\b(?:reduc\w*|decreas\w*|increas\w*|sav(?:ed?|ings?)|avoid\w*|cut|fell|rose|dropp?\w*|lower\w*|(?<!break[-–—\s])(?:down|up))\b[^.;]{0,40}\b(?:by|of|approximately|about|around|nearly|over)\s*$", re.I)


def changed_by(label: str) -> str | None:
    """"Scope 1 emissions were reduced by | 1,234": the number is the change."""
    return "a change, not the amount" if _CHANGE.search(label) else None


def _lost_scale(raw_unit: str | None, unit: UnitMatch, where: str, value: float, printed: float, family: str) -> bool:
    """The unit found is the one the value was worked out with, times a scale ("tonnes" read, "thousand tonnes" printed), or
    the row itself prints it and none was read. Another base unit in a caption (MWh above, GJ read) is a disagreement
    to settle, not a scale to apply; and a scale is never taken away: the first reading saw it somewhere."""
    if value and abs(printed * unit.factor / value / 0.907185 - 1) < 0.002:
        return True                            # US tons read as tonnes: 9% less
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
    verdict, why, final = None, "the number is not on the page", False
    around = " ".join(lines[max(0, out.line - 2): out.line + 3]) if out.line is not None else ""
    if table:
        said = " ".join(parts[:-1])
        verdict, why = row_verdict(said, raw, parts[-1], around)
        if verdict and line_row and (other := beside_another(line_row[0], said)):
            verdict, why = None, f"on the page this number stands beside \"{other}\""
    elif line_row:
        label = line_row[0]
        joined = bool(out.line) and re.match(r"\W*[a-z]", label) and not _figures(lines[out.line - 1].replace("100%", "")) and not re.search(r"[A-Za-z]{3}", lines[out.line].partition(raw)[2])
        if joined:
            label = f"{lines[out.line - 1].strip()} {label}"          # "Data centers matched with 100% | renewable electricity 12%"
        verdict, why = row_verdict(f"{label} {line_row[2]}", raw, " ".join(line_row[1]), around)
        final = bool(joined) and verdict is None and is_final(why)
    if table:
        final = is_final(why) or len(parts[-1].split()) > 1
    if verdict is None and out.line is not None and not final:
        text = "\n".join(lines[max(0, out.line - 4): out.line + 5])
        first = sum(len(x) + 1 for x in lines[max(0, out.line - 4): out.line])
        number = re.sub(r"[%\s*~]+$|^[~\s]+", "", raw)
        at = text.find(number, first) if number else -1
        if at >= 0:
            verdict, why2 = sentence_verdict(text, at, at + len(number))
            why = why2 if not table or verdict else why
    if verdict and out.line is not None:
        if page_number(lines, out.line, raw.rstrip("% "), "energy"):
            verdict, why = None, "the number of a page"
        elif (plans := under_plans(lines, out.line, years_in)):
            verdict, why = None, f"a plan, not what was reached: it stands under \"{plans}\""
    out.metric = verdict
    out.label = "total" if verdict else "part"
    if not verdict:
        out.why["label"] = why or ""
    printed = " ".join([*parts[:-1], str(row.get("raw_unit") or "") if not table else "", raw, lines[out.line] if out.line is not None else ""])
    out.unit = ROW if re.search(r"%|percent|per\s+cent", printed, re.I) else NONE


_ABLED = re.compile(r"differently\s+abled", re.I)


_SHIFTED_PPP = re.compile(r"DGMXVWHG|3XUFKDVLQJ|3DULW\\?\\?")          # "adjusted", "Purchasing", "Parity", every letter 29 places too early


_ANNUAL = re.compile(r"\b(?:annual|integrated)\s+(?:integrated\s+)?report\s*(?:FY\s*)?((?:19|20)\d\d)\s*[-–/]\s*((?:20)?\d\d)(?!\d)", re.I)


def _look_at_denominator(out: Look, row: dict, lines: list[str], page_text: str, raw: str, doc_year: int | None) -> None:
    """Turnover and headcount of BRSR Section A, read again with today's rules on the page's text. Both are the report's
    own year's (or the date's the sentence gives)."""
    out.unit = ROW
    year = int(row["fiscal_year"])
    out.year, out.firm = COVER if doc_year == year else NEARBY, True
    if len(said := {int(m.group(1)) + 1 for m in _ANNUAL.finditer(page_text) if (int(m.group(1)) + 1) % 100 == int(m.group(2)[-2:])}) == 1 and said != {year}:
        # "Annual Report 2022-23" at the foot of a page filed under 2022.
        out.year, out.firm, out.fiscal_year, out.counted = CONFLICT, False, next(iter(said)), True
        out.why["year"] = f"the page is of the annual report for {out.fiscal_year}"
    if row["metric"] == "revenue":
        hit = read_turnover(page_text)
        if hit is None:
            out.label, out.why["label"] = "part", "the page has no statement of turnover that can be read with certainty"
        elif abs(hit[0] - float(row["value"])) > 0.01 * abs(hit[0]):
            out.label, out.why["label"] = "part", f"the statement of turnover on the page reads {hit[0]:,.1f} crore"
        else:
            out.label = "total"
        return
    out.label = "total"
    if out.line is None:
        return
    # The form asks for headcount twice in the same words: for everybody, then for "differently abled employees" only.
    for line in reversed(lines[max(0, out.line - 16): out.line + 1]):
        if _ABLED.search(line):
            if not re.search(r"includ\w*\s+differently\s+abled", line, re.I):
                out.label, out.why["label"] = "part", "the number of differently abled employees"
            return


_ONE_SOURCE_TITLE = re.compile(r"\b(?:mobile|stationary)\s+(?:sources?|combustion)\b|\bfugitive\b|\b(?:vehicle|car)\s+fleet\b|\bbusiness\s+travel\b", re.I)


def _printed_as_said(unit: str, page_text: str) -> bool:
    squeeze = lambda t: re.sub(r"[^a-z0-9%]", "", t.replace("₂", "2").replace("³", "3").lower())  # noqa: E731
    return squeeze(unit) in squeeze(page_text)


_ANY_YEAR = re.compile(r"(?<![\d.,])(?:19|20)\d\d(?![\d.,]\d)|\bF\.?Y\.?\s?'?\d\d")


def starts_without_years(page_text: str, raw: str) -> bool:
    """No year stands above this figure on its page: its table may have begun on the page before."""
    at = page_text.find(raw) if raw else -1
    return at >= 0 and not _ANY_YEAR.search(page_text[:at])


def table_left_open(before: str) -> list[str]:
    """The end of a page whose last table has not ended, from its heading of years down: the rows under that heading print
    one figure for each year, to the last of them. Empty when the page ends in something else."""
    lines = clean(before).split("\n")
    top = next((u for u in range(len(lines) - 1, max(-1, len(lines) - 40), -1) if runs(lines[u])), None)
    if top is None or len(found := runs(lines[top])) != 1 or None in found[0]:
        return []
    counts = [n for line in lines[top + 1:] if len(line.split()) >= 3 and (n := _figures(line))]
    return lines[top:] if counts and all(n == len(found[0]) for n in counts[-3:]) else []


def look(row: dict, page_text: str, *, before: str | None = None, **context) -> Look:
    """_look, and for a table that began on the page before (`before` is that page's text), the year from its heading there."""
    out = _look(row, page_text, **context)
    raw = clean(str(row.get("raw_value") or "")).strip()
    if not before or out.line is None or out.firm or out.year in (CONFLICT, NEARBY) or not starts_without_years(clean(page_text), raw) or not (head := table_left_open(before)):
        return out
    joined = _look(row, "\n".join([*head, page_text]), **context)
    if joined.firm and joined.year == HEADING and joined.fiscal_year is None:
        why = {k: v for k, v in out.why.items() if k != "year"}
        return replace(out, year=HEADING, firm=True, counted=joined.counted, seen="page before", newest=joined.newest, why=why)
    return out


def _look(row: dict, page_text: str, *, company: str | None = None, aliases: list[str] | None = None, doc_year: int | None = None, style: str | None = None) -> Look:
    """Ask the three questions of one stored figure. `row` has metric, fiscal_year, value, raw_value, raw_unit, quote,
    method and period_label; `style` is how the report prints numbers ("us" or "eu") when that is known."""
    metric, quote, raw = row["metric"], clean(row.get("quote") or ""), clean(str(row.get("raw_value") or "")).strip()
    page_text = clean(page_text)
    family = METRICS[metric].family if metric in METRICS else ""
    out = Look()
    kind = METRICS[metric].kind if metric in METRICS else ""
    if (family not in ("ghg", "energy", "water", "waste") and metric not in SHARES and kind not in ("intensity", "denominator")) or not raw or row.get("value") is None:
        return out
    lines = page_text.split("\n")
    out.line = find_row(lines, quote, raw)
    table = row.get("method") in ("table", "table+llm") and " | " in quote
    parts = quote.split(" | ")
    if kind == "denominator":
        _look_at_denominator(out, row, lines, page_text, raw, doc_year)
        return out
    if kind == "intensity":               # its label and unit are read by their own strict rule (units.ratio_unit); its column is not
        line_row = row_in_line(lines[out.line], raw) if out.line is not None else None
        out.label, out.unit = "total", ROW
        if out.line is not None and _SHIFTED_PPP.search(" ".join(lines[max(0, out.line - 1): out.line + 2])):
            out.label, out.why["label"] = "part", "adjusted for purchasing power parity"
        spot = _stand(lines, out.line, raw, table, parts, line_row, int(row["fiscal_year"])) if out.line is not None else None
        if spot and spot.kind == "parts":
            out.whole, out.why["whole"] = False, spot.why
        _look_at_year(out, row, lines, page_text, raw, table, parts, line_row, doc_year)
        return out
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
    if not table and line_row and _BARE_TOTAL.match(line_row[0]) and _OF_METRIC.get(metric) and out.line is not None:
        for u in range(out.line - 1, max(-1, out.line - 18), -1):
            words = _YEARISH.sub(" ", lines[u])
            if scopes_in(words) and not _figures(words) and not re.match(r"\s*\(", words):
                if scopes_in(words) == _OF_METRIC[metric] and len(words.split()) <= 12:
                    label = f"Total {' '.join(re.sub(r'[*†‡]+', ' ', words).split())}"        # "Scope 3 GHG Emissions (million tonnes) 2020 2021 | ... | Total 7.4 8.1"
                break
    if label:
        said = f"{label} {unit_cell}" if table else label
        out.left = left_over(said, metric, company, aliases)
        if out.line is not None and not _brackets_match(label):
            whole = whole_label(lines, out.line, label)
            said = f"{whole} {unit_cell}" if table else whole
            if whole != label and scopes_in(whole) - _OF_METRIC.get(metric, scopes_in(whole)):
                out.why["scopes"] = f"the label goes on: \"{whole[-60:]}\""
        wants = _OF_METRIC.get(metric)
        beside = scopes_in(_own_words(line_row[0], label)) if line_row else set()
        after = scope_after(lines, out.line, raw) if wants and not table and out.line is not None and raw in lines[out.line] else None
        if after:
            beside = {after[0]}           # the words behind the number name it, not those before
            out.why.pop("scopes", None)
        if wants and beside and (beside - wants or not beside & wants or (table and len(wants) == 2 and beside != wants and (_ends_there(lines, out.line, line_row[0]) or _ONE_SCOPE_WHOLE.search(line_row[0])))):
            out.why["scopes"] = f"the line it stands on is about Scope {' and '.join(map(str, sorted(beside)))}"
        if wants and len(wants) == 2 and (one := _THEN_ONE_SCOPE.search(label)):
            out.why["scopes"] = f"the row itself is \"{one.group(0)[-40:].strip()}\": Scope {one.group('n')} alone"
        if wants and 1 not in wants and out.line and not after and (cut := _SCOPE_1_AND.search(lines[out.line - 1])):
            out.why["scopes"] = f"the label begins on the line above: \"{cut.group(0).strip()}\""          # "GHG Emissions - Total Scope 1 and | 70,660 50,409 48,454 Scope 2 (Market-Based)" (FIS)
        if wants and not beside and out.line is not None and (under := scope_below(lines, out.line)) and under != wants:
            out.why["scopes"] = f"the words under it say Scope {' and '.join(map(str, sorted(under)))}"
        if wants and _SCOPES_GO_ON.search(label) and (first := re.match(r"\s*([1-3])(?=\s)", parts[-1] if table else "")) and int(first.group(1)) not in wants:
            out.why["scopes"] = f"the label goes on: \"{label[-40:]} {first.group(1)}\""          # "Total emissions: Scope 1, 2 (market) and | 3 109,926 818,802" (JPMorgan Chase)
        says = contradiction(said, metric) or changed_by(label) or out.why.pop("scopes", None) or (stands_under(lines, out.line, label, metric, page_text) if out.line is not None else None)
        if not says and out.line is not None and (hit := note_of_part(lines, out.line, raw, metric, f"{line_row[0]} {line_row[2]}" if line_row else "")):
            says = f"a part: \"{hit}\""
        if not says and wants and line_row and out.line is not None and not after:
            says = total_of_another_scope(lines, out.line, line_row[0], wants) or block_of_another_scope(lines, out.line, line_row[0], wants)
        if not says and line_row and out.line is not None:
            own = line_row[0]
            says = (one_gas(lines, out.line, own) if family == "ghg" and not re.search(r"\btotal\s+(?:ghg|greenhouse)", label, re.I) else None) or \
                   (f"a part: its block is titled \"{hit}\"" if (hit := block_title(lines, out.line, f"{own} {label}", family)) else None) or \
                   (f"one country: the table's total is \"{hit}\"" if (hit := total_of_a_place(lines, out.line)) else None) or \
                   (f"the head office: the table is titled \"{hit}\"" if (hit := page_of_an_office(lines, out.line)) else None)
        if not says and wants and out.line is not None and not re.search(r"\breduc", label, re.I) and (hit := of_reductions(lines, out.line, raw)):
            says = f"by how much it fell, not how much it was: \"{hit}\""
        if not says and family in ("ghg", "energy", "water", "waste") and (hit := of_the_office_only(lines, int(row["fiscal_year"]), out.line)):
            says = f"the head office only: \"{hit}\""
        if not says and out.line is not None and (hit := leaves_out(lines, out.line)):
            says = f"a part: the label goes on with \"{hit}\""
        if not says and out.line is not None and page_number(lines, out.line, raw, family):
            says = "the number of a page: the column in front of the figures says where to read about them"
        if not says and not table and out.line is not None:
            told = " ".join([*lines[max(0, out.line - 2): out.line], lines[out.line].partition(raw)[0]])
            sentence = " ".join(re.split(r"(?<=[a-z0-9)%])[.;]\s+(?=[A-Z])", told)[-1].split()[-45:])
            if _PART_OF.search(told):
                says = "what the sentence says is a share of the total, not the total"
            elif _AVOIDED.search(sentence):
                says = "what was avoided, not what was emitted"
            elif family in ("ghg", "energy", "water", "waste") and (hit := _MAIN_SITES.search(sentence) or _MAIN_SITES.search(" ".join(told.split()[-60:]))):
                says = f"a part: \"{hit.group(0)}\""
            elif family in ("ghg", "energy", "water", "waste"):
                behind = re.split(r"(?<=[a-z0-9)%])[.;]\s+(?=[A-Z])", " ".join([lines[out.line].partition(raw)[2], *lines[out.line + 1: out.line + 3]]))[0]
                if not _figures(" ".join(behind.split()[:10])) and (hit := _AT_THE_OFFICE.search(" ".join(behind.split()[:18])) or _AT_THE_OFFICE.search(sentence)):
                    says = f"the head office only: \"{hit.group(0)}\""
        if not says and out.line is not None and (hit := less_than_the_group(lines, out.line, label, raw)):
            says = f"less than the group's total beside it ({hit:,.10g})"
        if not says and out.line is not None and (hit := in_ratios(lines, out.line) or (family == "ghg" and under_a_ratio(lines, out.line))):
            says = f"an intensity: the table is in \"{hit[:60]}\""
        if not says and out.line is not None and (hit := share_below(lines, out.line)):
            says = f"one of the parts: the page prints it as {hit}"
        if not says and metric in _OTHER_WATER and _OTHER_WATER[metric][0].search(label) and not _OTHER_WATER[metric][1].search(said) \
                and not any(raw in x and _OTHER_WATER[metric][1].search(x) for j, x in enumerate(lines) if j != out.line):      # often both are one number, in two rows
            says = _OTHER_WATER[metric][2]
        if not says and out.line is not None:
            says = told_after(lines, out.line, raw, line_row[0] if line_row else label, metric)
        if not says and wants and (hit := _REST.search(said)):
            says = f"a part: \"{hit.group(0)}\""
        if not says and wants and _FROM_SOURCE.match(label):
            says = "one source: its label begins with \"from\""
        if out.line is not None and raw in lines[out.line]:
            out.parts = parts_below(lines, out.line, raw)
        if says or is_part(label, metric):
            out.label = "part"
            out.why["label"] = says or "one source, place or business"
        elif table and line_row and (other := beside_another(line_row[0], said)) and not label_elsewhere(lines, out.line, raw, label, wants):
            out.label = "part"
            out.why["label"] = f"another row: on the page this number stands beside \"{other}\""
        elif out.left:
            out.label = "extra"
            out.why["label"] = "words not accounted for: " + ", ".join(out.left[:6])
        elif family == "energy" and re.search(r"\bhigh[\s-]+climate[\s-]+impact\b", said, re.I):
            out.label, out.left = "extra", ["high climate impact sectors"]
            out.why["label"] = "only its activities in sectors with a high climate impact, which may not be all of them"
        elif match_metric(label, page_text) is None and match_metric(f"{label} {unit_cell}", page_text) is None:
            out.label = "extra"
            out.why["label"] = "the label does not name this metric"
        elif metric == "ghg_scope3" and not _SAYS_SCOPE3.search(said):
            out.label = "extra"            # "Total value chain emissions" can include the company's own
            out.why["label"] = "the label does not say Scope 3"
        elif table and line_row and (name := name_before(lines[out.line], line_row[0], label, _name_words(company, aliases))):
            out.label = "extra"
            out.left = [name.lower()]
            out.why["label"] = f"on the page its row begins with \"{name}\""
        elif table and line_row and (word := word_beside(line_row[0], said)) and not label_elsewhere(lines, out.line, raw, label, wants):
            out.label = "extra"
            out.left = [word]
            out.why["label"] = f"on the page the number stands beside \"{word}\""
        else:
            out.label = "total"
        if out.label != "part" and out.line is not None:
            # A label printed over two lines ("Direct emissions of greenhouse | gases, ktonnes") is not repeated by its second half.
            beside = line_row[0] if line_row and match_metric(line_row[0], page_text) else label
            n = repeats(lines, out.line, beside, raw, metric)
            if n and is_their_sum(lines, out.line, beside, raw, _name_words(company, aliases)):
                n = 0
            spot = _stand(lines, out.line, raw, table, parts, line_row, int(row["fiscal_year"]))
            known = _name_words(company, aliases)
            part = (title_of_part(lines, spot.line, known) or heading_of_another(lines[spot.line], known) or in_a_table_by_place(lines, spot.line, f"{beside} {label}") or one_of_the_titled_tables(lines, spot.line, beside, known)) if spot and spot.line is not None else None
            part = part or measured_in_a_place(lines, out.line, beside)
            if metric == "ghg_scope2" and two_methods(lines, out.line, _row_cells(lines, out.line, raw, table, parts, line_row)[0]):
                part = "market-based | location-based"
            like = rows_like(page_text, out.line, metric, raw) if not n else []
            if len(like) >= 3 and not (_WHOLE_COMPANY.search(beside) and not all(_WHOLE_COMPANY.search(x) for x in like)):
                n = len(like)
            mine = parse_number(raw, "us")
            if spot and spot.kind == "parts" and spot.pair and mine:
                if abs(spot.pair - mine) <= 0.005 * mine:
                    spot = replace(spot, kind="names")            # the same number for the parent and for the group: either way it is the company's
                elif spot.pair < mine and spot.line is not None and any(_ALL_OF_IT.search(x) for x in lines[max(0, spot.line - 2): min(out.line, spot.line + 3)] if not _figures(x)):
                    spot = replace(spot, kind="names")            # "All operations | UK only", and this is the larger
                elif spot.pair > 1.005 * mine and (spot.why.startswith("three") or metric not in ("ghg_scope2", "ghg_scope2_location", "ghg_scope2_market", "ghg_scope12_total")):
                    out.label, out.why["label"] = "part", (f"beside it, under the same year, the page prints {spot.pair:,.10g}: this is " +
                                                           ("one of the two parts that make it" if spot.why.startswith("three") else "the smaller of two columns, the parent company's or a part's"))
            why = (f"{n + 1} rows of the page carry this label with different numbers" if n else spot.why if spot and spot.kind == "parts" else
                   f"the table is headed \"{part}\"" if part else None)
            if why:
                out.whole = False
                out.why["whole"] = why
                if part and not n and _ONE_SOURCE_TITLE.search(part):
                    out.label, out.why["label"] = "part", f"one source: the table is headed \"{part}\""       # "TOTAL ENERGY CONSUMED" of the cars

        if out.label == "total" and out.line is not None and adds_to_a_total(lines, out.line, label, raw):
            out.label, out.why["label"] = "part", "one source: the table adds it to others in a larger total"
        if out.label == "total" and out.line is not None and (whole := whole_row_beside(page_text, out.line, metric, label, raw)):
            out.label, out.why["label"] = "part", f"one source: another row of the page prints {whole:,.10g} for all of them"
        if out.label == "total" and out.line is not None and (whole := total_beside(page_text, out.line, metric, line_row[0] if line_row else label, raw)):
            out.label, out.why["label"] = "part", f"a part: another row of the page prints {whole:,.10g} as the total"
        if out.label == "total" and out.line is not None and (longer := longer_label(page_text, out.line, metric, line_row[0] if line_row else label, raw)):
            out.label, out.why["label"] = "part", f"a part: the row \"{longer[0][-50:]}\" of the page prints {longer[1]:,.10g}"
        if out.label == "total" and out.line is not None and (other := electricity_beside_heat(page_text, out.line, metric, line_row[0] if line_row else label)):
            out.label, out.why["label"] = "part", f"electricity only: the page prints \"{other[-60:]}\" in another row"
        if out.label == "total" and family == "ghg" and out.line is not None and (only_carbon_dioxide(page_text, out.line, metric, said, raw) or only_carbon_dioxide(page_text, out.line, metric, label, raw)):
            out.label, out.why["label"] = "part", "carbon dioxide only: the page also prints all greenhouse gases"
        head = _stand(lines, out.line, raw, table, parts, line_row, int(row["fiscal_year"])) if out.line is not None else None
        if head and _INTENSITY_TITLE.search(head.title) and not an_amount_all_the_same(lines, head.line, unit_cell if table else "", family):
            out.label, out.why["label"] = "part", f"an intensity: the table is headed \"{' '.join(head.title.split()[-6:])}\""
        if head and out.label == "total" and _AVOIDED_TITLE.search(head.title):
            out.label, out.why["label"] = "part", "what was avoided, not what was emitted"         # "Greenhouse gas emissions avoided 2023 2022 | Scope 2 - electricity 70.3" (Banco BPM)
        alone = out.line is not None and len(_numbers(_row_cells(lines, out.line, raw, table, parts, line_row)[0])) == 1
        if out.label == "total" and alone and re.fullmatch(r"\(?\d{1,2}\)?", raw) and match_row_unit(unit_cell if table else str(row.get("raw_unit") or ""), family) is None:
            out.label = "extra"                # "all other indirect GHG emissions (Scope 3) | 18": the number of a note
            out.why["label"] = "a lone number of one or two digits with no unit of its own, which may be a note's"
        below = method_below(lines, out.line) or method_begins_the_next(lines, out.line) if metric.startswith("ghg_scope2") and out.line is not None else None
        if after and after[1] and metric.startswith("ghg_scope2"):
            out.metric = f"ghg_scope2_{after[1]}" if metric != f"ghg_scope2_{after[1]}" else None
        elif below:
            out.metric = f"ghg_scope2_{below}" if metric != f"ghg_scope2_{below}" else None
        elif metric.startswith("ghg_scope2") and out.line is not None and (stated := (method_word(label) if label.count("(") <= label.count(")") else None) or (method_word(unit_cell) if table and not re.search(r"\b(?:location|market)\b", label, re.I) else None)
                                                                           or method_in_the_rest(lines, out.line, label) or method_word(whole_label(lines, out.line, label)) or method_above(lines, out.line)):
            out.metric = f"ghg_scope2_{stated}" if metric != f"ghg_scope2_{stated}" else None
        elif metric in ("ghg_scope2_location", "ghg_scope2_market") and out.line is not None:
            near = " ".join([said, *lines[max(0, out.line - 5): out.line + 2], *(lines[max(0, head.line - 1): head.line + 2] if head and head.line is not None else [])]).lower()
            if metric.rsplit("_", 1)[1] not in near and not re.search(r"standort|marktbasiert|localis|localiz|marché|mercado|ubicac|mercato", near):
                out.metric = "ghg_scope2"      # a Scope 2 whose method is not printed

    # The unit: the row's own, else the nearest one stated above it.
    value = float(row["value"])
    style = style or page_style(page_text)
    numbers = {n for s in ((style,) if style else ("us", "eu")) if (n := parse_number(raw, s))}
    own = None
    told = str(row.get("raw_unit") or "")
    if row.get("method") == "llm" and told and not _printed_as_said(told, page_text):
        told = ""                          # the model's word for the unit counts only where the page prints it: "thousand tonnes" over a table in tonnes
    for text in ((unit_cell, label) if table else (told, label)):
        text = _AN_AMOUNT.sub(" ", text or "")
        if text and (u := match_row_unit(text, family)):
            own = _with_scale(text, u)
            break
    if family in ("ghg", "waste") and out.line is not None and (own is None or own.factor == 1.0) and (split := scale_over_two_lines(lines, out.line)):
        own = UnitMatch(split[0], METRICS[metric].unit, split[1])
    if family == "ghg" and out.line is not None and (own is None or own.factor == 1.0) and (whole_cell := unit_around(lines, out.line, family)):
        own = whole_cell
    if family == "ghg" and out.line is not None and own is None and (of_sum := unit_of_the_sum(lines, out.line, metric)):
        own = of_sum
    if not table and family == "energy" and out.line is not None and (more := re.match(r"\s*((?:million|billion|thousand)\s+[kMGT]Wh|(?:million|billion|thousand)\s+(?:GJ|TJ|gigajoules|megawatt[\s-]hours))\b", lines[out.line].partition(raw)[2], re.I)) and (u := match_unit(more.group(1), family)):
        own = _with_scale(more.group(1), u)           # "75.6 million MWh"
    if own is None and family in ("ghg", "waste") and (cut := _CUT_SCALE.search(label)) and (cut.group(2) or out.line is not None and any(re.match(r"\W*(?:t\b|tons?\b|tonnes?\b|tco)", x, re.I) for x in lines[out.line + 1: out.line + 4])):
        own = UnitMatch(_named_scale(cut.group(1))[0], METRICS[metric].unit, _named_scale(cut.group(1))[1])       # "emissions (million metric | tons of CO2e)"
    if family == "energy" and out.line is not None and (told := told_in_brackets(lines, out.line, numbers)):
        own = told
        if not any(abs(value - n * told.factor) <= 0.011 * n * told.factor for n in numbers):
            out.value, out.near = round(next(iter(numbers)) * told.factor, 4), True
    where, unit, at = (ROW, own, out.line) if own else (NONE, None, None)
    if own is None and out.line is not None:
        above = unit_above(lines, out.line, family)
        if (above is None or above[0] == SIBLING) and (note := said_in_a_note(lines, family)):
            where, unit, at = CAPTION, *note
        elif above:
            where, unit, at = above
        elif (u := unit_of_page(lines, family)):
            where, unit = PAGE, u
    if where == PAGE and family == "ghg" and unit.factor == 1.0 and numbers and max(numbers) < 10_000:
        # Tonnes are named somewhere else on the page. A total this short is as likely in thousands (Fresenius: "Scope 1 537").
        where, unit = NONE, None
        out.why["unit"] = "the page names tonnes only elsewhere, and a number this short may be in thousands"
    if family == "ghg" and unit is not None and unit.factor == 1.0 and numbers and max(numbers) < 1_000 and "." in raw and at is not None \
            and re.search(r"\bmt\s?-?[Cc][Oo]\s?2|\(\s*mt\s*\)", f"{unit_cell} {label} {lines[at]}") and not re.search(r"\bmetric\s+(?:tonnes?|tons?)", page_text, re.I) \
            and not any(f >= 5_000 for _, _, m, figures in _named_rows(page_text) if m.startswith("ghg_scope") for f in figures):
        out.why["unit"] = "\"mt\" is metric tonnes in some reports and million tonnes in others, and the number is short"
        where, unit = NONE, None
    if unit is not None and numbers:
        fits = lambda f: any(abs(value - n * f) <= 0.011 * n * f for n in numbers)  # noqa: E731
        # "Mt" is megatonnes in some reports and metric tonnes in others; either reading of it is accepted here.
        if len(numbers) == 2 and unit.factor >= 1000 and unit.label != "Mt (megatonnes)" and fits(unit.factor):
            out.unit = CONFLICT
            out.why["unit"] = f"\"{raw}\" can be read two ways, a thousand times apart"
        elif fits(unit.factor) or (unit.label == "Mt (megatonnes)" and fits(1.0)):
            out.unit = where
        elif where != ROW and not any(plausible_for(metric, n * unit.factor) and credible_total(metric, n * unit.factor) for n in numbers):
            out.unit = NONE            # "642,885" under another table's "in million t": that unit is not this row's
        else:
            out.unit = CONFLICT
            out.why["unit"] = f"{'its own unit' if where == ROW else 'the only unit on the page' if where == PAGE else 'the unit printed above it'} is \"{unit.label}\""
            if len(numbers) == 1 and where in (ROW, CAPTION, PAGE) and unit.label != "Mt (megatonnes)" and _lost_scale(row.get("raw_unit"), unit, where, value, next(iter(numbers)), family):
                out.value = round(next(iter(numbers)) * unit.factor, 4)
                heading = next((u for u in range(out.line - 1, max(-1, out.line - 41), -1) if len(set(years_in(lines[u]))) >= 2), None) if out.line is not None else None
                out.near = where == ROW or (where == CAPTION and (out.line - at <= 12 or (heading is not None and at >= heading - 3)))

    if out.unit == ROW and own is not None and out.line is not None and own.factor and (above := scaled_above(lines, out.line, family, own)):
        out.unit = CONFLICT
        out.why["unit"] = f"its label says \"{own.label}\", the heading of the table \"{above}\""
    if out.unit in (ROW, CAPTION, PAGE) and unit.label not in SCALED_LABELS and out.line is not None:
        head = _stand(lines, out.line, raw, table, parts, line_row, int(row["fiscal_year"]))
        if (scale := table_scale(lines, out.line, head.line if head else None)):
            out.unit, out.near = CONFLICT, True
            out.why["unit"] = f"the table is headed \"in {scale[1]}\""
            out.value = round(value * scale[0], 4)

    _look_at_year(out, row, lines, page_text, raw, table, parts, line_row, doc_year)
    return out


# Water taken in is not water used up. A row that names only the other one is not this figure (Accenture: "Total Water
# Consumption 1,442,861", also kept as its withdrawal).
_OTHER_WATER = {
    "water_withdrawal": (re.compile(r"\bconsum", re.I), re.compile(r"withdr|intake|abstract|drawn|extract|captur|purchas|suppl|procur|sourc", re.I), "water used up, not water taken in: the row says consumption"),
    "water_consumption": (re.compile(r"withdr|\bintake|abstraction", re.I), re.compile(r"\bconsum|\buse[ds]?\b|\busage\b", re.I), "water taken in, not water used up: the row says withdrawal"),
}
def an_amount_all_the_same(lines: list[str], head: int | None, unit_cell: str, family: str) -> bool:
    """A row under a title that says "intensity" is an amount when its own unit is one ("Energy Intensity | Total energy
    consumption within the organization TJ 404,916"), or when the title belongs to the next column: the line above it
    carries the same years under a unit of its own ("Market-based (in metric tons CO2e) 2017 2018 2019 | GHG intensity per
    2017 2018 2019")."""
    if unit_cell and not re.search(r"/|\bper\b", unit_cell, re.I) and (u := match_row_unit(unit_cell, family)) is not None and family == "energy" and u.factor:
        return True
    if not head:
        return False
    years = years_in(lines[head])
    return any(len(years) >= 2 and years_in(x)[:len(years)] == years[:len(years_in(x))] and len(years_in(x)) >= 2 and match_row_unit(x, family) is not None and not re.search(r"intensit|/|\bper\b", x, re.I)
               for x in lines[max(0, head - 2): head])


_BRACKETED = re.compile(r"\(\s*(\d[\d,.]*\d)\s*([A-Za-z]{2,12})\s*\)")


def told_in_brackets(lines: list[str], i: int, numbers: set[float]) -> UnitMatch | None:
    """The unit of a row that repeats its figures in brackets in another one: "Total energy consumed 99,17,801 1,02,85,562"
    over "(3,57,04,083.6 MJ) (3,70,28,023.2 MJ)" is 9,917,801 kWh (Aegis Logistics). The only unit on the page is not the row's."""
    for line in lines[i: i + 2]:
        for m in _BRACKETED.finditer(line):
            unit, there = match_row_unit(m.group(2), "energy"), parse_number(m.group(1), "us")
            if unit is None or not there:
                continue
            for n in numbers:
                if n and (f := next((f for f in (3.6, 3600.0, 0.0036, 1000.0, 0.001, 277.7778, 0.2777778) if abs(there / n / f - 1) <= 0.004), None)):
                    return UnitMatch(unit.factor * f, "MWh", f"the unit that gives the {m.group(2)} in brackets beside it")
    return None


def _row_cells(lines: list[str], i: int, raw: str, table: bool, parts: list[str], line_row) -> tuple[list[str], list[int]]:
    """The row's value cells without footnote marks, and where the figure stands among them."""
    cells = _join_spaced(_cells(parts[-1]), raw) if table else line_row[1] if line_row else [m.group(0) for m in _NUM.finditer(lines[i])]
    bare = [_MARKS.sub("", c) for c in join_percent(cells)]
    want = _MARKS.sub("", raw).replace(" %", "%")
    return bare, [k for k, c in enumerate(bare) if c == want or c.rstrip("%") == want.rstrip("%")]


def _stand(lines: list[str], i: int, raw: str, table: bool, parts: list[str], line_row, year: int) -> Place | None:
    """Where the figure stands under the heading above its row (columns.py); the best answer when it is printed twice."""
    cells, spots = _row_cells(lines, i, raw, table, parts, line_row)
    found = [place(lines, i, cells, k, year, elsewhere=len(line_row[1]) if line_row else None) for k in spots]
    if table and line_row and len(line_row[1]) > len(cells) and not any(p.kind in ("exact", "agrees") for p in found):
        # The reader kept "7,510,000" of a row that prints "7,510,000 8,190,000 8,370,000 -8.30" on the page.
        full, at = _row_cells(lines, i, raw, False, parts, line_row)
        found = [p for k in at if (p := place(lines, i, full, k, year)).kind in ("exact", "agrees")] + found
    return next((p for p in found if p.kind in ("exact", "agrees") and p.year == year), found[0] if found else None)


# "GRI 302: Energy 2016", "ISO 14001:2015": the year of a standard.
_STANDARD = re.compile(r"\b(?:GRI|ISO|SASB|ESRS|IFRS|HKEX|AA1000\w*|ISAE|SBTi?|EU)\b[^\n]{0,60}?\b(?:19|20)\d\d\b", re.I)
_YEAR_BEFORE = re.compile(r"(?<![\d.,/-])((?:19|20)\d\d)(?:\)?\s*[:=]\s*|(?<=\(\d{4})\s*[-–—]\s*)$")
_YEAR_OF_THE_NEXT = re.compile(r"^[^\d(]{0,40}\(\s*(?:in\s+)?((?:19|20)\d\d)\s*[-–—:=]\s*\d")          # "157,784 tonnes (2021 – 138,280 tonnes)"
_ROW_YEAR = re.compile(r"^\W*(?:FY\s?'?)?((?:19|20)\d\d)\s+(?=[A-Za-z])")


# "15% of total consumption (compared to 8.8% at the end of 2020)", "up from 12,300 t in 2019": the year of the other figure.
_COMPARED = re.compile(
    r"\b(?:compar\w+\s+(?:to|with)|versus|vs\.?|against|(?:up|down|increase|decrease|reduction|improvement)\s+from|relative\s+to|than)\s+(?:the\s+|about\s+|around\s+|approximately\s+|only\s+|just\s+|a\s+|our\s+|its\s+)*"
    r"(?:[~≈<>]?\d[\d.,]*\s*(?:%|per\s?cent)?(?:\s+[A-Za-z0-9₂]+){0,5}?\s+)?(?:(?:in|at|by|for|as\s+of|during)\s+)?(?:the\s+)?(?:(?:end|beginning|start|close|levels?|figures?|results?|value)\s+(?:of|in|for)\s+)?"
    r"(?:the\s+)?(?:(?:fiscal|financial|calendar|reporting|previous|prior|base(?:line)?)\s+)*(?:year\s+)?(?:FY\s*'?)?(?:19|20)\d\d\b", re.I)
_REPORT_NAME = r"(?:reports?|review|fact\s*(?:book|sheet)|data\s*(?:book|pack|supplement)|accounts|yearbook|supplement|addendum|csr|esg)"
_NAMED_AFTER = re.compile(rf"\b(?:19|20)\d\d(?:\s*[-–/]\s*(?:20)?\d\d)?\b[^\d\n]{{0,70}}\b{_REPORT_NAME}\b|\b{_REPORT_NAME}\b[^\d\n]{{0,40}}\b(?:19|20)\d\d\b", re.I)


def is_title_of_report(lines: list[str], u: int) -> bool:
    """"3M 2024 Global Impact Report 127", "Sustainability Report 2023 | 45": the running head or foot of a page. It
    names the report, whose figures may end in the year before."""
    printed = [k for k, x in enumerate(lines) if x.strip()]
    if u not in (*printed[:3], *printed[-3:]) or not _NAMED_AFTER.search(lines[u]):
        return False
    return len({int(m) for m in re.findall(r"(?<!\d)(?:19|20)\d\d(?!\d)", lines[u])}) == 1 or bool(re.search(r"\b(?:19|20)\d\d\s*[-–/]\s*(?:20)?\d\d\b", lines[u]))


_CURRENT = re.compile(r"\b(?:current|this|reporting)\s+(?:financial\s+|fiscal\s+|reporting\s+)?(?:year|period)|\bCY\b|\bcurrent\b", re.I)
_PREVIOUS = re.compile(r"\b(?:previous|prior|preceding|last|comparative)\s+(?:financial\s+|fiscal\s+|reporting\s+)?(?:year|period)|\bPY\b|\bprevious\b", re.I)


def under_relative_years(lines: list[str], i: int, reach: int = REACH) -> bool:
    """A heading above the row says "Current year | Previous year". A sentence that compares with the prior year is none."""
    for u in range(i, max(-1, i - reach), -1):
        if _PREVIOUS.search(lines[u]):
            near = " ".join(lines[max(0, u - 2): u + 3])
            if _CURRENT.search(near) and not re.search(r"\b(?:compar(?:ing|ed)|versus|than|against)\b", lines[u], re.I):
                return True
    return False


_AIMED = re.compile(r"\btargets?\b|\bmilestones?\b|\bgoals?\b|\b20(?:2[89]|[345]\d)\b", re.I)
_NOT_YET = re.compile(r"\bplan(?:ned)?\b|\bforecasts?\b|\bbudget|\bexpected\b|\boutlook\b|\bprojected\b|\bestimate[ds]?\b", re.I)       # "2013 2014 2015 2016 (Plan)"


def _look_at_year(out: Look, row: dict, lines: list[str], page_text: str, raw: str, table: bool, parts: list[str], line_row, doc_year: int | None) -> None:
    """The year: the heading over this column, counted."""
    label_of_year = str(row.get("period_label") or "")
    guessed = bool(re.search(r"inferred|report\s+year", label_of_year, re.I))
    relative = bool(re.search(r"^(?:current|previous)\s+year$", label_of_year.strip(), re.I))
    named_by_label = bool(label_of_year) and str(int(row["fiscal_year"]))[2:] in label_of_year
    year = int(row["fiscal_year"])
    if out.line is None:
        out.year, out.seen = INFERRED if guessed else RELATIVE if relative else HEADING if table and named_by_label else CLAIMED, "nowhere"
        return
    cells, spots = _row_cells(lines, out.line, raw, table, parts, line_row)
    total = adds_up(cells)
    spot = _stand(lines, out.line, raw, table, parts, line_row, year) if total is None else None
    if total is None and len(spots) == 1 and not (spot and spot.kind in ("exact", "share") and spot.year == year):
        spot = by_change(lines, out.line, cells, spots[0], year, doc_year) or spot
    printed_row, places = _row_cells(lines, out.line, raw, False, parts, line_row) if line_row else (cells, spots)          # the reader may have kept one cell of it
    if spot and spot.kind in ("exact", "agrees") and spot.line is not None:
        block = range(max(0, spot.line - 1), min(out.line, spot.line + 2))
        if not any(_AIMED.search(lines[u]) or _NOT_YET.search(lines[u]) for u in block):
            out.newest = max((y for y in years_in(lines[spot.line])), default=None)
    if spot and spot.kind in ("exact", "agrees") and spot.year == year and spot.line is not None and len(places) == 1 and (latest := latest_by_changes(lines, out.line, printed_row)) is not None:
        block = range(max(0, spot.line - 2), min(out.line, spot.line + 3))
        heads = {y for u in block if u == spot.line or len(lines[u].split()) <= 12 for y in years_in(lines[u]) if doc_year is None or y <= doc_year}
        aims = any(_AIMED.search(lines[u]) or any(y >= 2028 for y in years_in(lines[u])) for u in block)           # its changes may be those of a milestone
        if heads and not aims and (year == max(heads)) != (places[0] == latest):
            # "2021 | 2022 | 2022 after recalculation | 2023": 16,169 12,824 20,463 18,545 44.61% -9.38% (Eurobank).
            out.year, out.seen = CONFLICT, "change"
            out.why["year"] = f"the changes printed in its row say that {printed_row[latest]} is the latest year's figure"
            return
    row_year = _ROW_YEAR.match(lines[out.line])
    others = {m.group(1) for x in lines[max(0, out.line - 3): out.line + 4] if (m := _ROW_YEAR.match(x)) and x is not lines[out.line] and _figures(x)} if row_year else set()
    next_year = _YEAR_OF_THE_NEXT.match(lines[out.line].partition(raw)[2]) if not table and raw in lines[out.line] else None
    if row_year and others - {row_year.group(1)}:
        # "2023 Scope 2 8 296 | 2022 Scope 2 9 288": each row is a year.
        said, out.seen = int(row_year.group(1)), "row"
        out.year, out.firm = (HEADING, True) if said == year else (CONFLICT, False)
        if said != year:
            out.fiscal_year = said
            out.why["year"] = f"its row begins with {said}"
    elif next_year:
        said, out.seen = int(next_year.group(1)) + 1, "next"
        out.year, out.firm = (NEARBY, True) if said == year and doc_year in (None, year) else (CONFLICT, False)
        if out.year == CONFLICT:
            out.fiscal_year = said
            out.why["year"] = f"the year in the brackets after it, {said - 1}, is that of the next figure"
    elif total is not None and total not in spots:
        out.year = CONFLICT
        out.why["year"] = "the row adds up to its own total, so its columns are parts and not years"
    elif spot and spot.kind == "share" and row["metric"] not in SHARES:
        out.year = CONFLICT
        out.why["year"] = "it stands in the column of percentages, beside the amount"
    elif spot and spot.kind in ("exact", "agrees", "share"):
        out.seen = spot.kind
        if spot.year == year:
            out.year, out.firm = HEADING, True
        else:
            out.year, out.fiscal_year = CONFLICT, spot.year
            out.counted = spot.kind == "exact"
            out.why["year"] = f"the heading over this number says {spot.year}" if spot.year else spot.why or "it stands under a change or target column"
    elif relative:
        out.seen = "relative"
        out.year = RELATIVE if under_relative_years(lines, out.line) else CLAIMED
        out.firm = out.year == RELATIVE
        if out.year == CLAIMED:
            out.why["year"] = "no heading above it says current year and previous year"
    elif table and not guessed and not named_by_label:
        out.year = INFERRED
    elif table and not guessed and total is None:                # the table reader saw the heading over the column: is it there?
        next_to = spot is not None and spot.kind == "other" and spot.line is None        # a heading with one year right above, and it is another year
        block = [] if next_to else lines[max(0, (spot.line - 2) if spot and spot.line is not None else out.line - REACH): out.line + 1]
        if (spot and spot.kind in ("names", "parts")) or any(year in years_in(line) for line in block):
            out.year, out.seen = HEADING, "above"
            # "Standalone | Consolidated" over "2025 2024 2025 2024": which of the two it is stays the label's question (out.whole),
            # but as many years as figures were counted, and this one is the stored year.
            out.firm = spot is not None and spot.kind == "parts" and spot.year == year
        else:
            out.year = CLAIMED
            out.why["year"] = spot.why if spot and spot.why else f"{year} is not printed above it"
    else:
        # One figure, no columns to count: a year printed beside it or in the lines just above.
        line = lines[out.line]
        before, _, rest = line.partition(raw) if raw in line else (line, "", "")
        after = re.split(r"(?<![\w.,])\d{1,3}(?:[,.]\d{3})+|[.;]\s", _COMPARED.sub(" ", rest), maxsplit=1)[0]
        told = set(years_in(_BASE_YEAR.sub(" ", after)))                          # "26,682 metric tons of CO2e for CY22, 26,442 for CY21"
        beside = _YEAR_BEFORE.search(before)                  # "Global figure (Scope 1+2) 2018: 3,398,451"
        # The report's own name at the top of a page is no year for what stands below it (3M's "2024 Global Impact Report" ends in 2023).
        plain = lambda t: _BASE_YEAR.sub(" ", _SINCE.sub(" ", _STANDARD.sub(" ", _COMPARED.sub(" ", t.replace(raw, " ")))))  # noqa: E731
        own = [x if u == out.line or not is_title_of_report(lines, u) else "" for u, x in enumerate(lines)]
        named = set(years_in(plain(line))) or set(years_in(plain("\n".join(own[max(0, out.line - 6): out.line + 1]))))
        alone = (len(_numbers([c.rstrip("%") for c in cells])) == 1 and len(_numbers([c.rstrip("%") for c in printed_row])) <= 1) or total is not None
        out.seen = "beside" if beside and not table else "told" if len(told) == 1 and not table else "line" if year in years_in(plain(line)) else "block" if named == {year} else "page"
        if beside and not table:
            out.year = NEARBY if int(beside.group(1)) == year else CONFLICT
            out.firm = out.year == NEARBY
            if out.year == CONFLICT:
                out.fiscal_year = int(beside.group(1))
                out.why["year"] = f"the text before it says {out.fiscal_year}"
        elif len(told) == 1 and not table:
            out.year = NEARBY if told == {year} else CONFLICT
            out.firm = out.year == NEARBY
            if told != {year}:
                out.fiscal_year = next(iter(told))
                out.why["year"] = f"the text after it says {out.fiscal_year}"
        elif named == {year} and (doc_year is None or doc_year - 3 <= year <= doc_year):
            out.year = NEARBY
            # On its own line, or the only year near it and the report's own as well.
            out.firm = year in years_in(plain(line)) or doc_year == year
        elif not named and alone and doc_year == year:
            # The only figure of its row, with no year near it: the report's year, if the page or the report's tables say so.
            printed = {y for x in own for y in years_in(plain(x))}
            later = {y for y in printed if year < y < 2028}
            if year not in printed and later:
                out.year = CLAIMED
                out.why["year"] = f"the page speaks of {max(later)} and not of {year}"          # Fortum's "Financials 2024", kept under 2018
                return
            out.year = NEARBY if printed == {year} else REPORT if year in printed else COVER
            out.firm = out.year == NEARBY           # the page prints no other year at all
        elif named and year not in named and len(named) == 1:
            out.year, out.fiscal_year = CONFLICT, next(iter(named))
            out.why["year"] = f"the only year printed near it is {out.fiscal_year}"
        else:
            out.year = INFERRED if guessed or not named_by_label else CLAIMED
