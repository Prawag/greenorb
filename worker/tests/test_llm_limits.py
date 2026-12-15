import time

import httpx
import pytest

from greenorb_worker.config import Settings
from greenorb_worker.llm import LLMClient, LLMUnavailable


def client(handler, **kw):
    s = Settings(database_url="unused", worker_id="t", embeddings_provider="none", llm_providers=["groq"], groq_api_key="k", **kw)
    return LLMClient(s, http=httpx.Client(transport=httpx.MockTransport(handler)))


OK = {"choices": [{"message": {"content": '{"ok": true}'}}]}


def test_check_reports_rejected_keys_and_skips_them():
    llm = client(lambda req: httpx.Response(401, json={"error": "bad key"}))
    assert llm.check() == {"groq": "key rejected (HTTP 401)"}
    t0 = time.time()
    with pytest.raises(LLMUnavailable):
        llm.chat_json("s", "u")
    assert time.time() - t0 < 1  # no waiting on a key that will never work


def test_waits_for_a_brief_rate_limit_instead_of_giving_up(monkeypatch):
    llm = client(lambda req: httpx.Response(200, json=OK))
    llm._cooldown["groq"] = time.time() + 30
    slept = []
    monkeypatch.setattr("greenorb_worker.llm.time.sleep", lambda s: (slept.append(s), llm._cooldown.clear()))
    assert llm.chat_json("s", "u") == ({"ok": True}, "groq")
    assert slept and 29 <= slept[0] <= 31


def test_does_not_wait_for_long_cooldowns(monkeypatch):
    llm = client(lambda req: httpx.Response(200, json=OK))
    llm._cooldown["groq"] = time.time() + 600
    monkeypatch.setattr("greenorb_worker.llm.time.sleep", lambda s: pytest.fail("should not sleep"))
    with pytest.raises(LLMUnavailable):
        llm.chat_json("s", "u")


def _body(req):
    import json

    return json.loads(req.content)


def test_moves_off_a_retired_model_and_asks_for_low_reasoning(monkeypatch):
    seen = []

    def handler(req):
        b = _body(req)
        seen.append(b)
        if b["model"] == "llama-3.3-70b-versatile":
            return httpx.Response(404, json={"error": {"message": "The model `llama-3.3-70b-versatile` does not exist", "code": "model_not_found"}})
        return httpx.Response(200, json=OK)

    llm = client(handler, groq_model="llama-3.3-70b-versatile")
    assert llm.chat_json("s", "u") == ({"ok": True}, "groq")
    assert [b["model"] for b in seen] == ["llama-3.3-70b-versatile", "openai/gpt-oss-120b"]
    assert seen[1]["reasoning_effort"] == "low" and seen[1]["max_tokens"] > 2048
    assert "retired" in llm.notes["groq"]
    assert llm.check()["groq"].startswith("ok, model openai/gpt-oss-120b")


def test_retries_a_busy_model_then_tries_the_next(monkeypatch):
    monkeypatch.setattr("greenorb_worker.llm.time.sleep", lambda s: None)
    calls = []

    def handler(req):
        m = _body(req)["model"]
        calls.append(m)
        if m == "gemini-3.8-flash":
            return httpx.Response(503, json={"error": {"message": "This model is currently experiencing high demand"}})
        return httpx.Response(200, json=OK)

    s = Settings(database_url="unused", worker_id="t", embeddings_provider="none", llm_providers=["gemini"], gemini_api_key="k")
    llm = LLMClient(s, http=httpx.Client(transport=httpx.MockTransport(handler)))
    assert llm.chat_json("s", "u") == ({"ok": True}, "gemini")
    assert calls == ["gemini-3.8-flash"] * 3 + ["gemini-3.6-flash"]
    assert llm.providers[0].fallbacks[-1] == "gemini-3.8-flash"  # overloaded, so it can come back


def test_drops_reasoning_effort_when_the_server_rejects_it():
    seen = []

    def handler(req):
        b = _body(req)
        seen.append(b)
        if "reasoning_effort" in b:
            return httpx.Response(400, json={"error": {"message": "unsupported parameter: reasoning_effort"}})
        return httpx.Response(200, json=OK)

    llm = client(handler)
    assert llm.chat_json("s", "u")[0] == {"ok": True}
    assert "response_format" in seen[-1] and "reasoning_effort" not in seen[-1]
    assert llm.providers[0].send_reasoning is False


def test_no_model_left_is_reported_and_not_waited_for():
    llm = client(lambda req: httpx.Response(404, json={"error": {"message": "model_not_found"}}), groq_model="x")
    llm.providers[0].fallbacks = []
    assert "retired" in llm.check()["groq"]
    with pytest.raises(LLMUnavailable):
        llm.chat_json("s", "u")


