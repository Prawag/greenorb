"""Reading order for pages laid out in columns.

PyMuPDF's sorted text reads straight across the page, so on a two-column page it mixes a line of the
left column with a line of the right one. Here the text blocks are split at the gutter between
columns and read column by column, band by band (a full-width heading, chart caption or table
starts a new band). Tables are left alone: their cells line up row by row, so a band whose two
sides line up is read across, as before.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field


@dataclass
class TBlock:
    x0: float
    y0: float
    x1: float
    y1: float
    lines: list[tuple[float, float, float, float, str]] = field(default_factory=list)

    @property
    def chars(self) -> int:
        return sum(len(t.strip()) for *_, t in self.lines)


def _chars(bs: list[TBlock]) -> int:
    return sum(b.chars for b in bs)


_NUMERIC = re.compile(r"[\d\s,.\-–—%()*/|]+")


def _cellish(side: list[TBlock]) -> float:
    texts = [ln[4].strip() for b in side for ln in b.lines]
    return sum(1 for t in texts if len(t) <= 14 or _NUMERIC.fullmatch(t)) / max(1, len(texts))


def _prose(side: list[TBlock]) -> bool:
    words = sorted(len(ln[4].split()) for b in side for ln in b.lines)
    return bool(words) and words[len(words) // 2] >= 7


def _aligned(left: list[TBlock], right: list[TBlock]) -> bool:
    """True when the two sides line up row by row like table cells, rather than being two columns of prose."""
    if not left or not right:
        return False
    # A side made mostly of short cells or bare numbers is the value columns of a table, even when its
    # rows don't line up exactly with wrapped labels on the other side, unless the other side is running
    # prose (then it is a table sitting in one column, next to text in the other).
    if (_cellish(left) > 0.6 and not _prose(right)) or (_cellish(right) > 0.6 and not _prose(left)):
        return True
    tops = [ln[1] for b in right for ln in b.lines]
    lines = [ln for b in left for ln in b.lines]
    hit = sum(1 for ln in lines if any(abs(ln[1] - t) < 2.5 for t in tops)) / max(1, len(lines))
    if hit <= 0.35:
        return False
    multi = sum(1 for b in left + right if len(b.lines) >= 3) / len(left + right)

    def fill(side):
        # How much of its own column a typical line covers: prose ~0.9, table cells far less.
        extent = max(b.x1 for b in side) - min(b.x0 for b in side)
        widths = sorted(ln[2] - ln[0] for b in side for ln in b.lines)
        return widths[len(widths) // 2] / max(1.0, extent)

    # Columns of prose share a baseline grid too, but their lines run the full width of the column.
    if multi >= 0.4 and fill(left) > 0.6 and fill(right) > 0.6:
        return False
    return hit > 0.6 or multi < 0.25


def _gutter(blocks: list[TBlock], lo: float, hi: float):
    width = hi - lo
    if width < 150 or len(blocks) < 3:
        return None
    total = _chars(blocks) or 1
    steps = 80
    scores = []
    for i in range(steps + 1):
        g = lo + width * (0.22 + 0.56 * i / steps)
        scores.append((g, sum(b.chars for b in blocks if b.x0 < g - 2 and b.x1 > g + 2)))
    best = min(s for _, s in scores)
    runs: list[list[float]] = []
    cur: list[float] = []
    for g, s in scores:
        if s == best:
            cur.append(g)
        elif cur:
            runs.append(cur)
            cur = []
    if cur:
        runs.append(cur)
    run = max(runs, key=len)
    g = run[len(run) // 2]
    left = [b for b in blocks if b.x1 <= g + 2]
    right = [b for b in blocks if b.x0 >= g - 2 and b.x1 > g + 2]
    if not left or not right or best > 0.5 * total:
        return None
    if _chars(left) < 0.12 * total or _chars(right) < 0.12 * total:
        return None
    return g


def reading_groups(blocks: list[TBlock], lo: float, hi: float, depth: int = 0) -> tuple[list[list[TBlock]], bool]:
    """Split blocks into groups in reading order. Each group is read line by line (rows across).

    Returns (groups, columns_found)."""
    g = _gutter(blocks, lo, hi) if depth < 2 else None
    if g is None:
        return [blocks], False
    groups: list[list[TBlock]] = []
    found = False
    band_l: list[TBlock] = []
    band_r: list[TBlock] = []
    spans: list[TBlock] = []

    def flush_band():
        nonlocal found
        if band_l and band_r and not _aligned(band_l, band_r) and not _aligned(band_r, band_l):
            for side, a, b in ((band_l[:], lo, g), (band_r[:], g, hi)):
                sub, _ = reading_groups(side, a, b, depth + 1)
                groups.extend(sub)
            found = True
        elif band_l or band_r:
            groups.append(band_l + band_r)  # a new list, so clearing the bands below is safe
        band_l.clear()
        band_r.clear()

    for b in sorted(blocks, key=lambda b: (b.y0, b.x0)):
        crossing = b.x0 < g - 2 and b.x1 > g + 2
        if crossing:
            flush_band()
            spans.append(b)
            continue
        if spans:
            groups.append(spans[:])
            spans.clear()
        (band_l if b.x1 <= g + 2 else band_r).append(b)
    flush_band()
    if spans:
        groups.append(spans[:])
    return groups, found


def group_text(group: list[TBlock]) -> str:
    """Lines of a group top to bottom; pieces on the same row are joined left to right."""
    lines = sorted((l for b in group for l in b.lines if l[4].strip()), key=lambda l: (l[1], l[0]))
    rows: list[list[tuple]] = []
    for l in lines:
        h = max(1.0, l[3] - l[1])
        if rows:
            r = rows[-1]
            top, bot = min(x[1] for x in r), max(x[3] for x in r)
            overlap = min(bot, l[3]) - max(top, l[1])
            if overlap > 0.5 * min(h, bot - top):
                r.append(l)
                continue
        rows.append([l])
    return "\n".join(" ".join(x[4].strip() for x in sorted(r, key=lambda x: x[0])) for r in rows)


def blocks_from_page(pg) -> list[TBlock]:
    import pymupdf

    out = []
    for b in pg.get_text("dict", flags=pymupdf.TEXTFLAGS_TEXT, sort=False).get("blocks", []):
        if b.get("type") != 0:
            continue
        lines = []
        for ln in b.get("lines", []):
            text = "".join(s.get("text", "") for s in ln.get("spans", []))
            if text.strip():
                x0, y0, x1, y1 = ln["bbox"]
                lines.append((x0, y0, x1, y1, text))
        if lines:
            x0, y0, x1, y1 = b["bbox"]
            out.append(TBlock(x0, y0, x1, y1, lines))
    return out


def page_text(pg) -> tuple[str, bool]:
    """Text of a PyMuPDF page in reading order, and whether it was read in columns."""
    # Cheap first look: most pages have no gutter at all and keep PyMuPDF's sorted text.
    rough = [TBlock(b[0], b[1], b[2], b[3], [(b[0], b[1], b[2], b[3], b[4])]) for b in pg.get_text("blocks", sort=False) if b[6] == 0 and b[4].strip()]
    if _gutter(rough, pg.rect.x0, pg.rect.x1) is None:
        return pg.get_text("text", sort=True) or "", False
    blocks = blocks_from_page(pg)
    groups, cols = reading_groups(blocks, pg.rect.x0, pg.rect.x1)
    if not cols:
        return pg.get_text("text", sort=True) or "", False
    return "\n".join(t for t in (group_text(g) for g in groups) if t), True
