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
    assert fl.audience("NO_ASSURANCE") == "disclosure"          # the report says so itself
    for reader in ("NO_GHG_DATA", "SCOPE3_NOT_REPORTED", "ASSURANCE_NOT_FOUND", "EXTRACTION_CONFLICT", "UNIT_AMBIGUOUS", "UNIT_SCALE_SUSPECT",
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

def test_what_reading_a_report_says_about_numbers_is_a_note_for_reviewers():
    """Whether it says something about the company is decided on figures that passed the checks (number_signals.py)."""
    pairs = [([cand("ghg_scope1", 2022, 316), cand("ghg_scope1", 2023, 3951)], {}),                    # AerCap: "+1150%"
             ([cand("ghg_scope1", 2024, 45_606, page=9), cand("ghg_scope1", 2025, 92_466)], {}),       # two pages
             ([cand("ghg_scope1", 2024, 60_359), cand("ghg_scope2", 2024, 209_007), cand("ghg_scope12_total", 2024, 2.0)], {}),      # Mahindra's "total"
             ([cand("ghg_scope1", 2021, 33_416_226)], {("ghg_scope1", 2021): {"value": 6_805, "report_id": 1639, "page": 1, "method": "table"}})]      # CBRE
    for cands, history in pairs:
        found = run(cands, history=history)
        assert codes(found, "signal") == [] and "READING_CHECK" in codes(found, "reader")
    assert codes(run([cand("ghg_scope1", 2024, 45_606), cand("ghg_scope1", 2025, 92_466)]), "signal") == []


# ── Stored signals judged without reading the report again ───────────────────

def stored(code, **kw):
    base = {"code": code, "evidence": {}, "metric": None, "fiscal_year": None, "value": None, "page": None, "method": None,
            "company": "Example plc", "page_count": 100}
    base.update(kw)
    return base


def test_stored_claim_signals_are_judged_on_the_stored_page():
    live = stored("NEUTRALITY_VIA_OFFSETS", evidence={"page": 7, "quote": "…Europe sets the goal of becoming the first carbon-neutral continent by 2050…"})
    assert judge(live, {}) == (READER, {"code": "CLAIM_UNCONFIRMED", "severity": "info"})
    page = "We have remained carbon neutral since 2020, retiring credits on a ton-for-ton basis."
    assert judge(live, {7: page})[0] == KEEP
    pledge = "We have committed to achieve net zero carbon emissions across our operations by 2050. " + FILLER
    nz = stored("NET_ZERO_NO_INTERIM", evidence={"page": 1}, page_count=30)
    assert judge(nz, {1: pledge, 2: FILLER})[0] == READER                                         # too little of the report is stored
    full = {1: pledge, **{n: FILLER for n in range(2, 27)}}
    assert judge(nz, full)[0] == KEEP
    assert judge(nz, {**full, 9: "We will reduce emissions 50% by 2030. " + FILLER})[0] == READER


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
    ("Unavoidable emissions will continue to be offset by the purchase of CO2 certificates so that the bank's operations remain climate neutral.", "Commerzbank"),
    ("Exor achieved carbon neutrality for 2022 by offsetting its remaining emissions at holding level through a Ugandan reforestation project.", "EXOR"),
    ("Booking Holdings achieved carbon neutrality in 2020 and has committed to continuing to be carbon neutral in its operations. In addition it created a carbon-offset strategy.", "Booking Holdings"),
    ("We achieved CarbonNeutral® company certification again in 2024 through energy efficiency measures and high-impact carbon offsets.", "Cadence Design"),
    ("In 2020, BlackRock achieved carbon neutrality in its operations by employing energy-efficiency strategies and by purchasing carbon credits.", "BlackRock"),
    ("Since 2010, we have reduced our emissions by 62% and in 2019, we achieved carbon neutrality for our operations, one year ahead of our goal. We acquire a small number of carbon credits.", "Bank of America"),
    ("As such, Ares’ operations have been carbon neutral since 2020, by taking steps to reduce our emissions then offsetting using high-quality credits.", "Ares Management"),
    ("Since April 2020, we’ve achieved carbon neutrality for our corporate emissions by sourcing renewable electricity for Apple facilities, and securing carbon offsets.", "Apple"),
    ("We power our operations with renewable electricity and maintained Carbon Neutral certified operations through renewable energy credits and carbon offsets.", "American Express"),
    ("Since 2020, Aflac has achieved carbon neutrality in Scope 1 and 2 GHG emissions by purchasing renewable energy credits (RECs) and carbon offsets.", "Aflac"),
    ("In 2019, we have become a carbon neutral company by offsetting all CO2 emissions from our activities since foundation.", "Adyen"),
    ("– Maintaining carbon neutral certification under the Climate Active Carbon Neutral Standard via our participation. Purchasing accredited offsets.", "Dexus"),
])
def test_a_status_the_company_states_with_offsets_beside_it_is_a_claim(text, name):
    c = detect_claims(doc(text), name)
    assert c.carbon_neutral_claim and c.offsets_mentioned


