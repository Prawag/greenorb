"""The golden corpus as a gate: passing cases must stay exact, and a known gap that starts passing must be relabelled."""
import pytest

from greenorb_worker.golden import dump_document, evaluate, load_cases, load_document, mark_to_beat, run_case
from tests.conftest import make_pdf

CASES = load_cases()


def test_corpus_is_present():
    assert len(CASES) >= 10
    assert {c["status"] for c in CASES} <= {"pass", "known_gap"}
    assert all(c["expected"] for c in CASES)


@pytest.mark.parametrize("case", CASES, ids=lambda c: c["name"])
def test_case(case):
    res = run_case(case)
    if case["status"] == "known_gap":
        assert case.get("gap"), "a known gap says why it fails"
        assert not res.ok, f"{case['name']} now passes: set its status to \"pass\""
        return
    assert not res.missed, res.missed
    assert not res.wrong, res.wrong
    assert not res.shown_wrong, res.shown_wrong         # a check may hold a right figure; it may never turn it into a wrong one


def test_the_score_never_falls():
    score, best = evaluate(), mark_to_beat()
    assert set(best) == {"found", "shown"} and {k: score[k] for k in best} == best, "a better score is written in tests/golden/score.txt; a lower one is a step back"
    assert score["shown_wrong"] == 0 and len(CASES) >= 43


def test_dump_round_trips_rows():
    data = make_pdf([[(40, 100, "Total Scope 1 emissions"), (300, 100, "tCO2e"), (400, 100, "1,234")]])
    pages = dump_document(data)
    doc = load_document(pages)
    assert [c.text for c in doc.pages[0].rows[0].cells] == ["Total Scope 1 emissions", "tCO2e", "1,234"]
    assert dump_document(data, {2}) == []
