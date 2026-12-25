"""What a company sells, read from its BRSR.

Section A of every BRSR has a table "Products/Services sold by the entity (accounting for 90% of
the entity's Turnover)" with a NIC code and the share of turnover for each line. Principle 2 asks
whether the company has done life-cycle assessments (LCA) of its products. Both are read here from
the page layout, so each product keeps the page it came from.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from .pdf import Cell, Document, Page, Row

HEADING = re.compile(r"products?\s*/\s*services?\s+sold\s+by\s+the\s+entity", re.I)
# The next BRSR question, or the next section: the products table has ended.
STOP = re.compile(
    r"^\s*(?:iii\b\.?|iv\b\.?|operations\b|1[6-9]\s*\.\s|number of locations|markets served|"
    r"details of business activities|(?:a|b)\.\s*number of locations)",
    re.I,
)
NIC = re.compile(r"^(?:\d{3,5}(?:\s*[/,&]\s*\d{2,5})*|[-–—]|n\.?\s*a\.?)$", re.I)
PCT = re.compile(r"^[≥>~<≈]?\s*(\d{1,3}(?:\.\d+)?)\s*%?$")
SERIAL = re.compile(r"^(?:\(?\d{1,2}[.)]?|[ivx]{1,4}[.)])$", re.I)
HEADER_WORDS = re.compile(
    r"\bnic\b|\bturnover\b|\bcontributed\b|\bproducts?\s*/\s*services?\b|^s\.?\s*no\.?$|^sr\.?(?:\s*no\.?)?$|^sl\.?\s*no\.?$|^no\.?$|^code$|^total$",
    re.I,
)
ALPHA = re.compile(r"[A-Za-z]{2,}")

LCA_Q = re.compile(r"life.?cycle perspective\s*/?\s*assessments?", re.I)
LCA_NO = re.compile(r"^\s*(?:no\b|nil\b|not\s+applicable|n\.?\s*a\.?\b|none\b|the entity has not|the company has not|has not)", re.I)
LCA_YES = re.compile(
    r"^\s*yes\b|the (?:company|entity) (?:has )?conduct(?:s|ed)\b|we (?:have )?conduct(?:ed)?\b|"
    r"\b(?:lcas?|life.?cycle assessments?)\s*(?:\([^)]*\)\s*)?(?:was|were|has been|have been|is|are)\s+(?:conducted|carried out|undertaken|completed|performed)",
    re.I,
)


@dataclass
class Product:
    name: str
    nic_code: str | None
    turnover_pct: float | None
    raw_pct: str | None
    page: int
    quote: str
    ord: int = 0
    _y: float = 0.0
    _parts: list[tuple[float, str]] = field(default_factory=list)


def _is_header(text: str) -> bool:
    return bool(HEADER_WORDS.search(text)) and len(text) < 60


def _pct(text: str) -> float | None:
    t = text.strip()
    if "," in t:  # an amount like 2,02,984.75, not a share
        return None
    m = PCT.match(t)
    if not m:
        return None
    v = float(m.group(1))
    return v if 0 <= v <= 100 else None


_GLUED = re.compile(r"^(.*[A-Za-z)\]].*?)\s+(\d{4,5}(?:\s*/\s*\d{4,5})*)$")


def _split_glued(cells: list[Cell]) -> list[Cell]:
    """A long name can run into the NIC column ("... products 28191/28192"): split it back."""
    out: list[Cell] = []
    for i, c in enumerate(cells):
        m = _GLUED.match(c.text.strip())
        nxt = cells[i + 1].text.strip() if i + 1 < len(cells) else ""
        if m and ALPHA.search(m.group(1)) and PCT.match(nxt):
            cut = c.x0 + (c.x1 - c.x0) * len(m.group(1)) / max(1, len(c.text.strip()))
            out += [Cell(c.x0, cut, m.group(1).strip()), Cell(cut + 1, c.x1, m.group(2))]
        else:
            out.append(c)
    return out


def _product_row(row: Row) -> tuple[int, Cell | None, Cell, float | None, str | None] | None:
    """Locate (index of NIC cell, name cell, NIC cell, share, raw share) in a table row, or None."""
    cells = _split_glued(row.cells)
    if any(re.match(r"^\s*(?:grand\s+)?total\b", c.text, re.I) for c in cells[:2]):
        return None
    nic_at = [k for k, c in enumerate(cells) if NIC.match(c.text.strip())]
    # A serial number like "10" also looks like a NIC code: prefer the code that follows a name.
    nic_at.sort(key=lambda k: not (k >= 1 and ALPHA.search(cells[k - 1].text)))
    for k in nic_at:
        c = cells[k]
        # A product row has its share after the NIC code (possibly after turnover amounts).
        share, raw = None, None
        for after in cells[k + 1:]:
            v = _pct(after.text)
            if v is not None:
                share, raw = v, after.text.strip()
                break
        if share is None and not any(PCT.match(a.text.strip()) for a in cells[k + 1:]):
            continue
        name = cells[k - 1] if k >= 1 and ALPHA.search(cells[k - 1].text) and not _is_header(cells[k - 1].text) else None
        if name is not None and name.text.strip().lower() == "total":
            return None
        return k, name, c, share, raw
    return None


# The heading of the table next door, and a note under the table, that ran into a product's name.
_HEAD_BEFORE = re.compile(r"^description\s+of\s+(?:the\s+)?(?:main|business)\s+activit(?:y|ies)\s+(?=\S)", re.I)
_NOTE_AFTER = re.compile(r"\s*\*+\s*(?:percentage|note|as\s+(?:per|on|a)|based|includ\w*|this|the|these|%)\b.*$", re.I)


def extract_products(doc: Document, *, max_rows: int = 45) -> list[Product]:
    """Products/services table of a BRSR, with continuation lines joined to the right product."""
    for page in doc.pages:
        start = next((i for i, r in enumerate(page.rows) if HEADING.search(r.text)), None)
        if start is None:
            continue
        products = _read_table(page, start, max_rows)
        if products:
            return products
    return []


def _read_table(page: Page, start: int, max_rows: int) -> list[Product]:
    heading = next(c for c in page.rows[start].cells if HEADING.search(c.text))
    # On two-column pages the table sits under its heading; text in the other column is ignored.
    col_left = heading.x0 - 20 if heading.x0 > (page.width or 600) * 0.25 else -1.0
    rows = []
    for r in page.rows[start + 1:start + 1 + max_rows]:
        cells = [c for c in r.cells if c.x1 > col_left]
        if cells:
            rows.append(Row(y=r.y, cells=cells))

    found: list[tuple[Row, int, Cell | None, Cell, float | None, str | None]] = []
    loose: list[tuple[float, Cell]] = []
    for row in rows:
        if found and (STOP.search(row.text) or re.match(r"^\s*(?:grand\s+)?total\b|^\s*notes?\b", row.text, re.I)):
            break
        hit = _product_row(row)
        if hit:
            found.append((row, *hit))
            continue
        for c in row.cells:
            t = c.text.strip()
            if ALPHA.search(t) and not _is_header(t) and not SERIAL.match(t) and not HEADING.search(t):
                loose.append((row.y, c))
    if not found:
        return []

    # The name column sits between the serial number and the NIC code.
    xs = sorted(n.x0 for _, _, _, n, _, _ in found)
    nic_x = xs[len(xs) // 2]  # median: a code glued to a long name sits further left
    name_x = min((nm.x0 for _, _, nm, _, _, _ in found if nm is not None), default=col_left)
    products: list[Product] = []
    for row, _k, name, nic, share, raw in found:
        p = Product(
            name="", nic_code=None if not re.search(r"\d", nic.text) else re.sub(r"\s+", "", nic.text),
            turnover_pct=share, raw_pct=raw, page=page.number, quote=row.text[:400], _y=row.y,
        )
        if name is not None:
            p._parts.append((row.y, name.text.strip()))
        products.append(p)

    # Wrapped product names. A line between two products continues the one above it; lines just
    # above the first product (a vertically centred cell) belong to the first.
    steps = sorted(b.y - a.y for a, b in zip(rows, rows[1:]) if b.y > a.y)
    line = steps[len(steps) // 2] if steps else 12.0
    for y, cell in loose:
        if cell.x0 < name_x - 25 or cell.x1 > nic_x + 5:
            continue
        above = [p for p in products if p._y <= y + 1]
        if above:
            owner = above[-1]
            nxt = next((p for p in products if p._y > y + 1), None)
            if nxt is None and y - owner._y > 4.5 * line:
                continue
        else:
            owner = products[0]
            if owner._y - y > 3.5 * line:
                continue
        owner._parts.append((y, cell.text.strip()))

    out = []
    for i, p in enumerate(products):
        name = " ".join(t for _, t in sorted(p._parts))
        name = re.sub(r"\s+", " ", name).strip(" .;:-–")
        name = re.sub(r"^(?:\d{1,2}[.)]?\s+)", "", name)
        name = _NOTE_AFTER.sub("", _HEAD_BEFORE.sub("", name)).strip(" .;:-–*")
        if not (2 <= len(name) <= 400):
            continue
        p.name, p.ord = name, i
        out.append(p)
    total = sum(p.turnover_pct or 0 for p in out)
    if total > 140:  # two share columns read as one, or amounts read as shares
        for p in out:
            p.turnover_pct = None
    return out


@dataclass
class LcaAnswer:
    status: str  # "yes" | "planned" | "no" | "unclear"
    page: int
    quote: str


LCA_TABLE = re.compile(r"boundary|name of|nic code|whether conducted|results communicated", re.I)
LCA_PLANNED = re.compile(r"initiated|in the process of|process of (?:conducting|undertaking)|plans? to|will (?:conduct|undertake)|is being conducted|under\s?way|in progress", re.I)
LCA_NOT = re.compile(r"\bnot (?:applicable|conducted|been conducted|undertaken|carried out)\b|has not (?:conducted|carried out|undertaken)|\bno lca\b|^\s*(?:nil|none|n\.?\s*a\.?)\b", re.I)


def extract_lca(doc: Document) -> LcaAnswer | None:
    """The answer to BRSR Principle 2's life-cycle assessment question, if the report has it."""
    for page in doc.pages:
        for i, row in enumerate(page.rows):
            if not LCA_Q.search(row.text):
                continue
            inline = re.split(r"\?\s*", row.text, maxsplit=1)
            lines = [inline[1].strip()] if len(inline) == 2 and inline[1].strip() else []
            for r in page.rows[i + 1:i + 14]:
                t = r.text.strip()
                if not t or (not lines and re.search(r"industry\)|for service industry|if yes,? provide|following format", t, re.I)):
                    continue
                if re.match(r"^\s*2\s*\.\s", t):  # the next question
                    break
                lines.append(t)
            answer = " ".join(lines)
            # Drop the tail of a sentence that started in the question's column ("the same. During ...").
            answer = re.sub(r"^[a-z][^.?!]{0,80}[.?!]\s+(?=[A-Z])", "", answer)
            table = bool(lines) and bool(LCA_TABLE.search(lines[0]))
            if LCA_YES.search(answer[:400]):
                status = "yes"
            elif table and re.search(r"\b\d{3,5}\b.*\byes\b", answer, re.I) and not LCA_NOT.search(answer):
                status = "yes"
            elif LCA_PLANNED.search(answer[:300]):
                status = "planned"
            elif LCA_NO.search(answer) or LCA_NOT.search(answer[:400]):
                status = "no"
            else:
                status = "unclear"
            quote = answer[:300] if answer else row.text[:300]
            return LcaAnswer(status=status, page=page.number, quote=quote)
    return None
