"""Figures that two blind readers objected to on 25 December 2026, and what is now seen on their pages.

Each test is a page of a real report, cut down to the lines that matter. Before these rules, 20 of 728 public figures
sampled that day were wrong; each of them is one of the kinds below."""
from greenorb_worker.audit import settle
from greenorb_worker.evidence import look, method_below
from greenorb_worker.numbers import parse_number


def see(lines, quote, raw, year, metric="ghg_scope1", *, method="table", doc=None, factor=1.0, company="X Corp"):
    row = dict(id=1, metric=metric, fiscal_year=year, value=parse_number(raw, "us") * factor, raw_value=raw, raw_unit=None, quote=quote, method=method, period_label=str(year), report_id=1, page=1)
    return look(row, "\n".join(lines), company=company, aliases=[], doc_year=doc)


def test_a_dash_is_a_years_cell_too():
    page = ["Greenhouse Gas Emissions (ton CO2e) 2020 TR 2021 TR 2022 TR 2022 RO 2022 Total (TR+RO) Performance Indicators",
            "Scope 1 80,098 88,051 92,464 22,460 114,924", "Scope 3 - 76,923,524 78,263,847 12,962,446 91,226,293"]
    row = "Scope 3 | - 76,923,524 78,263,847 12,962,446 91,226,293"
    wrong = see(page, row, "76,923,524", 2020, "ghg_scope3")
    assert (wrong.year, wrong.fiscal_year, wrong.counted) == ("conflict", 2021, True)
    assert see(page, row, "76,923,524", 2021, "ghg_scope3").firm
    assert see(page, row, "78,263,847", 2022, "ghg_scope3").label == "part"             # one country's, beside the total of both
    assert see(page, row, "91,226,293", 2022, "ghg_scope3").label == "total"


def test_the_change_between_two_listed_years_is_no_year():
    page = ["Who we are How we work Metric tables | 3M 2024 Global Impact Report 132", "Metric Metric units RY-2023 RY-2022 RY-2021 2022-2023 Boundary & scope", "annual", "change, %",
            "Total energy use MWh 7,510,000 8,190,000 8,370,000 -8.30 Total won't match exactly to categories below."]
    k = see(page, "Total energy use | MWh | 7,510,000", "7,510,000", 2024, "energy_total", doc=2024)
    assert (k.year, k.fiscal_year) == ("conflict", 2023)


def test_the_parent_its_subsidiaries_and_their_sum():
    page = ["Granules GHG Emissions Profile, tCO2 eq Emission Profile for FY 23 Emission Profile for FY 24", "GIL GIL GIL GIL GIL All", "Standalone All Subsidiaries Consolidated Standalone Subsidiaries Consolidated",
            "Scope 1 Direct emissions (Coal, Fuels) 56,265 1,551 57,816 56,254 2,001 58,254"]
    row = "Scope 1 Direct emissions (Coal, Fuels) | 56,265 1,551 57,816 56,254 2,001 58,254"
    assert see(page, row, "56,265", 2023).label == "part" and see(page, row, "2,001", 2024).label == "part"
    assert see(page, row, "57,816", 2023).label == "total"


def test_one_of_many_blocks_with_the_same_rows():
    page = ["METRIC UNIT 2016 2017 2018 2019 2020", "Creole Trail Pipeline (CTPL)", "Scope 1 GHG emissions Metric tons CO2e 43,663 121,729 146,451 142,997 121,189",
            "Sabine Pass Liquefaction (SPL)54", "Scope 1 methane (CH4) Metric tons CH4 421 998 981 706 1,199", "Scope 1 GHG emissions Metric tons CO2e 1,259,299 3,383,960 4,197,628 5,093,679 4,129,653",
            "Corpus Christi Pipeline (CCPL)", "Scope 1 GHG emissions Metric tons CO2e - - - 63,574 78,373", "Midship Pipeline Company (MPC)55", "Scope 1 GHG emissions Metric tons CO2e - - - - 25,817"]
    k = see(page, "Scope 1 GHG emissions | Metric tons CO2e | 1,259,299 3,383,960 4,197,628 5,093,679 4,129,653", "3,383,960", 2017)
    assert not k.whole and "4 rows" in k.why["whole"]                                 # the largest of the parts is not the company
    group = ["METRIC UNIT 2019 2020", "Group", "Scope 1 GHG emissions tCO2e 300 330", "Steel", "Scope 1 GHG emissions tCO2e 180 200", "Cement", "Scope 1 GHG emissions tCO2e 120 130"]
    assert see(group, "Scope 1 GHG emissions | tCO2e | 300 330", "330", 2020).whole      # what the others add up to is
    assert not see(group, "Scope 1 GHG emissions | tCO2e | 180 200", "200", 2020).whole


