"""Years counted on the page's text (columns.py). Every heading and row here is from a real report."""
from greenorb_worker.columns import columns, join_percent, place, runs, years_in


def at(heading: str, row: str, raw: str, year: int, nth: int = 0, between: tuple = (), elsewhere=None):
    cells = join_percent(row.split())
    spots = [k for k, c in enumerate(cells) if c.strip("*") == raw]
    lines = [heading, *between, "row"]
    return place(lines, len(lines) - 1, cells, spots[nth], year, elsewhere=elsewhere)


def test_the_columns_of_a_heading():
    assert [c.year for c in columns("Metric Unit 2022 2023 2024")] == [2022, 2023, 2024]
    assert [c.year for c in columns("Parameters FY 2022‐23 (GJ) FY 2021‐22 (GJ) FY 2023‐24 (GJ)")] == [2023, 2022, 2024]      # U+2010 hyphens
    assert [c.year for c in columns("Unit 20242 20232 20222 20212 2018 2017")] == [2024, 2023, 2022, 2021, 2018, 2017]        # footnotes on the years
    assert [c.year for c in columns("Metric units RY-2023 RY-2022 RY-2021")] == [2023, 2022, 2021]
    assert [c.year for c in columns("Unit F21 F22 F23")] == [2021, 2022, 2023]
    assert [c.year for c in columns("Item Year 2016 2017 2018 2019 2019 Goals 2020 Goals")] == [2016, 2017, 2018, 2019, None, None]
    assert [c.year for c in columns("2024 2023 Deviation")] == [2024, 2023, None]
    assert years_in("In 2020, Scope 3 GHGs were 14.7 million metric tonnes CO2e") == [2020]
    assert years_in("a target of 20,244 tonnes") == []


def test_two_tables_on_one_line_and_sentences():
    assert runs("Description Unit 2024 2025 Description Unit 201950 2023 2024 2025") == ((2024, 2025), (2019, 2023, 2024, 2025))
    assert runs("In 2021, the company cut its emissions compared with the level of 2020") == ()
    assert runs("FY 2023-24 (Current Financial Year) FY 2022-23 (Previous Financial Year)") == ((2024, 2023),)


def test_a_row_with_as_many_figures_as_the_heading_has_years():
    assert at("Metric Unit 2022 2023 2024", "1,450,639 1,387,937 1,615,509", "1,615,509", 2024).year == 2024
    p = at("SUSTAINABILITY PRIORITY KEY PERFORMANCE INDICATORS 2019 2022", "500,604 376,172", "500,604", 2021)
    assert (p.kind, p.year) == ("exact", 2019)
    assert at("Key performance indicator for 2020 Unit 2016 2017 2018 2019 2020", "61 100 100 100 100", "100", 2018, nth=1).year == 2018
    assert at("Description Unit 2024 2025 Description Unit 201950 2023 2024 2025", "513,078 441,385 418,013 433,680", "441,385", 2023).year == 2023


def test_notes_and_changes_beside_the_figures():
    assert at("Metric Unit 2022 2023 2024", "7 1,450,639 1,387,937 1,615,509", "1,615,509", 2024).kind == "agrees"        # "Scope 3 GHG Emissions 7"
    assert at("GHG Emissions Unit 2024 2023 2022 Notes", "190,984 178,001 179,211 2", "178,001", 2023).kind == "agrees"
    assert at("2024 2023 Deviation", "93,827 91,724 2.3", "93,827", 2024).year == 2024
    assert at("INDICATOR UNIT (BASELINE) 2022 2023 2024", "21,776 12,180 11,492 9,389", "9,389", 2024).kind == "agrees"
    assert at("Variance Variance 2020 2021 2022 2023 2024 (Metric Tons CO2e)3 to 2023 to 2020", "7,822 9,758 10,019 9,016 8,975 (<1%) 15%", "9,016", 2023).year == 2023
    assert at("2022 2021VIII ∆ 22-21", "37,026 4,254 770 %", "37,026", 2022).year == 2022
    assert at("Scope 2 GHG emissions 2024 2023 2022 2021 2020 2016", "2,241 2,232 2,519 2,574 2,676 3,052 2024 2023 2022 2021 2020", "2,574", 2021).year == 2021


