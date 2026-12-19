from greenorb_worker.metrics import match_metric
from greenorb_worker.pdf import open_document
from greenorb_worker.tables import extract_page


def test_label_matching():
    assert match_metric("Total Scope 1 emissions (Break-up of the GHG into CO2, CH4)") == "ghg_scope1"
    assert match_metric("Emissions from Purchased Electricity (Scope 2)*") == "ghg_scope2"
    assert match_metric("Scope 2 (market-based)") == "ghg_scope2_market"
    assert match_metric("Emissions from Indirect Sources (Scope 3)*") == "ghg_scope3"
    assert match_metric("Scope 3 Category 1: Purchased goods") is None
    assert match_metric("Total Scope 1 and Scope 2 emissions per rupee of turnover") is None
    assert match_metric("Other indirect emissions (e.g. third-party transportation)") is None
    assert match_metric("Total energy consumed from renewable sources (A+B+C)") is None
    assert match_metric("Total energy consumed (A+B+C+D+E+F)") == "energy_total"
    assert match_metric("Total volume of water withdrawal (in kilolitres)") == "water_withdrawal"


def test_brsr_table_extraction(brsr_pdf):
    doc = open_document(brsr_pdf)
    cands = extract_page(doc.page(2), doc_year=2024)
    got = {(c.metric, c.fiscal_year): c for c in cands}
    assert got[("ghg_scope1", 2024)].value == 856434
    assert got[("ghg_scope1", 2023)].value == 711746
    assert got[("ghg_scope2", 2024)].value == 83179
    assert got[("ghg_scope2", 2023)].value == 72053
    # the intensity row must not be read as an absolute total
    assert not any(c.metric == "ghg_scope12_total" for c in cands)
    assert all(c.page == 2 and c.grounded for c in cands)
    assert "8,56,434" in got[("ghg_scope1", 2024)].quote


def test_current_year_columns_are_redated_when_the_tables_fix_the_report_year():
    """The cover suggests 2026, a table with explicit periods says FY2024-25: 'Current year' columns follow the tables."""
    from greenorb_worker.pdf import open_document
    from greenorb_worker.pipeline import read_tables
    from tests.conftest import make_pdf
    cover = [(40, 80, "Annual Report"), (40, 100, "Published 2026. Outlook 2026. AGM 2026.")]
    explicit = [(40, 100, "Parameter"), (250, 100, "Unit"), (400, 100, "FY 2024-25"), (480, 100, "FY 2023-24"),
                (40, 114, "Total Scope 1 emissions"), (250, 114, "tCO2e"), (400, 114, "9,000"), (480, 114, "8,000")]
    relative = [(40, 100, "Parameter"), (250, 100, "Unit"), (400, 100, "Current year"), (480, 100, "Previous year"),
                (40, 114, "Total volume of water withdrawal"), (250, 114, "kilolitres"), (400, 114, "70,000"), (480, 114, "60,000")]
    table, year, *_ = read_tables(open_document(make_pdf([cover, explicit, relative])))
    assert year == 2025
    water = {c.fiscal_year: c.value for c in table if c.metric == "water_withdrawal"}
    assert water == {2025: 70000.0, 2024: 60000.0}
