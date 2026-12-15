/** Unit tests for the LLM client: retired models, overload and optional request fields. No database needed. */
import { describe, expect, it, vi } from 'vitest';
import { loadConfig } from '../src/config.js';
import { createLlm, isReasoningModel, retryAfter } from '../src/services/llm.js';

const OK = (content = '{"ok":true}') => new Response(JSON.stringify({ choices: [{ message: { content } }] }), { status: 200 });
const ERR = (status, message) => new Response(JSON.stringify({ error: { message } }), { status });
const cfg = (env) => loadConfig({ DATABASE_URL: 'postgres://x@localhost/x', NODE_ENV: 'test', ...env });

function fake(handler) {
  const bodies = [];
  const fetchImpl = async (_url, init) => {
    const body = JSON.parse(init.body);
    bodies.push(body);
    return handler(body);
  };
  return { bodies, fetchImpl };
}

describe('llm client', () => {
  vi.spyOn(console, 'warn').mockImplementation(() => {});

  it('defaults to models that are still served', () => {
    const c = cfg({ GROQ_API_KEY: 'k', GEMINI_API_KEY: 'k' });
    expect(c.GROQ_MODEL).toBe('openai/gpt-oss-120b');
    expect(c.GEMINI_MODEL).toBe('gemini-3.8-flash');
  });

  it('moves off a retired model and asks for low reasoning effort', async () => {
    const { bodies, fetchImpl } = fake((b) =>
      b.model === 'llama-3.3-70b-versatile' ? ERR(404, 'The model `llama-3.3-70b-versatile` does not exist') : OK('hi'),
    );
    const llm = createLlm(cfg({ GROQ_API_KEY: 'k', GROQ_MODEL: 'llama-3.3-70b-versatile', LLM_PROVIDERS: 'groq' }), { fetchImpl });
    const r = await llm.chat({ system: 's', user: 'u' });
    expect(r.text).toBe('hi');
    expect(r.model).toBe('openai/gpt-oss-120b');
    expect(bodies[1].reasoning_effort).toBe('low');
    expect(llm.providers[0].model).toBe('openai/gpt-oss-120b');
  });

  it('retries a busy model, then tries the next one', async () => {
    const { bodies, fetchImpl } = fake((b) => (b.model === 'gemini-3.8-flash' ? ERR(503, 'high demand') : OK()));
    const llm = createLlm(cfg({ GEMINI_API_KEY: 'k', LLM_PROVIDERS: 'gemini' }), { fetchImpl, retryScale: 0 });
    const r = await llm.chat({ system: 's', user: 'u', json: true });
    expect(r.model).toBe('gemini-3.6-flash');
    expect(bodies.map((b) => b.model)).toEqual(['gemini-3.8-flash', 'gemini-3.8-flash', 'gemini-3.8-flash', 'gemini-3.6-flash']);
  });

  it('drops reasoning_effort when the server rejects it', async () => {
    const { bodies, fetchImpl } = fake((b) => (b.reasoning_effort ? ERR(400, 'unsupported parameter: reasoning_effort') : OK()));
    const llm = createLlm(cfg({ GROQ_API_KEY: 'k', LLM_PROVIDERS: 'groq' }), { fetchImpl });
    await llm.chat({ system: 's', user: 'u', json: true });
    expect(bodies.at(-1).reasoning_effort).toBeUndefined();
    expect(bodies.at(-1).response_format).toEqual({ type: 'json_object' });
  });

  it('hands over to the next model when one is out of daily requests', async () => {
    const daily = 'Rate limit reached for model `openai/gpt-oss-120b` on requests per day (RPD): Limit 100, Used 100. Please try again in 12m3s.';
    const { bodies, fetchImpl } = fake((b) => (b.model === 'openai/gpt-oss-120b' ? ERR(429, daily) : OK('fine')));
    const llm = createLlm(cfg({ GROQ_API_KEY: 'k', LLM_PROVIDERS: 'groq' }), { fetchImpl, retryScale: 0 });
    expect((await llm.chat({ system: 's', user: 'u' })).model).toBe('qwen/qwen3.8-27b');
    await llm.chat({ system: 's', user: 'u' });
    expect(bodies.map((b) => b.model)).toEqual(['openai/gpt-oss-120b', 'qwen/qwen3.8-27b', 'qwen/qwen3.8-27b']);
    expect(retryAfter(new Headers(), daily)).toBe(12 * 60 + 3);
  });

  it('knows which models think first', () => {
    expect(isReasoningModel('openai/gpt-oss-20b')).toBe(true);
    expect(isReasoningModel('gemini-3.6-flash')).toBe(true);
    expect(isReasoningModel('gemini-2.5-flash-lite')).toBe(false);
  });
});
