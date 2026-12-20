"""Figures in sentences, scanned pages and chart pages (E9)."""
import shutil

import pymupdf
import pytest

from greenorb_worker.flags import evaluate
from greenorb_worker.pdf import open_document
from greenorb_worker.prose import extract_prose, read_page
from greenorb_worker.signals import Assurance, Claims
from tests.conftest import make_pdf


def got(text, year=2024):
    return [(c.metric, c.fiscal_year, c.value, c.unit) for c in read_page(text, 7, year)]


def test_sentences_that_state_a_total_are_read():
    assert got("Our Scope 1 emissions were 45,000 tCO2e in FY 2023-24.") == [("ghg_scope1", 2024, 45000.0, "tCO2e")]
    assert got("In 2023, total Scope 3 emissions amounted to 1.2 million tonnes of CO2e.", 2023) == [("ghg_scope3", 2023, 1200000.0, "tCO2e")]
    assert got("Scope 1 emissions: 8,56,434 tCO2e. Scope 2 emissions: 83,179 tCO2e.") == [("ghg_scope1", 2024, 856434.0, "tCO2e"), ("ghg_scope2", 2024, 83179.0, "tCO2e")]
    assert got("Total energy consumption was 12,34,567 GJ and total water withdrawal was 4.5 lakh kilolitres during FY2024.") == [
        ("energy_total", 2024, round(1234567 * 0.277777778, 4), "MWh"), ("water_withdrawal", 2024, 450000.0, "m3")]
    c = read_page("Total waste generated stood at 12,345 tonnes.", 7, 2024)[0]
    assert (c.method, c.page, c.confidence, c.grounded) == ("prose", 7, 0.5, True) and "report year" in c.period_label
    assert "Total waste generated stood at 12,345 tonnes." in c.quote


def test_changes_targets_ratios_and_unclear_sentences_are_left_alone():
    for text in [
        "We reduced Scope 1 emissions by 12,000 tCO2e in FY 2023-24.",
        "Our target is to bring Scope 1 emissions to 30,000 tCO2e by 2030.",
        "Scope 1 emissions will be 20,000 tCO2e in 2024.",
        "Scope 1 emissions were about 45,000 tCO2e in FY 2023-24.",
        "Scope 1 emissions per tonne of product were 1.2 tCO2e in FY 2023-24.",
        "Scope 1 emissions rose from 40,000 tCO2e in FY 2022-23 to 45,000 tCO2e in FY 2023-24.",
        "The plant, which also reports Scope 1 emissions under a separate regime described in the annexure, processed 45,000 tonnes of ore.",
        "Scope 1 emissions were 45,000 units in FY 2023-24.",
        "Scope 1 emissions were 45,000 tCO2e in 2031.",
        "Emissions were 45,000 tCO2e in FY 2023-24.",
    ]:
        assert got(text) == [], text
    assert read_page("Scope 1 emissions were 45,000 tCO2e.", 7, None) == []   # no period and no report year


def test_prose_fills_only_what_tables_lack_and_drops_disagreements():
    doc = open_document(make_pdf([
        [(40, 80, "Our Scope 1 emissions were 45,000 tCO2e in FY 2023-24."), (40, 100, "Total waste generated was 900 tonnes in FY 2023-24.")],
        [(40, 80, "Elsewhere we say total waste generated was 950 tonnes in FY 2023-24."), (40, 100, "Scope 3 emissions were 70,000 tCO2e in FY 2023-24.")],
    ]))
    out = extract_prose(doc, 2024, "us", have={("ghg_scope1", 2024)})
    assert [(c.metric, c.value, c.page) for c in out] == [("ghg_scope3", 70000.0, 2)]   # Scope 1 is in a table; waste disagrees with itself


def scan_of(placements, footer=None, size=13):
    """A PDF whose page is a picture of the given text (as a scanner produces), optionally with a printed footer."""
    src = pymupdf.open()
    pg = src.new_page(width=595, height=842)
    for x, y, t in placements:
        pg.insert_text((x, y), t, fontsize=size)
    pix = pg.get_pixmap(dpi=150)
    out = pymupdf.open()
    page = out.new_page(width=595, height=842)
    page.insert_image(page.rect, pixmap=pix)
    if footer:
        page.insert_text((50, 830), footer, fontsize=7)
    return out.tobytes()


