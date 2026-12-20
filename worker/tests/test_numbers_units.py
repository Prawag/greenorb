import pytest

from greenorb_worker.numbers import detect_locale, detect_report_year, find_periods, parse_number, parse_period
from greenorb_worker.units import match_unit


@pytest.mark.parametrize("raw,locale,expected", [
    ("3,289.5", "us", 3289.5),
    ("8,56,434", "us", 856434),          # Indian lakh grouping
    ("12,34,56,789.5", "us", 123456789.5),
    ("1.234.567,89", "us", 1234567.89),  # unambiguous European
    ("1.234", "eu", 1234),
    ("1.234", "us", 1.234),
    ("1 234 567", "us", 1234567),
    ("164,236¹", "us", 164236),          # footnote marker
    ("(1,200)", "us", -1200),
    ("15000", "us", 15000),              # the v3 bug multiplied anything containing "000" by 1000
    ("-", "us", None), ("NA", "us", None), ("Nil", "us", None), ("Not applicable", "us", None), ("abc", "us", None),
])
def test_parse_number(raw, locale, expected):
    assert parse_number(raw, locale) == expected


@pytest.mark.parametrize("token,year", [
    ("FY23", 2023), ("FY2024-25", 2025), ("FY 2023-24", 2024), ("2021-22", 2022), ("F.Y. 2023–2024", 2024), ("CY2022", 2022), ("2023", 2023),
])
def test_parse_period(token, year):
    assert parse_period(token)[0] == year


def test_find_periods_tolerates_glued_footnotes():
    assert [y for y, _ in find_periods("FY 2024-2552 FY 2023-2453")] == [2025, 2024]


def test_detect_locale():
    assert detect_locale("1.234.567,89 and 2.345,6 and 3,5% and 12,1%") == "eu"
    assert detect_locale("1,234,567.89 and 2,345.6 and 3.5%") == "us"


def test_report_year_from_brsr_statement():
    assert detect_report_year(["Financial Year for which reporting is being done: 2023-24"])[0] == 2024


@pytest.mark.parametrize("text,family,factor", [
    ("Metric tonnes of CO2 equivalent", "ghg", 1),
    ("MT CO2e", "ghg", 1),                 # BRSR: MT = metric tonnes, NOT megatonnes
    ("MtCO2e", "ghg", 1e6),               # Mt = megatonnes
    ("Million tonnes CO2e", "ghg", 1e6),
    ("Emissions Category (MMT CO2e)", "ghg", 1e6),
    ("ktCO2e", "ghg", 1e3),
    ("'000 tCO2e", "ghg", 1e3),
    ("kg CO2e", "ghg", 1e-3),
    ("GJ", "energy", 0.277777778),
    ("Giga Joules", "energy", 0.277777778),
    ("PJ", "energy", 277777.778),
    ("MWh", "energy", 1),
    ("kWh", "energy", 1e-3),
    ("kilolitres", "water", 1),
    ("Megalitres", "water", 1000),
    ("ML", "water", 1000),
    ("m³", "water", 1),
    ("metric tonnes", "waste", 1),
])
def test_units(text, family, factor):
    u = match_unit(text, family)
    assert u is not None and u.factor == pytest.approx(factor)


def test_mt_is_flagged_ambiguous():
    assert match_unit("MT CO2e", "ghg").ambiguous
    assert not match_unit("Metric tonnes", "ghg").ambiguous


def test_template_phrase_is_not_a_unit():
    assert match_unit("Details of total energy consumption (in Joules or multiples)", "energy") is None


def test_scale_words_cover_indian_and_si_captions():
    from greenorb_worker.units import scale_label
    cases = {
        "Water (all figures in lakh kilolitres)": (1e5, "lakh"), "in Lakh KL": (1e5, "lakh"), "lacs of kL": (1e5, "lakh"),
        "Energy (crore kWh)": (1e7, "crore"), "in million GJ": (1e6, "million"), "(Mn) GJ": (1e6, "million"),
        "GJ ('000)": (1e3, "thousand"), "thousand GJ": (1e3, "thousand"), "kL in thousands": (1e3, "thousand"),
        "billion litres": (1e9, "billion"),
        # money amounts and intensity denominators are not scales
        "tCO2e per ₹ crore of turnover": (1.0, None), "kL / Rs. lakh": (1.0, None), "₹ in crore": (1.0, None),
        "per million USD revenue": (1.0, None), "Metric tonnes of CO2 equivalent": (1.0, None), "GJ": (1.0, None), None: (1.0, None),
    }
    for text, want in cases.items():
        assert scale_label(text) == want, text