def test_the_method_of_a_scope_2_row_can_stand_below_its_figures():
    page = ["2018 2019", "(metric tons)", "Absolute indirect GHG Emissions 808,169 808,272", "(Scope 2 – Market Based)", "Absolute indirect GHG Emissions 815,627 806,232", "(Scope 2 – Location Based)"]
    assert method_below(page, 4) == "location" and method_below(page, 2) == "market"
    k = see(page, "(Scope 2 – Market Based) Absolute indirect GHG Emissions | 815,627 806,232", "815,627", 2018, "ghg_scope2_market")
    assert k.metric == "ghg_scope2_location"
    above = ["2018 2019", "Scope 2 (market-based)", "Emissions 808,169 808,272", "Scope 2 (location-based)", "Emissions 815,627 806,232", "Scope 3 (other)"]
    assert method_below(above, 2) is None                                             # here the words stand above their figures


def test_one_source_of_a_scope_is_not_the_scope():
    page = ["ENVIRONMENT 2020 2019 2018", "million metric tons CO2e", "Scope 1 GHG Emissions 4.5 5.3 5.4", "Scope 1 Emissions by Source", "Combustion 3.6 3.9 3.6", "Flaring 0.5 1.0 1.2"]
    assert see(page, "Scope 1 Emissions by Source Combustion | 3.6 3.9 3.6", "3.6", 2020, factor=1e6).label == "part"
    assert see(page, "Scope 1 GHG Emissions | 4.5 5.3 5.4", "4.5", 2020, factor=1e6).proven


def test_a_change_told_in_a_sentence_and_a_category_in_brackets():
    page = ["emissions reduced from 515,384 MT CO2e in 2019 to", "391,346 MT CO2e in 2021 and our Scope 2 from 271,207", "to 215,996 MT CO2e respectively."]
    assert see(page, "391,346 MT CO2e in 2021 and our Scope 2 from | 271,207", "271,207", 2021, "ghg_scope2").label == "part"
    page = ["305-3 Gross other indirect (scope 3) GHG emissions: 63 mtCO2e (waste generated in operations), 21,695 mtCO2e (business air travel)"]
    assert see(page, page[0], "63", 2023, "ghg_scope3", method="prose").label == "part"


def test_water_of_stressed_areas_with_the_main_tables_formula():
    page = ["Parameter 2023 2022 2021", "Total water discharged (in kilolitres) 9,971 18,976 7,228.5", "26(c). Details of water withdrawal/consumption/discharge in water stress areas", "Parameter 2023",
            "Water withdrawal by source (in kilolitres)", "(i) Surface water 0", "(iii) Third party water 7,404.58", "Total volume of water withdrawal (in kilolitres) (i + ii + iii + iv + v) 7,404.58"]
    k = see(page, "Total volume of water withdrawal (in kilolitres) (i + ii + iii + iv + v) | 7,404.58", "7,404.58", 2021, "water_withdrawal")
    assert k.label == "part" and "water-stressed" in k.why["label"]
    assert k.fiscal_year == 2023                                                      # and the only year over it is 2023


def _company(*figures):
    """Settle figures of one company: (id, report, report year, metric, year, value, page lines, quote)."""
    rows, pages = [], {}
    for i, report, covers, metric, year, value, lines, quote in figures:
        raw = f"{value:,}"
        rows.append(dict(id=i, metric=metric, fiscal_year=year, value=float(value), raw_value=raw, raw_unit="tonnes", quote=quote, method="table", period_label=str(year),
                         report_id=report, report_year=covers, page=i, verified=False, rank=(0,)))
        pages[i] = "\n".join(lines)
    return settle(rows, look_at=lambda r: look(r, pages[r["id"]], company="X Corp", aliases=[], doc_year=r["report_year"])).holds


