"""Cross-checks of stored figures (audit.py). Every case below is a figure that was public on 22 Dec 2026."""
from greenorb_worker.audit import company_checks, company_holds, doubtful_for_office, label_hold, number_style, scale_hold, value_fix
from greenorb_worker.metrics import match_metric, reads_as_sentence
from greenorb_worker.numbers import parse_number
from greenorb_worker.units import counted_in, match_unit, total_factor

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


# ── second round: found by re-scanning the live site after the first round was applied ─────────────

def row(metric, year, value, raw, unit, quote, **kw):
    return fig(metric, year, value, raw_value=raw, raw_unit=unit, quote=quote, **kw)


def test_figures_counted_in_ten_thousands():
    assert total_factor("10,000 tons of", "ghg") == 1e4 and total_factor("Ten thousand tonnes", "ghg") == 1e4
    assert total_factor("m3 in 0,000s", "water") == 1e4 and total_factor("10,000 m3", "water") == 1e4
    assert round(total_factor("10 thousand standard coal tonnes", "energy")) == 81_410
    assert total_factor("Scope I (10,000tons)", "ghg") == 1e4 and total_factor("100 million tonnes", "ghg") == 1e8
    for not_a_scale in ("100,000 tonnes", "tCO2e per 10,000 yuan", "10,000 employees tCO2e"):
        assert counted_in(not_a_scale) is None and total_factor(not_a_scale, "ghg") == 1.0
    # stored figures, each public on 22 Dec
    shenhua = row("ghg_scope1", 2019, 15_151, "15,151", "tonnes", "Including: Scope I (10,000 tonnes of | 15,151 12,668 16,779")
    assert value_fix(shenhua)[0] == 151_510_000
    hongqiao = row("ghg_scope1", 2018, 6_658_000, "6,658", "thousand tonnes",
                   "Scope 1 Total direct GHG emissions (ten thousand tonnes of CO2 equivalent) | 5,499 6,658", method="table+llm")
    assert value_fix(hongqiao)[0] == 66_580_000
    by_model = fig("ghg_scope2", 2018, 1_765_000, method="llm", raw_value="1,765", raw_unit="ten thousand tonnes of CO2 equivalent")
    assert value_fix(by_model)[0] == 17_650_000
    railway = row("ghg_scope1", 2022, 465.57, "465.57", "tonnes", "Scope 1 Greenhouse Gas Emissions CO2 equivalent | 10,000 tons of | 465.57 323.79 228.19")
    assert value_fix(railway)[0] == 4_655_700
    galaxy = row("water_consumption", 2018, 22_950, "22.95", "thousand m3", "Total water consumption | 10,000 ton | 22.95 17.20 12.54")
    assert value_fix(galaxy)[0] == 229_500                                           # a tonne of water is a cubic metre
    assert value_fix({**shenhua, "value": 151_510_000}) is None                      # once corrected, stable
    # China Coal: read as kWh, printed in standard coal. Not a matter of zeros, so it is held.
    coal = row("energy_total", 2022, 1_151_000, "1,151", "kWh", "Consumption Total energy consumption | 10 thousand standard coal tonnes | 1,151")
    assert value_fix(coal) is None and rules([coal]) == {"scale"}
    # "10,000" as a value is not a scale
    ireland = row("ghg_scope2_location", 2020, 10_000, "10,000", "tonnes", "Scope 2 Purchased electricity (location based)** | tCO2e | 7,772** 10,000")
    assert value_fix(ireland) is None and rules([ireland]) == set()


def test_a_correction_that_makes_a_bank_a_heavy_emitter_is_not_made():
    assert "in doubt" in doubtful_for_office("ghg_scope2", 1_776_000, "Banking")          # Bank of Beijing
    assert doubtful_for_office("ghg_scope2", 449_800, "Banking") is None                  # China Merchants Bank
    assert doubtful_for_office("ghg_scope2", 47_700_000, "Materials") is None             # Chalco


def test_rows_for_a_part_of_the_company():
    parts = ["Scope 1 UK", "Scope 1: Global (excluding UK)", "Scope 1 Fugitive Emissions", "Category Scope 1 Fleet Vehicles", "Scope 1: Stationary combustion – NG",
             "Scope 1 (without fugitives)", "Sale of energy to third parties (Scope 1)e CO2", "Total GHG Emission (Scope 1+2) Refineries",
             "Same-store Scope 1 and 2 carbon emissions", "Scope 1 and 2 financed emissions (ktCO2e)", "Scope 2 (Indirect)7 Asia Pacific",
             "Total Scope 3 GHG Emissions (Upstream)", "Scope 3 downstream4", "Activity related to energy consumption (not scope 1 or scope 2)",
             "Total Energy Consumption kWh Natural Gas", "Proportion of Scope 1 emissions subject to emissions- limiting regulations 4)",
             "based) + Scope 3)", "Total waste gas"]
    assert [x for x in parts if match_metric(x)] == []
    whole = {"Scope 1 (including fugitives)": "ghg_scope1", "Scope 2 Purchased Electricity": "ghg_scope2", "Scope 1 emissions": "ghg_scope1",
             "Scope 1 emissions from stationary combustion, mobile combustion and fugitive sources": "ghg_scope1",
             "Total Scope 3 emissions (upstream and downstream)": "ghg_scope3", "Total water consumption (Billion U.S. Gallons)": "water_consumption",
             "Scope 2 purchased electricity and steam": "ghg_scope2", "Total electricity and total energy consumption": "energy_total"}
    assert {k: match_metric(k) for k in whole} == whole


def test_running_text_index_pages_and_cut_off_labels():
    sentence = "of customer transportation (Scope 3) by approximately metric tons of CO2e in total. CAL will continue"      # China Southern
    assert reads_as_sentence(sentence, "72")
    assert reads_as_sentence("Our main sources of Scope 1 emissions include emissions from refrigerant gases, natural gas", "1.0")   # Coles
    assert not reads_as_sentence("The Group's total energy consumption for the year was", "815,158")                                # the figure follows
    assert not reads_as_sentence("Total Scope 1 emissions (Break-up of the GHG into CO2, CH4, N2O, HFCs, PFCs, SF6, NF3, if available)", "12.5")
    assert not reads_as_sentence("Gross Scope 1 GHG emissions including regulated emission trading schemes", "451")
    assert rules([row("ghg_scope3", 2023, 72, "72", "tonnes", f"{sentence} | 72")]) == {"label"}
    # GRI index: the page it is on
    assert rules([row("ghg_scope1", 2020, 126, "126", None, "305-1 Direct (Scope 1) GHG emissions | 126")]) == {"label"}             # China Steel
    assert rules([row("ghg_scope1", 2023, 7_000_000, "7", "million tonnes", "305-1 Direct (Scope 1) GHG emissions Operations page | 7")]) == {"label"}   # Copart
    assert rules([row("ghg_scope1", 2020, 282, "282", "tonnes", "GRI 305-1: Greenhouse gas emissions, Scope 1, tCO2e | 282 301 340")]) == set()          # DNB
    # "Scope 1 and | 2": the 2 is the rest of the label
    assert rules([row("ghg_scope1", 2021, 2_000, "2", "tonnes", "Our greenhouse gas emissions (‘000s tCO2-e) Group Scope 1 and | 2")]) == {"label"}      # Commonwealth Bank
    assert rules([row("ghg_scope1", 2019, 24_003, "24,003", "tonnes", "Total scope 1 and | 24,003 25,110")]) == {"label"}                               # Coloplast: 1 and 2
    # energy rows kept as emissions
    assert rules([row("ghg_scope2", 2018, 14_347, "14,347", None, "Energy consumption – Scope 2 (thousands of MMBtu) | 14,347 13,100")]) == {"label"}    # Cummins India
    assert rules([row("ghg_scope2", 2023, 16_859, "16,859", "tonnes", "Scope 2 Electricity consumption – location-based | 16,859 15,100")]) == set()     # Credicorp


def test_a_table_row_with_words_from_the_next_column_is_still_a_row():
    cintas = row("ghg_scope1", 2019, 428_551, "428,551", "tonnes", "have both financial and physical impacts, Scope 1 (gross direct) | MTCO2e | 428,551 403,030 377,772")
    balfour = row("ghg_scope2_location", 2020, 42_701, "42,701", "tonnes",
                  "Group’s entire supply chain will require effective Scope 2 (location-based) | 42,701 41,779 35,938")
    godrej = row("ghg_scope1", 2022, 447.97, "447.97", "tonnes",
                 "Total direct GHG emissions (Scope 1) Includes emissions from DG sets and company owned vehicles. | tCO2e | 668.12 447.97")
    castellum = row("ghg_scope2_market", 2017, 6_133, "6,133", "tonnes",
                    "Scope 2 Includes electricity, district heating and cooling Market-based method | 3,991 0.9 5,764 1.4 6,133 1.0")
    airbus = row("energy_total", 2019, 4_638_000, "4,638", "GWh", "Total energy consumption (excl. electricity generated by CHP on site for own use) | GWh | 3,774 3,815 4,638")
    assert [label_hold(x) for x in (cintas, balfour, godrej, castellum, airbus)] == [None] * 5
    fortum = row("ghg_scope1", 2020, 48_800_000, "48.8", "million tonnes", "31.7) million tonnes of CO2-eq. Scope 1 emissions were | 17.0 16.9 17.8 48.8")
    assert reads_as_sentence("in the year 2020 it had 31.7) million tonnes of CO2-eq. Scope 1 emissions were", "48.8", count=4) and fortum


