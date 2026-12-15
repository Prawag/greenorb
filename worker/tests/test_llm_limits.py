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
