"""Filed BRSR data (XBRL): the figures a company filed, read without any PDF."""
from pathlib import Path

import pytest

from greenorb_worker.xbrl import parse

CYIENT = Path(__file__).parent / "xbrl" / "cyient-dlm-brsr-fy2026.xml"


def figures(filing):
    return {(c.metric, c.fiscal_year): c for c in filing.candidates}


def test_a_real_filing_is_read_exactly():
    f = parse(CYIENT.read_bytes())
    assert (f.company, f.cin, f.isin, f.fiscal_year, f.boundary) == (
        "Cyient DLM Limited", "L31909TG1993PLC141346", "INE055S01018", 2026, "standalone")
    got = {k: round(c.value, 3) for k, c in figures(f).items()}
    assert got == {
        ("ghg_scope1", 2026): 114, ("ghg_scope1", 2025): 118,
        ("ghg_scope2", 2026): 3747, ("ghg_scope2", 2025): 2972,
        ("energy_total", 2026): 6101.389, ("energy_total", 2025): 6216.111,        # 21,965 and 22,378 GJ
        ("energy_renewable_pct", 2026): 37.414, ("energy_renewable_pct", 2025): 29.636,
        ("water_withdrawal", 2026): 35889, ("water_withdrawal", 2025): 32514,
        ("water_consumption", 2026): 34392, ("water_consumption", 2025): 31228,
        ("waste_generated", 2026): 133.436, ("waste_generated", 2025): 148.694,
        ("revenue", 2026): 942.652, ("revenue", 2025): 1344.959,                   # INR crore
        ("employees_total", 2026): 914,                                           # employees, not workers or permanent only
    }
    scope1 = figures(f)[("ghg_scope1", 2026)]
    assert scope1.method == "xbrl" and scope1.unit == "tCO2e" and scope1.raw_unit == "MtCO2e"
    assert "metric tonnes" in " ".join(scope1.notes) and "TotalScope1Emissions = 114" in scope1.quote


def test_an_empty_scope_3_is_not_zero_emissions():
    f = parse(CYIENT.read_bytes())
    assert ("ghg_scope3", 2026) not in figures(f)
    assert any("TotalScope3Emissions" in s for s in f.skipped)


def test_breakdowns_and_intensities_are_not_totals():
    f = parse(CYIENT.read_bytes())
    assert all(c.metric not in ("intensity_ghg_revenue",) for c in f.candidates)
    assert all(c.value != 913 for c in f.candidates if c.metric == "employees_total")


def test_a_file_with_entities_is_refused():
    bomb = b'<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a "aaaa">]><x>&a;</x>'
    with pytest.raises(Exception):
        parse(bomb)


def test_an_unknown_unit_is_skipped_not_guessed():
    data = CYIENT.read_bytes().replace(b'unitRef="Kiloliters" decimals="INF">35889', b'unitRef="Barrels" decimals="INF">35889')
    f = parse(data)
    assert ("water_withdrawal", 2026) not in figures(f) and ("water_withdrawal", 2025) in figures(f)
