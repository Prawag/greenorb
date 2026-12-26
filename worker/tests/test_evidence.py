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


# ── found by reading every figure that no other report confirms (25 Dec 2026, 1,407 more groups) ─────────────────────
def test_a_title_that_names_a_part():
    page = ["The following table summarizes our waste data in 2021.", "NON-HAZARDOUS WASTE AT OWNED LOCATIONS(1)", "(short tons)", "Total Waste Generated 9,577"]
    assert see(page, "Total Waste Generated | 9,577", "9,577", 2021, "waste_generated").label == "part"
    page = ["Total energy consumption at our Wiesbaden and Mainz head offices (GRI 302-1)", "2022 2021 2020", "in gigajoules (GJ)", "Total energy consumption 49,720 50,965 49,093"]
    assert not see(page, "Total energy consumption | 49,720 50,965 49,093", "49,720", 2022, "energy_total", company="Aareal Bank").proven
    page = ["Footnote CSRD Metric 2021 2022 2023", "Worldwide Operations (Manufacturing and Non-Manufacturing) GHG 1, 2 E1-6", "Emissions (million metric tons CO2e)", "Scope 1 (Direct) 1.07 1.20 1.11",
            "Scope 2 (Indirect) 3 2.00 1.57 1.36", "Total 3.07 2.76 2.46", "Worldwide Manufacturing Facility GHG Emissions (million metric tons CO2e) 1, 2", "Scope 1 (Direct) 1.01 1.13 1.02", "Scope 2 (Indirect) 3 1.61 1.27 1.08"]
    assert see(page, "Scope 2 (Indirect) | 3 1.61 1.27 1.08", "1.61", 2021, "ghg_scope2", factor=1e6).label == "part"
    assert see(page, "Scope 2 (Indirect) | 3 2.00 1.57 1.36", "2.00", 2021, "ghg_scope2", factor=1e6).label == "total"
    page = ["NORTHSTAR CLEAN ENERGY EMISSIONS 2005 2021 2022 2023 TREND", "Scope 1 CO2e emissions (MT) N/A 3,265,919 3,366,919 3,601,445"]
    assert not see(page, "Scope 1 CO2e emissions (MT) | N/A 3,265,919 3,366,919 3,601,445", "3,601,445", 2023, company="CMS Energy").proven
    page = ["CMS ENERGY EMISSIONS 2005 2021 2022 2023 TREND", "Scope 1 CO2e emissions (MT) N/A 3,265,919 3,366,919 3,601,445"]
    assert see(page, "Scope 1 CO2e emissions (MT) | N/A 3,265,919 3,366,919 3,601,445", "3,601,445", 2023, company="CMS Energy").proven
    page = ["KPI A1.2 Total greenhouse gas (GHG) emissions in Hong Kong", "GRI Indicator Unit 2020 2019 2018", "Scope 2 emissions tonnes CO2e 14,271.42 14,089.44 14,041.64"]
    assert not see(page, "Scope 2 emissions | tonnes CO2e | 14,271.42 14,089.44 14,041.64", "14,041.64", 2018, "ghg_scope2", company="Bank of East Asia").proven
    page = ["Country Scope 2018 2019 2020 2021 2022", "Poland Scope 2 64 81 45 41 21", "Scope 1+2 94 111 75 341 311"]
    assert not see(page, "Scope 1+2 | 94 111 75 341 311", "111", 2019, "ghg_scope12_total").proven
    page = ["2020 2019 2018 CO2 emissions in", "tonnes (t.CO2)", "Scope 1: Direct activities 2,410 3,088 4,471", "Scope 2: Indirect activities 26.44 18.16 19.95", "Total emissions generated by the Group in Spain 4,216 9,023 10,128"]
    assert see(page, "Scope 1: Direct activities | 2,410 3,088 4,471", "4,471", 2018, company="Banco de Sabadell").label == "part"


def test_the_block_the_row_stands_in():
    page = ["Greenhouse gas emissions, tonnes CO2e 2023 2022", "Scope 1", "Company cars (Evolution does not have company cars) 0 0", "Scope 2", "Electricity 5,037 4,671", "Scope 3", "Air travel 2,253 810", "Total 7,373 5,481"]
    assert see(page, "Electricity Scope 3 | 5,037 4,671", "5,037", 2023, "ghg_scope3").label == "part"
    page = ["Indicator Unit 2021 2020 2019", "Direct GHG emissions", "CO2 equivalent (t) 335.55 324.27 303.38", "(Scope I)", "Indirect GHG emissions", "CO2 equivalent (t) 16,420.28 19,248.64 19,243.60", "(Scope II)",
            "Total GHG emissions CO2equivalent (t) 16,755.83 19,572.91 19,546.98", "(Scope I and Scope II)"]
    assert see(page, "(Scope II) Total GHG emissions | CO2equivalent (t) | 16,755.83 19,572.91 19,546.98", "16,755.83", 2021, "ghg_scope2").label == "part"
    page = ["2021 2022", "Energy Use (Terajoules)3", "Scope 1 2,769 2,803 1.2%", "Scope 2 1,469 1,464 -0.4%"]
    assert see(page, "Scope 2 | 1,469 1,464 -0.4%", "1,469", 2021, "ghg_scope2").label == "part"
    page = ["FY2020 FY2021 FY2022 FY2023 FY2024", "Total 2,711,782 2,484,764 2,565,251 2,278,732 2,280,173 Scope1、2 8.2 5.1 15.6 15.4"]
    assert see(page, "Scope1、2 | 8.2 5.1 15.6 15.4", "15.6", 2023).label == "part"
    page = ["Focus area Metric 2023 2022 2021", "emissions by 2030 Total Scope 1 emissions - including 299 329 N/A", "fugitive emissions (thousand tonnes)"]
    assert see(page, "Scope 1 and 2 CO2e (thousand tonnes) emissions by 2030 Total Scope 1 emissions - including | 299 329 N/A", "329", 2022, "ghg_scope12_total", factor=1000.0).label == "part"


def test_one_gas_one_source_and_one_page_number():
    page = ["Metric 2024 2023 2022", "Direct (Scope 1) GHG emissions Direct CO2 emissions (metric tons 1,347,000 1,346,000 1,420,000", "CO2e)", "Direct CH4 emissions (metric tons 1,000 1,000 1,000", "CO2e)", "Direct (Scope 1) GHG emissions 1,389,000 1,388,000 1,458,000"]
    assert see(page, "Direct (Scope 1) GHG emissions Direct CO2 emissions (metric tons CO2e) | 1,347,000 1,346,000 1,420,000", "1,347,000", 2024).label == "part"
    page = ["Parameter Unit 2021-22 2020-21", "Total Scope 2 emissions (Break-up of the GHG into CO2, CH4)", "CO2 Metric tonnes of CO2 equivalent 10817.42 10373.89", "CH4 Metric tonnes of CO2 equivalent NA NA"]
    assert see(page, "Total Scope 2 emissions CO2 | Metric tonnes of CO2 equivalent | 10817.42 10373.89", "10817.42", 2022, "ghg_scope2").label != "part"      # nothing but carbon dioxide
    page = ["Topic Sub-Topic Report 2024 Unit Value Chain", "(page)", "Water consumption Total water consumption 136 5,813,743 m3"]
    assert see(page, "Water consumption Total water consumption | 5,813,743 m3 | 136", "136", 2024, "water_consumption").label == "part"
    assert see(["2021", "Amount of gross global Scope 1 emissions from other combustion Metric tons CO2e 8,401,944"], "Amount of gross global Scope 1 emissions from other combustion | Metric tons CO2e | 8,401,944", "8,401,944", 2021).label == "part"
    page = ["2022 2023", "Total Energy 3 TJ Total Energy 150 TJ"]
    assert not see(page, "Total Energy | TJ | 150", "150", 2023, "energy_total").proven


def test_what_a_sentence_says_of_its_number():
    said = lambda text, raw, year, metric="ghg_scope1", **kw: see([text], text, raw, year, metric, method="llm", **kw)  # noqa: E731
    assert said("In FY25, data centers comprised 77% of Scope 1 and 2 emissions (153,958 tCO2e).", "153,958", 2025, "ghg_scope12_total").label == "part"
    assert said("Emissions from logistics accounted for 4.3% of the Group's scope 3 emissions (245,000 MT per our 2020 baseline).", "245,000", 2020, "ghg_scope3").label == "part"
    assert said("In 2024, Scope 1 carbon emissions includes 40,000 MT of high-quality offsets.", "40,000", 2024).label == "part"
    assert said("The development includes reduction effects of 0.06 million metric tons of CO2e for Scope 3 in 2023.", "0.06", 2023, "ghg_scope3", factor=1e6).label == "part"
    text = "indirect (Scope 2) emissions of 157,784 tonnes (2021 – 138,280 tonnes)."
    assert not said(text, "157,784", 2021, "ghg_scope2").proven and said(text, "157,784", 2022, "ghg_scope2", doc=2022).year == "nearby"
    assert said("Total waste was 26,213 tonnes, representing a 13.2% reduction from 2015, below the 2015 baseline.", "26,213", 2015, "waste_generated", doc=2023).year != "nearby"


def test_a_row_for_each_year_and_columns_of_targets():
    page = ["market-based location-", "based", "2023 Scope 2 8 296", "2022 Scope 2 9 288"]
    assert see(page, "2023 Scope 2 | 8 296", "296", 2022, "ghg_scope2").year == "conflict"
    page = ["Targets Targets", "Note 2018 2019 2020 2021 2022 2023 2023 2024*", "CO2e emissions tonnes Scope 1+2 3500 2800 2700 3300 2600 2500 2800 2650"]
    row = "CO2e emissions tonnes Scope 1+2 | 3500 2800 2700 3300 2600 2500 2800 2650"
    assert not see(page, row, "2650", 2024, "ghg_scope12_total").proven
    assert see(page, row, "2500", 2023, "ghg_scope12_total").proven
    page = ["greenhouse gas emissions in 2022 were estimated to be 13.2 employee air travel were about 2,900 (2021: 700) CO2-eq on 21 September 2022", "Fortum reports Scope 3 greenhouse gas emissions in", "Sustainability at Fortum accordance with the requirements of the GHG Protocol Climate and resources 2022 1) 2021",
            "Corporate Value Chain (Scope 3) Accounting and Reporting Total GHG emissions, Scope 1–3, million CO2-eq tonnes 145.8 158.1", "Climate and resources standard. The volumes describing the scope of the various Direct Scope 1 CO2 emissions, million tonnes 41.2 51.0"]
    k = see(page, "Direct Scope 1 CO2 emissions, million tonnes | 41.2 51.0", "41.2", 2021, factor=1e6)
    assert (k.year, k.fiscal_year, k.counted) == ("conflict", 2022, True)


def test_the_total_under_a_title_by_country():
    page = ["Scope 1 and 2 emissions by country1,2", "2025 2024 2023 BMO Financial Group", "Canada Scope 1 emissions (tonnes CO2e) 17,664 18,362 19,987", "U.S. Scope 1 emissions (tonnes CO2e) 12,835 13,053 17,897",
            "Energy consumption by country1,2", "Total Canada (MWh) 271,411 285,227 302,286", "66 Community impactTotal energy consumption (MWh) 457,054 489,094 528,894"]
    for raw in ("19,987", "17,897"):
        row = next(x for x in page if raw in x).split("Scope 1 emissions (tonnes CO2e) ")[1]
        assert not see(page, f"Scope 1 emissions (tonnes CO2e) | {row}", raw, 2023, company="Bank of Montreal").proven
    assert see(page, "Total energy consumption (MWh) | 457,054 489,094 528,894", "528,894", 2023, "energy_total", company="Bank of Montreal").whole
    page = ["CATEGORY 2021 2022 2023", "Activity related to energy consumption (not 16,210 75,272 42,809", "scope 1 or scope 2)", "Investments 27,022 94,076 124,639", "Total (tCO2e) 2,436,684 2,764,889 5,870,253"]
    assert see(page, "Total Scope 3 | 2,436,684 2,764,889 5,870,253", "5,870,253", 2023, "ghg_scope3").label == "total"


def test_intensities_that_are_something_else():
    from greenorb_worker.audit import label_hold, series_holds, Point
    row = lambda label, metric="intensity_water_revenue": dict(metric=metric, method="table", quote=f"{label} | KL | 19,643 20,880", raw_value="19,643", raw_unit="KL")  # noqa: E731
    assert "Two rows" in label_hold(row("Total volume of water consumption (in kilolitres) 1 Water intensity per rupee of turnover"))
    assert label_hold(row("Total energy consumption Intensity - GJ/Revenue", "intensity_energy_revenue")) is None
    assert "Another intensity" in label_hold(row("Energy intensity per rupee of turnover adjus", "intensity_energy_revenue"))
    assert label_hold(row("Water intensity per rupee of turnover (Total water consumption / Revenue from operations)")) is None
    assert set(series_holds([Point(1, 2023, 4000.0), Point(2, 2025, 3.437)], "both", 8.0, 0.0)) == {1, 2}
    assert not series_holds([Point(1, 2024, 0.05), Point(2, 2025, 0.56)], "both", 8.0, 0.0)