def test_a_label_cut_before_its_2_is_joined_again():
    from greenorb_worker.pdf import open_document
    from greenorb_worker.tables import extract_page
    from tests.conftest import make_pdf
    pdf = make_pdf([[(40, 100, "tCO2e"), (300, 100, "2021"), (380, 100, "2022"), (460, 100, "2023"),
                     (40, 114, "Scope 1 and"), (110, 114, "2"), (300, 114, "1,688"), (380, 114, "1,697"), (460, 114, "1,704")]])
    page = open_document(pdf).page(1)
    got = {(c.metric, c.fiscal_year): c.value for c in extract_page(page, doc_year=2023)}
    assert got == {("ghg_scope12_total", 2021): 1688, ("ghg_scope12_total", 2022): 1697, ("ghg_scope12_total", 2023): 1704}


def test_a_scale_in_the_rows_own_unit_cell():
    amgen = row("ghg_scope12_total", 2021, 191, "191", "tonnes", "Total Carbon Scope 1 and 2 2 | 1,000 MT CO2Eq | 296 275 191 165 165")
    assert value_fix(amgen)[0] == 191_000
    assert value_fix({**amgen, "value": 191_000}) is None
    either = row("ghg_scope12_total", 2022, 1_029, "1,029", "tonnes", "Scope 1 and 2 | Thousand MT CO2Eq | 1,029")
    assert value_fix(either) is None                                                 # 1,029 or 1.029: nothing in the row says
    settled = row("ghg_scope12_total", 2022, 1_029, "1,029", "tonnes", "Scope 1 and 2 | Thousand MT CO2Eq | 1,029 998.5")
    assert value_fix(settled)[0] == 1_029_000
    assert value_fix(row("ghg_scope1", 2022, 33_718, "33,718", "Mt (megatonnes)", "Scope 1 | MtCO2e | 33,718 23,721")) is None


def test_more_ways_to_print_a_scale():
    for text in ("ktons CO2e", "ktonnes", "Thousand tonCO2 eq", "k tonnes", "ths. t"):
        assert total_factor(text, "ghg") == 1000, text
    assert total_factor("Million TonCO2eq", "ghg") == 1e6
    assert total_factor("m3 thousand", "water") == 1000 and total_factor("ths. m3", "water") == 1000
    assert total_factor("tonnes", "ghg") == 1 and total_factor("metric tons", "ghg") == 1 and total_factor("bank tons", "ghg") == 1
    cj = row("ghg_scope2", 2021, 1_422, "1,422", None, "Indirect GHG emissions(Scope2) Thousand tonCO2 eq | 1,372.5 1,301 1,422")
    assert value_fix(cj)[0] == 1_422_000
    cez = row("water_consumption", 2019, 105_309, "105,309", "m3", "Total water consumption | m3 thousand | 105,309 94,475 82,154")
    assert value_fix(cez) is None                            # each number could be 105.309: left alone, and held beside its better rows


def test_a_row_that_prints_its_scale_outranks_rows_that_do_not():
    # Dow: most of its rows were stored as 26.48 t. The two whose unit cell says "millions metric tons" are right.
    dow = [row("ghg_scope1", y, v, str(v), None, f"Scope 1 Emissions | {v} 27.1") for y, v in [(2018, 27.9), (2019, 27.4), (2020, 26.5), (2021, 28.4)]]
    stated = [row("ghg_scope1", y, v * 1e6, str(v), "tonnes", f"Scope 1 GHG Emissions1 | millions metric tons CO2e | {v} 26.77") for y, v in [(2021, 28.39), (2022, 27.29)]]
    assert held(dow + stated) == {r["id"] for r in dow}
    # Canadian Pacific: "11,143" beside "1,000 MWh" is read the way the cell prints its own thousand
    cp = row("energy_total", 2022, 11_143, "11,143", "MWh", "Total Energy Consumption3 | 1,000 MWh | 11,384 11,625 11,073 10,909 11,143")
    assert value_fix(cp)[0] == 11_143_000
    small = [fig("ghg_scope2", 2022, 320, quote="Scope 2 | 320", raw_value="320"), stated[0]]
    assert held(small) == set()                          # another metric's scale says nothing about this one


def test_a_parents_report_filed_under_its_indian_subsidiary():
    rows = [fig("energy_total", 2019, 4_115_596, raw_unit="MMBtu", report_id=7), fig("ghg_scope1", 2019, 369_000, report_id=7),
            fig("ghg_scope1", 2024, 9_800, report_id=8, quote="Total Scope 1 emissions (Break-up of the GHG into CO2, CH4) | 9,800"),
            fig("ghg_scope1", 2022, 311_000, report_id=9, quote="Scope 1 | thousand metric tons | 311")]
    found = company_checks([dict(r) for r in rows], country="India")
    assert {i for i, (rule, _) in found.items() if rule == "company"} == {rows[0]["id"], rows[1]["id"], rows[3]["id"]}
    assert "company" not in {rule for rule, _ in company_checks([dict(r) for r in rows], country="United States").values()}
    assert match_metric("Scope 1 and Scope 2 Carbon Emissions Water Intake Waste Generation (1,000 MT) (1,000 CM) (MT)") is None


def test_a_fall_that_is_undone_the_next_year():
    cgn = [fig("ghg_scope2", 2022, 300_000), fig("ghg_scope2", 2023, 21), fig("ghg_scope2", 2024, 200_000)]
    assert held(cgn) == {cgn[1]["id"]}
    lasting = [fig("ghg_scope2_market", 2021, 90_000), fig("ghg_scope2_market", 2022, 80_000), fig("ghg_scope2_market", 2023, 20), fig("ghg_scope2_market", 2024, 0.0)]
    assert held(lasting) == set()


def test_numbers_that_cannot_be_the_figure():
    other = row("ghg_scope3", 2024, 1_204_000, "1,204,000", "tonnes", "Total Scope 3 emissions | 1,204,000")
    coles = row("ghg_scope2_location", 2024, 2_008, "2008", "tonnes", "► Scope 2 greenhouse gas emissions location-based (t CO2-e) | 2008")
    assert held([coles, other]) == {coles["id"]}
    assert held([coles]) == set()                              # nothing says how this report prints thousands
    haier = row("ghg_scope2_market", 2021, 19.589, "19.589", "tonnes", "Scope 2 Market Based (purchase of electricity) | 38,834 34,332 19.589")
    assert rules([haier]) == {"number"}
    engie = row("ghg_scope1", 2022, 29_832.102, "29 832,102", "tonnes", "Scope 1 | 80,489,233 29 832,102")
    assert rules([engie]) == {"number"}
    amgen = [fig("ghg_scope2_market", 2021, 191_000), fig("ghg_scope12_total", 2021, 191)]
    assert held(amgen) == {amgen[1]["id"]}
    assert rules([fig("water_consumption", 2022, 1.227)]) == {"floor"}               # Bristol Myers Squibb


def test_a_confirmed_climate_claim_is_not_filed_from_stored_pages():
    from greenorb_worker.reflag import CLAIM_RULES, KEEP, READER, judge
    claim = {"code": "NET_ZERO_NO_INTERIM", "evidence": {}, "company": "X", "page_count": 100}
    assert judge({**claim, "rules_version": CLAIM_RULES[claim["code"]]}, {}) == (KEEP, {})
    assert judge({**claim, "rules_version": 2}, {})[0] == READER


# ── the second, blind reading ──────────────────────────────────────────────────────────────────
def _read_twice(figures, **row):
    from greenorb_worker import second
    r = {"id": 1, "metric": "ghg_scope1", "fiscal_year": 2023, "raw_value": "12,345", "value": 12_345_000.0, **row}
    r["second_read"] = {"v": second.VERSION, "by": "t", "style": "us", "listed": len(figures), "figures": figures}
    return second.verdict(r)["says"], second.settles(r), second.objection(r)


