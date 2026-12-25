"""Pluggable LLM client (OpenAI-compatible chat completions) + embeddings.

Mirrors Backend/src/services/llm.js so the API and the worker behave the same way.
"""
from __future__ import annotations

import json
import logging
import math
import re
import time
from dataclasses import dataclass, field

import httpx

from .config import Settings

log = logging.getLogger(__name__)
EMBED_DIM = 768


@dataclass
class Provider:
    name: str
    base_url: str
    api_key: str
    model: str
    # Models to move to when `model` is retired or overloaded, best first.
    fallbacks: list[str] = field(default_factory=list)
    send_json_mode: bool = True
    send_reasoning: bool = True


# Providers retire models every few months (Groq shut llama-3.3-70b-versatile in Aug 2026; Gemini
# 2.5 Flash now routes to Flash-Lite and is often overloaded). When a configured model is gone or
# busy, the client moves down these lists instead of failing every report.
FALLBACK_MODELS = {
    "groq": ["openai/gpt-oss-120b", "qwen/qwen3.8-27b", "openai/gpt-oss-20b"],
    "gemini": ["gemini-3.8-flash", "gemini-3.6-flash", "gemini-3.5-flash-lite", "gemini-2.5-flash-lite"],
}
_GONE = re.compile(r"model_not_found|decommission|does not exist|not found|no longer (?:available|supported)|unsupported model", re.I)


# Free plans cap requests and tokens per day for each model (Groq free: 100 requests and 200K tokens a
# day for gpt-oss-120b). A 429 that says so, or asks for a long wait, means "this model is spent for now".
_DAILY = re.compile(r"per\s*day|PerDay|\bRPD\b|\bTPD\b|daily", re.I)
_WAIT_TEXT = re.compile(r"(?:try again|retry) in\s+(?:(\d+)h)?\s*(?:(\d+)m(?!s))?\s*([\d.]+)?s?", re.I)
_RETRY_DELAY = re.compile(r'"retryDelay"\s*:\s*"([\d.]+)s"')


def retry_after(headers, text: str) -> float:
    """Seconds the server asks us to wait, from the retry-after header or the error text."""
    try:
        v = float(headers.get("retry-after") or 0)
    except (TypeError, ValueError):
        v = 0.0
    if not v and (m := _WAIT_TEXT.search(text or "")):
        h, mins, secs = m.groups()
        v = int(h or 0) * 3600 + int(mins or 0) * 60 + float(secs or 0)
    if not v and (m := _RETRY_DELAY.search(text or "")):
        v = float(m.group(1))
    return v


def is_reasoning_model(model: str) -> bool:
    """Models that think before answering: they accept reasoning_effort and need room for it."""
    m = model.lower()
    return "gpt-oss" in m or bool(re.match(r"(?:models/)?gemini-[3-9]", m)) or m.startswith(("o1", "o3", "o4", "gpt-5"))


class LLMUnavailable(RuntimeError):
    pass


def build_providers(s: Settings) -> list[Provider]:
    def make(name, base, key, model):
        return Provider(name, base, key, model, [m for m in FALLBACK_MODELS.get(name, []) if m != model])

    all_ = {
        "groq": s.groq_api_key and make("groq", "https://api.groq.com/openai/v1", s.groq_api_key, s.groq_model),
        "gemini": s.gemini_api_key
        and make("gemini", "https://generativelanguage.googleapis.com/v1beta/openai", s.gemini_api_key, s.gemini_model),
        "openai": s.openai_api_key and make("openai", s.openai_base_url.rstrip("/"), s.openai_api_key, s.openai_model),
        "ollama": s.ollama_base_url and make("ollama", s.ollama_base_url.rstrip("/") + "/v1", "ollama", s.ollama_model),
    }
    return [all_[n] for n in s.llm_providers if all_.get(n)]


