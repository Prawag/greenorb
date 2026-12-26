"""The turnover behind every reported intensity. The numbers are from the forms of the companies named."""
from greenorb_worker.audit import company_checks
from greenorb_worker.turnover import second_water_table, slack, turnover_holds, with_their_amounts

_n = iter(range(1, 10_000))


def row(metric, year, value, page, raw=None, report=1, quote="", **more):
    return {"id": next(_n), "metric": metric, "fiscal_year": year, "value": float(value), "page": page, "report_id": report, "raw_value": raw or f"{value}", "quote": quote or metric, **{"report_year": 2024, **more}}


def ghg(year, value, page, raw, report=1):
    return row("intensity_ghg_revenue", year, value, page, raw, report, "Total Scope 1 and Scope 2 emissions per rupee of turnover")


def held(rows, found=None, unsure=()):
    out = turnover_holds(rows, found or {}, set(unsure))
    return {(r["metric"], r["fiscal_year"]) for r in rows if r["id"] in out}


def test_rounding():
    assert slack("0.02") == 0.25 and slack("227.86") < 0.0001 and round(slack("0.0000010"), 3) == 0.05
    assert slack(None) == 0.5


def test_one_year_of_the_row_is_wrong():
    """Birlasoft: 3,585 t and 0.000000068 t per rupee; the form says 2,822 crore."""
    rows = [row("ghg_scope1", 2025, 472, 19), row("ghg_scope2", 2025, 3634, 19), row("ghg_scope1", 2026, 452, 19), row("ghg_scope2", 2026, 3133, 19),
            ghg(2025, 1.5, 19, "0.00000015"), ghg(2026, 0.68, 19, "0.000000068"), row("revenue", 2026, 2822, 2, "28,220.03"),
            row("energy_total", 2025, 8178, 80, report=2), row("intensity_energy_revenue", 2025, 3.0833, 80, "1.11", 2)]
    assert held(rows) == {("intensity_ghg_revenue", 2026)}


def test_the_unit_beside_the_row_is_wrong():
    """Dixon: 0.03 t per million rupees; what was meant is a tenth of that sum. The same unit stands beside the year before."""
    rows = [row("ghg_scope1", 2024, 621, 41), row("ghg_scope2", 2024, 20342, 41), row("ghg_scope1", 2023, 826, 41), row("ghg_scope2", 2023, 17457, 41),
            ghg(2024, 0.3, 41, "0.03"), ghg(2023, 0.2, 41, "0.02"), row("revenue", 2024, 6411.4, 5, "6,41,140")]
    assert held(rows) == {("intensity_ghg_revenue", 2024), ("intensity_ghg_revenue", 2023)}


def test_the_turnover_of_the_year_before():
    """Devyani: the form for 2022-23 gives 18,523.72 million, and 10,610 kl at 0.57 for 2021-22."""
    q = "Water intensity per million rupees of turnover (liters of Water consumed / Turnover)"
    rows = [row("water_consumption", 2022, 10610, 16), row("water_consumption", 2023, 22956, 16), row("intensity_water_revenue", 2022, 0.0057, 16, "0.57", quote=q),
            row("intensity_water_revenue", 2023, 0.0086, 16, "0.86", quote=q), row("revenue", 2023, 1852.372, 4, "18,523.72")]
    found = {r["id"]: ("floor", "outside what any company reports") for r in rows if r["metric"].startswith("intensity")}
    assert held(rows, found) == {("revenue", 2023)}
    rows[-1]["value"] = 2669.3
    assert held(rows, found) == set()


def test_another_turnover_than_the_intensities():
    """Coal India's "turnover" counts the levies, its intensities the revenue from operations."""
    rows = [row("ghg_scope1", 2023, 24006330, 28), row("ghg_scope2", 2023, 7495920, 28), row("ghg_scope1", 2024, 26424706, 28), row("ghg_scope2", 2024, 8241497, 28),
            ghg(2023, 227.86, 29, "227.86"), ghg(2024, 243.51, 29, "243.51"), row("revenue", 2024, 193907.1, 4), row("revenue", 2023, 187455.57, 3, report=2)]
    assert held(rows) == {("revenue", 2023), ("revenue", 2024)}
    # With and without other income is one turnover.
    rows = [row("ghg_scope1", 2024, 100000, 28), row("ghg_scope2", 2024, 17151, 28), ghg(2024, 3.8, 28, "3.80"), row("revenue", 2024, 33500, 4)]
    assert held(rows) == set()