def test_what_a_second_reading_settles_and_what_it_objects_to():
    f = lambda **k: {"measure": "ghg_scope1", "year": 2023, "value": "12,345", "unit": "thousand tonnes CO2e", "covers": "company", **k}  # noqa: E731
    assert _read_twice([f()]) == ("yes", {"label", "year", "unit"}, None)
    assert _read_twice([f(unit=None)]) == ("yes", {"label", "year"}, None)
    assert _read_twice([f(unit="tonnes")])[1] == {"label", "year"}                    # it saw another scale: the unit stays open
    says, settled, why = _read_twice([f(covers="part", part="UK")])
    assert says == "part" and not settled and "UK" in why
    assert _read_twice([f(year=2022)])[0] == "year"
    assert _read_twice([f(year=2022)], fiscal_year=2022)[0] == "yes"                   # moved to that year since: now they agree
    assert _read_twice([f(measure="energy_total")])[0] == "measure"
    assert _read_twice([f(value="99")])[0] == "other"
    assert _read_twice([]) == ("absent", set(), None)                                  # silence proves nothing either way
    assert _read_twice([f(measure="ghg_scope2_market", value="500")], metric="ghg_scope2", raw_value="500", value=500.0)[0] == "yes"
    assert _read_twice([f(measure="ghg_scope2_market", value="500")], metric="ghg_scope2_location", raw_value="500", value=500.0)[0] == "measure"


def test_two_readers_have_to_agree():
    from greenorb_worker import second
    from greenorb_worker.audit import settle
    from greenorb_worker.evidence import look
    page = "Emissions 2023 2022\nHeadquarters team Scope 1 emissions (tonnes CO2e) 1,200 1,100"
    row = lambda i, y, v: {"id": i, "metric": "ghg_scope1", "fiscal_year": y, "value": float(v.replace(",", "")), "raw_value": v, "raw_unit": "tonnes", "method": "table",  # noqa: E731
                           "period_label": str(y), "quote": "Headquarters team Scope 1 emissions (tonnes CO2e) | 1,200 1,100", "report_id": 5, "page": 3, "report_year": 2023, "rank": [1, 0, 900]}
    rows = [row(1, 2023, "1,200"), row(2, 2022, "1,100")]
    see = lambda r: look(r, page)  # noqa: E731
    assert set(settle(rows, look_at=see).holds) == {1, 2}                              # "headquarters team": a word nobody accounts for
    said = lambda y, v, **k: {"v": second.VERSION, "by": "t", "style": "us", "listed": 2, "figures": [{"measure": "ghg_scope1", "year": y, "value": v, "covers": "company", **k}]}  # noqa: E731
    rows[0]["second_read"], rows[1]["second_read"] = said(2023, "1,200"), said(2022, "1,100", covers="part", part="Headquarters")
    holds = settle(rows, look_at=see).holds
    assert set(holds) == {2} and holds[2][0] == "second"


# ── what the second reader and the ESRS tables taught (25 Dec 2026) ────────────────────────────
def _see(page, metric, raw, year, quote, **k):
    from greenorb_worker.evidence import look
    row = {"metric": metric, "fiscal_year": year, "value": float(raw.replace(",", "").strip("*")), "raw_value": raw, "raw_unit": "tonnes", "method": "table", "period_label": str(year), "quote": quote, **k}
    return look(row, page, company=k.get("company"), doc_year=k.get("doc_year"))


def test_the_parent_companys_column_is_not_the_groups():
    page = "CARBON FOOTPRINT (TCO2EQ)\n2022 2021*\nParent S.A. Group Parent S.A. Group\nScope 1 5,626.12 9,576.29 5,762.63 9,257.38\nTotal Scope 3 12,205.96 15,258.72 17,774.91 17,774.91"
    k = _see(page, "ghg_scope1", "5,762.63", 2021, "Scope 1 | 5,626.12 9,576.29 5,762.63 9,257.38")
    assert k.label == "part" and "smaller of two columns" in k.why["label"]
    assert _see(page, "ghg_scope3", "17,774.91", 2021, "Total Scope 3 | 12,205.96 15,258.72 17,774.91 17,774.91").whole      # both columns say the same


def test_a_sentence_about_the_prior_year_is_no_heading():
    page = "Comparing the Selected Information to the prior year amounts,\nof April 1, 2020 through March 31, 2021\nand China in FY2020 Scope 1 602,203 CO2 from energy use"
    assert _see(page, "ghg_scope1", "602,203", 2019, "Scope 1 | 602,203", period_label="Previous year").year == "claimed"
    page = "Parameter (Current Financial Year) (Previous Financial Year)\nTotal Scope 1 emissions 1,635 1,700"
    assert _see(page, "ghg_scope1", "1,700", 2023, "Total Scope 1 emissions | 1,635 1,700", period_label="Previous year").year == "relative"


def test_a_source_that_a_table_adds_up_and_a_scope_that_it_does_not():
    page = "Scope 2 Emission (tCO2e) FY22 FY23 FY24\nGrid electricity 55,381 58,448 48,524\nElectricity from the exchange 39,499 41,831\nTotal 97,947 90,355"
    assert _see(page, "ghg_scope2", "58,448", 2023, "Scope 2 Emission (tCO2e) Grid electricity | 55,381 58,448 48,524").label == "part"
    page = "Emissions (tCO2e) 2022 2023\nGreenhouse gas emissions (Scope 1) 100 120\nGreenhouse gas emissions (Scope 2) 200 210\nTotal greenhouse gas emissions 300 330"
    assert _see(page, "ghg_scope1", "120", 2023, "Greenhouse gas emissions (Scope 1) | 100 120").label == "total"


def test_carbon_dioxide_alone_and_a_subsidiarys_table():
    page = "METRIC UNIT 2019 2020\nTotal Scope 1 greenhouse gas (GHG) emissions (CO2e) 6,789,317 6,151,019\nScope 1 carbon dioxide (CO2) Metric tons CO2 6,740,560 6,082,968"
    assert "carbon dioxide only" in _see(page, "ghg_scope1", "6,740,560", 2019, "Scope 1 carbon dioxide (CO2) | Metric tons CO2 | 6,740,560 6,082,968").why["label"]
    page = "TOTAL GHG EMISSIONS BY ORIGIN - BIOTEST*\nt CO2 e 2024 2023\nGross Scope 1 GHG emissions 16,935 15,210"
    assert not _see(page, "ghg_scope1", "15,210", 2023, "Gross Scope 1 GHG emissions | 16,935 15,210", company="Grifols").whole
    assert _see(page, "ghg_scope1", "15,210", 2023, "Gross Scope 1 GHG emissions | 16,935 15,210", company="Biotest AG").whole


def test_a_row_for_every_company_of_the_group():
    page = ("Category Unit 2021 2022 2023 2024\nHolding Indirect emissions (Scope 2) 436 156 343 352\nBusan Bank Indirect emissions (Scope 2) 14,717 18,720 17,751 17,671\n"
            "Kyongnam Bank Indirect emissions (Scope 2) 8,367 5,748 5,568 5,571\nIndirect emissions (Scope 2) 22 26 38 35")
    assert not _see(page, "ghg_scope2", "38", 2023, "Indirect emissions (Scope 2) | 22 26 38 35").whole


def test_an_objection_needs_two_readers(monkeypatch):
    from greenorb_worker import second
    rows = [{"id": 1, "metric": "ghg_scope1", "fiscal_year": 2023, "raw_value": "12,345", "value": 12345.0}, {"id": 2, "metric": "ghg_scope3", "fiscal_year": 2023, "raw_value": "999", "value": 999.0}]
    f = lambda **k: {"measure": "ghg_scope1", "year": 2023, "value": "12,345", "covers": "company", **k}  # noqa: E731
    asked = []

    class Reader:
        def __init__(self, name, figures):
            self.name, self.figures, self.providers = name, figures, []

        def chat_json(self, system, user, max_tokens=0):
            asked.append(self.name)
            if self.figures is None:
                raise second.LLMUnavailable("spent")
            return {"figures": self.figures}, self.name
    third = f(measure="ghg_scope3", value="999")
    says = lambda got: [second.verdict({**r, "second_read": got[r["id"]]})["says"] for r in rows]  # noqa: E731
    got = second.read_until_agreed([Reader("light", [f(), third]), Reader("strong", [])], "X", "page", rows)
    assert says(got) == ["yes", "yes"] and asked == ["light"]                        # no objection: nobody else is asked
    got = second.read_until_agreed([Reader("light", [f(year=2022), third]), Reader("strong", [f(), third])], "X", "page", rows)
    assert says(got) == ["yes", "yes"] and got[1]["against"].startswith("light")
    got = second.read_until_agreed([Reader("light", [f(covers="part", part="UK"), third]), Reader("strong", [f(covers="part", part="UK"), third])], "X", "page", rows)
    assert says(got) == ["part", "yes"] and got[1]["seconded"].startswith("strong")
    got = second.read_until_agreed([Reader("light", None), Reader("strong", [f(), third])], "X", "page", rows)
    assert says(got) == ["yes", "yes"]


