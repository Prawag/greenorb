"""Flags say something about a company, so each rule is tested against the false flags found live on 21 Dec 2026."""
from types import SimpleNamespace

import pytest

from greenorb_worker import flags as fl
from greenorb_worker.audit import Point, company_holds, series_holds, total_holds
from greenorb_worker.flags import evaluate
from greenorb_worker.reflag import KEEP, READER, claim_flags, judge
from greenorb_worker.signals import Assurance, Claims, detect_claims
from greenorb_worker.tables import Candidate

FILLER = "The board reviewed operations, people and community programmes during the year. " * 4


def doc(*pages):
    return SimpleNamespace(pages=[SimpleNamespace(number=i + 1, text=t) for i, t in enumerate(pages)])


def cand(metric, year, value, page=10, method="table"):
    return Candidate(metric, year, value, "tCO2e", f"{value:,.0f}", "tCO2e", page, "q", method=method)


def run(cands, **kw):
    args = dict(report_year=None, assurance=Assurance(), claims=Claims(), conflicts=[], history={})
    args.update(kw)
    return evaluate(cands, **args)


def codes(flags, audience=None):
    return sorted(f.code for f in flags if audience is None or f.audience == audience)


def test_every_code_has_one_audience():
    assert fl.audience("YOY_SWING") == "signal" and fl.audience("NEUTRALITY_VIA_OFFSETS") == "signal"
    assert fl.audience("SCOPE3_NOT_REPORTED") == "disclosure" and fl.audience("NO_ASSURANCE") == "disclosure"
    for reader in ("NO_GHG_DATA", "ASSURANCE_NOT_FOUND", "EXTRACTION_CONFLICT", "UNIT_AMBIGUOUS", "UNIT_SCALE_SUSPECT",
                   "SCOPE1_NOT_FOUND", "SCOPE1_MISSING", "READING_CHECK", "FIGURES_IN_CHART", "SOMETHING_NEW"):
        assert fl.audience(reader) == "reader"


def test_a_report_with_no_figures_is_not_a_flag_against_the_company():
    found = run([])
    assert codes(found) == ["NO_GHG_DATA"] and codes(found, "signal") == []


# ── Claims: only the company's own, and only on words in the report ──────────

NOT_OWN_NET_ZERO = [
    "The Bank is aligning its lending with India’s 2070 Net Zero Goals and the national roadmap.",
    "Our scenario analysis uses the IEA Net Zero by 2050 scenario to test the resilience of our lending book.",
    "We support the transition to a net-zero economy by 2050 through green finance.",
    "Achieving net zero by 2050 will require investment across the sector.",          # nobody's pledge
]


@pytest.mark.parametrize("text", NOT_OWN_NET_ZERO)
def test_a_countrys_or_a_scenarios_net_zero_year_is_not_the_companys_pledge(text):
    assert detect_claims(doc(text)).net_zero_year is None


def test_the_net_zero_year_is_the_one_tied_to_net_zero_and_the_earliest_of_the_companys_own():
    c = detect_claims(doc("We pledge to source 50% low-carbon steel by 2030 and achieve 100% net-zero carbon procurement by 2050."))
    assert (c.net_zero_year, c.has_interim_target) == (2050, True)                   # flagged live as "net-zero by 2030"
    c = detect_claims(doc("We will reach Net Zero in our operations by 2028 and in our financing by 2060."))
    assert c.net_zero_year == 2028
    assert detect_claims(doc("Our 2050 net-zero target covers all scopes.")).net_zero_year == 2050


@pytest.mark.parametrize("text", [
    "Additionally, we have established 2030 interim net-zero targets to reduce the carbon intensity of our portfolio.",
    "We will cut Scope 1 and 2 emissions 42% by 2030 against a 2020 base.",
    "Our near-term targets were validated by the SBTi.",
    "We aim to be carbon neutral in our own operations by 2030.",
])
def test_nearer_milestones_are_recognised(text):
    assert detect_claims(doc(text)).has_interim_target


