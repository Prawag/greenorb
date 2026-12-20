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