SCANNED_TABLE = [(40, 100, "Parameter"), (330, 100, "FY 2023-24"), (460, 100, "FY 2022-23"),
                 (40, 140, "Total Scope 1 emissions (tCO2e)"), (330, 140, "856434"), (460, 140, "711746"),
                 (40, 180, "Total Scope 2 emissions (tCO2e)"), (330, 180, "83179"), (460, 180, "72053")]


def test_a_page_sized_picture_with_a_footer_counts_as_scanned():
    doc = open_document(scan_of(SCANNED_TABLE, footer="Example Limited | Integrated Annual Report 2023-24 | 143"), ocr_pages=0)
    assert doc.pages[0].scanned and not doc.pages[0].ocr
    printed = open_document(make_pdf([SCANNED_TABLE]), ocr_pages=0)
    assert not printed.pages[0].scanned


@pytest.mark.skipif(shutil.which("tesseract") is None, reason="tesseract not installed")
def test_a_scanned_table_is_read_in_columns_after_ocr():
    from greenorb_worker.pipeline import read_tables
    doc = open_document(scan_of(SCANNED_TABLE, footer="Example Limited | Integrated Annual Report 2023-24 | 143"))
    page = doc.pages[0]
    assert page.ocr and "Scope 1" in page.text
    assert any(len(r.cells) >= 3 for r in page.rows)            # OCR words keep their columns
    table, *_ = read_tables(doc, 2024)
    values = {(c.metric, c.fiscal_year): c.value for c in table}
    assert values[("ghg_scope1", 2024)] == 856434 and values[("ghg_scope1", 2023)] == 711746 and values[("ghg_scope2", 2024)] == 83179


@pytest.mark.skipif(shutil.which("tesseract") is None, reason="tesseract not installed")
def test_the_ocr_budget_goes_to_scans_beside_pages_on_the_topic():
    cover = scan_of([(60, 300, "Annual Report"), (60, 340, "A year of steady growth")])
    topic = make_pdf([[(40, 80 + 14 * i, f"Scope 1 and Scope 2 emissions, energy and water are reported on the next page, line {i}") for i in range(8)]])
    merged = pymupdf.open()
    for part in (cover, topic, scan_of(SCANNED_TABLE)):
        with pymupdf.open(stream=part, filetype="pdf") as d:
            merged.insert_pdf(d)
    doc = open_document(merged.tobytes(), ocr_pages=1)
    assert [p.scanned for p in doc.pages] == [True, False, True]
    assert [p.ocr for p in doc.pages] == [False, False, True]    # the one OCR pass went to the data page, not the cover


def test_chart_pages_are_marked_and_flagged_when_no_figure_was_read():
    d = pymupdf.open()
    page = d.new_page(width=595, height=842)
    page.insert_text((40, 60), "Scope 1 and Scope 2 emissions over five years", fontsize=11)
    for i in range(60):
        page.draw_rect(pymupdf.Rect(60 + 8 * i, 400 - 3 * i, 66 + 8 * i, 400), fill=(0.2, 0.5, 0.2))
    plain = d.new_page(width=595, height=842)
    plain.insert_text((40, 60), "The board met six times and reviewed governance matters.", fontsize=11)
    doc = open_document(d.tobytes())
    assert [p.chart for p in doc.pages] == [True, False]
    flags = evaluate([], report_year=2024, assurance=Assurance(), claims=Claims(), conflicts=[], history={}, chart_pages=[1])
    hit = next(f for f in flags if f.code == "FIGURES_IN_CHART")
    assert hit.evidence == {"page": 1, "pages": [1]} and "Page 1" in hit.detail
    assert not any(f.code == "FIGURES_IN_CHART" for f in evaluate([], report_year=2024, assurance=Assurance(), claims=Claims(), conflicts=[], history={}))
