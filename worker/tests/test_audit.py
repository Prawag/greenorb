"""Cross-checks of stored figures (audit.py). Every case below is a figure that was public on 22 Dec 2026."""
from greenorb_worker.audit import company_checks, company_holds, label_hold, number_style, scale_hold, value_fix
from greenorb_worker.metrics import match_metric
from greenorb_worker.numbers import parse_number
from greenorb_worker.units import match_unit, total_factor

_id = iter(range(1, 10_000))


def fig(metric, year, value, **kw):
    return {"id": next(_id), "metric": metric, "fiscal_year": year, "value": value, "verified": False, "rank": (1, 0, 700),
            "method": "table", "confidence": 0.8, "report_id": 1, "period_label": str(year), **kw}


def rules(rows, sector=None, name=None):
    return {rule for rule, _ in company_checks([dict(r) for r in rows], sector, name).values()}


def held(rows, **kw):
    return set(company_holds(rows, **kw))


# ── reader: units, numbers, labels ──────────────────────────────────────────────────────────────

def test_scale_words_in_a_unit_are_part_of_the_unit():
    assert total_factor("Thousand MT CO2e", "ghg") == 1000                      # AES
    assert total_factor("thousands of tonnes of tCO₂e", "ghg") == 1000          # Acciona
    assert total_factor("1,000t-CO2", "ghg") == 1000                            # Advantest
    assert total_factor("Million metric tons of CO2e", "ghg") == 1e6            # Alcoa
    assert round(total_factor("million GJ", "energy")) == 277_778               # Adani
    assert round(total_factor("Thousands of Gigajoules", "energy"), 1) == 277.8  # Alcoa
    assert round(total_factor("M GJ", "energy")) == 277_778                     # Holcim
    assert total_factor("millions of m3", "water") == 1e6                       # Air Liquide
    assert total_factor("migliaia di m3", "water") == 1000                      # A2A
    assert total_factor("kWh in’000s", "energy") == 1.0                         # Agile: thousand kWh is MWh
    assert match_unit("Terra Joules", "energy").label == "TJ"                   # Isgec, was read as joules
    assert match_unit("tons of standard coal", "energy").factor == 8.141        # Geely, was read as MWh
    assert total_factor("MtCO2e", "ghg") is None                                # megatonnes or metric tonnes: the figure decides


def test_a_footnote_mark_printed_against_a_number_is_not_its_decimals():
    assert parse_number("136,0162") == 136_016      # Applied Materials
    assert parse_number("85,0946") == 85_094        # Gap
    assert parse_number("10,48121") == 10_481       # Apollo
    assert parse_number("136,0162", "eu") == 136.0162
    assert parse_number("8,56,434") == 856_434 and parse_number("51,2") == 51.2


def test_labels_that_are_not_the_metric():
    no = ["Direct (Scope 1) and indirect", "Hydrofluorocarbons (HFCs) (Scope 1)", "PFC (Scope1)",
          "Electricity usage (primary source of Scope 2 emissions)", "GHG Emissions - Scope 2 (TCO2e) Category 7 – Employee Commuting",
          "Total energy delivered (PJ)", "Total energy from self-generation", "Total energy production (MWh)",
          "Total Energy from fuels used in clinker production", "Total Energy saving in Kwh 10 Fuel", "energy consumption Total renewable",
          "Total waste directed to disposal", "Total waste water recycled", "Total waste to landfill", "Total Waste Disposal",
          "Net Carbon Footprint Eni (Scope 1+2)", "SCOPE 3 – Purchase of Goods and Services", "Scope 3 company business travel"]
    assert [x for x in no if match_metric(x)] == []
    assert match_metric("Scope 1 + 21 Total - FCX Global") == "ghg_scope12_total"      # footnote 1 after the 2
    assert match_metric("Scope 12 + Scope 2") == "ghg_scope12_total"                   # footnote 2 after the 1
    yes = {"CO2 emissions scope 1 (tonnes)3": "ghg_scope1", "Scope 1 Direct GHG Emissions (Category 1)": "ghg_scope1",
           "Scope 2 Category 2 Purchased electricity": "ghg_scope2", "Total waste generated (recycled and disposed)": "waste_generated",
           "Total energy consumption, including primary energy for electricity generation": "energy_total",
           "Total Scope 1 emissions (Break-up of the GHG into CO2, CH4, N2O, HFCs, PFCs, SF6, NF3, if available)": "ghg_scope1"}
    assert {k: match_metric(k) for k in yes} == yes


