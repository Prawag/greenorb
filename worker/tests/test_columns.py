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
