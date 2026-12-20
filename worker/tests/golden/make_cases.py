"""Builds the synthetic layout cases of the golden corpus (run from worker/: python tests/golden/make_cases.py).

Each case draws a page the way a real filing lays it out, dumps its words, and records the values a
reader should get. Real reports are added with `python -m greenorb_worker dump` instead; this script
only owns the files whose "source" starts with "synthetic".
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pymupdf

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent.parent))

from greenorb_worker.golden import dump_document  # noqa: E402


def pdf(pages: list[list[tuple[float, float, str]]], size: float = 9) -> bytes:
    doc = pymupdf.open()
    for placements in pages:
        page = doc.new_page(width=595, height=842)
        for x, y, text in placements:
            page.insert_text((x, y), text, fontsize=size)
    data = doc.tobytes()
    doc.close()
    return data


def grid(y0: float, rows: list[list[str]], xs: list[float], step: float = 14) -> list[tuple[float, float, str]]:
    out = []
    for i, row in enumerate(rows):
        out += [(x, y0 + i * step, t) for x, t in zip(xs, row) if t]
    return out


def E(metric, fy, value, boundary=None):
    return {"metric": metric, "fiscal_year": fy, "value": value, "boundary": boundary}


COVER = [(40, 80, "Business Responsibility and Sustainability Report"),
         (40, 100, "Financial Year for which reporting is being done: 2024-25")]
X4 = [40, 250, 400, 480]
CASES: list[dict] = []


def case(name, pages, expected, *, status="pass", gap=None, year_hint=None, absent=(), note=""):
    c = {"name": name, "source": f"synthetic layout. {note}".strip(), "status": status}
    if gap:
        c["gap"] = gap
    if year_hint:
        c["year_hint"] = year_hint
    if absent:
        c["absent"] = list(absent)
    c["expected"] = expected
    c["pages"] = dump_document(pdf(pages))
    CASES.append(c)


# 1. The plain BRSR Principle 6 tables.
case("brsr-principle6-basic", [COVER, grid(100, [
    ["Parameter", "Unit", "FY 2024-25", "FY 2023-24"],
    ["Total Scope 1 emissions", "Metric tonnes of CO2 equivalent", "8,56,434", "7,90,112"],
    ["Total Scope 2 emissions", "Metric tonnes of CO2 equivalent", "1,23,456", "1,20,001"],
    ["Total energy consumed (A+B+C+D+E+F)", "GJ", "12,34,567", "11,22,333"],
    ["Total volume of water withdrawal", "kilolitres", "4,56,789", "4,11,000"],
    ["Total volume of water consumption", "kilolitres", "3,10,500", "2,98,400"],
    ["Total Waste generated", "metric tonnes", "12,345.6", "11,900.2"],
], X4)], [
    E("ghg_scope1", 2025, 856434), E("ghg_scope1", 2024, 790112), E("ghg_scope2", 2025, 123456), E("ghg_scope2", 2024, 120001),
    E("energy_total", 2025, 1234567 * 0.277777778), E("energy_total", 2024, 1122333 * 0.277777778),
    E("water_withdrawal", 2025, 456789), E("water_withdrawal", 2024, 411000),
    E("water_consumption", 2025, 310500), E("water_consumption", 2024, 298400),
    E("waste_generated", 2025, 12345.6), E("waste_generated", 2024, 11900.2),
])

# 2. Labels wrapped over three lines, with the unit and numbers on the middle line.
case("brsr-wrapped-labels", [COVER, [
    (360, 90, "FY 2024-25"), (460, 90, "FY 2023-24"), (40, 100, "Parameter"), (200, 100, "Unit"),
    (40, 120, "Total Scope 1 emissions (Break-up of the GHG into CO2,"),
    (200, 126, "Metric tonnes of CO2e"), (360, 126, "8,56,434"), (460, 126, "7,11,746"),
    (40, 132, "CH4, N2O, HFCs, PFCs, SF6, NF3, if available)"),
    (40, 150, "Total Scope 2 emissions (Break-up of the GHG into CO2,"),
    (200, 156, "Metric tonnes of CO2e"), (360, 156, "83,179"), (460, 156, "72,053"),
    (40, 162, "CH4, N2O, HFCs, PFCs, SF6, NF3, if available)"),
    (40, 185, "Total Scope 1 and Scope 2 emissions per rupee of"),
    (200, 191, "tCO2e/crore"), (360, 191, "19.06"), (460, 191, "22.65"), (40, 197, "turnover"),
]], [E("ghg_scope1", 2025, 856434), E("ghg_scope1", 2024, 711746), E("ghg_scope2", 2025, 83179), E("ghg_scope2", 2024, 72053),
      E("intensity_ghg_revenue", 2025, 19.06), E("intensity_ghg_revenue", 2024, 22.65)],
     absent=["ghg_scope12_total"], note="The intensity row is a reported intensity, never a Scope 1+2 total.")

# 2b. BRSR Core intensity rows in their usual unit spellings; PPP and physical-output rows are other measures.
XI = [40, 330, 440, 510]
case("brsr-intensity-rows", [COVER, grid(100, [
    ["Parameter", "Unit", "FY 2024-25", "FY 2023-24"],
    ["Total Scope 1 emissions", "tCO2e", "8,56,434", "7,90,112"],
    ["Total Scope 1 and Scope 2 emissions per rupee of turnover", "tCO2e / Rs. crore", "19.06", "22.65"],
    ["Total Scope 1 and Scope 2 emission intensity per rupee of turnover (PPP)", "tCO2e / Rs. crore", "400", "420"],
    ["Total Scope 1 and Scope 2 emission intensity in terms of physical output", "tCO2e / tonne", "1.9", "2.1"],
    ["Energy intensity per rupee of turnover", "GJ per rupee", "0.0000052", "0.0000061"],
    ["Water intensity per rupee of turnover", "kL / Rs. lakh", "0.12", "0.15"],
    ["Waste intensity per rupee of turnover", "MT / INR million", "0.004", "0.005"],
], XI, step=13)], [
    E("ghg_scope1", 2025, 856434), E("ghg_scope1", 2024, 790112),
    E("intensity_ghg_revenue", 2025, 19.06), E("intensity_ghg_revenue", 2024, 22.65),
    E("intensity_energy_revenue", 2025, 0.0000052 * 1e7 * 0.277777778), E("intensity_energy_revenue", 2024, 0.0000061 * 1e7 * 0.277777778),
    E("intensity_water_revenue", 2025, 12.0), E("intensity_water_revenue", 2024, 15.0),
    E("intensity_waste_revenue", 2025, 0.04), E("intensity_waste_revenue", 2024, 0.05),
], absent=["ghg_scope12_total", "energy_total", "water_withdrawal", "water_consumption", "waste_generated"],
     note="Stored per INR crore of revenue: per rupee x 10^7, per lakh x 100, per million x 10.")

# 3. Calendar years as bare column heads, thousand tonnes, market and location Scope 2.
case("gri-calendar-years-kt", [[(40, 60, "Sustainability Report 2024"), (40, 80, "GHG emissions (thousand tonnes CO2e)")] + grid(110, [
    ["", "2022", "2023", "2024"],
    ["Scope 1", "1,204", "1,150", "1,098"],
    ["Scope 2 (location-based)", "310", "298", "276"],
    ["Scope 2 (market-based)", "150", "120", "88"],
    ["Scope 3", "9,870", "9,455", "9,120"],
], [40, 300, 380, 460])], [
    E("ghg_scope1", 2024, 1098000), E("ghg_scope1", 2023, 1150000), E("ghg_scope1", 2022, 1204000),
    E("ghg_scope2_location", 2024, 276000), E("ghg_scope2_location", 2023, 298000), E("ghg_scope2_location", 2022, 310000),
    E("ghg_scope2_market", 2024, 88000), E("ghg_scope2_market", 2023, 120000), E("ghg_scope2_market", 2022, 150000),
    E("ghg_scope3", 2024, 9120000), E("ghg_scope3", 2023, 9455000), E("ghg_scope3", 2022, 9870000),
])

# 4. Scale words in the caption ("in lakh kilolitres").
case("scale-lakh-kilolitres", [COVER, [(40, 60, "Water (all figures in lakh kilolitres)")] + grid(100, [
    ["Parameter", "FY 2024-25", "FY 2023-24"],
    ["Total volume of water withdrawal", "12.5", "11.9"],
], [40, 400, 480])], [E("water_withdrawal", 2025, 1250000), E("water_withdrawal", 2024, 1190000)],
     note="Scale word in a caption three rows above the values.")

# 5. A period header split over two rows.
case("header-split-over-rows", [COVER, grid(100, [
    ["Parameter", "Unit", "FY 2024-", "FY 2023-"],
    ["", "", "25", "24"],
    ["Total Scope 1 emissions", "Metric tonnes of CO2 equivalent", "8,56,434", "7,90,112"],
], X4)], [E("ghg_scope1", 2025, 856434), E("ghg_scope1", 2024, 790112)],
     note="The period wraps inside the header cell.")

# 5b. A three-line header: wording, then the period split over two more lines.
case("header-three-lines", [COVER, grid(100, [
    ["Parameter", "Unit", "Current Financial", "Previous Financial"],
    ["", "", "Year (FY 2024-", "Year (FY 2023-"],
    ["", "", "25)", "24)"],
    ["Total Scope 1 emissions", "Metric tonnes of CO2 equivalent", "8,56,434", "7,90,112"],
    ["Total volume of water withdrawal", "kilolitres", "4,56,789", "4,11,000"],
], [40, 230, 390, 480], step=11)], [E("ghg_scope1", 2025, 856434), E("ghg_scope1", 2024, 790112),
                                  E("water_withdrawal", 2025, 456789), E("water_withdrawal", 2024, 411000)])

# 6. Current / previous year headers in a document whose year is not stated on the first pages.
case("current-previous-year-headers", [[(40, 80, "Environment disclosures")], grid(100, [
    ["Parameter", "Unit", "Current Financial Year", "Previous Financial Year"],
    ["", "", "(FY 2024-25)", "(FY 2023-24)"],
    ["Total Scope 1 emissions", "tCO2e", "8,56,434", "7,90,112"],
    ["Total Scope 2 emissions", "tCO2e", "1,23,456", "1,20,001"],
], [40, 250, 370, 480])], [E("ghg_scope1", 2025, 856434), E("ghg_scope1", 2024, 790112), E("ghg_scope2", 2025, 123456), E("ghg_scope2", 2024, 120001)])

# 7. A table that carries on over the page break without repeating its header.
case("table-continued-next-page", [COVER, grid(760, [
    ["Parameter", "Unit", "FY 2024-25", "FY 2023-24"],
    ["Total energy consumed (A+B+C+D+E+F)", "GJ", "12,34,567", "11,22,333"],
], X4), grid(80, [
    ["Total Scope 1 emissions", "Metric tonnes of CO2 equivalent", "8,56,434", "7,90,112"],
    ["Total Scope 2 emissions", "Metric tonnes of CO2 equivalent", "1,23,456", "1,20,001"],
], X4)], [E("energy_total", 2025, 1234567 * 0.277777778), E("energy_total", 2024, 1122333 * 0.277777778), E("ghg_scope1", 2025, 856434), E("ghg_scope1", 2024, 790112),
          E("ghg_scope2", 2025, 123456), E("ghg_scope2", 2024, 120001)],
     note="Headings are only on the first page.")

# 7b. The same over three pages, with a page number at the foot of each.
case("table-spans-three-pages", [COVER, grid(746, [
    ["Parameter", "Unit", "FY 2024-25", "FY 2023-24"],
    ["Total energy consumed (A+B+C+D+E+F)", "GJ", "12,34,567", "11,22,333"],
], X4) + [(290, 800, "41")], grid(80, [
    ["Total volume of water withdrawal", "kilolitres", "4,56,789", "4,11,000"],
    ["Total volume of water consumption", "kilolitres", "3,10,500", "2,98,400"],
], X4) + [(290, 800, "42")], grid(80, [
    ["Total Scope 1 emissions", "Metric tonnes of CO2 equivalent", "8,56,434", "7,90,112"],
], X4) + [(290, 800, "43")]], [
    E("energy_total", 2025, 1234567 * 0.277777778), E("energy_total", 2024, 1122333 * 0.277777778),
    E("water_withdrawal", 2025, 456789), E("water_withdrawal", 2024, 411000), E("water_consumption", 2025, 310500), E("water_consumption", 2024, 298400),
    E("ghg_scope1", 2025, 856434), E("ghg_scope1", 2024, 790112)])

# 7c. A table that ends mid-page must not lend its headings to figures on the next page.
case("closed-table-does-not-carry", [COVER, grid(200, [
    ["Parameter", "Unit", "FY 2024-25", "FY 2023-24"],
    ["Total energy consumed (A+B+C+D+E+F)", "GJ", "12,34,567", "11,22,333"],
], X4) + [(40, 300 + 14 * i, f"Narrative paragraph line {i} about governance and policies of the company.") for i in range(20)],
    grid(80, [["Total Scope 1 emissions", "Metric tonnes of CO2 equivalent", "8,56,434", "7,90,112"]], X4)],
    [E("energy_total", 2025, 1234567 * 0.277777778), E("energy_total", 2024, 1122333 * 0.277777778)],
    absent=["ghg_scope1"], note="Two unlabelled columns on the next page have no period of their own.")

# 7d. Figures on the next page that do not sit under the carried columns are left alone.
case("misaligned-next-page-does-not-carry", [COVER, grid(760, [
    ["Parameter", "Unit", "FY 2024-25", "FY 2023-24"],
    ["Total energy consumed (A+B+C+D+E+F)", "GJ", "12,34,567", "11,22,333"],
], X4), grid(80, [["Total Scope 1 emissions", "tCO2e", "8,56,434", "7,90,112"]], [40, 180, 240, 310])],
    [E("energy_total", 2025, 1234567 * 0.277777778), E("energy_total", 2024, 1122333 * 0.277777778)], absent=["ghg_scope1"])

# 8. Standalone and consolidated columns under one period.
case("standalone-consolidated", [COVER, [(330, 86, "Standalone"), (470, 86, "Consolidated")] + grid(100, [
    ["Parameter", "Unit", "FY 2024-25", "FY 2023-24", "FY 2024-25", "FY 2023-24"],
    ["Total Scope 1 emissions", "tCO2e", "5,000", "4,800", "9,000", "8,600"],
], [40, 200, 300, 370, 440, 510])], [
    E("ghg_scope1", 2025, 5000, "standalone"), E("ghg_scope1", 2024, 4800, "standalone"),
    E("ghg_scope1", 2025, 9000, "consolidated"), E("ghg_scope1", 2024, 8600, "consolidated"),
])

# 9. A narrative column beside the table (two-column page).
NARR = ["Our decarbonisation programme covers every", "plant we operate. In 2030 we expect to cut", "emissions by 42 per cent from the 2020 base",
        "through fuel switching, waste heat recovery", "and renewable power purchase agreements", "signed across 14 sites during the year."]
case("narrative-beside-table", [COVER, [(40, 100 + 14 * i, t) for i, t in enumerate(NARR)] + grid(100, [
    ["Parameter", "FY 2024-25", "FY 2023-24"],
    ["Scope 1 (tCO2e)", "8,56,434", "7,90,112"],
    ["Scope 2 (tCO2e)", "1,23,456", "1,20,001"],
], [300, 440, 510])], [E("ghg_scope1", 2025, 856434), E("ghg_scope1", 2024, 790112), E("ghg_scope2", 2025, 123456), E("ghg_scope2", 2024, 120001)])

# 9b. Two tables side by side, sharing baselines but not periods.
case("side-by-side-tables", [COVER, grid(100, [["Parameter", "FY 2024-25", "FY 2023-24"], ["Scope 1 (tCO2e)", "8,56,434", "7,90,112"],
                                               ["Scope 2 (tCO2e)", "1,23,456", "1,20,001"]], [40, 160, 230], step=12)
      + grid(100, [["Parameter", "2022", "2023"], ["Total water withdrawal (kL)", "4,11,000", "4,56,789"],
                   ["Total waste generated (MT)", "900", "950"]], [320, 470, 530], step=12)], [
    E("ghg_scope1", 2025, 856434), E("ghg_scope1", 2024, 790112), E("ghg_scope2", 2025, 123456), E("ghg_scope2", 2024, 120001),
    E("water_withdrawal", 2022, 411000), E("water_withdrawal", 2023, 456789), E("waste_generated", 2022, 900), E("waste_generated", 2023, 950)],
     note="Before E5 the water figures were stored as Scope 1 for 2022 and 2023.")

# 9c. A remarks column after the numbers is not a second table.
case("remarks-column-after-values", [COVER, grid(100, [
    ["Parameter", "Unit", "FY 2024-25", "FY 2023-24", "Remarks"],
    ["Total Scope 1 emissions", "tCO2e", "8,56,434", "7,90,112", "Increase due to 2 new plants"],
    ["Total Scope 2 emissions", "tCO2e", "1,23,456", "1,20,001", "Lower by 3 per cent"],
], [40, 200, 300, 370, 440])], [E("ghg_scope1", 2025, 856434), E("ghg_scope1", 2024, 790112), E("ghg_scope2", 2025, 123456), E("ghg_scope2", 2024, 120001)])

# 9d. A table in one column and running text in the other: the text's units are not the table's.
SIDE = ["Across our sites we track resources closely.", "We report water in kilolitres and energy in MWh", "for every plant, and review both each quarter", "with the site heads and the central team."]
for name, tx, px in (("table-left-of-prose", 40, 380), ("table-right-of-prose", 300, 40)):
    case(name, [COVER, [(tx, 60, "Energy consumption (GJ)")] + grid(80, [
        ["Parameter", "FY 2024-25", "FY 2023-24"],
        ["Electricity (A)", "4,00,000", "3,90,000"], ["Fuel (B)", "8,00,000", "7,00,000"], ["Other sources (C)", "34,567", "32,333"],
        ["Total energy consumed (A+B+C)", "12,34,567", "11,22,333"],
    ], [tx, tx + 170, tx + 240]) + [(px, 94 + 14 * i, t) for i, t in enumerate(SIDE)]],
        [E("energy_total", 2025, 1234567 * 0.277777778), E("energy_total", 2024, 1122333 * 0.277777778)],
        note="Before E5 the neighbouring sentence's 'MWh' was taken as the table's unit, a 3.6-fold error.")

# 10. A cover that names the report year once and a target year several times.
case("report-year-on-cover", [[(40, 80, "Sustainability Report 2024"), (40, 110, "Our 2025 goals: 2025 water target, 2025 waste target"),
                               (40, 130, "On track for 2025")], grid(100, [
    ["Parameter", "Unit", "Current year", "Previous year"],
    ["Total Scope 1 emissions", "tCO2e", "8,56,434", "7,90,112"],
], X4)], [E("ghg_scope1", 2024, 856434), E("ghg_scope1", 2023, 790112)],
     note="The title names the report year once; a target year appears more often.")

# 11. European number formats.
case("european-decimal-commas", [[(40, 60, "Nachhaltigkeitsbericht 2024"), (40, 80, "Anteil 12,5 % und 33,1 % sowie 1.234.567,8 und 2.345.678,9 und 7,25 %")] + grid(110, [
    ["", "Unit", "2023", "2024"],
    ["Scope 1 emissions", "t CO2e", "1.204.300,5", "1.098.120,0"],
    ["Total energy consumption", "MWh", "3.400.000", "3.250.000"],
], [40, 250, 380, 470])], [E("ghg_scope1", 2024, 1098120.0), E("ghg_scope1", 2023, 1204300.5), E("energy_total", 2024, 3250000), E("energy_total", 2023, 3400000)])

if __name__ == "__main__":
    for c in CASES:
        (HERE / f"{c['name']}.json").write_text(json.dumps(c, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")
    print(f"wrote {len(CASES)} cases to {HERE}")