def test_a_year_only_seen_above_the_row_waits_for_another_report():
    loose = ["GHG emissions (tCO2e), 2019 to 2024", "Scope 1 tCO2e 11,200 12,345"]
    counted = ["GHG emissions (tCO2e) 2025 2024 2023", "Scope 1 tCO2e 13,000 12,345 11,900"]
    first = (1, 7, 2024, "ghg_scope1", 2024, 12_345, loose, "Scope 1 | tCO2e | 11,200 12,345")
    assert "could not be counted" in _company(first)[1][1]
    assert 1 not in _company(first, (2, 8, 2025, "ghg_scope1", 2024, 12_345, counted, "Scope 1 | tCO2e | 13,000 12,345 11,900"))


def test_next_years_report_repeats_the_segments_row_too():
    segments = ["GHG emissions – by business segment", "‘000 tonnes CO2e", "2018 2019 2020", "Grocery", "Scope 2 263 261 252", "Sugar", "Scope 2 234 142 112", "Retail", "Scope 2 145 140 114"]
    again = ["Emissions in our Sugar business (‘000 tonnes CO2e) 2019 2020 2021", "Scope 2 142 112 101"]
    held = _company((1, 7, 2020, "ghg_scope2", 2019, 142, segments, "Scope 2 | 234 142 112"), (2, 8, 2021, "ghg_scope2", 2019, 142, again, "Scope 2 | 142 112 101"))
    assert 1 in held


def test_the_scope_can_stand_below_its_figure():
    page = ["Sustainability Performance 2024", "Greenhouse Gas 12,008.06", "Emissions (Scope 1) tonnes of carbon dioxide", "equivalent (tCO2e)", "Greenhouse Gas 57,598.90", "Emissions (Scope 2) tonnes of carbon dioxide", "equivalent (tCO2e)"]
    k = see(page, "Emissions (Scope 1) Greenhouse Gas | 57,598.90", "57,598.90", 2024)
    assert k.label == "part" and "Scope 2" in k.why["label"]
    assert see(page, "Greenhouse Gas Emissions (Scope 2) | 57,598.90", "57,598.90", 2024, "ghg_scope2").label == "total"
    above = ["2023 2024", "Emissions (Scope 1)", "Greenhouse Gas 12,008 11,900", "Emissions (Scope 2)", "Greenhouse Gas 57,598 57,000", "Emissions (Scope 3)", "Greenhouse Gas 99,000 98,000"]
    assert see(above, "Emissions (Scope 2) Greenhouse Gas | 57,598 57,000", "57,000", 2024, "ghg_scope2").label == "total"


def test_labels_that_cover_more_or_less_than_they_seem_to():
    from greenorb_worker.metrics import match_metric
    assert match_metric("Total scope 1, 2 (location-based), 3 emissions") is None
    assert match_metric("Total (Scope 1, 2 [market-based], and 3 [total])") is None
    assert match_metric("Scope 1 (direct) and Scope 2 (indirect) emissions") == "ghg_scope12_total"
    assert match_metric("Scope 2 (indirect) and Scope 3 (other)") is None
    assert match_metric("Total energy consumption from within the organization (non renewable)") is None
    assert match_metric("Total energy consumption (renewable and non-renewable)") == "energy_total"


def test_a_table_for_each_business_under_its_name():
    page = ["Oil Sands Mining and Upgrading", "Water consumption (million m3) 2017 2018 2019", "Fresh water consumption 70.3 73.6 59.1", "International Exploration and Production", "Water consumption (million m3) 2017 2018 2019", "Total water consumption1 16.4 16.8 23.7"]
    k = see(page, "Total water consumption1 | 16.4 16.8 23.7", "16.8", 2018, "water_consumption", factor=1e6)
    assert not k.whole and "International Exploration" in k.why["whole"]
    one = ["Environmental Performance Data", "Water consumption (million m3) 2017 2018 2019", "Total water consumption 86.7 90.4 82.8", "Our People", "Employees 2017 2018 2019", "Total 10 11 12"]
    assert see(one, "Total water consumption | 86.7 90.4 82.8", "90.4", 2018, "water_consumption", factor=1e6).whole


