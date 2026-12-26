"""Postgres access for the worker: job queue + result storage (schema `esg`, see Backend/migrations)."""
from __future__ import annotations

import json
import logging
import os
from datetime import datetime, timezone

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from .metrics import HYPHENS

log = logging.getLogger(__name__)

# The metric keys allowed by the CHECK constraint of migration 001.
LEGACY_METRICS = {"ghg_scope1", "ghg_scope2_location", "ghg_scope2_market", "ghg_scope2", "ghg_scope3", "ghg_scope12_total",
                  "energy_total", "energy_renewable_pct", "water_withdrawal", "water_consumption", "waste_generated"}


_LOCAL_HOSTS = {"", "localhost", "127.0.0.1", "::1", "db", "postgres"}


def tls(url: str) -> dict:
    """Connection settings that make libpq check the database server's certificate and name.

    "sslmode=require", which hosted databases put in their address, encrypts but accepts any certificate: whoever
    sits on the network in between could take the password and feed in figures of their own. A database on this
    machine is left as it is; DATABASE_SSL=no-verify switches the check off for a server with a self-made certificate."""
    info = psycopg.conninfo.conninfo_to_dict(url)
    host, mode = str(info.get("host") or ""), info.get("sslmode")
    if host in _LOCAL_HOSTS or host.startswith("/") or host.endswith(".local") or mode in ("disable", "verify-full") or os.environ.get("DATABASE_SSL") == "no-verify":
        return {}
    import certifi
    return {"sslmode": "verify-full", "sslrootcert": info.get("sslrootcert") or certifi.where()}


def connect(url: str) -> psycopg.Connection:
    return psycopg.connect(url, autocommit=True, row_factory=dict_row, connect_timeout=15, **tls(url))


def schema_ready(conn: psycopg.Connection) -> bool:
    row = conn.execute("SELECT to_regclass('esg.jobs') AS t").fetchone()
    return bool(row and row["t"])


def has_vector(conn: psycopg.Connection) -> bool:
    row = conn.execute(
        "SELECT 1 AS ok FROM information_schema.columns WHERE table_schema='esg' AND table_name='chunks' AND column_name='embedding'"
    ).fetchone()
    return bool(row)


_COLUMNS: dict[tuple[str, str], bool] = {}


def has_column(conn: psycopg.Connection, table: str, column: str) -> bool:
    """True when esg.<table> has <column>. Newer columns arrive when the API applies a migration; the
    worker keeps working against an older schema until then. A "yes" is remembered for the process."""
    key = (table, column)
    if not _COLUMNS.get(key):
        _COLUMNS[key] = bool(conn.execute(
            "SELECT 1 AS ok FROM information_schema.columns WHERE table_schema = 'esg' AND table_name = %s AND column_name = %s",
            (table, column)).fetchone())
    return _COLUMNS[key]


def _set_code(conn: psycopg.Connection, table: str, row_id: int | None, code: str | None) -> None:
    if row_id is not None and has_column(conn, table, "error_code"):
        conn.execute(f"UPDATE esg.{table} SET error_code = %s WHERE id = %s", (code, row_id))


def heartbeat(conn: psycopg.Connection, worker_id: str, *, state: str = "idle", jobs_done: int = 0, version: str | None = None,
              llm: str | None = None, mode: str | None = None) -> bool:
    """Record that this worker is alive (no-op until the API has applied migration 014)."""
    if not conn.execute("SELECT to_regclass('esg.workers') IS NOT NULL AS ok").fetchone()["ok"]:
        return False
    conn.execute(
        """INSERT INTO esg.workers (id, version, state, jobs_done, llm, mode) VALUES (%s, %s, %s, %s, %s, %s)
           ON CONFLICT (id) DO UPDATE SET last_seen = now(), state = EXCLUDED.state, jobs_done = EXCLUDED.jobs_done,
                 version = coalesce(EXCLUDED.version, esg.workers.version), llm = coalesce(EXCLUDED.llm, esg.workers.llm),
                 mode = coalesce(EXCLUDED.mode, esg.workers.mode)""",
        (worker_id, version, state, jobs_done, llm, mode),
    )
    return True


# ── Queue ─────────────────────────────────────────────────────────────────────
def requeue_stale(conn: psycopg.Connection, minutes: int) -> int:
    """Put jobs whose worker went silent back in the queue. A job that has already used all its
    attempts is failed instead: a PDF that kills the worker every time must not loop forever."""
    msg = "The worker stopped while reading this report on every attempt (out of memory or a crash in the PDF reader)."
    dead = conn.execute(
        """UPDATE esg.jobs SET status = 'failed', finished_at = now(), locked_at = NULL, locked_by = NULL, error = %s,
                  logs = logs || %s::jsonb
            WHERE status = 'running' AND locked_at < now() - make_interval(mins => %s) AND attempts >= max_attempts
        RETURNING id, report_id""",
        (msg, json.dumps([{"at": _now(), "level": "error", "message": f"Failed: {msg}"}]), minutes),
    ).fetchall()
    for j in dead:
        _set_code(conn, "jobs", j["id"], "crash")
        if j["report_id"]:
            conn.execute("UPDATE esg.reports SET status = 'failed', error = %s WHERE id = %s AND status IN ('queued', 'processing')", (msg, j["report_id"]))
            _set_code(conn, "reports", j["report_id"], "crash")
    cur = conn.execute(
        """UPDATE esg.jobs SET status = 'queued', locked_at = NULL, locked_by = NULL,
                  logs = logs || %s::jsonb
            WHERE status = 'running' AND locked_at < now() - make_interval(mins => %s)""",
        (json.dumps([{"at": _now(), "level": "warn", "message": "Worker stopped responding; job re-queued."}]), minutes),
    )
    return cur.rowcount


def claim_job(conn: psycopg.Connection, worker_id: str, *, local_files: bool = False, only_local: bool = False) -> dict | None:
    """Claim the oldest queued job. Jobs that point at a file on someone's disk (bulk imports) are only
    taken by a worker started with local_files=True, so a cloud worker never fails them; a bulk import
    (only_local=True) works through its own files and leaves downloads to the cloud worker."""
    return conn.execute(
        """UPDATE esg.jobs SET status = 'running', locked_at = now(), locked_by = %s, attempts = attempts + 1,
                  stage = 'starting', progress = 1, error = NULL
            WHERE id = (SELECT id FROM esg.jobs
                         WHERE status = 'queued' AND run_after <= now()
                           AND (%s OR NOT (payload ? 'local_path'))
                           AND (NOT %s OR payload ? 'local_path')
                         ORDER BY id FOR UPDATE SKIP LOCKED LIMIT 1)
        RETURNING *""",
        (worker_id, local_files or only_local, only_local),
    ).fetchone()


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def job_log(conn: psycopg.Connection, job_id: int, message: str, *, stage: str | None = None, progress: int | None = None, level: str = "info") -> None:
    conn.execute(
        """UPDATE esg.jobs SET logs = logs || %s::jsonb, locked_at = now(),
                  stage = coalesce(%s, stage), progress = coalesce(%s, progress)
            WHERE id = %s""",
        (json.dumps([{"at": _now(), "level": level, "message": message[:500]}]), stage, progress, job_id),
    )


def job_succeeded(conn: psycopg.Connection, job_id: int, message: str) -> None:
    _set_code(conn, "jobs", job_id, None)
    conn.execute(
        """UPDATE esg.jobs SET status = 'succeeded', stage = 'done', progress = 100, finished_at = now(),
                  locked_at = NULL, logs = logs || %s::jsonb WHERE id = %s""",
        (json.dumps([{"at": _now(), "level": "info", "message": message}]), job_id),
    )


def job_failed(conn: psycopg.Connection, job: dict, error: str, *, retryable: bool, code: str | None = None) -> str:
    attempts, max_attempts = job["attempts"], job["max_attempts"]
    _set_code(conn, "jobs", job["id"], code)
    if retryable and attempts < max_attempts:
        delay = 60 * (4 ** (attempts - 1))  # 1 min, 4 min, 16 min
        conn.execute(
            """UPDATE esg.jobs SET status = 'queued', locked_at = NULL, locked_by = NULL, error = %s,
                      run_after = now() + make_interval(secs => %s), logs = logs || %s::jsonb WHERE id = %s""",
            (error[:2000], delay, json.dumps([{"at": _now(), "level": "warn", "message": f"Attempt {attempts} failed: {error[:300]}. Retrying in {delay // 60} min."}]), job["id"]),
        )
        return "retry"
    conn.execute(
        """UPDATE esg.jobs SET status = 'failed', finished_at = now(), locked_at = NULL, error = %s,
                  logs = logs || %s::jsonb WHERE id = %s""",
        (error[:2000], json.dumps([{"at": _now(), "level": "error", "message": f"Failed: {error[:300]}"}]), job["id"]),
    )
    if job.get("report_id"):
        conn.execute("UPDATE esg.reports SET status = 'failed', error = %s WHERE id = %s", (error[:2000], job["report_id"]))
        _set_code(conn, "reports", job["report_id"], code)
    return "failed"


# ── Reports ──────────────────────────────────────────────────────────────────
def load_report(conn: psycopg.Connection, report_id: int) -> dict | None:
    return conn.execute(
        """SELECT r.*, c.name AS company_name, c.slug AS company_slug, c.sector AS company_sector, c.country AS company_country, c.aliases AS company_aliases
             FROM esg.reports r JOIN esg.companies c ON c.id = r.company_id WHERE r.id = %s""",
        (report_id,),
    ).fetchone()


def load_file(conn: psycopg.Connection, report_id: int) -> bytes | None:
    row = conn.execute("SELECT content FROM esg.report_files WHERE report_id = %s", (report_id,)).fetchone()
    return bytes(row["content"]) if row else None


def history(conn: psycopg.Connection, company_id: int, exclude_report_id: int) -> dict[tuple[str, int], dict]:
    """Figures from this company's EARLIER reports (by report year, then id). A restatement belongs to the later
    report: comparing both ways flagged the same difference twice, once on each report."""
    rows = conn.execute(
        """SELECT m.metric, m.fiscal_year, m.value, m.report_id, m.page, m.method FROM esg.metrics m
             JOIN esg.reports r ON r.id = m.report_id
            WHERE m.company_id = %s AND m.report_id <> %s AND m.is_primary AND m.status <> 'rejected' AND m.method <> 'legacy'
              AND (coalesce(r.fiscal_year, 0), r.id) < (SELECT coalesce(fiscal_year, 9999), id FROM esg.reports WHERE id = %s)""",
        (company_id, exclude_report_id, exclude_report_id),
    ).fetchall()
    return {(r["metric"], r["fiscal_year"]): r for r in rows}


