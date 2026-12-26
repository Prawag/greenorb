/**
 * Attacks on the API: a made-up visitor address, calling past the website, guessing the reviewer token,
 * copying the database a page at a time, reading what we hold back, and a stand-in for the database server.
 * The database tests use a schema of their own rows and need TEST_DATABASE_URL.
 */
import { execFileSync } from 'node:child_process';
import { mkdtempSync, readFileSync } from 'node:fs';
import { createServer } from 'node:net';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { TLSSocket, createSecureContext } from 'node:tls';
import request from 'supertest';
import { afterAll, beforeAll, describe, expect, it } from 'vitest';
import { createApp } from '../src/app.js';
import { cacheKey, microCache } from '../src/cache.js';
import { loadConfig } from '../src/config.js';
import { createDb, sslOption, withoutSsl } from '../src/db.js';
import { isAdmin } from '../src/http.js';
import { migrate } from '../src/migrate.js';
import { connectionAddress, issueSession, sessionValid, visitorAddress, weakToken } from '../src/security.js';
import { createLlm } from '../src/services/llm.js';
import { checked } from './helpers.js';

const url = checked(process.env.TEST_DATABASE_URL);
const TOKEN = 'a-long-reviewer-token-0123456789abcdef';
const SECRET = 'the-secret-our-website-adds-0123456789';
const auth = { authorization: `Bearer ${TOKEN}` };
const base = { DATABASE_URL: url || 'postgresql://x@localhost/x', ADMIN_TOKEN: TOKEN, NODE_ENV: 'test', CACHE_TTL_MS: '0' };

const req = (method, headers = {}, ip = '203.0.113.9') => ({ method, ip, get: (h) => headers[h.toLowerCase()] });

describe('who is asking', () => {
  const open = loadConfig({ ...base });
  const guarded = loadConfig({ ...base, ORIGIN_SECRET: SECRET });
  const render = loadConfig({ ...base, BEHIND_CLOUDFLARE: 'true', ORIGIN_SECRET: SECRET });

  it('believes a visitor header only from our own website once the secret is set', () => {
    const faked = { 'x-vercel-forwarded-for': '198.51.100.7' };
    expect(visitorAddress(req('GET', faked), guarded)).toBe('203.0.113.9');
    expect(visitorAddress(req('GET', { ...faked, 'x-greenorb-origin': 'wrong' }), guarded)).toBe('203.0.113.9');
    expect(visitorAddress(req('GET', { ...faked, 'x-greenorb-origin': SECRET }), guarded)).toBe('198.51.100.7');
    expect(visitorAddress(req('POST', { ...faked, 'x-greenorb-origin': SECRET }), guarded)).toBe('198.51.100.7');
    // Without the secret, reads are still counted per visitor (limits() caps the connection as well) and writes never are.
    expect(visitorAddress(req('GET', faked), open)).toBe('198.51.100.7');
    expect(visitorAddress(req('POST', faked), open)).toBe('203.0.113.9');
  });
  it('counts callers by their own address behind Cloudflare, not by one of Cloudflare’s', () => {
    expect(connectionAddress(req('GET', { 'cf-connecting-ip': '192.0.2.44' }), render)).toBe('192.0.2.44');
    expect(connectionAddress(req('GET', { 'cf-connecting-ip': '192.0.2.44' }), guarded)).toBe('203.0.113.9');
  });
  it('turns that on by itself on Render', () => {
    expect(loadConfig({ ...base, BEHIND_CLOUDFLARE: 'true' }).BEHIND_CLOUDFLARE).toBe(true);
    expect(loadConfig({ ...base }).BEHIND_CLOUDFLARE).toBe(process.env.RENDER === 'true');
  });
});