def test_two_agree_against_a_third():
    """Sun Pharmaceutical's water per rupee is the group's; its form and its emissions are the company's in India."""
    rows = [row("ghg_scope1", 2025, 156242, 29), row("ghg_scope2", 2025, 236080, 29), ghg(2025, 17.1, 29, "1.71"), row("revenue", 2025, 23003.3, 4),
            row("water_consumption", 2025, 2184279, 66, report=2), row("water_consumption", 2024, 2286622, 66, report=2),
            row("intensity_water_revenue", 2025, 63.4, 66, "6.34", 2), row("intensity_water_revenue", 2024, 72.4, 66, "7.24", 2),
            row("ghg_scope1", 2024, 111175, 29), row("ghg_scope2", 2024, 237766, 29), ghg(2024, 17.2, 29, "1.72")]
    assert held(rows) == {("intensity_water_revenue", 2025), ("intensity_water_revenue", 2024)}


def test_an_amount_whose_scale_was_lost_still_tells():
    """Coal India: 2,833.05 and 2,915.47 lakh kilolitres at 0.041 and 0.020: one is worked out from the water withdrawn."""
    q = "Water intensity per rupee of turnover (Total water consumption / Revenue from operations)"
    rows = [row("water_consumption", 2024, 2833.05, 29), row("water_consumption", 2025, 2915.47, 29), row("intensity_water_revenue", 2024, 4100, 29, "0.041", quote=q), row("water_withdrawal", 2024, 585344300, 29),
            row("intensity_water_revenue", 2025, 2000, 29, "0.020", quote=q), row("revenue", 2025, 143369, 4), row("ghg_scope12_total", 2024, 34666203, 31), ghg(2024, 243.51, 31, "243.51")]
    assert held(rows, unsure=[rows[0]["id"], rows[1]["id"]]) == {("intensity_water_revenue", 2024)}


def test_an_intensity_is_worth_its_amount():
    """Exide: 65.84 kl per crore is worked out from the plants in water-stressed areas."""
    rows = [row("water_consumption", 2025, 1092241, 185), row("intensity_water_revenue", 2025, 65.84, 185, "65.84"), row("water_consumption", 2025, 2043676, 179)]
    found = {rows[0]["id"]: ("label", "sites in water-stressed areas only")}
    assert list(with_their_amounts(rows, found)) == [rows[1]["id"]]
    assert with_their_amounts(rows, {rows[0]["id"]: ("floor", "its scale was lost")}) == {}


def test_the_second_water_table_of_the_form():
    up = "Total Scope 1 emissions (Break-up of the GHG into CO2, CH4, N2O, HFCs, PFCs, SF6, NF3, if available)"
    rows = [row("ghg_scope1", 2024, 28540, 40, quote=up), row("water_withdrawal", 2024, 4887220, 38, quote="Total volume of water withdrawal (in KL) (i + ii + iii + iv + v)"),
            row("water_consumption", 2024, 5202292, 45, quote="Total volume of water consumption17 (in KL) | 52,02,292.26"),
            row("intensity_water_revenue", 2024, 810, 45, quote="Water intensity per rupee of turnover14 (Water consumed/ turnover) | 0.000081"),
            row("water_withdrawal", 2023, 100, 200, quote="Total volume of water withdrawal"), row("water_consumption", 2023, 4478485, 45, quote="Total water consumed at all sites")]
    out = second_water_table(rows, {})
    assert set(out) == {rows[2]["id"], rows[3]["id"]} and "water-stressed" in out[rows[2]["id"]]
    # A form whose emissions were not read: the waste comes before the second table as well.
    rows = [row("waste_generated", 2024, 244362, 41, quote="Total (A+B+C+D+E+F+G+H) | 2,44,361.87"), row("water_consumption", 2024, 5202292, 45, quote="Total volume of water consumption17 (in KL) | 52,02,292.26"),
            row("water_consumption", 2024, 7241284, 38, quote="Total volume of water consumption17 (in KL) | 72,41,284.07")]
    assert set(second_water_table(rows, {})) == {rows[1]["id"]}
    # Godrej Industries: the chapter on water prints the first table again, three pages after the emissions.
    rows = [row("ghg_scope1", 2024, 28540, 45, quote=up), row("water_withdrawal", 2024, 833149, 48, quote="Total volume of water withdrawal (in kiloliters) (i + ii + iii + iv + v)"),
            row("water_consumption", 2024, 700000, 48, quote="Total volume of water consumption (in kiloliters)")]
    assert second_water_table(rows, {}) == {}
    # The assurance statement before the form lists the emissions as well.
    rows = [row("ghg_scope1", 2024, 28540, 30, quote=up), row("water_consumption", 2024, 5202292, 38, quote="Total volume of water consumption (in KL)"), row("ghg_scope1", 2024, 28540, 40, quote=up)]
    assert second_water_table(rows, {}) == {}
    # Every plant is in such an area: both tables give the same number.
    rows = [row("ghg_scope1", 2024, 28540, 40, quote=up), row("water_consumption", 2024, 5202292, 38, quote="Total volume of water consumption (in KL)"), row("water_consumption", 2024, 5202292, 45, quote="Total volume of water consumption (in KL)")]
    assert second_water_table(rows, {}) == {}