def save_results(conn: psycopg.Connection, *, report: dict, result: dict, store_file: bytes | None = None) -> dict:
    """Atomically replace this report's extracted metrics, open flags and chunks."""
    report_id, company_id = report["id"], report["company_id"]
    # Read again without the language model (its free allowance spent, say), a report keeps what the model found before.
    methods = ["table", "prose", "table+llm"] + ([] if (result.get("stats") or {}).get("llm_status") in ("unavailable", "not_configured") else ["llm"])
    with conn.transaction():
        # What a second, blind reader said of a figure stays with it when the same figure is read again from the same page.
        second = {} if not has_column(conn, "metrics", "second_read") else {
            (r["metric"], r["page"], r["raw_value"]): r["second_read"] for r in conn.execute(
                "SELECT metric, page, raw_value, second_read FROM esg.metrics WHERE report_id = %s AND second_read IS NOT NULL", (report_id,)).fetchall()}
        conn.execute("DELETE FROM esg.metrics WHERE report_id = %s AND method = ANY(%s) AND status <> 'verified'", (report_id, methods))
        reviewed = {
            (r["code"], r["metric"], r["fiscal_year"])
            for r in conn.execute(
                """SELECT f.code, m.metric, m.fiscal_year FROM esg.flags f LEFT JOIN esg.metrics m ON m.id = f.metric_id
                    WHERE f.report_id = %s AND f.status <> 'open'""",
                (report_id,),
            ).fetchall()
        }
        conn.execute("DELETE FROM esg.flags WHERE report_id = %s AND status = 'open'", (report_id,))
        conn.execute("DELETE FROM esg.chunks WHERE report_id = %s", (report_id,))

        # Metrics added after migration 001 need esg.metric_defs (migration 008); until the API has applied
        # it, they are left out rather than failing the whole report on the old CHECK constraint.
        catalogue = conn.execute("SELECT to_regclass('esg.metric_defs') IS NOT NULL AS ok").fetchone()["ok"]
        known = {r["key"] for r in conn.execute("SELECT key FROM esg.metric_defs").fetchall()} if catalogue else LEGACY_METRICS
        # 'prose' readings need migration 015; on an older schema they are left out the same way.
        prose_ok = "prose" in (conn.execute(
            "SELECT pg_get_constraintdef(oid) AS d FROM pg_constraint WHERE conname = 'metrics_method_check' AND conrelid = 'esg.metrics'::regclass"
        ).fetchone() or {"d": "prose"})["d"]
        metric_ids: dict[tuple[str, int], int] = {}
        for c in sorted(result["candidates"], key=lambda c: -c.confidence):
            if c.metric not in known or (c.method == "prose" and not prose_ok):
                continue
            row = conn.execute(
                """INSERT INTO esg.metrics (company_id, report_id, metric, fiscal_year, period_label, value, unit, raw_value,
                                            raw_unit, boundary, page, quote, method, confidence, grounded, status, notes)
                   VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id""",
                (company_id, report_id, c.metric, c.fiscal_year, c.period_label, c.value, c.unit, c.raw_value, c.raw_unit,
                 c.boundary, c.page or None, c.quote, c.method, c.confidence, c.grounded, c.status, " ".join(c.notes) or None),
            ).fetchone()
            if (said := second.get((c.metric, c.page or None, c.raw_value))) is not None:
                conn.execute("UPDATE esg.metrics SET second_read = %s WHERE id = %s", (Jsonb(said), row["id"]))
            if c.status != "rejected" and c.value is not None:
                metric_ids.setdefault((c.metric, c.fiscal_year), row["id"])
            elif c.value is None:
                metric_ids.setdefault((c.metric, c.fiscal_year), row["id"])

        for f in result["flags"]:
            key = (f.code, f.metric[0] if f.metric else None, f.metric[1] if f.metric else None)
            if key in reviewed:
                continue  # a reviewer already decided on this signal
            insert_flag(conn, company_id, report_id, metric_ids.get(f.metric) if f.metric else None, f)

        embeddings = result.get("embeddings") if has_vector(conn) else None
        with conn.cursor() as cur:
            rows = []
            for i, ch in enumerate(result["chunks"]):
                vec = embeddings[i] if embeddings else None
                rows.append((report_id, company_id, ch.page, ch.ord, ch.content.replace("\x00", ""), "[" + ",".join(f"{x:.6f}" for x in vec) + "]" if vec else None))
            if embeddings is not None:
                cur.executemany(
                    "INSERT INTO esg.chunks (report_id, company_id, page, ord, content, embedding) VALUES (%s,%s,%s,%s,%s,%s::vector)", rows
                )
            else:
                cur.executemany("INSERT INTO esg.chunks (report_id, company_id, page, ord, content) VALUES (%s,%s,%s,%s,%s)", [r[:5] for r in rows])

        a = result["assurance"]
        conn.execute(
            """UPDATE esg.reports SET status = 'processed', error = NULL, processed_at = now(),
                      page_count = %s, fiscal_year = %s, period_label = %s, frameworks = %s,
                      assurance_level = %s, assurance_provider = %s, assurance_page = %s, stats = %s,
                      title = coalesce(title, %s), file_sha256 = coalesce(file_sha256, %s), file_size = coalesce(file_size, %s),
                      source_url = coalesce(source_url, %s)
                WHERE id = %s""",
            (result["page_count"], result["fiscal_year"], result["period_label"], result["frameworks"], a.level, a.provider, a.page,
             Jsonb(result["stats"]), result.get("title"), result.get("sha256"), result.get("size"), result.get("final_url"), report_id),
        )
        if has_column(conn, "reports", "llm_status"):
            conn.execute("UPDATE esg.reports SET llm_status = %s, error_code = NULL WHERE id = %s",
                         ((result.get("stats") or {}).get("llm_status"), report_id))
        if has_column(conn, "reports", "zero_reason"):
            conn.execute("UPDATE esg.reports SET zero_reason = %s WHERE id = %s", ((result.get("stats") or {}).get("zero_reason"), report_id))
        if checks_ready(conn):
            # The database holds new figures until they are checked (migration 022); the company goes through the checks again.
            conn.execute("UPDATE esg.companies SET audit_version = 0 WHERE id = %s", (company_id,))
            filed_under = conn.execute("SELECT name FROM esg.companies WHERE id = %s", (company_id,)).fetchone()
            owner = settled_owner(report_id, report.get("file_name"), report.get("owner"), result.get("owner"), (filed_under or {}).get("name"))
            if owner:
                conn.execute("UPDATE esg.reports SET owner = %s, status = CASE WHEN %s THEN 'misfiled' ELSE status END WHERE id = %s",
                             (Jsonb(owner.record()), owner.hidden, report_id))
        if store_file is not None:
            conn.execute(
                "INSERT INTO esg.report_files (report_id, content) VALUES (%s, %s) ON CONFLICT (report_id) DO NOTHING",
                (report_id, store_file),
            )
        save_extras(conn, report_id=report_id, company_id=company_id, fiscal_year=result.get("fiscal_year"),
                    products=result.get("products"), lca=result.get("lca"), provenance=result.get("provenance"))
        save_hq(conn, company_id, report_id, result.get("hq"))
        save_snapshots(conn, report_id, result.get("snapshots"))
        conn.execute("SELECT esg.recompute_primary(%s)", (company_id,))
    return {"metrics": len(result["candidates"]), "flags": len(result["flags"]), "chunks": len(result["chunks"])}


def has_schema(conn: psycopg.Connection, what: str) -> bool:
    """True when migration 006 (products, provenance) is on this database. The API applies it on start."""
    if what == "products":
        return conn.execute("SELECT to_regclass('esg.products') IS NOT NULL AS ok").fetchone()["ok"]
    return conn.execute(
        "SELECT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema = 'esg' AND table_name = 'reports' AND column_name = %s) AS ok",
        (what,),
    ).fetchone()["ok"]