def test_base_years_the_layout_reader_took_for_the_year_before():
    assert at("Environment 2012 2022 2023 2024", "74,784 28,804 29,221 26,749", "74,784", 2021).year == 2012
    assert at("Total emissions (t CO2 eq) 2021 2023 2024 Haier Europe Carbon Emission Trend", "18,883 17,209 17.030", "17,209", 2022).year == 2023
    assert at("EMISSIONS (t CO2 eq.) 2017 2022", "916,698 751,862", "916,698", 2021).year == 2017
    assert at("Sustainability at Fortum accordance with the requirements of the GHG Protocol Climate and resources 2022 1) 2021", "41.2 51.0", "41.2", 2021).year == 2022


def test_columns_of_change_and_targets_are_not_counted_as_years():
    assert at("Energy indirect (Scope 2) GHG emissions in units of 2019 % change 2021 2022 2023", "1,037,460 893,955 849,006 850,290 0.1%", "849,006", 2022).year == 2022
    assert at("CO2 footprint (in kt) - Gross 3,4 2018 2019 2020 Target 2025", "17.5 16.9 15.4", "15.4", 2020).year == 2020
    assert at("Parameter Unit FY 2022-23 FY 2021-2225", "1,89,900 2,01,676", "2,01,676", 2022).year == 2022
    assert at("Item Year 2016 2017 2018 2019 2019 Goals 2020 Goals", "2 399,331 366,471 345,508 351,505 2", "399,331", 2016).kind != "other"
    p = at("Unit 2015 2024 2025 vs. 2024 2030 Year 2035 year", "524 509 -3%", "524", 2024)
    assert not (p.kind == "exact" and p.year != 2024)


def test_a_heading_further_up_that_fits_as_well():
    lines = ["Electricity consumption (MWh) 2021 2020", "Total 1,599 1,137", "2021 share of total EQT Exeter 2020 2019", "sources 1,596 1,036", "Renewable electricity share ~100% 91%"]
    p = place(lines, 4, ["~100%", "91%"], 1, 2020)           # another table's heading stands nearer and says 2019: the page alone cannot tell
    assert (p.kind, p.year) == ("names", None)
    assert place(["Like-for-Like Goal:", "Progress From 2015 to 2025", "Total Portfolio", "Scope 1 64,731 69,093"], 3, ["64,731", "69,093"], 0, 2019).kind == "none"


def test_the_second_heading_of_a_table():
    """Avnet: company data by fiscal year, then energy and emissions by calendar year. The table reader kept the first heading."""
    lines = ["DESCRIPTION UNIT FY21 FY22 FY23 FOOTNOTES", "Percent of sites certified - Not reported 50% 62% -", "DESCRIPTION UNIT CY20 CY21 CY22 FOOTNOTES", "Energy",
             "Total energy consumed MWh 108,137 113,406 108,360 2,3", "Scope 1 GHG emissions mtCO2e 6,866 6,556 8,219 4", "Scope 3 emissions mtCO2e 43,864 49,705 55,218"]
    assert place(lines, 5, "6,866 6,556 8,219 4".split(), 1, 2022).year == 2021
    assert place(lines, 4, "108,137 113,406 108,360 2,3".split(), 0, 2021).year == 2020
    assert place(lines, 6, "43,864 49,705 55,218".split(), 2, 2023).year == 2022
    assert place(lines, 6, "43,864 49,705 55,218".split(), 2, 2022).kind == "exact"


def test_targets_beside_the_years_and_headings_cut_up():
    from greenorb_worker.columns import years_in
    assert years_in("Metric Target 2021 2020 2019") == [2021, 2020, 2019]              # Scotiabank: a column "Target", then three years
    assert years_in("Target 2025 2024 2023") == [2024, 2023] and years_in("2024 2023 Target 2030") == [2024, 2023]
    lines = ["Metric 2021 2020 2019", "a", "Metric Target 2021 2020 2019", "Scope 1 12,433 12,783 15,221"]
    assert place(lines, 3, "12,433 12,783 15,221".split(), 0, 2021).year == 2021
    lines = ["FY2014 FY2015 FY2016", "(2015/3) (2016/3) (2017/3)", "(1) Total energy consumed 683,021 685,503 735,810"]                       # Advantest: the year and the month it ends in
    assert place(lines, 2, "683,021 685,503 735,810".split(), 0, 2014).year == 2014
    lines = ["Financials 2024 2023 2022 2021 2020 Ratios 2024 2023 2022 2021 2020", *["x"] * 6, "2023 2022 2021 2020Gross investment 2,092 2,030 1,514 1,180 1,121 Sustainability 2024",
             "Total CO2 scope 1 ('000 tCO2e) 202 220 215 135 80"]                                                                              # DSV
    assert [place(lines, 8, "202 220 215 135 80".split(), k, 2024 - k).year for k in range(5)] == [2024, 2023, 2022, 2021, 2020]


