"""An LLM reading counts only when the number is printed on the page beside the right label."""
from greenorb_worker.extract_llm import _to_candidate, label_quality, locate_value, pack_pages
from greenorb_worker.pdf import open_document
from tests.conftest import make_pdf

TABLE = [
    (360, 90, "FY 2023-24"), (460, 90, "FY 2022-23"), (40, 100, "Parameter"), (200, 100, "Unit"),
    (40, 120, "Total Scope 1 emissions"), (200, 120, "tCO2e"), (360, 120, "8,56,434"), (460, 120, "7,11,746"),
    (40, 140, "Total Scope 2 emissions"), (200, 140, "tCO2e"), (360, 140, "83,179"), (460, 140, "72,053"),
    (40, 160, "Total energy consumed"), (200, 160, "GJ"), (360, 160, "12.34"), (460, 160, "11.02"),
    (40, 300, "Our value chain (Scope 3) emissions were 2,45,000 tCO2e in FY 2023-24, mostly purchased goods."),
    (300, 500, "61,500"),  # a chart data label with nothing beside it
    (40, 700, "Water"), (40, 760, "Total volume of water withdrawal (kilolitres)"), (360, 760, "4,56,789"),
]


def doc():
    return open_document(make_pdf([[(40, 80, "Cover page of the report with enough text to count as a page.")], TABLE]))


def read(metric, value, unit="tCO2e", page=2, **extra):
    item = {"metric": metric, "fiscal_year": 2024, "period_label": "FY 2023-24", "value": value, "unit": unit, "page": page, **extra}
    return _to_candidate(item, doc(), "us", [1, 2], "test")


def test_number_beside_its_label_is_grounded():
    c = read("ghg_scope1", "8,56,434")
    assert (c.status, c.grounded, c.page, c.value) == ("extracted", True, 2, 856434.0)
    assert c.confidence >= 0.65
    prose = read("ghg_scope3", "2,45,000")
    assert prose.status == "extracted" and "Scope 3" in prose.quote


def test_number_under_another_scopes_label_is_rejected():
    c = read("ghg_scope2", "8,56,434")  # the Scope 1 figure returned as Scope 2
    assert (c.status, c.grounded) == ("rejected", False)
    assert "different scope" in " ".join(c.notes)
    assert read("ghg_scope1", "83,179").status == "rejected"


def test_digits_alone_do_not_ground_a_number():
    c = read("energy_total", "1,234", unit="TJ")  # the page prints 12.34
    assert (c.status, c.grounded) == ("rejected", False)
    assert read("energy_total", "12.34", unit="TJ").status == "extracted"
    assert read("energy_total", "12.34", unit="GJ") is None   # 3 MWh is not a company's year (units.TOTAL_MIN)


def test_number_without_a_label_is_kept_at_low_confidence():
    c = read("ghg_scope1", "61,500")
    assert c.status == "extracted" and c.confidence <= 0.45
    assert "label is not beside it" in " ".join(c.notes)


def test_invented_number_and_wrong_page_are_handled():
    assert read("ghg_scope1", "9,99,999").status == "rejected"
    moved = read("ghg_scope1", "8,56,434", page=1)
    assert moved.page == 2 and "Model cited page 1" in " ".join(moved.notes)


def test_the_llm_cannot_supply_intensities():
    assert read("intensity_ghg_revenue", "19.06", unit="tCO2e/crore") is None


def test_period_not_on_the_page_lowers_confidence():
    base = read("water_withdrawal", "4,56,789", unit="kilolitres")
    other = read("water_withdrawal", "4,56,789", unit="kilolitres", period_label="FY 2019-20")
    assert other.confidence < base.confidence and "is not printed on page 2" in " ".join(other.notes)


def test_label_quality_rules():
    assert label_quality("ghg_scope1", "Total Scope 1 emissions tCO2e 8,56,434") == "label"
    assert label_quality("ghg_scope1", "Direct GHG emissions 8,56,434") == "label"
    assert label_quality("ghg_scope1", "Total Scope 2 emissions 83,179") == "wrong_label"
    assert label_quality("ghg_scope2_market", "Scope 2 (market-based) 150") == "label"
    assert label_quality("ghg_scope12_total", "Total Scope 1 and Scope 2 emissions 9,39,613") == "label"
    assert label_quality("ghg_scope2", "Total Scope 1 and Scope 2 emissions 9,39,613") == "wrong_label"
    assert label_quality("ghg_scope1", "tCO2e 8,56,434", "Total Scope 1 emissions (Break-up of the GHG into CO2,") == "label"
    assert label_quality("ghg_scope2", "Total Scope 2 emissions 83,179", "Total Scope 1 emissions 8,56,434") == "label"
    assert label_quality("ghg_scope3", "61,500") == "bare"
    assert label_quality("waste_generated", "Total energy consumed 12.34") == "bare"


def test_locate_prefers_a_labelled_occurrence_and_reports_missing():
    d = doc()
    assert locate_value(d, "83,179", 83179.0, [1, 2], "us", "ghg_scope2")[::2] == (2, "label")
    assert locate_value(d, "5", 5.0, [1], "us", "ghg_scope1") == (None, None, "missing")


def test_pages_cut_or_left_out_are_reported():
    long_page = [(40, 60 + 9 * i, f"Scope 1 emissions line {i} with figures 1,234 and words to fill the page") for i in range(80)]
    d = open_document(make_pdf([long_page, long_page, long_page]))
    dropped = {}
    batches = pack_pages(d, [1, 2, 3], 2000, 2, dropped)
    assert len(batches) == 2
    assert dropped == {"cut": [1, 2, 3], "left_out": [3]}