def test_the_year_of_the_annual_report_a_page_belongs_to():
    page = ["23. Whether CSR is applicable as per section 135 of Companies Act, 2013: Yes", "Turnover Rs. 8,684.3 Cr.", "Net worth (in Rs.) Rs. 6,286.9 Cr.", "Annual Report 2022-23 5"]
    k = see(page, "…Whether CSR is applicable as per section 135 of Companies Act, 2013: Yes Turnover Rs. 8,684.3 Cr.", "8,684.3", 2022, "revenue", method="text", doc=2022, company="Dabur India")
    assert (k.year, k.fiscal_year, k.counted) == ("conflict", 2023, True)


def test_what_the_new_rules_must_leave_alone():
    """Right figures that a first version of these rules held (full check of 25 Dec 2026)."""
    page = ["KEY PERFORMANCE INDICATORS 2019 2018", "Scope 1 Total direct GHG emissions (ten thousand tonnes of CO2 equivalent) 6,658 5,499"]
    assert see(page, "Scope 1 Total direct GHG emissions (ten thousand tonnes of CO2 equivalent) | 6,658 5,499", "6,658", 2019, factor=1e4, company="China Hongqiao Group").whole
    page = ["REFERENCE INDICES KEY PERFORMANCE INDICATOR 2018 2019 2020", "GRI 305-1 Scope 1 GHG emissions [tonnes CO2e] 12,119 11,817 9,842"]
    assert see(page, "Scope 1 GHG emissions [tonnes CO2e] | 12,119 11,817 9,842", "12,119", 2018, company="Adobe").proven
    page = ["improvements. Also in our manufacturing plant we have installed energy-efficient", "Total emissions (Metric tons of CO2 equivalent) Parameter FY2024-25 FY2023-24", "Total Scope 2 emissions 44,487 47,149"]
    assert see(page, "Total Scope 2 emissions | 44,487 47,149", "44,487", 2025, "ghg_scope2", company="Godrej Industries").proven
    page = ["❖ Indirect Greenhouse Gas Emissions (Scope 2)", "Parameters Unit FY 2022 FY 2023", "GHG emissions – MTCO2e 24,39,149 33,11,340", "(Scope 2)", "❖ Indirect Greenhouse Gas Emissions (Scope 3)", "Parameters Unit FY 2022 FY 2023",
            "Total indirect", "GHG emissions MTCO2e 93,57,816 97,72,535", "(Scope 3)", "❖ Scope 3 Categories", "Scope 3 Emissions in the 1,000 2,000"]
    assert see(page, "GHG emissions (Scope 3) | MTCO2e | 93,57,816 97,72,535", "93,57,816", 2022, "ghg_scope3").label == "total"
    page = ["Item FY2020 FY2021 FY2022", "Scope1 630,904 577,100 602,011", "Scope2 2,080,878 1,907,664 1,963,240", "Total 2,711,782 2,484,764 2,565,251"]
    assert see(page, "Total Scope 1 and 2 | 2,711,782 2,484,764 2,565,251", "2,711,782", 2020, "ghg_scope12_total").label == "total"
    page = ["Parameter Unit FY 2024-25", "Current Financial Year", "Total Scope 1 emissions (Break-up of the GHG into CO2,", "FY 2023-24", "Previous Financial Year", "tons of CO2 equivalent 24,14,265.98 28,13,723.00"]
    row = "Total Scope 1 emissions (Break-up of the GHG into CO2, | tons of CO2 equivalent | 24,14,265.98 28,13,723.00"
    assert see(page, row, "28,13,723.00", 2024).year == "heading" and see(page, row, "24,14,265.98", 2025).year == "heading"
    page = ["In FY20, the total emissions combining Scope 1 and In its median attempt for", "Scope 2 stood at 2,72,853 tCO2e, reduced by 2% compared emission"]
    assert see(page, "…total emissions combining Scope 1 and Scope 2 stood at 2,72,853 tCO2e", "2,72,853", 2020, "ghg_scope12_total", method="llm", doc=2020).label != "part"
    page = ["Corbin Russwin manufacturing facility in Berlin, Connecticut", "Scope 3 category 2019 2020 2021 2022 2023", "Total Scope 3 17,217,451 15,013,135 18,296,622 19,508,458 16,629,181 100%"]
    assert see(page, "Total Scope 3 | 17,217,451 15,013,135 18,296,622 19,508,458 16,629,181 100%", "16,629,181", 2023, "ghg_scope3", company="Assa Abloy").whole
    page = ["Total Scope 2 emissions 2020 2019", "1) Location-based and market-based", "Total emissions (Scope 2) 4,330 5,014 -14%"]
    assert see(page, "Total emissions (Scope 2) | 4,330 5,014 -14%", "4,330", 2020, "ghg_scope2").whole


def test_a_label_that_goes_on_to_leave_something_out():
    page = ["Scope (tCO2e) 2019 2020 2021 2022", "Other indirect GHG", "emissions (Scope 3), 161.4 165.2 189.4 4,241.7", "excluding Category 15"]
    assert see(page, "Other indirect GHG emissions (Scope 3), | 161.4 165.2 189.4 4,241.7", "4,241.7", 2022, "ghg_scope3").label == "part"


def test_a_label_and_its_heading_in_two_scales():
    page = ["Parameter (Jan'22 to Mar'23) Previous Year", "Water withdrawal by source (in 000’ kilolitres)", "(i) Surface water 1,603.6 1,834.0", "(ii) Groundwater 266.5 200.0", "(v) Others 44.4 10.0",
            "Total volume of water withdrawal (in kilolitres) (i + ii + iii + iv + v) 13,079.5 2,044.0"]
    row = "Total volume of water withdrawal (in kilolitres) (i + ii + iii + iv + v) | 13,079.5 2,044.0"
    assert see(page, row, "13,079.5", 2023, "water_withdrawal").unit == "conflict"
    page[1] = "Water withdrawal by source (in kilolitres)"
    assert see(page, row, "13,079.5", 2023, "water_withdrawal").unit == "row"
    # A unit of the row's own is no slip.
    page = ["Environmental Performance 2023", "Energy (MWh)", "Total energy use (kWh) 1,871,618,198"]
    assert see(page, "Total energy use (kWh) | 1,871,618,198", "1,871,618,198", 2023, "energy_total", factor=0.001, company="Frontier Communications").unit == "row"
    page = ["Total Energy Consumption (in TJ)", "FY 2019-20 FY 2020-21 FY 2021-22", "Fuels: Diesel and Gasoline (in GJ) 5,990.93 4,671.72 20,267.38", "Total Energy Consumption (in GJ) 98,765.1 77,808.92 59,969.4"]
    assert see(page, "Total Energy Consumption (in GJ) | 98,765.1 77,808.92 59,969.4", "77,808.92", 2020, "energy_total", factor=0.277777778, company="Firstsource Solutions").unit == "row"


def test_the_title_above_a_block_wins_over_the_next_title():
    """3i Group: the total of the location-based block stands right above the title of the market-based one."""
    page = ["FY2023 FY20222 % Change", "GHG Emissions Scope 1", "UK 105.6 102.6 2.9%", "Rest of the world 34.4 27.2 26.5%", "Total 140.0 129.8 7.9%", "Scope 2 (location-based)1", "UK 86.6 93.8 -7.7%",
            "Rest of the world 72.4 67.0 8.1%", "Total 159.0 160.8 -1.1%", "Scope 2 (market-based)1", "UK – – –", "Rest of the world 41.6 48.3 -13.9%", "Total 41.6 48.3 -13.9%"]
    quote = "…140.0 129.8 7.9% Scope 2 (location-based)1 UK 86.6 93.8 -7.7% Rest of the world 72.4 67.0 8.1% Total 159.0"
    k = see(page, quote, "159.0", 2023, "ghg_scope2_location", method="text", company="3i Group")
    assert k.metric is None and k.label == "total"
    # Where the method does stand under its figures, it still counts.
    page = ["Absolute indirect GHG emissions 815,627 806,232", "(Scope 2 - Location Based)"]
    assert see(page, "Absolute indirect GHG emissions | 815,627 806,232", "815,627", 2023, "ghg_scope2").metric == "ghg_scope2_location"


def test_total_waste_under_the_hong_kong_kpi_for_one_kind():
    page = ["KPIs Unit 2022 2021 2020", "A1.4 Total non-hazardous waste produced and intensity", "Full-time Person 53,016 56,997 53,975", "Total waste Tonne 114.49 2,570.66 2,317.09 Employment type"]
    assert see(page, "Total waste | Tonne | 114.49 2,570.66 2,317.09", "114.49", 2022, "waste_generated", company="China Taiping Insurance").label == "part" or not see(page, "Total waste | Tonne | 114.49 2,570.66 2,317.09", "114.49", 2022, "waste_generated").whole


def test_scope_3_of_one_or_two_categories():
    page = ["2021 2022 2023", "Total scope 2 emissions (Tonnes CO2e) 20,112 12,367* 13,310", "Total scope 3 emissions – Category 6 30 71 100", "(Tonnes CO2e)"]
    assert see(page, "…20,112 12,367* 13,310 Total scope 3 emissions – Category 6 30 71 100 (Tonnes CO2e)", "100", 2023, "ghg_scope3", method="text", company="ADIB").label == "part"
    page = ["2022 2023 2024", "Scope 3*** Emissions 71 100 347", "* Scope 1 emissions encompass stationary, mobile, and fugitive *** Scope 3 emissions are calculated for business travel and employee commute categories, using a fuel-based"]
    assert see(page, "Scope 3*** Emissions | 71 100 347", "347", 2024, "ghg_scope3", company="ADIB").label == "part"
    page[2] = "*** Scope 3 emissions are calculated for purchased goods, business travel and employee commute categories"
    assert see(page, "Scope 3*** Emissions | 71 100 347", "347", 2024, "ghg_scope3", company="ADIB").label == "total"
    page = ["2022 2023 2024", "Total Scope 3 (Categories 1, 3, 4, 6, 7 and 13) 768,659 557,455 618,011"]
    assert see(page, "Total Scope 3 (Categories 1, 3, 4, 6, 7 and 13) | 768,659 557,455 618,011", "618,011", 2024, "ghg_scope3", company="BNY").label == "total"


def test_totals_with_scope_2_in_them_and_biogenic_blocks():
    page = ["TYPE OF EMISSION CATEGORY 2022 2021 2020", "TOTAL DIRECT EMISSIONS - SCOPE 1 313 359 328", "TOTAL INDIRECT EMISSIONS – SCOPE 2 460 495 554 (Location-based)102", "TOTAL OTHER INDIRECT EMISSIONS – SCOPE 3 47 64 104",
            "TOTAL EMISSIONS (with Scope 2 - “Location-based”) 819 918 985"]
    assert see(page, "TOTAL EMISSIONS (with Scope 2 - “Location-based”) | 819 918 985", "819", 2022, "ghg_scope2_location", company="FinecoBank").label == "part"
    assert see(page, "TOTAL INDIRECT EMISSIONS – SCOPE 2 | 460 495 554", "460", 2022, "ghg_scope2", company="FinecoBank").label == "total"
    page = ["separately, in accordance with the recommendations of the GHG Protocol.", "GHG intensity", "Biogenic emissions 2025 2024", "Scope 1 (tCO2) 173 193", "Scope 2 (tCO2) 0 0", "Scope 3 (tCO2) 79,413 71,359"]
    assert see(page, "Scope 1 (tCO2) | 173 193", "173", 2025, company="Financiere de l'Odet").label == "part"
    assert see(page, "Scope 3 (tCO2) | 79,413 71,359", "79,413", 2025, "ghg_scope3", company="Financiere de l'Odet").label == "part"
    page = ["GHG emissions excluding biogenic emissions 2025 2024", "Scope 1 (tCO2e) 173,000 193,000"]
    assert see(page, "Scope 1 (tCO2e) | 173,000 193,000", "173,000", 2025, company="Financiere de l'Odet").label == "total"


def test_parts_beside_a_row_that_says_total():
    """Apple prints the travel of its staff as "Scope 3" and, further down, the total with its products: 77 times more."""
    page = ["2022 2021 2020 2019 2018", "Corporate emissions Gross emissions 324,100 166,380 334,430 573,730 586,170", "(metric tons CO2e)2 Scope 1 55,200 55,200 47,430 52,730 57,440", "Scope 3 265,800 108,400 287,000 521,000 520,000",
            "Product life Gross emissions (Scope 3) 20,280,000 23,020,000 22,260,000 24,460,000 24,550,000", "Total gross scope 3 emissions (corporate and product) 20,550,000 23,128,400 22,547,000 24,980,000 25,070,000"]
    k = see(page, "Scope 3 | 265,800 108,400 287,000 521,000 520,000", "265,800", 2022, "ghg_scope3", company="Apple")
    assert k.label == "part" and "20,550,000" in k.why["label"]
    assert see(page, "Total gross scope 3 emissions (corporate and product) | 20,550,000 23,128,400 22,547,000 24,980,000 25,070,000", "20,550,000", 2022, "ghg_scope3", company="Apple").label != "part"
    page = ["2023 2022", "Energy consumption (MWh) 30,000 31,000", "Total energy consumption (GJ) 108,000 111,600"]                          # one row in two units
    assert see(page, "Energy consumption (MWh) | 30,000 31,000", "30,000", 2023, "energy_total").label != "part"
    # The other titles found by reading every confirmed figure on 25 Dec 2026.
    page = ["Energy and GHG emissions – Headquarter (3/6)*", "Results (2/4)", "HEADQUARTER", "Indicator Unit 2021 2022 % change", "Number of assets 1 1 -", "Total direct GHG emissions (Scope 1) tCO2e 0 0 0,0%", "Total indirect GHG emissions (Scope 2) tCO2e 51,2 42,0 -18,1%"]
    assert see(page, "Total indirect GHG emissions (Scope 2) | tCO2e | 51,2 42,0 -18,1%", "51,2", 2021, "ghg_scope2", company="Gecina").label == "part"
    page = ["Headquarters", "Energy 2022 2021", "Total energy (MWh) 1,250 1,300", "Portfolio", "Energy 2022 2021", "Total energy (MWh) 251,250 251,300"]
    assert see(page, "Total energy (MWh) | 251,250 251,300", "251,250", 2022, "energy_total", company="Gecina").label != "part"
    page = ["Energy consumption purchased from energy suppliers", "In kWh 2020 2019", "Electricity 4,458,798 5,710,499", "Natural gas - 178,800", "Total energy consumption (in 1,000 kWh) 4,459 5,889"]
    assert see(page, "Total energy consumption (in 1,000 kWh) | 4,459 5,889", "4,459", 2020, "energy_total", company="Asr Nederland").label == "part"
    page = ["2016 2017", "Greenhouse gas emission related to substances in industrial processes", "– Calculated CO2 emissions7 (tons) – Scope 1 92,385 68,106", "– Total CO2 emissions – Scope 1 and 2 338,486 335,904"]
    assert see(page, "– Calculated CO2 emissions7 (tons) – Scope 1 | 92,385 68,106", "92,385", 2016, company="Assa Abloy").label == "part"


