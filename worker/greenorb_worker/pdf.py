"""PDF parsing with layout awareness.

Each page is reconstructed into visual rows (words sharing a baseline) and each row
into cells (runs of words separated by a wide horizontal gap). This keeps table
columns apart, which plain text extraction mixes together, and gives every number
an x-position that can be matched to a column header such as "FY2023-24".
"""
from __future__ import annotations

import logging
import re
import statistics
from dataclasses import dataclass, field

import pymupdf

from .layout import page_text

pymupdf.TOOLS.mupdf_display_errors(False)
log = logging.getLogger(__name__)


@dataclass
class Cell:
    x0: float
    x1: float
    text: str

    @property
    def xc(self) -> float:
        return (self.x0 + self.x1) / 2


@dataclass
class Row:
    y: float
    cells: list[Cell]

    @property
    def text(self) -> str:
        return " ".join(c.text for c in self.cells)

    def as_table_line(self) -> str:
        return " | ".join(c.text for c in self.cells)


@dataclass
class Page:
    number: int  # 1-based
    text: str
    rows: list[Row] = field(default_factory=list)
    width: float = 0.0
    scanned: bool = False
    ocr: bool = False
    columns: bool = False  # read column by column (see layout.py)
    chart: bool = False    # mostly drawings or pictures beside little text: figures may be in a chart

    def table_text(self, max_chars: int | None = None) -> str:
        out = "\n".join(r.as_table_line() for r in self.rows)
        return out[:max_chars] if max_chars else out


@dataclass
class Document:
    pages: list[Page]
    page_count: int
    metadata: dict

    def page(self, n: int) -> Page | None:
        if 1 <= n <= len(self.pages):
            return self.pages[n - 1]
        return None


_WS = re.compile(r"[ \t   ]+")


def _clean(s: str) -> str:
    return _WS.sub(" ", s.replace("­", "")).strip()


def build_rows(words: list[tuple], page_width: float) -> list[Row]:
    """Group PyMuPDF words (x0, y0, x1, y1, text, ...) into visual rows and cells."""
    words = [w for w in words if str(w[4]).strip()]
    if not words:
        return []
    heights = [w[3] - w[1] for w in words if w[3] > w[1]]
    h = statistics.median(heights) if heights else 8.0
    tol = max(1.5, h * 0.45)

    words.sort(key=lambda w: ((w[1] + w[3]) / 2, w[0]))
    rows: list[list[tuple]] = []
    centers: list[float] = []
    for w in words:
        yc = (w[1] + w[3]) / 2
        if rows and abs(yc - centers[-1]) <= tol:
            rows[-1].append(w)
            n = len(rows[-1])
            centers[-1] = centers[-1] + (yc - centers[-1]) / n
        else:
            rows.append([w])
            centers.append(yc)

    out: list[Row] = []
    for ws, yc in zip(rows, centers):
        ws.sort(key=lambda w: w[0])
        char_w = statistics.median([(w[2] - w[0]) / max(1, len(str(w[4]))) for w in ws]) or 4.0
        gap_limit = max(char_w * 2.2, h * 0.9, 6.0)
        cells: list[Cell] = []
        cur = [ws[0]]
        for prev, w in zip(ws, ws[1:]):
            if w[0] - prev[2] > gap_limit:
                cells.append(Cell(cur[0][0], cur[-1][2], _clean(" ".join(str(x[4]) for x in cur))))
                cur = [w]
            else:
                cur.append(w)
        cells.append(Cell(cur[0][0], cur[-1][2], _clean(" ".join(str(x[4]) for x in cur))))
        out.append(Row(y=yc, cells=[c for c in cells if c.text]))
    return out


_TOPIC = re.compile(r"scope\s*[123]|emission|\bghg\b|greenhouse|tco2|co2e|energy|water|waste|renewable", re.I)