def test_the_heading_of_the_table_next_door():
    lines = ["Other Fuels Metric 2019 2023 2024 2025 2030 Target", "a", "b", "Metric 2024 2025 Percentage of refrigerants 91.3% Private Delivery Fleet", "c",
             "*Scope 1 and 2 market-based method Tonnes of CO2e 30,681 85,330 62,210 78,008"]
    assert place(lines, 5, "30,681 85,330 62,210 78,008".split(), 1, 2023).year == 2023
    lines = ["FY 2019 baseline FY 2020 FY 2021 FY 2022 FY 2023 FY 2024 Percentage of", "Scope 1 155,663 152,147 158,978 156,974 166,992 176,565 emissions baseline FY 2022 FY 2023 FY 2024 emissions",
             "Scope 2 411,133 373,594 400,233 397,728 380,342 381,403 Category 1"]
    assert place(lines, 2, "411,133 373,594 400,233 397,728 380,342 381,403".split(), 1, 2020).year == 2020
    # Two lines of heading, read out of order: "Baseline FY2020 | FY2021 FY2022 FY2023".
    assert at("FY2021 FY2022 FY2023 FY2020", "471,188 465,257 461,968 437,433", "465,257", 2021).kind != "exact"
    assert at("Metric FY 2019 FY 202045, FY 202147", "355,367 278,844 275,686", "355,367", 2020).year == 2019


def test_amounts_beside_their_percentages():
    heading, between = "2025 2024 2023", ("t % t % t %",)
    assert at(heading, "988.93 100% 1,113.02 100% 1,157.14 100.0%", "1,157.14", 2023, between=between).year == 2023
    p = at("2020 2019 2018", "42.4 1,158 27.7 2,166 28.8 2,317", "42.4", 2020)
    assert p.kind == "share"


def test_several_columns_under_each_year():
    assert at("2022 2021*", "31,994.66 42,670.71 32,784.12 43,978.80", "32,784.12", 2021).kind == "parts"
    assert at("Disclosure 2021 2022 2021 2022 2021 2022 2021 2022 2021 2022", "10,561 8,898 1,800 1,344 772 740 1,268 898 14,400 11,880", "1,800", 2021).kind == "parts"
    assert at("FY 2022-23 FY 2023-24 FY 2024-25", "251 257 508 252 200 452 254 195 449", "252", 2024).kind == "parts"
    # Only one year is doubled, and this figure is another year's.
    assert at("2022 2022 2021 2020 2019", "3,539 2,994 2,281 3,311 8,357", "3,311", 2020).year == 2020


def test_years_the_heading_does_not_name():
    p = at("Greenhouse Gas 2022 Total 2020 TR 2021 TR 2022 TR 2022 RO", "80,098 88,051 92,464 22,460 114,924", "114,924", 2023)
    assert p.kind in ("other", "parts")
    assert at("Total 2019 2020", "5", "5", 2023).kind == "other"


def test_the_words_in_front_of_the_years():
    assert at("PEOPLE Emissions Intensity Units 2011 2018 2019 2020 2021 YOY", "18.20 15.06 14.63 11.72 11.99 2%", "15.06", 2018).title.endswith("Emissions Intensity Units")
    assert at("EMISSIONS (MTCO2e) 2019 2020 2021 2022 GHG INTENSITY 2019 2020 2021 2022", "39,015 42,467 42,478 58,686", "42,478", 2021).title == ""


def test_a_blank_pair_of_columns():
    assert at("2022 2021*", "- - 374.17 1,153.55", "374.17", 2021).kind == "parts"


# ── a row that prints its own change ───────────────────────────────────────────────────────────
from greenorb_worker.columns import by_change, pair_of_change  # noqa: E402


