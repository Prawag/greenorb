import re

import pymupdf

from conftest import make_pdf
from greenorb_worker.layout import page_text
from greenorb_worker.pdf import open_document

LEFT = [f"Left column sentence {i} on water and energy" for i in range(12)]
RIGHT = [f"Right column sentence {i} on waste to landfill" for i in range(12)]


def two_column_page(top=60):
    placements = [(40, top, "Environment: our approach to resources across every site and supplier we work with")]
    # Both columns share one baseline grid, as in real reports, and (as most PDFs are written) the left
    # column comes first in the file. Reading across the page would mix them line by line.
    placements += [(40, top + 30 + i * 12, LEFT[i]) for i in range(12)]
    placements += [(310, top + 30 + i * 12, RIGHT[i]) for i in range(12)]
    return placements


def page_of(data):
    doc = pymupdf.open(stream=data, filetype="pdf")
    return doc, doc[0]


def test_two_columns_are_read_one_after_the_other():
    doc, pg = page_of(make_pdf([two_column_page()]))
    text, columns = page_text(pg)
    lines = [ln for ln in text.splitlines() if ln.strip()]
    assert columns
    assert lines[0].startswith("Environment")
    assert lines[1:13] == LEFT and lines[13:25] == RIGHT
    doc.close()


def test_a_full_width_line_starts_a_new_band():
    placements = two_column_page(60) + [(40, 260, "Targets for 2030 apply to the whole group and are reviewed each year by the board")]
    placements += [(x, y + 220, t) for x, y, t in two_column_page(60)[1:]]
    doc, pg = page_of(make_pdf([placements]))
    lines = [ln for ln in page_text(pg)[0].splitlines() if ln.strip()]
    i = lines.index("Targets for 2030 apply to the whole group and are reviewed each year by the board")
    assert lines[1:13] == LEFT and lines[13:25] == RIGHT  # first band
    assert lines[i + 1:i + 13] == LEFT and lines[i + 13:i + 25] == RIGHT  # second band
    doc.close()


def test_tables_are_still_read_row_by_row(brsr_pdf):
    doc = pymupdf.open(stream=brsr_pdf, filetype="pdf")
    results = [page_text(pg) for pg in doc]
    assert not any(cols for _, cols in results)
    assert any("8,56,434 7,11,746" in re.sub(r"[ \t]+", " ", text) for text, _ in results)  # the values stay on one row
    doc.close()


def test_label_and_number_columns_are_a_table_not_two_columns():
    rows = [(f"Total energy from source {i}", f"{1000 + i:,}", f"{900 + i:,}") for i in range(10)]
    placements = [(40, 80, "Energy consumption, in gigajoules, for the last two years")]
    placements += [(40, 100 + i * 14, label) for i, (label, _, _) in enumerate(rows)]
    placements += [(380, 100 + i * 14, a) for i, (_, a, _) in enumerate(rows)]
    placements += [(470, 100 + i * 14, b) for i, (_, _, b) in enumerate(rows)]
    doc, pg = page_of(make_pdf([placements]))
    text, columns = page_text(pg)
    assert not columns and "Total energy from source 3 1,003 903" in re.sub(r"[ \t]+", " ", text)
    doc.close()


def test_open_document_marks_column_pages():
    d = open_document(make_pdf([two_column_page(), [(40, 60, "A single paragraph page with nothing beside it at all.")]]))
    assert [p.columns for p in d.pages] == [True, False]
    assert d.pages[0].text.index(RIGHT[0]) > d.pages[0].text.index(LEFT[-1])