def test_one_source_a_targets_part_and_a_table_of_countries():
    page = "INDICATOR 2022 2021 2020\nScope 1 GHG emissions [tonnes CO2e] 6,568 4,911 9,598\nScope 1 GHG emissions from combustion of natural gas and diesel [tonnes CO2e] 4,815 3,469 7,534"
    k = _see(page, "ghg_scope1", "7,534", 2020, "Scope 1 GHG emissions from combustion of natural gas and diesel | [tonnes CO2e] | 4,815 3,469 7,534")
    assert k.label == "part"
    assert _see(page, "ghg_scope1", "9,598", 2020, "Scope 1 GHG emissions | [tonnes CO2e] | 6,568 4,911 9,598").label == "total"
    page = "GHG Emissions (tonnes CO2e) 2020 2021\nGross Scope 3 Emissions, Total 2,601 2,561\nGross Scope 3 Emissions, SBTi Boundary 2,400 2,370"
    assert _see(page, "ghg_scope3", "2,370", 2021, "Gross Scope 3 Emissions, SBTi Boundary | 2,400 2,370").label == "part"
    page = "CO2 Emissions by Country Unit: tons-CO2\nCountry Scope 2018 2019 2020 2021 2022\nTotal of Scope 1+2 4840 4590 4330 3870 3270\nScope 1 1810 1910 1840 4900 5100\nTotal group Scope 1 9810 9910 9840 9900 9100"
    assert not _see(page, "ghg_scope12_total", "4330", 2020, "Total of Scope 1+2 | 4840 4590 4330 3870 3270").proven
    assert not _see(page, "ghg_scope1", "5100", 2022, "Scope 1 | 1810 1910 1840 4900 5100").proven
    assert _see(page, "ghg_scope1", "9100", 2022, "Total group Scope 1 | 9810 9910 9840 9900 9100").whole


def test_the_other_years_of_a_row_that_lost_the_comparison():
    """Bradesco prints the energy of its cars and planes under "Total energy consumed", next to the bank's own table."""
    from greenorb_worker.audit import beside_a_loser, rival_holds
    fleet, bank, twin = "TOTAL ENERGY CONSUMED | 26,096 25,117 28,983", "Total energy consumption | 1,871,000 1,363,317", "Energy | 8,050.8"
    e = lambda year, value, quote, report, page, **kw: fig("energy_total", year, value, quote=quote, report_id=report, page=page, report_year=2024, **kw)  # noqa: E731
    rows = [e(2022, 7249.0, fleet, 1, 50), e(2023, 6977.0, fleet, 1, 50), e(2024, 8050.8, fleet, 1, 50), e(2022, 378_699.0, bank, 2, 44)]
    apart = {}
    lost = rival_holds(rows, apart=apart)
    assert set(lost) == {rows[0]["id"], rows[3]["id"]} and set(apart) == {rows[0]["id"]}          # nothing says which: the smaller one is the odd one
    found = {i: ("rivals", why) for i, why in lost.items()}
    assert set(beside_a_loser(rows, found, apart)) == {rows[1]["id"], rows[2]["id"]}
    rows.append(e(2024, 8051.0, twin, 3, 12))                                                    # another table gives the same number
    assert set(beside_a_loser(rows, found, apart)) == {rows[1]["id"]}
    close = [e(2022, 7249.0, fleet, 1, 50), e(2023, 6977.0, fleet, 1, 50), e(2022, 11_000.0, bank, 2, 44)]
    apart = {}
    found = {i: ("rivals", why) for i, why in rival_holds(close, apart=apart).items()}
    assert found and not apart and not beside_a_loser(close, found, apart)                         # half as much again is a restatement


def test_a_part_that_two_reports_repeat_beside_the_whole():
    """Apple's office emissions stood in two reports and its product emissions in one: the part won the comparison."""
    from greenorb_worker.audit import rival_holds
    s3 = lambda value, report, page, metric="ghg_scope3": fig(metric, 2022, value, report_id=report, page=page, quote="q | 1", report_year=2022 + report)  # noqa: E731
    rows = [s3(265_800, 1, 77), s3(265_800, 2, 77), s3(20_280_000, 2, 77)]
    assert set(rival_holds(rows)) == {r["id"] for r in rows}                      # neither is shown
    rows = [s3(265_800, 1, 77), s3(265_800, 2, 77), s3(20_280_000, 3, 12)]        # the latest report counts more categories
    assert set(rival_holds(rows)) == {rows[0]["id"], rows[1]["id"]}
    rows = [s3(265_800, 1, 77), s3(265_800, 3, 77), s3(20_280_000, 2, 12)]        # the latest report has the small one: the count decides
    assert set(rival_holds(rows)) == {rows[2]["id"]}
    rows = [s3(300, 1, 77, "ghg_scope2"), s3(300, 2, 77, "ghg_scope2"), s3(9000, 2, 77, "ghg_scope2")]      # market- and location-based
    assert set(rival_holds(rows)) == {rows[2]["id"]}


def test_a_total_whose_parts_were_restated():
    """Bajaj Finance, 2023: 51,636 t in one report, 36,278 t in the next."""
    from greenorb_worker.audit import restated_since
    r = lambda metric, value, report, year=2023: fig(metric, 2023, value, report_id=report, page=30, quote="q", report_year=year)  # noqa: E731
    rows = [r("ghg_scope1", 14_843.11, 1), r("ghg_scope2", 36_793.03, 1), r("ghg_scope12_total", 51_636.15, 1), r("ghg_scope1", 11_648.51, 2, 2024), r("ghg_scope2", 24_629.48, 2, 2024)]
    found = {rows[0]["id"]: ("rivals", ""), rows[1]["id"]: ("rivals", "")}
    assert set(restated_since(rows, found)) == {rows[2]["id"]}
    rows[3]["value"], rows[4]["value"] = 14_843.11, 36_793.03                                     # the same again: nothing changed
    assert not restated_since(rows, found)
    rows = [r("ghg_scope1", 100.0, 1), r("ghg_scope2_market", 900.0, 1), r("ghg_scope12_total", 1_000.0, 1), r("ghg_scope1", 100.0, 2, 2024), r("ghg_scope2_location", 2_900.0, 2, 2024)]
    assert not restated_since(rows, {})                                                          # the other method, not another figure


def test_a_second_report_with_the_same_slip_settles_no_scale():
    """Coal India prints lakhs of kilolitres under "(in kilolitres)" every year: 5,841 for 584 million."""
    from greenorb_worker.audit import confirmations
    from greenorb_worker.evidence import Look
    w = lambda report, page: fig("water_consumption", 2023, 5841.37, report_id=report, page=page, quote="Total volume of water consumption (in kilolitres) | 5841.37", report_year=2022 + report)  # noqa: E731
    rows = [w(1, 27), w(2, 29)]
    looks = {rows[0]["id"]: Look(line=1, label="total", unit="conflict", year="heading"), rows[1]["id"]: Look(line=1, label="total", unit="row", year="heading", firm=True)}
    assert "unit" not in confirmations(rows, looks)[rows[0]["id"]]
    looks[rows[0]["id"]].unit = "none"
    assert "unit" in confirmations(rows, looks)[rows[0]["id"]]


def test_a_year_is_confirmed_by_the_same_number_only():
    """Essity, 2019: "1,534" stands over 2016 and the next report's 1,537 is 2019's. Close is not the same."""
    from greenorb_worker.audit import _as_printed, confirmations
    from greenorb_worker.evidence import Look
    r = lambda value, report, raw, page=65: fig("ghg_scope1", 2019, value, report_id=report, page=page, quote=f"Scope 1 | {raw}", raw_value=raw, report_year=2018 + report)  # noqa: E731
    rows = [r(1_534_000, 1, "1,534"), r(1_537_000, 2, "1,537")]
    looks = {rows[0]["id"]: Look(line=1, label="total", unit="row", year="heading"), rows[1]["id"]: Look(line=1, label="total", unit="row", year="heading", firm=True)}
    assert "year" not in confirmations(rows, looks)[rows[0]["id"]]
    rows[0]["value"], rows[0]["raw_value"] = 1_537_000, "1,537"
    assert "year" in confirmations(rows, looks)[rows[0]["id"]]
    assert _as_printed({"value": 44_000, "raw_value": "0.044"}, {"value": 43_672, "raw_value": "43,672"})
    assert _as_printed({"value": 1_230_000, "raw_value": "1.23"}, {"value": 1_234_567, "raw_value": "1,234,567"})
    assert not _as_printed({"value": 1_230_000, "raw_value": "1.230"}, {"value": 1_234_567, "raw_value": "1,234,567"})