def test_the_reader_applies_them_from_now_on():
    from test_grounding import read
    from greenorb_worker.tables import _other_measure
    c = read("ghg_scope1", "8,56,434", unit="Thousand MT CO2e")
    assert c.value == 856_434_000
    e = read("energy_total", "12.34", unit="million GJ")
    assert round(e.value) == 3_427_778 and "multiplied by 1,000,000" in " ".join(e.notes)
    assert read("ghg_scope1", "8,56,434", unit="Metric tonnes of CO2 equivalent").value == 856_434
    assert _other_measure("Electricity (In million kWh) Scope 2 from Energy Used", "ghg")          # Fortune Brands: the electricity row
    assert not _other_measure("Scope 2 emissions from electricity (MWh) tCO2e", "ghg")
    assert not _other_measure("Total Scope 2 emissions", "ghg")


# ── stored figures: corrections ─────────────────────────────────────────────────────────────────

def test_a_model_read_figure_missing_its_printed_scale_is_corrected():
    adani = fig("energy_total", 2019, 149.4028, method="llm", raw_value="537.85", raw_unit="million GJ")
    assert round(value_fix(adani)[0]) == 149_402_778
    air_liquide = fig("water_withdrawal", 2018, 394, method="llm", raw_value="394", raw_unit="millions of m3")
    assert value_fix(air_liquide)[0] == 394_000_000
    aes2 = fig("energy_total", 2022, 70_909.726, method="llm", raw_value="70,909,726", raw_unit="thousand MWh")
    assert value_fix(aes2) is None                                                 # beyond any company: not corrected
    a2a = fig("ghg_scope3", 2018, 1_677.882, method="llm", raw_value="1.677.882", raw_unit="migliaia di tCO2eq")
    assert value_fix({**a2a, "value": 1_677_882})[0] == 1_677_882_000              # "1.677.882" is read one way only
    # already right, another method, a reviewer's figure, a unit that names no scale: left alone
    assert value_fix({**adani, "value": 149_402_778}) is None
    assert value_fix({**adani, "method": "table"}) is None and value_fix({**adani, "verified": True}) is None
    assert value_fix(fig("ghg_scope1", 2019, 45_611, method="llm", raw_value="45,611", raw_unit="tCO2e")) is None
    assert number_style("1.677.882") == "eu" and number_style("51,2") == "eu" and number_style("8,56,434") == "us" and number_style("627") is None


def test_a_number_that_reads_two_ways_is_held_not_corrected():
    # AES: "45,611" Thousand MT. Forty-five thousand (stored without the scale) or 45.611 (stored right)? Not shown either way.
    aes = fig("ghg_scope1", 2019, 45_611, method="llm", raw_value="45,611", raw_unit="Thousand MT")
    assert value_fix(aes) is None and "two ways" in scale_hold(aes)
    assert rules([aes]) == {"scale"}
    siemens = fig("energy_total", 2023, 1_521.1, method="llm", raw_value="5,476", raw_unit="million gigajoule")
    assert value_fix(siemens) is None and rules([siemens]) == {"scale"}             # 5.476 million GJ, in a German report
    assert scale_hold(fig("ghg_scope1", 2019, 45_611, method="llm", raw_value="45,611", raw_unit="tCO2e")) is None
    assert scale_hold(fig("ghg_scope1", 2019, 45_611_000, method="llm", raw_value="45,611", raw_unit="Thousand MT")) is None