def test_which_of_two_figures_is_the_later():
    assert pair_of_change("475,415 323,154 306,884 -5.03% 303,034 47,542".split(), True)[:2] == (2, 1)
    assert pair_of_change("24,421 35,855 -32%".split(), True)[:2] == (0, 1)
    assert pair_of_change("20,844 21,779 (4%) 21,856".split(), True)[:2] == (0, 1)
    assert pair_of_change("2.49 2.65 -0.16 -5.8% ~2.47".split(), True)[:2] == (0, 1)          # the difference stands between
    assert pair_of_change("3,128,177 3,013,837 4%".split(), True)[:2] == (0, 1)
    assert pair_of_change("3,128,177 3,013,837 4%".split(), False) is None                     # the sign may be lost: either order would do
    assert pair_of_change("100 200 50%".split(), False)[:2] == (0, 1)                          # half of it, either way
    assert pair_of_change("5,000 5,000 0%".split(), True) is None
    assert pair_of_change("1,200 3,400 -7%".split(), True) is None                             # not the change of these two


def _by_change(page, row, raw, stored, report_year=2024):
    lines = [*page.split("\n"), row]
    cells = row.split(" | ")[-1].split()
    return by_change(lines, len(lines) - 1, cells, cells.index(raw), stored, report_year)


def test_a_climate_table_with_targets():
    heading = "Retrospective Milestones and target years\nAnnual\nBase year 2024 vs. % target\n2023 2024 2025 2030*** 2050\n2020 2023 / Base\nyear"
    row = "Gross scope 1 GHG emissions (tCO2eq) | 475,415 323,154 306,884 -5.03% 303,034 47,542"
    assert _by_change(heading, row, "306,884", 2023).year == 2024
    assert _by_change(heading, row, "323,154", 2023).year == 2023
    assert (p := _by_change(heading, row, "303,034", 2024)).year is None and "target" in p.why
    heading = "Retrospective Targets\nT CO2 e (equivalent) 2024 2023 variationAnnual(%) 2022 (baseyear) 2025 2030 Progreso(%)"
    row = "Gross Scope 1 GHG emissions (t CO2 eq) | 106,289 106,459 -0.2% 95,242"
    assert _by_change(heading, row, "95,242", 2025, 2025).year == 2022
    heading = "2023 target /\n2024 (base year) % 2025 2030 2050 Base year"
    row = "Scope 1 GHG emissions (t CO2e) | 185,546 194,390 -4.5% 182,805 127,501"
    assert _by_change(heading, row, "194,390", 2023).year == 2023
    assert _by_change(heading, row, "182,805", 2025).year is None


def test_a_base_year_printed_apart_is_left_open():
    heading = "2022 Change vs. target /\n(target target baseline\n2024 2023 Change baseline) baseline 2025 2030 2050 year"
    assert _by_change(heading, "Scope 1 emissions | 20,844 21,779 (4%) 21,856", "21,856", 2022) is None


def test_the_latest_year_stands_on_the_next_line():
    """National Bank of Greece: the pair whose change is printed is 2023 and 2022 revised, not 2022 and 2021."""
    heading = "Unit 2021 2022\nRevised*\n2023 (%) 2022R*\n-2023 delta"
    row = "Scope 1 tCO2e | 2,381 2,544 1,597 -37%"
    assert _by_change(heading, row, "1,597", 2023, 2023).year == 2023
    assert _by_change(heading, row, "2,544", 2022, 2023).year == 2022
    assert _by_change(heading, row, "2,381", 2021, 2023) is None


def test_the_changes_say_which_figure_is_the_latest():
    from greenorb_worker.columns import latest_by_changes
    cells = "16,169 12,824 20,463 18,545 44.61% -9.38%".split()                        # Eurobank: 2021, 2022, 2022 recalculated, 2023
    assert latest_by_changes([], 0, cells) == 3
    assert latest_by_changes([], 0, "423.8 547.0 367.5 -22.5% 48.8%".split()) == 0     # each year against the one before
    assert latest_by_changes([], 0, "151 221 -32%".split()) == 0
    assert latest_by_changes([], 0, "151 221 12%".split()) is None and latest_by_changes([], 0, "151 221".split()) is None


def test_a_heading_out_of_order_is_not_counted():
    lines = ["Parameters FY 2022-23 (GJ) FY 2021-22 (GJ) FY 2023-24 (GJ)", "Total Energy Consumption 13,39,290 13,59,402 11,28,944"]          # Clean Science: the first column is FY 2023-24's
    assert place(lines, 1, "13,39,290 13,59,402 11,28,944".split(), 0, 2023).kind == "names"
    lines = ["Total GHG emissions unit 2019 2024 2023", "Gross scope 1 GHG emissions 4,539 1,480 1,945"]                                       # Aegon: a base year in front
    assert place(lines, 1, "4,539 1,480 1,945".split(), 1, 2024).year == 2024