describe('reviewer sessions', () => {
  const config = loadConfig({ ...base });
  const as = (token) => isAdmin(req('GET', { authorization: `Bearer ${token}` }), config);

  it('stands in for the token, without containing it, until it expires', () => {
    const now = Date.now();
    const { session, expires_at: until } = issueSession(config, now);
    expect(as(session)).toBe(true);
    expect(session).not.toContain(TOKEN);
    expect(Buffer.from(session.split('.')[1], 'base64url').toString()).not.toContain(TOKEN);
    expect(sessionValid(session, config, Date.parse(until) - 1000)).toBe(true);
    expect(sessionValid(session, config, Date.parse(until) + 1)).toBe(false);
  });
  it('cannot be forged, stretched or kept after the token changes', () => {
    const { session } = issueSession(config);
    const [, body, sig] = session.split('.');
    const longer = Buffer.from(JSON.stringify({ exp: Date.now() + 1e12, n: 'x' })).toString('base64url');
    for (const bad of [`gs1.${longer}.${sig}`, `gs1.${body}.${sig.slice(0, -2)}xx`, `gs1.${body}.`, `gs1.${body}`, 'gs1..', `gs1.${body}.${sig}.x`, `gs1.${longer}.`]) expect(as(bad)).toBe(false);
    expect(sessionValid(session, loadConfig({ ...base, ADMIN_TOKEN: 'another-long-reviewer-token-0123456789' }))).toBe(false);
    expect(sessionValid(session, loadConfig({ ...base, ADMIN_TOKEN: '' }))).toBe(false);
  });
  it('warns about a token that can be guessed', () => {
    expect(weakToken('greenorb123')).toBe(true);
    expect(weakToken('a'.repeat(40))).toBe(true);
    expect(weakToken('9f2c4e81b7d05a63c1e8f4027b9d6a35')).toBe(false);
    expect(weakToken('')).toBe(false); // no token at all has its own warning
  });
});

describe('the database connection', () => {
  it('checks the server’s certificate everywhere but on this machine', () => {
    const neon = 'postgresql://u:p@ep-x-pooler.us-east-2.aws.neon.tech/db?sslmode=require&channel_binding=require';
    expect(sslOption(neon)).toEqual({ rejectUnauthorized: true });
    expect(sslOption('postgresql://u:p@db.example.com/x')).toEqual({ rejectUnauthorized: true });
    expect(sslOption('postgresql://u:p@db.example.com/x', 'require', 'PEM')).toEqual({ rejectUnauthorized: true, ca: 'PEM' });
    expect(sslOption('postgresql://u:p@localhost:5432/x')).toBe(false);
    expect(sslOption('postgresql://u:p@db.example.com/x', 'no-verify')).toEqual({ rejectUnauthorized: false });
    expect(sslOption('postgresql://u:p@db.example.com/x', 'disable')).toBe(false);
    // node-postgres would let the address switch the check off again, so its ssl settings are taken out.
    expect(withoutSsl(neon)).toBe('postgresql://u:p@ep-x-pooler.us-east-2.aws.neon.tech/db?channel_binding=require');
    expect(withoutSsl('postgresql://u:p%40ss%2F1@h/db?sslmode=no-verify&application_name=api')).toBe('postgresql://u:p%40ss%2F1@h/db?application_name=api');
  });

  it('refuses a stand-in for the database server and never sends it the password', async () => {
    const dir = mkdtempSync(join(tmpdir(), 'go-tls-'));
    execFileSync('openssl', ['req', '-x509', '-newkey', 'rsa:2048', '-nodes', '-days', '1', '-subj', '/CN=localhost', '-addext', 'subjectAltName=DNS:localhost', '-keyout', join(dir, 'k.pem'), '-out', join(dir, 'c.pem')], { stdio: 'ignore' });
    const secureContext = createSecureContext({ key: readFileSync(join(dir, 'k.pem')), cert: readFileSync(join(dir, 'c.pem')) });
    const seen = [];
    const server = createServer((raw) => {
      raw.on('error', () => {});
      raw.once('data', () => { // the SSLRequest message: say yes, then speak TLS with our own certificate
        raw.write('S');
        const tls = new TLSSocket(raw, { isServer: true, secureContext });
        let n = 0;
        tls.on('error', () => {});
        tls.on('data', (d) => {
          seen.push(d.toString('latin1'));
          n += 1;
          if (n === 1) tls.write(Buffer.from([0x52, 0, 0, 0, 8, 0, 0, 0, 3])); // "send me the password in clear"
          else tls.destroy();
        });
      });
    });
    await new Promise((ok) => server.listen(0, '127.0.0.1', ok));
    const target = `postgresql://greenorb:hunter2-secret@localhost:${server.address().port}/x`;
    const attempt = async (mode, address = target) => {
      const db = createDb(loadConfig({ ...base, DATABASE_URL: address, DATABASE_SSL: mode }));
      const err = await Promise.race([db.query('SELECT 1').catch((e) => e), new Promise((ok) => setTimeout(() => ok(null), 700))]);
      db.close().catch(() => {});
      return err;
    };
    // First that the trap works: without the check, the password arrives.
    await attempt('no-verify');
    expect(seen.join('')).toContain('hunter2-secret');
    seen.length = 0;
    expect(String((await attempt('require'))?.message)).toMatch(/self.signed certificate/i);
    expect(String((await attempt('require', `${target}?sslmode=no-verify`.replace('no-verify', 'require')))?.message)).toMatch(/self.signed certificate/i);
    expect(seen.join('')).not.toContain('hunter2-secret');
    server.close();
  });
});

