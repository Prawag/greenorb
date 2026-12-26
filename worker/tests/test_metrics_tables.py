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


def test_reported_intensity_labels_and_ratio_units():
    from greenorb_worker.metrics import METRICS, match_intensity, match_metric
    from greenorb_worker.units import ratio_unit
    assert match_intensity("Total Scope 1 and Scope 2 emissions per rupee of turnover") == "intensity_ghg_revenue"
    assert match_intensity("Energy intensity per rupee of turnover (Total energy consumed / Revenue from operations)") == "intensity_energy_revenue"
    assert match_intensity("Water intensity per rupee of turnover") == "intensity_water_revenue"
    for other in ["Total Scope 1 and Scope 2 emission intensity per rupee of turnover adjusted for Purchasing Power Parity (PPP)",
                  "Total Scope 1 and Scope 2 emission intensity in terms of physical output", "Total Scope 3 emissions per rupee of turnover",
                  "Energy intensity (optional) - the relevant metric may be selected by the entity", "Emissions per employee", "Revenue from operations"]:
        assert match_intensity(other) is None, other
        assert match_metric(other) is None, other  # and still never an absolute total
    label = "Total Scope 1 and Scope 2 emissions per rupee of turnover"
    assert ratio_unit("tCO2e/crore", label, "ghg").factor == 1.0
    assert ratio_unit("Metric tonnes of CO2 equivalent", label, "ghg").factor == 1e7           # per rupee
    assert ratio_unit("MT CO2e / Rs. lakh", label, "ghg").factor == 100.0
    assert ratio_unit("kL / INR million", "Water intensity per rupee of turnover", "water").factor == 10.0
    assert round(ratio_unit("GJ / Rs. crore", "Energy intensity per rupee of turnover", "energy").factor, 6) == 0.277778
    assert ratio_unit("tCO2e/USD million", "GHG intensity per revenue", "ghg") is None            # not rupees
    assert ratio_unit("", "Scope 1 and 2 intensity per rupee of turnover", "ghg") is None         # no numerator unit
    assert ratio_unit("tCO2e", "Emission intensity per revenue", "ghg") is None                  # currency not stated
    assert METRICS["intensity_ghg_revenue"].kind == "intensity" and METRICS["intensity_ghg_revenue"].of == "ghg"


def test_catalogue_copies_are_identical():
    from pathlib import Path
    root = Path(__file__).resolve().parents[2]
    worker, api = root / "worker/greenorb_worker/metrics_catalog.json", root / "Backend/src/metrics.catalog.json"
    assert worker.read_bytes() == api.read_bytes()


def test_a_heading_with_a_base_year_or_a_target():
    from greenorb_worker.pdf import Cell, Row
    from greenorb_worker.tables import _header_columns
    row = lambda *t: Row(y=10, cells=[Cell(100 + 60 * k, 130 + 60 * k, x) for k, x in enumerate(t)])  # noqa: E731
    years = lambda *t: [c.year for c in _header_columns(row(*t), 2024)]  # noqa: E731
    assert years("2012", "2022", "2023", "2024") == [2012, 2022, 2023, 2024]
    assert years("2024", "2023", "2019", "2030") == [2024, 2023, 2019, 2030]
    assert years("2024", "2023", "2022 (base year)") == [2024, 2023, 2022]
    assert years("20242", "2023", "20221") == [2024, 2023, 2022]
    assert years("20151", "20234", "20312") == []                    # figures without separators
    assert years("2001", "2024", "1998") == []                       # in no order: figures that look like years


def _read(cells, year):
    from tests.conftest import make_pdf
    cands = extract_page(open_document(make_pdf([cells])).page(1), doc_year=year)
    return {(c.metric, c.fiscal_year): c.value for c in cands}


def test_columns_that_say_whose_year_it_is():
    """Ford Otosan 2022: a plant in Romania joined in 2022. A dash is a year's cell as well: read by count, 2021's figure became 2020's."""
    xs = (250, 310, 370, 430, 490)
    got = _read([(40, 100, "Greenhouse Gas Emissions (ton CO2e)"), *zip(xs, [100] * 5, ("2020 TR", "2021 TR", "2022 TR", "2022 RO", "2022 Total")),
                 (40, 114, "Scope 1"), *zip(xs, [114] * 5, ("80,098", "88,051", "92,464", "22,460", "114,924")),
                 (40, 128, "Scope 3"), *zip(xs, [128] * 5, ("-", "76,923,524", "78,263,847", "12,962,446", "91,226,293"))], 2023)
    assert {k: v for k, v in got.items() if v} == {("ghg_scope1", 2020): 80098, ("ghg_scope1", 2021): 88051, ("ghg_scope1", 2022): 114924,
                                                   ("ghg_scope3", 2021): 76923524, ("ghg_scope3", 2022): 91226293}


