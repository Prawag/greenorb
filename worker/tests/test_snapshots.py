import io

from greenorb_worker.snapshots import cited_pages, render_pages
from greenorb_worker.tables import Candidate
from tests.conftest import make_pdf

TABLE = [(40, 100, "Parameter"), (300, 100, "FY 2024-25"), (40, 120, "Total Scope 1 emissions"), (300, 120, "8,56,434"),
         (40, 140, "Total Scope 2 emissions"), (300, 140, "83,179")] + [(40, 180 + 11 * i, f"Narrative line {i} about energy and emissions at the plants") for i in range(40)]


def cands():
    c = lambda m, raw, page, **kw: Candidate(m, 2025, 1.0, "tCO2e", raw, "tCO2e", page, "q", **kw)
    return [c("ghg_scope1", "8,56,434", 2), c("ghg_scope2", "83,179", 2), c("ghg_scope3", "5,000", 3),
            c("energy_total", "9", 4, status="rejected"), Candidate("waste_generated", 2025, None, "t", "-", None, 2, "q")]


def test_only_kept_figures_decide_which_pages_are_cited():
    assert cited_pages(cands()) == {2: [("ghg_scope1", 2025, "8,56,434"), ("ghg_scope2", 2025, "83,179")], 3: [("ghg_scope3", 2025, "5,000")]}


def test_cited_pages_become_small_webp_images_with_figure_boxes():
    from PIL import Image
    data = make_pdf([[(40, 80, "Cover")], TABLE, [(40, 100, "Scope 3 total"), (300, 100, "5,000")]])
    snaps = render_pages(data, cited_pages(cands()), width=900)
    assert [s.page for s in snaps] == [2, 3]
    first = snaps[0]
    img = Image.open(io.BytesIO(first.content))
    assert img.format == "WEBP" and img.size == (first.width, first.height) and first.width == 900
    assert len(first.content) < 15_000                      # a text page as a 32-colour lossless image
    box = next(b for b in first.boxes if b["metric"] == "ghg_scope1")
    (x0, y0, x1, y1), = box["rects"]
    assert 0.45 < x0 < 0.55 and 0.12 < y0 < 0.15 and x1 > x0 and y1 > y0   # where "8,56,434" is printed


def test_byte_budget_and_page_cap_are_respected():
    data = make_pdf([[(40, 80, "Cover")], TABLE, [(40, 100, "Scope 3 total"), (300, 100, "5,000")]])
    wanted = cited_pages(cands())
    one = render_pages(data, wanted, byte_budget=10**9, max_pages=1)
    assert [s.page for s in one] == [2]                       # the page with most figures comes first
    size = len(one[0].content)
    assert [s.page for s in render_pages(data, wanted, byte_budget=size - 1)] == [3]   # too heavy: skipped, the lighter page still fits
    assert render_pages(data, wanted, byte_budget=0) == [] and render_pages(data, {}, byte_budget=10**6) == []
    assert render_pages(data, {99: [("ghg_scope1", 2025, "1")]}) == []
