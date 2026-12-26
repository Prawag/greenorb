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
_NOT_SALES = re.compile(r"percent|%\s*(?:of|to)|as\s+a\s+share|\bper\s+(?:rupee|crore|₹)|intensity|\b(?:employees?|staff|workers?|asset|inventory|receivables?|capital|debtors?|payables?)\s*$", re.I)
_NOT_SALES_AFTER = re.compile(r"\W*(?:ratio|rate|of\s+(?:employees|staff|workers))\b", re.I)
_FOREIGN = re.compile(r"\$|\busd\b|€|\beur\b|£|\bgbp\b", re.I)
_EMPLOYEES = re.compile(r"total\s+employees\s*\(\s*d\s*\+\s*e\s*\)", re.I)


# What stands between the word and a number when that number is something else's: "Turnover (consolidated) EBITDA* | INR
# 43124.14 Crore", "(ii) Turnover (in Rs.) | 4. Permanent (F) 1204 1102 91.53 102 8.47 3,190 Crore" (two columns of a page).
_NEXT_ITEM = re.compile(r"\bnet\s*worth\b|\bebitda\b|\bebit\b|\bp(?:at|bt)\b|\bprofits?\b|\bpaid[\s-]*up\b|\bshare\s+capital\b|\bpermanent\b|\bworkers?\b|\bmarket\s+cap\w*|\bdividends?\b|\bcapital\s+employed\b|\btotal\s+assets\b", re.I)


_MONTHS = r"(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?"
# "(as on March 31, 2024)", "as at 31st March 2025", "for FY 2024-25", "31.03.2025": dates and periods, not amounts.
_DATE = re.compile(
    rf"\b(?:as\s+(?:on|at)\s+|for\s+the\s+year\s+ended\s+|ended\s+)?(?:{_MONTHS}\s+\d{{1,2}}(?:st|nd|rd|th)?,?\s+(?:19|20)\d{{2}}"
    rf"|\d{{1,2}}(?:st|nd|rd|th)?\s+{_MONTHS},?\s+(?:19|20)\d{{2}}|\d{{1,2}}[./-]\d{{1,2}}[./-](?:19|20)\d{{2}})"
    rf"|\bF\.?Y\.?\s*'?(?:19|20)?\d{{2}}(?:\s*[-–/]\s*\d{{2,4}})?|\b(?:19|20)\d{{2}}\s*[-–/]\s*\d{{2,4}}\b",
    re.I,
)
_AS_OF_YEAR = re.compile(rf"(?:{_MONTHS}\s+3[01](?:st)?,?\s+|3[01](?:st)?\s+{_MONTHS},?\s+|3[01][./-]0?3[./-])((?:19|20)\d{{2}})", re.I)


def read_turnover(text: str) -> tuple[float, str, int, int] | None:
    """(INR crore, printed value, start, end) for the first usable "Turnover (in Rs.)" statement in a page's text.

    Dates and periods in the statement ("for Tata Steel Limited (as on March 31, 2024) 1,40,932.65") are
    stepped over, so the year is never read as the amount."""
    for m in _TURNOVER.finditer(text):
        if not _CSR_CTX.search(text[max(0, m.start() - 500): m.end() + 500]):
            continue  # "turnover" in running text (attrition, product turnover share) is not this disclosure
        if _NOT_SALES.search(text[max(0, m.start() - 60): m.start()]) or _NOT_SALES_AFTER.match(text[m.end(): m.end() + 40]):
            continue  # "As a percentage to total turnover", "Capital asset turnover ratio", "employee turnover rate"
        window = text[m.start(): m.end() + 90].split("\n\n")[0]
        cut = _NEXT_ITEM.search(window)
        if cut:
            window = window[: cut.start()]
        if _FOREIGN.search(window):
            continue
        dates = [d.span() for d in _DATE.finditer(window)]
        for n in NUM_IN_TEXT.finditer(window):
            raw = n.group(0)
            if any(a <= n.start() < b for a, b in dates) or re.fullmatch(r"\(?(?:19|20)\d{2}\)?", raw.strip()):
                continue  # part of a date or a bare year
            value = parse_number(raw)
            if value is None or value <= 0 or re.fullmatch(r"\(?\d{1,2}\)?", raw.strip()):
                continue  # item numbers such as "(ii)" or "23"
            per_crore = next((f for pat, f in _SCALE if pat.search(window)), None)
            if per_crore is None:
                if value < 1e8:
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
    staff: list[Candidate] = []
    if year is None:
        return out
    for page in doc.pages[:60]:  # Section A opens the BRSR
        if not any(c.metric == "revenue" for c in out) and "urnover" in page.text:
            hit = read_turnover(page.text)
            if hit:
                crore, raw, a, b = hit
                # "Turnover ... (as on March 31, 2024)" in a FY2025 report is the previous year's turnover.
                as_of = _AS_OF_YEAR.search(page.text[max(0, a - 160): b])
                fy = int(as_of.group(1)) if as_of and abs(int(as_of.group(1)) - year) <= 1 else year
                notes = ["BRSR Section A: turnover stated in the CSR details."]
                if fy != year:
                    notes.append(f"The statement gives the turnover as on 31 March {fy}, so it is filed under FY{fy}.")
                out.append(Candidate("revenue", fy, crore, "INR crore", raw, None, page.number, _snippet(page.text, a, b, 90)[:300],
                                     confidence=0.8, notes=notes))
        for row in page.rows:
            if not _EMPLOYEES.search(row.text) or re.search(r"differently\s+abled", row.text, re.I):
                continue
            label_end = next((i for i, c in enumerate(row.cells) if _EMPLOYEES.search(c.text)), 0)
            tail = _EMPLOYEES.split(row.cells[label_end].text)[-1].split() + [c.text for c in row.cells[label_end + 1:]]
            first = next((t for t in tail if parse_number(t) is not None), None)
            value = parse_number(first) if first else None
            if value is not None and value >= 1 and value == int(value) and "%" not in first:
                staff.append(Candidate("employees_total", year, float(value), "people", first, None, page.number, row.as_table_line()[:300],
                                       confidence=0.8, notes=["BRSR Section A: Total employees (D + E), first column (total)."]))
    # The same row label opens the table of all employees and the table of differently abled employees
    # (Tata Steel: 152), so the largest is the workforce.
    if staff:
        out.append(max(staff, key=lambda c: c.value))
    return out
