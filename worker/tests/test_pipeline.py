import json

import httpx

from greenorb_worker.config import Settings
from greenorb_worker.llm import LLMClient, parse_json_loose
from greenorb_worker.pipeline import analyse


def settings(**kw) -> Settings:
    s = Settings(database_url="unused", worker_id="test", embeddings_provider="none", llm_providers=["groq"])
    for k, v in kw.items():
        setattr(s, k, v)
    return s


def test_parse_json_loose_repairs_truncation():
    assert parse_json_loose('```json\n{"metrics": [{"a": 1}]}\n```') == {"metrics": [{"a": 1}]}
    repaired = parse_json_loose('{"metrics": [{"a": 1}, {"a": 2, "b": "unfinish')
    assert repaired["metrics"][0] == {"a": 1}
    assert parse_json_loose("no json here") is None


def test_tables_only_analysis_and_flags(brsr_pdf):
    res = analyse(brsr_pdf, settings=settings(), llm=LLMClient(settings()))
    assert res["fiscal_year"] == 2024
    kept = {(c.metric, c.fiscal_year): c.value for c in res["candidates"] if c.status != "rejected"}
    assert kept[("ghg_scope1", 2024)] == 856434
    assert res["assurance"].level == "none"
    codes = {f.code for f in res["flags"]}
    assert "NO_ASSURANCE" in codes
    assert "SCOPE3_NOT_REPORTED" in codes
    assert "NET_ZERO_NO_INTERIM" not in codes      # "no nearer target anywhere" is not said of a two-page document
    assert {f.code: f.audience for f in res["flags"]}["NO_ASSURANCE"] == "disclosure"
    assert res["chunks"]


def _fake_llm(payload: dict) -> httpx.Client:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps(payload)}}]})
    return httpx.Client(transport=httpx.MockTransport(handler))


def test_llm_values_are_grounded_and_hallucinations_rejected(brsr_pdf):
    s = settings(groq_api_key="test-key")
    payload = {"metrics": [
        # agrees with the table -> upgraded to table+llm
        {"metric": "ghg_scope2", "fiscal_year": 2024, "value": "83,179", "unit": "Metric tonnes of CO2 equivalent", "page": 2},
        # number that is not in the PDF -> rejected
        {"metric": "ghg_scope3", "fiscal_year": 2024, "value": "4,20,000", "unit": "tCO2e", "page": 2},
    ]}
    llm = LLMClient(s, http=_fake_llm(payload))
    res = analyse(brsr_pdf, settings=s, llm=llm)
    by = {(c.metric, c.fiscal_year, c.method): c for c in res["candidates"]}
    assert by[("ghg_scope2", 2024, "table+llm")].confidence > 0.9
    s3 = by[("ghg_scope3", 2024, "llm")]
    assert s3.status == "rejected" and not s3.grounded


def test_llm_provider_failover():
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(str(request.url))
        if "groq" in str(request.url):
            return httpx.Response(401, json={"error": {"message": "bad key"}})
        return httpx.Response(200, json={"choices": [{"message": {"content": '{"ok": true}'}}]})

    s = settings(groq_api_key="x", gemini_api_key="y", llm_providers=["groq", "gemini"])
    llm = LLMClient(s, http=httpx.Client(transport=httpx.MockTransport(handler)))
    data, provider = llm.chat_json("sys", "user")
    assert data == {"ok": True} and provider == "gemini"
    assert any("groq" in c for c in calls)


def test_reports_without_figures_say_why():
    from greenorb_worker.pdf import open_document
    from greenorb_worker.pipeline import zero_reason
    from tests.conftest import make_pdf
    lines = lambda text: [(40, 60 + 12 * i, f"{text} {i}") for i in range(14)]
    plain = open_document(make_pdf([lines("The board met and reviewed governance matters in the quarter")]))
    assert zero_reason(plain, [], "used") == "no_keywords"
    esg = open_document(make_pdf([lines("Scope 1 emissions and energy consumption are discussed in our charts for tCO2e")]))
    assert zero_reason(esg, [], "used") == "keywords_no_tables"
    assert zero_reason(esg, [], "unavailable") == "llm_missed"
    assert zero_reason(esg, [object()], "used") == "values_rejected"
    long = open_document(make_pdf([lines("Scope 1 emissions tCO2e energy")] * 3), max_pages=2)
    assert zero_reason(long, [], "used") == "truncated"
    res = analyse(make_pdf([lines("The board met and reviewed governance matters in the quarter")]), settings=settings(llm_providers=[]), llm=LLMClient(settings(llm_providers=[])))
    assert res["stats"]["zero_reason"] == "no_keywords" and res["stats"]["pages_not_read"] == 0


def test_reports_with_figures_have_no_zero_reason(brsr_pdf):
    res = analyse(brsr_pdf, settings=settings(), llm=LLMClient(settings()))
    assert res["stats"]["zero_reason"] is None


def test_stage_timings_are_recorded(brsr_pdf):
    res = analyse(brsr_pdf, settings=settings(), llm=LLMClient(settings()))
    t = res["stats"]["timings"]
    assert set(t) == {"parse", "tables", "llm", "again", "checks", "index"} and all(v >= 0 for v in t.values())
    assert sum(t.values()) <= res["stats"]["seconds"] + 0.5


def test_near_the_limit_only_cited_page_text_is_stored(monkeypatch, brsr_pdf):
    from greenorb_worker import db as dbm
    from greenorb_worker import pipeline as pl
    saved = {}
    monkeypatch.setattr(dbm, "storage_tight", lambda conn, s: True)
    monkeypatch.setattr(dbm, "load_file", lambda conn, rid: brsr_pdf)
    monkeypatch.setattr(dbm, "load_report", lambda conn, rid: {"id": rid, "company_id": 1, "company_name": "Test Co", "company_slug": "test-co", "company_sector": None, "source_type": "upload", "source_url": None, "fiscal_year": None, "company_country": None, "file_name": None})
    monkeypatch.setattr(dbm, "history", lambda conn, cid, rid: {})
    monkeypatch.setattr(dbm, "checks_ready", lambda conn: False)
    monkeypatch.setattr(dbm, "save_results", lambda conn, report, result, store_file=None: saved.update(result) or {"metrics": 0, "flags": 0, "chunks": 0})
    monkeypatch.setattr(dbm, "job_succeeded", lambda *a, **k: None)
    monkeypatch.setattr(dbm, "job_log", lambda *a, **k: None)
    job = {"id": 1, "kind": "ingest_report", "payload": {"report_id": 7}, "report_id": 7, "company_id": 1, "attempts": 1, "max_attempts": 3}
    class Conn:  # takes the status updates process_job writes directly
        def execute(self, *a, **k):
            return self
    pl.process_job(Conn(), job, settings(), LLMClient(settings()))
    cited = {c.page for c in saved["candidates"] if c.page}
    assert saved["snapshots"] == [] and saved["stats"]["storage_tight"] is True
    assert saved["chunks"] and {c.page for c in saved["chunks"]} <= cited