@pytest.mark.parametrize("text,name", [
    # Each was public on 26 Dec as a claim of the company's. It is about something smaller, or it is a goal.
    ("We achieved carbon neutrality of 40% in FY 2023-24. Residual emissions will be offset through carbon credits.", "Hero MotoCorp Ltd."),
    ("Once fully operational, the Cologne EV Center will be independently certified as carbon neutral. Our certification will be audited against purchasing carbon offsets.", "Ford Motor Company"),
    ("www.compass-group.com Carbon Neutral© Publication Certificate This certificate verifies that: The stated subject is carbon neutral through offsets. All credits adhere to standards.", "Compass Group"),
    ("5 Product is certified carbon neutral from paddock to shelf under Climate Active’s Carbon Neutral Standard. Coles offsets.", "Coles Group"),
    ("For the third year in a row, achieved carbon neutrality for our ARM & HAMMER Baking Soda through verified carbon offsets.", "Church & Dwight"),
    ("Our CEO has a performance target calling for achievement of carbon-neutral status as a corporation. We buy offsets.", "Church & Dwight"),
    ("Our Headquarters Building was Certified as Carbon Neutral in March 2024. In 2023, our headquarters building neutralized emissions through offsets.", "PetroChina"),
    ("In 2023, our Australian operations retired over 4,300 t of credits to earn a carbon neutral certification. We procure carbon offsets.", "CBRE"),
    ("BOQ has previously relied on carbon credits. The Group has not sought to renew its Climate Active Carbon Neutral Certification beyond 2024.", "Bank of Queensland"),
    ("During 2020 the Bank offset 100 percent of its GHG emissions from the head office building in Silom, achieving carbon neutral status as certified by TGO.", "Bangkok Bank"),
    ("In 2021, we achieved net carbon neutral status for our U.S. flour milling operations through purchase of renewable energy certificates.", "Archer Daniels Midland"),
    ("Our data center portfolio in France achieved carbon neutrality in 2020 and 2021. We made a commitment to offset 100% of the electricity.", "Digital Realty"),
    ("OUR COMPANY: Purchases carbon offsets to achieve carbon (climate) neutrality for scope 1 and scope 2 Is Climate Neutral Certified Other We have not announced this goal yet.", "Dick's Sporting Goods"),
    ("Since 2019 the Amadeus Data Center is a carbon neutral facility thanks to the use of Guarantees of Origin of renewable energy.", "Amadeus IT Group"),
    ("In 2019 we achieved carbon neutrality at the Amadeus Data Center thanks to the use of Guarantees of Origin of renewable energy.", "Amadeus IT Group"),
    ("With Workspace, all products in our Cloud are carbon neutral, meaning that the emissions have been reduced or offset.", "Alphabet"),
    ("ALL AIRPORTS IN OUR NETWORK WILL HAVE REACHED CARBON NEUTRALITY WITH COMPENSATION FOR OUR INTERNAL EMISSIONS BY 2030 AT THE LATEST", "Aeroports de Paris"),
    ("As in other ACCIONA businesses, Bodegas Palacio 1894 is a carbon-neutral company that has offset the emissions generated from its activity.", "Acciona"),
    ("We achieved carbon neutrality in France and buy offsets.", None),
    ("In 2021, we achieved net carbon neutral status for our U.S. flour milling operations. This is a first. We have 22 mills. We achieved net carbon neutral status through energy "
     "efficiency and the purchase of renewable energy certificates.", "Archer Daniels Midland"),
    ("Once we have achieved carbon neutrality in our operations, we will buy offsets.", None),
])
def test_a_product_a_building_a_country_or_a_goal_is_not_the_company(text, name):
    assert not detect_claims(doc(text), name).carbon_neutral_claim