def test_the_unit_of_a_ratio_is_not_the_units_of_the_page():
    """ABB's kilotons were read as tons, because the only unit on the page belonged to its intensity."""
    page = ["2020 2019 2018 2017", "Total scope 1 and 2 GHG emissions 561 998 1002 1,026", "305-4 GHG emissions intensity", "(tons CO2", "Tons CO2 equivalents per", "million $ sales, scope 1+2 21 27 28 30"]
    assert see(page, "Total scope 1 and 2 GHG emissions | 561 998 1002 1,026", "1,026", 2017, "ghg_scope12_total", company="ABB").unit == "none"
    page[3:] = ["Emissions (tons CO2 equivalent)"]
    assert see(["Emissions (tons CO2 equivalent)", *page[:2]], "Total scope 1 and 2 GHG emissions | 561 998 1002 1,026", "1,026", 2017, "ghg_scope12_total", company="ABB").unit != "none"


def test_an_amount_in_the_next_column_is_no_unit():
    """Associated British Foods: a sentence of the left column stands on the row of the table in the right one."""
    page = ["GHG emissions – by scope", "‘000 tonnes CO2e", "2016 2017 2018 2019 2020", "Scope 1 3,397 3,217 3,228 3,162 2,797", "market-based method, we are reporting 783,000 tonnes of Scope 3 807 814 813 753 764"]
    row = "Scope 3 | market-based method, we are reporting 783,000 tonnes of | 807 814 813 753 764"
    assert see(page, row, "807", 2016, "ghg_scope3", company="Associated British Foods").unit == "conflict"          # 807 t is stored: the page says thousands
    assert see(page, row, "807", 2016, "ghg_scope3", factor=1000.0, company="Associated British Foods").unit == "caption"


def test_a_unit_printed_over_and_under_the_row():
    page = ["Emissions Units 2016 2017 2018", "1,000 Metric", "Indirect (Scope 2) GHG Emissions42 53 48 50", "Tonnes CO2e", "Other Indirect (Scope 3) 1,000 Metric"]
    row = "Indirect (Scope 2) GHG Emissions42 | Tonnes CO2e | 53 48 50"
    assert see(page, row, "53", 2016, "ghg_scope2", company="Canadian Pacific Railway").unit == "conflict"
    assert see(page, row, "53", 2016, "ghg_scope2", factor=1000.0, company="Canadian Pacific Railway").unit == "row"
    page[1] = "Emissions of the year"
    assert see(page, row, "53", 2016, "ghg_scope2", company="Canadian Pacific Railway").unit == "row"


def test_titles_that_name_a_part():
    page = ["Indicators Unit 2024 2023 2022", "Greenhouse Gas (GHG) Emissions from the Company (Bank Only)", "Direct GHG Emissions (Scope 1) ton CO2e 46,741 43,077 42,698"]
    assert see(page, "Direct GHG Emissions (Scope 1) | ton CO2e | 46,741 43,077 42,698", "46,741", 2024, company="Bank Mandiri").label == "part"
    page = ["Origin 2022 2023 2024", "Consumed Energy (GJ) - mobile sources", "TOTAL ENERGY CONSUMED 26,096 25,117 28,983"]
    assert not see(page, "TOTAL ENERGY CONSUMED | 26,096 25,117 28,983", "25,117", 2023, "energy_total", factor=0.277777778, company="Banco Bradesco").label == "total"


def test_a_note_that_belongs_to_the_label():
    page = ["Established Emaar Energy Management process Units delivered in 2022 Waste segregation rate* 34%", "Total energy consumed* 650.42 GWh Co-products and Leisure Total water consumption* 3,035,938 kL",
            "*All figures mentioned are for UAE #DXB interact ^Attributable to Owners"]
    see_it = lambda p: see(p, "Total energy consumed* 650.42 GWh", "650.42", 2022, "energy_total", factor=1000.0, method="text", company="Emaar Properties").label  # noqa: E731
    assert see_it(page) == "part"
    assert see_it([*page[:2], "* The figure mentioned is for our operations in Egypt and India"]) == "total"
    assert see_it([*page[:2], "*Restated for 2021", "^ The figure mentioned is for UAE only"]) == "total"
    page = ["Total energy consumption^: 896.92 GWh Commercial Leasing, and Renewable energy consumption^: 17.90 GWh", "* The figure mentioned is on a consolidated basis ^ The figure mentioned is for UAE only district cooling^: 101,690 MTCO2"]
    assert see(page, "Total energy consumption^: 896.92 GWh", "896.92", 2023, "energy_total", factor=1000.0, method="text", company="Emaar Properties").label == "part"


    # What a total is made of is no restriction.
    page = ["Particulars FY24 FY23", "Total Scope 1 Emission (tCO2e) * 124.29 144.51", "* Our Scope 1 includes emissions from company-owned vehicles, emissions from diesel used in DG sets in our Head Office, HVAC systems (fugitive"]
    assert see(page, "Total Scope 1 Emission (tCO2e) * | 124.29 144.51", "124.29", 2024, company="CreditAccess Grameen").label == "total"
    page = ["Parameter FY 2022-23 FY 2021-22", "Total volume of water withdrawal (in kilolitres)* 5,19,556.74 6,61,889.30", "*Water withdrawal includes city water & ground water only Recycled water is part of others (v)"]
    assert see(page, "Total volume of water withdrawal (in kilolitres)* | 5,19,556.74 6,61,889.30", "5,19,556.74", 2023, "water_withdrawal", company="Escorts Kubota").label == "total"
    page[2] = "*Data covers the corporate office only"
    assert see(page, "Total volume of water withdrawal (in kilolitres)* | 5,19,556.74 6,61,889.30", "5,19,556.74", 2023, "water_withdrawal", company="Escorts Kubota").label == "part"


def test_carbon_dioxide_beside_scopes_in_all_gases():
    page = ["Climate and resources 2022 2021", "Direct Scope 1 CO2 emissions, million tonnes 41.2 51.0", "Indirect location-based Scope 2 GHG emissions, million CO2-eq tonnes 0.7 0.6", "Scope 3 GHG emissions, million CO2-eq tonnes 89.5 106.3"]
    k = see(page, "Direct Scope 1 CO2 emissions, million tonnes | 41.2 51.0", "41.2", 2022, factor=1e6, company="Fortum")
    assert k.label == "part" and "carbon dioxide only" in k.why["label"]
    page = ["Climate 2022 2021", "Scope 1 CO2 emissions, million tonnes 41.2 51.0", "Scope 2 CO2 emissions, million tonnes 0.7 0.6", "Scope 3 CO2 emissions, million tonnes 89.5 106.3"]
    assert see(page, "Scope 1 CO2 emissions, million tonnes | 41.2 51.0", "41.2", 2022, factor=1e6, company="Fortum").label == "total"      # a report that says CO2 throughout
    page = ["Climate 2022 2021", "Scope 1 emissions, tCO2e 41.2 51.0", "Scope 2 GHG emissions, tCO2e 0.7 0.6", "Scope 3 GHG emissions, tCO2e 89.5 106.3"]
    assert see(page, "Scope 1 emissions, tCO2e | 41.2 51.0", "41.2", 2022, company="Fortum").label == "total"


def test_a_table_whose_columns_are_ratios():
    """AB Sagax prints its energy use once in MWh and once per square metre, under the same labels."""
    page = ["e.g. direct to manager or Board – – – Total energy consumption 229,652 215,337 121,018", "Number of measures taken – – –", "2022 2021 2020", "kWh per sqm kWh per sqm kWh per sqm", "GRI 401-1 NEW EMPLOYEE HIRES AND EMPLOYEE TURNOVER",
            "Electricity 90 104 *", "Sagax does not report the number of employees or the employee turnover Heating 66 75 *", "specified by gender or age since the company believes that these factors Total energy consumption 157 178 *"]
    assert see(page, "Total energy consumption | 157 178 *", "157", 2022, "energy_total", company="AB Sagax").label == "part"
    page = ["2022 2021 2020", "MWh per year MWh per year MWh per year", "Total energy consumption 157 178 164"]
    assert see(page, "Total energy consumption | 157 178 164", "157", 2022, "energy_total", company="AB Sagax").label == "total"
    page = ["2023 2022", "GHG intensity (metric", "tons/employee) 0.61 0.64", "Total Scope 3 GHG emissions (metric tons CO2e) 9,123,456 8,765,432"]
    assert see([page[0], page[1], "tons/employee)", page[3]], "Total Scope 3 GHG emissions (metric tons CO2e) | 9,123,456 8,765,432", "8,765,432", 2022, "ghg_scope3", company="Aptiv").label == "total"
    page = ["2022 2021 2020", "Scope 1 and 2 emissions 4.1 4.4 4.9", "per employee", "Emissions per employee", "Total energy consumption (MWh) 157 178 164"]
    assert see(page, "Total energy consumption (MWh) | 157 178 164", "157", 2022, "energy_total", company="AB Sagax").label == "total"
    page = ["kWh per sqm", "2022 2021 2020", "Energy consumption (MWh)", "Electricity 90 104 110", "Total energy consumption 157 178 164"]
    assert see(page, "Total energy consumption | 157 178 164", "157", 2022, "energy_total", company="AB Sagax").label == "total"


def test_how_a_page_prints_its_numbers():
    from greenorb_worker.evidence import page_style
    assert page_style("E-waste Tons 1.986 1.162\nRecovered 1.300 1.039\nIncineration 0.496\nLandfill 0.190 0.123") == "us"            # Capri Global: 1.986 t was "corrected" to 1,986 t
    assert page_style("Scope 1 274 1,2\n% Scope 2 8,053 7,270 8,961 11%\nTotal 8,327 7,549 9,233\nMarket 8,157 7,602 9,078") == "us"     # one pair of footnotes is no decimal comma
    assert page_style("Scope 1 8.053 7.270 8.961\nTotal 8.327 7.549 9.233, 12,5 %") == "eu"
    assert page_style("Gesamt 0,496 und 1,3 % sowie 12,4 %") == "eu"
    assert page_style("Water 12.9 12.7 11.5\nEnergy 14.1 13.5 13.8\nScope 3 1,994 1,675") == "us"


def test_a_unit_that_cannot_be_this_rows():
    """BMW's "642,885" stands under another table's "in million t"; CRISIL-like forms print "(in Joules)" over gigajoules."""
    page = ["CO2 emissions in million t", "", "2020 2019", "Scope 1 642,885 642,259", "Scope 2 84,257 302,574"]
    assert see(page, "Scope 1 | 642,885 642,259", "642,885", 2020, company="BMW").unit == "none"
    page = ["Water withdrawal by source (in Lakh kilolitres)", "Parameter FY2023 FY2022", "Total volume of water consumption (in kilolitres) 5841.37 5750.74"]
    assert see(page, "Total volume of water consumption (in kilolitres) | 5841.37 5750.74", "5841.37", 2023, "water_consumption", company="Coal India").unit == "conflict"


