import pg from 'pg';

// Return BIGINT/COUNT as JS numbers (ids and counts stay far below 2^53) and NUMERIC as floats.
pg.types.setTypeParser(20, (v) => (v === null ? null : Number(v)));
pg.types.setTypeParser(1700, (v) => (v === null ? null : Number(v)));

const LOCAL = new Set(['localhost', '127.0.0.1', '::1', 'db', 'postgres']);

/**
 * TLS for the database connection. The certificate is checked: without that, whoever controls a network in
 * between can stand in for the database, read the password and answer with figures of their own.
 */
export function sslOption(url, mode = 'auto', ca = '') {
  if (mode === 'disable') return false;
  let u = null;
  try {
    u = new URL(url);
  } catch {
    return false;
  }
  const sslmode = u.searchParams.get('sslmode');
  const local = LOCAL.has(u.hostname.replace(/^\[|\]$/g, '')) || u.hostname.endsWith('.local');
  if (mode === 'auto' && (sslmode === 'disable' || (local && !sslmode))) return false;
  if (mode === 'no-verify' || sslmode === 'no-verify') return { rejectUnauthorized: false };
  return { rejectUnauthorized: true, ...(ca ? { ca } : {}) };
}

/** The connection string without its ssl* settings: node-postgres lets those override the `ssl` option above. */
export function withoutSsl(url) {
  try {
    const u = new URL(url);
    for (const k of [...u.searchParams.keys()]) if (/^(ssl|uselibpqcompat)/.test(k)) u.searchParams.delete(k);
    return u.toString();
  } catch {
    return url;
  }
}

const READ_TIMEOUT_MS = 25_000; // a visitor's query that takes longer is given up, so slow ones cannot pile up

export function createDb(config) {
  const pool = new pg.Pool({
    connectionString: withoutSsl(config.DATABASE_URL),
    ssl: sslOption(config.DATABASE_URL, config.DATABASE_SSL, config.DATABASE_CA),
    max: config.DATABASE_POOL_MAX,
    idleTimeoutMillis: 30_000,
    connectionTimeoutMillis: 15_000,
  });
  pool.on('error', (err) => console.error('[db] idle client error:', err.message));

  const db = {
    pool,
    async query(text, params = []) {
      const res = await pool.query({ text, values: params, query_timeout: READ_TIMEOUT_MS });
      return res.rows;
    },
    async one(text, params = []) {
      const rows = await db.query(text, params);
      return rows[0] ?? null;
    },
    async tx(fn) {
      const client = await pool.connect();
      try {
        await client.query('BEGIN');
        const q = {
          query: async (t, p = []) => (await client.query(t, p)).rows,
          one: async (t, p = []) => (await client.query(t, p)).rows[0] ?? null,
        };
        const out = await fn(q);
        await client.query('COMMIT');
        return out;
      } catch (err) {
        await client.query('ROLLBACK').catch(() => {});
        throw err;
      } finally {
        client.release();
      }
    },
    async close() {
      await pool.end();
    },
  };
  return db;
}
