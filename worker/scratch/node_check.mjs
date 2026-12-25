// Scratch: does the API's own connection code reach the live database with a checked certificate? Reads nothing but "1".
import { loadConfig } from '../../Backend/src/config.js';
import { createDb, sslOption } from '../../Backend/src/db.js';
const config = loadConfig(process.env);
const ssl = sslOption(config.DATABASE_URL, config.DATABASE_SSL, config.DATABASE_CA);
console.log('NODE certificate checked:', ssl && ssl.rejectUnauthorized !== false);
const db = createDb(config);
console.log('NODE', JSON.stringify(await db.one('SELECT 1 AS one, (SELECT count(*)::int FROM pg_stat_ssl WHERE pid = pg_backend_pid() AND ssl) AS ssl')));
console.log('NODE role', JSON.stringify(await db.one('SELECT rolsuper, rolcreaterole, rolcreatedb, rolbypassrls FROM pg_roles WHERE rolname = current_user')));
process.exit(0);