def test_nil_is_what_the_row_prints():
    from greenorb_worker.flags import prints_nil
    assert prints_nil("Total Scope 1 emissions (Break-up of the GHG into CO2, | Metric tonnes of CO2 equivalent | - -") and prints_nil("Total Scope 1 emissions | NIL NIL")
    assert not prints_nil("Scope 1 | 274 4 279 4 272 4 -1%")                   # Blackstone's 272 t, with the number of a note
    assert not prints_nil("Scope 1 – Direct | tCO2e | N/A N/A N/A") and not prints_nil("Scope 1 – nil") and not prints_nil(None)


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


# ── External assurance ───────────────────────────────────────────────────────

LIMITED = ("Independent practitioner’s limited assurance report on ESG metrics and GHG emissions. The procedures in a limited assurance engagement vary in nature and timing from, and are "
           "less in extent than for, a reasonable assurance engagement. Consequently, the level of assurance obtained in a limited assurance engagement is substantially lower than the "
           "assurance that would have been obtained had a reasonable assurance engagement been performed.")


@pytest.mark.parametrize("level,text", [
    ("limited", LIMITED),                                                                                                         # Fertiglobe, shown as "reasonable"
    ("limited", "ISAE 3000 for limited assurance engagements. The procedures performed in a limited assurance engagement are less than those performed in a reasonable assurance engagement "
                "and, therefore, do not enable us to obtain assurance that we would become aware of all significant matters and events that might be identified in a reasonable assurance engagement."),
    ("limited", "The assurance engagement was performed to satisfy a limited assurance level, and the assurance risk is higher than a reasonable assurance level. No errors were found in the GHG emissions."),
    ("limited", "As we express limited assurance on the sustainability information, the scope and duration of the works are less than what is required to obtain reasonable assurance."),
    ("reasonable", "For RY 2024, the company obtained reasonable assurance for scopes 1 and 2 and limited assurance for scope 3. GHG Emissions 2024 2023"),
    ("reasonable", "15. Type of assurance obtained: a. Reasonable assurance for BRSR Core indicators b. Limited assurance for other selected BRSR indicators"),
    ("reasonable", "We have performed a reasonable assurance engagement on the GHG statement of Acme for the year ended 31 March 2024."),
    (None, "15. Type of assurance obtained: the Company is not required to undertake reasonable assurance of the BRSR Core for the Financial Year 2024-25"),
    ("reasonable", "Indicate if any assurance of the GHG emissions has been carried out by an external agency? (Y/N) If yes, name of the external agency: Yes, reasonable assurance has been carried out by TUV India"),
    (None, "Our emissions fell. Our responsibility is to obtain reasonable assurance on whether the annual report is prepared, in all material respects, in compliance with the ESEF Regulation."),
    (None, "Whether the company has undertaken reasonable assurance of the BRSR Core? No"),
    (None, "14 Whether the Company has undertaken No reasonable assurance of the BRSR Core? 15 Name of Assurance Provider Not Applicable"),
    (None, "Our sustainability report is on page 5. Reasonable assurance is a high level of assurance, but is not a guarantee that an audit finds every misstatement."),
    ("limited", "to provide a limited assurance on GHG Emissions a reasonable assurance engagement. Personnel and society"),
    (None, "The Board looks after sustainability, is committed to provide reasonable assurance and minimize risk exposures as much as is reasonably practicable."),
    (None, "The new directive on sustainability reporting brings the prospect of a requirement for reasonable assurance."),
    ("reasonable", "Whether the company has undertaken reasonable assurance of the BRSR Core? (Yes/No) Yes"),
    ("limited", "We obtained limited assurance on the ESG disclosures. All matters that might have been found if a reasonable assurance engagement had been performed"),
    ("limited", "Our limited assurance procedures on the sustainability report do not give the same level of assurance as a conclusion based on reasonable assurance."),
    ("limited", "We plan and perform the engagement to obtain limited or/and reasonable assurance on the sustainability report."),
    (None, "Our reasonable assurance engagement on the ESEF Regulation was conducted in accordance with the standard. Sustainability is described elsewhere."),
    (None, "Our emissions fell. The Board has internal controls which provide reasonable assurance regarding the reliability of financial reporting and the safeguarding of assets."),
    (None, "Based on the limited assurance procedures conducted, nothing has come to Sustainalytics’ attention that causes us to believe that the proceeds of the Sustainability Bonds were not used as described."),
])
def test_the_level_of_assurance_is_the_one_that_was_given(level, text):
    from greenorb_worker.signals import assurance_said, detect_assurance
    said = assurance_said(text)
    assert (said and said[0]) == level
    assert detect_assurance(doc(text)).level == (level or "unknown")