def test_scaled_unit_labels_are_not_scaled_twice():
    from greenorb_worker.pdf import Cell, Page, Row
    from greenorb_worker.tables import extract_page

    def page(label, unit, value):
        rows = [Row(100, [Cell(40, 90, "Parameter"), Cell(250, 280, "Unit"), Cell(400, 450, "FY 2024-25")]),
                Row(114, [Cell(40, 200, label), Cell(250, 330, unit), Cell(400, 450, value)])]
        return Page(number=1, text="", rows=rows, width=595)

    got = lambda *a: [c.value for c in extract_page(page(*a), doc_year=2025)]
    assert got("Total Scope 1 emissions", "million tonnes CO2e", "1.2") == [1.2e6]
    assert got("Total volume of water withdrawal", "million litres", "40") == [40e3]
    assert got("Total volume of water withdrawal", "lakh kilolitres", "12.5") == [1.25e6]
    assert got("Total energy consumed (A+B+C)", "thousand GJ", "500") == [round(500e3 * 0.277777778, 4)]
    assert got("Total energy consumed (A+B+C)", "GJ", "500") == [round(500 * 0.277777778, 4)]


def test_tiny_company_totals_are_flagged():
    from greenorb_worker.flags import evaluate
    from greenorb_worker.signals import Assurance, Claims
    from greenorb_worker.tables import Candidate
    c = Candidate("water_withdrawal", 2025, 12.5, "m3", "12.5", "kilolitres", 4, "Total volume of water withdrawal | 12.5")
    ok = Candidate("ghg_scope1", 2025, 5000.0, "tCO2e", "5,000", "tCO2e", 4, "q")
    flags = evaluate([c, ok], report_year=2025, assurance=Assurance(), claims=Claims(), conflicts=[], history={})
    hit = [f for f in flags if f.code == "UNIT_SCALE_SUSPECT"]
    assert len(hit) == 1 and hit[0].metric == ("water_withdrawal", 2025) and hit[0].evidence["page"] == 4


def test_report_year_prefers_title_and_year_end_over_target_years():
    from greenorb_worker.numbers import detect_report_year as d
    cases = [
        ("Sustainability Report 2024\nOur 2025 goals: 2025 water target, 2025 waste target\nOn track for 2025", 2024, "title"),
        ("Integrated Annual Report 2024-25\nNet zero by 2040. 2030 targets.", 2025, "title"),
        ("ESG Report FY23", 2023, "title"),
        ("Sustainability Report 23-24", 2024, "title"),
        ("Business Responsibility & Sustainability Report\nfor the financial year ended 31st March, 2025", 2025, "year_ended"),
        ("Annual Report and Accounts\nFor the year ended 31 December 2023", 2023, "year_ended"),
        ("Climate Report\nPublished in 2024. Covering 2023 2023 2023 performance. Roadmap 2030", 2023, "cover_pages"),
        ("Our Vision 2030\nSustainability Report", None, "hint"),
    ]
    for text, year, method in cases:
        got = d([text])
        assert (got[0], got[2]) == (year, method), text
    assert d(["Financial Year for which reporting is being done: 2023-24", "Sustainability Report 2022"])[2] == "brsr_statement"
    assert d(["no years here"], hint=2021) == (2021, None, "hint")


def test_resources_too_small_for_the_workforce_are_flagged():
    from greenorb_worker.flags import evaluate
    from greenorb_worker.signals import Assurance, Claims
    from greenorb_worker.tables import Candidate
    c = lambda m, v, unit="m3": Candidate(m, 2025, v, unit, str(v), unit, 29, "q")
    run = lambda *cs: [f for f in evaluate(list(cs), report_year=2025, assurance=Assurance(), claims=Claims(), conflicts=[], history={}) if f.code == "UNIT_SCALE_SUSPECT"]
    staff = c("employees_total", 15138, "people")
    hit = run(c("water_withdrawal", 5892.2), c("ghg_scope1", 26676819, "tCO2e"), staff)    # Coal India, water in lakh kL read as kL
    assert len(hit) == 1 and hit[0].metric == ("water_withdrawal", 2025) and hit[0].evidence["employees"] == 15138
    assert run(c("water_withdrawal", 900000.0), staff) == []
    assert run(c("energy_total", 1200.0, "MWh"), staff)[0].metric == ("energy_total", 2025)
    assert run(c("water_withdrawal", 200.0), c("employees_total", 40, "people")) == []              # too few staff to judge