def _ocr_page(page: "pymupdf.Page", dpi: int = 200) -> tuple[str, list[tuple]] | None:
    """OCR a page: (text, words). Words carry their position in page points, like PyMuPDF's own words,
    so a scanned table is read in columns the same way a printed one is."""
    try:
        import io

        import pytesseract
        from PIL import Image

        pix = page.get_pixmap(dpi=dpi)
        img = Image.open(io.BytesIO(pix.tobytes("png")))
        d = pytesseract.image_to_data(img, output_type=pytesseract.Output.DICT)
    except Exception as exc:  # tesseract missing or failed: degrade gracefully
        log.debug("OCR unavailable on page %s: %s", page.number + 1, exc)
        return None
    k = 72.0 / dpi
    words: list[tuple] = []
    lines: dict[tuple, list[str]] = {}
    for i, raw in enumerate(d["text"]):
        t = (raw or "").strip()
        try:
            conf = float(d["conf"][i])
        except (TypeError, ValueError):
            conf = -1.0
        if not t or conf < 30:
            continue
        x, y, w, h = d["left"][i] * k, d["top"][i] * k, d["width"][i] * k, d["height"][i] * k
        words.append((x, y, x + w, y + h, t))
        lines.setdefault((d["block_num"][i], d["par_num"][i], d["line_num"][i]), []).append(t)
    return "\n".join(" ".join(ws) for ws in lines.values()), words


def _image_share(pg: "pymupdf.Page") -> float:
    """Fraction of the page covered by pictures."""
    area = pg.rect.width * pg.rect.height or 1.0
    covered = 0.0
    try:
        for info in pg.get_image_info():
            r = pymupdf.Rect(info["bbox"]) & pg.rect
            covered += max(0.0, r.width) * max(0.0, r.height)
    except Exception:
        return 0.0
    return min(1.0, covered / area)


def _is_chart(pg: "pymupdf.Page", text: str, image_share: float) -> bool:
    """A page about emissions, energy, water or waste that is mostly drawing: bars, lines and pies carry
    their numbers as shapes, which no text reader can read."""
    if not _TOPIC.search(text) or len(text) > 2500:
        return False
    if 0.15 <= image_share <= 0.9:
        return True
    try:
        return len(pg.get_cdrawings()) >= 40
    except Exception:
        return False


def open_document(data: bytes, *, max_pages: int = 400, ocr_pages: int = 15) -> Document:
    doc = pymupdf.open(stream=data, filetype="pdf")
    if doc.needs_pass:
        raise ValueError("The PDF is password-protected.")
    pages: list[Page] = []
    scanned_idx: list[int] = []
    try:
        for i, pg in enumerate(doc):
            if i >= max_pages:
                break
            text, columns = page_text(pg)
            words = pg.get_text("words", sort=False) or []
            chars = len(text.strip())
            share = _image_share(pg) if chars < 400 or _TOPIC.search(text) else 0.0
            # A scan is a page-sized picture; a running header or page number printed over it does not make it text.
            scanned = (chars < 40 and len(pg.get_images()) > 0) or (chars < 400 and share > 0.5)
            page = Page(number=i + 1, text=_clean_block(text), rows=build_rows(list(words), pg.rect.width), width=pg.rect.width,
                        scanned=scanned, columns=columns, chart=not scanned and _is_chart(pg, text, share))
            if scanned:
                scanned_idx.append(i)
            pages.append(page)
        # OCR is slow, so the budget goes to the scanned pages most likely to hold figures: those next to
        # pages that talk about emissions, energy, water or waste, before covers and photographs.
        def near_topic(i: int) -> int:
            return sum(len(_TOPIC.findall(pages[j].text)) for j in range(max(0, i - 2), min(len(pages), i + 3)) if j != i)

        all_scanned = len(scanned_idx) > 0.8 * max(1, len(pages))
        order = scanned_idx if all_scanned else sorted(scanned_idx, key=lambda i: (-near_topic(i), i))
        done = 0
        for i in order[: 2 * max(0, ocr_pages)]:  # a cover or photograph that yields no text does not use up the budget
            if done >= ocr_pages:
                break
            got = _ocr_page(doc[i])
            if not got or len(got[0].strip()) <= 40:
                continue
            done += 1
            ocr_text, ocr_words = got
            page = pages[i]
            page.text = _clean_block(ocr_text)
            page.rows = build_rows(ocr_words, page.width)
            page.ocr = True
            page.columns = False
        return Document(pages=pages, page_count=doc.page_count, metadata=dict(doc.metadata or {}))
    finally:
        doc.close()


def _clean_block(text: str) -> str:
    lines = [_clean(line) for line in text.splitlines()]
    return "\n".join(line for line in lines if line)
