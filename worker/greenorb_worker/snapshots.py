"""Image snapshots of cited pages, for the side-by-side evidence view.

A reader should be able to see the page a figure came from, as printed, next to what GreenOrb read.
Storing whole PDFs would not fit a small database, so only the pages that figures cite are kept, as
compressed WebP, most-cited page first, until a per-report byte budget is used. Each snapshot records
where its figures are printed, as fractions of the page, so the viewer can mark them.
"""
from __future__ import annotations

import io
import logging
from dataclasses import dataclass, field

log = logging.getLogger(__name__)


@dataclass
class Snapshot:
    page: int
    width: int
    height: int
    content: bytes
    boxes: list[dict] = field(default_factory=list)
    format: str = "webp"


def cited_pages(candidates) -> dict[int, list[tuple[str, int, str]]]:
    """page -> [(metric, fiscal_year, value as printed)] for the figures that are kept."""
    out: dict[int, list[tuple[str, int, str]]] = {}
    for c in candidates:
        if c.status != "rejected" and c.value is not None and c.page and c.raw_value:
            item = (c.metric, c.fiscal_year, str(c.raw_value).strip())
            if item not in out.setdefault(c.page, []):
                out[c.page].append(item)
    return out


def encode(img, quality: int = 45) -> bytes:
    """The smaller of two WebP encodings. Text and tables are a few flat colours, so a 32-colour lossless
    image is sharp and about a tenth the size of a lossy one; a page of photographs is smaller lossy."""
    def webp(im, **kw) -> bytes:
        buf = io.BytesIO()
        im.save(buf, "WEBP", **kw)
        return buf.getvalue()

    flat = webp(img.quantize(32), lossless=True, method=6)
    if len(flat) < 40_000:
        return flat
    return min(flat, webp(img, quality=quality, method=4), key=len)


def render_pages(data: bytes, wanted: dict[int, list[tuple[str, int, str]]], *, width: int = 900, quality: int = 45,
                 byte_budget: int = 100_000, max_pages: int = 6) -> list[Snapshot]:
    """Snapshots of the pages in `wanted`, the page with most figures first, within `byte_budget` bytes in total.
    A page that would overrun the budget is skipped (a lighter one may still fit). Returns [] when the
    image libraries are missing: snapshots are an extra, never a reason to fail a report."""
    if not wanted or byte_budget <= 0 or max_pages <= 0:
        return []
    try:
        import pymupdf
        from PIL import Image
    except Exception as exc:  # pragma: no cover - optional dependency
        log.debug("Page snapshots unavailable: %s", exc)
        return []
    out: list[Snapshot] = []
    used = 0
    doc = pymupdf.open(stream=data, filetype="pdf")
    try:
        for number in sorted(wanted, key=lambda n: (-len(wanted[n]), n)):
            if len(out) >= max_pages or not 1 <= number <= doc.page_count:
                continue
            pg = doc[number - 1]
            rect = pg.rect
            zoom = width / max(1.0, rect.width)
            pix = pg.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), alpha=False)
            img = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
            content = encode(img, quality)
            if used + len(content) > byte_budget:
                continue
            boxes = []
            for metric, fy, raw in wanted[number]:
                rects = [[round((r.x0 - rect.x0) / rect.width, 4), round((r.y0 - rect.y0) / rect.height, 4),
                          round((r.x1 - rect.x0) / rect.width, 4), round((r.y1 - rect.y0) / rect.height, 4)]
                         for r in pg.search_for(raw, quads=False)[:6]] if len(raw) >= 2 else []
                boxes.append({"metric": metric, "fiscal_year": fy, "raw": raw, "rects": rects})
            out.append(Snapshot(number, pix.width, pix.height, content, boxes))
            used += len(content)
    finally:
        doc.close()
    return sorted(out, key=lambda s: s.page)