def test_a_part_of_scope_2_or_of_scope_3():
    page = ["Emissions 2020 2019 Deviation", "CO2 emissions Tonnes Tonnes %", "from combustibles (Scope 1) 101,094 106,609 -5.2", "from fuels (Scope 1) 6,065 7,807 -22.3",
            "from electricity (Scope 2) 98,825 107,160 -7.8", "from district heating (Scope 2) 325 455 -28.6", "Total CO2 emissions 206,553 222,639 -7.2"]
    assert see(page, "from electricity (Scope 2) | 98,825 107,160 -7.8", "98,825", 2020, "ghg_scope2", company="Geberit").label == "part"
    assert see(page, "from fuels (Scope 1) | 6,065 7,807 -22.3", "6,065", 2020, "ghg_scope1", company="Geberit").label == "part"
    page = ["(Emissions in MtCO2e)", "FY18 FY23 % Change", "Scope 2", "Purchased Electricity 75,315 16,768 -77.7% On track", "(Location-Based) 22% Purchased Heat 28,992 13,345 -54.0% On track",
            "Scope 2 Total 104,307 30,113 -71.1% On track"]
    assert see(page, "Scope 2 Purchased Electricity | 75,315 16,768 -77.7%", "16,768", 2023, "ghg_scope2", company="AECOM").label == "part"
    page = ["tCO2e 2023 2022", "Scope 2 emissions from purchased electricity 5,100 5,300", "Heat consumption, MWh 420 410", "Total energy, MWh 12,000 12,500"]
    assert see(page, "Scope 2 emissions from purchased electricity | 5,100 5,300", "5,100", 2023, "ghg_scope2", company="Acme").label == "total"     # the heat is energy, not emissions
    page = ["Tonnes CO2e 2023 2022", "Total scope 3 183,509 179,180", "Total Scope 3: Other relevant indirect emissions 23,043 16,314"]
    assert see(page, "Total Scope 3: Other relevant indirect emissions | 23,043 16,314", "23,043", 2023, "ghg_scope3", company="Coloplast").label == "part"
    assert see(page, "Total scope 3 | 183,509 179,180", "183,509", 2023, "ghg_scope3", company="Coloplast").label == "total"


def test_the_method_stands_in_the_title_of_the_block():
    page = ["EMISSIONS 2021 2020 2019", "GHG EMISSIONS (tCO2e) (LOCATION-BASED)", "Gross Scope 1: direct emissions 3,653 4,213 4,784", "Gross Scope 2: electricity indirect emissions 5,863 7,575 10,025",
            "GHG EMISSIONS (tCO2e) (MARKET-BASED)", "Group Scope 2: electricity indirect emissions 101 114 64", "Total Scope 1 & 2 emissions (location-based) 9,516 11,788 14,809"]
    assert see(page, "Group Scope 2: electricity indirect emissions | 101 114 64", "101", 2021, "ghg_scope2", company="AIB").metric == "ghg_scope2_market"
    assert see(page, "Gross Scope 2: electricity indirect emissions | 5,863 7,575 10,025", "5,863", 2021, "ghg_scope2", company="AIB").metric == "ghg_scope2_location"
    # GE HealthCare: the label's bracket goes on behind the figures, or on the next line.
    page = ["2019 2020 2021 2022", "market based)", "Scope 1 emissions (metric tons of CO2 equivalent) 137,254 119,550 117,475 118,841",
            "Scope 2 emissions (metric tons of CO2 equivalent, 192,207 174,852 174,451 122,914 Imaging systems landfill weight (kg) 331,705 market based)",
            "Scope 2 emissions (metric tons of CO2 equivalent, 197,717 179,818 180,451 180,011", "location based) Ultrasound (EU) landfill weight (kg) 938"]
    row = "Scope 2 emissions (metric tons of CO2 equivalent, | 197,717 179,818 180,451 180,011"
    assert see(page, row, "197,717", 2019, "ghg_scope2", company="GE HealthCare").metric == "ghg_scope2_location"
    row = "Scope 2 emissions (metric tons of CO2 equivalent, | 192,207 174,852 174,451 122,914"
    assert see(page, row, "192,207", 2019, "ghg_scope2", company="GE HealthCare").metric == "ghg_scope2_market"


def test_page_numbers_before_a_unit_of_two_words():
    page = ["Topic Sub-Topic (page) 2024 Unit", "Scope 1 Total - Scope 1 (direct GHG emissions) 195 672,542 t CO2e", "Scope 2 Total - Scope 2 (indirect GHG emissions, market-based) 195 164,421 t CO2e"]
    k = see(page, "Total - Scope 2 (indirect GHG emissions, market-based) | 164,421 t CO2e | 195", "195", 2024, "ghg_scope2_market", company="BMW")
    assert k.label == "part" and "page" in k.why["label"]


def test_units_as_they_come_out_of_a_pdf():
    page = ["GHG Emissions (in tCO e) 2 FY2020 FY2021", "Total Scope 1 emissions 330,207 349,974", "Air Quality (MT) FY2020 FY2021", "Nitrogen Oxides (NOx) 151 169"]
    assert see(page, "Total Scope 1 emissions | 330,207 349,974", "349,974", 2021, company="Dr. Reddy's").unit == "caption"      # the small 2 slid out of its place
    page = ["Indicators 2022 2023 2024", "Total CO2 emissions (10,000tons) 994.30 2,025.04 2,397.13", "Scope I (10,000tons) 982.36 2,012.47 2,381.61"]
    k = see(page, "Scope I (10,000tons) | 982.36 2,012.47 2,381.61", "2,381.61", 2024, factor=10_000.0, company="China Eastern Airlines")
    assert k.unit == "row"
    page = ["305-7 Significant air emissions | (tons)", "2018 2017", "Total scope 1 and 2 GHG emissions 1,002 1,026"]
    assert see(page, "Total scope 1 and 2 GHG emissions | 1,002 1,026", "1,002", 2018, "ghg_scope12_total", company="ABB").unit == "none"
    page = ["Air emissions: Science Based Targets, ktons", "2021 2020 2019", "Scope 1, CO2e 1,410 1,445 1,537", "Total Scope 1 and 2, CO2e 2,697 2,735 2,908"]
    assert see(page, "Scope 1, CO2e | 1,410 1,445 1,537", "1,410", 2021, factor=1000.0, company="Essity").unit == "caption"


def test_a_scale_that_is_cut_up_or_abbreviated():
    """Fresenius' "in thou.", Aramco's label over three lines and Estée Lauder's side heading were read as plain tonnes."""
    page = ["laboratories and facilities all over the world, in all countries of the group: t CO2 equivalents in thou. 2020 2019 2018 2017 and more text beside it",
            "Total 1,521 1,510 1,534 n.a.", "Scope 1 537 517 521 n.a.", "GHG emissions in t CO2 e"]
    k = see(page, "Scope 1 | 537 517 521 n.a.", "537", 2020, company="Fresenius")
    assert k.unit == "conflict" and k.value == 537_000
    page = ["Key figures 2024 2023", "Scope 2 market-based 12.4 13.0 Scope 2 emissions decreased by 4.6% compared to 2023,", "emissions (million metric primarily due to a reduction in the emission factor of",
            "tons of CO2e) imported power and steam."]
    k = see(page, "Scope 2 market-based emissions (million metric | 12.4 13.0", "12.4", 2024, "ghg_scope2_market", company="Aramco")
    assert k.unit == "conflict" and k.value == 12_400_000
    page = ["FY22 FY21 FY20", "Scope 1 27.8 24.1 27.2", "EMISSIONS: Electricity 0.0 0.0 0.0", "(THOUSAND Scope 2 Location-based 54.8 54.0 55.9", "METRIC TONS CO2", "EQUIVALENT)"]
    assert see(page, "Scope 1 | 27.8 24.1 27.2", "27.2", 2020, company="Estée Lauder").unit == "conflict"
    # Tonnes that are only named somewhere else on the page prove a long number and not a short one.
    page = ["2020 2019", "Scope 1 537 517", "GHG emissions in t CO2e"]
    assert see(page, "Scope 1 | 537 517", "537", 2020, company="Acme").unit == "none"
    page = ["2020 2019", "Scope 1 537,412 517,008", "GHG emissions in t CO2e"]
    assert see(page, "Scope 1 | 537,412 517,008", "537,412", 2020, company="Acme").unit == "page"


def test_a_total_of_the_cars_only():
    page = ["Consumed Energy (GJ) - mobile sources", "Origin 2022 2023 2024", "TOTAL NON-RENEWABLE 24,810 23,281 23,688", "TOTAL ENERGY CONSUMED 26,096 25,117 28,983"]
    k = see(page, "TOTAL ENERGY CONSUMED | 26,096 25,117 28,983", "25,117", 2023, "energy_total", company="Banco Bradesco")
    assert k.label == "part"


def test_mistakes_found_by_reading_company_by_company():
    """Each of these was shown a thousand, ten thousand or a million times too small, or stood for a part."""
    page = ["WASTE", "in t 2016 2017 2018 2019 2020 in kg", "Total waste 762,924 785,209 789,817 780,911 775,459"]                   # BMW: the next table is in kilograms
    k = see(page, "Total waste | 762,924 785,209 789,817 780,911 775,459", "762,924", 2016, "waste_generated", factor=0.001, company="BMW")
    assert k.unit == "conflict" and k.value == 762_924
    page = ["Indicator Unit 2024 2023 2022", "Ten Thousand Tons of carbon dioxide", "Scope 1 14,639.19 13,939.26 15,256.97", "equivalent (tCO2e)",
            "Scope 2 Tons of carbon dioxide equivalent (tCO2e) 54,813 50,774 44,986"]                                                 # China Resources Power
    k = see(page, "Scope 1 equivalent (tCO2e) | 14,639.19 13,939.26 15,256.97", "14,639.19", 2024, company="China Resources Power")
    assert k.unit == "conflict" and round(k.value) == 146_391_900
    assert see(page, "Scope 2 | Tons of carbon dioxide equivalent (tCO2e) | 54,813 50,774 44,986", "54,813", 2024, "ghg_scope2", company="China Resources Power").unit == "row"
    page = ["Metric Unit FY19 FY20 FY21 FY22", "Absolute Scope 3 mtCO2e 41.5 39.8 35.9 41.2"]                                         # DCC sells oil: million tonnes
    assert see(page, "Absolute Scope 3 | mtCO2e | 41.5 39.8 35.9 41.2", "41.5", 2019, "ghg_scope3", company="DCC").unit == "none"
    page = ["2022 2021", "Scope 1 (mtCO2 e) 1,020 1,330", "Scope 2 - Market based (mtCO2 e) 164.2 792.1", "Scope 3 (mtCO2 e) 2,030,114 1,911,020"]         # Fortinet: metric tonnes, as the row below says
    assert see(page, "Scope 2 - Market based (mtCO2 e) | 164.2 792.1", "164.2", 2022, "ghg_scope2_market", company="Fortinet").unit == "row"
    page = ["Parameter Unit FY2024", "Total Scope 2 emissions MTCO2e 37.91"]                                                           # Tata Investment: a small office
    assert see(page, "Total Scope 2 emissions | MTCO2e | 37.91", "37.91", 2024, "ghg_scope2", company="Tata Investment").unit == "row"
    page = ["Tonnes CO2e 2023 2022", "Scope 3 GHG emissions (from fuel and energy) 1,203,551 1,190,220", "Scope 3 GHG emissions (from all other sources) 64,274 69,896"]
    assert see(page, "Scope 3 GHG emissions (from all other sources) | 64,274 69,896", "64,274", 2023, "ghg_scope3", company="CN").label == "part"
    page = ["Statistics of greenhouse gas emissions from office building in the past 3 years", "2019 2020 2021", "Direct GHG emissions", "16.32 14.58 12.42", "(ton CO2e)"]
    assert see(page, "Direct GHG emissions | 16.32 14.58 12.42", "16.32", 2019, company="Evergreen Marine").label == "part"
    page = ["10 Total gross Scope 1 GHG emissions t CO2e 18,106", "11 Total gross Scope 2 GHG emissions (Market and t CO2e 33654", "Location based) 35 Percentage of all sites assessed 100"]
    assert see(page, "Total gross Scope 2 GHG emissions (Market and | t CO2e | 33654", "33654", 2024, "ghg_scope2", company="Cohance").metric is None      # both methods


def test_the_method_without_the_word_based():
    from greenorb_worker.evidence import find_row, method_word
    assert method_word("Scope 2 (location) — indirect") == "location" and method_word("Scope 2 MBM GHG Emissions") == "market"
    assert method_word("Scope 2 Indirect GHG emissions - Market") == "market"
    assert method_word("Scope 2 (market and location)") is None and method_word("Scope 2, emerging markets") is None
    # Shell: the same label twice, and an 8 in both.
    page = ["(operational control boundary) 2024 2023 2022", "Market-based", "Total global energy indirect (Scope 2) [C] 8 7 7", "UK including offshore area — — —", "Location-based",
            "Total global energy indirect (Scope 2) [D] 8 8 8"]
    assert find_row(page, "Total global energy indirect (Scope 2) [D] | 8 8 8", "8") == 5 and find_row(page, "Total global energy indirect (Scope 2) [C] | 8 7 7", "8") == 2
    page = ["t CO2e 2018 2019", "Total Scope 2 (t CO2e) - Market Based 3,870 3,912", "Total Scope 2 (t CO2e) electricity purchased - Market Based 3,664 3,701"]
    k = see(page, "Total Scope 2 (t CO2e) electricity purchased - Market Based | 3,664 3,701", "3,664", 2018, "ghg_scope2_market", company="BPER")
    assert k.label == "part"