def save_extras(conn: psycopg.Connection, *, report_id: int, company_id: int, fiscal_year: int | None,
                products=None, lca=None, provenance: dict | None = None) -> int:
    """Products sold, the LCA answer and the PDF's provenance. Skipped quietly on an older schema."""
    n = 0
    if products is not None and has_schema(conn, "products"):
        conn.execute("DELETE FROM esg.products WHERE report_id = %s", (report_id,))
        for p in products:
            conn.execute(
                """INSERT INTO esg.products (company_id, report_id, fiscal_year, ord, name, nic_code, turnover_pct, raw_pct, page, quote)
                   VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                (company_id, report_id, fiscal_year, p.ord, p.name, p.nic_code, p.turnover_pct, p.raw_pct, p.page, p.quote),
            )
            n += 1
    if lca is not None and has_schema(conn, "lca"):
        conn.execute("UPDATE esg.reports SET lca = %s WHERE id = %s",
                     (Jsonb({"status": lca.status, "page": lca.page, "quote": lca.quote}), report_id))
    if provenance and has_schema(conn, "provenance"):
        conn.execute("UPDATE esg.reports SET provenance = %s WHERE id = %s", (Jsonb(provenance), report_id))
    return n


def database_mb(conn: psycopg.Connection) -> float:
    return float(conn.execute("SELECT pg_database_size(current_database()) / 1048576.0 AS mb").fetchone()["mb"])


def storage_tight(conn: psycopg.Connection, settings) -> bool:
    """True when the database is within STORAGE_RESERVE_MB of STORAGE_LIMIT_MB. Then only what a figure needs
    is stored (its cited pages' text); snapshots and extra page text wait, so a full database never stops
    figures from being saved."""
    try:
        return database_mb(conn) > settings.storage_limit_mb - settings.storage_reserve_mb
    except Exception:
        return False


def cluster_mb(conn: psycopg.Connection) -> float:
    """Every database on the server, templates included: what Neon's project size limit counts."""
    row = conn.execute("""SELECT sum(pg_database_size(datname)) / 1048576.0 AS mb FROM pg_database
                           WHERE has_database_privilege(datname, 'CONNECT')""").fetchone()
    return float(row["mb"] or 0)


def size_limit_mb(conn: psycopg.Connection, default: int) -> int:
    """Neon's own limit when the server reports one (neon.max_cluster_size), otherwise STORAGE_LIMIT_MB."""
    row = conn.execute("SELECT setting, unit FROM pg_settings WHERE name = 'neon.max_cluster_size'").fetchone()
    try:
        value = int(row["setting"]) if row else -1
    except (TypeError, ValueError):
        return default
    if value <= 0:
        return default
    scale = {"kB": 1 / 1024, "8kB": 8 / 1024, "MB": 1, "GB": 1024}.get(row["unit"] or "MB", 1)
    return int(value * scale)


def storage_report(conn: psycopg.Connection) -> list[dict]:
    """Tables in every schema of this database by size, largest first, split into the table itself, its long
    values (TOAST) and its indexes."""
    return conn.execute(
        r"""SELECT CASE WHEN n.nspname = 'esg' THEN c.relname ELSE n.nspname || '.' || c.relname END AS name,
                  pg_total_relation_size(c.oid) / 1048576.0 AS mb, c.reltuples::bigint AS rows,
                  pg_relation_size(c.oid) / 1048576.0 AS heap_mb,
                  coalesce(pg_total_relation_size(nullif(c.reltoastrelid, 0)), 0) / 1048576.0 AS toast_mb,
                  pg_indexes_size(c.oid) / 1048576.0 AS index_mb
             FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
            WHERE c.relkind IN ('r', 'm') AND n.nspname NOT IN ('pg_catalog', 'information_schema') AND n.nspname NOT LIKE 'pg\_%'
            ORDER BY pg_total_relation_size(c.oid) DESC LIMIT 14"""
    ).fetchall()


# The two tables a trim shrinks, and the columns that hold their bulk.
_COMPACT = {"esg.chunks": ("trim_chunks", ("content", "tsv", "embedding")),
            "esg.page_images": ("trim_images", ("content", "boxes"))}
_ROW_OVERHEAD = 64     # tuple header, line pointer and the fixed-width columns of a row
_SLACK = 1.25          # page fill, TOAST chunk headers and the TOAST index: errs towards needing more room


def table_indexes(conn: psycopg.Connection, table: str) -> list[dict]:
    """A table's indexes: name, size, the statement that recreates it, its method, the column it covers, and
    whether a constraint (the primary key) owns it, which a compaction never drops."""
    return conn.execute(
        """SELECT quote_ident(n.nspname) || '.' || quote_ident(ic.relname) AS name, pg_relation_size(i.indexrelid) AS bytes,
                  pg_get_indexdef(i.indexrelid) AS def, am.amname AS method,
                  (SELECT a.attname FROM pg_attribute a WHERE a.attrelid = i.indrelid AND a.attnum = i.indkey[0]) AS col,
                  EXISTS (SELECT 1 FROM pg_constraint k WHERE k.conindid = i.indexrelid) AS owned
             FROM pg_index i JOIN pg_class ic ON ic.oid = i.indexrelid JOIN pg_namespace n ON n.oid = ic.relnamespace
             JOIN pg_am am ON am.oid = ic.relam
            WHERE i.indrelid = %s::regclass ORDER BY pg_relation_size(i.indexrelid) DESC""",
        (table,),
    ).fetchall()


def measure_tables(conn: psycopg.Connection, *, trimmed: bool) -> list[dict]:
    """For each table a trim shrinks: its size now and what a rewrite of the rows kept would take. With
    trimmed=True the rows trim_plan chose are counted as gone (a dry run); otherwise every live row is kept."""
    out = []
    for table, (trim_table, wanted) in _COMPACT.items():
        if not conn.execute("SELECT to_regclass(%s) IS NOT NULL AS ok", (table,)).fetchone()["ok"]:
            continue
        cols = [r["attname"] for r in conn.execute(
            "SELECT attname FROM pg_attribute WHERE attrelid = %s::regclass AND attnum > 0 AND NOT attisdropped", (table,)).fetchall()
            if r["attname"] in wanted]
        size = lambda c: f"coalesce(sum(pg_column_size(t.{c})), 0)::float8 AS {c}"
        gone = (f"EXISTS (SELECT 1 FROM pg_temp.{trim_table} x WHERE x.report_id = t.report_id AND x.page = t.page)"
                if trimmed and conn.execute("SELECT to_regclass(%s) IS NOT NULL AS ok", (f"pg_temp.{trim_table}",)).fetchone()["ok"]
                else "false")
        rows = conn.execute(
            f"SELECT ({gone}) AS gone, count(*)::float8 AS n, {', '.join(size(c) for c in cols)} FROM {table} t GROUP BY 1").fetchall()
        total = {k: sum(r[k] for r in rows) for k in ["n", *cols]}
        kept = {k: sum(r[k] for r in rows if not r["gone"]) for k in ["n", *cols]}
        frac = lambda k: kept[k] / total[k] if total[k] else 0.0
        indexes = []
        for ix in table_indexes(conn, table):
            share = frac(ix["col"]) if ix["col"] in cols else frac("n")      # GIN on tsv, HNSW on embedding, else by rows
            indexes.append({**ix, "rebuilt": ix["bytes"] * share * 1.1})
        sz = conn.execute("""SELECT pg_total_relation_size(%s::regclass) AS total""", (table,)).fetchone()
        out.append({"table": table, "total": float(sz["total"]), "rows": int(total["n"]), "rows_kept": int(kept["n"]),
                    "heap_kept": (sum(kept[c] for c in cols) + kept["n"] * _ROW_OVERHEAD) * _SLACK, "indexes": indexes})
    return out


def plan_compaction(tables: list[dict], free_bytes: float) -> list[dict]:
    """The order and way to rewrite each table so the server never needs more room than it has.

    A rewrite (VACUUM FULL) writes the kept rows and fresh indexes before it lets go of the old files, so it
    needs room for both at once. When that does not fit, the table's own indexes (not the primary key) are
    dropped first, which frees their space at once, and rebuilt after the rewrite. When even that does not
    fit, the table is only vacuumed: its free space is reused by new rows, but the files keep their size."""
    steps = []
    for t in sorted(tables, key=lambda t: t["total"] - (t["heap_kept"] + sum(i["rebuilt"] for i in t["indexes"])), reverse=True):
        owned = [i for i in t["indexes"] if i["owned"]]
        loose = [i for i in t["indexes"] if not i["owned"]]
        after = t["heap_kept"] + sum(i["rebuilt"] for i in t["indexes"])
        step = {"table": t["table"], "before": t["total"], "after": after, "drop": [], "need": after}
        if t["total"] - after < 1048576:
            continue                                                     # less than 1 MB to gain
        if after <= free_bytes:
            step["action"] = "rewrite"
            free_bytes += t["total"] - after
        else:
            freed = sum(i["bytes"] for i in loose)
            core = t["heap_kept"] + sum(i["rebuilt"] for i in owned)
            rebuild = sum(i["rebuilt"] for i in loose)
            room_after_rewrite = free_bytes + t["total"] - core
            if loose and core <= free_bytes + freed and rebuild <= room_after_rewrite:
                step.update(action="rewrite-without-indexes", drop=loose, need=core, freed=freed, rebuild=rebuild)
                free_bytes = room_after_rewrite - rebuild
            else:
                step.update(action="vacuum", after=t["total"])
        steps.append(step)
    return steps


def restore_indexes(conn: psycopg.Connection, defs: list[tuple[str, str]]) -> list[str]:
    """Recreate any of these indexes that is missing. Returns the names it could not recreate."""
    failed = []
    for name, sql in defs:
        if not conn.execute("SELECT to_regclass(%s) IS NOT NULL AS ok", (name,)).fetchone()["ok"]:
            try:
                conn.execute(sql)
            except Exception as exc:
                log.error("Could not recreate %s: %s", name, str(exc).splitlines()[0])
                failed.append(name)
                continue
        if conn.execute("SELECT to_regclass('esg.storage_pending') IS NOT NULL AS ok").fetchone()["ok"]:
            conn.execute("DELETE FROM esg.storage_pending WHERE name = %s", (name,))
    return failed


def pending_index_defs(conn: psycopg.Connection) -> list[tuple[str, str]]:
    """Indexes an interrupted compaction dropped and did not rebuild. They are recorded in the database itself,
    so a later run on any machine (the laptop or the scheduled cloud run) can finish the job."""
    if not conn.execute("SELECT to_regclass('esg.storage_pending') IS NOT NULL AS ok").fetchone()["ok"]:
        return []
    return [(r["name"], r["def"]) for r in conn.execute("SELECT name, def FROM esg.storage_pending ORDER BY name").fetchall()]


def compact(conn: psycopg.Connection, step: dict) -> None:
    """Carry out one plan_compaction step. Indexes it drops are recorded in esg.storage_pending first and are
    rebuilt whatever happens to the rewrite, so a failed or interrupted step never leaves search without them."""
    table = step["table"]
    conn.execute("SET lock_timeout = '60s'")
    if step["action"] == "vacuum":
        conn.execute(f"VACUUM {table}")
        return
    if step["action"] == "rewrite":
        conn.execute(f"VACUUM FULL {table}")
        return
    defs = [(i["name"], i["def"]) for i in step["drop"]]
    conn.execute("CREATE TABLE IF NOT EXISTS esg.storage_pending (name TEXT PRIMARY KEY, def TEXT NOT NULL, at TIMESTAMPTZ NOT NULL DEFAULT now())")
    for name, sql in defs:
        conn.execute("INSERT INTO esg.storage_pending (name, def) VALUES (%s, %s) ON CONFLICT (name) DO UPDATE SET def = excluded.def", (name, sql))
    try:
        for name, _ in defs:
            conn.execute(f"DROP INDEX IF EXISTS {name}")
        conn.execute(f"VACUUM FULL {table}")
    finally:
        try:
            conn.execute("SET maintenance_work_mem = '128MB'")
        except Exception:
            pass
        restore_indexes(conn, defs)


_RELEVANT = r"(scope\s*[123]|emission|greenhouse|ghg|tco2|energy|electricity|fuel|renewable|water|effluent|waste|recycl|assur|target|net[ -]?zero|kilolit|\mgj\M|\mmwh\M)"


# Every page a public screen links to: figures, flags, the assurance statement, the products table and the LCA
# answer. A trim never deletes their text (the first trim, on 21 Dec, kept only figure and flag pages, so the
# "Assurance statement, p. 172" link on a report page opened an empty page).
_LINKED_PAGES_SQL = """
    SELECT DISTINCT report_id, page FROM esg.metrics WHERE page IS NOT NULL
    UNION SELECT DISTINCT report_id, (evidence->>'page')::int FROM esg.flags
           WHERE report_id IS NOT NULL AND evidence->>'page' ~ '^[0-9]+$'
    UNION SELECT id, assurance_page FROM esg.reports WHERE assurance_page IS NOT NULL
    UNION SELECT DISTINCT report_id, page FROM esg.products WHERE page IS NOT NULL
    UNION SELECT id, (lca->>'page')::int FROM esg.reports WHERE lca->>'page' ~ '^[0-9]+$'
"""


def linked_pages(conn: psycopg.Connection, report_id: int) -> set[int]:
    """The pages of one report that a public screen links to (see _LINKED_PAGES_SQL)."""
    rows = conn.execute(f"SELECT page FROM ({_LINKED_PAGES_SQL}) x WHERE report_id = %s", (report_id,)).fetchall()
    return {r["page"] for r in rows if r["page"] is not None}


def trim_plan(conn: psycopg.Connection, *, text_chars: int, snapshot_bytes: int) -> dict:
    """What `trim` would delete: page text beyond `text_chars` a report (pages a figure or flag cites are always
    kept; then the pages densest in ESG terms), and snapshots beyond `snapshot_bytes` a report (the page with
    the most figures is always kept). Read only."""
    conn.execute("DROP TABLE IF EXISTS pg_temp.trim_chunks, pg_temp.trim_images, pg_temp.linked_pages")
    conn.execute(f"CREATE TEMP TABLE linked_pages AS {_LINKED_PAGES_SQL}")
    conn.execute(
        f"""CREATE TEMP TABLE trim_chunks AS
            WITH page AS (
              SELECT report_id, page, sum(length(content)) AS chars,
                     sum(length(content) - length(regexp_replace(content, '{_RELEVANT}', '', 'gi')))::float / greatest(sum(length(content)), 1) AS density
                FROM esg.chunks GROUP BY report_id, page
            ), cited AS (
              SELECT report_id, page FROM pg_temp.linked_pages
            ), ranked AS (
              SELECT p.report_id, p.page, p.chars, c.page IS NOT NULL AS cited,
                     sum(p.chars) OVER (PARTITION BY p.report_id ORDER BY (c.page IS NOT NULL) DESC, p.density DESC, p.page
                                        ROWS UNBOUNDED PRECEDING) AS running
                FROM page p LEFT JOIN cited c ON c.report_id = p.report_id AND c.page = p.page
            )
            SELECT report_id, page, chars FROM ranked WHERE NOT cited AND running > %s""",
        (text_chars,),
    )
    if conn.execute("SELECT to_regclass('esg.page_images') IS NOT NULL AS ok").fetchone()["ok"]:
        conn.execute(
            """CREATE TEMP TABLE trim_images AS
               SELECT report_id, page, bytes FROM (
                 SELECT report_id, page, octet_length(content) AS bytes,
                        row_number() OVER w AS rn, sum(octet_length(content)) OVER w AS running
                   FROM esg.page_images
                 WINDOW w AS (PARTITION BY report_id ORDER BY jsonb_array_length(boxes) DESC, page ROWS UNBOUNDED PRECEDING)
               ) x WHERE rn > 1 AND running > %s""",
            (snapshot_bytes,),
        )
    else:
        conn.execute("CREATE TEMP TABLE trim_images (report_id bigint, page int, bytes bigint)")
    t = conn.execute("SELECT count(*) AS pages, count(DISTINCT report_id) AS reports, coalesce(sum(chars), 0) AS chars FROM trim_chunks").fetchone()
    i = conn.execute("SELECT count(*) AS pages, count(DISTINCT report_id) AS reports, coalesce(sum(bytes), 0) AS bytes FROM trim_images").fetchone()
    return {"text_pages": t["pages"], "text_reports": t["reports"], "text_chars": int(t["chars"]),
            "image_pages": i["pages"], "image_reports": i["reports"], "image_bytes": int(i["bytes"])}


def trim_apply(conn: psycopg.Connection) -> tuple[int, int]:
    """Delete what trim_plan chose. Returns (passages deleted, snapshots deleted)."""
    with conn.transaction():
        n_text = conn.execute("DELETE FROM esg.chunks c USING trim_chunks t WHERE c.report_id = t.report_id AND c.page = t.page").rowcount
        n_img = conn.execute("DELETE FROM esg.page_images i USING trim_images t WHERE i.report_id = t.report_id AND i.page = t.page").rowcount \
            if conn.execute("SELECT to_regclass('esg.page_images') IS NOT NULL AS ok").fetchone()["ok"] else 0
    return n_text, n_img


def save_snapshots(conn: psycopg.Connection, report_id: int, snapshots: list | None) -> int:
    """Replace a report's page snapshots (no-op until the API has applied migration 011). None leaves them as they are."""
    if snapshots is None or not conn.execute("SELECT to_regclass('esg.page_images') IS NOT NULL AS ok").fetchone()["ok"]:
        return 0
    conn.execute("DELETE FROM esg.page_images WHERE report_id = %s", (report_id,))
    for s in snapshots:
        conn.execute("INSERT INTO esg.page_images (report_id, page, width, height, format, content, boxes) VALUES (%s,%s,%s,%s,%s,%s,%s)",
                     (report_id, s.page, s.width, s.height, s.format, s.content, Jsonb(s.boxes)))
    return len(snapshots)


def stored_figures(conn: psycopg.Connection, report_id: int) -> list:
    """The report's kept figures in the shape snapshots.cited_pages() reads."""
    from types import SimpleNamespace
    return [SimpleNamespace(**r) for r in conn.execute(
        "SELECT metric, fiscal_year, value, raw_value, page, status FROM esg.metrics WHERE report_id = %s AND method <> 'legacy'", (report_id,)).fetchall()]


COUNTRY_NAMES = {"IN": "India"}


def save_hq(conn: psycopg.Connection, company_id: int, report_id: int | None, hq: dict | None) -> bool:
    """Place a company at the city its filing states. Coordinates a reviewer entered ('exact') and places
    imported with a city are never overwritten; a company placed only by country, or not at all, is."""
    if not hq or not has_column(conn, "companies", "hq_source"):
        return False
    p = hq["place"]
    cur = conn.execute(
        """UPDATE esg.companies
              SET hq_city = %s, hq_state = nullif(%s, ''), hq_address = %s, lat = %s, lng = %s, location_precision = 'city',
                  country = coalesce(nullif(country, 'Unknown'), %s), hq_source = %s
            WHERE id = %s AND (location_precision IS NULL OR location_precision = 'country' OR hq_source IS NOT NULL)""",
        (p.city, p.state, hq["address"], p.lat, p.lng, COUNTRY_NAMES.get(p.country),
         Jsonb({"report_id": report_id, "page": hq["page"], "quote": hq["quote"], "kind": hq["kind"], "matched": p.matched}), company_id),
    )
    return cur.rowcount > 0


def unplaced_companies(conn: psycopg.Connection) -> list[dict]:
    return conn.execute(
        "SELECT id, name, country FROM esg.companies WHERE (location_precision IS NULL OR location_precision = 'country') ORDER BY id"
    ).fetchall()


def address_passages(conn: psycopg.Connection, company_id: int) -> list[dict]:
    """Stored page text that states an office address, newest report first."""
    return conn.execute(
        r"""SELECT c.report_id, c.page, c.content FROM esg.chunks c JOIN esg.reports r ON r.id = c.report_id
             WHERE c.company_id = %s AND c.content ~* '(registered|corporate)\s+(office\s+)?address'
             ORDER BY r.fiscal_year DESC NULLS LAST, c.report_id DESC, c.page, c.ord LIMIT 12""",
        (company_id,),
    ).fetchall()


# ── Companies (bulk import of local PDFs) ─────────────────────────────────────
import re as _re
import unicodedata as _ud

_SUFFIX = _re.compile(r"-(ltd|limited|inc|incorporated|corp|corporation|plc|llc|ag|sa|nv|co|company|group|holdings?)$")


def slugify(name: str) -> str:
    s = _ud.normalize("NFKD", name).encode("ascii", "ignore").decode().lower().replace("&", " and ")
    s = _re.sub(r"[^a-z0-9]+", "-", s).strip("-")[:80]
    return s or "company"


def name_key(name: str) -> str:
    """Matching key shared with SQL esg.company_key(): no bracketed notes, no legal-form suffix."""
    return _SUFFIX.sub("", _SUFFIX.sub("", slugify(_re.sub(r"\([^)]*\)?", " ", name))))


def merge_duplicate_companies(conn: psycopg.Connection) -> int:
    """Fold spelling variants of the same company together (no-op until the API has run migration 003)."""
    has = conn.execute("SELECT 1 FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace "
                       "WHERE n.nspname = 'esg' AND p.proname = 'merge_duplicate_companies'").fetchone()
    if not has:
        return 0
    with conn.transaction():
        return conn.execute("SELECT esg.merge_duplicate_companies() AS n").fetchone()["n"]


def report_with_sha(conn: psycopg.Connection, sha256: str) -> dict | None:
    return conn.execute(
        "SELECT r.id, r.company_id, r.status, c.name AS company, "
        "(SELECT count(*) FROM esg.metrics m WHERE m.report_id = r.id) AS metric_count, "
        "(coalesce(r.stats->>'llm_status', '') IN ('unavailable', 'not_configured') "
        " OR coalesce(r.stats::text, '') ~* 'LLM unavailable|No LLM configured') AS llm_missed, "
        "coalesce((r.stats->>'reader')::int, 1) AS reader "
        "FROM esg.reports r JOIN esg.companies c ON c.id = r.company_id "
        "WHERE r.file_sha256 = %s ORDER BY r.id LIMIT 1", (sha256,)).fetchone()


def requeue_local(conn: psycopg.Connection, report: dict, path: str, reason: str) -> int:
    """Read an already-registered local report again (e.g. after the extractor improved)."""
    with conn.transaction():
        conn.execute("UPDATE esg.reports SET status = 'queued', error = NULL WHERE id = %s", (report["id"],))
        return conn.execute(
            """INSERT INTO esg.jobs (kind, payload, company_id, report_id, logs)
               VALUES ('ingest_report', %s, %s, %s, %s) RETURNING id""",
            (Jsonb({"report_id": report["id"], "local_path": path}), report["company_id"], report["id"],
             Jsonb([{"at": _now(), "level": "info", "message": reason}])),
        ).fetchone()["id"]


def requeue_llm_missed(conn: psycopg.Connection, limit: int, *, min_age_hours: int = 6, max_jobs_per_report: int = 4) -> int:
    """Queue again the reports that were read while no LLM was available and that the worker can fetch
    by itself (a stored file or a public URL). Local-folder reports are retried by `bulk --retry-no-llm`.
    Bounded three ways: `limit` per call, a minimum age, and a cap on the jobs one report may ever get."""
    if limit <= 0 or not has_column(conn, "reports", "llm_status"):
        return 0
    rows = conn.execute(
        """SELECT r.id, r.company_id FROM esg.reports r
            WHERE r.status = 'processed' AND r.llm_status IN ('unavailable', 'not_configured')
              AND r.processed_at < now() - make_interval(hours => %s)
              AND (coalesce(r.source_url, '') ~* '^https?://' OR EXISTS (SELECT 1 FROM esg.report_files f WHERE f.report_id = r.id))
              AND NOT EXISTS (SELECT 1 FROM esg.jobs j WHERE j.report_id = r.id AND j.status IN ('queued', 'running'))
              AND (SELECT count(*) FROM esg.jobs j WHERE j.report_id = r.id) < %s
            ORDER BY r.processed_at LIMIT %s""",
        (min_age_hours, max_jobs_per_report, limit),
    ).fetchall()
    for r in rows:
        with conn.transaction():
            conn.execute("UPDATE esg.reports SET status = 'queued', error = NULL WHERE id = %s", (r["id"],))
            conn.execute(
                "INSERT INTO esg.jobs (kind, payload, company_id, report_id, logs) VALUES ('ingest_report', %s, %s, %s, %s)",
                (Jsonb({"report_id": r["id"]}), r["company_id"], r["id"],
                 Jsonb([{"at": _now(), "level": "info", "message": "Read again: the LLM was unavailable the first time."}])),
            )
    return len(rows)


def suspect_metrics(conn: psycopg.Connection, bounds: dict[str, float]) -> list[dict]:
    """Stored primary figures too small to be company-wide totals (see units.SUSPECT_BELOW)."""
    out = []
    for metric, limit in bounds.items():
        out += conn.execute(
            """SELECT m.id, m.metric, m.fiscal_year, m.value, m.unit, m.raw_value, m.raw_unit, m.page, m.report_id, m.company_id,
                      c.name AS company, r.source_type, r.file_name, r.status AS report_status,
                      (coalesce(r.source_url, '') ~* '^https?://' OR EXISTS (SELECT 1 FROM esg.report_files f WHERE f.report_id = r.id)) AS refetchable
                 FROM esg.metrics m JOIN esg.reports r ON r.id = m.report_id JOIN esg.companies c ON c.id = m.company_id
                WHERE m.metric = %s AND m.is_primary AND m.status = 'extracted' AND m.method <> 'legacy' AND m.value > 0 AND m.value < %s
                ORDER BY c.name, m.fiscal_year DESC""",
            (metric, limit),
        ).fetchall()
    # The patterns the 20 Dec reader fixes correct (and migration 016 hides from public figures): bare years
    # read as figures, emissions or intensities no company reaches, and water too small for the workforce.
    out += conn.execute(
        r"""SELECT m.id, m.metric, m.fiscal_year, m.value, m.unit, m.raw_value, m.raw_unit, m.page, m.report_id, m.company_id,
                  c.name AS company, r.source_type, r.file_name, r.status AS report_status,
                  (coalesce(r.source_url, '') ~* '^https?://' OR EXISTS (SELECT 1 FROM esg.report_files f WHERE f.report_id = r.id)) AS refetchable
             FROM esg.metrics m JOIN esg.reports r ON r.id = m.report_id JOIN esg.companies c ON c.id = m.company_id
            WHERE m.status = 'extracted' AND m.method <> 'legacy' AND m.value IS NOT NULL AND (
                  (coalesce(m.raw_value, '') ~ '^\s*\(?(19[5-9][0-9]|20[0-9][0-9])\)?\s*$'
                   AND (abs(regexp_replace(m.raw_value, '\D', '', 'g')::int - m.fiscal_year) <= 6
                        OR (regexp_replace(m.raw_value, '\D', '', 'g')::int >= 2025 AND regexp_replace(m.raw_value, '\D', '', 'g')::int % 5 = 0)))
               OR (m.metric IN ('ghg_scope1', 'ghg_scope2', 'ghg_scope2_location', 'ghg_scope2_market') AND m.value > 1e9)
               OR (m.metric = 'ghg_scope12_total' AND m.value > 1.5e9) OR (m.metric = 'ghg_scope3' AND m.value > 3e9)
               OR (m.metric = 'intensity_ghg_revenue' AND m.value > 20000) OR (m.metric = 'intensity_energy_revenue' AND m.value > 200000)
               OR (m.metric = 'intensity_water_revenue' AND m.value > 5000000) OR (m.metric = 'intensity_waste_revenue' AND m.value > 100000)
               OR (m.metric IN ('water_withdrawal', 'water_consumption') AND m.is_primary AND EXISTS (
                     SELECT 1 FROM esg.metrics e WHERE e.report_id = m.report_id AND e.metric = 'employees_total' AND e.fiscal_year = m.fiscal_year
                        AND e.value >= 50 AND m.value < e.value)))
            ORDER BY c.name, m.fiscal_year DESC"""
    ).fetchall()
    # Figures the cross-check holds because they disagree with the company's other years (migration 018).
    if has_column(conn, "metrics", "held_reason"):
        out += conn.execute(
            """SELECT m.id, m.metric, m.fiscal_year, m.value, m.unit, m.raw_value, m.raw_unit, m.page, m.report_id, m.company_id,
                      c.name AS company, r.source_type, r.file_name, r.status AS report_status,
                      (coalesce(r.source_url, '') ~* '^https?://' OR EXISTS (SELECT 1 FROM esg.report_files f WHERE f.report_id = r.id)) AS refetchable
                 FROM esg.metrics m JOIN esg.reports r ON r.id = m.report_id JOIN esg.companies c ON c.id = m.company_id
                WHERE m.held_reason IS NOT NULL AND m.status = 'extracted' AND r.status <> 'misfiled'
                  -- What only lacks proof reads the same a second time: just the figures that contradict something are worth it.
                  AND m.held_reason !~ '^(Not shown until it is confirmed|Waiting for its check|This report|None of the|This total counts|The same report prints|A later report|Another page of its reports|One of the parts|Another turnover|It is the turnover|With the (amount|water)|The company''s own intensities|The same row''s figure|It is worked out|Too (small|large) for this year''s emissions|This report counts|The form''s second)'
                ORDER BY c.name, m.fiscal_year DESC"""
        ).fetchall()
    seen: set[int] = set()
    return [r for r in out if not (r["id"] in seen or seen.add(r["id"]))]


def insert_flag(conn: psycopg.Connection, company_id: int, report_id: int | None, metric_id: int | None, f) -> None:
    """Store a flag, stamped with the rules it was raised under once migration 017 has added the column."""
    from .flags import RULES_VERSION
    cols, vals = "company_id, report_id, metric_id, code, severity, title, detail, evidence", [
        company_id, report_id, metric_id, f.code, f.severity, f.title, f.detail, Jsonb(f.evidence)]
    if has_column(conn, "flags", "rules_version"):
        cols, vals = cols + ", rules_version", [*vals, RULES_VERSION]
    conn.execute(f"INSERT INTO esg.flags ({cols}) VALUES ({', '.join(['%s'] * len(vals))})", vals)


def stored_signals(conn: psycopg.Connection, version: int) -> list[dict]:
    """Open signals about claims that were raised under older rules."""
    from .reflag import CLAIMS
    if not has_column(conn, "flags", "rules_version"):
        return []
    return conn.execute(
        """SELECT f.id, f.code, f.severity, f.title, f.evidence, f.report_id, f.company_id, c.name AS company, f.rules_version, r.page_count
             FROM esg.flags f JOIN esg.companies c ON c.id = f.company_id LEFT JOIN esg.reports r ON r.id = f.report_id
            WHERE f.status = 'open' AND f.rules_version < %s AND f.code = ANY(%s) ORDER BY f.id""", (version, list(CLAIMS))).fetchall()


def report_pages(conn: psycopg.Connection, report_id: int) -> dict[int, str]:
    """The stored text of a report's pages (only the pages kept for Ask and evidence)."""
    rows = conn.execute("SELECT page, string_agg(content, E'\n' ORDER BY ord) AS text FROM esg.chunks WHERE report_id = %s GROUP BY page",
                        (report_id,)).fetchall()
    return {r["page"]: r["text"].translate(HYPHENS) for r in rows}


ASSURANCE_RULES = 2      # raise this when signals.assurance_said changes: the stored levels are then judged again, once


def recheck_assurance(conn: psycopg.Connection, *, apply: bool) -> dict[str, int] | None:
    """Judge the stored levels of assurance again from the pages kept of each report: "limited" and "reasonable" have to be
    what a page says was given. A level that the pages contradict becomes "unknown". Where the page is no longer stored, a
    limited one stays, and of a reasonable one only that somebody checked the data (four in ten were limited). None when that
    has been done."""
    from .signals import ASSURER_RE, assurance_said
    if conn.execute("SELECT to_regclass('esg.worker_state') IS NULL AS missing").fetchone()["missing"]:
        return None
    done = conn.execute("SELECT value FROM esg.worker_state WHERE key = 'assurance'").fetchone()
    if done and done["value"] == {"rules": ASSURANCE_RULES} and apply:
        return None
    reports = conn.execute("SELECT id, assurance_level AS level, assurance_page AS page, assurance_provider AS provider FROM esg.reports WHERE assurance_level IN ('limited', 'reasonable') ORDER BY id").fetchall()
    out: dict[str, int] = {}
    for i in range(0, len(reports), 200):
        batch = reports[i: i + 200]
        pages: dict[int, list[tuple[int, str]]] = {}
        for r in conn.execute(
                r"""SELECT c.report_id, c.page, array_agg(c.content ORDER BY c.ord) AS parts FROM esg.chunks c
                      JOIN (SELECT DISTINCT report_id, page FROM esg.chunks WHERE report_id = ANY(%s) AND content ~* '(reasonable|limited|moderate)\s+(level\s+of\s+)?assurance') w
                        ON w.report_id = c.report_id AND w.page = c.page
                     GROUP BY c.report_id, c.page ORDER BY c.report_id, c.page""", ([r["id"] for r in batch],)).fetchall():
            pages.setdefault(r["report_id"], []).append((r["page"], stitch(r["parts"]).translate(HYPHENS)))
        for r in batch:
            found = [(said, page, text) for page, text in pages.get(r["id"], []) if (said := assurance_said(text))]
            best = next((f for f in found if f[0][0] == "reasonable"), None) or (found[0] if found else None)
            level, page, provider = "unknown", None, None
            if not pages.get(r["id"]):
                level, page, provider = ("limited" if r["level"] == "limited" else "unknown"), r["page"], r["provider"]
            elif best:
                (level, a, b), page, text = best
                near = ASSURER_RE.search(text[max(0, a - 600): b + 600])
                provider = near.group(1) if near else r["provider"]
            out[f"{r['level']} -> {level}"] = out.get(f"{r['level']} -> {level}", 0) + 1
            if apply and (level, page, provider) != (r["level"], r["page"], r["provider"]):
                conn.execute("UPDATE esg.reports SET assurance_level = %s, assurance_page = %s, assurance_provider = %s WHERE id = %s", (level, page, provider, r["id"]))
    if apply:
        conn.execute("""INSERT INTO esg.worker_state (key, value) VALUES ('assurance', %s)
                        ON CONFLICT (key) DO UPDATE SET value = excluded.value, updated_at = now()""", (Jsonb({"rules": ASSURANCE_RULES}),))
    return out


def settle_flag(conn: psycopg.Connection, flag_id: int, version: int, *, code: str | None = None, severity: str | None = None,
                title: str | None = None) -> None:
    """Record that a stored flag was checked under `version`, optionally filing it under another code."""
    conn.execute(
        """UPDATE esg.flags SET rules_version = %s, code = coalesce(%s, code), severity = coalesce(%s, severity),
                  title = coalesce(%s, title) WHERE id = %s AND status = 'open'""",
        (version, code, severity, title, flag_id))


def replace_claim_flags(conn: psycopg.Connection, report: dict, flags: list) -> int:
    """Replace a report's open claim flags with the ones the full document supports. Reviewed flags are kept."""
    codes = ["NET_ZERO_NO_INTERIM", "NEUTRALITY_VIA_OFFSETS", "CLAIM_UNCONFIRMED", "CLAIM_REPEATED"]
    with conn.transaction():
        reviewed = {r["code"] for r in conn.execute(
            "SELECT code FROM esg.flags WHERE report_id = %s AND status <> 'open' AND code = ANY(%s)", (report["id"], codes)).fetchall()}
        conn.execute("DELETE FROM esg.flags WHERE report_id = %s AND status = 'open' AND code = ANY(%s)", (report["id"], codes))
        kept = [f for f in flags if f.code not in reviewed]
        for f in kept:
            insert_flag(conn, report["company_id"], report["id"], None, f)
    return len(kept)


def stitch(parts: list[str]) -> str:
    """A page's passages overlap by up to 150 characters (chunks.py); join them back into the page as it was."""
    out = ""
    for raw in parts:
        part = raw.strip()
        if not out:
            out = part
            continue
        for k in range(min(160, len(out), len(part)), 19, -1):
            if out.endswith(part[:k]):
                out += part[k:]
                break
        else:
            at = out.rfind(part[:40])
            out = out[:at] + part if at >= 0 and at > len(out) - 200 else f"{out}\n{part}"
    return out


def page_texts(conn: psycopg.Connection, pages: set[tuple[int, int]]) -> dict[tuple[int, int], str]:
    """{(report, page): text} for the pages asked for, read a few hundred at a time."""
    out: dict[tuple[int, int], str] = {}
    todo = sorted(pages)
    for i in range(0, len(todo), 400):
        batch = todo[i: i + 400]
        rows = conn.execute(
            """SELECT c.report_id, c.page, array_agg(c.content ORDER BY c.ord) AS parts
                 FROM esg.chunks c JOIN unnest(%s::bigint[], %s::int[]) AS w(report_id, page) ON w.report_id = c.report_id AND w.page = c.page
                GROUP BY c.report_id, c.page""",
            ([r for r, _ in batch], [p for _, p in batch])).fetchall()
        for r in rows:
            out[(r["report_id"], r["page"])] = stitch(r["parts"]).translate(HYPHENS)
    return out


def audit_rows(conn: psycopg.Connection, company_ids: list[int] | None = None) -> list[dict]:
    """Every figure the cross-check looks at: what is public now plus what is already held, reports of others included."""
    if not has_column(conn, "metrics", "held_reason"):
        return []
    plain = lambda r: {**r, "quote": r["quote"] and r["quote"].translate(HYPHENS), "raw_unit": r["raw_unit"] and r["raw_unit"].translate(HYPHENS)}  # noqa: E731  as page_texts gives the page
    whose_ = ("r.owner" if has_column(conn, "reports", "owner") else "NULL::jsonb AS owner") + (", m.second_read" if has_column(conn, "metrics", "second_read") else "")
    return [plain(r) for r in conn.execute(
        f"""SELECT m.id, m.company_id, m.metric, m.fiscal_year, m.value, m.held_reason, (m.status = 'verified') AS verified,
                  -- the order of esg.recompute_primary without its holds, so that a figure's place does not depend on the last check
                  ARRAY[(m.status = 'verified')::int, (m.method = 'manual')::int, (m.method = 'xbrl')::int,
                        CASE lower(coalesce(m.boundary, '')) WHEN 'consolidated' THEN 2 WHEN '' THEN 1 ELSE 0 END, coalesce(r.fiscal_year, 0),
                        m.grounded::int, (m.confidence * 1000)::int, m.id::int] AS rank, c.sector,
                  c.name, c.country, c.aliases, m.raw_value, m.raw_unit, m.quote, m.method, m.period_label, m.confidence, m.report_id, m.page, m.boundary,
                  r.file_name, r.fiscal_year AS report_year, r.page_count, r.status AS report_status, {whose_}
             FROM esg.metrics m JOIN esg.companies c ON c.id = m.company_id LEFT JOIN esg.reports r ON r.id = m.report_id
            WHERE (m.held_reason IS NOT NULL OR r.status = 'misfiled' OR m.id IN (SELECT id FROM esg.public_metrics))
              AND m.status <> 'rejected' AND m.method <> 'legacy' AND m.value IS NOT NULL
              AND (%s::bigint[] IS NULL OR m.company_id = ANY(%s))
            ORDER BY m.company_id, m.metric, m.fiscal_year, m.id""",
        (company_ids, company_ids),
    ).fetchall()]


def directory_names(conn: psycopg.Connection) -> list[tuple[str, str]]:
    """(name, its distinctive part) of every company, to recognise another company's report (owner.whose)."""
    from .owner import core
    return [(r["name"], core(r["name"])) for r in conn.execute("SELECT name FROM esg.companies ORDER BY id").fetchall()]


def settled_owner(report_id: int | None, file_name: str | None, stored: dict | None, counted: "Owner | None" = None, company: str | None = None) -> "Owner | None":
    """Whose report it is: what a reviewer said, else the reviewed list, else the count made on its pages."""
    from .owner import Owner, reviewed
    kept = Owner.stored(stored)
    if kept and kept.by == "reviewer":
        return kept
    return reviewed(report_id, file_name, company) or counted or kept


def misfiled_reports(rows: list[dict]) -> dict[int, "Owner"]:
    """{report id: verdict} for the reports among `rows` that are not the company's own (owner.py): settled by the
    reviewed list, by a reviewer, or by the count made when the report was read."""
    out: dict[int, "Owner"] = {}
    for r in rows:
        rid = r["report_id"]
        if rid is not None and rid not in out and (verdict := settled_owner(rid, r.get("file_name"), r.get("owner"), company=r.get("name"))) and not verdict.theirs:
            out[rid] = verdict
    return out


def checks_ready(conn: psycopg.Connection) -> bool:
    """True once the API has applied migration 022, which these checks write to."""
    return has_column(conn, "companies", "audit_version")


def pages_to_read_again(conn: psycopg.Connection, limit: int) -> list[dict]:
    """Pages for a second reading (second.py), a page's figures together: two whose figures wait for just this, then one
    with figures the public sees, the latest years first. A figure that waits for something a second reading cannot
    settle (whether it is the whole company's, a unit that does not fit) is not asked about."""
    from .second import MEASURES, VERSION
    return conn.execute(
        """WITH pages AS (
             SELECT m.report_id, m.page, m.company_id, c.name, c.aliases, r.fiscal_year AS report_year, bool_or(m.held_reason IS NULL) AS shown, max(m.fiscal_year) AS latest, count(*) AS n,
                    jsonb_agg(jsonb_build_object('id', m.id, 'metric', m.metric, 'fiscal_year', m.fiscal_year, 'raw_value', m.raw_value) ORDER BY m.id) AS figures
               FROM esg.metrics m JOIN esg.reports r ON r.id = m.report_id JOIN esg.companies c ON c.id = m.company_id
              WHERE m.page IS NOT NULL AND m.status = 'extracted' AND m.method IN ('table', 'prose', 'llm', 'table+llm') AND r.status = 'processed'
                AND m.metric = ANY(%s) AND m.raw_value IS NOT NULL
                AND (m.held_reason IS NULL OR (m.held_reason LIKE 'Not shown until it is confirmed%%'
                     AND m.held_reason NOT LIKE '%%nothing says this one is the whole company%%' AND m.held_reason NOT LIKE '%%does not follow from it%%'))
              GROUP BY m.report_id, m.page, m.company_id, c.name, c.aliases, r.fiscal_year
             HAVING bool_or((m.second_read->>'v')::int IS DISTINCT FROM %s)),
           turns AS (SELECT *, row_number() OVER (PARTITION BY shown ORDER BY latest DESC, n DESC, report_id, page) AS turn FROM pages)
           SELECT report_id, page, company_id, name, aliases, report_year, figures FROM turns ORDER BY CASE WHEN shown THEN turn * 2 ELSE turn END, shown LIMIT %s""",
        (list(MEASURES), VERSION, limit)).fetchall()


def save_second(conn: psycopg.Connection, records: dict[int, dict]) -> None:
    if records:
        with conn.cursor() as cur:
            cur.executemany("UPDATE esg.metrics SET second_read = %s || CASE WHEN second_read ? 'again' THEN jsonb_build_object('again', second_read->'again') ELSE '{}' END WHERE id = %s",
                            [(Jsonb(rec), mid) for mid, rec in records.items()])


def refused_pages(conn: psycopg.Connection, limit: int) -> list[dict]:
    """Pages with held figures to read again with the reasons (again.py), a page's figures together, the latest years first.

    Left out: a measure and year the company already shows from somewhere else, a figure that still waits for its blind
    second reading (pages_to_read_again comes first and may settle it), another company's report, and a page already
    asked about once: its figures carry "again" in second_read."""
    from .again import VERSION as AGAIN
    from .second import MEASURES, VERSION
    return conn.execute(
        """SELECT m.report_id, m.page, m.company_id, c.name, c.aliases, r.fiscal_year AS report_year,
                  jsonb_agg(jsonb_build_object('id', m.id, 'metric', m.metric, 'fiscal_year', m.fiscal_year, 'raw_value', m.raw_value, 'held_reason', m.held_reason) ORDER BY m.fiscal_year DESC, m.id) AS figures
             FROM esg.metrics m JOIN esg.reports r ON r.id = m.report_id JOIN esg.companies c ON c.id = m.company_id
            WHERE m.page IS NOT NULL AND m.status = 'extracted' AND m.method IN ('table', 'prose', 'llm', 'table+llm') AND r.status = 'processed'
              AND m.metric = ANY(%(measures)s) AND m.raw_value IS NOT NULL AND m.held_reason IS NOT NULL
              AND m.held_reason NOT LIKE 'Waiting for its check%%' AND m.held_reason NOT LIKE 'Filed under%%' AND m.held_reason NOT LIKE '%%not this Indian company%%'
              AND (m.second_read->>'again')::int IS DISTINCT FROM %(again)s
              AND ((m.second_read->>'v')::int = %(second)s OR m.held_reason NOT LIKE 'Not shown until it is confirmed%%'
                   OR m.held_reason LIKE '%%nothing says this one is the whole company%%' OR m.held_reason LIKE '%%does not follow from it%%')
              AND NOT EXISTS (SELECT 1 FROM esg.public_metrics p WHERE p.company_id = m.company_id AND p.metric = m.metric AND p.fiscal_year = m.fiscal_year)
            GROUP BY m.report_id, m.page, m.company_id, c.name, c.aliases, r.fiscal_year
            ORDER BY max(m.fiscal_year) DESC, count(*) DESC, m.report_id, m.page LIMIT %(limit)s""",
        {"measures": list(MEASURES), "again": AGAIN, "second": VERSION, "limit": limit}).fetchall()


def mark_read_again(conn: psycopg.Connection, figure_ids: list[int]) -> None:
    from .again import VERSION as AGAIN
    conn.execute("UPDATE esg.metrics SET second_read = coalesce(second_read, '{}') || jsonb_build_object('again', %s::int) WHERE id = ANY(%s)", (AGAIN, figure_ids))


def add_readings(conn: psycopg.Connection, *, report_id: int, company_id: int, found: list) -> int:
    """Store figures found when a page was read again, where the company shows none for that measure and year and the report
    has no such reading yet. They are held like every new figure until db.audit_company has checked them."""
    added = 0
    for c in found:
        done = conn.execute(
            """INSERT INTO esg.metrics (company_id, report_id, metric, fiscal_year, period_label, value, unit, raw_value, raw_unit, boundary, page, quote, method, confidence, grounded, status, notes)
               SELECT %(company)s, %(report)s, %(metric)s, %(year)s, %(period)s, %(value)s, %(unit)s, %(raw)s, %(raw_unit)s, %(boundary)s, %(page)s, %(quote)s, %(method)s, %(confidence)s, true, 'extracted', %(notes)s
                WHERE NOT EXISTS (SELECT 1 FROM esg.public_metrics p WHERE p.company_id = %(company)s AND p.metric = %(metric)s AND p.fiscal_year = %(year)s)
                  AND NOT EXISTS (SELECT 1 FROM esg.metrics m WHERE m.report_id = %(report)s AND m.metric = %(metric)s AND m.fiscal_year = %(year)s AND m.status <> 'rejected'
                                     AND m.method <> 'legacy' AND abs(m.value - %(value)s) <= 0.0001 * abs(%(value)s) AND m.page IS NOT DISTINCT FROM %(page)s)
               RETURNING id""",
            {"company": company_id, "report": report_id, "metric": c.metric, "year": c.fiscal_year, "period": c.period_label, "value": c.value, "unit": c.unit, "raw": c.raw_value,
             "raw_unit": c.raw_unit, "boundary": c.boundary, "page": c.page, "quote": c.quote, "method": c.method, "confidence": c.confidence, "notes": " ".join(c.notes) or None}).fetchone()
        added += done is not None
    return added


def stale_companies(conn: psycopg.Connection) -> list[int]:
    """Companies whose figures have not been through today's checks yet."""
    from .audit import VERSION
    return [r["id"] for r in conn.execute(
        """SELECT c.id FROM esg.companies c WHERE c.audit_version <> %s
              AND EXISTS (SELECT 1 FROM esg.metrics m WHERE m.company_id = c.id AND m.method <> 'legacy') ORDER BY c.id""", (VERSION,)).fetchall()]


def audit_company(conn: psycopg.Connection, company_id: int | list[int] | None = None, *, apply: bool = True, batch: int = 60) -> dict:
    """Check figures against their own page and the same company's other figures: correct the ones whose printed scale
    was not applied, and hold the ones that fail a check or that nothing proves (audit.py).

    `company_id`: one company, a list of them, or None for all.
    Returns {"checked", "held", "new", "released", "companies", "by_rule": {rule: count},
    "changes": [(company_id, id, reason | None)], "fixes": [(company_id, id, old value, new value)], "misfiled": {report id: whose}}.
    A no-op until the API has applied migration 022."""
    out = {"checked": 0, "held": 0, "new": 0, "released": 0, "companies": 0, "by_rule": {}, "rule_of": {}, "changes": [], "fixes": [], "fixed": {},
           "newly": {}, "misfiled": {}, "renamed": 0, "moved": 0, "years": 0, "signals": 0}
    if not checks_ready(conn):
        return out
    if company_id is None:
        ids = [r["id"] for r in conn.execute("SELECT DISTINCT company_id AS id FROM esg.metrics WHERE method <> 'legacy' ORDER BY 1").fetchall()]
    else:
        ids = company_id if isinstance(company_id, list) else [company_id]
    again: list[int] = []
    for i in range(0, len(ids), batch):
        again += _audit_batch(conn, ids[i:i + batch], out, apply)
    # What was corrected (a figure's year or measure, the year a report covers, whose report it is) can settle another figure
    # of the same company: those are looked at once more, so that the next run finds nothing left to change.
    if apply and again:
        second = {k: type(v)() for k, v in out.items()}
        for i in range(0, len(again), batch):
            _audit_batch(conn, again[i:i + batch], second, apply)
        for k in ("new", "released", "renamed", "moved", "years"):
            out[k] += second[k]
        out["held"] += second["new"] - second["released"]
        for k in ("changes", "fixes"):
            out[k] += second[k]
        for k in ("rule_of", "fixed", "newly"):
            out[k].update(second[k])
    return out


def _audit_batch(conn: psycopg.Connection, ids: list[int], out: dict, apply: bool) -> list[int]:
    """One batch of companies; returns those of them in which something was corrected."""
    from .audit import VERSION, settle
    from .directory import aliases_of
    from .evidence import look, starts_without_years
    rows = audit_rows(conn, ids)
    texts = page_texts(conn, {(r["report_id"], r["page"]) for r in rows if r["report_id"] and r["page"]})
    # A table that goes on from the page before has its years there: only for figures with no year above them.
    before = {(r["report_id"], r["page"] - 1) for r in rows if r["report_id"] and (r["page"] or 0) > 1 and starts_without_years(texts.get((r["report_id"], r["page"]), ""), str(r["raw_value"] or "").strip())}
    texts.update(page_texts(conn, before - texts.keys()))
    misfiled = misfiled_reports(rows)
    out["checked"] += len(rows)
    out["misfiled"].update({rid: (o.other or o.verdict) for rid, o in misfiled.items()})
    by_company: dict[int, list[dict]] = {}
    for r in rows:
        by_company.setdefault(r["company_id"], []).append(r)
    changes, fixed, named, moved, dated = [], [], [], [], []
    touched: set[int] = set()
    corrected: list[int] = []
    settled: dict[int, tuple[list[dict], dict]] = {}
    for cid, rs in by_company.items():
        also = [*(rs[0].get("aliases") or []), *aliases_of(rs[0]["name"])]

        def look_at(r: dict, name: str = rs[0]["name"], also: list[str] = also):
            return look(r, texts.get((r["report_id"], r["page"]), ""), before=texts.get((r["report_id"], (r["page"] or 0) - 1)), company=name, aliases=also, doc_year=r.get("report_year"))
        done = settle(rs, sector=rs[0].get("sector"), name=rs[0].get("name"), country=rs[0].get("country"), look_at=look_at,
                      misfiled={rid: o.reason() for rid, o in misfiled.items()})
        checks, fixes = done.holds, done.values
        named.extend((metric, rid) for rid, metric in done.metrics.items())
        moved.extend((year, f"FY{year} (report year)" if rid in done.dated else f"FY{year} (its column's heading)", rid) for rid, year in done.years.items())
        dated.extend((year, rid) for rid, year in done.reports.items())
        out["renamed"] += len(done.metrics)
        out["moved"] += len(done.years)
        out["years"] += len(done.reports)
        if done.metrics or done.years or done.values or done.reports or any(r["report_id"] in misfiled and r["report_status"] == "processed" for r in rs):
            touched.add(cid)
            corrected.append(cid)
        for r in rs:
            if r["id"] in fixes:
                new, note = fixes[r["id"]]
                fixed.append((new, note, r["id"]))
                out["fixes"].append((cid, r["id"], float(r["value"]), new))
                out["fixed"][r["id"]] = f"{r['metric']} {r['fiscal_year']} \"{r.get('raw_value')} {r.get('raw_unit')}\""
        out["held"] += len(checks)
        out["companies"] += bool(checks)
        for rid, (rule, _) in checks.items():
            out["by_rule"][rule] = out["by_rule"].get(rule, 0) + 1
            out["rule_of"][rid] = rule
        settled[cid] = ([{**r, "value": float(fixes[r["id"]][0] if r["id"] in fixes else r["value"]), "metric": done.metrics.get(r["id"], r["metric"]),
                          "fiscal_year": done.years.get(r["id"], r["fiscal_year"]), "report_year": done.reports.get(r["report_id"], r["report_year"])} for r in rs], checks)
        for r in rs:
            want = checks[r["id"]][1] if r["id"] in checks else None
            if want == r["held_reason"]:
                continue
            if want and not r["held_reason"]:
                out["new"] += 1
                out["newly"][r["id"]] = f"{r['metric']} {r['fiscal_year']} \"{str(r.get('raw_value'))[:16]}\" | {(r.get('quote') or '')[:110]}"
            elif not want:
                out["released"] += 1
            changes.append((want, r["id"]))
            touched.add(cid)
            out["changes"].append((cid, r["id"], want))
    if not apply:
        return corrected
    with conn.transaction():
        # Only a worker that knows these rules may lift a hold: migration 022 refuses it to an older copy.
        conn.execute("SELECT set_config('esg.checks', %s, true)", (str(VERSION),))
        # Sent as batches: one round trip per figure took eight minutes for 1,700 changes on 22 Dec.
        with conn.cursor() as cur:
            if named:
                cur.executemany("UPDATE esg.metrics SET metric = %s, is_primary = false WHERE id = %s AND status <> 'verified'", named)
            if moved:
                cur.executemany("UPDATE esg.metrics SET fiscal_year = %s, period_label = %s, is_primary = false WHERE id = %s AND status <> 'verified'", moved)
            if fixed:
                cur.executemany("UPDATE esg.metrics SET value = %s, notes = concat_ws(' ', notes, %s::text) WHERE id = %s AND status <> 'verified'", fixed)
            if changes:
                cur.executemany("UPDATE esg.metrics SET held_reason = %s WHERE id = %s", changes)
            if dated:
                cur.executemany("UPDATE esg.reports SET fiscal_year = %s WHERE id = %s", dated)
            if misfiled:
                cur.executemany("""UPDATE esg.reports SET owner = %s, status = CASE WHEN %s AND status = 'processed' THEN 'misfiled' ELSE status END
                                    WHERE id = %s AND (owner IS DISTINCT FROM %s OR (%s AND status = 'processed'))""",
                                [(Jsonb(o.record()), o.hidden, rid, Jsonb(o.record()), o.hidden) for rid, o in misfiled.items()])
        if (hidden := [rid for rid, o in misfiled.items() if o.hidden]) and has_column(conn, "companies", "hq_source"):
            # The address in somebody else's report is somebody else's too ("BSE" was placed at POWERGRID's in Gurugram).
            conn.execute("""UPDATE esg.companies SET hq_city = NULL, hq_state = NULL, hq_address = NULL, hq_source = NULL, lat = NULL, lng = NULL, location_precision = NULL
                             WHERE (hq_source->>'report_id')::bigint = ANY(%s) AND location_precision IS DISTINCT FROM 'exact'""", (hidden,))
        if touched:
            conn.execute("SELECT esg.recompute_primary(id) FROM unnest(%s::bigint[]) AS t(id)", (sorted(touched),))
        out["signals"] += _renew_signals(conn, ids, settled)
        conn.execute("UPDATE esg.companies SET audit_version = %s WHERE id = ANY(%s) AND audit_version <> %s", (VERSION, ids, VERSION))
    return corrected


def _renew_signals(conn: psycopg.Connection, ids: list[int], settled: dict[int, tuple[list[dict], dict]]) -> int:
    """Make the stored signals about these companies' numbers say what the figures say now (number_signals.py): write the new
    ones, rewrite those that changed, and file the ones nothing supports any more as notes for reviewers. A signal that a
    reviewer has settled stays as it is and is not raised again. Returns how many were written, rewritten or filed."""
    from .flags import RULES_VERSION
    from .number_signals import CODES, SCOPE2, from_figures, still_nil
    if not has_column(conn, "flags", "rules_version"):
        return 0
    stored: dict[int, list[dict]] = {}
    for f in conn.execute("""SELECT f.id, f.company_id, f.code, f.status, f.severity, f.title, f.detail, f.metric_id, f.report_id, f.rules_version, f.evidence, m.metric, m.fiscal_year
                               FROM esg.flags f LEFT JOIN esg.metrics m ON m.id = f.metric_id
                              WHERE f.company_id = ANY(%s) AND f.code = ANY(%s) ORDER BY f.id""", (ids, list(CODES))).fetchall():
        stored.setdefault(f["company_id"], []).append(f)
    changed = 0
    for cid in sorted({*stored, *settled}):
        rows, holds = settled.get(cid, ([], {}))
        have: dict[tuple, list[dict]] = {}
        for f in stored.get(cid, []):
            have.setdefault((f["code"], "ghg_scope2" if f["metric"] in SCOPE2 else f["metric"], f["fiscal_year"]), []).append(f)
        kept: set[int] = set()
        for s in from_figures(rows, holds):
            same = have.get(s.key, [])
            if any(f["status"] != "open" for f in same):
                kept.update(f["id"] for f in same if f["status"] != "open")
                continue
            if not same:
                conn.execute("""INSERT INTO esg.flags (company_id, report_id, metric_id, code, severity, title, detail, evidence, rules_version)
                                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)""", (cid, s.report_id, s.metric_id, s.code, s.severity, s.title, s.detail, Jsonb(s.evidence), RULES_VERSION))
                changed += 1
                continue
            f = same[0]
            kept.add(f["id"])
            if (f["severity"], f["title"], f["detail"], f["metric_id"], f["report_id"], f["rules_version"]) != (s.severity, s.title, s.detail, s.metric_id, s.report_id, RULES_VERSION):
                conn.execute("""UPDATE esg.flags SET severity = %s, title = %s, detail = %s, evidence = %s, metric_id = %s, report_id = %s, rules_version = %s WHERE id = %s""",
                             (s.severity, s.title, s.detail, Jsonb(s.evidence), s.metric_id, s.report_id, RULES_VERSION, f["id"]))
                changed += 1
        nil = [f for fs in have.values() for f in fs if f["status"] == "open" and f["code"] == "SCOPE1_NIL" and still_nil(f, rows, holds)]
        kept.update(f["id"] for f in nil)
        if old := [f["id"] for f in nil if f["rules_version"] < RULES_VERSION]:
            conn.execute("UPDATE esg.flags SET rules_version = %s WHERE id = ANY(%s)", (RULES_VERSION, old))
            changed += len(old)
        gone = [f["id"] for fs in have.values() for f in fs if f["status"] == "open" and f["id"] not in kept]
        if gone:
            conn.execute("UPDATE esg.flags SET code = 'READING_CHECK', severity = 'info', rules_version = %s WHERE id = ANY(%s)", (RULES_VERSION, gone))
            changed += len(gone)
    return changed + repeated_claims(conn, ids)


def repeated_claims(conn: psycopg.Connection, ids: list[int] | None = None) -> int:
    """A claim that a company prints in every report is one signal, on its latest report. The others become notes."""
    from .flags import RULES_VERSION
    from .reflag import CLAIMS
    return conn.execute(
        """UPDATE esg.flags f SET code = 'CLAIM_REPEATED', severity = 'info'
             FROM (SELECT x.id, row_number() OVER (PARTITION BY x.company_id, x.code ORDER BY coalesce(r.fiscal_year, 0) DESC, r.id DESC, x.id DESC) AS n
                     FROM esg.flags x JOIN esg.reports r ON r.id = x.report_id
                    WHERE x.status = 'open' AND x.code = ANY(%s) AND x.rules_version >= %s AND r.status <> 'misfiled'
                      AND (%s::bigint[] IS NULL OR x.company_id = ANY(%s))) o
            WHERE o.id = f.id AND o.n > 1""", (list(CLAIMS), RULES_VERSION, ids, ids)).rowcount


def save_filing(conn: psycopg.Connection, filing, source: str) -> dict:
    """Store the figures of a filing's XBRL data file (xbrl.parse) as their own report and make them the company's
    primary figures (migration 020 ranks them above PDF readings). Read again, a filing replaces its own figures;
    a reviewer's verified figures stay. Returns {"company_id", "report_id", "figures", "created"}."""
    if not has_constraint_value(conn, "metrics_method_check", "xbrl"):
        raise RuntimeError("The API has not applied migration 020 yet; filed data cannot be stored.")
    company = None
    if filing.isin:
        company = conn.execute("SELECT * FROM esg.companies WHERE isin = %s ORDER BY id LIMIT 1", (filing.isin,)).fetchone()
    company = company or resolve_company(conn, filing.company)
    if filing.isin and not company.get("isin"):
        conn.execute("UPDATE esg.companies SET isin = %s WHERE id = %s", (filing.isin, company["id"]))
    known = {r["key"] for r in conn.execute("SELECT key FROM esg.metric_defs").fetchall()}
    with conn.transaction():
        report = conn.execute("SELECT id FROM esg.reports WHERE source_type = 'filing' AND source_url = %s", (source,)).fetchone()
        created = report is None
        if created:
            report = conn.execute(
                """INSERT INTO esg.reports (company_id, source_type, source_url, status, fiscal_year, title, processed_at)
                   VALUES (%s, 'filing', %s, 'processed', %s, %s, now()) RETURNING id""",
                (company["id"], source, filing.fiscal_year, f"BRSR filing FY{filing.fiscal_year} (filed data)")).fetchone()
        else:
            conn.execute("UPDATE esg.reports SET company_id = %s, fiscal_year = %s, processed_at = now() WHERE id = %s",
                         (company["id"], filing.fiscal_year, report["id"]))
        conn.execute("DELETE FROM esg.metrics WHERE report_id = %s AND method = 'xbrl' AND status <> 'verified'", (report["id"],))
        n = 0
        for c in filing.candidates:
            if c.metric not in known:
                continue
            conn.execute(
                """INSERT INTO esg.metrics (company_id, report_id, metric, fiscal_year, value, unit, raw_value, raw_unit, boundary,
                                            page, quote, method, confidence, grounded, status, notes)
                   VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,NULL,%s,'xbrl',%s,true,'extracted',%s)""",
                (company["id"], report["id"], c.metric, c.fiscal_year, c.value, c.unit, c.raw_value, c.raw_unit, c.boundary,
                 c.quote, c.confidence, " ".join(c.notes) or None))
            n += 1
        conn.execute("SELECT esg.recompute_primary(%s)", (company["id"],))
    audit_company(conn, company["id"])
    return {"company_id": company["id"], "report_id": report["id"], "figures": n, "created": created}


def against_the_filing(conn: psycopg.Connection, company_id: int, filing) -> dict:
    """How the figures read from this company's PDFs compare with the ones it filed: the only true measure of the reader there
    is, because nobody read the filing. {"shown": [right, wrong], "held": [right, wrong], "wrong": ["ghg_scope1 2025", ...]}.
    A figure of another boundary (the group, where the filing is about the parent alone) is not compared."""
    out: dict = {"shown": [0, 0], "held": [0, 0], "wrong": []}
    for c in filing.candidates:
        kinds = ["ghg_scope2", "ghg_scope2_location"] if c.metric == "ghg_scope2" else [c.metric]
        for r in conn.execute(
                """SELECT m.value, m.held_reason IS NULL AS shown FROM esg.metrics m JOIN esg.reports r ON r.id = m.report_id
                    WHERE m.company_id = %s AND m.metric = ANY(%s) AND m.fiscal_year = %s AND m.method IN ('table', 'prose', 'llm', 'table+llm') AND m.value IS NOT NULL
                      AND m.status <> 'rejected' AND r.status = 'processed' AND (coalesce(m.boundary, '') = '' OR %s::text IS NULL OR m.boundary = %s)""",
                (company_id, kinds, c.fiscal_year, c.boundary, c.boundary)).fetchall():
            wrong = abs(float(r["value"]) - c.value) > 0.01 * abs(c.value)
            out["shown" if r["shown"] else "held"][wrong] += 1
            if wrong and r["shown"]:
                out["wrong"].append(f"{c.metric} {c.fiscal_year}")
    return out


def random_shown(conn: psycopg.Connection, sample: int) -> list[dict]:
    """Figures the public sees, picked at random, with what a blind reading needs (the weekly spot check)."""
    from .second import MEASURES
    return conn.execute(
        """SELECT m.id, m.metric, m.fiscal_year, m.value, m.raw_value, m.raw_unit, m.quote, m.method, m.period_label, m.report_id, m.page, m.company_id, c.name, c.aliases, r.fiscal_year AS report_year
             FROM esg.public_metrics p JOIN esg.metrics m ON m.id = p.id JOIN esg.reports r ON r.id = m.report_id JOIN esg.companies c ON c.id = m.company_id
            WHERE m.method IN ('table', 'prose', 'llm', 'table+llm') AND m.status = 'extracted' AND m.page IS NOT NULL AND m.raw_value IS NOT NULL AND m.metric = ANY(%s)
            ORDER BY random() LIMIT %s""", (list(MEASURES), sample)).fetchall()


def has_constraint_value(conn: psycopg.Connection, name: str, value: str) -> bool:
    row = conn.execute("SELECT pg_get_constraintdef(oid) AS d FROM pg_constraint WHERE conname = %s", (name,)).fetchone()
    return bool(row and f"'{value}'" in row["d"])


def requeue_report(conn: psycopg.Connection, report_id: int, company_id: int, reason: str) -> bool:
    """Queue a report the worker can fetch by itself, unless it is already waiting."""
    with conn.transaction():
        busy = conn.execute("SELECT 1 FROM esg.jobs WHERE report_id = %s AND status IN ('queued', 'running')", (report_id,)).fetchone()
        if busy:
            return False
        conn.execute("UPDATE esg.reports SET status = 'queued', error = NULL WHERE id = %s", (report_id,))
        conn.execute("INSERT INTO esg.jobs (kind, payload, company_id, report_id, logs) VALUES ('ingest_report', %s, %s, %s, %s)",
                     (Jsonb({"report_id": report_id}), company_id, report_id, Jsonb([{"at": _now(), "level": "info", "message": reason}])))
    return True


def known_source_urls(conn: psycopg.Connection) -> set[str]:
    return {r["source_url"] for r in conn.execute("SELECT source_url FROM esg.reports WHERE source_url IS NOT NULL")}


def register_url_report(conn: psycopg.Connection, *, company: dict, url: str, year_hint: int | None, note: str) -> tuple[int, int]:
    """Queue a report that the worker will download from its public URL."""
    with conn.transaction():
        report_id = conn.execute(
            """INSERT INTO esg.reports (company_id, source_type, source_url, fiscal_year, status)
               VALUES (%s, 'url', %s, %s, 'queued') RETURNING id""",
            (company["id"], url, year_hint),
        ).fetchone()["id"]
        job_id = conn.execute(
            """INSERT INTO esg.jobs (kind, payload, company_id, report_id, logs)
               VALUES ('ingest_report', %s, %s, %s, %s) RETURNING id""",
            (Jsonb({"report_id": report_id}), company["id"], report_id,
             Jsonb([{"at": _now(), "level": "info", "message": note}])),
        ).fetchone()["id"]
    return report_id, job_id


def update_company_facts(conn: psycopg.Connection, company_id: int, *, country: str | None, sector: str | None) -> None:
    conn.execute(
        "UPDATE esg.companies SET country = coalesce(nullif(country, 'Unknown'), %s, country), sector = coalesce(sector, %s) WHERE id = %s",
        (country, sector, company_id),
    )


def resolve_company(conn: psycopg.Connection, name: str, *, country: str | None = None) -> dict:
    slug, key = slugify(name), name_key(name)
    rows = conn.execute(
        "SELECT * FROM esg.companies WHERE slug = %s OR lower(name) = lower(%s) OR slug LIKE %s OR %s = ANY(aliases) LIMIT 50",
        (slug, name, key + "%", name),
    ).fetchall()
    for r in rows:
        if r["slug"] == slug or r["name"].lower() == name.lower() or name in (r.get("aliases") or []):
            return r
    for r in rows:
        if name_key(r["name"]) == key:
            # Keep the plainest spelling as the display name ("X Ltd" over "X LIMITED (formerly Y)").
            if "(" in r["name"] and "(" not in name:
                r = conn.execute(
                    "UPDATE esg.companies SET name = %s, aliases = array_append(array_remove(aliases, %s), %s) WHERE id = %s RETURNING *",
                    (name, r["name"], r["name"], r["id"]),
                ).fetchone()
            return r
    final, i = slug, 2
    while conn.execute("SELECT 1 FROM esg.companies WHERE slug = %s", (final,)).fetchone():
        final, i = f"{slug}-{i}", i + 1
    return conn.execute(
        "INSERT INTO esg.companies (slug, name, country) VALUES (%s, %s, %s) RETURNING *", (final, name, country)
    ).fetchone()


def register_local_report(conn: psycopg.Connection, *, company: dict, path: str, sha256: str, size: int, year_hint: int | None,
                          store_bytes: bytes | None) -> tuple[int, int | None, bool]:
    """Create (or reuse) a report row for a local PDF and enqueue it. Returns (report_id, job_id, created)."""
    existing = conn.execute(
        "SELECT id, status FROM esg.reports WHERE company_id = %s AND file_sha256 = %s", (company["id"], sha256)
    ).fetchone()
    if existing and existing["status"] in ("processed", "queued", "processing", "misfiled"):
        return existing["id"], None, False
    with conn.transaction():
        if existing:
            report_id = existing["id"]
        else:
            report_id = conn.execute(
                """INSERT INTO esg.reports (company_id, source_type, file_name, file_sha256, file_size, fiscal_year, status)
                   VALUES (%s, 'local', %s, %s, %s, %s, 'queued') RETURNING id""",
                (company["id"], path.replace("\\", "/").split("/")[-1][:250], sha256, size, year_hint),
            ).fetchone()["id"]
        if store_bytes is not None:
            conn.execute("INSERT INTO esg.report_files (report_id, content) VALUES (%s, %s) ON CONFLICT DO NOTHING", (report_id, store_bytes))
        conn.execute("UPDATE esg.reports SET status = 'queued', error = NULL WHERE id = %s", (report_id,))
        job_id = conn.execute(
            """INSERT INTO esg.jobs (kind, payload, company_id, report_id, logs)
               VALUES ('ingest_report', %s, %s, %s, %s) RETURNING id""",
            (Jsonb({"report_id": report_id, "local_path": path}), company["id"], report_id,
             Jsonb([{"at": _now(), "level": "info", "message": f"Registered local file {path}"}])),
        ).fetchone()["id"]
    return report_id, job_id, True


def delete_report(conn: psycopg.Connection, report_id: int, *, reason: str) -> None:
    """Remove a report and everything read from it (used for empty reports that turn out not to be reports)."""
    with conn.transaction():
        row = conn.execute("DELETE FROM esg.reports WHERE id = %s RETURNING company_id", (report_id,)).fetchone()
        if row:
            conn.execute("SELECT esg.recompute_primary(%s)", (row["company_id"],))
            conn.execute("INSERT INTO esg.audit_log (actor, action, entity, entity_id, data) VALUES ('worker', 'delete_report', 'report', %s, %s)",
                         (report_id, Jsonb({"reason": reason})))
