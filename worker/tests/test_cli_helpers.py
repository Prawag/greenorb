from pathlib import Path

from greenorb_worker.__main__ import company_from_filename, load_seeds, plausible_company
from greenorb_worker.db import name_key


def test_name_key_ignores_brackets_and_legal_form():
    assert name_key("360 ONE WAM LIMITED (“Company” and formerly known as IIFL Wealth Management Limited)") == name_key("360 ONE WAM Ltd.")
    assert name_key("3I Group Plc") == name_key("3I Group")
    assert name_key("3M India Ltd.") != name_key("3M Company")


def test_filename_names_and_junk():
    assert company_from_filename("tata_steel_ltd._sustainability_report_2024") == ("Tata Steel Ltd", 2024)
    assert plausible_company("Tata Steel Ltd.")
    assert plausible_company("3M India Ltd.")
    assert not plausible_company("2025 Q-1,2")
    assert not plausible_company("2024-santanderus-sustainability-report")
    assert not plausible_company("12 34")


def test_load_seeds(tmp_path: Path):
    p = tmp_path / "s.csv"
    p.write_text(
        "# comment\ncompany,country,sector,year,url\n"
        "Acme Ltd,India,Chemicals,2025,https://example.com/a.pdf\n"
        "No Url Co,India,,2024,\n"
        "Bad Scheme,India,,2024,ftp://x/y.pdf\n"
        "Beta plc,,,,https://example.org/b.pdf\n",
        encoding="utf-8",
    )
    rows = load_seeds([p])
    assert [r["company"] for r in rows] == ["Acme Ltd", "Beta plc"]
    assert rows[0]["year"] == 2025 and rows[0]["country"] == "India"
    assert rows[1]["year"] is None and rows[1]["country"] is None


def test_bundled_seed_list_is_valid():
    seeds = load_seeds(sorted((Path(__file__).resolve().parent.parent / "seeds").glob("*.csv")))
    assert len(seeds) >= 30
    assert len({s["url"] for s in seeds}) == len(seeds)


def test_company_mention_checks():
    from greenorb_worker.screen import mentions_company, name_tokens

    assert "akelius" in name_tokens("Akelius Residential Property")
    assert mentions_company("Akelius Residential Property AB annual report", "Akelius Residential Property")
    assert mentions_company("GSK Responsible Business Performance Report 2024", "Glaxosmithkline")
    assert mentions_company("Bharat Heavy Electricals Limited (BHEL)", "Bharat Heavy Electricals Ltd")
    assert mentions_company("3M India Limited", "3m India Ltd")
    # Another company's report saved under this name
    assert not mentions_company("ALLETE Sustainability Report 2021", "Altice Usa")
    assert not mentions_company("PT Cakra Buana Resources Energi Tbk annual report", "Cbre Group")


def test_short_real_company_names_are_kept():
    assert company_from_filename("3m_sustainability_report_2021") == ("3M", 2021)
    assert company_from_filename("a2a_s.p.a._sustainability_report_2022") == ("A2A S.P.A", 2022)
    assert company_from_filename("d.r._horton_sustainability_report_2023")[0] == "D.R. Horton"
    assert plausible_company("3M") and plausible_company("A2A S.P.A") and plausible_company("77 Bank Group")
    assert not plausible_company("2024-santanderus") and not plausible_company("X")


def test_landing_page_links_prefer_the_report_year():
    from greenorb_worker.fetch import link_score
    this = link_score("/files/BRSR_FY_2024-25.pdf", "Business Responsibility and Sustainability Report", 2025)
    last = link_score("/files/BRSR_FY_2023-24.pdf", "Business Responsibility and Sustainability Report", 2025)
    old = link_score("/files/brsr-2019-20.pdf", "Business Responsibility and Sustainability Report", 2025)
    assert this > last > old
    assert link_score("/sustainability-report-fy25.pdf", "Sustainability report", 2025) > link_score("/sustainability-report-fy22.pdf", "Sustainability report", 2025)
    assert link_score("/ar/annual-report-2025.pdf", "Annual report", 2025) > link_score("/ar/annual-report-2021.pdf", "Annual report", 2025)
    assert link_score("/files/BRSR_FY_2023-24.pdf", "BRSR") == link_score("/files/BRSR_FY_2024-25.pdf", "BRSR")   # no hint: no preference
    assert link_score("/terms.pdf", "Terms of use", 2025) == 0
