/**
 * Pluggable LLM client. Every chat provider speaks the OpenAI-compatible
 * /chat/completions protocol (Groq, Gemini's OpenAI endpoint, OpenAI, Ollama),
 * so switching providers is configuration only. Providers are tried in order;
 * a provider that fails is skipped for a cool-down period.
 */
export const EMBED_DIM = 768;

// Providers retire models every few months (Groq shut llama-3.3-70b-versatile in Aug 2026; Gemini
// 2.5 Flash now routes to Flash-Lite and is often overloaded). When a configured model is gone or
// busy, the client moves down these lists instead of failing. Mirrors worker/greenorb_worker/llm.py.
export const FALLBACK_MODELS = {
  groq: ['openai/gpt-oss-120b', 'qwen/qwen3.8-27b', 'openai/gpt-oss-20b'],
  gemini: ['gemini-3.8-flash', 'gemini-3.6-flash', 'gemini-3.5-flash-lite', 'gemini-2.5-flash-lite'],
};
const GONE = /model_not_found|decommission|does not exist|not found|no longer (?:available|supported)|unsupported model/i;

export function isReasoningModel(model) {
  const m = String(model).toLowerCase();
  return m.includes('gpt-oss') || /^(?:models\/)?gemini-[3-9]/.test(m) || /^(o1|o3|o4|gpt-5)/.test(m);
}

function buildProviders(c) {
  const make = (p) => p && { ...p, fallbacks: (FALLBACK_MODELS[p.name] || []).filter((m) => m !== p.model), sendJson: true, sendReasoning: true };
  const all = {
    groq: c.GROQ_API_KEY && { name: 'groq', baseUrl: 'https://api.groq.com/openai/v1', apiKey: c.GROQ_API_KEY, model: c.GROQ_MODEL },
    gemini: c.GEMINI_API_KEY && {
      name: 'gemini',
      baseUrl: 'https://generativelanguage.googleapis.com/v1beta/openai',
      apiKey: c.GEMINI_API_KEY,
      model: c.GEMINI_MODEL,
    },
    openai: c.OPENAI_API_KEY && { name: 'openai', baseUrl: c.OPENAI_BASE_URL.replace(/\/$/, ''), apiKey: c.OPENAI_API_KEY, model: c.OPENAI_MODEL },
    ollama: c.OLLAMA_BASE_URL && {
      name: 'ollama',
      baseUrl: `${c.OLLAMA_BASE_URL.replace(/\/$/, '')}/v1`,
      apiKey: 'ollama',
      model: c.OLLAMA_MODEL,
    },
  };
  return c.LLM_PROVIDERS.map((n) => make(all[n])).filter(Boolean);
}

class ProviderError extends Error {
  constructor(provider, status, message) {
    super(`${provider}: ${message}`);
    this.status = status;
  }
}

export function normalize(vec) {
  const n = Math.sqrt(vec.reduce((s, x) => s + x * x, 0)) || 1;
  return vec.map((x) => x / n);
}

