"""Golden corpus: regression cases for the deterministic table reader.

A case is one JSON file holding the *words* of a report's relevant pages (text and position, as
PyMuPDF returns them) and the values a person confirmed on those pages. No PDF is stored, so the
corpus stays small and holds nothing but what the reader actually sees.

    python -m greenorb_worker dump report.pdf --pages 41-44 --out tests/golden/acme-fy2025.json
    python -m greenorb_worker eval                      # precision and recall over every case

Case file:
    {"name": "...", "source": "where the pages came from", "year_hint": 2025,
     "status": "pass" | "known_gap",          # known_gap: a documented miss a later change should fix
     "gap": "why it fails today (known_gap only)",
     "expected": [{"metric": "ghg_scope1", "fiscal_year": 2025, "value": 856434, "boundary": null}],
     "pages": [{"number": 41, "width": 595, "text": "...", "columns": false, "words": [[x0, y0, x1, y1, "text"], ...]}]}

`expected` is complete for the metrics it names: any other value the reader returns for one of those
metrics counts against precision.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

from .pdf import Document, Page, build_rows, open_document

DEFAULT_DIR = Path(__file__).resolve().parent.parent / "tests" / "golden"
TOLERANCE = 0.005
SCORE = "score.txt"             # the mark to beat, beside the cases: "found N" and "shown N"


def mark_to_beat(folder: Path | None = None) -> dict[str, int]:
    """The best score so far. A change that reads or shows fewer right figures than this fails the build."""
    f = Path(folder or DEFAULT_DIR) / SCORE
    return {k: int(v) for k, v in (line.split() for line in f.read_text(encoding="utf-8").splitlines() if line.strip() and not line.startswith("#"))} if f.exists() else {}


def dump_document(data: bytes, pages: set[int] | None = None) -> list[dict]:
    """Words and text of the chosen pages (all pages when `pages` is None), ready for a case file."""
    import pymupdf

    from .layout import page_text
    from .pdf import _clean_block

    out = []
    doc = pymupdf.open(stream=data, filetype="pdf")
    try:
        for i, pg in enumerate(doc):
            if pages and i + 1 not in pages:
                continue
            text, columns = page_text(pg)
            words = [[round(w[0], 2), round(w[1], 2), round(w[2], 2), round(w[3], 2), str(w[4])]
                     for w in (pg.get_text("words", sort=False) or []) if str(w[4]).strip()]
            out.append({"number": i + 1, "width": round(pg.rect.width, 1), "text": _clean_block(text), "columns": columns, "words": words})
    finally:
        doc.close()
    return out


def load_document(pages: list[dict]) -> Document:
    """Rebuild the reader's view of a document from dumped pages. Page numbers are kept as dumped."""
    built = [
        Page(number=p["number"], text=p.get("text", ""), rows=build_rows([tuple(w) for w in p.get("words", [])], p.get("width", 595.0)),
             width=p.get("width", 595.0), columns=bool(p.get("columns")))
        for p in pages
    ]
    return Document(pages=built, page_count=len(built), metadata={})


@dataclass
class CaseResult:
    name: str
    status: str
    expected: int
    found: int          # expected values the reader returned
    wrong: list[str] = field(default_factory=list)    # returned for a listed metric but not expected
    missed: list[str] = field(default_factory=list)
    shown: int = 0      # expected values that also pass the checks: what a visitor would see from this page alone
    shown_wrong: list[str] = field(default_factory=list)     # a wrong value that passes them too: must never happen

    @property
    def ok(self) -> bool:
        return not self.wrong and not self.missed and not self.shown_wrong