def parse_json_loose(text: str) -> dict | None:
    """Parse model output that should be JSON: strips code fences, trims to the outer object,
    and repairs truncation by balancing brackets."""
    if not text:
        return None
    t = re.sub(r"^```(?:json)?\s*|\s*```$", "", text.strip(), flags=re.I)
    start = t.find("{")
    if start < 0:
        return None
    t = t[start:]
    try:
        return json.loads(t)
    except json.JSONDecodeError:
        pass
    end = t.rfind("}")
    if end > 0:
        try:
            return json.loads(t[: end + 1])
        except json.JSONDecodeError:
            pass
    # Repair a truncated payload: drop the trailing partial element, close open brackets.
    stack, in_str, esc, last_good = [], False, False, 0
    for i, ch in enumerate(t):
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch in "{[":
            stack.append("}" if ch == "{" else "]")
        elif ch in "}]":
            if stack:
                stack.pop()
            last_good = i + 1
        elif ch == ",":
            last_good = i
    candidate = t[:last_good].rstrip().rstrip(",")
    closers, in_str, esc = [], False, False
    for ch in candidate:
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch in "{[":
            closers.append("}" if ch == "{" else "]")
        elif ch in "}]" and closers:
            closers.pop()
    try:
        return json.loads(candidate + "".join(reversed(closers)))
    except json.JSONDecodeError:
        return None