def test_net_zero_without_a_milestone_needs_a_distant_own_pledge_in_a_document_read_in_full():
    pledge = "We have committed to achieve net zero carbon emissions across our operations by 2050. "
    long_doc = doc(pledge + FILLER, *[FILLER] * 24)
    found = run([], claims=detect_claims(long_doc))
    hit = next(f for f in found if f.code == "NET_ZERO_NO_INTERIM")
    assert hit.audience == "signal" and hit.severity == "low" and hit.evidence["page"] == 1 and "2050" in hit.title
    # A short document, a nearer pledge, or any milestone: no flag.
    assert "NET_ZERO_NO_INTERIM" not in codes(run([], claims=detect_claims(doc(pledge + FILLER, FILLER))))
    near = doc(pledge.replace("2050", "2030") + FILLER, *[FILLER] * 24)
    assert "NET_ZERO_NO_INTERIM" not in codes(run([], claims=detect_claims(near)))       # BAE Systems, flagged live
    milestone = doc(pledge + FILLER, *[FILLER] * 23, "We will reduce absolute emissions 30% by 2030. " + FILLER)
    assert "NET_ZERO_NO_INTERIM" not in codes(run([], claims=detect_claims(milestone)))


NOT_A_NEUTRALITY_CLAIM = [
    # Each of these was a live "carbon-neutral claim alongside offsets" flag.
    "With the Green Deal, Europe sets the goal of becoming the first carbon-neutral continent by 2050. We buy carbon credits.",
    "China Jinmao responds proactively to the national strategic initiative of achieving carbon peaking and carbon neutrality, and trades carbon credits.",
    "We achieved a 34% carbon emission reduction, compared to our goal of becoming carbon neutral by 2040. We also buy carbon offsets.",
    "The transition to a carbon-neutral economy is a priority for the Eurosystem; offsets are discussed elsewhere.",
    "2040: Carbon neutral across our operations; offsets will be considered for residual emissions.",
    "Our offices are carbon neutral.",                                                # a claim, but nothing about offsets nearby
]


@pytest.mark.parametrize("text", NOT_A_NEUTRALITY_CLAIM)
def test_goals_and_other_peoples_neutrality_are_not_claims(text):
    c = detect_claims(doc(text))
    assert not (c.carbon_neutral_claim and c.offsets_mentioned)
    assert "NEUTRALITY_VIA_OFFSETS" not in codes(run([], claims=c))


@pytest.mark.parametrize("text", [
    "We have remained carbon neutral since 2020, retiring credits on a ton-for-ton basis.",
    "Our operations have been certified carbon neutral since 2019. Residual emissions were compensated through carbon credits.",
])
def test_neutrality_resting_on_offsets_in_the_same_passage_is_a_signal(text):
    c = detect_claims(doc(text))
    hit = next(f for f in run([], claims=c) if f.code == "NEUTRALITY_VIA_OFFSETS")
    assert hit.audience == "signal" and hit.evidence["page"] == 1 and "credits" in hit.evidence["quote"]


def test_the_companys_name_counts_as_the_company_speaking():
    text = "Acme Cement is carbon neutral across its plants, through the purchase of carbon credits."
    assert not detect_claims(doc(text)).carbon_neutral_claim
    assert detect_claims(doc(text), "Acme Cement Ltd.").carbon_neutral_claim


# ── Numbers ──────────────────────────────────────────────────────────────────

def test_a_jump_over_the_last_year_is_a_signal_only_as_one_table_prints_it():
    hit = run([cand("ghg_scope1", 2024, 45_606), cand("ghg_scope1", 2025, 92_466)])
    spike = next(f for f in hit if f.code == "YOY_SWING")
    assert (spike.audience, spike.severity, spike.metric) == ("signal", "medium", ("ghg_scope1", 2025))
    assert spike.evidence["from"] == 45_606 and "103%" in spike.title
    # The two years read from different pages, or one by the AI reader: a note for the reviewer, not a signal.
    assert codes(run([cand("ghg_scope1", 2024, 45_606, page=9), cand("ghg_scope1", 2025, 92_466)]), "signal") == []
    assert codes(run([cand("ghg_scope1", 2024, 45_606, method="llm"), cand("ghg_scope1", 2025, 92_466)]), "signal") == []


def test_a_change_no_company_makes_in_a_year_is_a_reading_problem():
    # AerCap, flagged live as "increase of 1150%": 316 t to 3,951 t.
    found = run([cand("ghg_scope1", 2022, 316), cand("ghg_scope1", 2023, 3951)])
    assert codes(found, "signal") == [] and "READING_CHECK" in codes(found, "reader")
    for a, b in [(1_000_000, 1_000), (2_260, 2_350_000), (40_000, 400_000)]:
        assert codes(run([cand("ghg_scope1", 2023, a), cand("ghg_scope1", 2024, b)]), "signal") == []