def test_in_the_whole_audit():
    up = "Total Scope 1 emissions (Break-up of the GHG into CO2, CH4)"
    rows = [row("ghg_scope1", 2025, 35896, 181, quote=up), row("ghg_scope2", 2025, 350643, 181), row("water_consumption", 2025, 2043676, 179, quote="Total volume of water consumption (in kiloliters)"),
            row("water_consumption", 2025, 1092241, 185, quote="Total volume of water consumption (in kiloliters)"),
            row("intensity_water_revenue", 2025, 65.84, 185, "65.84", quote="Water intensity per rupee of turnover (Water consumed / turnover)")]
    checks = company_checks(rows)
    assert {r["page"] for r in rows if r["id"] in checks} == {185}


def test_counted_the_old_way_with_one_year_replaced():
    """DLF: Scope 2 of 328,646 and 328,476 t for 2023 and 2024; next year's form puts 2024 at 153,884 t."""
    from greenorb_worker.audit import counted_the_old_way
    q, q2 = "Total Scope 2 emissions | 3,28,476.35 3,28,646.33", "Total Scope 2 emissions | 1,52,168.43 1,53,884.35"
    rows = [row("ghg_scope2", 2023, 328646, 40, quote=q), row("ghg_scope2", 2024, 328476, 40, quote=q),
            row("ghg_scope2", 2024, 153884, 41, report=2, quote=q2, report_year=2025), row("ghg_scope2", 2025, 152168, 41, report=2, quote=q2, report_year=2025)]
    rows[2]["report_year"] = rows[3]["report_year"] = 2025
    out = counted_the_old_way(rows, {rows[1]["id"]: ("rivals", "")}, {rows[1]["id"]: (153884 / 328476, 2025)})
    assert list(out) == [rows[0]["id"]]
    rows[0]["value"] = 160000.0          # no jump beside the newer figure: only 2024 was wrong in the older form
    assert counted_the_old_way(rows, {rows[1]["id"]: ("rivals", "")}, {rows[1]["id"]: (153884 / 328476, 2025)}) == {}