def test_a_column_for_the_change_between_two_years():
    """3M's 2024 report ends in 2023: "RY-2023 | RY-2022 | RY-2021 | 2022-2023"."""
    xs = (300, 370, 440, 510)
    got = _read([(40, 100, "Metric"), (200, 100, "Metric units"), *zip(xs, [100] * 4, ("RY-2023", "RY-2022", "RY-2021", "2022-2023")),
                 (40, 114, "Total energy use"), (200, 114, "MWh"), *zip(xs, [114] * 4, ("7,510,000", "8,190,000", "8,370,000", "-8.30"))], 2024)
    assert got == {("energy_total", 2023): 7510000, ("energy_total", 2022): 8190000, ("energy_total", 2021): 8370000}


def test_a_second_table_with_one_year_of_its_own():
    """CRISIL: the only column of the lower table stands where the upper one has 2021."""
    got = _read([(40, 100, "Parameter"), (300, 100, "2023"), (380, 100, "2022"), (460, 100, "2021"),
                 (40, 114, "Total volume of water withdrawal (in kilolitres)"), (300, 114, "30,000"), (380, 114, "28,000"), (460, 114, "12,000"),
                 (40, 200, "Water withdrawal at our own offices"),
                 (40, 214, "Parameter"), (460, 214, "2023"),
                 (40, 228, "Total volume of water withdrawal (in kilolitres)"), (460, 228, "7,404")], 2023)
    assert got[("water_withdrawal", 2021)] == 12000 and got[("water_withdrawal", 2023)] in (30000, 7404)


def test_the_parent_its_subsidiaries_and_their_sum():
    """Granules: three columns under each year. The company's figure is the sum."""
    xs = (230, 285, 340, 400, 455, 510)
    got = _read([(40, 86, "GHG Emissions Profile, tCO2 eq"), (250, 86, "Emission Profile for FY 23"), (420, 86, "Emission Profile for FY 24"),
                 *zip(xs, [100] * 6, ("GIL", "All", "GIL", "GIL", "All", "GIL")),
                 (40, 128, "Total Scope 1 emissions"), *zip(xs, [128] * 6, ("56,265", "1,551", "57,816", "56,254", "2,001", "58,254")),
                 (40, 142, "Total Scope 3 emissions"), *zip(xs, [142] * 6, ("6,14,113", "11,123", "6,25,236", "6,33,837", "32,857", "6,66,694"))], 2024)
    assert got == {("ghg_scope1", 2023): 57816, ("ghg_scope1", 2024): 58254, ("ghg_scope3", 2023): 625236, ("ghg_scope3", 2024): 666694}


def test_a_bare_total_belongs_to_the_block_above_it():
    """Evonik: "Total 4,381" closes Scope 1; the line under it, "Scope 2", begins the next block."""
    xs = (300, 380, 460)
    got = _read([(40, 86, "in thousand metric tons CO2e"), (300, 100, "2021"), (380, 100, "2022"), (460, 100, "2023"),
                 (40, 114, "Scope 1"), (40, 128, "Gas"), *zip(xs, [128] * 3, ("1,881", "1,892", "1,871")), (40, 142, "Coal"), *zip(xs, [142] * 3, ("2,500", "2,329", "1,971")),
                 (40, 156, "Total"), *zip(xs, [156] * 3, ("4,381", "4,221", "3,842")),
                 (40, 170, "Scope 2"), (40, 184, "Purchased electricity"), *zip(xs, [184] * 3, ("979", "905", "801")), (40, 198, "Purchased steam"), *zip(xs, [198] * 3, ("937", "852", "736")),
                 (40, 212, "Total"), *zip(xs, [212] * 3, ("1,916", "1,757", "1,537"))], 2023)
    assert {y: v for (m, y), v in got.items() if m == "ghg_scope1"} == {2021: 4_381_000, 2022: 4_221_000, 2023: 3_842_000}
    assert {y: v for (m, y), v in got.items() if m == "ghg_scope2"} == {2021: 1_916_000, 2022: 1_757_000, 2023: 1_537_000}
