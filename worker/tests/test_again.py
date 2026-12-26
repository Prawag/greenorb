"""Reading a page again after a refusal (again.py): the model points at a number, the page has to prove it."""
from greenorb_worker import again
from greenorb_worker.config import Settings
from greenorb_worker.llm import LLMClient, LLMUnavailable
from greenorb_worker.pipeline import analyse
from tests.conftest import make_pdf

PAGE = "\n".join(["Greenhouse gas emissions (tonnes CO2e) 2022 2023 2024", "Germany Scope 1 emissions 41,020 40,110 39,305", "Poland Scope 1 emissions 35,000 34,200 32,000",
                  "Total Scope 1 emissions 76,020 74,310 71,305", "Scope 1 emissions avoided 3,100 3,900 4,250"])


def f(value, year=2024, measure="ghg_scope1", covers="company", unit="tonnes CO2e"):
    return {"measure": measure, "year": year, "value": value, "covers": covers, "unit": unit}


def take(figure, page=PAGE, **k):
    return again.proven(figure, page, page=3, by="t", company="X Corp", doc_year=2024, **k)


def test_only_what_the_page_proves_is_taken():
    c = take(f("71,305"))
    assert (c.metric, c.fiscal_year, c.value, c.unit, c.page, c.method, c.status) == ("ghg_scope1", 2024, 71305.0, "tCO2e", 3, "llm", "extracted")
    assert take(f("39,305")) is None                         # one country's
    assert take(f("4,250")) is None                          # avoided, not emitted
    assert take(f("71,305", 2023)) is None                   # another year's column
    assert take(f("71,350")) is None                         # not on the page
    assert take(f("71,305", covers="part")) is None          # by the model's own account
    assert take(f("71,305", measure="ghg_scope3")) is None   # another measure
    assert take(f("71,305", unit="thousand tonnes CO2e")) is None      # a scale the page does not print
    assert take(f("71,305", unit=None)).value == 71305.0     # no unit seen by the model: the page's counts
    assert take({**f("71,305"), "year": None}) is None


def test_two_answers_for_one_year_are_no_answer():
    page = PAGE + "\nTotal Scope 1 emissions, restated 76,900 75,010 72,400"
    got = again.from_list([f("71,305"), f("74,310", 2023), f("71,305")], PAGE, page=3, by="t", company="X", doc_year=2024)
    assert {(c.fiscal_year, c.value) for c in got} == {(2024, 71305.0), (2023, 74310.0)}
    both = again.from_list([f("71,305"), f("72,400")], page, page=3, by="t", company="X", doc_year=2024)
    assert len(both) <= 1


def settings(**k):
    return Settings(database_url="unused", worker_id="test", embeddings_provider="none", groq_api_key="k", llm_providers=["groq"], **k)


class Fake(LLMClient):
    """Answers the first question (extract_llm) with nothing and the second with `figures`."""

    def __init__(self, figures, **k):
        super().__init__(settings(**k))
        self.figures, self.asked = figures, []

    def chat_json(self, system, user, *, max_tokens=2048):
        self.asked.append(user)
        if "audit tool. Accuracy" in system or "You extract" in system:
            return {"metrics": []}, "groq"
        if self.figures is None:
            raise LLMUnavailable("spent")
        return {"figures": self.figures}, "groq"


COVER = [(40, 80, "Sustainability Report 2024"), (40, 100, "Reporting period: 1 January to 31 December 2024")]
# The table reader takes the first row for the company's; the total stands on a line whose label it does not know.
MISREAD = [(40, 100, "Emissions (tonnes CO2e)"), (300, 100, "2023"), (400, 100, "2024"),
           (40, 120, "Scope 1 emissions from combustion"), (300, 120, "44,000"), (400, 120, "42,000"),
           (40, 140, "Scope 1 emissions"), (300, 140, "76,020"), (400, 140, "71,305")]


