from greenorb_worker.denominators import extract_denominators, read_turnover
from greenorb_worker.pdf import open_document
from tests.conftest import make_pdf


def test_turnover_spellings_are_normalised_to_crore():
    ctx = "22. (i) Whether CSR is applicable as per section 135 of Companies Act, 2013: Yes\n"
    cases = {
        "(ii) Turnover (in Rs.): 9,74,86,40,00,000\n(iii) Net worth (in Rs.): 5,00,00,00,000": 97486.4,
        "(ii) Turnover (in ₹ crore) 2,35,481.35 (iii) Net worth (in ₹ crore) 98,000": 235481.35,
        "Turnover (in Rs.) 5,432.10 Crore\nNet worth 2,100 Crore": 5432.10,
        "(ii) Turnover (₹ in Lakhs) : 1,25,430.50": 1254.305,
        "Turnover (in INR million): 81,250": 8125.0,
        "Turnover: Rs. 3.2 lakh crore": 320000.0,
    }
    for text, crore in cases.items():
        got = read_turnover(ctx + text)
        assert got and abs(got[0] - crore) < 1e-6, (text, got)
    for bad in ["Turnover (in Rs.): 54,321\nNet worth 1,000",            # no scale, too small for rupees
                "Turnover (USD million): 4,200 Net worth 900",           # not rupees
                "(ii) Turnover (in Rs.): Refer annual report\nNet worth: NA"]:
        assert read_turnover(ctx + bad) is None, bad
    assert read_turnover("Employee turnover rate was 12,00,00,000 in the plant.") is None  # not the CSR disclosure


def test_section_a_revenue_and_headcount_carry_their_page():
    a = [(40, 60, "SECTION A: GENERAL DISCLOSURES"),
         (40, 100, "20. Details as at the end of Financial Year: a. Employees and workers (including differently abled)"),
         (40, 120, "Particulars"), (250, 120, "Total (A)"), (330, 120, "Male No. (B)"), (420, 120, "% (B/A)"),
         (40, 134, "Permanent (D)"), (250, 134, "11,800"), (330, 134, "9,000"), (420, 134, "76.3%"),
         (40, 148, "Total employees (D + E)"), (250, 148, "12,345"), (330, 148, "9,400"), (420, 148, "76.1%"),
         (40, 162, "Total workers (F + G)"), (250, 162, "30,000"), (330, 162, "28,000"), (420, 162, "93.3%"),
         (40, 220, "24. (i) Whether CSR is applicable as per section 135 of Companies Act, 2013: Yes"),
         (40, 234, "(ii) Turnover (in Rs.): 9,74,86,40,00,000"), (40, 248, "(iii) Net worth (in Rs.): 5,00,00,00,000")]
    doc = open_document(make_pdf([[(40, 80, "Business Responsibility and Sustainability Report for the year")], a]))
    got = {c.metric: c for c in extract_denominators(doc, 2025)}
    assert (got["revenue"].value, got["revenue"].unit, got["revenue"].page, got["revenue"].fiscal_year) == (97486.4, "INR crore", 2, 2025)
    assert "Turnover" in got["revenue"].quote
    assert (got["employees_total"].value, got["employees_total"].page, got["employees_total"].raw_value) == (12345.0, 2, "12,345")
    assert extract_denominators(doc, None) == []


def test_dates_in_the_turnover_statement_are_not_the_amount():
    ctx = "22. (i) Whether CSR is applicable as per section 135 of Companies Act, 2013? Yes\n"
    tata = "ii) Turnover (in H Crore) for Tata Steel Limited (as on March 31, 2024) 1,40,932.65 iii) Net worth (in H Crore) for Tata Steel Limited (as on March 31, 2024) 1,38,041.53"
    assert read_turnover(ctx + tata)[:2] == (140932.65, "1,40,932.65")
    for text, crore in {
        "Turnover (in ₹ crore) for FY 2024-25: 5,432.10 Net worth 2,100": 5432.10,
        "Turnover (₹ crore) as at 31st March 2025 12,345.67 Net worth 9,000": 12345.67,
        "Turnover (in Rs. Crore) 31.03.2025: 812.5 Net worth 300": 812.5,
        "Turnover (in Rs. crore) 2024 2,345 (FY24) Net worth 900": 2345.0,
    }.items():
        assert read_turnover(ctx + text)[0] == crore, text


def test_turnover_as_on_the_previous_march_is_filed_under_that_year():
    page = [(40, 60, "SECTION A: GENERAL DISCLOSURES"),
            (40, 100, "24. i) Whether CSR is applicable as per section 135 of Companies Act, 2013? Yes"),
            (40, 114, "ii) Turnover (in H Crore) for Tata Steel Limited (as on March 31, 2024) 1,40,932.65"),
            (40, 128, "iii) Net worth (in H Crore) for Tata Steel Limited (as on March 31, 2024) 1,38,041.53")]
    doc = open_document(make_pdf([[(40, 80, "Business Responsibility and Sustainability Report, a cover page")], page]))
    rev = next(c for c in extract_denominators(doc, 2025) if c.metric == "revenue")
    assert (rev.value, rev.fiscal_year) == (140932.65, 2024) and "31 March 2024" in rev.notes[-1]


def test_the_largest_employee_total_wins_over_the_differently_abled_table():
    head = [(40, 120, "Particulars"), (250, 120, "Total (A)"), (330, 120, "Male No. (B)")]
    allstaff = head + [(40, 134, "Total employees (D + E)"), (250, 134, "35,820"), (330, 134, "31,400")]
    abled = [(40, 400, "b. Differently abled Employees and workers")] + [(x, y + 300, t) for x, y, t in head] + [(40, 434, "Total Employees (D+ E)"), (250, 434, "152"), (330, 434, "146")]
    for pages in ([allstaff + abled], [abled, allstaff], [abled + allstaff]):
        doc = open_document(make_pdf([[(40, 80, "Business Responsibility and Sustainability Report, a cover page")]] + pages))
        assert next(c for c in extract_denominators(doc, 2025) if c.metric == "employees_total").value == 35820.0


def test_a_number_that_belongs_to_the_next_item():
    from greenorb_worker.denominators import read_turnover
    page = "CSR\nINR 109,713.50 Crore INR 152667.14 Crore INR 26,952.95 Crore\nNet Revenue From Operations Turnover (consolidated) EBITDA*\nINR 43124.14 Crore\n"
    assert read_turnover(page) is None                                                      # Coal India: 43,124 is the EBITDA
    page = "22. (i) Whether CSR is applicable as per section 135 of Companies Act, 2013\nWORKERS (ii) Turnover (in Rs.)\n4. Permanent (F) 1204 1102 91.53 102 8.47 3,190 Crore\n"
    assert read_turnover(page) is None                                                      # Cochin Shipyard: 1,204 are its permanent workers
    assert read_turnover("(i) Whether CSR is applicable: Yes\n(ii) Turnover (in Rs.) 1,305.56 crore\n(iii) Net worth (in Rs.) 2,808.64 crore")[0] == 1305.56
