"""Scratch: copy what the checks need from the live database into a database on this machine. Reads the live one only."""
import os
import sys
import time

import psycopg
from psycopg import sql

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from greenorb_worker import db
from greenorb_worker.backup import CORE, _columns

live = db.connect(os.environ["LIVE_URL"])
here = db.connect(os.environ["DATABASE_URL"])
print("live", live.execute("SELECT max(version) AS v FROM esg.schema_migrations").fetchone()["v"], "| copy", here.execute("SELECT max(version) AS v FROM esg.schema_migrations").fetchone()["v"])
PAGES = "WHERE (report_id, page) IN (SELECT report_id, page FROM esg.metrics WHERE page IS NOT NULL UNION SELECT report_id, page FROM esg.flags WHERE page IS NOT NULL)"
moved = 0
with live.transaction():
    live.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
    here.execute("SET session_replication_role = replica")
    for table in (*CORE, "chunks"):
        cols = [c for c in _columns(here, table) if c in _columns(live, table) and c != "embedding"]
        if not cols:
            print(f"{table:14} not there yet")
            continue
        left = [c for c in _columns(live, table) if c not in cols]
        names = sql.SQL(", ").join(map(sql.Identifier, cols))
        t0 = time.time()
        here.execute(sql.SQL("DELETE FROM {}").format(sql.Identifier("esg", table)))
        out = sql.SQL("COPY (SELECT {} FROM {} {}) TO STDOUT").format(names, sql.Identifier("esg", table), sql.SQL(PAGES if table == "chunks" else ""))
        with live.cursor() as a, here.cursor() as b:
            with a.copy(out) as src, b.copy(sql.SQL("COPY {} ({}) FROM STDIN").format(sql.Identifier("esg", table), names)) as dst:
                for block in src:
                    moved += len(block)
                    dst.write(block)
            n = b.rowcount
        if "id" in cols and here.execute("SELECT pg_get_serial_sequence(%s, 'id') AS s", (f"esg.{table}",)).fetchone()["s"]:
            here.execute(sql.SQL("SELECT setval(pg_get_serial_sequence({}, 'id'), greatest((SELECT max(id) FROM {}), 1))").format(sql.Literal(f"esg.{table}"), sql.Identifier("esg", table)))
        print(f"{table:14} {n:>7} rows {time.time() - t0:5.1f}s", ("left out: " + ", ".join(left)) if left else "")
print(f"{moved / 1e6:.1f} MB copied")
here.execute("ANALYZE")
