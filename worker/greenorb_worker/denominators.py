"""Revenue and headcount from BRSR Section A, each with the page it is printed on.

Only the two standard disclosures are read, because their wording is fixed by the BRSR format:
  - "Turnover (in Rs.)" in the CSR details (Section A, item 22 to 24 depending on the year),
  - "Total employees (D + E)" in the employees table (Section A, item 18 to 20).
Anything ambiguous is left out: a turnover with no scale word that is too small to be whole rupees,
or a headcount row whose first number is not a whole number.
"""
from __future__ import annotations

import re

from .numbers import NUM_IN_TEXT, parse_number
from .pdf import Document
from .signals import _snippet
from .tables import Candidate

_TURNOVER = re.compile(r"\bturnover\b\s*\(?\s*(?:in\s+)?(?:₹|rs\.?|inr|rupees?|`)?", re.I)
_CSR_CTX = re.compile(r"net\s*worth|corporate\s+social\s+responsibility|\bcsr\b", re.I)
_SCALE = [
    (re.compile(r"lakh\s+crores?", re.I), 1e5),
    (re.compile(r"\bcrores?\b|\bcr\b\.?", re.I), 1.0),
    (re.compile(r"\blakhs?\b|\blacs?\b", re.I), 0.01),
    (re.compile(r"\bbillions?\b|\bbn\b", re.I), 100.0),
    (re.compile(r"\bmillions?\b|\bmn\b", re.I), 0.1),
    (re.compile(r"\bthousands?\b", re.I), 1e-4),
]
_FOREIGN = re.compile(r"\$|\busd\b|€|\beur\b|£|\bgbp\b", re.I)
_EMPLOYEES = re.compile(r"total\s+employees\s*\(\s*d\s*\+\s*e\s*\)", re.I)


def read_turnover(text: str) -> tuple[float, str, int, int] | None:
    """(INR crore, printed value, start, end) for the first usable "Turnover (in Rs.)" statement in a page's text."""
    for m in _TURNOVER.finditer(text):
        if not _CSR_CTX.search(text[max(0, m.start() - 500): m.end() + 500]):
            continue  # "turnover" in running text (attrition, product turnover share) is not this disclosure
        window = text[m.start(): m.end() + 90].split("\n\n")[0]
        cut = re.search(r"net\s*worth", window, re.I)
        if cut:
            window = window[: cut.start()]
        if _FOREIGN.search(window):
            continue
        for n in NUM_IN_TEXT.finditer(window):
            raw = n.group(0)
            value = parse_number(raw)
            if value is None or value <= 0 or re.fullmatch(r"\(?\d{1,2}\)?", raw.strip()):
                continue  # item numbers such as "(ii)" or "23"
            per_crore = next((f for pat, f in _SCALE if pat.search(window)), None)
            if per_crore is None:
                if value < 1e7:
                    break  # no scale word and too small to be whole rupees: cannot tell lakh from crore
                per_crore = 1e-7
            crore = value * per_crore
            if 0.1 <= crore <= 2e6:
                return round(crore, 4), raw, m.start() + n.start(), m.start() + n.end()
            break
    return None


def extract_denominators(doc: Document, year: int | None) -> list[Candidate]:
    """Revenue (INR crore) and total employees for the report's own year."""
    out: list[Candidate] = []
    if year is None:
        return out
    for page in doc.pages[:60]:  # Section A opens the BRSR
        if not any(c.metric == "revenue" for c in out) and "urnover" in page.text:
            hit = read_turnover(page.text)
            if hit:
                crore, raw, a, b = hit
                out.append(Candidate("revenue", year, crore, "INR crore", raw, "rupees", page.number, _snippet(page.text, a, b, 90)[:300],
                                     confidence=0.8, notes=["BRSR Section A: turnover stated in the CSR details."]))
        if not any(c.metric == "employees_total" for c in out):
            for row in page.rows:
                if not _EMPLOYEES.search(row.text):
                    continue
                label_end = next((i for i, c in enumerate(row.cells) if _EMPLOYEES.search(c.text)), 0)
                tail = _EMPLOYEES.split(row.cells[label_end].text)[-1].split() + [c.text for c in row.cells[label_end + 1:]]
                first = next((t for t in tail if parse_number(t) is not None), None)
                value = parse_number(first) if first else None
                if value is not None and value >= 1 and value == int(value) and "%" not in first:
                    out.append(Candidate("employees_total", year, float(value), "people", first, None, page.number, row.as_table_line()[:300],
                                         confidence=0.8, notes=["BRSR Section A: Total employees (D + E), first column (total)."]))
                break
        if len(out) == 2:
            break
    return out