def test_years_of_one_row_share_a_unit():
    from greenorb_worker.audit import Point, fewer_categories, series_holds
    row, other = (439, 107, "Group Scope 2"), (1, 2, "x")
    p = lambda i, year, value, row=None, proven=True: Point(i, year, value, False, (), row, proven)  # noqa: E731
    aib = [p(1, 2021, 1010, row), p(2, 2020, 1140, row), p(3, 2019, 640, row), p(4, 2016, 53_440, row)]
    assert series_holds(aib, "high") == {}                                                        # what certificates did
    assert list(series_holds([*aib[:3], p(4, 2016, 53_440, row, False)], "high")) == [4]          # not proven: it may be another column's
    assert list(series_holds(aib)) == [4]                                                         # but nobody's fuel falls fifty-fold in a year
    assert series_holds([p(1, 2020, 340, row), p(2, 2021, 1_000, row), p(3, 2022, 316, row), p(4, 2023, 3_951, row)]) == {}      # AerCap
    # ADIB's "Total Water Consumption (Litres)": two of its three years are far below what later reports give, the third just less so.
    adib = [p(1, 2018, 4_096, row), p(2, 2019, 4_802, row), p(3, 2020, 5_646, row), p(4, 2022, 93_114, other), p(5, 2023, 44_410, other), p(6, 2024, 79_809, other)]
    assert set(series_holds(adib)) == {1, 2, 3}
    # Campbell: 8,443 t was the travel, 6.1 million t is the value chain.
    campbell = [p(1, 2016, 8_443, row), p(2, 2017, 9_742, row), p(3, 2018, 7_262, row), p(4, 2020, 6_129_752, other), p(5, 2023, 5_123_800, other)]
    assert set(fewer_categories(campbell, 100.0)) == {1, 2, 3}
    assert not fewer_categories([p(1, 2016, 8_443), p(2, 2020, 6_129_752, None, False)], 100.0)     # that one may have lost its scale
    assert not fewer_categories([p(1, 2016, 6_129_752), p(2, 2020, 8_443)], 100.0)                  # fewer than before: not this


def test_scope2_far_above_the_location_based_one():
    """Adani Power, 2021: "0.044 million tonnes" in three reports, "436.72 (Location-based)" in the fourth."""
    from greenorb_worker.audit import above_the_location_based
    r = lambda metric, value, report: fig(metric, 2021, value, report_id=report, page=30, quote="q", report_year=2020 + report)  # noqa: E731
    rows = [r("ghg_scope2", 44_000, 1), r("ghg_scope2", 44_000, 2), r("ghg_scope2", 43_000, 3), r("ghg_scope2_location", 436.72, 4), r("ghg_scope2_market", 436.72, 4)]
    assert set(above_the_location_based(rows)) == {rows[3]["id"], rows[4]["id"]}
    assert set(above_the_location_based(rows[2:4])) == {rows[2]["id"], rows[3]["id"]}               # one against one: neither
    rows = [r("ghg_scope2", 1_390_000, 1), r("ghg_scope2_location", 513_078, 2)]
    assert not above_the_location_based(rows)                                                      # the market-based one can be larger


def test_energy_that_cannot_have_caused_the_emissions():
    """Asia Cement, 2020: "Total Energy | TJ | 150" of one plant on two pages, and 13,643 TJ in another table."""
    from greenorb_worker.audit import energy_too_small
    r = lambda metric, value, page: fig(metric, 2020, value, report_id=1, page=page, quote="q")  # noqa: E731
    rows = [r("ghg_scope1", 2_480_000, 10), r("energy_total", 35_555.6, 22), r("energy_total", 41_666.7, 23), r("energy_total", 3_789_817, 116)]
    assert set(energy_too_small(rows)) == {rows[1]["id"], rows[2]["id"]}
    assert set(energy_too_small(rows[:2])) == {rows[1]["id"]}
    assert not energy_too_small([r("ghg_scope1", 2_000_000, 10), r("energy_total", 150_000, 22)])        # landfill gas


def test_two_series_on_one_page():
    """Emirates NBD prints its group and, below, its business in the Emirates; the years only one of them has were shown."""
    from greenorb_worker.audit import two_series_on_a_page
    r = lambda quote, year, value: fig("ghg_scope1", year, value, report_id=1, page=23, quote=quote)  # noqa: E731
    group = [r("Scope 1 | 881 1,083 1,055", y, v) for y, v in ((2020, 881), (2021, 1_083), (2022, 1_055))]
    emirates = [r("Scope 1 | 672 769 737", y, v) for y, v in ((2021, 672), (2022, 769), (2023, 737))]
    rows = group + emirates
    found = {x["id"]: ("rivals", "") for x in rows if x["fiscal_year"] in (2021, 2022)}
    assert set(two_series_on_a_page(rows, found)) == {group[0]["id"], emirates[2]["id"]}
    found = {x["id"]: ("rivals", "") for x in emirates[:2]}                                    # the group's row won: only the other is doubted
    assert set(two_series_on_a_page(rows, found)) == {emirates[2]["id"]}
    again = fig("ghg_scope1", 2023, 737, report_id=2, page=9, quote="q")                        # another report says it too
    assert not two_series_on_a_page([*rows, again], found)
    found = {group[1]["id"]: ("rivals", ""), emirates[0]["id"]: ("rivals", "")}                 # one year may be a slip
    assert not two_series_on_a_page(rows, found)
    s2 = lambda quote, year, value: fig("ghg_scope2", year, value, report_id=1, page=23, quote=quote)  # noqa: E731
    rows = [s2("Scope 2 | 27,941 28,915", 2021, 27_941), s2("Scope 2 | 27,941 28,915", 2022, 28_915), s2("Scope 2 | 23,318 22,958", 2021, 23_318), s2("Scope 2 | 23,318 22,958", 2022, 22_958)]
    assert set(two_series_on_a_page(rows, {})) == {x["id"] for x in rows}                       # the group's or the Emirates', by the grid or by the contracts


def test_water_that_cannot_be_the_companys():
    from greenorb_worker.audit import water_out_of_scale
    cams = [fig("water_withdrawal", 2023, 93_802_080)]
    assert water_out_of_scale(cams, "Financial Services") and not water_out_of_scale(cams, "Metals & Mining")
    coal = [fig("water_consumption", 2023, 5_841), fig("ghg_scope1", 2023, 24_000_000)]
    assert set(water_out_of_scale(coal, "Energy")) == {coal[0]["id"]}
    assert not water_out_of_scale([fig("water_consumption", 2022, 278_000), fig("ghg_scope1", 2022, 15_200_000)], "Industrials")      # a shipping line


def test_the_year_in_a_reports_name_is_worth_what_the_companys_other_reports_say():
    from greenorb_worker.audit import confirmations
    from greenorb_worker.evidence import Look
    seen = lambda year, firm=True: Look(line=1, label="total", unit="row", year=year, firm=firm)  # noqa: E731
    r = lambda i, report, noted, year, value: dict(id=i, report_id=report, report_year=noted, page=1, metric="ghg_scope1", fiscal_year=year, value=value, raw_value=str(value), quote=f"Scope 1 | {value}", method="table")  # noqa: E731
    rows = [r(1, 10, 2022, 2022, 500.0), r(2, 11, 2023, 2023, 610.0)]
    looks = {1: seen("heading"), 2: seen("cover", False)}
    assert "year" in confirmations(rows, looks)[2]                              # the 2022 report ends in 2022, so the 2023 one ends in 2023
    rows = [r(1, 10, 2022, 2021, 500.0), r(2, 11, 2023, 2023, 610.0)]
    assert "year" not in confirmations(rows, looks)[2]                          # the report named 2022 ends in 2021
    rows = [r(1, 11, 2024, 2023, 500.0), r(2, 11, 2024, 2024, 610.0)]
    assert "year" not in confirmations(rows, looks)[2]                          # 3M: its own tables end the year before


def test_every_report_on_the_owner_list_stands_there_once():
    import csv
    from collections import Counter
    from greenorb_worker.owner import DATA
    with (DATA / "report_owners.csv").open(encoding="utf-8") as fh:
        rows = list(csv.DictReader(line for line in fh if line.strip() and not line.startswith("#")))
    assert [k for k, n in Counter(r["report"] for r in rows).items() if n > 1] == []
    assert all(r["whose"].strip() and (r["whose"].strip() != "own" or not (r["entry"] or "").strip()) for r in rows)


