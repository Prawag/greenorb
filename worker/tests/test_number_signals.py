"""Signals about numbers say what the public figures say, each rule tested against what was wrong on the live site or in a rehearsal."""
from greenorb_worker.number_signals import from_figures, still_nil

n = iter(range(1, 10_000))


def fig(metric, year, value, *, report=1, page=10, method="table", report_year=2025, rank=0):
    return {"id": next(n), "metric": metric, "fiscal_year": year, "value": float(value), "report_id": report, "page": page, "method": method, "report_year": report_year,
            "rank": (rank, report_year), "quote": "q"}


def codes(rows, holds=None):
    return sorted(s.code for s in from_figures(rows, holds or {}))


def test_a_jump_over_the_last_year_as_one_table_prints_it():
    rows = [fig("ghg_scope1", 2024, 45_606), fig("ghg_scope1", 2025, 92_466)]
    s, = from_figures(rows, {})
    assert (s.code, s.severity, s.metric_id, s.fiscal_year) == ("YOY_SWING", "medium", rows[1]["id"], 2025)
    assert s.title == "Scope 1 rose by 103% over the last year (FY2024 to FY2025)" and "45,606 tCO2e" in s.detail and "page 10" in s.detail
    assert codes([rows[0], {**rows[1], "page": 9}]) == [] and codes([{**rows[0], "method": "llm"}, rows[1]]) == []
    assert codes(rows, {rows[0]["id"]: ("unproven", "Not shown until it is confirmed")}) == []             # a held figure carries no signal
    fell, = from_figures([fig("ghg_scope2_location", 2024, 46_005), fig("ghg_scope2_location", 2025, 15_216)], {})
    assert fell.severity == "low" and "fell by 67%" in fell.title


def test_no_jump_from_a_misread_unit_an_older_year_scope_3_or_bought_certificates():
    for a, b in [(316, 3_951), (1_000_000, 1_000), (2_260, 2_350_000), (40_000, 400_000)]:                 # AerCap was "+1150%"
        assert codes([fig("ghg_scope1", 2024, a), fig("ghg_scope1", 2025, b)]) == []
    assert codes([fig("ghg_scope1", 2023, 10_000), fig("ghg_scope1", 2024, 20_000), fig("ghg_scope1", 2025, 21_000)]) == []
    assert codes([fig("ghg_scope3", 2024, 10_000), fig("ghg_scope3", 2025, 30_000)]) == []
    assert codes([fig("ghg_scope2_market", 2024, 46_005), fig("ghg_scope2_market", 2025, 15_216)]) == []


def test_one_jump_is_one_signal():
    """Delhivery's two reports for one year, and Aristocrat's Scope 2 under two names, were shown twice."""
    twice = [fig("ghg_scope1", y, v, report=r, page=r + 18) for r in (1, 2) for y, v in ((2022, 29_248), (2023, 57_846))]
    assert codes(twice) == ["YOY_SWING"]
    names = [fig(m, y, v, page=p) for m, p in (("ghg_scope2", 45), ("ghg_scope2_market", 61)) for y, v in ((2022, 10_679), (2023, 16_569))]
    assert codes(names) == ["YOY_SWING"]
    both = [fig(m, y, v) for m, a, b in (("ghg_scope1", 10_000, 20_000), ("ghg_scope2", 5_000, 9_000), ("ghg_scope12_total", 15_000, 29_000)) for y, v in ((2022, a), (2023, b))]
    assert codes(both) == ["YOY_SWING", "YOY_SWING"]                                                       # the total says nothing new


def test_a_jump_that_is_rounding_or_history():
    """Equinor prints 0.3 and 0.1 million tonnes; Adani Energy Solutions jumped in 2022, and its latest report is for 2024."""
    coarse = [{**fig("ghg_scope2_location", 2020, 300_000), "raw_value": "0.3"}, {**fig("ghg_scope2_location", 2021, 100_000), "raw_value": "0.1"}]
    assert codes(coarse) == [] and codes([{**r, "raw_value": raw} for r, raw in zip(coarse, ("0.32", "0.11"))]) == ["YOY_SWING"]
    old = [fig("ghg_scope2_market", 2021, 332_211), fig("ghg_scope2_market", 2022, 557_775)]
    assert codes(old) == ["YOY_SWING"] and codes([*old, fig("ghg_scope2_location", 2024, 433_825)]) == []


def test_a_restatement_needs_two_proven_numbers_of_one_year():
    now, old = fig("ghg_scope1", 2021, 1_300, report=836, page=209, report_year=2024), fig("ghg_scope1", 2021, 942, report=834, page=210, report_year=2022)
    replaced = {old["id"]: ("rivals", "The company's reports give 942 and 1,300 for 2021; the evidence is better for 1,300.")}
    s, = from_figures([now, old], replaced)
    assert (s.code, s.metric_id) == ("RESTATEMENT", now["id"]) and "+38%" in s.title and "The FY2022 report gives 942 tCO2e (page 210)" in s.detail and "834" not in s.detail
    assert codes([now, old], {old["id"]: ("unproven", "Not shown until it is confirmed: ...")}) == []      # could be our own misreading
    assert codes([now, {**old, "fiscal_year": 2020}], {}) == []                                            # Dabur: "restated" were two different years
    assert codes([now, {**old, "value": 1_100.0}]) == codes([now, {**old, "value": 500.0}]) == []          # an ordinary correction; another unit or boundary
    assert codes([{**now, "value": 35.0}, {**old, "value": 27.0}]) == []                                   # EXOR's holding company
    assert codes([{**now, "report_year": 2021}, old]) == []                                                # the later report is the other one
    assert codes([now, old, fig("ghg_scope1", 2025, 1_400)]) == []                                         # older than the last four years
    two = [{**now, "id": 1, "metric": "ghg_scope2", "value": 106_041.0}, {**old, "id": 2, "metric": "ghg_scope2", "value": 134_772.0}]
    assert codes(two) == ["RESTATEMENT"] and codes([*two, fig("ghg_scope2_market", 2021, 90_000)]) == []   # by location in one report, by contract in the next?
    total = [{**now, "id": 3, "metric": "ghg_scope12_total", "value": 107_341.0}, {**old, "id": 4, "metric": "ghg_scope12_total", "value": 135_714.0}]
    assert codes([*two, *total]) == ["RESTATEMENT"]                                                        # its part says it already


def test_a_market_based_zero():
    zero = [fig("ghg_scope2_market", 2024, 0), fig("ghg_scope2_location", 2024, 634_510)]
    s, = from_figures(zero, {})
    assert s.code == "MARKET_SCOPE2_ZERO" and "634,510 tCO2e" in s.detail
    assert codes([zero[0], {**zero[1], "value": 5.0}]) == codes([zero[0]]) == codes([*zero, fig("ghg_scope2_market", 2025, 9_000)]) == []


def test_a_nil_scope_1_stands_until_a_figure_answers_it():
    flag = {"fiscal_year": 2024}
    two = fig("ghg_scope2", 2024, 5_000)
    flag["evidence"] = {"page": 3, "quote": "Total Scope 1 emissions | tCO2e | - -"}
    assert still_nil(flag, [two], {}) and not still_nil(flag, [two, fig("ghg_scope1", 2024, 300)], {}) and not still_nil(flag, [two], {two["id"]: ("label", "a part")})
