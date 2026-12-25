// Scratch: does the API's own connection code reach the live database with a checked certificate? Reads nothing but "1".
import { loadConfig } from '../../Backend/src/config.js';
import { createDb } from '../../Backend/src/db.js';
const db = createDb(loadConfig(process.env));
const { rows } = await db.query("SELECT 1 AS one, (SELECT count(*) FROM pg_stat_ssl WHERE pid = pg_backend_pid() AND ssl) AS ssl");
console.log('NODE', JSON.stringify(rows[0]));
const own = await db.query("SELECT rolname = current_user AS me, rolsuper, rolcreaterole, rolcreatedb, rolbypassrls FROM pg_roles WHERE rolname = current_user");
console.log('NODE role', JSON.stringify(own.rows[0]));
process.exit(0);