# ── stored figures: holds ───────────────────────────────────────────────────────────────────────

def test_a_table_row_is_held_when_its_label_is_not_the_metric():
    fortis = fig("energy_total", 2022, 321_388_889, quote="Total energy delivered (PJ) | 1,157")
    assert "not total energy" in label_hold(fortis).lower()
    fcx = fig("ghg_scope1", 2018, 8_162_363, quote="Scope 1 + 21 Total - FCX Global | 8,162,363")
    assert "reads as" in label_hold(fcx)
    brsr_waste = fig("waste_generated", 2024, 4.825, quote="Total (A+B+C+D+E+F+G+H) | 12.960 4.825")
    by_model = fig("energy_total", 2022, 5e6, method="llm", quote="…Total energy delivered 1,157 PJ in the year…")
    both = fig("ghg_scope2_location", 2023, 30_113, quote="Scope 2 Total | 104,307 30,113")          # the method came from a heading
    assert [label_hold(x) for x in (brsr_waste, by_model, both)] == [None, None, None]
    assert rules([fortis]) == {"label"}


def test_floors_ceilings_and_footnote_numbers():
    assert rules([fig("energy_total", 2024, 0.0024, quote="Total energy consumed (A+B+C+D+E+F) | Joule (J) | 85,04,976.13")]) == {"floor"}   # Gallantt Ispat
    assert rules([fig("energy_total", 2024, 0), fig("waste_generated", 2021, 0)]) == {"floor"}
    assert rules([fig("ghg_scope2_market", 2023, 0), fig("water_consumption", 2022, 0)]) == set()        # these can be nil
    assert rules([fig("ghg_scope2", 2024, 230_700_000)]) == {"ceiling"}                                   # Fortune Brands
    assert rules([fig("energy_total", 2024, 1_737_588_083)]) == {"ceiling"}                               # DCW
    assert rules([fig("ghg_scope1", 2024, 340_000_000), fig("energy_total", 2024, 968_287_311)]) == set()  # NTPC is real
    assert rules([fig("ghg_scope2_market", 2023, 85.0946, raw_value="85,0946")]) == {"number"}            # Gap


def test_the_same_number_under_two_metrics_or_two_years():
    assert rules([fig("ghg_scope1", 2020, 14_906), fig("ghg_scope2", 2020, 14_906)]) == {"same_year"}     # APL Apollo
    assert rules([fig("water_withdrawal", 2024, 82_192), fig("water_consumption", 2024, 82_192)]) == set()
    assert rules([fig("ghg_scope2_location", 2024, 9_120), fig("ghg_scope2_market", 2024, 9_120)]) == set()
    total_is_scope2 = [fig("ghg_scope1", 2023, 4_000), fig("ghg_scope2", 2023, 9_120), fig("ghg_scope12_total", 2023, 9_120)]
    assert held(total_is_scope2) == {total_is_scope2[2]["id"]}
    assert held([fig("ghg_scope1", 2023, 9_120), fig("ghg_scope12_total", 2023, 9_120)]) == set()         # no Scope 2: the total is Scope 1
    # ACC: 666,157 kept for 2021 and for 2022. Equal evidence, so neither year shows it.
    acc = [fig("ghg_scope2", 2020, 602_000), fig("ghg_scope2", 2021, 666_157), fig("ghg_scope2", 2022, 666_157)]
    assert held(acc) == {acc[1]["id"], acc[2]["id"]}
    # 3M: the year the header named keeps it; the years inferred from the report do not.
    mmm = [fig("ghg_scope1", 2020, 2_350_000.5, period_label="FY2020 (inferred)"), fig("ghg_scope1", 2023, 2_350_000.5),
           fig("ghg_scope1", 2022, 2_420_000)]
    assert held(mmm) == {mmm[0]["id"]}
    assert held([fig("ghg_scope1", 2016, 9_000_000), fig("ghg_scope1", 2021, 9_000_000)]) == set()        # Anglo American: 9.0 Mt twice is chance