def published(final: list, pages: list, year: int | None) -> dict[tuple, float]:
    """What the checks would let the public see of these readings, were this the company's only report."""
    from .audit import settle
    from .evidence import look
    from .metrics import HYPHENS

    texts = {p.number: p.text.translate(HYPHENS) for p in pages}
    kept = [c for c in final if c.status != "rejected" and c.value is not None]
    rows = [{"id": i, "metric": c.metric, "fiscal_year": c.fiscal_year, "value": c.value, "verified": False, "rank": [c.boundary != "standalone", int(c.confidence * 1000), -i],
             "raw_value": c.raw_value, "raw_unit": c.raw_unit, "quote": c.quote, "method": c.method, "period_label": c.period_label, "confidence": c.confidence,
             "report_id": 1, "page": c.page, "boundary": c.boundary, "report_year": year} for i, c in enumerate(kept, 1)]
    done = settle(rows, look_at=lambda r: look(r, texts.get(r["page"], ""), before=texts.get(r["page"] - 1), doc_year=r.get("report_year")))
    out: dict[tuple, float] = {}
    for r in sorted(rows, key=lambda r: r["rank"], reverse=True):
        if r["id"] not in done.holds:
            key = (done.metrics.get(r["id"], r["metric"]), done.years.get(r["id"], r["fiscal_year"]))
            out.setdefault(key, float(done.values[r["id"]][0] if r["id"] in done.values else r["value"]))
    return out


def _close(a: float, b: float) -> bool:
    return a == b or abs(a - b) <= TOLERANCE * max(abs(a), abs(b))


def run_case(case: dict) -> CaseResult:
    from .pipeline import read_tables
    from .select import merge

    doc = load_document(case["pages"])
    table, year, *_ = read_tables(doc, case.get("year_hint"))
    final, _ = merge(table, [])
    got: dict[tuple, list[float]] = {}
    for c in final:
        if c.status != "rejected" and c.value is not None and not any("Alternative value" in n for n in c.notes):
            got.setdefault((c.metric, c.fiscal_year, c.boundary or ""), []).append(c.value)
    expected = case.get("expected", [])
    want = {(e["metric"], e["fiscal_year"], e.get("boundary") or ""): float(e["value"]) for e in expected}
    res = CaseResult(case.get("name", "?"), case.get("status", "pass"), len(want), 0)
    for key, value in want.items():
        if any(_close(v, value) for v in got.get(key, [])):
            res.found += 1
        else:
            res.missed.append(f"{key[0]} FY{key[1]}{' ' + key[2] if key[2] else ''}: expected {value:g}, got {got.get(key) or 'nothing'}")
    listed = {k[0] for k in want} | set(case.get("absent", []))
    for key, values in got.items():
        if key[0] not in listed:
            continue
        for v in values:
            if key not in want or not _close(v, want[key]):
                res.wrong.append(f"{key[0]} FY{key[1]}{' ' + key[2] if key[2] else ''}: unexpected {v:g}")
    right: dict[tuple, list[float]] = {}
    for (metric, fy, _), v in want.items():
        right.setdefault((metric, fy), []).append(v)
    for (metric, fy), v in published(final, doc.pages, year).items():
        if any(_close(v, w) for w in right.get((metric, fy), [])):
            res.shown += 1
        elif metric in listed:
            res.shown_wrong.append(f"{metric} FY{fy}: {v:g} would be shown")
    return res


def load_cases(folder: Path | None = None) -> list[dict]:
    folder = Path(folder or DEFAULT_DIR)
    cases = []
    for f in sorted(folder.glob("*.json")):
        case = json.loads(f.read_text(encoding="utf-8"))
        case.setdefault("name", f.stem)
        cases.append(case)
    return cases


def evaluate(folder: Path | None = None) -> dict:
    cases = load_cases(folder)
    results = [run_case(c) for c in cases]
    expected = sum(r.expected for r in results)
    found = sum(r.found for r in results)
    wrong = sum(len(r.wrong) for r in results)
    return {
        "cases": len(results),
        "expected": expected,
        "found": found,
        "wrong": wrong,
        "shown": sum(r.shown for r in results),
        "showable": sum(len({(e["metric"], e["fiscal_year"]) for e in c.get("expected", [])}) for c in cases),
        "shown_wrong": sum(len(r.shown_wrong) for r in results),
        "recall": round(found / expected, 4) if expected else None,
        "precision": round(found / (found + wrong), 4) if found + wrong else None,
        "results": results,
    }