def test_a_form_that_covers_the_year_after_the_one_in_its_file_name():
    """Sunflag's "..._2024.pdf" is the form for 2024-25: every table prints 2024-25 first and 2023-24 beside it. Its turnover is 2025's."""
    from greenorb_worker.audit import settle
    from greenorb_worker.evidence import look
    energy = ["1. Details of total energy consumption (in Joules or multiples) and energy intensity, in the following format :", "Parameter FY 2024-25 FY 2023-24", "Total energy consumed (A+B+C+D+E+F) (GJ) 4,668,464 4,512,300"]
    ghg_ = ["7. Provide details of greenhouse gas emissions (Scope 1 and Scope 2 emissions) and its intensity, in the following format:", "Parameter Unit FY 2024-25 FY 2023-24", "Total Scope 1 emissions (Break-up of the GHG into CO2, CH4) Metric tonnes of CO2 equivalent 612,345 598,765"]
    cover = ["24. (i) Whether CSR is applicable as per section 135 of Companies Act, 2013: Yes", "(ii) Turnover (in Rs.) 3,535.59 Crores", "(iii) Net worth (in Rs.) 2,000.00 Crores"]
    text = {16: "\n".join(energy), 18: "\n".join(ghg_), 3: "\n".join(cover)}
    base = {"report_id": 148, "report_year": 2024, "method": "table", "raw_unit": "", "period_label": "FY 2023-24", "confidence": 0.9, "verified": False}
    rows = [{**base, "id": 1, "metric": "energy_total", "fiscal_year": 2024, "value": 4512300 / 3.6, "raw_value": "4,512,300", "raw_unit": "GJ", "page": 16, "quote": "Total energy consumed (A+B+C+D+E+F) (GJ) | 4,668,464 4,512,300"},
            {**base, "id": 2, "metric": "ghg_scope1", "fiscal_year": 2024, "value": 598765.0, "raw_value": "598,765", "raw_unit": "tonnes", "page": 18, "quote": "Total Scope 1 emissions (Break-up of the GHG into CO2, CH4) | Metric tonnes of CO2 equivalent | 612,345 598,765"},
            {**base, "id": 3, "metric": "revenue", "fiscal_year": 2024, "value": 3535.59, "raw_value": "3,535.59", "method": "text", "period_label": None, "page": 3, "quote": "(ii) Turnover (in Rs.) 3,535.59 Crores"}]
    done = settle(rows, country="India", today=2026, look_at=lambda r: look(r, text[r["page"]], company="Sunflag Iron and Steel", doc_year=r.get("report_year")))
    assert not done.holds, done.holds
    assert done.reports == {148: 2025} and done.years == {3: 2025}
    rows[0]["report_year"] = rows[1]["report_year"] = rows[2]["report_year"] = 2025
    assert settle(rows, country="India", today=2026, look_at=lambda r: look(r, text[r["page"]], company="Sunflag Iron and Steel", doc_year=r.get("report_year"))).reports == {}


def test_employees_that_became_workers():
    rows = [row("employees_total", y, v, 3) for y, v in ((2022, 13080), (2023, 16456), (2024, 16550), (2025, 3390))]
    assert set(company_checks(rows)) == {rows[3]["id"]}


def test_a_part_or_a_slip_beside_the_intensity_says_nothing():
    q = "Water intensity per rupee of turnover (Total water consumption / Revenue from operations)"
    # Cartrade: 5,387 kl withdrawn, "131" consumed, and 0.0000029 kl per rupee of a turnover of 187 crore.
    rows = [row("water_withdrawal", 2024, 5387, 30), row("water_consumption", 2024, 131, 30), row("intensity_water_revenue", 2024, 29, 30, "0.0000029", quote=q), row("revenue", 2024, 186.68, 5),
            row("energy_total", 2024, 649.444, 29), row("intensity_energy_revenue", 2024, 3.6111, 29, "0.0000013")]
    assert held(rows) == set()
    # Adani Energy Solutions: the page has the total from renewable sources, the total of both stands in another report.
    rows = [row("energy_total", 2023, 3435.6, 351), row("intensity_energy_revenue", 2023, 661.865, 351, "0.0002382715"), row("energy_total", 2023, 9160518, 147, report=2),
            row("water_consumption", 2023, 26854, 360), row("intensity_water_revenue", 2023, 1.94, 360, "0.0000001940", quote=q)]
    assert held(rows, {rows[0]["id"]: ("label", "the renewable part")}) == set()
    # A row nobody can name beside it (one port of Adani Ports) is no better.
    rows = [row("energy_total", 2019, 3350, 51), row("intensity_energy_revenue", 2019, 49.1667, 50, "177"), row("energy_total", 2019, 583611, 55), row("intensity_waste_revenue", 2019, 0.57, 153, "0.57"), row("waste_generated", 2019, 6800, 154)]
    assert held(rows, {rows[0]["id"]: ("unproven", "the row's label could not be read")}) == {("intensity_energy_revenue", 2019), ("intensity_waste_revenue", 2019)}
    assert turnover_holds(rows, {rows[0]["id"]: ("unproven", "")}, set(), {rows[0]["id"]}) == {}