def test_a_measure_once_named_keeps_its_name():
    """What the checks rename in one run they must not rename back in the next."""
    cases = [(["2023 2022", "Scope 2 MBM GHG Emissions, tCO2e 2,624,600 2,484,000"], "Scope 2 MBM GHG Emissions, tCO2e | 2,624,600 2,484,000", "2,624,600", 2023, "market"),
             (["2023 2022", "Scope 2 (location) — indirect, tCO2e 770,700 700,100"], "Scope 2 (location) — indirect, tCO2e | 770,700 700,100", "770,700", 2023, "location"),
             (["2021 2020 2019", "GHG EMISSIONS (tCO2e) (MARKET-BASED)", "Group Scope 1: direct emissions 3,653 4,213 4,784", "Group Scope 2: electricity indirect emissions 101 114 64"],
              "Group Scope 2: electricity indirect emissions | 101 114 64", "101", 2021, "market"),
             (["2019 2020", "Scope 2 emissions (metric tons of CO2 equivalent, 197,717 179,818", "location based) Ultrasound (EU) landfill weight (kg) 938"],
              "Scope 2 emissions (metric tons of CO2 equivalent, | 197,717 179,818", "197,717", 2019, "location")]
    for page, quote, raw, year, method in cases:
        assert see(page, quote, raw, year, "ghg_scope2", company="X").metric == f"ghg_scope2_{method}", quote
        assert see(page, quote, raw, year, f"ghg_scope2_{method}", company="X").metric is None, quote
        assert see(page, quote, raw, year, f"ghg_scope2_{'market' if method == 'location' else 'location'}", company="X").metric == f"ghg_scope2_{method}", quote


def test_a_year_that_belongs_to_something_else():
    """Found on 25 December 2026 by reading 150 public figures drawn at random, and by looking for the same number under two years."""
    # 3M: the report is named 2024, its figures end in 2023. The name at the top of the page is no year for the figures.
    page = ["Who we are How we work About report Assurance statement | 3M 2024 Global Impact Report 127", "Summary of Assured Information", "3M Company", "Metrics Units Value",
            "Absolute Scope 1 Emissions (Direct) Metric Tons CO2e 2,350,000"]
    row = dict(id=1, metric="ghg_scope1", fiscal_year=2024, value=2_350_000.0, raw_value="2,350,000", raw_unit=None, quote="Absolute Scope 1 Emissions (Direct) | Metric Tons CO2e | 2,350,000", method="table",
               period_label="FY2024 (inferred)", report_id=1, page=1)
    k = look(row, "\n".join(page), company="3M", doc_year=2024)
    assert (k.year, k.firm) == ("cover", False)
    assert look(row, "\n".join([*page[:3], "For the year 2024", *page[3:]]), company="3M", doc_year=2024).firm
    # DaVita: "SASB ... 2020" is no standard's year when it runs over the end of a line, and "217, 975" is one number.
    page = ["ESG DATA TABLES—SASB METRICS AND TCFD REPORT", "Greenhouse Gas Emissions 2020 Data 2021 Data SASB Code", "Scope 1 emissions (metric tons of CO2 60,753 66,959 HC-DY-", "equivalents) 130a.1",
            "Scope 2 emissions (metric tons of CO2 Location-based: 229,252 Location-based: 217, 975", "equivalents) Market-based: 161,076 Market-based: 110, 687"]
    row = dict(row, metric="ghg_scope2_location", fiscal_year=2021, value=229_252.0, raw_value="229,252", quote="Scope 2 emissions (metric tons of CO2 Location-based: | 229,252", period_label="FY2021 (inferred)")
    assert not look(row, "\n".join(page), company="DaVita", doc_year=2021).firm
    from greenorb_worker.evidence import clean
    assert "217,975" in clean(page[4]) and "sites 12, 150 and 200" in clean("sites 12, 150 and 200")
    # Covivio: 2020 is the year of the figure it is compared with.
    page = ["moderate increase at Group level. This is mainly due to the increase in the use of green electricity contracts, bringing",
            "the share of renewable energy to 15% of the Group's total consumption (compared to 8.8% at the end of 2020). The update"]
    k = see(page, "This is mainly due to ... the share of renewable energy to 15% of the Group's total consumption (compared to 8.8% at the end of 2020).", "15", 2020, "energy_renewable_pct", method="prose", doc=2021)
    assert not k.firm and k.year not in ("nearby", "heading")
    for text in ("up from 12,300 tonnes in 2019", "versus 15% in FY2020", "a reduction from 1.2 million tonnes in 2018", "compared to the end of 2020", "than in the previous year 2021"):
        from greenorb_worker.evidence import _COMPARED
        assert _COMPARED.search(text), text
    assert not _COMPARED.search("in 2021, 12,300 tonnes")


def test_shares_that_are_not_the_companys():
    share = lambda page, quote, raw, year=2022, method="table", doc=None: see(page, quote, raw, year, "energy_renewable_pct", method=method, doc=doc)  # noqa: E731
    page = ["Main emissions reduction pathways", "Main initiatives by 2030 Impact", "Replacement of fleet with electric/hybrid", "-29% Renewable 100% supply of certified electricity. power Scope 1 and 2", "emissions"]
    k = share(page, "power Scope 1 and 2 | 100", "100", 2021, doc=2021)                     # Atlantia: a plan
    assert k.label == "part" and "plan" in k.why["label"]
    page = ["17%", "45%", "Data centers matched with 100%", "renewable electricity 12%", "100%", "Renewable energy for"]
    k = share(page, "Data centers matched with 100% renewable electricity | 12%", "12%")    # Digital Realty: data centers counted
    assert k.label == "part" and "places" in k.why["label"]
    assert share(page, "45% Data centers matched with 100% renewable electricity 12% 100%", "12%", method="llm").label == "part"
    page = ["Metric FY25 Progress Target Ref.", "Renewable Electricity 100% for North America and Europe, 50% for APAC 100% renewable electricity for global operations by 2027 Pg. 41"]
    assert share(page, "100% renewable electricity for global operations by | 2027 41", "41", 2025).label == "part"          # Electronic Arts: the number of a page
    page = ["Renewable electricity accounts for 65.8% of the total electricity consumption in FY 2023-24 at", "decorative paint manufacturing units."]
    k = share(page, "Renewable electricity accounts for 65.8% of the total electricity consumption in FY 2023-24 at decorative paint manufacturing units.", "65.8%", 2024, method="llm")
    assert k.label == "part" and "decorative" in k.why["label"]                             # Asian Paints: some of its plants
    page = ["In 2024, X consumed 3,204,015 MWh of energy across all its sites, 74% of which came from renewable sources."]
    assert share(page, page[0], "74", 2024, method="prose").label == "total"
    page = ["2018 2019 2020", "Renewable Energy Percentage of total energy Electricity Percent 5% 11% 71%"]
    assert share(page, "Renewable Energy Percentage of total energy Electricity Percent | 5% 11% 71%", "71%", 2020).metric == "electricity_renewable_pct"        # Boston Scientific
    page = ["2020 2019", "% Renewable electricity4 percent of total energy 100% 99%", "Goals 2025 Progress made so far Status", "Renewable energy share 14%"]
    assert share(page, "% Renewable electricity4 percent of total energy | 100% 99%", "99%", 2019).metric == "electricity_renewable_pct"                       # Apple
    assert share(page, "Renewable energy share | 14%", "14%", 2024).label == "total"        # a column of progress beside the goals


def test_a_figure_that_the_printed_changes_contradict():
    page = ["Indirect emissions – 2022 after Annual change Annual Change after Unit 2021 2022 2023 Category 2(2.1), Scope 2 recalculation (%) 2022 recalculation (%)", "Emissions from electricity",
            "consumption (location based no tCO2e 16,169 12,824 20,463 18,545 44.61% -9.38%", "GO's)"]
    k = see(page, "Scope 2 Emissions from electricity consumption (location based no 16,169 12,824 | tCO2e | 20,463 18,545 44.61% -9.38%", "20,463", 2023, "ghg_scope2_location", doc=2023, company="Eurobank")
    assert k.year == "conflict" and "18,545" in k.why["year"]


def test_one_category_named_two_lines_below():
    page = ["Level of # Performance Indicator 2021 Value Units", "Assurance", "Scope 3 (indirect) GHG Emissions - Emissions 132 million tonnes", "Limited 6 arising from the end use of sold products CO2e", "(Category 11)"]
    k = see(page, "Scope 3 (indirect) GHG Emissions - Emissions | million tonnes | 132", "132", 2021, "ghg_scope3", factor=1e6, company="CNRL")
    assert k.label == "part" and "category 11" in k.why["label"]


def test_the_scope_is_named_behind_the_number():
    from greenorb_worker.evidence import scope_after
    page = ["The sum of Scope 1 and Scope 2 CO2e emissions generated in 2021 was 172,792 tonnes, of", "which 147,758 tCO2e were Scope 1, and 25,035 tCO2e were Scope 2 market-based (156,753", "tCO2e Scope 2 location-based)."]          # Acciona
    said = " ".join(page)
    assert see(page, said, "25,035", 2021, method="llm", doc=2021).label == "part"                          # kept as Scope 1
    assert see(page, said, "147,758", 2021, method="llm", doc=2021).label != "part"
    assert see(page, said, "156,753", 2021, "ghg_scope2_market", method="llm", doc=2021).metric == "ghg_scope2_location"
    assert see(page, said, "25,035", 2021, "ghg_scope2_market", method="llm", doc=2021).metric is None
    assert scope_after(["Scope 1 98 tCO2e Scope 2 35 tCO2e"], 0, "98") is None
    assert scope_after(["we emitted 98 tonnes. Our Scope 2 emissions were 35 tonnes"], 0, "98") is None
    assert scope_after(["1,200 tonnes of CO2e from Scope 1 and 2"], 0, "1,200") is None


def test_a_label_of_two_lines_above_its_figures():
    """BASF: the method stands in the label above, not in the label of the next row."""
    page = ["2024 2023", "Scope 2", "Location-based Scope 2", "emissions (production", "companies) 3.520 3.317", "Market-based Scope 2 emissions", "(production companies) 2.352 2.340", "Gross location-based Scope 2",
            "emissions 3.564 3.317", "Gross market-based Scope 2", "emissions 2.396 2.340"]
    assert method_below(page, 8) is None and method_below(page, 10) is None
    page = ["2018 2019", "(metric tons)", "Absolute indirect GHG Emissions 808,169 808,272", "(Scope 2 – Market Based)", "Absolute indirect GHG Emissions 815,627 806,232", "(Scope 2 – Location Based)"]
    assert method_below(page, 2) == "market" and method_below(page, 4) == "location"
    page = ["Total Energy Consumption (Scope 1 and 2)1 Terajoules 5,217", "Scope 1 Direct CO2e Emissions MT CO2e 202,300", "Scope 2 Indirect Purchased Energy Location Based", "CO2e Emissions MT CO2e 155,100",
            "Scope 2 Indirect Purchased Energy Market Based CO2e", "Emissions MT CO2e 161,900"]                                                    # Bristol Myers Squibb
    k = see(page, "Scope 2 Indirect Purchased Energy Location Based CO2e Emissions | MT CO2e | 155,100", "155,100", 2022, "ghg_scope2_market", company="BMS")
    assert k.metric == "ghg_scope2_location"


def test_changes_against_a_milestone_say_nothing_about_the_year():
    page = ["Retrospective Milestones and target years", "2015 2024 2025 2030 2035", "Scope 1 + Scope 2 market-based GHG emissions ktCO2eq 1,080 524 509 -3%"]             # Airbus
    k = see(page, "Scope 1 + Scope 2 market-based GHG emissions | ktCO2eq | 524", "524", 2024, "ghg_scope12_total", factor=1000, doc=2024, company="Airbus")
    assert k.year != "conflict"


def test_the_method_in_the_unit_cell():
    page = ["2024 2023", "Energy indirect (Scope 2) GHG emissions:", "Location-Based (MT CO2e) 75,108 83,823", "Market-Based (MT CO2e) 44,329 59,340"]                       # Bath & Body Works
    assert see(page, "Energy indirect (Scope 2) GHG emissions: | Location-Based (MT CO2e) | 75,108 83,823", "75,108", 2024, "ghg_scope2", company="BBW").metric == "ghg_scope2_location"
    page = ["footprint (Scope 1 and tCO2 (Location based) 5,253.81", "Scope 2) Total Scope 2 emissions tCO2e (Market based) 5,216.16"]                                      # Adani Power
    assert see(page, "Scope 2) Total Scope 2 emissions | tCO2e (Market based) | 5,216.16", "5,216.16", 2024, "ghg_scope2_location", company="Adani Power").metric == "ghg_scope2_market"


def test_a_total_whose_label_begins_above():
    page = ["Category 2022 2023 2024", "GHG Emissions - Scope 1 12,922 9,987 8,888", "GHG Emissions - Scope 2 (TCO2e)", "Market-Based Method 57,738 40,422 39,566", "GHG Emissions - Total Scope 1 and",
            "70,660 50,409 48,454 Scope 2 (Market-Based) Category 12 - End of Life of Sold", "Products GHG Emissions - Total Scope 1 and", "71,464 60,360 52,735 Scope 2 (Location-Based)"]          # FIS
    k = see(page, "Scope 2 (Market-Based) | 70,660 50,409 48,454", "50,409", 2023, "ghg_scope2_market", company="FIS")
    assert k.label == "part" and "Scope 1 and" in k.why["label"]
    assert see(page, "GHG Emissions - Scope 1 | 12,922 9,987 8,888", "9,987", 2023, company="FIS").label == "total"


def test_the_reductions_of_a_year_are_not_its_emissions():
    page = ["payback period of 8.2 years. The total greenhouse gas (GHG) emission reductions", "resulting from these actions reached 88,647 tons CO2e, including 23,828 tons CO2e from Scope 1 and 64,818", "tons CO2e from Scope 2. The total"]
    k = see(page, " ".join(page), "64,818", 2024, "ghg_scope2", method="llm", doc=2024, company="Asia Cement")
    assert k.label == "part" and "avoided" in k.why["label"]


