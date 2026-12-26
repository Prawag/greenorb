"""Facts about the companies in the directory that no report states outright (data/companies.csv), and reports that were
filed under the wrong one (data/report_owners.csv).

The directory grew from file names and seed lists, so 345 companies had no country, Apple and Amazon no sector, Ford
and Boeing were listed under Canada, and "BASF" and "BASF SE" were two companies with half the reports each. `plan` compares the list with what is
stored; `tidy` applies it. Each fact is written once: a run with nothing to change reads one small row and stops.
"""
from __future__ import annotations

import csv
import hashlib
import re
from functools import lru_cache
from pathlib import Path

from psycopg.types.json import Jsonb

from .geo import locate
from .owner import same_name, to_move

DATA = Path(__file__).resolve().parent / "data" / "companies.csv"
OWNERS = DATA.with_name("report_owners.csv")


@lru_cache(maxsize=1)
def facts() -> list[dict]:
    with DATA.open(encoding="utf-8") as fh:
        return [{**r, "also_known_as": [a.strip() for a in (r["also_known_as"] or "").split(";") if a.strip()]}
                for r in csv.DictReader(line for line in fh if line.strip() and not line.startswith("#"))]


def aliases_of(name: str) -> list[str]:
    """Other names the company prints in its own reports."""
    return next((r["also_known_as"] for r in facts() if name.lower() in (r["company"].lower(), (r.get("name") or "").lower())), [])


def plan(companies: list[dict]) -> dict[str, list]:
    """What the list would change. `companies` are rows with id, name, country, hq_city, hq_state, sector and aliases."""
    by_name = {c["name"].strip().lower(): c for c in companies}
    out: dict[str, list] = {"country": [], "city": [], "sector": [], "aliases": [], "name": [], "merge": [], "unknown": []}
    for f in facts():
        c = by_name.get(f["company"].strip().lower()) or by_name.get((f.get("name") or "-").strip().lower())
        if c is None:
            out["unknown"].append(f["company"])
            continue
        if f["country"] and f["country"] != c["country"]:
            out["country"].append((c["id"], c["name"], c["country"], f["country"]))
        if f.get("city") and (at := locate(f"{f['city']}, {f['country'] or c['country'] or ''}")) and (at.city, at.state or None) != (c.get("hq_city"), c.get("hq_state") or None):
            out["city"].append((c["id"], c["name"], c.get("hq_city"), at))
        if f.get("sector") and f["sector"] != c.get("sector"):
            out["sector"].append((c["id"], c["name"], f["sector"]))
        new = [a for a in f["also_known_as"] if a not in (c["aliases"] or []) and a != c["name"]]
        if new:
            out["aliases"].append((c["id"], c["name"], new))
        if f.get("name") and f["name"] != c["name"]:
            out["name"].append((c["id"], c["name"], f["name"]))
        if f["same_as"]:
            keep = by_name.get(f["same_as"].strip().lower())
            if keep is None:
                out["unknown"].append(f["same_as"])
            elif keep["id"] != c["id"]:
                out["merge"].append((keep["id"], keep["name"], c["id"], c["name"]))
    return out


def reports_to_move(conn) -> list[tuple[int, str, int, str]]:
    """(report, the company it is filed under, the company it belongs to, its name) for the reports on the list that are
    still in the wrong place. A company is found by its name or by another name it is known by."""
    listed = {int(r["report"]): r for r in to_move()}
    if not listed:
        return []
    filed = conn.execute("""SELECT r.id, r.file_name, r.company_id, c.name FROM esg.reports r JOIN esg.companies c ON c.id = r.company_id
                             WHERE r.id = ANY(%s) ORDER BY r.id""", (list(listed),)).fetchall()
    out = []
    for r in filed:
        want = listed[r["id"]]
        if (r["file_name"] or "").strip().lower() != want["file"].strip().lower() or same_name(r["name"], want["entry"]):
            continue
        to = conn.execute("""SELECT id, name FROM esg.companies WHERE lower(name) = lower(%s) OR %s = ANY(aliases)
                              ORDER BY (lower(name) = lower(%s)) DESC, id LIMIT 1""", (want["entry"], want["entry"], want["entry"])).fetchone()
        if to and to["id"] != r["company_id"]:
            out.append((r["id"], r["name"], to["id"], to["name"]))
    return out


def tidy(conn, *, apply: bool, force: bool = False) -> dict[str, list] | None:
    """Apply the list. None when it has been applied already and no company has been added since."""
    if conn.execute("SELECT to_regclass('esg.worker_state') IS NULL AS missing").fetchone()["missing"]:
        return None
    count = conn.execute("SELECT count(*) AS n FROM esg.companies").fetchone()["n"]
    mark = {"list": hashlib.sha256(DATA.read_bytes() + OWNERS.read_bytes()).hexdigest()[:16], "companies": count}
    done = conn.execute("SELECT value FROM esg.worker_state WHERE key = 'directory'").fetchone()
    if done and done["value"] == mark and not force:
        return None
    todo = plan(conn.execute("SELECT id, name, country, hq_city, hq_state, sector, aliases FROM esg.companies").fetchall())
    todo["report"] = [] if apply else reports_to_move(conn)
    if apply:
        with conn.transaction():
            for cid, _name, _old, country in todo["country"]:
                conn.execute("UPDATE esg.companies SET country = %s, audit_version = 0 WHERE id = %s", (country, cid))
            for cid, _name, _old, at in todo["city"]:
                # Without hq_source, a later report does not move it again; coordinates a reviewer entered stay.
                conn.execute("""UPDATE esg.companies SET hq_city = %s, hq_state = nullif(%s, ''), lat = %s, lng = %s, location_precision = 'city', hq_address = NULL, hq_source = NULL
                                 WHERE id = %s AND location_precision IS DISTINCT FROM 'exact'""", (at.city, at.state, at.lat, at.lng, cid))
            for cid, _name, sector in todo["sector"]:
                conn.execute("UPDATE esg.companies SET sector = %s, audit_version = 0 WHERE id = %s", (sector, cid))
            for cid, _name, new in todo["aliases"]:
                conn.execute("UPDATE esg.companies SET aliases = aliases || %s::text[] WHERE id = %s", (new, cid))
            for keep, _keep_name, dup, _dup_name in todo["merge"]:
                conn.execute("SELECT esg.merge_company(%s, %s)", (keep, dup))
            for cid, old, new in todo["name"]:
                known = [] if re.match(r"\s*(?:19|20)\d\d[\s_-]", old) else [" ".join(old.split())]        # a file name is no other name of the company
                conn.execute("UPDATE esg.companies SET name = %s, aliases = array(SELECT DISTINCT a FROM unnest(aliases || %s::text[]) a WHERE a <> %s) WHERE id = %s", (new, known, new, cid))
            for move in reports_to_move(conn):                 # after the merges: they settle which entry is which
                if conn.execute("SELECT esg.move_report(%s, %s) AS moved", (move[0], move[2])).fetchone()["moved"]:
                    todo["report"].append(move)
            mark["companies"] = conn.execute("SELECT count(*) AS n FROM esg.companies").fetchone()["n"]
            conn.execute("""INSERT INTO esg.worker_state (key, value) VALUES ('directory', %s)
                            ON CONFLICT (key) DO UPDATE SET value = excluded.value, updated_at = now()""", (Jsonb(mark),))
    return todo