describe('kept answers', () => {
  const call = (mw, path, query = {}, headers = {}) =>
    new Promise((ok) => {
      const res = {
        statusCode: 200, sent: {}, on() {}, get: () => 'public', set() {},
        send(t) { ok(JSON.parse(t)); }, json(b) { ok(b); },
      };
      mw({ method: 'GET', path, query, get: (h) => headers[h] }, res, () => mw.route(res));
    });

  it('asks the database once for identical questions, whatever is added to the address', async () => {
    let asked = 0;
    const mw = microCache({ ttlMs: 60_000 });
    mw.route = (res) => { asked += 1; const n = asked; setTimeout(() => res.json({ n }), 5); };
    const burst = await Promise.all(Array.from({ length: 40 }, (_, i) => call(mw, '/stats', { x: String(i) })));
    expect(asked).toBe(1);
    expect(burst.every((b) => b.n === 1)).toBe(true);
    await call(mw, '/stats', { bust: 'z' });
    expect(asked).toBe(1);
    await call(mw, '/companies', { page: '1', sort: 'name' });
    await call(mw, '/companies', { sort: 'name', page: '1' });
    expect(asked).toBe(2);
    await call(mw, '/companies', { sort: 'name', page: '2' });
    expect(asked).toBe(3);
    await call(mw, '/stats', {}, { authorization: 'Bearer x' }); // a reviewer is never given a kept answer
    expect(asked).toBe(4);
    mw.clear();
    await call(mw, '/stats');
    expect(asked).toBe(5);
  });
  it('does not keep failures or let the store grow without end', async () => {
    const mw = microCache({ ttlMs: 60_000, maxChars: 2000 });
    mw.route = (res) => { res.statusCode = 500; res.json({ error: 'x' }); };
    await call(mw, '/stats');
    expect(mw.size().entries).toBe(0);
    mw.route = (res) => res.json({ text: 'y'.repeat(150) });
    for (let i = 0; i < 100; i += 1) await call(mw, `/companies/c${i}`);
    expect(mw.size().chars).toBeLessThanOrEqual(2000);
  });
  it('knows every parameter the routes read', () => {
    const files = ['companies', 'reports', 'flags', 'misc', 'ingest'].map((f) => readFileSync(new URL(`../src/routes/${f}.js`, import.meta.url), 'utf8')).join('\n');
    // Each schema given to parse(…, req.query): the keys of the objects right before it.
    const names = new Set();
    for (const at of files.matchAll(/req\.query,?\s*\)/g)) {
      const before = files.slice(0, at.index);
      const schema = before.slice(before.lastIndexOf('parse('));
      for (const k of schema.matchAll(/([a-z_]+): z\s*\./g)) names.add(k[1]);
    }
    for (const k of files.matchAll(/const (?:listQuery|query) = [\s\S]*?\}\);/g)) for (const x of k[0].matchAll(/([a-z_]+): z\./g)) names.add(x[1]);
    names.add('page').add('limit');
    expect(names.size).toBeGreaterThan(12);
    for (const n of names) expect(cacheKey({ path: '/x', query: { [n]: '1' } }), n).toContain(`${n}=`);
  });
});