def test_a_refused_reading_is_replaced_before_anything_is_stored():
    from greenorb_worker.tables import Candidate
    doubtful = Candidate("ghg_scope1", 2024, 42000.0, "tCO2e", "42,000", "tonnes CO2e", 2, "Scope 1 emissions from combustion | 44,000 42,000", period_label="2024")
    text = "\n".join(["Emissions (tonnes CO2e) 2023 2024", "Scope 1 emissions from combustion 44,000 42,000", "Total Scope 1 emissions 76,020 71,305"])
    llm = Fake([f("71,305"), f("76,020", 2023), f("42,000", covers="part")])
    out, stats = again.improve([doubtful], {2: text}, llm, company="X Corp", doc_year=2024)
    assert stats == {"pages": 1, "found": 2, "replaced": 1}
    assert doubtful.status == "rejected" and "read again" in " ".join(doubtful.notes)
    assert {(c.fiscal_year, c.value) for c in out if c.status == "extracted"} == {(2024, 71305.0), (2023, 76020.0)}
    asked = llm.asked[0]
    assert '"42,000" was taken for' in asked and "Refused:" in asked                     # it is told what was wrong, and why


def test_nothing_is_asked_when_everything_is_proven_and_nothing_breaks_without_a_model():
    llm = Fake([f("1,234")])
    res = analyse(make_pdf([COVER, MISREAD[:3] + MISREAD[6:]]), settings=settings(), llm=llm, company_name="X Corp")
    assert res["stats"]["read_again"] == {"pages": 0, "found": 0, "replaced": 0} and not any("Refused:" in q for q in llm.asked)
    spent = Fake(None)
    out, stats = again.improve(res["candidates"], {}, spent, company="X", doc_year=2024)
    assert out == res["candidates"] and stats["pages"] == 0
    off = analyse(make_pdf([COVER, MISREAD]), settings=settings(reread_pages=0), llm=Fake([]), company_name="X Corp")
    assert off["stats"]["read_again"]["pages"] == 0


def test_a_page_has_no_more_than_its_share_of_questions():
    from greenorb_worker.tables import Candidate
    pages = {n: "Emissions (tonnes CO2e) 2023 2024\nScope 1 emissions from combustion 44,000 42,000" for n in range(1, 9)}
    cands = [Candidate("ghg_scope1", 2016 + n, 42000.0, "tCO2e", "42,000", "t", n, "Scope 1 emissions from combustion | 44,000 42,000") for n in pages]
    llm = Fake([])
    _, stats = again.improve(cands, pages, llm, company="X", doc_year=2024, max_pages=3)
    assert stats["pages"] == 3 == len(llm.asked) and all(c.status == "extracted" for c in cands)      # nothing better was found: they stay, and are held later


def test_a_year_that_cannot_be_counted_waits_for_a_second_reader():
    page = "\n".join(["Greenhouse gas emissions (tonnes CO2e) 2022 2023 2024", "Total Scope 1 emissions 82,100 79,400 76,020 74,310 71,305"])
    c = take(f("71,305"), page)
    assert c.confidence == again.UNSURE and "waits for a second reader" in c.notes[0]
    assert take(f("71,305", 2019), page) is None                                   # a year the page does not print was guessed
    assert take(f("71,305", measure="ghg_scope3"), page) is None                   # the other questions stay as strict as they were
    from greenorb_worker.tables import Candidate
    doubtful = Candidate("ghg_scope1", 2024, 76020.0, "tCO2e", "76,020", "tonnes CO2e", 2, "Total Scope 1 emissions | 82,100 79,400 76,020 74,310 71,305", period_label="2024")
    out, stats = again.improve([doubtful], {2: page}, Fake([f("71,305")]), company="X Corp", doc_year=2024)
    assert stats["replaced"] == 0 and doubtful.status == "extracted" and len(out) == 2     # nothing is thrown out on the word of one reader