def test_reasoning_model_detection():
    from greenorb_worker.llm import is_reasoning_model

    assert is_reasoning_model("openai/gpt-oss-120b") and is_reasoning_model("gemini-3.8-flash")
    assert not is_reasoning_model("gemini-2.5-flash-lite") and not is_reasoning_model("qwen/qwen3.8-27b")


DAILY_429 = {"error": {"message": "Rate limit reached for model `openai/gpt-oss-120b` on tokens per day (TPD): Limit 200000, Used 199500, Requested 4100. Please try again in 31m12.5s.", "code": "rate_limit_exceeded"}}


def test_a_model_out_of_daily_requests_hands_over_to_the_next(monkeypatch):
    monkeypatch.setattr("greenorb_worker.llm.time.sleep", lambda s: pytest.fail("should not wait for a daily limit"))
    calls = []

    def handler(req):
        m = _body(req)["model"]
        calls.append(m)
        return httpx.Response(429, json=DAILY_429) if m == "openai/gpt-oss-120b" else httpx.Response(200, json=OK)

    llm = client(handler)
    assert llm.chat_json("s", "u") == ({"ok": True}, "groq")
    assert llm.chat_json("s", "u") == ({"ok": True}, "groq")
    assert calls == ["openai/gpt-oss-120b", "qwen/qwen3.8-27b", "qwen/qwen3.8-27b"]  # the spent model is not asked again
    assert "out of free requests" in llm.notes["groq"]


def test_when_every_model_is_spent_it_stops_asking(monkeypatch):
    monkeypatch.setattr("greenorb_worker.llm.time.sleep", lambda s: pytest.fail("should not wait hours"))
    calls = []

    def handler(req):
        calls.append(_body(req)["model"])
        return httpx.Response(429, json=DAILY_429)

    llm = client(handler)
    with pytest.raises(LLMUnavailable):
        llm.chat_json("s", "u")
    assert len(calls) == 3  # each model once
    with pytest.raises(LLMUnavailable):
        llm.chat_json("s", "u")
    assert len(calls) == 3  # nothing sent while they rest
    assert llm._cooldown["groq"] - time.time() > 600


def test_check_does_not_sit_out_rate_limits(monkeypatch):
    monkeypatch.setattr("greenorb_worker.llm.time.sleep", lambda s: pytest.fail("check should not wait"))
    llm = client(lambda req: httpx.Response(429, headers={"retry-after": "8"}, json={"error": {"message": "slow down"}}))
    assert llm.check()["groq"].startswith("ok, but rate limited")


def test_retry_after_reads_headers_and_messages():
    from greenorb_worker.llm import retry_after

    assert retry_after({"retry-after": "7"}, "") == 7
    assert retry_after({}, "Please try again in 31m12.5s.") == 31 * 60 + 12.5
    assert retry_after({}, "Please retry in 38.2s.") == 38.2
    assert retry_after({}, "no hint") == 0


GEMINI_DAILY = [{"error": {"code": 429, "message": "You exceeded your current quota, please check your plan and billing details. "
                 "For more information on this error, head to: https://ai.google.dev/gemini-api/docs/rate-limits. To monitor your "
                 "current usage, head to: https://ai.dev/rate-limit.", "status": "RESOURCE_EXHAUSTED",
                 "details": [{"@type": "type.googleapis.com/google.rpc.QuotaFailure", "violations": [{
                     "quotaMetric": "generativelanguage.googleapis.com/generate_content_free_tier_requests",
                     "quotaId": "GenerateRequestsPerDayPerProjectPerModel-FreeTier", "quotaValue": "20"}]},
                     {"@type": "type.googleapis.com/google.rpc.RetryInfo", "retryDelay": "38s"}]}}]


def test_gemini_daily_quota_is_recognised_from_deep_in_the_error(monkeypatch):
    monkeypatch.setattr("greenorb_worker.llm.time.sleep", lambda s: pytest.fail("should not wait for a daily quota"))
    calls = []

    def handler(req):
        m = _body(req)["model"]
        calls.append(m)
        return httpx.Response(429, json=GEMINI_DAILY) if m == "gemini-3.8-flash" else httpx.Response(200, json=OK)

    s = Settings(database_url="unused", worker_id="t", embeddings_provider="none", llm_providers=["gemini"], gemini_api_key="k")
    llm = LLMClient(s, http=httpx.Client(transport=httpx.MockTransport(handler)))
    assert llm.chat_json("s", "u") == ({"ok": True}, "gemini")
    assert calls == ["gemini-3.8-flash", "gemini-3.6-flash"]


def test_retry_delay_field_is_read():
    import json

    from greenorb_worker.llm import retry_after

    assert retry_after({}, json.dumps(GEMINI_DAILY)) == 38