def test_scope2_against_all_the_energy_used():
    # Ashok Leyland: 1,639.82 read as GJ (it is thousands of GJ). Scope 1 and Scope 2 both say the energy is too small.
    al = [fig("energy_total", 2023, 455.5), fig("ghg_scope1", 2023, 19_158), fig("ghg_scope2", 2023, 58_448), fig("energy_total", 2022, 434.5)]
    assert held(al) == {al[0]["id"], al[3]["id"]}                 # 2022 is at the same wrong level
    # Bunzl: location-based Scope 2 fits the energy, the unspecified reading (6.27 Mt) does not.
    bunzl = [fig("energy_total", 2019, 82_084), fig("ghg_scope2", 2019, 6_270_000), fig("ghg_scope2_location", 2019, 2_660)]
    assert held(bunzl) == {bunzl[1]["id"]}
    # Bajaj Finance: 2.8 t per MWh and nothing to say which is wrong: neither is shown.
    bajaj = [fig("energy_total", 2023, 8_726), fig("ghg_scope2", 2023, 24_629), fig("ghg_scope1", 2023, 11_600)]
    assert held(bajaj) == {bajaj[0]["id"], bajaj[1]["id"]}
    india = [fig("energy_total", 2024, 100_000), fig("ghg_scope2", 2024, 71_600), fig("ghg_scope1", 2024, 20_000)]
    assert held(india) == set()                                   # 0.72 t per MWh is the Indian grid


def test_scope3_series_totals_and_names():
    sagax = [fig("ghg_scope3", y, v) for y, v in [(2018, 43), (2019, 37), (2020, 21), (2021, 16_100), (2022, 45_900), (2023, 49_500), (2024, 114_000)]]
    assert held(sagax) == {r["id"] for r in sagax[:3]}            # business travel alone, then the full inventory
    grows = [fig("ghg_scope3", y, v) for y, v in [(2021, 319_000), (2022, 480_000), (2023, 3_960_000)]]
    assert held(grows) == set()                                   # twelve-fold in a year: categories added
    abf = [fig("ghg_scope2", 2017, 270_000), fig("ghg_scope2", 2018, 263_000), fig("ghg_scope2", 2019, 261), fig("ghg_scope2", 2020, 250_000)]
    assert rules(abf) == {"scale_step"} and held(abf) == {abf[2]["id"]}          # exactly 1,000 times down
    falls = [fig("ghg_scope2_market", 2020, 9_493), fig("ghg_scope2_market", 2021, 4_000), fig("ghg_scope2_market", 2022, 62)]
    assert held(falls) == set()                                   # certificates bought: a real fall
    eni = [fig("ghg_scope1", 2018, 43_350_000), fig("ghg_scope12_total", 2018, 37_200_000)]
    assert held(eni) == {eni[1]["id"]}                            # a total below its own Scope 1
    both_methods = [fig("ghg_scope1", 2023, 1000), fig("ghg_scope2_location", 2023, 500), fig("ghg_scope2_market", 2023, 100),
                    fig("ghg_scope12_total", 2023, 1300)]
    assert held(both_methods) == {both_methods[3]["id"]}          # neither 1,500 nor 1,100
    assert held(both_methods[:3] + [fig("ghg_scope12_total", 2023, 1100)]) == set()
    assert rules([fig("ghg_scope1", 2024, 5_000)], name="2024-santanderus") == {"company"}
    assert rules([fig("ghg_scope1", 2024, 5_000)], name="3M Company") == set() and rules([fig("ghg_scope1", 2024, 5_000)], name="360 ONE WAM Ltd.") == set()


def test_a_reviewers_figure_is_never_held():
    rows = [fig("energy_total", 2024, 0.0024, verified=True), fig("ghg_scope2", 2024, 230_700_000, verified=True)]
    assert held(rows) == set()
