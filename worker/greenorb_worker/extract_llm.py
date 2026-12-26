"""LLM extraction with deterministic grounding.

The model only *reads*; it never decides the final number. For every value it returns we
  - parse the value exactly as printed and convert units ourselves (units.py),
  - check that the number really appears on the cited page (or a neighbouring candidate page),
  - replace the model's quote with the actual text around the number.
Values that cannot be found in the PDF are kept for transparency but marked rejected.
"""
from __future__ import annotations

import logging
import re

from .llm import LLMClient, LLMUnavailable
from .metrics import METRICS, PAGE_KEYWORDS
from .numbers import NUM_IN_TEXT, parse_number
from .pdf import Document, Page
from .tables import Candidate
from .signals import _snippet
from .units import SCALED_LABELS, TOTAL_MIN, UnitMatch, credible_total, match_unit, plausible, plausible_for, scale_label

log = logging.getLogger(__name__)

SYSTEM = (
    "You extract environmental metrics from sustainability-report pages for an audit tool. "
    "Accuracy matters more than coverage: when unsure, leave a metric out. Respond with JSON only."
)

INSTRUCTIONS = """Extract ABSOLUTE company-wide totals for these metrics, for every reporting year shown:
- ghg_scope1: Scope 1 (direct) GHG emissions
- ghg_scope2_location / ghg_scope2_market: Scope 2 emissions by method; use ghg_scope2 if the method is not stated
- ghg_scope3: total Scope 3 emissions (not single categories)
- ghg_scope12_total: a reported Scope 1+2 total
- energy_total: total energy consumption
- energy_renewable_pct: share of ALL energy used that is renewable, in percent
- electricity_renewable_pct: share of the ELECTRICITY used that is renewable, in percent
- water_withdrawal, water_consumption: total volumes
- waste_generated: total waste generated

Rules:
1. Copy "value" EXACTLY as printed (keep commas/dots, e.g. "8,56,434" or "1.234,5"), and "unit" exactly as printed nearby (e.g. "Metric tonnes of CO2 equivalent", "GJ", "kL", "MMT CO2e").
2. Skip intensities/ratios (per revenue, per employee, per tonne), targets, baselines, % changes, avoided or offset emissions, and sub-categories.
3. "page" is the number in the === PAGE n === marker where the value is printed.
4. "fiscal_year" is the year the period ENDS (FY2023-24 -> 2024; FY23 -> 2023; calendar 2023 -> 2023). Put the printed column heading in "period_label".
5. "boundary": "consolidated" or "standalone" only if the table says so, otherwise null.
6. Values printed as "-", "NA" or "Nil" must be omitted.
7. Never calculate, convert or estimate anything.
8. Count the columns. The first figure of a row belongs to the first year of the heading, the second to the second. A dash is a year's cell too. A column headed "change", "target", "baseline" or "2022-2023" is not a year. A base year's column belongs to the base year, however far back it is.
9. "covers" is "company" only for the total of the whole company or group. It is "part" for one country, site, subsidiary, business, product, source, gas or category, for the head office alone, for areas of water stress, and for the parent company where the group stands beside it. Where a table has parts and their sum, the sum is the company's.
10. The scale counts as part of the unit: "thousand tonnes", "in '000", "kt", "million m3", "Lakh kL". It often stands in the table's title or heading. Copy it into "unit".
11. A joint row "Scope 1 and 2" is ghg_scope12_total, never Scope 1 or Scope 2 alone. "Location-based" or "market-based" can stand in the table's title, above the row or below it.
12. A number in a sentence about a reduction, a saving or what was avoided is not the total.

Return: {"metrics": [{"metric": "...", "fiscal_year": 2024, "period_label": "FY2023-24", "value": "...", "unit": "...", "covers": "company", "boundary": null, "page": 12}]}
"""


def score_pages(doc: Document) -> dict[str, list[tuple[float, int]]]:
    ranked: dict[str, list[tuple[float, int]]] = {fam: [] for fam in PAGE_KEYWORDS}
    for p in doc.pages:
        t = p.text.lower()
        if len(t) < 150:
            continue
        digits = len(re.findall(r"\d", t)) / max(1, len(t))
        for fam, kws in PAGE_KEYWORDS.items():
            hits = sum(len(re.findall(k, t)) for k in kws)
            if hits:
                ranked[fam].append((hits * (1 + 4 * digits), p.number))
    for fam in ranked:
        ranked[fam].sort(reverse=True)
    return ranked