def test_a_shared_family_name_does_not_say_whose_report_it_is():
    from greenorb_worker.owner import core, whose
    names = ["Cholamandalam Financial Holdings Ltd.", "Cholamandalam Investment and Finance Company Ltd.", "Tata Power Ltd.", "Tata Motors Ltd.", "Sunflag Iron and Steel Company Ltd"]
    directory = [(n, core(n)) for n in names]
    pages = [f"Cholamandalam Investment and Finance Company Limited\nBusiness responsibility {i}\nAnnual Report 2024-25 {i} " + "words " * 300 for i in range(8)]
    own = whose("Cholamandalam Investment and Finance Company Ltd.", pages, directory)
    other = whose("Cholamandalam Financial Holdings Ltd.", [*pages, "The Company is a subsidiary of Cholamandalam Financial Holdings Limited"], directory)
    assert own.verdict == "own" and other.verdict == "other" and other.other.startswith("Cholamandalam Investment")
    cars = [f"Tata Motors Limited\nIntegrated Report {i}\n" + "words " * 300 for i in range(9)] + ["Solar power is bought from Tata Power Limited and from others"]
    assert whose("Tata Power Ltd.", cars, directory).verdict == "other" and whose("Tata Motors Ltd.", cars, directory).verdict == "own"
    assert whose("Sunflag Iron and Steel Company Ltd", ["Sunflag's plant at Bhandara " + "words " * 400] * 5, directory).verdict in ("own", "unseen")


def test_a_number_that_another_page_calls_the_head_offices():
    """China Merchants Bank: "Greenhouse gas emissions of Head Office (Scope 2) 8,437.88" in one report, the same number as
    plain Scope 2 in the next, and "0.84" ten thousand tons in the one after."""
    from greenorb_worker.audit import a_part_elsewhere
    r = lambda i, report, value, raw, metric="ghg_scope2", year=2019, **k: dict(id=i, report_id=report, page=1, metric=metric, fiscal_year=year, value=value, raw_value=raw, **k)  # noqa: E731
    rows = [r(1, 10, 8437.88, "8,437.88"), r(2, 11, 8437.88, "8,437.88"), r(3, 12, 8400.0, "0.84"), r(4, 11, 232_992.0, "232,992", year=2021), r(5, 11, 1621.74, "1,621.74", "ghg_scope1"), r(6, 13, 8437.88, "8,437.88", verified=True)]
    held_ = {1: ("label", "Read on its page: a part: \"of Head Office (Scope 2)\".")}
    out = a_part_elsewhere(rows, held_)
    assert set(out) == {2, 3} and "Head Office" in out[2]
    assert not a_part_elsewhere(rows, {1: ("label", "Read on its page: the figure is another year's.")})       # says nothing about what it counts
    assert not a_part_elsewhere(rows, {1: ("year", "Read on its page: a part of Head Office.")})
    assert not a_part_elsewhere(rows, {1: ("label", "The smaller of two columns.")})


def _line(i, report, page, metric, quote, years, start=0, **k):
    """Rows of one table line: {year: (value, printed)}."""
    return [dict(id=start + i * 100 + n, report_id=report, report_year=2024, page=page, metric=metric, fiscal_year=y, value=v, raw_value=raw, quote=quote, method="table", **k)
            for n, (y, (v, raw)) in enumerate(sorted(years.items()))]


def test_tons_that_are_short_tons():
    """Church & Dwight: "Total Waste Produced (Tons)" is in short tons; the next report prints the same waste in metric tons;
    a third heads tonnes with "[short tons]"."""
    from greenorb_worker.audit import settle, tons_or_tonnes
    a = _line(1, 10, 59, "waste_generated", "Total Waste Generation | 62,174 70,058", {2023: (62_174.0, "62,174"), 2024: (70_058.0, "70,058")})
    b = _line(2, 10, 90, "waste_generated", "Total Waste Produced | Tons | 77,226 68,535 59,687 59,888", {2020: (59_888.0, "59,888"), 2022: (59_687.0, "59,687"), 2023: (68_535.0, "68,535"), 2024: (77_226.0, "77,226")})
    c = _line(3, 11, 60, "waste_generated", "Total Waste Generation | 54,147 62,174", {2022: (54_147 * 0.907185, "54,147"), 2023: (62_174 * 0.907185, "62,174")})
    right = {i: round(v) for i, (v, _) in tons_or_tonnes(a + b + c).items()}
    assert [right[r["id"]] for r in a] == [62_174, 70_058]
    assert [right[r["id"]] for r in b] == [round(59_888 * 0.90718474), 54_147, 62_174, 70_058]            # 2020 stands in the same row
    assert [right[r["id"]] for r in c] == [54_147, 62_174]
    done = settle(a + b + c, sector="Consumer goods")
    assert {i: round(v) for i, (v, _) in done.values.items()} == {i: v for i, v in right.items() if i in {r["id"] for r in b + c}}
    fixed = [{**r, "value": right_} for r in a + b + c for right_ in [tons_or_tonnes(a + b + c)[r["id"]][0]]]
    assert not settle(fixed, sector="Consumer goods").values                                               # and again: nothing to correct
    assert not tons_or_tonnes(a + _line(4, 12, 1, "waste_generated", "Total waste | 68,100", {2023: (68_100.0, "68,100")}))      # restated, not another unit
    # Adobe: one number, "metric tons" in three reports and "short tons" above it in one.
    ad = [_line(5 + n, 20 + n, 25, "waste_generated", f"Total waste generated {n} | 1,850", {2019: (1850.0 * f, "1,850")}) for n, f in enumerate((1, 1, 0.907185))]
    assert {round(v) for v, _ in tons_or_tonnes([r for rs in ad for r in rs]).values()} == {1850}
    assert not tons_or_tonnes(ad[0] + ad[2])                                                               # one against one: nothing says which
    # Once it is put right, the caption of that one page still says "short tons": the answer has to stay the same.
    again = [{**r, "value": 1850.0} for rs in ad for r in rs]
    page = {again[2]["id"]: 1850 * 0.90718474}
    assert not tons_or_tonnes(again) and {round(v) for v, _ in tons_or_tonnes(again, page).values()} == {1850}


def test_a_part_printed_under_the_total_of_the_next_page():
    from greenorb_worker.audit import one_of_the_parts
    from greenorb_worker.evidence import Look
    office = _line(1, 10, 150, "ghg_scope1", "TOTAL DIRECT EMISSIONS - SCOPE 1 | 313 359", {2022: (313.0, "313"), 2021: (359.0, "359")})
    bought = _line(2, 10, 150, "ghg_scope2", "TOTAL INDIRECT EMISSIONS - SCOPE 2 | 460 495", {2022: (460.0, "460"), 2021: (495.0, "495")})
    group = _line(3, 10, 152, "ghg_scope1", "TOTAL SCOPE 1 | 344 399", {2022: (344.0, "344"), 2021: (399.0, "399")})
    both = _line(4, 10, 152, "ghg_scope2_location", "TOTAL SCOPE 2 (Location-based) | 958 1,035", {2022: (958.0, "958"), 2021: (1035.0, "1,035")})
    part = {2021: ("359", "40"), 2022: ("313", "31")}, {2021: ("495", "540"), 2022: ("460", "498")}
    looks = {r["id"]: Look(line=1, label="total", parts=p[r["fiscal_year"]]) for rs, p in ((group, part[0]), (both, part[1])) for r in rs}
    assert set(one_of_the_parts(office + bought + group + both, looks)) == {r["id"] for r in office + bought}


def test_two_series_for_one_measure_in_one_report():
    from greenorb_worker.audit import two_series_in_a_report
    form = _line(1, 10, 162, "ghg_scope1", "Total Scope 1 emissions | 32,69,59,946 31,38,49,119", {2025: (326_959_946.0, "32,69,59,946"), 2024: (313_849_119.0, "31,38,49,119")})
    group = _line(2, 10, 81, "ghg_scope1", "SCOPE 1 Emissions (after adjustment) | 335.70 352.47 370.37", {2023: (335_700_000.0, "335.70"), 2024: (352_470_000.0, "352.47"), 2025: (370_370_000.0, "370.37")})
    assert set(two_series_in_a_report(form + group)) == {r["id"] for r in form}                             # NTPC
    # What another report repeats is stronger than a larger number, and rounding is no second series.
    a = _line(3, 11, 170, "ghg_scope2", "Scope 2 emissions | 3,32,211", {2021: (332_211.0, "3,32,211")})
    b = _line(4, 11, 305, "ghg_scope2", "Total Scope 2 emissions | 6,14,281", {2021: (614_281.0, "6,14,281")})
    c = _line(5, 12, 147, "ghg_scope2", "Scope 2 emissions | 3,32,211", {2021: (332_211.0, "3,32,211")})
    assert set(two_series_in_a_report(a + b + c)) == {r["id"] for r in b}
    assert not two_series_in_a_report(_line(6, 13, 1, "ghg_scope2", "Scope 2 | 3,018", {2022: (3018.0, "3,018")}) + _line(7, 13, 2, "ghg_scope2", "Scope 2 | 3.0", {2022: (3000.0, "3.0")}))
    # Only the year they disagree about.
    d = _line(8, 14, 49, "ghg_scope3", "Scope 3 | 471,649 2,023,072 1,887,215", {2022: (471_649.0, "471,649"), 2023: (2_023_072.0, "2,023,072"), 2024: (1_887_215.0, "1,887,215")})
    e = _line(9, 14, 52, "ghg_scope3", "Scope 3 total | 471,649 2,023,072 1,828,018", {2022: (471_649.0, "471,649"), 2023: (2_023_072.0, "2,023,072"), 2024: (1_828_018.0, "1,828,018")})
    assert set(two_series_in_a_report(d + e)) == {e[2]["id"]}