def test_only_the_latest_year_and_not_scope_3_or_a_fall_in_market_based_scope_2():
    older = [cand("ghg_scope1", 2022, 10_000), cand("ghg_scope1", 2023, 20_000), cand("ghg_scope1", 2024, 21_000)]
    assert codes(run(older), "signal") == []
    assert codes(run([cand("ghg_scope3", 2023, 10_000), cand("ghg_scope3", 2024, 30_000)]), "signal") == []
    assert codes(run([cand("ghg_scope2_market", 2023, 46_005), cand("ghg_scope2_market", 2024, 5_216)]), "signal") == []
    assert codes(run([cand("ghg_scope2_location", 2023, 46_005), cand("ghg_scope2_location", 2024, 15_216)]), "signal") == ["YOY_SWING"]


def test_a_total_that_does_not_add_up_must_be_close_to_its_parts_and_from_one_table():
    parts = [cand("ghg_scope1", 2024, 2_350_000), cand("ghg_scope2", 2024, 1_300_000)]
    hit = run([*parts, cand("ghg_scope12_total", 2024, 3_050_000)])
    assert codes(hit, "signal") == ["SCOPE_SUM_MISMATCH"]
    assert codes(run([*parts, cand("ghg_scope12_total", 2024, 3_650_000)]), "signal") == []          # it adds up
    # Mahindra, flagged live: a "total" of 2.00 t against parts of 269,366 t is a misread row.
    misread = run([cand("ghg_scope1", 2024, 60_359), cand("ghg_scope2", 2024, 209_007), cand("ghg_scope12_total", 2024, 2.0)])
    assert codes(misread, "signal") == [] and "READING_CHECK" in codes(misread, "reader")
    other_page = run([*parts, cand("ghg_scope12_total", 2024, 3_050_000, page=44)])
    assert codes(other_page, "signal") == []


def test_a_restatement_is_between_a_quarter_and_fifty_percent():
    hist = lambda v, method="table": {("ghg_scope3", 2023): {"value": v, "report_id": 291, "page": 5, "method": method}}  # noqa: E731
    now = [cand("ghg_scope3", 2023, 4_937_382)]
    assert codes(run(now, history=hist(6_600_000)), "signal") == ["RESTATEMENT"]
    assert codes(run(now, history=hist(5_894_811)), "signal") == []                                   # Adidas, 19%: an ordinary correction
    assert codes(run(now, history=hist(4_900_000)), "signal") == []
    far = run([cand("ghg_scope1", 2021, 33_416_226)], history={("ghg_scope1", 2021): {"value": 6_805, "report_id": 1639, "page": 1, "method": "table"}})
    assert codes(far, "signal") == [] and "READING_CHECK" in codes(far, "reader")                     # CBRE, flagged live
    assert codes(run(now, history=hist(6_600_000, "llm")), "signal") == []


# ── Stored signals judged without reading the report again ───────────────────

def stored(code, **kw):
    base = {"code": code, "evidence": {}, "metric": None, "fiscal_year": None, "value": None, "page": None, "method": None,
            "company": "Example plc", "page_count": 100}
    base.update(kw)
    return base


def fig(value, page=10, method="table"):
    return {"value": value, "page": page, "method": method}


