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


# ── Patterns from live reports (20 Dec 2026 data check). The layouts copy the real pages; the companies
# are named only so the pattern can be traced. ──────────────────────────────────────────────────────

# 12. Holcim, AES, BAT: a row of column years under a metric label was stored as figures (2,022 Mt).
case("year-row-under-label", [[(40, 60, "Climate report 2024")] + grid(100, [
    ["", "", "2022", "2023", "2024"],
    ["ABSOLUTE SCOPE 1 EMISSIONS BY SOURCE", "Mt CO2e", "2022", "2023", "2024"],
    ["Cement kilns", "Mt CO2e", "52.1", "50.3", "48.0"],
    ["Other sources", "Mt CO2e", "8.0", "7.9", "7.0"],
    ["Total Scope 2 emissions", "Mt CO2e", "3.1", "3.0", "2.9"],
], [40, 250, 340, 410, 480])], [E("ghg_scope2", 2024, 2.9e6), E("ghg_scope2", 2023, 3.0e6), E("ghg_scope2", 2022, 3.1e6)],
     absent=["ghg_scope1"], note="Holcim p.89: '2022 2023 2024' on the label row became 2,022,000,000 tCO2e.")

# 13. Acciona, Adient: a sentence ending in a year was read as a figure ("... in | 2024").
case("year-ending-a-sentence", [[(40, 60, "Sustainability Report 2024"),
    (40, 100, "Scope 1 GHG emissions (tonnes CO2e) under this scheme in"), (470, 100, "2024"),
    (40, 120, "7% total water withdrawals (m3) in fiscal year"), (470, 120, "2024")] + grid(160, [
    ["", "Unit", "2023", "2024"],
    ["Scope 1 emissions", "tCO2e", "41,200", "39,850"],
], [40, 250, 380, 470])], [E("ghg_scope1", 2024, 39850), E("ghg_scope1", 2023, 41200)], absent=["water_withdrawal"],
     note="Acciona p.111 and Adient p.47 stored 2,024 as a figure.")

# 14. Coal India: the total row says kilolitres, its parts are listed under 'in Lakh kiloliters' and add up to it.
case("water-total-under-lakh-heading", [COVER, grid(100, [
    ["Parameter", "FY 2024-25", "FY 2023-24"],
    ["Water withdrawal by source (in Lakh kiloliters)", "", ""],
    ["(i) Surface water", "152.87", "92.86"],
    ["(ii) Groundwater", "5,716.99", "5,700.36"],
    ["(iii) Third party water", "22.34", "21.5"],
    ["(iv) Seawater / desalinated water", "0", "0"],
    ["(v) Others", "0", "38.7257"],
    ["Total volume of water withdrawal (in kilolitres) (i + ii + iii + iv + v)", "5,892.20", "5,853.443"],
], [40, 380, 480], step=13)], [E("water_withdrawal", 2025, 589_220_000), E("water_withdrawal", 2024, 585_344_300)],
     note="Coal India p.30 stored 5,892 m3 for about 589 million m3.")

# 15. Coal India and Reliance intensity rows: the BRSR wording says 'per rupee' whatever the company divided by.
case("intensity-rows-real-wording", [COVER, [
    (40, 100, "Parameter"), (280, 100, "Unit"), (420, 100, "FY 2024-25"), (500, 100, "FY 2023-24"),
    (40, 116, "Total energy consumed (A+B+C+D+E+F)"), (280, 116, "GJ"), (420, 116, "1,90,92,097.64"), (500, 116, "1,72,74,205.44"),
    (40, 134, "Energy intensity per rupee of turnover (Total energy"), (420, 134, "133.167618"), (500, 134, "121.37"),
    (40, 144, "consumed / Revenue from operations) (GJ / Rs in Crores)"),
    (40, 162, "Total Scope 1 and Scope 2 emission intensity per"), (280, 162, "Metric tonnes of"), (420, 162, "244.10"), (500, 162, "243.51"),
    (40, 172, "rupee of turnover"), (280, 172, "CO2 equivalent/"),
    (40, 190, "Water intensity per rupee of turnover (Total water"), (420, 190, "0.0000374"), (500, 190, "0.0000355"),
    (40, 200, "consumed / Revenue from operations) (KL/INR)"),
]], [
    E("energy_total", 2025, 19092097.64 * 0.277777778), E("energy_total", 2024, 17274205.44 * 0.277777778),
    E("intensity_energy_revenue", 2025, 133.167618 * 0.277777778), E("intensity_energy_revenue", 2024, 121.37 * 0.277777778),
    E("intensity_water_revenue", 2025, 374.0), E("intensity_water_revenue", 2024, 355.0),
], absent=["intensity_ghg_revenue"],
     note="Coal India stored 2,441,000,000 tCO2e per crore (244.10 per crore read as per rupee); the energy and water rows "
          "were dropped because their labels also name 'Total energy consumed' and 'Total water consumed'.")