def test_the_total_is_counted_one_way_in_every_year():
    from greenorb_worker.audit import one_method_for_the_total
    old = _line(1, 10, 5, "ghg_scope12_total", "Total Scope 1 and 2 (location-based) | 336,560 335,510", {2019: (336_560.0, "336,560"), 2020: (335_510.0, "335,510")})
    new = _line(2, 11, 7, "ghg_scope12_total", "Total Scope 1 and 2 (market-based) | 295,170 282,930", {2021: (295_170.0, "295,170"), 2022: (282_930.0, "282,930")})
    assert set(one_method_for_the_total(old + new)) == {r["id"] for r in old}                               # Danaher: two years each, the later ones stay
    # A row that does not say: 84,000 is Scope 1 with the location-based Scope 2 of its report, so it is no year of the market-based series.
    s1 = _line(3, 12, 3, "ghg_scope1", "Scope 1 | 20,000", {2019: (20_000.0, "20,000")})
    s2 = _line(4, 12, 3, "ghg_scope2_location", "Scope 2 (location) | 64,000", {2019: (64_000.0, "64,000")})
    t = _line(5, 12, 3, "ghg_scope12_total", "Total Scope 1 and 2 | 84,000", {2019: (84_000.0, "84,000")})
    assert set(one_method_for_the_total(new + s1 + s2 + t)) == {r["id"] for r in t}
    assert not one_method_for_the_total(new + t)                                                            # nothing says which: it stays
    both = _line(6, 11, 7, "ghg_scope12_total", "Total Scope 1 and 2 (location-based) | 301,000 290,000", {2021: (301_000.0, "301,000"), 2022: (290_000.0, "290,000")})
    assert set(one_method_for_the_total(new + both)) == {r["id"] for r in both}
    # AvalonBay: the row that does not say has another number for a year of the market-based series, though that one is held.
    a = _line(7, 13, 33, "ghg_scope12_total", "Total (scope 1 and scope 2) CO2 emissions | 68,828 80,402 79,590", {2018: (79_590.0, "79,590"), 2019: (80_402.0, "80,402"), 2020: (68_828.0, "68,828")})
    b = _line(8, 14, 73, "ghg_scope12_total", "Absolute (scope 1 and scope 2 [Market Based]) CO2 emissions | 41,559 49,810 57,805", {2020: (57_805.0, "57,805"), 2021: (49_810.0, "49,810"), 2022: (41_559.0, "41,559")})
    assert not one_method_for_the_total(a[:2] + b)
    assert set(one_method_for_the_total(a[:2] + b, a[2:])) == {r["id"] for r in a[:2]}


def test_a_series_that_a_later_report_restates():
    """Deckers Brands: two older reports give 417 to 273 t for 2019 to 2022, the newest 1,547 to 1,751 t for them and
    1,695 t for 2023. China Construction Bank: 254,092 t for 2019, then 1,459,672 t for 2019 and 1,516,076 t for 2021."""
    from greenorb_worker.audit import rival_holds
    y = lambda rows, year: [{**r, "report_year": year} for r in rows]  # noqa: E731
    a = y(_line(1, 10, 90, "ghg_scope1", "SCOPE 1 (EMISSIONS FROM OWNED SOURCES) | 417", {2019: (417.0, "417")}), 2021)
    b = y(_line(2, 11, 98, "ghg_scope1", "SCOPE 1 (EMISSIONS FROM OWNED OR CONTROLLED SOURCES) | 416.67 275.87", {2019: (416.67, "416.67"), 2020: (275.87, "275.87")}), 2022)
    c = y(_line(3, 12, 88, "ghg_scope1", "SCOPE 1 | 1,547 1,467 1,695", {2019: (1547.0, "1,547"), 2020: (1467.0, "1,467"), 2023: (1695.0, "1,695")}), 2025)
    assert set(rival_holds(a + b + c)) == {r["id"] for r in a + b}
    # The later report's row ends with that year: nothing says that it is the row of the years after.
    only = y(_line(4, 13, 88, "ghg_scope1", "SCOPE 1 | 1,547", {2019: (1547.0, "1,547")}), 2025)
    assert set(rival_holds(a + b + only)) == {r["id"] for r in only}
    # Its figure for the later year is doubted itself.
    other = y(_line(5, 14, 12, "ghg_scope1", "Total Scope 1 | 290", {2023: (290.0, "290")}), 2025)
    assert {r["id"] for r in (*a, *b, *c) if r["fiscal_year"] == 2019} & set(rival_holds(a + b + c + other)) == {c[0]["id"]}


def test_one_report_filed_twice_is_one_witness():
    from greenorb_worker.audit import rival_holds
    y = lambda rows, year: [{**r, "report_year": year} for r in rows]  # noqa: E731
    twice = [r for n in (10, 11) for r in y(_line(n, n, 171, "ghg_scope1", "Total Scope 1 emissions | 161", {2023: (161.0, "161")}), 2023)]          # Aavas Financiers
    later = y(_line(3, 12, 203, "ghg_scope1", "Total Scope 1 emissions | 20.22 35.82", {2023: (35.82, "35.82")}), 2024)
    assert set(rival_holds(twice + later)) == {r["id"] for r in twice + later}                              # one against one, and four times apart
    third = y(_line(4, 13, 5, "ghg_scope1", "Scope 1 (tCO2e) | 161", {2023: (161.0, "161")}), 2023)
    assert set(rival_holds(twice + third + later)) == {r["id"] for r in later}


def test_the_year_before_a_restated_series():
    """China Pacific Insurance: 2021 and 2022 are twice as much in the next report; 2020 stands in the old row only."""
    from greenorb_worker.audit import counted_the_old_way, rival_holds
    y = lambda rows, year: [{**r, "report_year": year} for r in rows]  # noqa: E731
    old = y(_line(1, 10, 80, "ghg_scope2", "GHG emissions (scope 2) | 77,739 99,993 102,556", {2020: (102_556.0, "102,556"), 2021: (99_993.0, "99,993"), 2022: (77_739.0, "77,739")}), 2022)
    new = y(_line(2, 11, 74, "ghg_scope2", "GHG emissions (scope 2) | 202,742 188,008 196,889", {2021: (196_889.0, "196,889"), 2022: (188_008.0, "188,008"), 2023: (202_742.0, "202,742")}), 2023)
    overtaken = {}
    held_ = rival_holds(old + new, overtaken=overtaken)
    assert set(held_) == {old[1]["id"], old[2]["id"]} == set(overtaken)
    found = {i: ("rivals", why) for i, why in held_.items()}
    assert set(counted_the_old_way(old + new, found, overtaken)) == {old[0]["id"]}
    first = y(_line(3, 12, 5, "ghg_scope2", "Scope 2 | 102,556", {2020: (102_556.0, "102,556")}), 2020)
    assert set(counted_the_old_way(old + new + first, found, overtaken)) == {old[0]["id"], first[0]["id"]}    # the report of 2020 counts the same way
    still = y(_line(4, 13, 5, "ghg_scope2", "Scope 2 | 102,556", {2020: (102_556.0, "102,556")}), 2023)
    assert not counted_the_old_way(old + new + still, found, overtaken)                                       # a report as new as the other one still prints it


def test_the_form_of_the_parent_company_beside_the_groups_table():
    """Adani Enterprises: 167,163 t of Scope 2 for 2023 in its own report, 61,204 t in the next year's statutory form."""
    from greenorb_worker.audit import counted_the_old_way, rival_holds
    y = lambda rows, year: [{**r, "report_year": year} for r in rows]  # noqa: E731
    group = y(_line(1, 10, 41, "ghg_scope2", "Scope 2 emissions (indirect) | 167,163 214,762", {2022: (214_762.0, "2,14,762"), 2023: (167_163.0, "1,67,163")}), 2023)
    form = y(_line(2, 11, 32, "ghg_scope2", "Total Scope 2 emissions (Break-up of the GHG into CO2, CH4) | 57,543 61,204", {2023: (61_204.0, "61,204"), 2024: (57_543.0, "57,543")}), 2024)
    overtaken = {}
    held_ = rival_holds(group + form, overtaken=overtaken)
    assert set(held_) == {form[0]["id"]}
    out = counted_the_old_way(group + form, {i: ("rivals", why) for i, why in held_.items()}, overtaken)
    assert set(out) == {form[1]["id"]} and "parent company alone" in out[form[1]["id"]]
    # Two forms: the later one is the company's current statement, whichever is larger.
    older = y(_line(3, 12, 26, "ghg_scope2", "Total Scope 2 emissions (Break-up of the GHG into CO2, CH4) | 167,163 214,762", {2022: (214_762.0, "2,14,762"), 2023: (167_163.0, "1,67,163")}), 2023)
    assert set(rival_holds(older + form)) == {older[1]["id"]}


