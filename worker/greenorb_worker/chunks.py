"""Split page text into overlapping passages for Ask-the-report retrieval."""
from __future__ import annotations

import re
from dataclasses import dataclass

from .pdf import Document


@dataclass
class Chunk:
    page: int
    ord: int
    content: str


def chunk_document(doc: Document, *, size: int = 1100, overlap: int = 150, min_chars: int = 60) -> list[Chunk]:
    out: list[Chunk] = []
    for p in doc.pages:
        out.extend(chunk_page(p.number, p.text, size=size, overlap=overlap, min_chars=min_chars))
    return out


def chunk_page(page: int, text: str, *, size: int = 1100, overlap: int = 150, min_chars: int = 60) -> list[Chunk]:
    out: list[Chunk] = []
    text = text.strip()
    if len(text) < min_chars:
        return out
    start, ord_ = 0, 0
    while start < len(text):
        end = min(len(text), start + size)
        if end < len(text):
            # prefer to cut at a paragraph, line or sentence boundary
            window = text[start:end]
            cut = max(window.rfind("\n\n"), window.rfind("\n"), window.rfind(". "))
            if cut > size * 0.5:
                end = start + cut + 1
        piece = text[start:end].strip()
        if len(piece) >= min_chars:
            out.append(Chunk(page, ord_, piece))
            ord_ += 1
        if end >= len(text):
            break
        start = max(end - overlap, start + 1)
    return out


_ESG = re.compile(
    r"scope\s*[123]|greenhouse|\bghg\b|emission|carbon|co2|energy|renewable|electricity|fuel|water|"
    r"effluent|waste|recycl|assurance|assured|verif|net[\s-]?zero|climate|target|biodivers|sustainab|"
    r"\bgj\b|\bmwh\b|kilolit|tonnes?|intensity|materiality|\bbrsr\b|\bgri\b|\btcfd\b",
    re.I,
)


def _relevance(c: Chunk) -> float:
    """ESG keywords per 1,000 characters, with a small lift for passages that carry figures (tables)."""
    hits = len(_ESG.findall(c.content))
    digits = sum(ch.isdigit() for ch in c.content) / max(1, len(c.content))
    return hits / max(200, len(c.content)) * 1000 * (1 + 2 * min(digits, 0.25))


def select_chunks(chunks: list[Chunk], keep_pages: set[int], limit: int, char_budget: int = 0) -> list[Chunk]:
    """Which passages of a report to store.

    Always kept: every passage of a page a figure or flag cites. Then whole ESG-relevant pages
    (tables, disclosures, assurance, targets), most relevant first, until `char_budget` characters are
    stored; a page is kept or left out as a whole, so the evidence view never shows half a page.
    `limit` > 0 is the older flat cap on passages and, when set, applies on top. With neither a budget
    nor a limit, everything is kept.

    Why a budget: all the text of a 300-page annual report is about 1 MB, which would fill a 512 MB
    database after a few hundred reports. 60,000 characters keep the ESG section of a typical report.
    """
    if limit <= 0 and char_budget <= 0:
        return chunks
    must = [c for c in chunks if c.page in keep_pages]
    by_page: dict[int, list[Chunk]] = {}
    for c in chunks:
        if c.page not in keep_pages:
            by_page.setdefault(c.page, []).append(c)
    pages = []
    for page, cs in by_page.items():
        hits = sum(len(_ESG.findall(c.content)) for c in cs)
        if hits >= 3:  # a passing mention is not an ESG page
            pages.append((max(_relevance(c) for c in cs), -page, cs))
    pages.sort(reverse=True)
    keep = {id(c) for c in must}
    used = sum(len(c.content) for c in must)
    count = len(must)
    for _, _, cs in pages:
        size = sum(len(c.content) for c in cs)
        if char_budget > 0 and used + size > char_budget:
            continue  # a shorter page further down may still fit
        if limit > 0 and count + len(cs) > limit:
            continue
        keep.update(id(c) for c in cs)
        used += size
        count += len(cs)
    return [c for c in chunks if id(c) in keep]