describe.skipIf(!url)('attacks on a running API (Postgres)', () => {
  let db;
  const start = (extra = {}) => {
    const config = loadConfig({ ...base, ...extra });
    return createApp({ db, config, llm: createLlm(config), features: { vector: false } });
  };
  const HELD = 987654321;
  const REJECTED = 876543219;
  let report;

  beforeAll(async () => {
    db = createDb(loadConfig({ ...base }));
    await migrate(db, { log: () => {} });
    await db.query(`DELETE FROM esg.companies WHERE slug LIKE 'sec-%'`);
    for (let i = 0; i < 6; i += 1) await db.query(`INSERT INTO esg.companies (slug, name, sector) VALUES ($1, $2, 'Security testing')`, [`sec-${i}`, `Sec Company ${i}`]);
    const c = await db.one(`SELECT id FROM esg.companies WHERE slug = 'sec-0'`);
    report = await db.one(
      `INSERT INTO esg.reports (company_id, source_type, status, fiscal_year, file_name, error, provenance, stats)
       VALUES ($1, 'local', 'processed', 2024, 'sec.pdf', 'could not open C:\\Users\\someone\\Desktop\\secret\\sec.pdf', $2, $3) RETURNING id`,
      [c.id, JSON.stringify({ pdf: { author: 'Jane Private', producer: 'Word' } }), JSON.stringify({ table_readings: 3, llm_notes: ['groq daily limit reached'] })],
    );
    const add = (value, extra = '', cols = '') => db.query(
      `INSERT INTO esg.metrics (company_id, report_id, metric, fiscal_year, value, unit, raw_value, page, quote, method, confidence, grounded, notes${cols})
       VALUES ($1, $2, 'ghg_scope1', $3, $4::float8, 'tCO2e', $4::text, 7, 'Scope 1 ' || $4::text, 'table', 0.9, true, 'internal note'${extra})`,
      [c.id, report.id, 2000 + (value % 23), value],
    );
    await add(4321);
    await add(HELD, `, 'about 1,000 times above'`, ', held_reason');
    await add(REJECTED, `, 'rejected'`, ', status');
    await db.query(`SELECT esg.recompute_primary($1)`, [c.id]);
    await db.query(`INSERT INTO esg.chunks (report_id, company_id, page, ord, content) VALUES ($1, $2, 7, 0, 'Scope 1 emissions were 4321 tonnes in the year.')`, [report.id, c.id]);
    await db.query(`INSERT INTO esg.jobs (kind, status, report_id, company_id, error, logs) VALUES ('ingest_report', 'failed', $1, $2, 'C:\\Users\\someone\\x.pdf', '[{"message":"groq key rejected"}]')`, [report.id, c.id]);
  });
  afterAll(async () => {
    await db.query(`DELETE FROM esg.companies WHERE slug LIKE 'sec-%'`);
    await db.close();
  });

  it('gives lists and the map the size of a figure, and the exact number only beside its source', async () => {
    const app = start();
    const c = await db.one(`INSERT INTO esg.companies (slug, name, sector, country, lat, lng) VALUES ('sec-exact', 'Sec Exact', 'Security testing', 'India', 19, 73) RETURNING id`);
    const r = await db.one(`INSERT INTO esg.reports (company_id, source_type, status, fiscal_year) VALUES ($1, 'upload', 'processed', 2024) RETURNING id`, [c.id]);
    for (const [year, v] of [[2023, 1111111], [2024, 1234567.8]]) {
      await db.query(`INSERT INTO esg.metrics (company_id, report_id, metric, fiscal_year, value, unit, method, confidence, grounded, is_primary, page, quote)
        VALUES ($1, $2, 'ghg_scope1', $3, $4, 'tCO2e', 'table', 0.9, true, true, 3, 'Scope 1')`, [c.id, r.id, year, v]);
    }
    const row = async (path, headers = {}) => { const b = (await request(app).get(path).set(headers)).body; return (b.data || b.points).find((x) => x.slug === 'sec-exact'); };
    expect(await row('/api/companies?q=Sec%20Exact')).toMatchObject({ scope1: 1230000, scope1_trend: [[2023, 1110000], [2024, 1230000]] });
    expect((await row('/api/globe')).scope1).toBe(1230000);
    expect((await row('/api/companies?q=Sec%20Exact', auth)).scope1).toBe(1234567.8);
    expect((await row('/api/globe', auth)).scope1).toBe(1234567.8);
    expect((await request(app).get('/api/companies/sec-exact')).body.metrics[0].points.map((p) => p.value)).toContain(1234567.8);
  });

  it('stops one caller who invents a new visitor address for every request', async () => {
    const app = start({ RATE_LIMIT_PER_MIN: '4' });
    const codes = [];
    for (let i = 0; i < 30; i += 1) codes.push((await request(app).get('/api/companies/facets').set('x-vercel-forwarded-for', `198.51.100.${i}`)).status);
    expect(codes.filter((x) => x === 200)).toHaveLength(20); // five times the allowance of one visitor, then nothing
    expect(codes.slice(20).every((x) => x === 429)).toBe(true);
  });

  it('does not hold a signed-in reviewer to a visitor’s allowance, only someone with a wrong token', async () => {
    const app = start({ RATE_LIMIT_PER_MIN: '4' });
    const codes = async (headers) => { const out = []; for (let i = 0; i < 9; i += 1) out.push((await request(app).get('/api/companies/facets').set(headers)).status); return out; };
    expect((await codes(auth)).every((x) => x === 200)).toBe(true);
    expect((await codes({ authorization: 'Bearer not-the-token' })).filter((x) => x === 200)).toHaveLength(4);
  });

  it('answers only what comes through our website once the secret is set', async () => {
    const app = start({ ORIGIN_SECRET: SECRET });
    const site = { 'x-greenorb-origin': SECRET };
    for (const path of ['/api/companies', '/api/stats', `/api/reports/${report.id}`, '/api/companies/sec-0/series', '/api/globe', '/api/sitemap.xml']) {
      expect((await request(app).get(path)).status, path).toBe(403);
      expect((await request(app).get(path).set('x-greenorb-origin', 'guess')).status, path).toBe(403);
      expect((await request(app).get(path).set('x-vercel-forwarded-for', '1.2.3.4').set('x-forwarded-host', 'greenorb-gilt.vercel.app').set('origin', 'https://greenorb-gilt.vercel.app')).status, path).toBe(403);
      expect((await request(app).get(path).set(site)).status, path).toBe(200);
      expect((await request(app).get(path).set(auth)).status, path).toBe(200);
    }
    expect((await request(app).post('/api/ask').send({ company: 'sec-0', question: 'What is Scope 1?' })).status).toBe(403);
    expect((await request(app).get('/api/health')).status).toBe(200);
    expect((await request(app).get('/api/health/../companies')).status).not.toBe(200);
    expect((await request(app).get('/api//companies')).status).not.toBe(200);
    expect((await request(app).get('/API/companies')).status).not.toBe(200);
  });

  it('counts wrong tokens on every endpoint, and a right one still works', async () => {
    const app = start();
    const guess = (i) => ({ authorization: `Bearer guess-${i}` });
    const codes = [];
    for (let i = 0; i < 6; i += 1) codes.push((await request(app).get('/api/auth/check').set(guess(i))).status);
    for (let i = 6; i < 14; i += 1) codes.push((await request(app).patch('/api/metrics/1').set(guess(i)).send({ status: 'verified' })).status);
    expect(codes.slice(0, 6)).toEqual(Array(6).fill(200));
    expect(codes.slice(6, 10)).toEqual(Array(4).fill(401));
    expect(codes.slice(10)).toEqual(Array(4).fill(429));
    expect((await request(app).get('/api/auth/check').set(auth)).body.reviewer).toBe(true);
    const { session } = (await request(app).post('/api/auth/session').set(auth)).body;
    expect((await request(app).get('/api/pipeline').set({ authorization: `Bearer ${session}` })).status).toBe(200);
    expect((await request(start()).post('/api/auth/session').set(guess(1))).status).toBe(401);
  });

  it('lets a visitor open a day’s worth of companies, not the whole database', async () => {
    const app = start({ DAILY_DETAIL_LIMIT: '3', ORIGIN_SECRET: SECRET });
    const as = (ip) => ({ 'x-greenorb-origin': SECRET, 'x-vercel-forwarded-for': ip });
    const codes = [];
    for (let i = 0; i < 6; i += 1) codes.push((await request(app).get(`/api/companies/sec-${i}`).set(as('198.51.100.9'))).status);
    expect(codes).toEqual([200, 200, 200, 429, 429, 429]);
    const refused = await request(app).get(`/api/reports/${report.id}/pages/7`).set(as('198.51.100.9'));
    expect(refused.status).toBe(429);
    expect(refused.body.error).toMatch(/tomorrow/);
    expect(Number(refused.headers['retry-after'])).toBeGreaterThan(3600);
    expect((await request(app).get('/api/companies').set(as('198.51.100.9'))).status).toBe(200); // the lists stay open
    expect((await request(app).get('/api/companies/facets').set(as('198.51.100.9'))).status).toBe(200);
    expect((await request(app).get('/api/companies/sec-1').set(as('198.51.100.10'))).status).toBe(200); // so does everyone else
    for (let i = 0; i < 6; i += 1) expect((await request(app).get(`/api/companies/sec-${i}`).set(auth)).status).toBe(200);
  });

  it('gives nobody but a reviewer the whole dataset, the queue or the pipeline', async () => {
    const app = start();
    const job = await db.one(`SELECT id FROM esg.jobs WHERE report_id = $1`, [report.id]);
    for (const path of ['/api/companies/export.csv', '/api/jobs', `/api/jobs/${job.id}`, '/api/pipeline', '/api/flags?audience=reader']) {
      expect((await request(app).get(path)).status, path).toBe(401);
      expect((await request(app).get(path).set(auth)).status, path).toBe(200);
    }
    for (const [method, path] of [['post', '/api/companies'], ['patch', '/api/companies/sec-0'], ['patch', '/api/metrics/1'], ['delete', `/api/reports/${report.id}`], ['post', `/api/reports/${report.id}/reprocess`], ['post', '/api/flags/1/review'], ['post', '/api/ingest']]) {
      expect((await request(app)[method](path).send({ name: 'x', status: 'verified' })).status, path).toBe(401);
    }
    expect(await db.one(`SELECT 1 AS ok FROM esg.reports WHERE id = $1`, [report.id])).toBeTruthy();
  });

  it('never sends a visitor a held or rejected number, an internal note, a file path or a person’s name', async () => {
    const app = start();
    const paths = ['/api/stats', '/api/companies?q=Sec', '/api/companies/facets', '/api/companies/sec-0', '/api/companies/sec-0/series', '/api/companies/sec-0/coverage',
      `/api/reports/${report.id}`, `/api/reports/${report.id}/pages/7`, '/api/reports', '/api/flags?status=all', '/api/globe', '/api/globe/regions', '/api/products', '/api/health',
      '/api/benchmarks?sector=Security%20testing&metric=ghg_scope1'];
    for (const path of paths) {
      const r = await request(app).get(path);
      expect(r.status, path).toBe(200);
      for (const secret of [String(HELD), String(REJECTED), 'internal note', 'Jane Private', 'C:\\\\Users', 'Users\\\\someone', 'groq', 'gemini', 'about 1,000 times above', 'database_size']) {
        expect(r.text.includes(secret), `${path} shows ${secret}`).toBe(false);
      }
    }
    const seen = (await request(app).get(`/api/reports/${report.id}`)).body;
    expect(seen.metrics.map((m) => m.value)).toEqual([4321]);
    expect(seen.held_figures).toBe(1);
    const full = (await request(app).get(`/api/reports/${report.id}`).set(auth)).body;
    expect(full.metrics.map((m) => m.value).sort((a, b) => a - b)).toEqual([4321, REJECTED, HELD]);
    expect(full.report.provenance.pdf.author).toBe('Jane Private');
  });

  it('treats hostile input as text', async () => {
    const app = start({ RATE_LIMIT_PER_MIN: '10000' });
    const nasty = [`'; DROP TABLE esg.metrics; --`, `' OR 1=1 --`, `") UNION SELECT content FROM esg.report_files --`, '%', '\\', '{{7*7}}', '<script>alert(1)</script>', '../../etc/passwd', '\u0000', '99999999999999999999999', '-1', '1e400', 'a'.repeat(5000)];
    for (const n of nasty) {
      const v = encodeURIComponent(n);
      for (const path of [`/api/companies?q=${v}`, `/api/companies?sector=${v}`, `/api/companies?sort=${v}`, `/api/companies?order=${v}`, `/api/companies/${v}`, `/api/reports/${v}`, `/api/reports/1/pages/${v}`,
        `/api/globe?country=${v}`, `/api/globe/regions?measure=${v}`, `/api/benchmarks?sector=${v}&metric=ghg_scope1`, `/api/benchmarks?sector=Steel&metric=${v}`, `/api/products?q=${v}`, `/api/flags?code=${v}`, `/api/flags?audience=${v}`]) {
        const r = await request(app).get(path);
        expect(r.status, path).toBeLessThan(500);
        expect(r.headers['content-type']).toMatch(/json/);
      }
    }
    expect(Number((await db.one('SELECT count(*) AS n FROM esg.metrics')).n)).toBeGreaterThan(0);
    expect((await request(app).post('/api/ask').send({ company: 'sec-0', question: 'x'.repeat(300_000) })).status).toBe(413);
    expect((await request(app).post('/api/ask').set('content-type', 'application/json').send('{"a":')).status).toBe(400);
  });

  it('does not open itself to other websites', async () => {
    const app = start({ ALLOWED_ORIGINS: 'https://greenorb-gilt.vercel.app', NODE_ENV: 'production' });
    expect((await request(app).get('/api/stats').set('origin', 'https://copycat.example')).headers['access-control-allow-origin']).toBeUndefined();
    expect((await request(app).get('/api/stats').set('origin', 'https://greenorb-gilt.vercel.app')).headers['access-control-allow-origin']).toBe('https://greenorb-gilt.vercel.app');
    const h = (await request(app).get('/api/stats')).headers;
    expect(h['x-powered-by']).toBeUndefined();
    expect(h['x-ratelimit-key']).toBeUndefined();
    expect(h['x-content-type-options']).toBe('nosniff');
  });

  it('keeps a copy of what a reviewer deletes', async () => {
    const app = start();
    const c = await db.one(`SELECT id FROM esg.companies WHERE slug = 'sec-5'`);
    const r = await db.one(`INSERT INTO esg.reports (company_id, source_type, status, fiscal_year) VALUES ($1, 'url', 'processed', 2023) RETURNING id`, [c.id]);
    await db.query(`INSERT INTO esg.metrics (company_id, report_id, metric, fiscal_year, value, unit, method) VALUES ($1, $2, 'ghg_scope1', 2023, 555, 'tCO2e', 'manual')`, [c.id, r.id]);
    await db.query(`UPDATE esg.companies SET audit_version = 1 WHERE id = $1`, [c.id]);
    expect((await request(app).delete(`/api/reports/${r.id}`).set(auth)).status).toBe(204);
    expect((await db.one(`SELECT audit_version FROM esg.companies WHERE id = $1`, [c.id])).audit_version).toBe(0); // checked again without it
    const log = await db.one(`SELECT data FROM esg.audit_log WHERE action = 'delete' AND entity_id = $1 ORDER BY id DESC LIMIT 1`, [r.id]);
    expect(log.data.report.fiscal_year).toBe(2023);
    expect(log.data.metrics[0].value).toBe(555);
  });
});