def test_the_scope_in_front_of_the_number_when_the_next_one_follows():
    page = ["2022", "GHG emissions (Scope 1) 28,383.13 tonnes CO2 equivalents GHG emissions (Scope 2) 240,987.49 tonnes CO2 equivalents"]                              # China Jinmao
    assert see(page, page[1], "28,383.13", 2022, method="llm", doc=2022).label != "part"
    assert see(page, page[1], "240,987.49", 2022, "ghg_scope2", method="llm", doc=2022).label != "part"


def test_the_goal_beside_the_years():
    """AB InBev: 100% is the goal of 2025, 31.2% what was reached; the marks for assurance hid the other cells."""
    page = ["Metric 2025 Goal 2020 2019 2018 2017", "% Renewable Electricity: Operational** 100% 31.2%Ⓐ 20.0%Ⓐ 16%Ⓐ --"]
    row = dict(id=1, metric="energy_renewable_pct", fiscal_year=2020, value=100.0, raw_value="100%", raw_unit=None, quote="% Renewable Electricity: Operational** | 100%", method="table", period_label="FY2020 (inferred)", report_id=1, page=1)
    k = look(row, "\n".join(page), company="AB InBev", doc_year=2020)
    assert not k.firm and k.year not in ("nearby", "report", "cover")


def test_a_page_of_another_year():
    page = ["Financials 2024 Natural gas 491,937", "a", "b", "c", "d", "e", "f", "Share of renewable sources in total energy consumption, % 6 Energy intensity"]                          # Fortum, kept under 2018
    row = dict(id=1, metric="energy_renewable_pct", fiscal_year=2018, value=6.0, raw_value="6", raw_unit="%", quote="Share of renewable sources in total energy consumption, % | 6", method="table", period_label="FY2018 (inferred)", report_id=1, page=1)
    assert look(row, "\n".join(page), company="Fortum", doc_year=2018).year == "claimed"


def test_the_scopes_of_a_reduction():
    page = ["Category 2022 2023 2024 Scope 3 emissions (tCO2e) 119,377", "TOTAL GROSS EMISSIONS 151,058 122,785 119,377", "Reduction of emissions as a direct result of",
            "Transportation and distribution (outsourced fleet - upstream) 10,410 8,561 8,360 initiatives", "Waste generated in operations 580 46 43 GRI 305-5",
            "Scope reduction (tCO2e)Business travel 1,884 2,693 3,677", "Scope 1 122", "Employee commuting (home-work) 11,106 12,526 12,299", "Scope 3 71,227",
            "EMISSOES BIOGENICAS TOTAIS 23,980 23,826 24,380 TOTAL REDUCTION 71,349"]                                                          # Bradesco
    for quote, raw, metric in (("Scope 3 | 71,227", "71,227", "ghg_scope3"), ("Scope 1 | 122", "122", "ghg_scope1")):
        k = see(page, quote, raw, 2024, metric, company="Banco Bradesco", doc=2024)
        assert k.label == "part" and "fell" in k.why["label"], quote


def test_a_reduction_beside_the_emissions_themselves():
    page = ["GHG emissions (tCO2e) 2022 2023 2024", "Emission reductions (tCO2e) 1,200 1,300 1,400", "Scope 1 10,000 11,000 12,000", "Scope 2 5,000 5,100 5,200", "Total 15,000 16,100 17,200", "Total reduction 1,400"]
    assert see(page, "Scope 1 | 10,000 11,000 12,000", "12,000", 2024, doc=2024).label == "total"
    assert see(page, "Scope 2 | 5,000 5,100 5,200", "5,200", 2024, "ghg_scope2", doc=2024).label == "total"


def test_ten_thousand_cut_in_two():
    page = ["Emissions (ten", "thousand tons)", "Scope and method of", "Fiscal Fiscal Fiscal", "2019 2020 2021", "GHG emissions - 2 811 2 622 2 372", "Scope 1 (direct emissions) - 25 24 14.1"]          # NTT, as quoted by ITU
    k = see(page, "Scope 1 (direct emissions) | - 25 24 14.1", "14.1", 2021, factor=1000.0)
    assert k.unit == "conflict" and k.value == 141_000
    assert see(page, "Scope 1 (direct emissions) | - 25 24 14.1", "14.1", 2021, factor=10_000.0).unit == "caption"


def test_a_scope_that_was_taken_for_the_first_figure():
    page = ["2020 2019 2018 2017", "Total Scope 1 and Scope 2 (market) 73,757 637,798 655,167 675,073", "Total emissions: Scope 1, 2 (market) and 3 109,926 818,802 831,524 862,092"]          # JPMorgan Chase
    k = see(page, "Total emissions: Scope 1, 2 (market) and | 3 109,926 818,802 831,524 862,092", "818,802", 2019, "ghg_scope12_total")
    assert k.label == "part" and "and 3" in k.why["label"]
    assert see(page, "Total Scope 1 and Scope 2 (market) | 73,757 637,798 655,167 675,073", "637,798", 2019, "ghg_scope12_total").label == "total"


def test_a_scope_1_row_beside_a_goal_for_both_scopes():
    """British American Tobacco: the goal in the left column ends on the row's line, "Scope 1 and 2 CO2e emissions by 2030"."""
    page = ["Focus area Targets/ambitions Metric 2023 2022 2021 Status Assured", "change Scope 1 and 2 CO2e (thousand tonnes)",
            "emissions by 2030 1 Total Scope 1 emissions - including 299 329 N/A n Y vs (2020 baseline) fugitive emissions (thousand tonnes)", "Carbon neutral by Total Scope 2 CO2e emissions 95 113 170 n Y",
            "emissions) Total Scope 1 and Scope 2 CO2e 362 420 495 n N", "emissions (thousand tonnes)"]
    k = see(page, "Scope 1 and 2 CO2e (thousand tonnes) emissions by 2030 1 Total Scope 1 emissions - including | 299 329 N/A", "329", 2022, "ghg_scope12_total", factor=1000.0)
    assert k.label == "part" and "Scope 1" in k.why["label"]
    assert see(page, "emissions) Total Scope 1 and Scope 2 CO2e emissions (thousand tonnes) | 362 420 495", "420", 2022, "ghg_scope12_total", factor=1000.0).label != "part"


def test_a_reduction_told_in_a_sentence_of_two_columns():
    page = ["households. These action plans generated annual energy-saving benefits", "payback period of 8.2 years.The total greenhouse gas (GHG) emission GHG Reduction (tCO2e) GHG Reduction (tCO2e) GHG Reduction (tCO2e)",
            "1. Accelerating Low-Carbon Solutions reduction from these actions reached 88,647 tons CO2e, including 23,828 62,730 13,037 10,466 tons CO2e from Scope 1 and 64,818 tons CO2e from Scope 2. The total"]
    k = see(page, "The total greenhouse gas (GHG) emission reduction from these actions reached 88,647 tons CO2e, including 23,828 tons CO2e from Scope 1 and 64,818 tons CO2e from Scope 2", "64,818", 2024, "ghg_scope2", method="llm", doc=2024)
    assert k.label == "part" and "avoided" in k.why["label"]


def test_the_main_plants_are_not_all_of_them():
    page = ["[ In addition to absolute GHG emissions, we also continue to monitor changes in specific emissions at our main", "production sites*. Specific emissions are determined on the basis of direct (Scope 1) emissions of 0.87 million",
            "metric tons of CO2 equivalents and indirect (Scope 2) emissions of 4.06 million metric tons of CO2 equivalents, as"]                                                                    # Covestro
    k = see(page, page[1] + " " + page[2], "4.06", 2023, "ghg_scope2", method="llm", doc=2023, factor=1e6)
    assert k.label == "part" and "main" in k.why["label"]


def test_a_page_for_the_head_office_only():
    page = ["Highlights Scope 1 365", "Scope 2 554 30%", "2021 GHG Emissions Intensity 1.44 tCO2e/FTE", "1 These indicators cover the operations of ADCB-Egypt's Head office building only. ADCB Academy celebrated the graduation and"]
    k = see(page, "Scope 1 | 365", "365", 2021, doc=2021)
    assert k.label == "part" and "head office only" in k.why["label"]


def test_the_headquarters_and_the_branches_side_by_side():
    page = ["Disclosure metrics: Energy consumption", "Headquarters Branches", "GHG Emissions Intensity (tCO2e/FTE) 1.71 1.53 5.33", "2022 2023 2023", "Total Energy Consumption (GJ) 10,339 10,043 18,178"]
    k = see(page, "Total Energy Consumption (GJ) | 10,339 10,043 18,178", "10,339", 2022, "energy_total", factor=1 / 3.6)
    assert not k.whole or k.label == "part"


def test_a_note_whose_spaces_were_lost():
    page = ["Parameter (in tonnes) FY 2022-23 FY 2023-24", "Total Scope 2 emissions - Metric tonnes of CO2 equivalent (Break-up of the GHG into 1,284.25* 1,134.02*",
            "CO2, CH4, N2O, HFCs, PFCs, SF6, NF3, if available)", "Total Scope 1 and Scope 2 emissions per rupee of turnover 0.0000081 0.0000060",
            "*Scope1andScope2emissionscoveronlyHeadOfficeandMegaProjectsoftheBankanddoesnotcoveranyofthebranches."]                                          # Bandhan Bank
    k = see(page, page[1].replace(" 1,284.25* 1,134.02*", " | 1,284.25* 1,134.02*"), "1,284.25*", 2023, "ghg_scope2")
    assert k.label == "part" and "HeadOffice" in k.why["label"]
    page[4] = "*ThenumberscoveralloftheofficesandbranchesoftheBankandeveryoneofitssubsidiariesinIndia."
    assert see(page, page[1].replace(" 1,284.25* 1,134.02*", " | 1,284.25* 1,134.02*"), "1,284.25*", 2023, "ghg_scope2").label != "part"


def test_a_mark_belongs_to_the_number_before_it():
    """360 ONE WAM: the asterisk behind one year's figure says nothing about the year next to it."""
    page = ["Total waste generated (in metric tonnes) FY 2021-22 FY 2022-23", "Total waste generated (A+B + C + D + E + F + G + H) 5.307* 18.46", "Waste intensity per rupee of turnover 0.0001 0.0002",
            "*This data is for the Mumbai corporate office only. In majority of the year offices were shut"]
    q = "Total waste generated (A+B + C + D + E + F + G + H) | 5.307* 18.46"
    assert see(page, q, "5.307*", 2022, "waste_generated").label == "part"
    assert see(page, q, "18.46", 2023, "waste_generated").label != "part"


def test_a_page_note_that_names_its_year():
    page = ["Parameter FY 2021-22 FY 2022-23", "Total energy consumption (A+B+C) 1,000 2,000", "FY 2021-22 data is for corporate office only. FY 2022-23 data is for Mumbai, Delhi, Kochi and Kolkata offices"]
    q = "Total energy consumption (A+B+C) | 1,000 2,000"
    assert see(page, q, "1,000", 2022, "energy_total").label == "part"
    assert "head office" not in see(page, q, "2,000", 2023, "energy_total").why.get("label", "")


def test_biogenic_in_other_languages():
    page = ["Émissions biogéniques 2024", "Scope 1 (tCO2) 193,11", "Scope 2 (tCO2) 0", "Scope 3 (tCO2) 71 359"]                                              # Compagnie de l'Odet
    k = see(page, "Scope 3 (tCO2) | 71 359", "71 359", 2024, "ghg_scope3")
    assert k.label == "part" and "biogeniques" in k.why["label"]
    page = ["Biogene Emissionen 2024 2023", "Scope 1 (t CO2) 412 398"]
    assert see(page, "Scope 1 (t CO2) | 412 398", "412", 2024).label == "part"
    page = ["Émissions de GES 2024", "Scope 1 (tCO2e) 12 718", "Scope 3 (tCO2e) 71 359"]
    assert see(page, "Scope 1 (tCO2e) | 12 718", "12 718", 2024).label != "part"


def test_the_total_below_is_that_of_one_countrys_operations():
    page = ["Metric tonnes of CO2 equivalents 2020 2019 % change", "Scope 3 emissions", "Fuel well to tank emissions 1 885 1 908 (1%)", "Electricity transmission losses 3 228 3 461 (7%)", "Scope 3 totalLA 19 806 24 508 (19%)",
            "Total carbon emissions of South African operations 199 168 216 725 (8%)"]                                                                            # FirstRand
    k = see(page, "Scope 3 totalLA | 19 806 24 508 (19%)", "24 508", 2019, "ghg_scope3")
    assert k.label == "part" or not k.whole
    page[-1] = "Total carbon emissions of the group's operations 199 168 216 725 (8%)"
    k = see(page, "Scope 3 totalLA | 19 806 24 508 (19%)", "24 508", 2019, "ghg_scope3")
    assert k.label != "part" and k.whole


def test_a_sentence_about_the_head_office():
    page = ["As the nature of business of the Company is providing housing finance, there is no hazardous waste generated by the Company.", "In the Current Financial Year, approximately 3.933 metric tonnes of waste was generated at the Head Office out of which 0.59", "metric tonnes of plastic waste was put to reuse."]
    k = see(page, "approximately 3.933 metric tonnes of waste was generated", "3.933", 2023, "waste_generated", method="llm", doc=2023)          # Aavas Financiers
    assert k.label == "part" and "head office only" in k.why["label"]
    page[1] = "In the Current Financial Year, approximately 3.933 metric tonnes of waste was generated at the Head Office and all branches, out of"
    assert "head office" not in see(page, "approximately 3.933 metric tonnes of waste was generated", "3.933", 2023, "waste_generated", method="llm", doc=2023).why.get("label", "")


