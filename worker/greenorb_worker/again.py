"""Reading a page again after a figure on it was refused.

The checks (evidence.py, audit.py) say why a figure cannot be shown: its column belongs to another year, its row is one
country's, no unit is in sight. Until December 2026 that was the end of it: the wrong figure was hidden, and the right one,
often printed a line further down, was never looked for. Here the page goes back to a language model together with the
reasons, and what the model lists then has to pass the same proof as everything else.

The model still never decides a figure. It points at a number; `proven` below looks that number up on the page and accepts
it only when the page itself shows that its row is the company's total, that its column is the year, and that its unit is
the one it was stored with. (Only a year may wait for a second, blind reader.) What passes is stored as a reading of its own, held like every new figure until the company's
other figures have been compared with it (db.audit_company). The refused reading stays held.

Used in three places:
  pipeline.analyse        a new report: the pages with doubtful readings are read again before anything is stored
  python -m ... second    the second reader's list often holds a total that was missed; it costs no further question
  python -m ... again     stored figures that are held, and that no other report makes up for
"""
from __future__ import annotations

import logging
import re

from .evidence import Look, look, page_style
from .llm import LLMClient, LLMUnavailable
from .metrics import HYPHENS, METRICS
from .numbers import parse_number
from .second import MEASURES, read_page, years_on
from .share import KEYS as SHARES
from .tables import Candidate
from .units import SCALED_LABELS, TOTAL_MIN, credible_total, match_row_unit, plausible, plausible_for, scale_label

log = logging.getLogger(__name__)
VERSION = 1                  # raise it to have held pages read again with a better question
MAX_LINES = 6                # a number printed on more lines of a page than this is too common to point at one row
CONFIDENCE = 0.85
UNSURE = 0.55


def why_not(k: Look) -> list[str]:
    """What the page leaves open about a figure, in words a reader can act on. Empty when the page proves it."""
    say = []
    if k.label != "total":
        say.append(f"its row is not the company's total ({k.why.get('label') or ', '.join(k.left[:5]) or 'its label could not be read'})")
    elif not k.whole:
        say.append(f"it may be one part of the company ({k.why.get('whole') or 'rows for parts stand beside it'})")
    if k.unit not in ("row", "caption", "page"):
        say.append(k.why.get("unit") or "no unit was found for it")
    if k.year not in ("heading", "nearby", "relative") or not k.firm:
        say.append(k.why.get("year") or "it may stand in another year's column")
    return say


def warning(row: dict, reasons: list[str]) -> str:
    label = MEASURES.get(row["metric"], row["metric"])
    return f"- \"{str(row.get('raw_value'))[:24]}\" was taken for the {label} of {row['fiscal_year']}. Refused: {'; '.join(reasons)[:260]}."


NOTES = """

An earlier reading of this page was refused. Do not repeat its mistakes, and do not list a refused figure again unless the page plainly contradicts the reason given:
{warnings}
Look for the right figures instead: the row that is the total of the whole company, under the right year. If the page does not print them, return an empty list."""


def _printed_on(page_text: str, raw: str) -> list[str]:
    """The lines of the page on which this number stands by itself, not inside a longer one."""
    spot = re.compile(r"(?<![\d.,])" + re.escape(raw) + r"(?![\d]|[.,]\d)")
    return [line for line in page_text.split("\n") if spot.search(line)]


def proven(figure: dict, page_text: str, *, page: int, by: str, company: str | None = None, aliases: list[str] | None = None,
           doc_year: int | None = None, before: str | None = None) -> Candidate | None:
    """The reading a listed figure becomes when the page proves it, else None.

    One question may stay open: the year, when the page prints it but its columns cannot be counted. Such a reading is less
    sure (UNSURE), is held, and waits like any other for a blind reader who was told nothing (second.py): two have to agree."""
    metric, year, raw = str(figure.get("measure") or ""), figure.get("year"), str(figure.get("value") or "").strip()
    if metric not in MEASURES or not isinstance(year, int) or figure.get("covers") != "company" or sum(ch.isdigit() for ch in raw) < 2:
        return None
    style = page_style(page_text) or "us"
    number = parse_number(raw, style)
    if number is None or number <= 0:
        return None
    mdef, unit = METRICS[metric], str(figure.get("unit") or "").strip() or None
    factor = 1.0
    if metric not in SHARES:
        u = match_row_unit(unit, mdef.family) if unit else None
        if u is not None:
            factor = u.factor if u.label in SCALED_LABELS else u.factor * scale_label(unit)[0]
    waits: Candidate | None = None
    lines = _printed_on(page_text, raw)
    if not lines or len(lines) > MAX_LINES:
        return None
    for line in dict.fromkeys(lines):
        row = {"metric": metric, "fiscal_year": year, "value": number * factor, "raw_value": raw, "raw_unit": unit, "quote": line.strip()[:300], "method": "llm", "period_label": None}
        k = look(row, page_text, before=before, company=company, aliases=aliases, doc_year=doc_year)
        if k.value is not None and unit is None:       # the model saw no unit, the page prints one: the page's counts
            row["value"] = k.value
            k = look(row, page_text, before=before, company=company, aliases=aliases, doc_year=doc_year)
        if k.label != "total" or not k.whole or k.unit not in ("row", "caption", "page") or k.year == "conflict" or k.value is not None or (k.fiscal_year or year) != year or (k.metric or metric) != metric:
            continue
        sure = k.proven and k.firm
        if not sure and year not in years_on(page_text):
            continue
        value = float(row["value"])
        if not plausible(value, mdef.unit) or not plausible_for(metric, value) or not credible_total(metric, value) or (value == 0 and metric in TOTAL_MIN):
            continue
        found = Candidate(metric=metric, fiscal_year=year, value=round(value, 4), unit=mdef.unit, raw_value=raw[:60], raw_unit=(unit or "")[:80] or None, page=page,
                         quote=row["quote"], method="llm", confidence=CONFIDENCE if sure else UNSURE, grounded=True, period_label=str(year),
                         notes=[f"Found when the page was read again by {by}; its row, year and unit are printed there." if sure else
                                 f"Found when the page was read again by {by}; its row and unit are printed there, its year waits for a second reader."])
        if sure:
            return found
        waits = waits or found
    return waits