def test_stored_numeric_signals_are_kept_or_filed_by_the_same_rules():
    swing = stored("YOY_SWING", metric="ghg_scope1", fiscal_year=2025, value=92_466, page=10, method="table")
    figures = {("ghg_scope1", 2024): fig(45_606), ("ghg_scope1", 2025): fig(92_466)}
    assert judge(swing, figures, {}) == (KEEP, {"severity": "medium"})
    assert judge(swing, {**figures, ("ghg_scope1", 2024): fig(45_606, page=3)}, {})[0] == READER
    assert judge({**swing, "value": 3951}, {("ghg_scope1", 2024): fig(316), ("ghg_scope1", 2025): fig(3951)}, {})[0] == READER
    assert judge(swing, {**figures, ("ghg_scope1", 2026): fig(90_000)}, {})[0] == READER              # no longer the last year
    total = stored("SCOPE_SUM_MISMATCH", metric="ghg_scope12_total", fiscal_year=2024, value=3_050_000, page=10, method="table")
    parts = {("ghg_scope1", 2024): fig(2_350_000), ("ghg_scope2", 2024): fig(1_300_000)}
    assert judge(total, parts, {})[0] == KEEP
    assert judge({**total, "value": 2.0}, parts, {}) == (READER, {"code": "READING_CHECK", "severity": "info"})
    restated = stored("RESTATEMENT", metric="waste_generated", fiscal_year=2025, value=62.0, method="table", evidence={"previous_value": 13_541})
    assert judge(restated, {}, {})[0] == READER                                                        # Wipro, flagged live
    assert judge({**restated, "value": 10_000.0}, {}, {})[0] == KEEP
    assert judge({**restated, "value": 11_000.0}, {}, {})[0] == READER                                 # 23%: under a quarter
    assert judge({**restated, "value": 10_000.0, "held": True}, {}, {})[0] == READER                   # a held figure carries no signal
    assert judge(stored("MARKET_SCOPE2_ZERO"), {}, {})[0] == KEEP


def test_stored_claim_signals_are_judged_on_the_stored_page():
    live = stored("NEUTRALITY_VIA_OFFSETS", evidence={"page": 7, "quote": "…Europe sets the goal of becoming the first carbon-neutral continent by 2050…"})
    assert judge(live, {}, {}) == (READER, {"code": "CLAIM_UNCONFIRMED", "severity": "info"})
    page = "We have remained carbon neutral since 2020, retiring credits on a ton-for-ton basis."
    assert judge(live, {}, {7: page})[0] == KEEP
    pledge = "We have committed to achieve net zero carbon emissions across our operations by 2050. " + FILLER
    nz = stored("NET_ZERO_NO_INTERIM", evidence={"page": 1}, page_count=30)
    assert judge(nz, {}, {1: pledge, 2: FILLER})[0] == READER                                         # too little of the report is stored
    full = {1: pledge, **{n: FILLER for n in range(2, 27)}}
    assert judge(nz, {}, full)[0] == KEEP
    assert judge(nz, {}, {**full, 9: "We will reduce emissions 50% by 2030. " + FILLER})[0] == READER


def test_claim_flags_come_only_from_the_two_claim_rules():
    c = detect_claims(doc("Our operations are certified carbon neutral, with residual emissions offset through carbon credits."))
    assert [f.code for f in claim_flags(c)] == ["NEUTRALITY_VIA_OFFSETS"]


# ── Figures cross-checked against the company's own other years ──────────────

def P(i, year, value, verified=False):
    return Point(i, year, value, verified)


def test_a_figure_a_scale_away_from_the_companys_other_years_is_held():
    held = series_holds([P(1, 2021, 2_300_000), P(2, 2022, 1_900), P(3, 2023, 2_260_000), P(4, 2024, 2_350_000)])
    assert list(held) == [2] and "below" in held[2]
    steady_growth = [P(i, 2013 + i, 2_500 * 1.25 ** i) for i in range(12)]
    assert series_holds(steady_growth) == {}
    assert series_holds([P(1, 2024, 175), P(2, 2025, 3_491)]) == {}                    # two years, small: could be either


def test_when_the_years_split_evenly_all_are_held_except_where_a_fall_is_real():
    split = [P(1, 2019, 4_050_000), P(2, 2022, 1_900), P(3, 2023, 2_260), P(4, 2024, 2_350_000)]        # 3M Scope 1, live
    assert sorted(series_holds(split)) == [1, 2, 3, 4]
    assert sorted(series_holds([P(1, 2022, 27_320), P(2, 2023, 16_607_019)])) == [1, 2]                # ADNOC Distribution, live
    sagax = [P(1, 2018, 8_812), P(2, 2019, 9_940), P(3, 2020, 9_493), P(4, 2021, 22), P(5, 2022, 62), P(6, 2023, 42)]
    assert series_holds(sagax, "high") == {}                                            # Scope 2 falls when certificates are bought
    assert list(series_holds([*sagax[:3], P(7, 2021, 9_000_000)], "high")) == [7]


def test_a_verified_figure_is_the_level_and_is_never_held():
    held = series_holds([P(1, 2022, 1_900, True), P(2, 2023, 2_260_000), P(3, 2024, 2_350_000)])
    assert sorted(held) == [2, 3]


