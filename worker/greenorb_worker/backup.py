"""A copy of the database in one file, and the way back.

The figures exist in one place, a hosted database on a free plan that keeps no backups of its own for more than a few
hours. A wrong command, a lost account or somebody with the password could take months of work with it. `backup` writes
the tables to a .zip that lives on your own computer; `restore` puts one into an empty database.

By default the copy leaves out what can be made again from the PDFs (page text, page snapshots, stored files) and the
queue: that keeps it at some tens of megabytes. `everything=True` takes those too.
"""
from __future__ import annotations

import json
import zipfile
from datetime import datetime, timezone
from pathlib import Path

import psycopg
from psycopg import sql

FORMAT = 1
# In the order they can be loaded: a table comes after the ones it points to.
CORE = ("metric_defs", "companies", "reports", "metrics", "flags", "products", "audit_log", "worker_state")
REBUILT = ("chunks", "page_images", "report_files", "jobs", "workers")


class BackupError(RuntimeError):
    pass


def _columns(conn: psycopg.Connection, table: str) -> list[str]:
    """The table's own columns; those the database computes itself are left out."""
    return [r["column_name"] for r in conn.execute(
        """SELECT column_name FROM information_schema.columns
            WHERE table_schema = 'esg' AND table_name = %s AND is_generated = 'NEVER' ORDER BY ordinal_position""", (table,)).fetchall()]


def _migrations(conn: psycopg.Connection) -> list[str]:
    if conn.execute("SELECT to_regclass('esg.schema_migrations') IS NULL AS missing").fetchone()["missing"]:
        return []
    return [r["version"] for r in conn.execute("SELECT version FROM esg.schema_migrations ORDER BY version").fetchall()]


def backup(conn: psycopg.Connection, path: Path, *, everything: bool = False) -> dict:
    """Write the copy and return its table of contents. It is written under another name first: a file that carries the
    final name is complete."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_name(path.name + ".part")
    contents: dict = {"format": FORMAT, "made": datetime.now(timezone.utc).isoformat(timespec="seconds"), "everything": everything, "tables": {}}
    with conn.transaction():
        conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")      # every table as it was at one moment
        contents["migrations"] = _migrations(conn)
        with zipfile.ZipFile(part, "w", zipfile.ZIP_DEFLATED, compresslevel=6, allowZip64=True) as z:
            for table in CORE + (REBUILT if everything else ()):
                cols = _columns(conn, table)
                if not cols:
                    continue
                q = sql.SQL("COPY (SELECT {} FROM {}) TO STDOUT").format(sql.SQL(", ").join(map(sql.Identifier, cols)), sql.Identifier("esg", table))
                with conn.cursor() as cur, z.open(f"{table}.copy", "w", force_zip64=True) as out:
                    with cur.copy(q) as rows:
                        for block in rows:
                            out.write(bytes(block))
                    n = cur.rowcount
                contents["tables"][table] = {"columns": cols, "rows": n}
            z.writestr("contents.json", json.dumps(contents, indent=2))
    if zipfile.ZipFile(part).testzip() is not None:
        raise BackupError("The file could not be read back; nothing was kept.")
    part.replace(path)
    return contents


def contents_of(path: Path) -> dict:
    with zipfile.ZipFile(path) as z:
        out = json.loads(z.read("contents.json"))
    if out.get("format") != FORMAT:
        raise BackupError(f"This file has format {out.get('format')}, and this version reads format {FORMAT}.")
    return out


def restore(conn: psycopg.Connection, path: Path) -> dict:
    """Load a copy into a database whose tables exist (the API makes them when it starts) and hold no companies yet.
    All or nothing: when anything does not fit, the database stays as it was."""
    contents = contents_of(path)
    if conn.execute("SELECT to_regclass('esg.companies') IS NULL AS missing").fetchone()["missing"]:
        raise BackupError("The database has no GreenOrb tables yet. Start the API on it once; that creates them.")
    if conn.execute("SELECT EXISTS (SELECT 1 FROM esg.companies) AS used").fetchone()["used"]:
        raise BackupError("This database already holds companies. A copy is only loaded into an empty one, so that nothing is overwritten.")
    loaded: dict[str, int] = {}
    with conn.transaction(), zipfile.ZipFile(path) as z:
        conn.execute("SELECT set_config('esg.checks', 'restore', true)")          # figures keep the state they were saved with
        for table in CORE + REBUILT:
            if table not in contents["tables"]:
                continue
            here = _columns(conn, table)
            cols = contents["tables"][table]["columns"]
            if (gone := [c for c in cols if c not in here]):
                raise BackupError(f"{table}: this database has no column {', '.join(gone)}. It is older than the copy; deploy the current API first.")
            if table in ("metric_defs", "worker_state"):
                conn.execute(sql.SQL("DELETE FROM {}").format(sql.Identifier("esg", table)))      # filled by the migrations: the copy's rows replace them
            q = sql.SQL("COPY {} ({}) FROM STDIN").format(sql.Identifier("esg", table), sql.SQL(", ").join(map(sql.Identifier, cols)))
            with conn.cursor() as cur, z.open(f"{table}.copy") as src:
                with cur.copy(q) as out:
                    while (block := src.read(1 << 20)):
                        out.write(block)
                loaded[table] = cur.rowcount
            if loaded[table] != contents["tables"][table]["rows"]:
                raise BackupError(f"{table}: {loaded[table]} rows were loaded and the copy lists {contents['tables'][table]['rows']}.")
            if "id" in cols and conn.execute("SELECT pg_get_serial_sequence(%s, 'id') AS name", (f"esg.{table}",)).fetchone()["name"]:
                conn.execute(sql.SQL("SELECT setval(pg_get_serial_sequence({}, 'id'), greatest((SELECT max(id) FROM {}), 1))").format(
                    sql.Literal(f"esg.{table}"), sql.Identifier("esg", table)))      # new rows go on after the loaded ones
    return loaded