# 16. CG Power: 'In MtCO2e' meaning metric tonnes; as megatonnes it would be 2 Gt.
case("mt-meaning-metric-tonnes", [COVER, grid(100, [
    ["Parameter", "Unit", "FY 2024-25", "FY 2023-24"],
    ["Total Scope 1 emissions", "In MtCO2e", "2065", "2469"],
    ["Total Scope 2 emissions", "In MtCO2e", "18,450", "17,900"],
], X4)], [E("ghg_scope1", 2025, 2065), E("ghg_scope1", 2024, 2469), E("ghg_scope2", 2025, 18450), E("ghg_scope2", 2024, 17900)],
     note="CG Power p.148 stored 2,065,000,000 tCO2e.")

# ── layouts that fooled the reader or the checks in December 2026 ─────────────────────────────
# The numbers and names are invented; the layout and the wording are those of the page that was misread. "Taught by" says whose.
PLAIN = [(40, 80, "Sustainability Report 2024"), (40, 100, "Reporting period: 1 January to 31 December 2024")]
X5 = [40, 215, 300, 370, 440, 510]
taught = lambda who: f"Invented figures. Taught by {who}, December 2026."  # noqa: E731

case("base-year-in-front", [PLAIN, grid(100, [
    ["Metric", "Unit", "2019", "2022", "2023", "2024"],
    ["Total Scope 1 emissions", "tCO2e", "91,240", "80,115", "76,020", "71,305"],
    ["Total Scope 3 emissions", "tCO2e", "912,400", "801,150", "760,200", "713,050"],
], X5)], [E("ghg_scope1", 2024, 71305), E("ghg_scope1", 2023, 76020), E("ghg_scope1", 2022, 80115), E("ghg_scope1", 2019, 91240),
          E("ghg_scope3", 2024, 713050), E("ghg_scope3", 2023, 760200), E("ghg_scope3", 2022, 801150), E("ghg_scope3", 2019, 912400)],
     note=taught("reports whose base year was taken for the year next to it"))

case("target-column-behind", [PLAIN, grid(100, [
    ["Metric", "Unit", "2022", "2023", "2024", "Target 2030"],
    ["Total Scope 1 emissions", "tCO2e", "80,115", "76,020", "71,305", "40,000"],
    ["Total energy consumption", "MWh", "610,000", "598,400", "575,210", "450,000"],
], X5)], [E("ghg_scope1", 2024, 71305), E("ghg_scope1", 2023, 76020), E("ghg_scope1", 2022, 80115),
          E("energy_total", 2024, 575210), E("energy_total", 2023, 598400), E("energy_total", 2022, 610000)], note=taught("targets read as this year's figures"))

case("years-with-note-numbers", [PLAIN, grid(100, [
    ["Emissions", "Unit", "2022", "2023", "20242"],
    ["Total Scope 1 emissions", "tCO2e", "80,115", "76,020", "71,305"],
], X5)], [E("ghg_scope1", 2024, 71305), E("ghg_scope1", 2023, 76020), E("ghg_scope1", 2022, 80115)], note=taught("a heading '20242': 2024 with note 2"))

case("two-regions-and-their-total", [PLAIN, grid(100, [
    ["Greenhouse gas emissions (tCO2e)", "2023 TR", "2024 TR", "2024 RO", "2024 Total (TR+RO)"],
    ["Total Scope 1 emissions", "88,051", "92,464", "22,460", "114,924"],
], [40, 215, 300, 370, 440])], [E("ghg_scope1", 2024, 114924), E("ghg_scope1", 2023, 88051)],
     note=taught("a carmaker whose second country joined in the last year: until then the first one is the company"))