def choose_pages(doc: Document, missing_families: set[str], *, ghg_pages: int = 5, other_pages: int = 2) -> list[int]:
    ranked = score_pages(doc)
    chosen: list[int] = [n for _, n in ranked["ghg"][:ghg_pages]]
    for fam in ("energy", "water", "waste"):
        if fam in missing_families:
            chosen += [n for _, n in ranked[fam][:other_pages] if n not in chosen]
    return sorted(set(chosen))


def _page_block(page: Page, limit: int) -> str:
    # Rows run across the whole page, which mixes the two columns of a two-column page; read those in column order.
    body = page.text if page.columns or not page.rows else page.table_text()
    return f"=== PAGE {page.number} ===\n{body[:limit]}"


def pack_pages(doc: Document, page_numbers: list[int], chars_per_call: int, max_calls: int, dropped: dict | None = None) -> list[str]:
    """Pages packed into prompts. `dropped` (if given) receives {"cut": [pages cut short], "left_out": [pages not sent]}."""
    batches: list[list[tuple[int, str]]] = []
    cur: list[tuple[int, str]] = []
    size = 0
    cut: list[int] = []
    for n in page_numbers:
        page = doc.page(n)
        if not page:
            continue
        block = _page_block(page, chars_per_call)
        body = page.text if page.columns or not page.rows else page.table_text()
        if len(body) > chars_per_call:
            cut.append(n)
        if cur and size + len(block) > chars_per_call:
            batches.append(cur)
            cur, size = [], 0
        cur.append((n, block))
        size += len(block) + 2
    if cur:
        batches.append(cur)
    if dropped is not None:
        dropped["cut"] = cut
        dropped["left_out"] = [n for batch in batches[max_calls:] for n, _ in batch]
    return ["\n\n".join(block for _, block in batch) for batch in batches[:max_calls]]


# What must stand beside a number for it to be this metric (the row's label, or the line above it).
_LABEL = {
    "ghg_scope1": r"scope\s*[-–]?\s*(?:1|i|one)\b|\bdirect\b(?!\s+and\s+indirect)",
    "ghg_scope2": r"scope\s*[-–]?\s*(?:2|ii|two)\b|\bindirect\b|purchased",
    "ghg_scope2_location": r"scope\s*[-–]?\s*(?:2|ii|two)\b|\bindirect\b|purchased|location",
    "ghg_scope2_market": r"scope\s*[-–]?\s*(?:2|ii|two)\b|\bindirect\b|purchased|market",
    "ghg_scope3": r"scope\s*[-–]?\s*(?:3|iii|three)\b|value[\s-]chain|other\s+indirect",
    "ghg_scope12_total": r"scope\s*[-–]?\s*(?:1|i)\b.{0,24}(?:2|ii)\b|\btotal\b",
    "energy_total": r"energy",
    "energy_renewable_pct": r"renewable",
    "electricity_renewable_pct": r"renewable|green\s+(?:electricity|power)",
    "water_withdrawal": r"withdraw",
    "water_consumption": r"consum",
    "waste_generated": r"waste",
}
_LABEL_RE = {k: re.compile(v, re.I) for k, v in _LABEL.items()}
_SCOPE_N = re.compile(r"scope\s*[-–]?\s*(1|2|3|iii|ii|i|one|two|three)\b", re.I)
_SCOPE_OF = {"1": 1, "i": 1, "one": 1, "2": 2, "ii": 2, "two": 2, "3": 3, "iii": 3, "three": 3}
_SCOPE_WANTED = {"ghg_scope1": {1}, "ghg_scope2": {2}, "ghg_scope2_location": {2}, "ghg_scope2_market": {2}, "ghg_scope3": {3}}


_S12_ROW = re.compile(r"scope\s*[-–]?\s*(?:1|i)\b\s*(?:and|&|\+|,|/)\s*(?:scope\s*)?[-–]?\s*(?:2|ii)\b", re.I)


def label_quality(metric: str, line: str, above: str = "") -> str:
    """How well the text around a number supports reading it as `metric`:
    "label" (its label is there), "wrong_label" (it is labelled as a different scope), or "bare".

    `line` is the number's own line or table row; `above` is the line or two before it, where a wrapped
    label starts. For the single scopes the nearest scope named decides, so the row above cannot lend its label."""
    wanted = _SCOPE_WANTED.get(metric)
    if wanted:
        for text in (line, above):
            if _S12_ROW.search(text):
                return "wrong_label"  # a combined Scope 1 + 2 row is neither scope alone
            scopes = [_SCOPE_OF[m.group(1).lower()] for m in _SCOPE_N.finditer(text)]
            if scopes:
                return "label" if scopes[-1] in wanted else "wrong_label"
            if _LABEL_RE[metric].search(text):
                return "label"
        return "bare"
    return "label" if _LABEL_RE[metric].search(f"{above} {line}") else "bare"