def test_what_stands_under_a_total_as_its_parts():
    page = ["EMISSIONS - FINECO GROUP [t CO2e] 2022 2021 2020", "TOTAL SCOPE 1 344 399 367", "of which FinecoBank Offices 313 359 328", "of which Fineco Centers 31 40 39", "TOTAL SCOPE 2 958 1,035 1,053"]
    assert see(page, "TOTAL SCOPE 1 | 344 399 367", "344", 2022).parts == ("313", "31")
    assert see(page, "TOTAL SCOPE 1 | 344 399 367", "367", 2020).parts == ("328", "39")
    assert see(page, "TOTAL SCOPE 2 | 958 1,035 1,053", "958", 2022, "ghg_scope2").parts == ()


def test_notes_that_name_the_head_office():
    """China Zheshang Bank."""
    page = ["(II) Greenhouse gas emissions and energy consumption15", "Indicator Unit 2022 2021 2020", "Indirect GHG emissions(Scope 2) tons of CO2 equivalent 43,237.70 16,420.28 19,248.64",
            "Note: 15.Greenhouse gas emissions and energy consumption indicators cover the Head Office and domestic tier-1 branches in 2022, and only cover the Head Office in 2020 and 2021. The electricity"]
    q = "Indirect GHG emissions(Scope 2) | tons of CO2 equivalent | 43,237.70 16,420.28 19,248.64"
    assert see(page, q, "16,420.28", 2021, "ghg_scope2").label == "part" and see(page, q, "19,248.64", 2020, "ghg_scope2").label == "part"
    assert "head office only" not in see(page, q, "43,237.70", 2022, "ghg_scope2").why.get("label", "")
    page = ["Table: Information of resources and energy consumption9", "Indicator Unit 2021 2020 2019", "Total energy consumption MWh 37,461.60 31,004.91 23,718.70", "For details see CSR Topic II", "9. The statistics cover the Head Office"]
    q = "Total energy consumption | MWh | 37,461.60 31,004.91 23,718.70"
    assert see(page, q, "23,718.70", 2019, "energy_total").label == "part"
    page[-1] = "8. The statistics cover the Head Office"
    assert see(page, q, "23,718.70", 2019, "energy_total").label != "part"                  # the note of another table
    page[-1] = "9. The statistics cover the Head Office and all branches"
    assert see(page, q, "23,718.70", 2019, "energy_total").label != "part"
    # China Resources Pharmaceutical: another table's note, and of 2019 only.
    page = ["Environmental performance 2019 2020 2021", "Direct (Scope 1) carbon dioxide ton 131,000.10 125,000.20 121,763.87", "Note 3: The statistics in 2019 only covered the headquarters of CR Pharmaceutical. The main reason for the change"]
    for year, raw in ((2021, "121,763.87"), (2019, "131,000.10")):
        assert see(page, "Direct (Scope 1) carbon dioxide | ton | 131,000.10 125,000.20 121,763.87", raw, year).label != "part"
    page[2] = page[2].replace("Note 3: ", "Note: ")
    assert see(page, "Direct (Scope 1) carbon dioxide | ton | 131,000.10 125,000.20 121,763.87", "131,000.10", 2019).label == "part"
    assert see(page, "Direct (Scope 1) carbon dioxide | ton | 131,000.10 125,000.20 121,763.87", "121,763.87", 2021).label != "part"


def test_the_group_of_a_row_and_the_row():
    """Airbus: the first column says "Scope 1 & 2", the row "Total Scope 1 GHG emissions 555 570 585"."""
    page = ["GRI KPI Unit 2022 2021 2020", "Total Scope 1 + Scope 2 CO2 emissions (location based) ktons CO2e 857 889 935", "Scope 1 & 2 EN16 Total Scope 1 GHG emissions (1) ktons CO2e 555 570 585"]
    k = see(page, "Scope 1 & 2 EN16 Total Scope 1 GHG emissions (1) | ktons CO2e | 555 570 585", "555", 2022, "ghg_scope12_total", factor=1000.0)
    assert k.label == "part" and "Scope 1 alone" in k.why["label"]
    assert see(page, "Total Scope 1 + Scope 2 CO2 emissions (location based) | ktons CO2e | 857 889 935", "857", 2022, "ghg_scope12_total", factor=1000.0).label != "part"
    page = ["2022 2021", "Scope 1 & 2: Total Scope 1 and Scope 2 emissions (t CO2e) 857 889"]
    assert see(page, "Scope 1 & 2: Total Scope 1 and Scope 2 emissions (t CO2e) | 857 889", "857", 2022, "ghg_scope12_total").label != "part"


def test_what_a_bank_finances_is_one_category():
    from greenorb_worker.labels import contradiction
    assert contradiction("Scope 3 emissions from financing Million TonCO2eq", "ghg_scope3")                 # Bank Mandiri
    assert not contradiction("Total Scope 3 emissions (tCO2e)", "ghg_scope3")


def test_fresh_water_under_the_total():
    from greenorb_worker.labels import contradiction
    assert contradiction("Total Water Withdrawn Freshwater", "water_withdrawal")                              # AES: 742.88 of 2,758.67 million m3
    assert not contradiction("Total water withdrawal (fresh water and sea water)", "water_withdrawal")
    assert not contradiction("Total water withdrawal", "water_withdrawal")


def test_the_same_energy_in_two_units_beside_another_table():
    """Aarti Industries: megawatt-hours above, gigajoules below, and the emissions to the right of the second table."""
    page = ["Energy Consumption (in Mwh)", "Source FY 2020-21 FY 2021-22 FY 2022-23", "Coal 1475188 1620382 1863436", "Total Energy 1740643 1941577 2189064",
            "Energy consumption (in GJ)", "Source FY 2020-21 FY 2021-22 FY 2022-23 Unit FY 2020-21 FY 2021-22 FY 2022-23", "Coal 53,10,678 58,33,376 67,08,371",
            "Total Energy 62,66,316 69,89,677 7,880,630 Scope 1+2 Emission tCO2e 621,075 7,17,366 8,20,180"]
    k = see(page, "Total Energy | 1740643 1941577 2189064", "2189064", 2023, "energy_total", factor=1.0)
    assert k.whole, k.why
    page[-1] = "Total Energy 22,66,316 19,89,677 4,880,630 Scope 1+2 Emission tCO2e 621,075 7,17,366 8,20,180"
    assert not see(page, "Total Energy | 1740643 1941577 2189064", "2189064", 2023, "energy_total", factor=1.0).whole


def test_a_row_that_repeats_its_energy_in_brackets():
    """Aegis Logistics: 9,917,801 units of electricity over (3,57,04,083.6 MJ); "MJ" is the only unit on the page."""
    page = ["1. Details of total energy consumption (in Joules or multiples) and energy intensity, in the following", "format:", "Parameter FY 2024-25 FY 2023-24", "Total electricity consumption (D) 59,82,383 60,21,945",
            "(2,15,36,578.8 MJ) (2,16,79,002 MJ)", "Total energy consumed (A+B+C+D+E+F) 99,17,801 1,02,85,562", "(3,57,04,083.6 MJ) (3,70,28,023.2 MJ)"]
    row = "Total energy consumed (A+B+C+D+E+F) | 99,17,801 1,02,85,562"
    k = see(page, row, "99,17,801", 2025, "energy_total", factor=1 / 3600)
    assert k.unit == "conflict" and k.near and round(k.value, 1) == 9917.8
    assert see(page, row, "99,17,801", 2025, "energy_total", factor=0.001).unit == "row" and see(page, row, "1,02,85,562", 2024, "energy_total", factor=0.001).proven


def test_the_form_of_a_head_office():
    """Bandhan Bank: the notes under water and under Scope 2 say "Head Office"; the page of the energy has no note."""
    from greenorb_worker.audit import beside_the_office_only
    n = iter(range(1, 99))
    r = lambda m, v, page, y=2024: {"id": next(n), "metric": m, "fiscal_year": y, "value": float(v), "report_id": 1070, "page": page}  # noqa: E731
    rows = [r("energy_total", 1691.86, 168), r("water_withdrawal", 78266, 169), r("ghg_scope2", 1201.5, 170), r("energy_total", 90000, 30), r("waste_generated", 12, 171, 2023)]
    why = ("label", 'The row\'s label says it is a part: "numbers are based on the usage at the Head Office", not the company\'s total.')
    assert list(beside_the_office_only(rows, {rows[1]["id"]: why, rows[2]["id"]: why})) == [rows[0]["id"]]
    assert beside_the_office_only(rows, {rows[2]["id"]: why}) == {}                    # one note may be about its own table


def test_water_used_up_is_not_water_taken_in():
    """Accenture: one row, "Total Water Consumption 1,442,861", was kept as its withdrawal too."""
    page = ["Environment FY23 FY22 FY21 Environment FY23 FY22 FY21", "Business Travel 195,246 132,533 55,657 Cubic Meters", "Employee Commuting 42,653 29,492 18,651 Total Water Consumption 1,442,861 1,100,707 1,019,067"]
    quote = "195,246 132,533 55,657 Cubic Meters Employee Commuting 42,653 29,492 18,651 Total Water Consumption 1,442,861"
    assert see(page, quote, "1,442,861", 2023, "water_withdrawal", method="text").label == "part"
    assert see(page, quote, "1,442,861", 2023, "water_consumption", method="text").label == "total"
    assert see(["Year 2023", "Total water withdrawal m3 1,442,861"], "Total water withdrawal | m3 | 1,442,861", "1,442,861", 2023, "water_consumption").label == "part"
    assert see(["Year 2023", "Total water consumption (withdrawal) m3 1,442,861"], "Total water consumption (withdrawal) | m3 | 1,442,861", "1,442,861", 2023, "water_withdrawal").label == "total"


def test_layouts_that_hid_a_true_total():
    """Figures that were held for how their page is laid out, each from its own page."""
    atlas = ["2018 2019 2020", "CO2 emissions ’000 tonnes (direct energy) – scope 1 6) 21 22 20", "CO2 emissions ’000 tonnes (indirect energy) – scope 2 6) 72 60 57"]
    assert see(atlas, "CO2 emissions ’000 tonnes (indirect energy) – scope 2 6) | 72 60 57", "72", 2018, "ghg_scope2", factor=1000).label == "total"          # "6)" is a note
    abc = ["Indicator 2023", "Scope 1: Direct GHG emissions (Tons of carbon 212,583.03 dioxide equivalent)", "Scope 2: Indirect GHG emissions (Tons of carbon 1,998,863.40 dioxide equivalent)"]
    assert see(abc, "Scope 1: Direct GHG emissions (Tons of carbon | 212,583.03", "212,583.03", 2023).label == "total"                                       # closes behind the number
    mobile = ["Indicator Unit 2021 2022 2023", "Total direct GHG emissions", "(Scope 1)※ Energy Use, Greenhouse Gas Million tons 0.24 0.22 0.22"]
    assert see(mobile, "Total direct GHG emissions | Million tons | 0.24 0.22 0.22", "0.24", 2021, factor=1e6).label == "total"                               # two lines, one label
    cspc = ["Greenhouse Gas Scope 2021 2022 2023 2024 Emissions", "Direct Greenhouse Gas", "TCO2e 580,318.00 564,429.00 663,224.00 474,567.04 Emissions (Scope 1)",
            "Indirect Greenhouse TCO2e 600,682.00 572,613.00 418,037.00 493,310.00 Gas Emissions (Scope 2)"]
    assert see(cspc, "Gas Emissions (Scope 2) | TCO2e | 600,682.00 572,613.00", "600,682.00", 2021, "ghg_scope2").label == "total"                            # the label behind the numbers
    asml = ["CO2 footprint (in kt) - Gross 2018 2019 2020", "Scope 1 - Direct emissions from fossil fuels in our operations 17.5 16.9 15.4", "Scope 2 - Indirect emissions from energy consumption 133.0 141.4 139.8",
            "Total footprint (in kt) - Gross 150.5 158.3 155.2"]
    assert see(asml, "Scope 1 - Direct emissions from fossil fuels in our operations | 17.5 16.9 15.4", "17.5", 2018, factor=1000).label == "total"           # the total of all scopes, not of Scope 1
    cez = ["Energy Intensity Unit 2019 2020 2021", "(consumption of energy in fuel per energy unit supplied)", "Total energy consumption within the organization (A+B-C) TJ 404,916 379,855 344,176"]
    assert see(cez, "Total energy consumption within the organization (A+B-C) | TJ | 404,916 379,855 344,176", "404,916", 2019, "energy_total", factor=277.7778).label == "total"
    meta = ["Market-based (in metric tons CO2e) 2017 2018 2019", "GHG intensity per 2017 2018 2019 0.00029 0.00015 0.00008", "monthly active person", "Scope 1 25,000 42,000 44,000"]
    assert see(meta, "Scope 1 | 25,000 42,000 44,000", "25,000", 2017).label == "total"
    assert see(meta[1:], "Scope 1 | 25,000 42,000 44,000", "25,000", 2017).label == "part"                                                                    # nothing says it is an amount
    corning = ["Greenhouse gas emissions Units 2021 2022 2023", "Scopes 1, 2, and 3 (categories 1-4 only). Scope 1 MT CO2e 821,477 773,253 737,593"]
    assert see(corning, "Scope 1 | MT CO2e | 821,477 773,253 737,593", "821,477", 2021).label == "total"
    castellum = ["Tonnes CO2e 2022 2021", "Biogenic emissions — —", "Scope 3 106,355 86,174"]
    assert see(castellum, "Scope 3 | 106,355 86,174", "106,355", 2022, "ghg_scope3").label == "total"
    hapoalim = ["2019 2020 2021", "Scope 1+2 greenhouse-gas emissions (tons CO e)", "Dividends paid to shareholders 1,000 720 1,479"]
    assert see(hapoalim, "Scope 1+2 greenhouse-gas emissions (tons CO e) | 1,000 720 1,479", "1,000", 2019, "ghg_scope12_total").label == "part"              # still another row