class LLMClient:
    def __init__(self, settings: Settings, http: httpx.Client | None = None):
        self.s = settings
        self.providers = build_providers(settings)
        self.http = http or httpx.Client(timeout=settings.llm_timeout_s)
        self._cooldown: dict[str, float] = {}
        self._auth_failed: set[str] = set()  # keys rejected or no usable model: never wait for these
        self.notes: dict[str, str] = {}  # provider -> what changed (e.g. a model switch), for the log
        self._resting: dict[tuple[str, str], float] = {}  # (provider, model) -> time its allowance is back

    @property
    def configured(self) -> bool:
        return bool(self.providers)

    def _post(self, url: str, body: dict, headers: dict) -> httpx.Response:
        return self.http.post(url, json=body, headers={"content-type": "application/json", **headers})

    def _switch_model(self, p: Provider, why: str) -> bool:
        """Move p to its next usable fallback model. Returns False when there is none."""
        now = time.time()
        pick = next((i for i, m in enumerate(p.fallbacks) if self._resting.get((p.name, m), 0) <= now), None)
        if pick is None:
            return False
        old, p.model = p.model, p.fallbacks.pop(pick)
        if why != "gone":
            p.fallbacks.append(old)  # overloaded or spent for today, not retired: it can come back later
        reason = {"gone": "retired", "busy": "overloaded", "spent": "out of free requests for now"}[why]
        note = f"{old} is {reason}; using {p.model}"
        self.notes[p.name] = note
        log.warning("%s: %s", p.name, note)
        return True

    def _rest_until(self, p: Provider) -> float:
        """When every model of p is spent, the time the first one is back; else 0."""
        times = [self._resting.get((p.name, m), 0) for m in [p.model, *p.fallbacks]]
        return min(times) if times and min(times) > time.time() else 0.0

    def _complete(self, p: Provider, messages: list[dict], max_tokens: int, json_mode: bool, patient: bool = True) -> tuple[int, str]:
        """One chat completion on one provider, handling retired models, overload and rate limits.

        Returns (0, content) on success, else (HTTP status or -1, error text)."""
        busy = 0
        use_json, use_reasoning = json_mode and p.send_json_mode, p.send_reasoning
        for _ in range(8):
            if self._resting.get((p.name, p.model), 0) > time.time() and not self._switch_model(p, "spent"):
                return 429, f"every {p.name} model is out of free requests for now"
            body = {"model": p.model, "messages": messages, "temperature": 0, "max_tokens": max_tokens}
            if is_reasoning_model(p.model):
                body["max_tokens"] = max_tokens + 1024  # thinking tokens count against the limit (low effort needs a few hundred)
                if use_reasoning:
                    body["reasoning_effort"] = "low"
            if use_json:
                body["response_format"] = {"type": "json_object"}
            try:
                r = self._post(f"{p.base_url}/chat/completions", body, {"authorization": f"Bearer {p.api_key}"})
            except httpx.HTTPError as exc:
                # A model that takes over a minute to answer is overloaded: its lighter sibling usually is not.
                if isinstance(exc, httpx.ReadTimeout) and patient and self._switch_model(p, "busy"):
                    continue
                return -1, f"unreachable ({type(exc).__name__})"
            code, full = r.status_code, r.text
            text = full[:300]
            if code < 400:
                try:
                    return 0, r.json()["choices"][0]["message"]["content"] or ""
                except (KeyError, IndexError, ValueError, TypeError) as exc:
                    return 502, f"malformed response ({exc})"
            if code in (401, 403):
                return code, text
            if code == 404 or (code == 400 and _GONE.search(text) and "model" in text.lower()):
                if self._switch_model(p, "gone"):
                    continue
                return 404, f"model {p.model} is retired and no replacement is available: {text}"
            if code == 400 and ("reasoning_effort" in body or "response_format" in body):
                # Drop the optional extras one at a time; remember it only when the error names it.
                low = text.lower()
                if "reasoning_effort" in body and ("reasoning" in low or "response_format" not in body):
                    use_reasoning = False
                    p.send_reasoning = p.send_reasoning and "reasoning" not in low
                else:
                    use_json = False  # the prompt still asks for JSON
                    p.send_json_mode = p.send_json_mode and "response_format" not in low
                continue
            if code == 429 or code >= 500:
                # Read the whole body: Gemini puts the quota name ("...PerDay...") and retry delay deep inside it.
                wait = retry_after(r.headers, full)
                if code == 429 and (_DAILY.search(full) or wait > 120):
                    # This model's allowance is used up for a while: rest it and use the next model.
                    self._resting[(p.name, p.model)] = time.time() + max(wait, 600)
                    if self._switch_model(p, "spent"):
                        busy = 0
                        continue
                    return 429, text
                busy += 1
                if patient and busy <= 2:
                    wait = min(30.0, wait or 8.0 * busy)
                    log.info("%s %s (HTTP %s), retrying in %.0fs", p.name, "rate limited" if code == 429 else "busy", code, wait)
                    time.sleep(wait)
                    continue
                if code >= 500 and self._switch_model(p, "busy"):
                    busy = 0
                    continue
            return code, text
        return 599, "gave up after repeated retries"

    def check(self) -> dict[str, str]:
        """Try each provider once with a tiny request: {"groq": "ok" | "key rejected (HTTP 401)" | ...}."""
        out = {}
        for p in self.providers:
            first = p.model
            code, text = self._complete(p, [{"role": "user", "content": "Reply with {}"}], 5, json_mode=False, patient=False)
            moved = f" (switched from {first}: {self.notes.get(p.name, 'unavailable')})" if p.model != first else ""
            if code == 0:
                out[p.name] = f"ok, model {p.model}{moved}"
            elif code in (401, 403):
                self._auth_failed.add(p.name)
                self._cooldown[p.name] = time.time() + 3600
                out[p.name] = self.notes[p.name] = f"key rejected (HTTP {code})"
            elif code == 404:
                self._auth_failed.add(p.name)
                out[p.name] = self.notes[p.name] = f"model {first} retired; set {p.name.upper()}_MODEL in worker\\.env"
            elif code == 429:
                out[p.name] = f"ok, but rate limited right now (model {p.model})"
            elif code == -1:
                out[p.name] = text
            else:
                out[p.name] = f"error (HTTP {code}){moved}"
        return out

    def chat_json(self, system: str, user: str, *, max_tokens: int = 2048) -> tuple[dict | None, str]:
        """Return (parsed JSON or None, provider name). Raises LLMUnavailable if every provider fails.

        When every working provider is only briefly rate limited, wait for the first to come back
        instead of giving up: a report read without the LLM loses figures written in prose."""
        if not self.providers:
            raise LLMUnavailable("no LLM provider configured")
        for _ in range(3):
            usable = [p for p in self.providers if p.name not in self._auth_failed]
            if not usable:
                break
            soonest = min(self._cooldown.get(p.name, 0) for p in usable)
            wait = soonest - time.time()
            if wait <= 0:
                break
            if wait > 90:
                break
            log.info("All LLM providers are rate limited; waiting %.0fs", wait)
            time.sleep(wait + 0.5)
        return self._chat_once(system, user, max_tokens=max_tokens)

    def _chat_once(self, system: str, user: str, *, max_tokens: int) -> tuple[dict | None, str]:
        errors = []
        messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]
        for p in self.providers:
            if p.name in self._auth_failed:
                errors.append(f"{p.name}: off ({self.notes.get(p.name, 'key rejected')})")
                continue
            if self._cooldown.get(p.name, 0) > time.time():
                continue
            code, text = self._complete(p, messages, max_tokens, json_mode=True)
            if code == 0:
                parsed = parse_json_loose(text)
                if parsed is None:
                    errors.append(f"{p.name}: response was not JSON")
                    continue
                return parsed, p.name
            errors.append(f"{p.name}: HTTP {code} {text[:160]}" if code > 0 else f"{p.name}: {text}")
            if code in (401, 403, 404):
                self._auth_failed.add(p.name)  # wrong key or no model left: waiting will not help
                self.notes[p.name] = "key rejected" if code != 404 else f"no working model; set {p.name.upper()}_MODEL"
            self._cooldown[p.name] = max(self._rest_until(p), time.time() + (600 if code in (401, 403, 404) else 60))
        raise LLMUnavailable("; ".join(errors) or "all providers cooling down")

    # ── embeddings ──────────────────────────────────────────────────────────
    @property
    def embeddings_provider(self) -> str:
        return self.s.embeddings_provider

    def embed(self, texts: list[str], task_type: str = "RETRIEVAL_DOCUMENT") -> list[list[float]] | None:
        if not texts or self.s.embeddings_provider == "none":
            return None
        prov = self.s.embeddings_provider
        if prov == "gemini":
            model = self.s.gemini_embed_model
            r = self._post(
                f"https://generativelanguage.googleapis.com/v1beta/models/{model}:batchEmbedContents",
                {
                    "requests": [
                        {"model": f"models/{model}", "content": {"parts": [{"text": t}]}, "taskType": task_type, "outputDimensionality": EMBED_DIM}
                        for t in texts
                    ]
                },
                {"x-goog-api-key": self.s.gemini_api_key},
            )
            r.raise_for_status()
            vecs = [e["values"] for e in r.json()["embeddings"]]
        elif prov == "openai":
            r = self._post(
                f"{self.s.openai_base_url.rstrip('/')}/embeddings",
                {"model": self.s.openai_embed_model, "input": texts, "dimensions": EMBED_DIM},
                {"authorization": f"Bearer {self.s.openai_api_key}"},
            )
            r.raise_for_status()
            vecs = [d["embedding"] for d in r.json()["data"]]
        elif prov == "ollama":
            r = self._post(f"{self.s.ollama_base_url.rstrip('/')}/api/embed", {"model": self.s.ollama_embed_model, "input": texts}, {})
            r.raise_for_status()
            vecs = r.json()["embeddings"]
        else:
            return None
        out = []
        for v in vecs:
            if len(v) != EMBED_DIM:
                raise ValueError(f"{prov} returned {len(v)}-dim embeddings; GreenOrb stores {EMBED_DIM}")
            n = math.sqrt(sum(x * x for x in v)) or 1.0
            out.append([x / n for x in v])
        return out