def test_a_total_far_from_its_parts_is_held_and_the_parts_stand():
    assert list(total_holds([P(9, 2024, 2_627_712)], {2024: 18_599_598}, {2024: [143_911, 146_192]})) == [9]   # ACC, live
    assert total_holds([P(9, 2024, 3_050_000)], {2024: 2_350_000}, {2024: [1_300_000]}) == {}
    rows = [{"id": 1, "metric": "ghg_scope1", "fiscal_year": 2024, "value": 6_200_000},
            {"id": 2, "metric": "ghg_scope2", "fiscal_year": 2024, "value": 5_493_000},
            {"id": 3, "metric": "ghg_scope12_total", "fiscal_year": 2024, "value": 245_000_000}]              # AGC, live
    assert list(company_holds(rows)) == [3]


def test_a_bank_does_not_emit_megatonnes_from_its_own_offices():
    rows = [{"id": 1, "metric": "ghg_scope1", "fiscal_year": 2023, "value": 17_751_187},           # Alpha Bank, live
            {"id": 2, "metric": "ghg_scope1", "fiscal_year": 2024, "value": 39_226_816},
            {"id": 3, "metric": "ghg_scope2", "fiscal_year": 2024, "value": 41_000}]
    held = company_holds(rows, "Banking")
    assert sorted(held) == [1, 2] and "Banking" in held[1]
    assert company_holds(rows, "Oil & Gas Operations") == {} and company_holds(rows, None) == {}


# ── Rules v3: claims the company states about itself; restatements on the later report ──

@pytest.mark.parametrize("text", [
    # Each was a public flag after the full-text re-check of 21 Dec.
    "Our roadmap comprises five drivers that will serve as springboards for achieving carbon neutrality by 2050. Offsets are a last resort.",
    "BCML endeavours to generate carbon credits, which can be certified to enhance the Company’s carbon-neutral goals.",
    "We use carbon footprint product, carbon reduction product, and carbon neutral product labels. Credits are purchased.",
    "We review pay based on performance, experience, job level, and other Climate neutral factors. We buy offsets.",
    "We will remain carbon neutral through the purchase of offset units.",
    "We are carbon neutral by 2040 through offsets.",
])
def test_a_goal_a_label_or_a_garbled_line_is_not_a_neutrality_claim(text):
    assert not detect_claims(doc(text)).carbon_neutral_claim


@pytest.mark.parametrize("text,name", [
    ("Achieved carbon neutrality in our operations for the eighth consecutive year. Paper neutrality came via PrintReleaf, a certified offset program.", None),
    ("In addition to purchasing offset units to maintain carbon neutral status under the Climate Active standard, we offset business travel.", None),
    ("Since 2019 the Amadeus Data Center is a carbon neutral facility thanks to the use of Guarantees of Origin of renewable energy.", "Amadeus IT Group"),
])
def test_a_status_the_company_states_with_offsets_beside_it_is_a_claim(text, name):
    c = detect_claims(doc(text), name)
    assert c.carbon_neutral_claim and c.offsets_mentioned


@pytest.mark.parametrize("text", [
    "Our activities aim to support Canada in achieving its GHG emissions reduction targets to achieve net-zero emissions by 2050.",
    "Approximately $4.5 trillion is needed annually to achieve net zero globally by 2050, and our clients prioritise net-zero targets.",
    "Our report describes net zero by 2050 in the appendix on page 40.",
])
def test_net_zero_needs_the_companys_own_commitment(text):
    assert detect_claims(doc(text)).net_zero_year is None


def test_a_net_zero_pledge_is_still_found():
    assert detect_claims(doc("We are committed to achieving Net-Zero Scope 1 and Scope 2 emissions by 2040.")).net_zero_year == 2040
    assert detect_claims(doc("The Company aspires to be Net-Zero carbon emitter by 2047.")).net_zero_year == 2047


def test_a_stored_restatement_on_the_earlier_report_is_filed_as_a_duplicate():
    restated = stored("RESTATEMENT", metric="waste_generated", fiscal_year=2024, value=10_000.0, method="table",
                      evidence={"previous_value": 13_000, "previous_report_id": 9}, report_id=5, report_fy=2024, previous_fy=2025, previous_id=9)
    assert judge(restated, {}, {}) == (READER, {"code": "RESTATED_LATER", "severity": "info"})
    assert judge({**restated, "report_fy": 2026}, {}, {})[0] == KEEP