case("parent-subsidiaries-group", [PLAIN, [(230, 86, "FY 2024"), *grid(100, [
    ["Emissions (tCO2e)", "Parent", "Subsidiaries", "Group"],
    ["Total Scope 1 emissions", "56,265", "1,551", "57,816"],
], [40, 215, 320, 430])]], [E("ghg_scope1", 2024, 57816)], note=taught("the parent's own column taken for the group's"),
     status="known_gap", gap="One year over three columns that name no year of their own: nothing is read, rather than the parent's figure.")

case("change-between-two-years", [PLAIN, grid(100, [
    ["Metric", "Unit", "2023", "2022", "2021", "2022-2023"],
    ["Total energy consumption", "MWh", "7,510,000", "8,190,000", "8,370,000", "-8.30"],
], X5)], [E("energy_total", 2023, 7510000), E("energy_total", 2022, 8190000), E("energy_total", 2021, 8370000)],
     note=taught("a report named after 2024 whose table ends in 2023"))

case("joint-row-is-neither-scope", [PLAIN, grid(100, [
    ["Metric", "Unit", "2023", "2024"],
    ["Scope 1 (direct) and Scope 2 (indirect) emissions", "tCO2e", "150,300", "141,200"],
    ["Scope 3 emissions, total", "tCO2e", "760,200", "713,050"],
], [40, 300, 400, 480])], [E("ghg_scope12_total", 2024, 141200), E("ghg_scope12_total", 2023, 150300), E("ghg_scope3", 2024, 713050), E("ghg_scope3", 2023, 760200)],
     absent=["ghg_scope1", "ghg_scope2", "ghg_scope2_location", "ghg_scope2_market"], note=taught("joint rows kept as Scope 1"))

case("water-stress-table-below", [PLAIN, grid(100, [
    ["Parameter", "Unit", "2023", "2024"],
    ["Total volume of water withdrawal", "m3", "842,000", "815,300"],
    ["Total volume of water consumption", "m3", "401,500", "388,900"],
    ["Withdrawal in areas of water stress", "", "", ""],
    ["Parameter", "Unit", "2023", "2024"],
    ["Water withdrawal in areas with water stress", "m3", "12,400", "11,900"],
], [40, 300, 400, 480])], [E("water_withdrawal", 2024, 815300), E("water_withdrawal", 2023, 842000), E("water_consumption", 2024, 388900), E("water_consumption", 2023, 401500)],
     note=taught("figures of water-stressed areas kept as the company's"))

case("scale-in-the-title", [PLAIN, [(40, 80, "Greenhouse gas emissions (thousand tonnes CO2e)"), *grid(100, [
    ["", "2022", "2023", "2024"],
    ["Scope 1", "801.2", "760.2", "713.1"],
    ["Scope 3", "9,120.4", "9,011.0", "8,790.6"],
], [40, 250, 350, 450])]], [E("ghg_scope1", 2024, 713100), E("ghg_scope1", 2023, 760200), E("ghg_scope1", 2022, 801200),
                           E("ghg_scope3", 2024, 8790600), E("ghg_scope3", 2023, 9011000), E("ghg_scope3", 2022, 9120400)], note=taught("figures a thousand times too small"))

case("sources-under-a-scope", [PLAIN, grid(100, [
    ["Million tonnes CO2e", "2022", "2023", "2024"],
    ["Scope 1 GHG emissions", "5.4", "5.3", "4.5"],
    ["Scope 1 emissions by source", "", "", ""],
    ["Combustion", "3.6", "3.9", "3.5"],
    ["Flaring", "1.8", "1.4", "1.0"],
], [40, 250, 350, 450])], [E("ghg_scope1", 2024, 4.5e6), E("ghg_scope1", 2023, 5.3e6), E("ghg_scope1", 2022, 5.4e6)], note=taught("one source of a scope kept as the scope"))

case("both-methods-of-scope-2", [PLAIN, grid(100, [
    ["Metric", "Unit", "2023", "2024"],
    ["Total Scope 2 emissions (location-based)", "tCO2e", "120,400", "118,200"],
    ["Total Scope 2 emissions (market-based)", "tCO2e", "60,300", "41,700"],
], [40, 300, 400, 480])], [E("ghg_scope2_location", 2024, 118200), E("ghg_scope2_location", 2023, 120400), E("ghg_scope2_market", 2024, 41700), E("ghg_scope2_market", 2023, 60300)],
     note=taught("two methods taken for two readings of one figure"))