def test_bought_electricity_is_not_all_energy():
    from greenorb_worker.labels import contradiction
    assert contradiction("Total Energy Consumption Purchased Electricity", "energy_total")                    # Altria: 1,504,491 of 3,873,000 MMBtu
    assert not contradiction("Total energy consumption (purchased electricity and natural gas)", "energy_total")
    assert not contradiction("Total energy consumption", "energy_total")


def test_energy_that_cannot_belong_to_the_emissions():
    from greenorb_worker.audit import energy_beside_its_emissions
    n = iter(range(1, 999))
    r = lambda m, v, y=2024: {"id": next(n), "metric": m, "fiscal_year": y, "value": float(v)}  # noqa: E731
    # Sunflag: 24,457 TJ of fuel, added up as 951.
    rows = [r("ghg_scope1", 1594669), r("ghg_scope2", 184010), r("energy_total", 678075)]
    assert list(energy_beside_its_emissions(rows, "Metals & Mining", "Sunflag Iron and Steel Company Ltd")) == [rows[2]["id"]]
    assert energy_beside_its_emissions(rows, "Construction", "Holcim") == {} == energy_beside_its_emissions(rows, "Metals & Mining", "Anglo American Coal Mines")
    # A kiln gives off as much again from the stone.
    rows = [r("ghg_scope1", 71237900), r("ghg_scope2", 1884390), r("energy_total", 88875200)]
    assert energy_beside_its_emissions(rows, "Cement & Cement Products", "UltraTech Cement") == {}
    # Steel from coal, and an office on India's grid.
    rows = [r("ghg_scope1", 1594669), r("ghg_scope2", 184010), r("energy_total", 5_200_000), r("ghg_scope2", 28920, 2023), r("ghg_scope1", 2211, 2023), r("energy_total", 39217, 2023)]
    assert energy_beside_its_emissions(rows, None, "Steel") == {}
    # CCL: 14,142 TJ for instant coffee, and 54,301 t from burning them.
    rows = [r("ghg_scope1", 54301), r("ghg_scope2", 28218), r("energy_total", 3929110)]
    assert list(energy_beside_its_emissions(rows, "Tea & Coffee", "CCL Products (I) Ltd.")) == [rows[2]["id"]]
    assert energy_beside_its_emissions(rows, "Sugar", "Balrampur Chini Mills Ltd.") == {}


def test_a_later_report_that_counts_less():
    """Adani Enterprises: the group used 1,155,594 MWh in 2023; the form for 2024, for the parent alone, says 331,008 and 203,098."""
    from greenorb_worker.audit import counted_the_old_way
    q = "Total energy consumed from non-renewable sources 3,16,896 GJ 6,56,775 GJ (D+E+F) Total energy consumed (A+B+C+D+E+F) 7,31,151 GJ 11,91,629 GJ"
    rows = [{"id": 1, "metric": "energy_total", "fiscal_year": 2023, "value": 1155594.0, "report_id": 257, "page": 39, "quote": "Total energy consumption (A+B+C) | 41,60,138", "report_year": 2023},
            {"id": 2, "metric": "energy_total", "fiscal_year": 2023, "value": 331008.0, "report_id": 258, "page": 30, "quote": q, "report_year": 2024},
            {"id": 3, "metric": "energy_total", "fiscal_year": 2024, "value": 203098.0, "report_id": 258, "page": 30, "quote": q[9:], "report_year": 2024}]
    out = counted_the_old_way(rows, {2: ("rivals", "")}, {2: (1155594 / 331008, 0)})
    assert list(out) == [3] and "parent company alone" in out[3]


def test_break_up_is_no_change():
    from greenorb_worker.evidence import changed_by
    assert changed_by("Total Scope 1 emissions (Break-up of the GHG into CO2, Metric tonnes of") is None
    assert changed_by("Scope 1 emissions went up by") and changed_by("our Scope 2 emissions were reduced by about")


def test_the_companys_own_level_says_which_unit():
    """No unit beside it, and the proven figures of the years around it at the same level: the same unit. A scale lost by the
    thousand, or gigajoules for megawatt-hours, is not at that level."""
    from greenorb_worker.audit import confirmations
    from greenorb_worker.evidence import Look
    row = lambda i, m, y, v: {"id": i, "metric": m, "fiscal_year": y, "value": v, "raw_value": f"{v:,.0f}", "quote": "", "report_id": i, "page": 1, "report_year": y}  # noqa: E731
    look = lambda unit: Look(line=1, label="total", unit=unit, year="heading", firm=True)  # noqa: E731
    said = lambda metric, value, year=2022, unit="none": "unit" in confirmations(  # noqa: E731
        [row(1, metric, 2021, 20_000.0), row(2, metric, year, value)], {1: look("row"), 2: look(unit)})[2]
    assert said("ghg_scope1", 24_000.0) and said("ghg_scope1", 24_000.0, unit="sibling") and said("water_withdrawal", 30_000.0)
    assert not said("ghg_scope1", 24.0) and not said("ghg_scope1", 24_000_000.0) and not said("ghg_scope1", 24_000.0, year=2026)
    assert said("energy_total", 24_000.0) and not said("energy_total", 72_000.0)
    assert not said("ghg_scope1", 24_000.0, unit="conflict")


def test_a_total_that_covers_more_of_the_group_than_the_scopes_beside_it():
    """Reliance: 45.76 million tonnes with "other hydrocarbon entities" in one report, 36.46 + 1.47 in the statutory form."""
    from greenorb_worker.audit import a_total_of_another_scope
    r = lambda i, m, v, report: {"id": i, "metric": m, "fiscal_year": 2025, "value": float(v), "report_id": report}  # noqa: E731
    form, total = [r(1, "ghg_scope1", 36_459_300, 128), r(2, "ghg_scope2", 1_470_097, 128)], r(3, "ghg_scope12_total", 45_760_000, 1320)
    assert list(a_total_of_another_scope([*form, total])) == [3]
    assert a_total_of_another_scope([*form, {**total, "value": 38_100_000.0}]) == {}                                   # the same thing, rounded
    assert a_total_of_another_scope([*form, r(4, "ghg_scope2_location", 9_000_000, 7), total]) == {}                  # counted another way
    assert a_total_of_another_scope([*form, {**total, "report_id": 128}]) == {}                                       # its own table: other checks


def test_data_centres_are_larger_than_offices():
    """Alphabet's 5.9 million tonnes by location (2020) and 22 million m3 are true; a bank's would be a lost scale."""
    from greenorb_worker.audit import office_ceiling, Point, sector_holds, water_out_of_scale
    google = [Point(1, 2020, 5_865_095.0)]
    assert sector_holds(google, "ghg_scope2_location", "IT and software") == {} and list(sector_holds(google, "ghg_scope2_location", "Banks")) == [1]
    assert list(sector_holds(google, "ghg_scope1", "IT and software")) == [1] and office_ceiling("ghg_scope1", "Chemicals") is None
    water = [{"id": 2, "metric": "water_withdrawal", "fiscal_year": 2020, "value": 21_535_000.0}]
    assert water_out_of_scale(water, "IT and software") == {} and list(water_out_of_scale(water, "Banks")) == [2]


def test_a_row_about_dry_regions_leaves_the_total_beside_it():
    """Dow: "Total water consumption from all areas 123,683" stands above "... from all areas with water stress 53,541". India's
    second table says it in its heading only: there every row is a part."""
    from greenorb_worker.audit import same_table_holds
    row = lambda i, metric, quote: {"id": i, "metric": metric, "report_id": 1, "page": 5, "quote": quote}  # noqa: E731
    dry = ("label", "sites in water-stressed areas only")
    dow = [row(1, "water_consumption", "Total water consumption from all areas 123,683"), row(2, "water_consumption", "Total water consumption from all areas with water stress 53,541")]
    assert same_table_holds(dow, {2: dry}) == {}
    form = [row(1, "water_consumption", "Total volume of water consumption 1,498,750"), row(2, "water_withdrawal", "Total volume of water withdrawal 1,523,989")]
    assert list(same_table_holds(form, {2: dry})) == [1]