def _same_number(tok: str, value: float, locale: str) -> bool:
    """Is this printed token the value the model returned? Tried in both number conventions, never by digits alone
    ("12.34" is not "1,234")."""
    for loc in (locale, "eu" if locale == "us" else "us"):
        v = parse_number(tok, loc)
        if v is not None and abs(v - value) <= max(1e-9, abs(value) * 1e-6):
            return True
    return False


def _contexts(page: Page, raw: str, value: float, locale: str):
    """Every place the number is printed on the page: (its line, the lines above, snippet for the quote)."""
    text = page.text
    lines = text.split("\n")
    starts, pos = [], 0
    for ln in lines:
        starts.append(pos)
        pos += len(ln) + 1
    exact = re.compile(r"(?<![\d.,])" + re.escape(raw.strip()) + r"(?![\d])") if len(re.sub(r"\D", "", raw)) >= 2 else None
    spans = [m.span() for m in exact.finditer(text)] if exact else []
    spans += [m.span() for m in NUM_IN_TEXT.finditer(text) if _same_number(m.group(0), value, locale)]
    seen = set()
    for a, b in spans:
        if a in seen:
            continue
        seen.add(a)
        i = max(k for k, st in enumerate(starts) if st <= a)
        # The number's own line, and up to two lines above it where a wrapped label starts.
        yield lines[i][:420], " ".join(lines[max(0, i - 2): i])[-300:], _snippet(text, a, b, 100)
    # The same search over visual rows: page text read in columns can put a label far from its number.
    for i, row in enumerate(page.rows):
        if any(_same_number(c.text, value, locale) for c in row.cells):
            above = [r.text for r in page.rows[max(0, i - 2): i] if row.y - r.y < 30]
            yield row.text[:420], " ".join(above)[-300:], row.as_table_line()[:220]


def locate_value(doc: Document, raw: str, value: float, pages: list[int], locale: str, metric: str | None = None) -> tuple[int | None, str | None, str]:
    """Find where this number is printed, preferring `pages` in order and places where its label stands beside it.

    Returns (page, quote, quality). quality is "label", "bare" (printed, but no label beside it),
    "wrong_label" (printed only under another scope's label) or "missing"."""
    rank = {"label": 0, "bare": 1, "wrong_label": 2}
    best: tuple[int, int, str, str] | None = None  # (rank, page, quote, quality)
    for n in pages:
        page = doc.page(n)
        if not page:
            continue
        for line, above, snippet in _contexts(page, raw, value, locale):
            q = label_quality(metric, line, above) if metric in _LABEL_RE else "label"
            if best is None or rank[q] < best[0]:
                best = (rank[q], n, snippet, q)
            if q == "label":
                return n, snippet, q
    if best is None:
        return None, None, "missing"
    return best[1], best[2], best[3]


def extract_with_llm(
    llm: LLMClient,
    doc: Document,
    *,
    locale: str,
    missing_families: set[str],
    chars_per_call: int,
    max_calls: int,
    log_fn=None,
) -> tuple[list[Candidate], list[str]]:
    """Returns (candidates, notes)."""
    notes: list[str] = []
    if not llm.configured:
        return [], ["No LLM provider configured: table extraction only."]
    page_numbers = choose_pages(doc, missing_families)
    if not page_numbers:
        return [], ["No pages with emissions/energy/water keywords found for LLM review."]
    dropped: dict = {}
    batches = pack_pages(doc, page_numbers, chars_per_call, max_calls, dropped)
    if dropped.get("left_out"):
        notes.append(f"LLM call limit reached: pages {', '.join(map(str, dropped['left_out']))} were not sent.")
    if dropped.get("cut"):
        notes.append(f"Pages {', '.join(map(str, dropped['cut']))} were longer than one LLM call and were cut short.")
    out: list[Candidate] = []
    for idx, batch in enumerate(batches, 1):
        if log_fn:
            log_fn(f"LLM reading batch {idx}/{len(batches)} ({len(batch):,} chars)")
        try:
            data, provider = llm.chat_json(SYSTEM, f"{INSTRUCTIONS}\n\nPAGES:\n{batch}", max_tokens=2500)
        except LLMUnavailable as exc:
            notes.append(f"LLM unavailable: {exc}")
            break
        items = (data or {}).get("metrics") or []
        if not isinstance(items, list):
            continue
        batch_pages = [int(n) for n in re.findall(r"=== PAGE (\d+) ===", batch)]
        for it in items:
            cand = _to_candidate(it, doc, locale, batch_pages, provider)
            if cand:
                out.append(cand)
    return out, notes