def test_one_year_corrected_is_not_another_way_of_counting():
    """Adobe's waste of 2020 was 1,802 t in one report and 803 t in the next, which still prints 1,850 t for 2019."""
    from greenorb_worker.audit import counted_the_old_way
    q, q2 = "Total waste generated (metric tons) | 1,581 1,850 1,802", "Total waste generated | 1,850 803 1,189"
    rows = [row("waste_generated", y, v, 25, quote=q, report_year=2020) for y, v in ((2018, 1581), (2019, 1850), (2020, 1802))]
    rows += [row("waste_generated", y, v, 29, report=2, quote=q2, report_year=2021) for y, v in ((2019, 1850), (2020, 803), (2021, 1189))]
    found, over = {rows[2]["id"]: ("rivals", "")}, {rows[2]["id"]: (803 / 1802, 2021)}
    assert counted_the_old_way(rows, found, over) == {}
    rows[3]["value"] = 900.0               # the newer report gives 2019 anew as well
    assert counted_the_old_way(rows, {**found, rows[1]["id"]: ("rivals", "")}, {**over, rows[1]["id"]: (900 / 1850, 2021)}) == {rows[0]["id"]: counted_the_old_way(rows, {**found, rows[1]["id"]: ("rivals", "")}, {**over, rows[1]["id"]: (900 / 1850, 2021)})[rows[0]["id"]]}


def test_a_report_dated_anew_stays_as_it_is():
    """What the first run moves with its report, the next one finds in place."""
    from greenorb_worker.audit import settle
    from greenorb_worker.evidence import look
    page = {33: "7. Details of greenhouse gas emissions\nParameter FY 2024-25 FY 2023-24\nTotal Scope 1 emissions (tCO2e) 23,000 24,000\nTotal Scope 2 emissions (tCO2e) 71,000 73,000",
            4: "20. Details as at the end of Financial Year:\n3. Total employees (D + E) 48222 44941 93.20% 3281 6.80%"}
    base = {"report_id": 1327, "report_year": 2024, "method": "table", "raw_unit": "tonnes", "period_label": "FY 2023-24", "confidence": 0.9, "verified": False}
    rows = [{**base, "id": 1, "metric": "ghg_scope1", "fiscal_year": 2024, "value": 24000.0, "raw_value": "24,000", "page": 33, "quote": "Total Scope 1 emissions (tCO2e) | 23,000 24,000"},
            {**base, "id": 2, "metric": "ghg_scope2", "fiscal_year": 2024, "value": 73000.0, "raw_value": "73,000", "page": 33, "quote": "Total Scope 2 emissions (tCO2e) | 71,000 73,000"},
            {**base, "id": 3, "metric": "employees_total", "fiscal_year": 2024, "value": 48222.0, "raw_value": "48222", "raw_unit": "people", "period_label": None, "page": 4, "quote": "3. | Total employees (D + E) | 48222 | 44941 | 93.20% | 3281 | 6.80%"}]
    see_ = lambda r: look(r, page[r["page"]], company="Bharat Heavy Electricals", doc_year=r.get("report_year"))  # noqa: E731
    one = settle(rows, country="India", today=2026, look_at=see_)
    assert (one.holds, one.reports, one.years, one.dated) == ({}, {1327: 2025}, {3: 2025}, {3})
    rows[2].update(fiscal_year=2025, period_label="FY2025 (report year)")
    for r in rows:
        r["report_year"] = 2025
    two = settle(rows, country="India", today=2026, look_at=see_)
    assert (two.holds, two.reports, two.years, two.values) == ({}, {}, {}, {})


def test_a_whole_report_in_the_wrong_unit():
    """Dabur's form for 2021-22 heads 0.0096 with "GJ per rupee" and 0.007 with kl per rupee: it means a thousand rupees. The
    next form says 0.93 GJ and 1.57 kl per lakh, and the turnover is 10,889 crore for the group."""
    rows = [row("energy_total", 2022, 217800, 22), row("intensity_energy_revenue", 2022, 26667, 22, "0.0096"), row("water_consumption", 2022, 577594, 22), row("intensity_water_revenue", 2022, 70000, 22, "0.007"),
            row("energy_total", 2021, 201000, 22), row("intensity_energy_revenue", 2021, 27500, 22, "0.0099"), row("revenue", 2022, 10889, 5),
            row("energy_total", 2022, 211691, 33, report=2), row("intensity_energy_revenue", 2022, 25.833, 33, "0.93", 2), row("water_consumption", 2022, 1285180, 33, report=2), row("intensity_water_revenue", 2022, 157, 33, "1.57", 2)]
    out = turnover_holds(rows, {})
    assert {(r["metric"], r["fiscal_year"], r["report_id"]) for r in rows if r["id"] in out} == {
        ("intensity_energy_revenue", 2022, 1), ("intensity_energy_revenue", 2021, 1), ("intensity_water_revenue", 2022, 1), ("revenue", 2022, 1)}