case("intensity-below-the-total", [PLAIN, grid(100, [
    ["Metric", "Unit", "2023", "2024"],
    ["Total Scope 1 emissions", "tCO2e", "76,020", "71,305"],
    ["Scope 1 emissions per million of revenue", "tCO2e/USD m", "18.2", "16.9"],
    ["Total waste generated", "tonnes", "30,400", "28,650"],
    ["Waste per employee", "tonnes", "1.92", "1.81"],
], [40, 300, 400, 480])], [E("ghg_scope1", 2024, 71305), E("ghg_scope1", 2023, 76020), E("waste_generated", 2024, 28650), E("waste_generated", 2023, 30400)],
     note=taught("ratios kept as totals"))

case("a-dash-is-a-years-cell", [PLAIN, grid(100, [
    ["Metric", "Unit", "2022", "2023", "2024"],
    ["Total Scope 1 emissions", "tCO2e", "80,115", "76,020", "71,305"],
    ["Total Scope 3 emissions", "tCO2e", "-", "760,200", "713,050"],
], X5)], [E("ghg_scope1", 2024, 71305), E("ghg_scope1", 2023, 76020), E("ghg_scope1", 2022, 80115), E("ghg_scope3", 2024, 713050), E("ghg_scope3", 2023, 760200)],
     note=taught("a figure that slipped one column to the left"))

case("change-in-percent-at-the-end", [PLAIN, grid(100, [
    ["Metric", "Unit", "2024", "2023", "Change"],
    ["Total Scope 1 emissions", "tCO2e", "71,305", "76,020", "-6.2%"],
    ["Total water withdrawal", "m3", "815,300", "842,000", "-3.2%"],
], X5)], [E("ghg_scope1", 2024, 71305), E("ghg_scope1", 2023, 76020), E("water_withdrawal", 2024, 815300), E("water_withdrawal", 2023, 842000)],
     note=taught("changes counted as a year"))

case("renewable-share-of-electricity", [PLAIN, grid(100, [
    ["Metric", "Unit", "2023", "2024"],
    ["Total energy consumption", "GWh", "598.4", "575.2"],
    ["Share of renewable electricity in total electricity", "%", "61", "74"],
], [40, 300, 400, 480])], [E("energy_total", 2024, 575200), E("energy_total", 2023, 598400), E("electricity_renewable_pct", 2024, 74), E("electricity_renewable_pct", 2023, 61)],
     absent=["energy_renewable_pct"], note=taught("a share of electricity shown as a share of all energy"))

case("one-country-beside-the-group", [PLAIN, grid(100, [
    ["Scope 1 emissions (tCO2e)", "2023", "2024"],
    ["Germany", "41,020", "39,305"],
    ["Poland", "35,000", "32,000"],
    ["Total Scope 1 emissions", "76,020", "71,305"],
], [40, 300, 400])], [E("ghg_scope1", 2024, 71305), E("ghg_scope1", 2023, 76020)], note=taught("one country's row kept as the company's"))

case("a-saving-is-no-total", [PLAIN, grid(100, [
    ["Metric", "Unit", "2023", "2024"],
    ["Total Scope 1 emissions", "tCO2e", "76,020", "71,305"],
    ["Scope 1 emissions avoided by projects", "tCO2e", "3,100", "4,250"],
    ["Reduction in Scope 1 emissions", "tCO2e", "4,095", "4,715"],
], [40, 300, 400, 480])], [E("ghg_scope1", 2024, 71305), E("ghg_scope1", 2023, 76020)], note=taught("reductions and avoided emissions kept as emissions"))

case("next-table-has-its-own-years", [PLAIN, [*grid(100, [
    ["Metric", "Unit", "2023", "2024"],
    ["Total Scope 1 emissions", "tCO2e", "76,020", "71,305"],
], [40, 300, 400, 480]), *grid(160, [
    ["Metric", "Unit", "2020", "2021"],
    ["Total waste generated", "tonnes", "33,900", "32,150"],
], [40, 300, 400, 480])]], [E("ghg_scope1", 2024, 71305), E("ghg_scope1", 2023, 76020), E("waste_generated", 2021, 32150), E("waste_generated", 2020, 33900)],
     note=taught("a heading carried down into the table below it"))

if __name__ == "__main__":
    for c in CASES:
        (HERE / f"{c['name']}.json").write_text(json.dumps(c, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")
    print(f"wrote {len(CASES)} cases to {HERE}")