def test_a_note_that_says_which_part_and_a_share_below():
    page = ["Parameter FY 2022-23 (Current Financial Year) FY 2021-22 (Previous Financial Year)", "Total Waste generated (in metric tonnes)", "Total (A+B + C + D + E + F + G + H) 18.46* 5.307*", "*Data pertains to the Mumbai corporate office"]
    assert see(page, "Total (A+B + C + D + E + F + G + H) | 18.46* 5.307*", "18.46*", 2023, "waste_generated").label == "part"
    page = ["Metric 2019 2023 2024 2025", "Refrigerants emissions", "*Scope 1 and 2 market-based method Tonnes of CO2e 30,681 85,330 62,210 78,008", "% of total Scope 1 and 2 (market-based) emissions 3% 9% 7% 12%"]
    k = see(page, "*Scope 1 and 2 market-based method | Tonnes of CO2e | 30,681 85,330 62,210 78,008", "85,330", 2023, "ghg_scope12_total")
    assert k.label == "part" and "12% of the total" in k.why["label"]


# ── found by reading the 1,059 rows whose page names something the rules did not know (25 Dec 2026) ───────────────────
def test_a_bare_total_closes_the_block_above_it():
    page = ["in thousand metric tons CO2e 2021 2022 2023", "Scope 1", "Gas 1,881 1,892 1,871", "Coal 1,275 1,127 926", "Total 4,381 4,221 3,842", "Scope 2", "Purchased electricity 979 905 801", "Total 1,916 1,757 1,537"]
    assert see(page, "Total Scope 2 | 4,381 4,221 3,842", "4,381", 2021, "ghg_scope2", factor=1000.0).label == "part"
    assert see(page, "Total Scope 2 | 1,916 1,757 1,537", "1,916", 2021, "ghg_scope2", factor=1000.0).label == "total"


def test_the_company_alone_beside_its_groups_total():
    page = ["Waste Generation Unit: ton", "FY2017 FY2018 FY2019", "Fujifilm Group Total 86,200 88,700 88,000", "A. Total waste", "generated Fujifilm 74,300 78,300 80,100", "FUJIFILM Business Innovation 11,900 10,400 7,900"]
    assert see(page, "A. Total waste generated Fujifilm | 74,300 78,300 80,100", "78,300", 2018, "waste_generated", company="Fujifilm Holdings").label == "part"


def test_two_groups_of_columns_with_years_of_their_own():
    page = ["MANUFACTURING COMPLETE PORTFOLIO", "2020 2021 2022 2023 2022 2023", "Scope 1 (tCO2e) 50,269 58,342 62,073 64,126 80,618 79,541"]
    row = "Scope 1 (tCO2e) | 50,269 58,342 62,073 64,126 80,618 79,541"
    assert see(page, row, "50,269", 2020).label == "part"                             # manufacturing alone, though 2020 has one column
    assert see(page, row, "64,126", 2023).label == "part"


def test_an_intensity_by_the_unit_over_its_table_and_a_business_in_front_of_the_label():
    page = ["(Unit: tCO2e/Million TWD in revenue)", "2021 2022 2023", "Direct GHG Emissions (Scope 1) 80.60 72.82 85.26"]
    assert see(page, "Direct GHG Emissions (Scope 1) | 80.60 72.82 85.26", "80.60", 2021).label == "part"
    page = ["2023 2024", "Cement Total Scope 2 – Market-Based Approach 7,683 5,803"]
    assert see(page, "Total Scope 2 – Market-Based Approach | 7,683 5,803", "7,683", 2023, "ghg_scope2_market").label == "extra"
    page = ["Unit 2022 2021", "Total Energy Consumption", "直接能源消耗量-非可再生能源來源 1,000 kWh 410,293 494,123"]
    assert see(page, "Total Energy Consumption 直接能源消耗量-非可再生能源來源 | 1,000 kWh | 410,293 494,123", "494,123", 2021, "energy_total").label == "part"


def test_figures_somebody_has_read():
    from greenorb_worker.audit import read_as_part
    row = {"report_id": 2071, "file_name": "CITIC_sustainability_report_2021.pdf", "page": 9, "metric": "ghg_scope2"}
    assert "Advanced Intelligent Manufacturing" in read_as_part(row)
    assert read_as_part({**row, "page": 10}) is None and read_as_part({**row, "file_name": "another.pdf"}) is None