def from_list(figures: list[dict], page_text: str, *, page: int, by: str, **context) -> list[Candidate]:
    """The proven readings among what a model listed for a page. Where it lists two numbers for one measure and year and
    the page seems to prove both, neither is taken: the page does not say which one counts."""
    found: dict[tuple[str, int], list[Candidate]] = {}
    for f in figures:
        if (c := proven(f, page_text, page=page, by=by, **context)):
            same = found.setdefault((c.metric, c.fiscal_year), [])
            if not any(abs(c.value - o.value) <= 0.005 * abs(o.value) for o in same):
                same.append(c)
    return [cs[0] for cs in found.values() if len(cs) == 1]


def read_with_reasons(client: LLMClient, name: str, page_text: str, doubted: list[tuple[dict, list[str]]]) -> tuple[list[dict], str]:
    """(what the model lists, which model) for a page, told which figures were refused and why."""
    rows = [r for r, _ in doubted]
    return read_page(client, name, page_text, rows, NOTES.format(warnings="\n".join(warning(r, why) for r, why in doubted[:8])))


def improve(candidates: list[Candidate], pages: dict[int, str], llm: LLMClient, *, company: str | None, aliases: list[str] | None = None,
            doc_year: int | None = None, max_pages: int = 3) -> tuple[list[Candidate], dict]:
    """The readings of a new report, after the pages with doubtful ones were read again.

    A page is asked about when a reading on it is not proven and nothing else in the report proves that measure and year.
    A doubtful reading that a proven one replaces is marked rejected, with the reason; every other one stays, and is held
    or confirmed by the checks like before. Returns (candidates, {"pages", "found", "replaced"})."""
    stats = {"pages": 0, "found": 0, "replaced": 0}
    texts = {n: t.translate(HYPHENS) for n, t in pages.items()}
    context = {"company": company, "aliases": aliases, "doc_year": doc_year}
    sure: set[tuple[str, int]] = set()
    doubts: list[tuple[Candidate, list[str]]] = []
    for c in candidates:
        if c.metric not in MEASURES or c.status == "rejected" or c.value is None or not c.page or c.page not in texts:
            continue
        row = {"metric": c.metric, "fiscal_year": c.fiscal_year, "value": c.value, "raw_value": c.raw_value, "raw_unit": c.raw_unit, "quote": c.quote, "method": c.method, "period_label": c.period_label}
        if (reasons := why_not(look(row, texts[c.page], before=texts.get(c.page - 1), **context))):
            doubts.append((c, reasons))
        else:
            sure.add((c.metric, c.fiscal_year))
    by_page: dict[int, list[tuple[Candidate, list[str]]]] = {}
    for c, reasons in doubts:
        if (c.metric, c.fiscal_year) not in sure:
            by_page.setdefault(c.page, []).append((c, reasons))
    # The newest years first: that is what a visitor sees.
    order = sorted(by_page, key=lambda n: (-max(c.fiscal_year for c, _ in by_page[n]), -len(by_page[n]), n))
    new: list[Candidate] = []
    for n in order[:max_pages]:
        doubted = [({"metric": c.metric, "fiscal_year": c.fiscal_year, "raw_value": c.raw_value}, why) for c, why in by_page[n]]
        try:
            figures, by = read_with_reasons(llm, company or "", texts[n], doubted)
        except LLMUnavailable as exc:
            log.info("Pages are not read again: %s", str(exc)[:120])
            break
        stats["pages"] += 1
        for c in from_list(figures, texts[n], page=n, by=by, before=texts.get(n - 1), **context):
            if (c.metric, c.fiscal_year) not in sure and not any(abs(c.value - o.value) <= 0.0001 * abs(c.value) for o, _ in doubts if (o.metric, o.fiscal_year, o.page) == (c.metric, c.fiscal_year, c.page)):
                sure.add((c.metric, c.fiscal_year))
                new.append(c)
    replaced = {(c.metric, c.fiscal_year): c for c in new if c.confidence >= CONFIDENCE}
    for c, reasons in doubts:
        better = replaced.get((c.metric, c.fiscal_year))
        if better is None:
            continue
        if abs(c.value - better.value) <= 0.005 * abs(better.value):
            continue                                  # the same figure, read off a clearer line: both are kept
        c.status = "rejected"
        c.notes = [*c.notes, f"Replaced when page {better.page} was read again: {'; '.join(reasons)[:200]}."]
        stats["replaced"] += 1
    stats["found"] = len(new)
    return [*candidates, *new], stats