def test_milestones_behind_the_years():
    from greenorb_worker.columns import _out_of_order
    assert not _out_of_order([2024, 2023, None, 2025, 2030, 2050]) and not _out_of_order([2023, 2022, 2019, 2030]) and not _out_of_order([2024, 2023, None, 2022, 2025, 2030])
    assert _out_of_order([2023, 2022, 2024]) and _out_of_order([2023, 2022, 2021, 2020, 2024]) and not _out_of_order([2019, 2024, 2023])


def test_two_years_and_their_change():
    assert _by_change("2019 2023 Change", "Scope 1 | 200 150 -25%", "150", 2019, 2023).year == 2023


def test_a_heading_printed_on_two_lines():
    more = ("GHG emissions and energy usage Units 2020* 2021* 2022", "Base Year Reporting Year", "Greenhouse gas emissions")
    see = lambda raw, year: at("2019* 2023", "577 478 481 472 429", raw, year, between=more)  # noqa: E731
    assert (see("429", 2023).kind, see("577", 2019).kind, see("478", 2020).kind) == ("agrees", "agrees", "agrees")
    assert see("429", 2022).year == 2023


def test_columns_of_the_same_year():
    assert at("2021 (in. GV) 2021 (ex. GV) 2020 2019", "52,807 45,317 46,011 49,547", "46,011", 2020).kind == "agrees"
    group = at("2024 2023 2024 2023", "12,368 12,758 11,271 11,524", "12,758", 2023)
    assert (group.kind, group.pair) == ("parts", 11524)
    assert at("2022 2021", "5,626.12 9,576.29 5,762.63 9,257.38", "5,762.63", 2021).pair == 9257.38


def test_headings_with_units_quotes_and_notes():
    assert runs("Parameter FY 2025-26 (in GJ) FY 2024-25 (in GJ)") == ((2026, 2025),)
    assert runs("Parameter 2023-24 (MJ) 2022-23 (MJ)") == ((2024, 2023),)
    assert runs("Parameter FY’2024-2025 FY’2023-24") == ((2025, 2024),)
    assert runs("FY19 (BASELINE SCOPE FY20 (tCO2e) FY21 (tCO2e) FY22 (tCO2e) YEAR) (tCO2e)") == ((2019, 2020, 2021, 2022),)
    assert at("Indicators Unit 2023 2024 2025", "1,2 5,347.64 3,666.11 10,197.29", "5,347.64", 2023).year == 2023        # notes 1 and 2
    assert at("Items 2024 2023", "1 14.21 15.00", "15.00", 2023).year == 2023                                           # note 1
    assert at("Items 2021 2022", "- 25,108 25,793", "25,793", 2022).year == 2022
    assert at("Item 2020 2021 2022", "N/A 1,913,245 1,828,060", "1,913,245", 2021).year == 2021                         # nothing for 2020


def test_a_heading_with_one_year():
    page = ["Environmental Performance 2023", "GHG emissions (MT CO2e)", "Scope 1 12,345", "Emissions intensity (Scope 1+2 per sq. ft.) 0.02819", "Total energy use (kWh) 1,871,618,198"]
    assert place(page, 4, ["1,871,618,198"], 0, 2023).year == 2023
    p = place(["Parameter 2023", "(i) Surface water 0", "Total volume of water withdrawal 7,404.58"], 2, ["7,404.58"], 0, 2021)
    assert (p.kind, p.year) == ("exact", 2023)
    assert place(["We cut our emissions in 2021", "Scope 1 12,345"], 1, ["12,345"], 0, 2023).kind == "none"                # a sentence is no heading


def test_years_that_say_whose_column_it_is():
    assert runs("Greenhouse Gas Emissions (ton CO2e) 2020 TR 2021 TR 2022 TR 2022 RO 2022 Total (TR+RO)") == ((2020, 2021, 2022, 2022, 2022),)
    assert runs("In 2020 and 2021 the plants were closed, 2022 saw them open") == ()
    assert runs("Emission Profile for FY 23 Emission Profile for FY 24") == ((2023, 2024),)
    assert [c.year for c in columns("RY-2023 RY-2022 RY-2021 2022-2023")] == [2023, 2022, 2021, None]