def test_units_that_stand_somewhere_else():
    castellum = ["2024 2023 2022", "Absolute Intensity Absolute Intensity Absolute Intensity", "of which Scope 1 628 0.1 292 0.1 550 0.1", "Total energy consumption 414,088 91 458,163 98 456,099 96",
                 "Absolute energy is indicated in MWh and CO2 is indicated in metric tons. Intensity is indicated in kWh per square metre, and CO2 is indicated in kg"]
    assert see(castellum, "of which Scope 1 | 628 0.1 292 0.1 550 0.1", "628", 2024).unit == "caption"
    assert see(castellum, "Total energy consumption | 414,088 91 458,163 98 456,099 96", "414,088", 2024, "energy_total").unit == "caption"
    old = ["2020 2019", "Total energy consumption 279,419 316,239", "Direct emissions 285 458", "Absolute energy in MWh and CO2 in metric tons and intensity, respectively, given in kWh per square metre per"]
    assert see(old, "Direct emissions | 285 458", "285", 2020).unit == "caption"
    evraz = ["EVRAZ’ GHG emissions structure, 2019–2021, million tCO2e GRI 305-5, GRI 305-1, 305-2, SASB EM-MM-110a.1", "2019 2020 2021", "Direct (Scope 1)1 40.76 41.21 40.17"]
    assert see(evraz, "Direct (Scope 1)1 | 40.76 41.21 40.17", "40.76", 2019, factor=1e6).unit == "caption"
    aig = ["Scope 3 categories/sources of emissions Metric Tons of CO2e", "2019 2020 2021", "Business air travel 44,695 1,394 4,410", "Scope 3 emissions total 419,169 430,602 517,033"]
    assert see(aig, "Scope 3 emissions total | 419,169 430,602 517,033", "419,169", 2019, "ghg_scope3").unit == "caption"
    gecina = ["2022 2023", "Total direct GHG emissions (Scope 1) tCO 2e 2837 934"]
    assert see(gecina, "Total direct GHG emissions (Scope 1) | tCO 2e | 2837 934", "2837", 2022).unit == "row"
    moly = ["2017 2018 2019", "GHG emissions- scope1 500 470 480", "GHG emissions- scope2 490 510 490", "Total greenhouse gas emissions (thousand tonnes) 990 980 970"]
    k = see(moly, "GHG emissions- scope1 | 500 470 480", "500", 2017)
    assert k.unit == "conflict" and k.near and k.value == 500_000
    assert k.label == "total" and k.whole                                                # "scope2" is not another "scope1"
    other = see(moly[:3] + ["Total greenhouse gas emissions (thousand tonnes) 1,990 1,980 1,970"], "GHG emissions- scope1 | 500 470 480", "500", 2017)
    assert not other.near                                                                # a total that is not their sum proves nothing
    basf = ["Our total energy consumption amounted to 75.6 million MWh in 2024."]
    assert see(basf, "Our total energy consumption amounted to 75.6 million MWh in 2024", "75.6", 2024, "energy_total", method="prose", factor=1e6).unit == "row"


def test_a_remark_about_water_stress_in_the_first_table():
    """Chambal Fertilisers: the question about all its water, then "located in a water stressed state"."""
    row = "Total volume of water withdrawal (in kiloliters) | 1,48,93,599 1,50,03,822"
    first = ["3. Provide details of the following disclosures related to water, in the following format:", "Since the Urea plants of the Company are located in a water stressed state, the Company has been mindful of its use",
             "Parameter FY 2022-23 FY 2021-22", "Total volume of water withdrawal (in kiloliters) 1,48,93,599 1,50,03,822"]
    assert see(first, row, "1,48,93,599", 2023, "water_withdrawal").label == "total"
    second = ["3. Water withdrawal, consumption and discharge in areas of water stress (in kiloliters):", *first[2:]]
    assert see(second, row, "1,48,93,599", 2023, "water_withdrawal").label == "part"


def test_what_the_released_layouts_must_not_release():
    """Read after the check that released them: three rows that are not the company's Scope 1 or 2."""
    bpm = ["Greenhouse gas emissions avoided Unit 2023 2022 2021", "Scope 1 - natural gas** t CO2eq 41.8 25.9 25.9", "Scope 2 - electricity*** t CO2eq 70.3 55.0 169.5", "Scope 3 - commuting t CO2eq 1,229.5 1,349.3 1,736.3"]
    assert see(bpm, "Scope 2 - electricity*** | t CO2eq | 70.3 55.0 169.5", "70.3", 2023, "ghg_scope2").label == "part"
    heat = ["GHG emissions Unit 2023 2022", "Scope 2 - electricity t CO2eq 7,030 5,500", "Scope 2 - district heating t CO2eq 1,200 1,100"]
    assert see(heat, "Scope 2 - electricity | t CO2eq | 7,030 5,500", "7,030", 2023, "ghg_scope2").label == "part"
    both = ["GHG emissions Unit 2023 2022", "Scope 2 - electricity (location-based) t CO2eq 7,030 5,500", "Scope 2 - electricity (market-based) t CO2eq 1,200 1,100"]
    assert see(both, "Scope 2 - electricity (location-based) | t CO2eq | 7,030 5,500", "7,030", 2023, "ghg_scope2_location").label == "total"
    daikin = ["2018 2019 2020", "Energy-induced CO2 830 860 720", "(Scope1) 220 220 220", "(Scope2) 620 640 500", "HFC (Scope1) 180 160 100", "PFC (Scope1) 290 300 240", "Unit: 1,000 tons-CO2"]
    assert see(daikin, "(Scope1) | 220 220 220", "220", 2018, factor=1000).label == "part"
    water = ["Year 2023 2022", "Total volume of water withdrawal (in kilolitres) 145665 122474", "Total volume of water consumption (in kilolitres) 145665 122474"]
    assert see(water, "Total volume of water withdrawal (in kilolitres) 145665 122474 Total volume of water consumption (in kilolitres) 145665", "145665", 2023, "water_consumption", method="llm").label == "total"


def test_printed_hyphens_are_hyphens():
    """Autodesk's "Location‑based" and "Market‑based" rows are two ways to count one thing, not two sources of it."""
    from greenorb_worker.evidence import adds_to_a_total
    from greenorb_worker.metrics import HYPHENS, match_metric
    assert match_metric("Scope 2 Location‑based: Indirect emissions") == "ghg_scope2_location" and match_metric("Scope 2 (market‑based)") == "ghg_scope2_market"
    means = "Indirect emissions from the use of purchased electricity, steam, heating, and cooling"
    page = [f"Scope 2 Location‑based: {means} 11,100 10,200 9,000", f"Scope 2 Market‑based: {means} 101 102 97"]
    assert not adds_to_a_total([x.translate(HYPHENS) for x in page], 0, page[0].translate(HYPHENS).split(" 11,")[0], "11,100")
    assert not adds_to_a_total([f"Scope 2: {means} 11,100", f"Scope 2, restated: {means} 10,900"], 0, f"Scope 2: {means}", "11,100")
    parts = ["Scope 2 - electricity 70", "Scope 2 - district heating 1,200"]
    assert adds_to_a_total(parts, 0, "Scope 2 - electricity", "70")


def test_the_title_of_the_table_says_how_scope_2_is_counted():
    """Becton Dickinson: 441,696 (location-based) and 320,209 (market-based) for one year are no restatement."""
    from greenorb_worker.evidence import method_above
    first = ["GHG emissions – Scopes 1 and 2 (location-based)", "FY 2019 baseline FY 2020 FY 2021 FY 2022", "Metric tonnes CO2e, absolute emissions",
             "Scope 1 148,088 144,999 155,403 150,534", "Scope 2 455,126 441,696 432,841 442,260"]
    assert method_above(first, 4) == "location"
    second = ["GHG emissions, by source – Scopes 1 and 2 (market-based)", "FY 2019 baseline FY 2020 FY 2021", "Metric tonnes CO2e, absolute emissions", "Total Scope 1 167,092 154,768 160,320",
              "Diesel 2,579 3,120 2,630", "Fleet 31,542 27,019 30,235", "Total Scope 2 356,057 320,209 281,789"]
    assert method_above(second, 6) == "market"
    assert method_above(["Our Scope 2 is market-based since we buy certificates for all of our plants and offices.", "Energy use in our plants", "Scope 2 5,000 6,000"], 2) is None
    assert method_above(["Scope 2 (market-based)", "Scope 1 emissions", "2023 2024", "Scope 2 5,000 6,000"], 3) is None
    # Estée Lauder prints 1.9 (market-based) and 63.1 (location-based) thousand tonnes, the method under each, text beside both.
    lauder = ["SCOPE 2: 1.9 • Indirect emissions associated with purchased electricity (inclusive of electric", "Market-based Thousand metric tons and hybrid vehicle charging at non-ELC locations), district heat, and purchased",
              "• Scope 2 market-based emissions include renewable electricity sourced from", "SCOPE 2: 63.1 contractual agreements including utility contracts, EACs, a VPPA, and the",
              "Location-based Thousand metric tons application of country or regionally specific residual mix emission factors for"]
    from greenorb_worker.evidence import method_begins_the_next
    assert method_above(lauder, 3) is None and method_begins_the_next(lauder, 3) == "location" and method_begins_the_next(lauder, 0) == "market"
    assert method_begins_the_next(["Scope 2 5,000", "Location-based 4,000"], 0) is None                       # the next row has its own figure


def test_a_year_that_goes_on_in_the_next_line():
    """"FY 2024-" over "25" is 2024-25. The reader had it right and this check moved it to 2024 (26 Dec 2026)."""
    from greenorb_worker.evidence import join_wrapped_years
    row = "Total Scope 1 emissions | Metric tonnes of CO2 equivalent | 8,56,434 7,90,112"
    rows = ["Total Scope 1 emissions Metric tonnes of CO2 equivalent 8,56,434 7,90,112"]
    for heading in (["Parameter Unit FY 2024- FY 2023-", "25 24"], ["Parameter Unit Current Financial Previous Financial", "Year (FY 2024- Year (FY 2023-", "25) 24)"], ["Parameter Unit FY 2024\u2013 FY 2023\u2013", "2025 2024"],
                    ["Parameter Unit FY 2024-", "Unit", "25"]):
        k = see([*heading, *rows], row, "8,56,434", 2025, doc=2025)
        assert (k.year, k.fiscal_year) == ("heading", None) or len(heading) == 3 and k.fiscal_year is None, heading
    for left in ("Emissions since 2019-\n12 sites", "in 2019- \nScope 1 25 24", "2019-\n25"):
        assert join_wrapped_years(left) == left


def test_a_unit_only_the_model_saw_is_no_unit():
    page = ["Emissions (tonnes CO2e) 2023 2024", "Total Scope 1 emissions 76,020 71,305"]
    row = dict(id=1, metric="ghg_scope1", fiscal_year=2024, value=71_305_000.0, raw_value="71,305", raw_unit="thousand tonnes CO2e", quote=page[1], method="llm", period_label="2024", report_id=1, page=1)
    k = look(row, "\n".join(page))
    assert k.unit == "conflict" and not k.proven
    assert look({**row, "value": 71_305.0}, "\n".join(page)).proven                       # the page's unit fits
    kt = ["Emissions (thousand tonnes CO2e) 2023 2024", page[1], "Total Scope 3 emissions 1,912,400 1,840,250"]
    assert look(row, "\n".join(kt)).proven


def test_a_table_that_goes_on_from_the_page_before():
    before = "\n".join(["Parameter Unit FY 2024-25 FY 2023-24", "Total energy consumed (A+B+C+D+E+F) GJ 12,34,567 11,22,333"])
    page = "Total Scope 1 emissions Metric tonnes of CO2 equivalent 8,56,434 7,90,112"
    row = dict(id=1, metric="ghg_scope1", fiscal_year=2025, value=856434.0, raw_value="8,56,434", raw_unit="tCO2e", quote="Total Scope 1 emissions | Metric tonnes of CO2 equivalent | 8,56,434 7,90,112",
               method="table", period_label="FY 2024-25", report_id=1, page=2)
    assert not look(row, page).firm and look(row, page, before=before).proven and look(row, page, before=before).firm
    assert not look({**row, "fiscal_year": 2024}, page, before=before).firm                  # the other column
    assert not look(row, page, before=before + "\nThree figures 1,000 2,000 3,000").firm      # another table came between
    assert not look(row, "Our plan for 2030\n" + page, before=before).firm                    # this page has a year of its own