export function createLlm(config, { fetchImpl = globalThis.fetch, retryScale = 1 } = {}) {
  const providers = buildProviders(config);
  const cooldownUntil = new Map();
  const timeoutMs = config.LLM_TIMEOUT_MS;

  async function post(url, body, headers) {
    const ctrl = new AbortController();
    const t = setTimeout(() => ctrl.abort(), timeoutMs);
    try {
      const res = await fetchImpl(url, {
        method: 'POST',
        headers: { 'content-type': 'application/json', ...headers },
        body: JSON.stringify(body),
        signal: ctrl.signal,
      });
      const text = await res.text();
      let data = null;
      try {
        data = text ? JSON.parse(text) : null;
      } catch {
        data = null;
      }
      return { status: res.status, ok: res.ok, data, text, headers: res.headers };
    } finally {
      clearTimeout(t);
    }
  }

  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

  function switchModel(p, why) {
    if (!p.fallbacks.length) return false;
    const old = p.model;
    p.model = p.fallbacks.shift();
    if (why === 'busy') p.fallbacks.push(old); // overloaded, not gone: it can come back later
    console.warn(`[llm] ${p.name}: ${old} is ${why === 'gone' ? 'retired' : 'overloaded'}; using ${p.model}`);
    return true;
  }

  async function callChat(p, { system, user, json, maxTokens, temperature }) {
    const messages = [
      { role: 'system', content: system },
      { role: 'user', content: user },
    ];
    let useJson = json && p.sendJson;
    let useReasoning = p.sendReasoning;
    let busy = 0;
    for (let i = 0; i < 8; i++) {
      const body = { model: p.model, messages, temperature, max_tokens: maxTokens };
      if (isReasoningModel(p.model)) {
        body.max_tokens = maxTokens + 2048; // thinking tokens count against the limit
        if (useReasoning) body.reasoning_effort = 'low';
      }
      if (useJson) body.response_format = { type: 'json_object' };
      const r = await post(`${p.baseUrl}/chat/completions`, body, { authorization: `Bearer ${p.apiKey}` });
      if (r.ok) {
        const text = r.data?.choices?.[0]?.message?.content;
        if (typeof text !== 'string' || !text.trim()) throw new ProviderError(p.name, 502, 'empty completion');
        return text;
      }
      const msg = r.data?.error?.message || r.text?.slice(0, 200) || `HTTP ${r.status}`;
      const raw = `${msg} ${r.text || ''}`;
      if (r.status === 401 || r.status === 403) throw new ProviderError(p.name, r.status, msg);
      if (r.status === 404 || (r.status === 400 && GONE.test(raw) && /model/i.test(raw))) {
        if (switchModel(p, 'gone')) continue;
        throw new ProviderError(p.name, 404, `model ${p.model} is retired: ${msg}`);
      }
      if (r.status === 400 && (body.reasoning_effort || body.response_format)) {
        // Drop the optional extras one at a time; remember it only when the error names it.
        if (body.reasoning_effort && (/reasoning/i.test(raw) || !body.response_format)) {
          useReasoning = false;
          if (/reasoning/i.test(raw)) p.sendReasoning = false;
        } else {
          useJson = false; // the prompt still asks for JSON
          if (/response_format/i.test(raw)) p.sendJson = false;
        }
        continue;
      }
      if (r.status === 429 || r.status >= 500) {
        busy += 1;
        if (busy <= 2) {
          const after = Number(r.headers?.get?.('retry-after')) || 0;
          await sleep(Math.min(30, after || 4 * busy) * 1000 * retryScale);
          continue;
        }
        if (r.status >= 500 && switchModel(p, 'busy')) {
          busy = 0;
          continue;
        }
      }
      throw new ProviderError(p.name, r.status, msg);
    }
    throw new ProviderError(p.name, 599, 'gave up after repeated retries');
  }

  async function chat({ system, user, json = false, maxTokens = 1024, temperature = 0 }) {
    if (!providers.length) throw new Error('No LLM provider configured (set GROQ_API_KEY, GEMINI_API_KEY, OPENAI_API_KEY or OLLAMA_BASE_URL).');
    const errors = [];
    for (const p of providers) {
      if ((cooldownUntil.get(p.name) || 0) > Date.now()) continue;
      const started = Date.now();
      try {
        const text = await callChat(p, { system, user, json, maxTokens, temperature });
        return { text, provider: p.name, model: p.model, latencyMs: Date.now() - started };
      } catch (err) {
        errors.push(err.message);
        const dead = err.status === 401 || err.status === 403 || err.status === 404;
        cooldownUntil.set(p.name, Date.now() + (dead ? 10 * 60_000 : 60_000));
        console.warn(`[llm] ${err.message}`);
      }
    }
    throw new Error(`All LLM providers failed: ${errors.join(' | ') || 'all providers cooling down'}`);
  }

  const embeddingsProvider = config.EMBEDDINGS_PROVIDER;

  async function embed(texts, { taskType = 'RETRIEVAL_QUERY' } = {}) {
    if (!texts.length || embeddingsProvider === 'none') return null;
    if (embeddingsProvider === 'gemini') {
      const model = config.GEMINI_EMBED_MODEL;
      const r = await post(
        `https://generativelanguage.googleapis.com/v1beta/models/${model}:batchEmbedContents`,
        {
          requests: texts.map((t) => ({
            model: `models/${model}`,
            content: { parts: [{ text: t }] },
            taskType,
            outputDimensionality: EMBED_DIM,
          })),
        },
        { 'x-goog-api-key': config.GEMINI_API_KEY },
      );
      if (!r.ok) throw new Error(`gemini embeddings: ${r.data?.error?.message || r.status}`);
      return r.data.embeddings.map((e) => normalize(e.values));
    }
    if (embeddingsProvider === 'openai') {
      const r = await post(
        `${config.OPENAI_BASE_URL.replace(/\/$/, '')}/embeddings`,
        { model: config.OPENAI_EMBED_MODEL, input: texts, dimensions: EMBED_DIM },
        { authorization: `Bearer ${config.OPENAI_API_KEY}` },
      );
      if (!r.ok) throw new Error(`openai embeddings: ${r.data?.error?.message || r.status}`);
      return r.data.data.map((d) => normalize(d.embedding));
    }
    if (embeddingsProvider === 'ollama') {
      const r = await post(`${config.OLLAMA_BASE_URL.replace(/\/$/, '')}/api/embed`, { model: config.OLLAMA_EMBED_MODEL, input: texts });
      if (!r.ok) throw new Error(`ollama embeddings: ${r.data?.error || r.status}`);
      return r.data.embeddings.map((e) => normalize(e));
    }
    return null;
  }

  return {
    get providers() {
      return providers.map((p) => ({ name: p.name, model: p.model })); // current model, after any fallback
    },
    configured: providers.length > 0,
    embeddingsProvider,
    chat,
    embed,
  };
}