def _to_candidate(it: dict, doc: Document, locale: str, batch_pages: list[int], provider: str) -> Candidate | None:
    if not isinstance(it, dict):
        return None
    metric = str(it.get("metric") or "").strip()
    if metric not in METRICS or METRICS[metric].kind in ("intensity", "denominator"):
        return None  # intensities come from the table reader only, where the ratio's unit is checked
    if str(it.get("covers") or "").lower().startswith("part"):
        return None  # one country's or one source's figure, by the model's own account
    mdef = METRICS[metric]
    raw = str(it.get("value") or "").strip()
    num = parse_number(raw, locale)
    if num is None or num < 0:
        return None
    try:
        year = int(it.get("fiscal_year"))
    except (TypeError, ValueError):
        return None
    if not 1990 <= year <= 2100:
        return None
    raw_unit = str(it.get("unit") or "").strip() or None
    notes = [f"Read by {provider}."]
    conf = 0.7
    if mdef.family == "pct":
        unit = UnitMatch(1.0, "%", "%")
    else:
        unit = match_unit(raw_unit, mdef.family)
        if unit is None:
            if mdef.family in ("energy", "water"):
                return None
            unit = UnitMatch(1.0, mdef.unit, f"assumed {mdef.unit}")
            notes.append(f"Unit '{raw_unit or '?'}' not recognised; assumed {mdef.unit}.")
            conf -= 0.2
    # "Thousand MT CO2e", "million GJ", "1,000 Gigajoules": the scale word is part of the unit the model copied.
    scale, scale_name = scale_label(raw_unit) if raw_unit and unit.label not in SCALED_LABELS and mdef.family != "pct" else (1.0, None)
    value = num * unit.factor * scale
    if scale_name:
        notes.append(f"Values are stated in {scale_name} {unit.label}; multiplied by {scale:,.0f}.")
    if not plausible(value, unit.canonical) or not plausible_for(metric, value):
        return None
    if not credible_total(metric, value) or (value == 0 and metric in TOTAL_MIN):
        return None
    try:
        cited = int(it.get("page"))
    except (TypeError, ValueError):
        cited = None
    order = ([cited] if cited else []) + [n for n in batch_pages if n != cited]
    page, snippet, quality = locate_value(doc, raw, num, order, locale, metric)
    grounded = quality in ("label", "bare")
    if quality == "missing":
        notes.append("Number not found on the cited page: possible hallucination, excluded.")
        conf = 0.15
    elif quality == "wrong_label":
        notes.append(f"On page {page} this number is printed under a different scope's label: excluded.")
        conf = 0.15
    else:
        if quality == "bare":
            notes.append(f"The number is printed on page {page}, but its label is not beside it: check the page.")
            conf = min(conf, 0.45)
        if cited and page != cited:
            notes.append(f"Model cited page {cited}; number found on page {page}.")
            conf -= 0.05
        label = re.sub(r"\s+", "", str(it.get("period_label") or "")).lower()
        found = doc.page(page)
        if len(label) >= 4 and found and label not in re.sub(r"\s+", "", found.text).lower() \
                and not re.search(r"current|previous|reporting\s+year", found.text, re.I):
            notes.append(f"The period '{it.get('period_label')}' is not printed on page {page}.")
            conf -= 0.1
    boundary = it.get("boundary")
    boundary = boundary.lower() if isinstance(boundary, str) and boundary.lower() in ("consolidated", "standalone") else None
    return Candidate(
        metric=metric,
        fiscal_year=year,
        period_label=str(it.get("period_label") or "")[:40] or None,
        value=round(value, 4),
        unit=unit.canonical,
        raw_value=raw[:60],
        raw_unit=(raw_unit or "")[:80] or None,
        page=page or cited or 0,
        quote=(snippet or str(it.get("quote") or ""))[:300],
        method="llm",
        confidence=round(conf, 2),
        grounded=grounded,
        boundary=boundary,
        unit_ambiguous=unit.ambiguous,
        notes=notes,
        status="extracted" if grounded else "rejected",
    )
