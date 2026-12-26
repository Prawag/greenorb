"""Queue behaviour against a real Postgres (set TEST_DATABASE_URL; skipped otherwise, like the API tests)."""
import os
from pathlib import Path

import pytest

from greenorb_worker import db, pipeline
from greenorb_worker.config import Settings
from greenorb_worker.fetch import FetchError, http_error
from greenorb_worker.llm import LLMClient

URL = os.environ.get("TEST_DATABASE_URL")
MIGRATIONS = Path(__file__).resolve().parents[2] / "Backend" / "migrations"


def test_http_errors_are_sorted_into_transient_and_final():
    for status in (408, 425, 429, 500, 502, 503, 504):
        e = http_error(status)
        assert e.transient and e.code == "fetch_transient", status
    for status in (400, 401, 403, 404, 410):
        e = http_error(status)
        assert not e.transient and e.code == "fetch_http", status
    assert FetchError("x").transient is False


@pytest.fixture(scope="module")
def conn():
    if not URL:
        pytest.skip("TEST_DATABASE_URL not set")
    c = db.connect(URL)
    c.execute("DROP SCHEMA IF EXISTS esg CASCADE")
    for f in sorted(MIGRATIONS.glob("*.sql")):
        if not f.name.endswith(".optional.sql"):
            c.execute(f.read_text(encoding="utf-8"))
    db._COLUMNS.clear()
    yield c
    c.close()


def _report(conn, name, *, status="queued", url="https://example.com/r.pdf", **cols):
    company = db.resolve_company(conn, name)
    rid = conn.execute("INSERT INTO esg.reports (company_id, source_type, source_url, status) VALUES (%s, 'url', %s, %s) RETURNING id",
                       (company["id"], url, status)).fetchone()["id"]
    for k, v in cols.items():
        conn.execute(f"UPDATE esg.reports SET {k} = %s WHERE id = %s", (v, rid))
    return company["id"], rid


def _job(conn, company_id, report_id, **cols):
    jid = conn.execute("INSERT INTO esg.jobs (kind, payload, company_id, report_id) VALUES ('ingest_report', %s, %s, %s) RETURNING id",
                       (db.Jsonb({"report_id": report_id}), company_id, report_id)).fetchone()["id"]
    for k, v in cols.items():
        conn.execute(f"UPDATE esg.jobs SET {k} = %s WHERE id = %s", (v, jid))
    return jid


def _row(conn, table, row_id):
    return conn.execute(f"SELECT * FROM esg.{table} WHERE id = %s", (row_id,)).fetchone()


def test_a_job_that_keeps_killing_the_worker_is_failed_not_requeued(conn):
    c1, r1 = _report(conn, "Poison Pdf Co", status="processing")
    c2, r2 = _report(conn, "Slow Worker Co", status="processing")
    stale = "now() - interval '2 hours'"
    poison = _job(conn, c1, r1, status="running", attempts=3)
    unlucky = _job(conn, c2, r2, status="running", attempts=1)
    fresh = _job(conn, c2, r2, status="running", attempts=3)
    conn.execute(f"UPDATE esg.jobs SET locked_at = {stale} WHERE id IN (%s, %s)", (poison, unlucky))
    conn.execute("UPDATE esg.jobs SET locked_at = now() WHERE id = %s", (fresh,))

    assert db.requeue_stale(conn, 30) == 1
    p = _row(conn, "jobs", poison)
    assert (p["status"], p["error_code"]) == ("failed", "crash") and p["finished_at"] is not None
    assert (_row(conn, "reports", r1)["status"], _row(conn, "reports", r1)["error_code"]) == ("failed", "crash")
    assert _row(conn, "jobs", unlucky)["status"] == "queued"
    assert _row(conn, "jobs", fresh)["status"] == "running"
    assert db.requeue_stale(conn, 30) == 0  # nothing loops
    conn.execute("UPDATE esg.jobs SET status = 'cancelled' WHERE status IN ('queued', 'running')")


def _run(conn, monkeypatch, error):
    c, r = _report(conn, f"Fetch {error.code} Co {id(error)}")
    _job(conn, c, r)
    job = db.claim_job(conn, "test")

    def boom(*_a, **_k):
        raise error

    monkeypatch.setattr(pipeline, "fetch_pdf", boom)
    s = Settings(database_url="unused", worker_id="test", embeddings_provider="none", llm_providers=[])
    outcome = pipeline.process_job(conn, job, s, LLMClient(s))
    return outcome, _row(conn, "jobs", job["id"]), _row(conn, "reports", r)


def test_a_busy_source_is_retried_and_a_missing_one_is_final(conn, monkeypatch):
    outcome, job, report = _run(conn, monkeypatch, http_error(503))
    assert outcome == "retry"
    assert (job["status"], job["error_code"]) == ("queued", "fetch_transient")
    assert job["run_after"] > job["created_at"] and report["status"] != "failed"
    conn.execute("UPDATE esg.jobs SET status = 'cancelled' WHERE id = %s", (job["id"],))

    outcome, job, report = _run(conn, monkeypatch, http_error(404))
    assert outcome == "failed"
    assert (job["status"], job["error_code"], report["status"], report["error_code"]) == ("failed", "fetch_http", "failed", "fetch_http")

    outcome, job, _ = _run(conn, monkeypatch, FetchError("The URL did not return a PDF.", code="not_pdf"))
    assert (outcome, job["error_code"]) == ("failed", "not_pdf")


def test_reports_that_missed_the_llm_are_read_again_within_limits(conn):
    old = "now() - interval '1 day'"
    ids = {}
    for name, llm_status, url in [("Missed A", "unavailable", "https://example.com/a.pdf"), ("Missed B", "not_configured", "https://example.com/b.pdf"),
                                  ("Read Fine", "used", "https://example.com/c.pdf"), ("Local Only", "unavailable", None)]:
        c, r = _report(conn, name, status="processed", url=url, llm_status=llm_status)
        conn.execute(f"UPDATE esg.reports SET processed_at = {old} WHERE id = %s", (r,))
        ids[name] = (c, r)
    c, recent = _report(conn, "Missed Recently", status="processed", llm_status="unavailable")
    conn.execute("UPDATE esg.reports SET processed_at = now() WHERE id = %s", (recent,))
    c, worn = _report(conn, "Missed Too Often", status="processed", llm_status="unavailable")
    conn.execute(f"UPDATE esg.reports SET processed_at = {old} WHERE id = %s", (worn,))
    for _ in range(4):
        _job(conn, c, worn, status="succeeded")

    assert db.requeue_llm_missed(conn, 1) == 1
    assert db.requeue_llm_missed(conn, 10) == 1
    queued = {r["report_id"] for r in conn.execute("SELECT report_id FROM esg.jobs WHERE status = 'queued'").fetchall()}
    assert queued == {ids["Missed A"][1], ids["Missed B"][1]}
    assert _row(conn, "reports", ids["Missed A"][1])["status"] == "queued"
    assert db.requeue_llm_missed(conn, 10) == 0  # already waiting
    assert db.requeue_llm_missed(conn, 0) == 0


def test_suspects_lists_tiny_totals_and_requeues_only_fetchable_reports(conn):
    from greenorb_worker.units import SUSPECT_BELOW
    c, r = _report(conn, "Tiny Water Co", status="processed")
    c2, r2 = _report(conn, "Tiny Local Co", status="processed", url=None)
    for company, report, value in ((c, r, 12.5), (c2, r2, 3.0), (c, r, 450000.0)):
        conn.execute("""INSERT INTO esg.metrics (company_id, report_id, metric, fiscal_year, value, unit, method, confidence, grounded, is_primary)
                        VALUES (%s, %s, 'water_withdrawal', %s, %s, 'm3', 'table', 0.8, true, true)""",
                     (company, report, 2025 if value < 1000 else 2024, value))
    rows = db.suspect_metrics(conn, SUSPECT_BELOW)
    assert {(x["company"], x["value"], x["refetchable"]) for x in rows} == {("Tiny Water Co", 12.5, True), ("Tiny Local Co", 3.0, False)}
    assert db.requeue_report(conn, r, c, "again") is True
    assert db.requeue_report(conn, r, c, "again") is False


def test_fill_adds_esg_pages_left_out_by_the_old_limit(conn):
    from greenorb_worker.__main__ import fill_pages
    from tests.conftest import make_pdf
    esg = [(40, 60 + 12 * i, f"Scope 1 emissions line {i}: 8,56,{400 + i} tCO2e, energy consumption and water withdrawal assured") for i in range(12)]
    plain = [(40, 60 + 12 * i, f"Directors report line {i} about the board and its committees this year") for i in range(12)]
    data = make_pdf([plain, esg, esg, plain])
    c, r = _report(conn, "Fill Pages Co", status="processed")
    conn.execute("INSERT INTO esg.chunks (report_id, company_id, page, ord, content) VALUES (%s, %s, 2, 0, 'kept as it was')", (r, c))
    s = Settings(database_url="unused", worker_id="test")
    assert fill_pages(conn, {"id": r, "company_id": c}, data, s) == 1
    pages = [x["page"] for x in conn.execute("SELECT DISTINCT page FROM esg.chunks WHERE report_id = %s ORDER BY page", (r,)).fetchall()]
    assert pages == [2, 3]
    assert conn.execute("SELECT content FROM esg.chunks WHERE report_id = %s AND page = 2", (r,)).fetchone()["content"] == "kept as it was"
    assert fill_pages(conn, {"id": r, "company_id": c}, data, s) == 0


def test_headquarters_are_saved_but_reviewer_coordinates_are_kept(conn):
    from greenorb_worker.geo import best_hq, hq_in_text
    text = "4. Registered office address: Example House, Fort, Mumbai - 400 001\n5. Corporate address: Plot 7, Bistupur, Jamshedpur - 831 001, Jharkhand\n6. E-mail: x@example.com"
    hq = best_hq(hq_in_text(text, 3))
    c, r = _report(conn, "Placed By Filing Co", status="processed")
    assert db.save_hq(conn, c, r, hq) is True
    row = _row(conn, "companies", c)
    assert (row["hq_city"], row["hq_state"], row["location_precision"], row["country"]) == ("Jamshedpur", "Jharkhand", "city", "India")
    assert abs(row["lat"] - 22.80) < 0.05 and row["hq_source"]["page"] == 3 and row["hq_source"]["kind"] == "corporate"
    exact, r2 = _report(conn, "Placed By Reviewer Co", status="processed")
    conn.execute("UPDATE esg.companies SET lat = 1, lng = 2, location_precision = 'exact' WHERE id = %s", (exact,))
    assert db.save_hq(conn, exact, r2, hq) is False
    assert _row(conn, "companies", exact)["lat"] == 1
    # The backfill finds the address in stored page text.
    c3, r3 = _report(conn, "Placed From Text Co", status="processed")
    conn.execute("INSERT INTO esg.chunks (report_id, company_id, page, ord, content) VALUES (%s, %s, 3, 0, %s)", (r3, c3, text))
    assert c3 in {x["id"] for x in db.unplaced_companies(conn)} and c not in {x["id"] for x in db.unplaced_companies(conn)}
    assert db.address_passages(conn, c3)[0]["page"] == 3


def test_snapshots_are_stored_and_replaced(conn):
    from greenorb_worker.snapshots import Snapshot
    c, r = _report(conn, "Snapshot Co", status="processed")
    assert db.save_snapshots(conn, r, [Snapshot(4, 900, 1274, b"abc", [{"metric": "ghg_scope1", "fiscal_year": 2025, "raw": "1", "rects": []}]), Snapshot(9, 900, 1274, b"de")]) == 2
    assert db.save_snapshots(conn, r, None) == 0                      # None leaves what is stored
    assert conn.execute("SELECT count(*) AS n FROM esg.page_images WHERE report_id = %s", (r,)).fetchone()["n"] == 2
    assert db.save_snapshots(conn, r, [Snapshot(4, 900, 1274, b"xyz")]) == 1
    rows = conn.execute("SELECT page, content FROM esg.page_images WHERE report_id = %s", (r,)).fetchall()
    assert [(x["page"], bytes(x["content"])) for x in rows] == [(4, b"xyz")]
    conn.execute("INSERT INTO esg.metrics (company_id, report_id, metric, fiscal_year, value, unit, raw_value, page, method) VALUES (%s,%s,'ghg_scope1',2025,5,'tCO2e','5',4,'table')", (c, r))
    assert [(f.metric, f.page, f.raw_value) for f in db.stored_figures(conn, r)] == [("ghg_scope1", 4, "5")]


def test_heartbeat_records_and_updates_a_worker(conn):
    assert db.heartbeat(conn, "w:1", state="idle", version="4.0.0", llm="groq(x)", mode="run") is True
    first = conn.execute("SELECT * FROM esg.workers WHERE id = 'w:1'").fetchone()
    assert db.heartbeat(conn, "w:1", state="working", jobs_done=3) is True
    row = conn.execute("SELECT * FROM esg.workers WHERE id = 'w:1'").fetchone()
    assert (row["state"], row["jobs_done"], row["version"], row["llm"], row["mode"]) == ("working", 3, "4.0.0", "groq(x)", "run")
    assert row["last_seen"] >= first["last_seen"] and row["started_at"] == first["started_at"]


def test_trim_keeps_cited_pages_and_the_best_snapshot(conn):
    from greenorb_worker.snapshots import Snapshot
    c, r = _report(conn, "Trim Co", status="processed")
    esg = "Scope 1 emissions tCO2e energy water withdrawal waste assured. " * 20     # dense in ESG terms
    plain = "The board met and reviewed the committees and their charters. " * 20
    for page, text in [(3, plain), (5, esg), (6, esg), (7, plain), (8, plain)]:
        conn.execute("INSERT INTO esg.chunks (report_id, company_id, page, ord, content) VALUES (%s, %s, %s, 0, %s)", (r, c, page, text))
    conn.execute("""INSERT INTO esg.metrics (company_id, report_id, metric, fiscal_year, value, unit, method, page)
                    VALUES (%s, %s, 'ghg_scope1', 2025, 5000, 'tCO2e', 'table', 3)""", (c, r))            # page 3 is cited
    db.save_snapshots(conn, r, [Snapshot(3, 900, 1274, b"x" * 30_000, [{"raw": "1"}, {"raw": "2"}]), Snapshot(5, 900, 1274, b"y" * 30_000, [{"raw": "3"}])])
    page_chars = len(esg)
    plan = db.trim_plan(conn, text_chars=2 * page_chars + 10, snapshot_bytes=40_000)
    assert (plan["text_pages"], plan["image_pages"]) == (3, 1)
    db.trim_apply(conn)
    pages = [x["page"] for x in conn.execute("SELECT page FROM esg.chunks WHERE report_id = %s ORDER BY page", (r,)).fetchall()]
    assert pages == [3, 5]                                                       # the cited page, then the densest that fits
    assert [x["page"] for x in conn.execute("SELECT page FROM esg.page_images WHERE report_id = %s", (r,)).fetchall()] == [3]
    assert db.trim_plan(conn, text_chars=2 * page_chars + 10, snapshot_bytes=40_000)["text_pages"] == 0


def test_storage_tight_compares_with_the_limit(conn):
    from types import SimpleNamespace
    mb = db.database_mb(conn)
    assert db.storage_tight(conn, SimpleNamespace(storage_limit_mb=int(mb) + 100, storage_reserve_mb=64)) is False
    assert db.storage_tight(conn, SimpleNamespace(storage_limit_mb=int(mb) + 10, storage_reserve_mb=64)) is True
    assert [t["name"] for t in db.storage_report(conn)]


def test_suspects_include_years_impossible_values_and_water_per_employee(conn):
    from greenorb_worker.units import SUSPECT_BELOW
    c, r = _report(conn, "Suspect Patterns Co", status="processed")
    add = lambda metric, fy, value, raw, unit="tCO2e", primary=True: conn.execute(
        """INSERT INTO esg.metrics (company_id, report_id, metric, fiscal_year, value, unit, raw_value, method, confidence, grounded, is_primary)
           VALUES (%s, %s, %s, %s, %s, %s, %s, 'table', 0.9, true, %s)""", (c, r, metric, fy, value, unit, raw, primary))
    add("ghg_scope1", 2023, 2023e6, "2023")
    add("ghg_scope1", 2025, 48500, "48,500")
    add("intensity_ghg_revenue", 2025, 2.441e9, "244.10", "tCO2e/INR crore")
    add("water_withdrawal", 2025, 5892.2, "5,892.20", "m3")
    add("employees_total", 2025, 15138, "15,138", "people")
    got = {(x["metric"], x["fiscal_year"]) for x in db.suspect_metrics(conn, SUSPECT_BELOW) if x["company"] == "Suspect Patterns Co"}
    assert got == {("ghg_scope1", 2023), ("intensity_ghg_revenue", 2025), ("water_withdrawal", 2025)}


MB = 1048576


def _sized(name, total, heap, indexes):
    return {"table": name, "total": total * MB, "heap_kept": heap * MB,
            "indexes": [{"name": n, "bytes": b * MB, "rebuilt": r * MB, "owned": o, "def": "", "method": "", "col": None} for n, b, r, o in indexes]}


def test_compaction_plan_never_needs_more_room_than_there_is():
    chunks = _sized("esg.chunks", 370, 40, [("pk", 4, 1, True), ("gin", 120, 20, False), ("hnsw", 60, 10, False)])
    images = _sized("esg.page_images", 73, 52, [("pk", 1, 0.5, True)])
    # Plenty of room: both rewritten as they are, the bigger gain first.
    steps = db.plan_compaction([images, chunks], 500 * MB)
    assert [(s["table"], s["action"]) for s in steps] == [("esg.chunks", "rewrite"), ("esg.page_images", "rewrite")]
    # Almost full, as on 20 Dec: the text table fits only with its search indexes dropped first, and the room
    # its rewrite frees then lets the snapshots be rewritten too.
    steps = db.plan_compaction([images, chunks], 6 * MB)
    assert [(s["table"], s["action"]) for s in steps] == [("esg.chunks", "rewrite-without-indexes"), ("esg.page_images", "rewrite")]
    assert [i["name"] for i in steps[0]["drop"]] == ["gin", "hnsw"] and steps[0]["need"] == 41 * MB
    # No room and nothing to drop: vacuum only, and the size is not promised to fall.
    steps = db.plan_compaction([images], -10 * MB)
    assert steps[0]["action"] == "vacuum" and steps[0]["after"] == images["total"]
    # Nothing to gain: no step.
    assert db.plan_compaction([_sized("esg.page_images", 10, 9.5, [])], 500 * MB) == []


def _seed_pages(conn, name, pages, *, cited=()):
    import random
    rng = random.Random(name)
    words = ("scope emissions energy water waste board committee revenue tonnes plant renewable policy audit "
             "kilolitres gigajoules supplier training safety community governance risk").split()
    c, r = _report(conn, name, status="processed")
    for page in range(1, pages + 1):
        text = " ".join(rng.choice(words) + str(rng.randint(0, 999)) for _ in range(450))
        conn.execute("INSERT INTO esg.chunks (report_id, company_id, page, ord, content) VALUES (%s, %s, %s, 0, %s)", (r, c, page, text))
    for page in cited:
        conn.execute("""INSERT INTO esg.metrics (company_id, report_id, metric, fiscal_year, value, unit, method, page)
                        VALUES (%s, %s, 'ghg_scope1', 2025, 5000, 'tCO2e', 'table', %s)""", (c, r, page))
    return c, r


def _chunk_indexes(conn):
    return sorted(i["name"].removeprefix("esg.") for i in db.table_indexes(conn, "esg.chunks"))


def test_compaction_shrinks_the_table_and_rebuilds_its_indexes(conn):
    _seed_pages(conn, "Compact Co", 300, cited=(7, 9))
    indexes = _chunk_indexes(conn)
    assert {"chunks_tsv_idx", "chunks_report_idx", "chunks_company_idx", "chunks_pkey"} <= set(indexes)
    db.trim_plan(conn, text_chars=20_000, snapshot_bytes=40_000)
    planned = next(t for t in db.measure_tables(conn, trimmed=True) if t["table"] == "esg.chunks")
    assert planned["rows_kept"] < planned["rows"] and planned["heap_kept"] > 0
    assert all(i["rebuilt"] < i["bytes"] for i in planned["indexes"] if i["bytes"] > 65536)
    rows_before = conn.execute("SELECT count(*) AS n FROM esg.chunks").fetchone()["n"]
    n_text, _ = db.trim_apply(conn)
    assert n_text > 250
    t = next(t for t in db.measure_tables(conn, trimmed=False) if t["table"] == "esg.chunks")
    assert t["rows"] == rows_before - n_text
    step = {"table": "esg.chunks", "action": "rewrite-without-indexes", "drop": [i for i in t["indexes"] if not i["owned"]]}
    db.compact(conn, step)
    after = conn.execute("SELECT pg_total_relation_size('esg.chunks') AS b").fetchone()["b"]
    assert after < t["total"] / 2
    assert _chunk_indexes(conn) == indexes and db.pending_index_defs(conn) == []
    assert conn.execute("SELECT count(*) AS n FROM esg.chunks").fetchone()["n"] == t["rows"]


def test_a_failed_rewrite_still_rebuilds_the_dropped_indexes(conn):
    indexes = _chunk_indexes(conn)
    t = next(t for t in db.measure_tables(conn, trimmed=False) if t["table"] == "esg.chunks")
    step = {"table": "esg.chunks", "action": "rewrite-without-indexes", "drop": [i for i in t["indexes"] if not i["owned"]]}

    class FullServer:                                   # the rewrite fails as Neon fails it past its size limit
        def execute(self, sql, *args):
            if sql.startswith("VACUUM FULL"):
                raise RuntimeError("could not extend file because project size limit (512 MB) has been exceeded")
            return conn.execute(sql, *args)

    with pytest.raises(RuntimeError):
        db.compact(FullServer(), step)
    assert _chunk_indexes(conn) == indexes and db.pending_index_defs(conn) == []
    # An interrupted run leaves what it dropped recorded in the database; the next run, on any machine, rebuilds it.
    tsv = next(i for i in t["indexes"] if i["name"].endswith("chunks_tsv_idx"))
    conn.execute("INSERT INTO esg.storage_pending (name, def) VALUES (%s, %s)", (tsv["name"], tsv["def"]))
    conn.execute(f"DROP INDEX {tsv['name']}")
    assert db.pending_index_defs(conn) == [(tsv["name"], tsv["def"])]
    assert db.restore_indexes(conn, db.pending_index_defs(conn)) == []
    assert _chunk_indexes(conn) == indexes and db.pending_index_defs(conn) == []


def test_server_size_and_limit_read_from_the_server(conn):
    assert db.cluster_mb(conn) >= db.database_mb(conn) > 0
    assert db.size_limit_mb(conn, 512) == 512                       # plain Postgres has no neon.max_cluster_size
    names = [t["name"] for t in db.storage_report(conn)]
    assert "chunks" in names and all({"heap_mb", "toast_mb", "index_mb"} <= set(t) for t in db.storage_report(conn))


def _flag(conn, c, r, code, *, metric_id=None, severity="low", evidence=None, version=None, status="open"):
    cols = "company_id, report_id, metric_id, code, severity, title, evidence, status" + (", rules_version" if version else "")
    vals = [c, r, metric_id, code, severity, code.lower(), db.Jsonb(evidence or {}), status] + ([version] if version else [])
    return conn.execute(f"INSERT INTO esg.flags ({cols}) VALUES ({', '.join(['%s'] * len(vals))}) RETURNING id", vals).fetchone()["id"]


def _metric(conn, c, r, metric, fy, value, *, page=10, method="table", primary=True, status="extracted", checked=False):
    mid = conn.execute(
        """INSERT INTO esg.metrics (company_id, report_id, metric, fiscal_year, value, unit, raw_value, method, page, confidence, grounded, is_primary, status)
           VALUES (%s,%s,%s,%s,%s,'tCO2e',%s,%s,%s,0.9,true,%s,%s) RETURNING id""",
        (c, r, metric, fy, value, f"{value:,.0f}", method, page, primary, status)).fetchone()["id"]
    if checked:
        _passed(conn, c)
    return mid


def _passed(conn, c):
    """As if every figure of the company had passed its checks."""
    with conn.transaction():
        conn.execute("SELECT set_config('esg.checks', '1', true)")
        conn.execute("UPDATE esg.metrics SET held_reason = NULL WHERE company_id = %s", (c,))


def _page(conn, c, r, page, text):
    conn.execute("INSERT INTO esg.chunks (report_id, company_id, page, ord, content) VALUES (%s,%s,%s,%s,%s)", (r, c, page, page, text))


def _from_table(conn, c, r, metric, label, years, values, *, page=10, unit="tonnes", factor=1.0, stored=None):
    """The figures of one row, as the table reader stores them: {year: id}."""
    row = " ".join(f"{v:,}" for v in values)
    ids = {}
    for y, v in zip(years, values):
        ids[y] = conn.execute(
            """INSERT INTO esg.metrics (company_id, report_id, metric, fiscal_year, period_label, value, unit, raw_value, raw_unit, quote, method, page, confidence, grounded)
               VALUES (%s,%s,%s,%s,%s,%s,'tCO2e',%s,%s,%s,'table',%s,0.9,true) RETURNING id""",
            (c, r, metric, y, str(y), (stored or {}).get(y, v * factor), f"{v:,}", unit, f"{label} | {row}", page)).fetchone()["id"]
    return ids


def _held(conn, *ids):
    return [r["held_reason"] for r in conn.execute("SELECT id, held_reason FROM esg.metrics WHERE id = ANY(%s) ORDER BY array_position(%s::bigint[], id)", (list(ids), list(ids))).fetchall()]


def test_only_checked_signals_about_the_company_are_public(conn):
    from greenorb_worker.flags import RULES_VERSION, Flag
    c, r = _report(conn, "Public Flags Co", status="processed", fiscal_year=2025)
    old_signal = _flag(conn, c, r, "NET_ZERO_NO_INTERIM")              # raised under the old rules: hidden until re-checked
    _flag(conn, c, r, "NO_GHG_DATA", severity="medium")                # a note on our reading: never public
    _flag(conn, c, r, "SCOPE3_NOT_REPORTED")                           # a disclosure fact: never counted as a flag
    reviewed = _flag(conn, c, r, "RESTATEMENT", status="confirmed")    # a reviewer decided: stays
    db.insert_flag(conn, c, r, None, Flag("NEUTRALITY_VIA_OFFSETS", "low", "t", "d"))
    public = {x["code"]: x["rules_version"] for x in conn.execute("SELECT code, rules_version FROM esg.public_flags WHERE company_id = %s", (c,)).fetchall()}
    assert public == {"RESTATEMENT": 1, "NEUTRALITY_VIA_OFFSETS": RULES_VERSION}
    summary = conn.execute("SELECT open_flags, open_material_flags, confirmed_flags FROM esg.company_summary WHERE company_id = %s", (c,)).fetchone()
    assert (summary["open_flags"], summary["open_material_flags"], summary["confirmed_flags"]) == (1, 0, 1)
    assert [f["id"] for f in db.stored_signals(conn, RULES_VERSION) if f["company_id"] == c] == [old_signal]
    assert reviewed


def test_reflag_files_a_claim_that_is_not_the_companys(conn):
    from greenorb_worker.__main__ import cmd_reflag
    from greenorb_worker.config import Settings
    from greenorb_worker.flags import RULES_VERSION
    c, r = _report(conn, "Reflag Co", status="processed", fiscal_year=2025)
    europe = _flag(conn, c, r, "NEUTRALITY_VIA_OFFSETS", evidence={"page": 7, "quote": "Europe sets the goal of becoming the first carbon-neutral continent by 2050"})
    own = _flag(conn, c, r, "NEUTRALITY_VIA_OFFSETS", evidence={"page": 8, "quote": "We have remained carbon neutral since 2020, retiring credits on a ton-for-ton basis."})
    settings = Settings(database_url=URL, worker_id="t")
    public = lambda: [x["id"] for x in conn.execute("SELECT id FROM esg.public_flags WHERE company_id = %s", (c,)).fetchall()]  # noqa: E731
    assert cmd_reflag(settings, None, apply=False) == 0 and public() == []                    # a dry run
    assert cmd_reflag(settings, None, apply=True) == 0 and public() == [own]
    got = conn.execute("SELECT code, severity, rules_version FROM esg.flags WHERE id = %s", (europe,)).fetchone()
    assert (got["code"], got["severity"], got["rules_version"]) == ("CLAIM_UNCONFIRMED", "info", RULES_VERSION)
    assert [f for f in db.stored_signals(conn, RULES_VERSION) if f["company_id"] == c] == []          # nothing left to check


def test_stored_levels_of_assurance_are_judged_again_once(conn):
    from test_flags import LIMITED as LIMITED_STATEMENT
    conn.execute("DELETE FROM esg.worker_state WHERE key = 'assurance'")
    c, ferrari = _report(conn, "Ferrari Like Co", status="processed", fiscal_year=2024)
    _, without = _report(conn, "Trimmed Co", status="processed", fiscal_year=2024)
    _, true = _report(conn, "Core Co", status="processed", fiscal_year=2024)
    _, small = _report(conn, "Trimmed Limited Co", status="processed", fiscal_year=2024)
    _, bond = _report(conn, "Bond Co", status="processed", fiscal_year=2024)
    conn.execute("UPDATE esg.reports SET assurance_level = 'reasonable', assurance_page = 9, assurance_provider = 'KPMG' WHERE id = ANY(%s)", ([ferrari, without, true],))
    conn.execute("UPDATE esg.reports SET assurance_level = 'limited', assurance_page = 4 WHERE id = ANY(%s)", ([small, bond],))
    _page(conn, c, bond, 4, "Based on the limited assurance procedures conducted, the proceeds of the Sustainability Bonds were used as described.")
    _page(conn, c, ferrari, 9, LIMITED_STATEMENT + " Deloitte")
    _page(conn, c, true, 9, LIMITED_STATEMENT)
    _page(conn, c, true, 20, "15. Type of assurance obtained: Reasonable assurance for BRSR Core indicators, DNV")
    level = lambda r: tuple(conn.execute("SELECT assurance_level, assurance_page, assurance_provider FROM esg.reports WHERE id = %s", (r,)).fetchone().values())  # noqa: E731
    assert db.recheck_assurance(conn, apply=False)["reasonable -> limited"] >= 1 and level(ferrari)[0] == "reasonable"             # a dry run
    assert db.recheck_assurance(conn, apply=True)
    assert level(ferrari) == ("limited", 9, "Deloitte") and level(true) == ("reasonable", 20, "DNV")
    assert level(without) == ("unknown", 9, "KPMG") and level(small) == ("limited", 4, None) and level(bond) == ("unknown", None, None)
    assert db.recheck_assurance(conn, apply=True) is None                                                                            # once


def test_a_claim_printed_every_year_is_one_signal(conn):
    from greenorb_worker.__main__ import cmd_reflag
    from greenorb_worker.config import Settings
    c, r1 = _report(conn, "Every Year Co", status="processed", fiscal_year=2023)
    r2 = conn.execute("INSERT INTO esg.reports (company_id, source_type, status, fiscal_year) VALUES (%s, 'url', 'processed', 2024) RETURNING id", (c,)).fetchone()["id"]
    said = {"page": 8, "quote": "We have remained carbon neutral since 2020, retiring credits on a ton-for-ton basis."}
    first, second = (_flag(conn, c, r, "NEUTRALITY_VIA_OFFSETS", evidence=said) for r in (r1, r2))
    assert cmd_reflag(Settings(database_url=URL, worker_id="t"), None, apply=True) == 0
    assert [x["id"] for x in conn.execute("SELECT id FROM esg.public_flags WHERE company_id = %s", (c,)).fetchall()] == [second]
    assert conn.execute("SELECT code FROM esg.flags WHERE id = %s", (first,)).fetchone()["code"] == "CLAIM_REPEATED"


def test_a_nil_scope_1_stays_public_under_newer_rules_only_when_the_row_prints_it(conn):
    from greenorb_worker.flags import RULES_VERSION
    c, r = _report(conn, "Nil Co", status="processed", fiscal_year=2025)
    _page(conn, c, r, 10, "GHG emissions (tonnes CO2e) 2024 2025\nScope 2 emissions 45,606 45,466")
    _from_table(conn, c, r, "ghg_scope2", "Scope 2 emissions", (2024, 2025), (45_606, 45_466))
    s1 = conn.execute("INSERT INTO esg.metrics (company_id, report_id, metric, fiscal_year, unit, method, page) VALUES (%s, %s, 'ghg_scope1', 2025, 'tCO2e', 'table', 10) RETURNING id", (c, r)).fetchone()["id"]
    nil = _flag(conn, c, r, "SCOPE1_NIL", metric_id=s1, evidence={"page": 10, "quote": "Scope 1 emissions | tCO2e | - -"}, version=RULES_VERSION - 1)
    db.audit_company(conn, c)
    assert [(x["id"], x["rules_version"]) for x in conn.execute("SELECT id, rules_version FROM esg.public_flags WHERE company_id = %s", (c,)).fetchall()] == [(nil, RULES_VERSION)]
    conn.execute("UPDATE esg.flags SET evidence = %s WHERE id = %s", (db.Jsonb({"page": 10, "quote": "Scope 1 emissions | 274 4 272 4 -1%"}), nil))
    db.audit_company(conn, c)
    assert conn.execute("SELECT code FROM esg.flags WHERE id = %s", (nil,)).fetchone()["code"] == "READING_CHECK"


def test_stored_signals_follow_the_figures(conn):
    """BHP: "Location-based Scope 2 is 5.00 tCO2e" stood beside a figure that had been corrected to five million."""
    from greenorb_worker.flags import RULES_VERSION
    c, r = _report(conn, "Follow Co", status="processed", fiscal_year=2025)
    _page(conn, c, r, 10, "GHG emissions (tonnes CO2e) 2024 2025\nScope 1 emissions 45,606 92,466")
    ids = _from_table(conn, c, r, "ghg_scope1", "Scope 1 emissions", (2024, 2025), (45_606, 92_466))
    stale = _flag(conn, c, r, "YOY_SWING", metric_id=ids[2025], version=1)
    gone = _flag(conn, c, r, "RESTATEMENT", metric_id=ids[2024], version=RULES_VERSION)
    dry = db.audit_company(conn, c, apply=False)
    assert dry["signals"] == 0
    assert db.audit_company(conn, c)["signals"] == 2
    rows = {f["id"]: f for f in conn.execute("SELECT * FROM esg.flags WHERE company_id = %s", (c,)).fetchall()}
    assert rows[stale]["title"].startswith("Scope 1 rose by 103%") and rows[stale]["rules_version"] == RULES_VERSION and rows[stale]["severity"] == "medium"
    assert (rows[gone]["code"], rows[gone]["severity"]) == ("READING_CHECK", "info")
    assert [f["id"] for f in conn.execute("SELECT id FROM esg.public_flags WHERE company_id = %s", (c,)).fetchall()] == [stale]
    assert db.audit_company(conn, c)["signals"] == 0                                                        # stable
    conn.execute("UPDATE esg.flags SET status = 'dismissed' WHERE id = %s", (stale,))
    assert db.audit_company(conn, c)["signals"] == 0                                                        # a reviewer's word is not raised again
    conn.execute("DELETE FROM esg.flags WHERE company_id = %s", (c,))
    assert db.audit_company(conn, c)["signals"] == 1 and conn.execute("SELECT count(*) AS n FROM esg.public_flags WHERE company_id = %s", (c,)).fetchone()["n"] == 1


def test_claim_flags_are_replaced_from_the_full_document_but_reviewed_ones_stay(conn):
    from greenorb_worker.flags import Flag
    c, r = _report(conn, "Claims Co", status="processed")
    _flag(conn, c, r, "NET_ZERO_NO_INTERIM", severity="medium")
    _flag(conn, c, r, "CLAIM_UNCONFIRMED", severity="info")
    _flag(conn, c, r, "NEUTRALITY_VIA_OFFSETS", status="dismissed")
    _flag(conn, c, r, "YOY_SWING")
    n = db.replace_claim_flags(conn, {"id": r, "company_id": c}, [Flag("NEUTRALITY_VIA_OFFSETS", "low", "t", "d"), Flag("NET_ZERO_NO_INTERIM", "low", "t", "d")])
    rows = sorted((x["code"], x["status"]) for x in conn.execute("SELECT code, status FROM esg.flags WHERE report_id = %s", (r,)).fetchall())
    assert n == 1 and rows == [("NET_ZERO_NO_INTERIM", "open"), ("NEUTRALITY_VIA_OFFSETS", "dismissed"), ("YOY_SWING", "open")]


def test_figures_that_disagree_with_the_companys_other_years_leave_public_pages(conn):
    c, r = _report(conn, "Held Co", status="processed", fiscal_year=2025)
    years = (2022, 2023, 2024, 2025)
    _page(conn, c, r, 10, "GHG emissions (tonnes CO2e) 2022 2023 2024 2025\nScope 1 emissions 2,300,000 2,260 2,350,000 2,400,000\n"
                          "Scope 2 emissions 1,200,000 1,210,000 1,250,000 1,300,000\nTotal Scope 1 and 2 emissions 3,500,000 1,212,260 3,600,000 245,000,000")
    ids = _from_table(conn, c, r, "ghg_scope1", "Scope 1 emissions", years, (2_300_000, 2_260, 2_350_000, 2_400_000))
    _from_table(conn, c, r, "ghg_scope2", "Scope 2 emissions", years, (1_200_000, 1_210_000, 1_250_000, 1_300_000))
    total = _from_table(conn, c, r, "ghg_scope12_total", "Total Scope 1 and 2 emissions", years, (3_500_000, 1_212_260, 3_600_000, 245_000_000))[2025]
    public = lambda: {x["id"] for x in conn.execute("SELECT id FROM esg.public_metrics WHERE company_id = %s", (c,)).fetchall()}  # noqa: E731
    assert public() == set()                                          # nothing is public before its check
    dry = db.audit_company(conn, c, apply=False)
    assert dry["held"] == 2 and public() == set()                     # a dry run changes nothing
    res = db.audit_company(conn, c)
    assert (res["held"], res["released"]) == (2, 10)
    assert ids[2023] not in public() and total not in public() and ids[2024] in public()
    summary = conn.execute("SELECT scope1, scope12 FROM esg.company_summary WHERE company_id = %s", (c,)).fetchone()
    assert (summary["scope1"], summary["scope12"]) == (2_400_000, 3_700_000)            # the parts stand in for the held total
    from greenorb_worker.units import SUSPECT_BELOW
    assert {x["id"] for x in db.suspect_metrics(conn, SUSPECT_BELOW) if x["company"] == "Held Co"} == {ids[2023], total}
    # A verified figure is never held.
    conn.execute("UPDATE esg.metrics SET status = 'verified' WHERE id = %s", (total,))
    res = db.audit_company(conn, c)
    assert res["released"] == 1 and total in public() and ids[2023] not in public()
    assert db.audit_company(conn, c)["changes"] == []


def test_stored_figures_are_corrected_held_by_their_label_and_take_their_signals_with_them(conn):
    from greenorb_worker.flags import RULES_VERSION
    c, r = _report(conn, "Checked Co", status="processed", fiscal_year=2022)
    _page(conn, c, r, 10, "Emissions 2022\nScope 1 emissions (Thousand MT) 45,611.5\nScope 2 emissions (thousand tonnes CO2e) 70,909,500.5\nTotal energy delivered (PJ) 1,157")
    scaled = _from_table(conn, c, r, "ghg_scope1", "Scope 1 emissions (Thousand MT)", (2022,), (45_611.5,), unit="Thousand MT")[2022]
    unfit = _from_table(conn, c, r, "ghg_scope2", "Scope 2 emissions (thousand tonnes CO2e)", (2022,), (70_909_500.5,), unit="thousand tonnes CO2e")[2022]
    delivered = _from_table(conn, c, r, "energy_total", "Total energy delivered (PJ)", (2022,), (1_157,), unit="PJ", factor=277_777.7778)[2022]
    signal = _flag(conn, c, r, "YOY_SWING", metric_id=delivered, version=RULES_VERSION)
    public_flags = lambda: {x["id"] for x in conn.execute("SELECT id FROM esg.public_flags WHERE company_id = %s", (c,)).fetchall()}  # noqa: E731
    dry = db.audit_company(conn, c, apply=False)
    assert [(f[1], f[2], f[3]) for f in dry["fixes"]] == [(scaled, 45_611.5, 45_611_500.0)]
    assert conn.execute("SELECT value FROM esg.metrics WHERE id = %s", (scaled,)).fetchone()["value"] == 45_611.5   # a dry run changes nothing
    db.audit_company(conn, c)
    row = conn.execute("SELECT value, notes, raw_value, held_reason FROM esg.metrics WHERE id = %s", (scaled,)).fetchone()
    assert row["value"] == 45_611_500 and "Corrected from" in row["notes"] and row["raw_value"] == "45,611.5" and row["held_reason"] is None
    kept = conn.execute("SELECT value, held_reason FROM esg.metrics WHERE id = %s", (unfit,)).fetchone()
    assert kept["value"] == 70_909_500.5 and kept["held_reason"]                        # a correction beyond any company is not made
    assert "delivered" in _held(conn, delivered)[0] and signal not in public_flags()    # the signal leaves with its figure
    again = db.audit_company(conn, c)
    assert again["fixes"] == [] and again["changes"] == []                              # corrected once, then stable
    assert _row(conn, "flags", signal)["code"] == "READING_CHECK"                       # kept for reviewers


def test_an_older_worker_cannot_publish_what_the_checks_hold(conn):
    c, r = _report(conn, "Old Laptop Co", status="processed", fiscal_year=2024)
    mid = _metric(conn, c, r, "ghg_scope1", 2024, 123_456)              # no page text: nothing proves it
    assert _held(conn, mid) == ["Waiting for its check."]
    assert db.stale_companies(conn).count(c) == 1
    db.audit_company(conn, c)
    reason = _held(conn, mid)[0]
    assert reason and reason != "Waiting for its check." and c not in db.stale_companies(conn)
    conn.execute("UPDATE esg.metrics SET held_reason = NULL WHERE id = %s", (mid,))     # what a copy without these checks would do
    assert _held(conn, mid) == [reason]
    new = _metric(conn, c, r, "ghg_scope3", 2024, 9_999, primary=False)                 # it reads a report: the company is checked again
    assert _held(conn, new) == ["Waiting for its check."] and c in db.stale_companies(conn)
    conn.execute("UPDATE esg.metrics SET status = 'verified', held_reason = NULL WHERE id = %s", (mid,))
    assert _held(conn, mid) == [None]                                                   # a reviewer can


def test_a_report_of_somebody_else_is_not_shown_and_a_reviewer_can_bring_it_back(conn):
    c, r = _report(conn, "Bank Of Somewhere", status="processed", fiscal_year=2024, file_name="bank_of_somewhere_2024.pdf")
    text = "GHG emissions (tonnes CO2e) 2023 2024\nScope 1 emissions 1,100 1,200"
    _page(conn, c, r, 10, text)
    ids = _from_table(conn, c, r, "ghg_scope1", "Scope 1 emissions", (2023, 2024), (1_100, 1_200))
    db.audit_company(conn, c)
    assert _held(conn, *ids.values()) == [None, None]
    conn.execute("UPDATE esg.companies SET hq_city = 'Gurugram', lat = 28, lng = 77, location_precision = 'city', hq_source = %s WHERE id = %s", (db.Jsonb({"report_id": r}), c))
    from greenorb_worker.owner import Owner
    said = lambda o: conn.execute("UPDATE esg.reports SET owner = %s WHERE id = %s", (db.Jsonb(o.record()), r))  # noqa: E731
    said(Owner("other", other="Bank of Elsewhere", other_pages=40, pages=60))
    db.audit_company(conn, c)
    assert _row(conn, "reports", r)["status"] == "misfiled"
    assert _row(conn, "companies", c)["hq_city"] is None                               # the address was somebody else's too
    assert all("Bank of Elsewhere" in x for x in _held(conn, *ids.values()))
    assert conn.execute("SELECT count(*) AS n FROM esg.public_metrics WHERE company_id = %s", (c,)).fetchone()["n"] == 0
    assert conn.execute("SELECT report_count FROM esg.company_summary WHERE company_id = %s", (c,)).fetchone()["report_count"] == 0
    assert db.audit_company(conn, c)["changes"] == []
    said(Owner("own", by="reviewer"))
    conn.execute("UPDATE esg.reports SET status = 'processed' WHERE id = %s", (r,))
    db.audit_company(conn, c)
    assert _held(conn, *ids.values()) == [None, None] and _row(conn, "reports", r)["status"] == "processed"


def test_a_year_and_a_measure_are_put_right_and_the_newest_reading_stays_primary(conn):
    c, r = _report(conn, "Moved Co", status="processed", fiscal_year=2024)
    _page(conn, c, r, 10, "Emissions (tonnes CO2e) 2024 2023 Change\nGross location-based Scope 2 GHG emissions 24,421 35,855 -32%\n"
                          "Share of renewable electricity in total electricity 61% 58%")
    swapped = {y: conn.execute(
        """INSERT INTO esg.metrics (company_id, report_id, metric, fiscal_year, period_label, value, unit, raw_value, raw_unit, quote, method, page, confidence, grounded, is_primary)
           VALUES (%s,%s,'ghg_scope2_location',%s,%s,%s,'tCO2e',%s,'tonnes','Gross location-based Scope 2 GHG emissions | 24,421 35,855 -32%%','table',10,0.9,true,true) RETURNING id""",
        (c, r, y, str(y), float(v.replace(",", "")), v)).fetchone()["id"] for y, v in ((2023, "24,421"), (2024, "35,855"))}
    share = conn.execute(
        """INSERT INTO esg.metrics (company_id, report_id, metric, fiscal_year, period_label, value, unit, raw_value, raw_unit, quote, method, page, confidence, grounded, is_primary)
           VALUES (%s,%s,'energy_renewable_pct',2024,'2024',61,'%%','61%%','%%','Share of renewable electricity in total electricity | 61%% 58%%','table',10,0.9,true,true) RETURNING id""", (c, r)).fetchone()["id"]
    res = db.audit_company(conn, c)
    assert (res["moved"], res["renamed"]) == (2, 1)
    rows = {x["id"]: x for x in conn.execute("SELECT * FROM esg.metrics WHERE company_id = %s", (c,)).fetchall()}
    assert rows[swapped[2023]]["fiscal_year"] == 2024 and rows[swapped[2024]]["fiscal_year"] == 2023
    assert rows[share]["metric"] == "electricity_renewable_pct"
    assert all(x["is_primary"] and x["held_reason"] is None for x in rows.values())
    again = db.audit_company(conn, c)
    assert (again["changes"], again["moved"], again["renamed"]) == ([], 0, 0)


def test_a_held_reading_is_only_primary_when_there_is_no_other(conn):
    c, old = _report(conn, "Two Readings Co", status="processed", fiscal_year=2023)
    new = conn.execute("INSERT INTO esg.reports (company_id, source_type, source_url, status, fiscal_year) VALUES (%s, 'url', 'https://e.com/n.pdf', 'processed', 2024) RETURNING id", (c,)).fetchone()["id"]
    a = _metric(conn, c, old, "waste_generated", 2023, 500, primary=False)
    b = _metric(conn, c, new, "waste_generated", 2023, 900, primary=False)
    with conn.transaction():
        conn.execute("SELECT set_config('esg.checks', '1', true)")
        conn.execute("UPDATE esg.metrics SET held_reason = NULL WHERE id = %s", (a,))
    primary = lambda: [x["id"] for x in conn.execute("SELECT id FROM esg.metrics WHERE company_id = %s AND is_primary", (c,)).fetchall()]  # noqa: E731
    conn.execute("SELECT esg.recompute_primary(%s)", (c,))
    assert primary() == [a]
    conn.execute("UPDATE esg.metrics SET status = 'verified' WHERE id = %s", (b,))
    conn.execute("SELECT esg.recompute_primary(%s)", (c,))
    assert primary() == [b]


def test_the_directory_is_put_right_once_and_a_merge_keeps_everything(conn, monkeypatch):
    from greenorb_worker import directory
    keep, r1 = _report(conn, "Alpha Works", status="processed", fiscal_year=2023)
    dup, r2 = _report(conn, "Alpha Works Holdings Oy", status="processed", fiscal_year=2024, url="https://example.com/2.pdf")
    if keep == dup:
        pytest.skip("both names already resolve to one company")
    _metric(conn, dup, r2, "waste_generated", 2024, 700, primary=False)
    conn.execute("INSERT INTO esg.products (company_id, report_id, ord, name) VALUES (%s, %s, 0, 'Pumps')", (dup, r2))
    monkeypatch.setattr(directory, "facts", lambda: [
        {"company": "Alpha Works", "country": "Finland", "city": "Helsinki", "sector": "Capital goods", "also_known_as": ["AWX"], "same_as": ""},
        {"company": "Alpha Works Holdings Oy", "country": "Finland", "also_known_as": [], "same_as": "Alpha Works"},
        {"company": "Nobody Here", "country": "Peru", "also_known_as": [], "same_as": ""}])
    todo = directory.tidy(conn, apply=False)
    assert len(todo["merge"]) == 1 and _row(conn, "companies", dup)                    # a dry run changes nothing
    directory.tidy(conn, apply=True)
    assert _row(conn, "companies", dup) is None
    k = _row(conn, "companies", keep)
    assert (k["country"], k["hq_city"], k["sector"]) == ("Finland", "Helsinki", "Capital goods") and {"AWX", "Alpha Works Holdings Oy"} <= set(k["aliases"]) and k["audit_version"] == 0
    for table in ("reports", "metrics", "products"):
        assert conn.execute(f"SELECT count(*) AS n FROM esg.{table} WHERE company_id = %s AND ({'id' if table == 'reports' else 'report_id'}) = %s", (keep, r2)).fetchone()["n"] == 1, table
    assert directory.tidy(conn, apply=True) is None                                    # nothing new: one small row is read
    _report(conn, "Somebody New Plc")
    assert directory.tidy(conn, apply=True) is not None                                # a new company: looked at again


def test_a_misfiled_report_moves_to_the_company_it_belongs_to(conn, monkeypatch):
    from greenorb_worker import directory, owner
    wrong, r = _report(conn, "Sugar Infotech", status="processed", fiscal_year=2024)
    right, _ = _report(conn, "sugar holdings", status="processed", fiscal_year=2023, url="https://example.com/s.pdf")
    conn.execute("UPDATE esg.reports SET file_name = 'sugar_infotech_2024.pdf', file_sha256 = 'abc' WHERE id = %s", (r,))
    conn.execute("UPDATE esg.companies SET hq_city = 'Lagos', hq_source = %s, location_precision = 'city' WHERE id = %s", (db.Jsonb({"report_id": r}), wrong))
    _page(conn, wrong, r, 10, "GHG emissions (tCO2e) 2023 2024\nScope 1 emissions 1,100 1,200")
    ids = _from_table(conn, wrong, r, "ghg_scope1", "Scope 1 emissions", (2023, 2024), (1_100, 1_200))
    row = {"report": str(r), "file": "sugar_infotech_2024.pdf", "company": "Sugar Infotech", "whose": "Sugar Holdings", "entry": "Sugar Holdings", "how": ""}
    monkeypatch.setattr(owner, "_list", lambda: {(r, row["file"]): row})
    monkeypatch.setattr(directory, "facts", lambda: [{"company": "sugar holdings", "name": "Sugar Holdings", "country": "", "also_known_as": [], "same_as": ""}])
    db.audit_company(conn, wrong)
    assert _row(conn, "reports", r)["status"] == "misfiled" and all("another organisation" in h for h in _held(conn, *ids.values()))
    assert [m[0] for m in directory.tidy(conn, apply=False)["report"]] == [r]
    todo = directory.tidy(conn, apply=True)
    assert [m[0] for m in todo["report"]] == [r] and _row(conn, "companies", right)["name"] == "Sugar Holdings"
    moved = _row(conn, "reports", r)
    assert (moved["company_id"], moved["status"]) == (right, "processed") and _row(conn, "companies", wrong)["hq_city"] is None
    db.audit_company(conn, [wrong, right])
    assert _row(conn, "reports", r)["status"] == "processed" and _held(conn, *ids.values()) == [None, None]       # its own there
    assert conn.execute("SELECT count(*) AS n FROM esg.public_metrics WHERE company_id = %s", (wrong,)).fetchone()["n"] == 0
    assert directory.reports_to_move(conn) == []


def test_a_report_is_not_moved_to_a_company_that_has_it(conn):
    a, r = _report(conn, "Copy One", status="processed", fiscal_year=2024)
    b, x = _report(conn, "Copy Two", status="processed", fiscal_year=2024, url="https://example.com/c.pdf")
    conn.execute("UPDATE esg.reports SET file_sha256 = 'same' WHERE id = ANY(%s)", ([r, x],))
    assert conn.execute("SELECT esg.move_report(%s, %s) AS moved", (r, b)).fetchone()["moved"] is False
    assert _row(conn, "reports", r)["company_id"] == a


def test_which_pages_a_second_reader_is_shown(conn):
    from greenorb_worker import second
    before = {(p["report_id"], p["page"]) for p in db.pages_to_read_again(conn, 1000)}
    c, r = _report(conn, "Second Look Co", status="processed", fiscal_year=2024)
    shown = _from_table(conn, c, r, "ghg_scope1", "Scope 1", (2023, 2024), (1_100, 1_200), page=11)
    waits = _from_table(conn, c, r, "ghg_scope3", "Scope 3", (2024,), (9_000,), page=12)
    other = _from_table(conn, c, r, "energy_total", "Total energy", (2024,), (5_000,), page=13)
    with conn.transaction():
        conn.execute("SELECT set_config('esg.checks', 'test', true)")
        conn.execute("UPDATE esg.metrics SET held_reason = NULL WHERE id = ANY(%s)", (list(shown.values()),))
        conn.execute("UPDATE esg.metrics SET held_reason = 'Not shown until it is confirmed: the year is not printed over it.' WHERE id = ANY(%s)", (list(waits.values()),))
        conn.execute("UPDATE esg.metrics SET held_reason = 'Not shown until it is confirmed: 4 rows of the page carry this label, and nothing says this one is the whole company''s.' WHERE id = ANY(%s)", (list(other.values()),))
    asked = lambda: {p["page"] for p in db.pages_to_read_again(conn, 1000) if p["report_id"] == r}  # noqa: E731
    assert asked() == {11, 12} and (r, 11) not in before
    db.save_second(conn, {i: {"v": second.VERSION, "by": "t", "figures": []} for i in shown.values()})
    assert asked() == {12}                                                              # read once, not asked again


def test_what_waits_is_read_before_what_is_shown(conn):
    c, r = _report(conn, "Two To One Co", status="processed", fiscal_year=2090)
    ids = {page: _from_table(conn, c, r, "ghg_scope1", "Scope 1", (2090,), (1_000 + page,), page=page)[2090] for page in range(1, 7)}
    with conn.transaction():
        conn.execute("SELECT set_config('esg.checks', 'test', true)")
        conn.execute("UPDATE esg.metrics SET held_reason = NULL WHERE id = ANY(%s)", ([ids[1], ids[2]],))
        conn.execute("UPDATE esg.metrics SET held_reason = 'Not shown until it is confirmed: the year is not printed over it.' WHERE id = ANY(%s)", ([ids[p] for p in (3, 4, 5, 6)],))
    assert [p["page"] for p in db.pages_to_read_again(conn, 1000) if p["report_id"] == r] == [3, 4, 1, 5, 6, 2]
    conn.execute("DELETE FROM esg.reports WHERE id = %s", (r,))


def test_a_report_read_again_keeps_what_the_second_reader_said(conn):
    from types import SimpleNamespace

    from greenorb_worker.pipeline import READER_VERSION
    from greenorb_worker.tables import Candidate
    c, r = _report(conn, "Read Again Co", status="processed", fiscal_year=2024, file_sha256="a1" * 32)
    ids = _from_table(conn, c, r, "ghg_scope1", "Scope 1", (2023, 2024), (1_100, 1_200), page=11)
    raws = {y: _row(conn, "metrics", i)["raw_value"] for y, i in ids.items()}
    db.save_second(conn, {ids[2024]: {"v": 1, "by": "t", "figures": []}})
    assert db.report_with_sha(conn, "a1" * 32)["reader"] == 1                            # read before readers were numbered
    read = lambda y, raw: Candidate("ghg_scope1", y, float(raw.replace(",", "")), "tCO2e", raw, "tonnes", 11, f"Scope 1 | {raw}")  # noqa: E731
    result = {"candidates": [read(2024, raws[2024]), read(2023, "999")], "flags": [], "chunks": [], "assurance": SimpleNamespace(level="none", provider=None, page=None), "page_count": 20, "fiscal_year": 2024,
              "period_label": "2024", "frameworks": [], "stats": {"reader": READER_VERSION, "llm_status": "used"}}
    db.save_results(conn, report=db.load_report(conn, r), result=result)
    now = {m["raw_value"]: m["second_read"] for m in conn.execute("SELECT raw_value, second_read FROM esg.metrics WHERE report_id = %s", (r,)).fetchall()}
    assert now[raws[2024]] == {"v": 1, "by": "t", "figures": []} and now["999"] is None   # another number, another question
    assert db.report_with_sha(conn, "a1" * 32)["reader"] == READER_VERSION


def test_history_holds_only_earlier_reports(conn):
    c, early = _report(conn, "History Co", status="processed", fiscal_year=2024)
    late = conn.execute("""INSERT INTO esg.reports (company_id, source_type, source_url, status, fiscal_year)
                           VALUES (%s, 'url', 'https://e.com/b.pdf', 'processed', 2025) RETURNING id""", (c,)).fetchone()["id"]
    _metric(conn, c, early, "waste_generated", 2024, 13_000)
    _metric(conn, c, late, "waste_generated", 2025, 9_000)
    assert db.history(conn, c, late)[("waste_generated", 2024)]["value"] == 13_000      # the later report sees the earlier
    assert db.history(conn, c, early) == {}                                             # and not the other way round


def test_filed_figures_become_the_companys_primary_figures(conn):
    from pathlib import Path
    from greenorb_worker.xbrl import parse
    filing = parse((Path(__file__).parent / "xbrl" / "cyient-dlm-brsr-fy2026.xml").read_bytes())
    c, pdf = _report(conn, "Cyient DLM Limited", status="processed", fiscal_year=2026)
    misread = _metric(conn, c, pdf, "ghg_scope1", 2026, 114_000_000)          # the PDF's "MtCO2e" read as megatonnes
    res = db.save_filing(conn, filing, source="xbrl:test")
    assert res["company_id"] == c and res["figures"] == 17 and res["created"]
    primary = conn.execute("SELECT value, method FROM esg.metrics WHERE company_id = %s AND metric = 'ghg_scope1' AND fiscal_year = 2026 AND is_primary",
                           (c,)).fetchone()
    assert (primary["value"], primary["method"]) == (114, "xbrl")
    assert conn.execute("SELECT isin FROM esg.companies WHERE id = %s", (c,)).fetchone()["isin"] == "INE055S01018"
    assert misread in {r["id"] for r in conn.execute("SELECT id FROM esg.metrics WHERE held_reason IS NOT NULL").fetchall()}
    again = db.save_filing(conn, filing, source="xbrl:test")                  # read again: replaced, not doubled
    assert not again["created"] and again["report_id"] == res["report_id"]
    assert conn.execute("SELECT count(*) AS n FROM esg.metrics WHERE report_id = %s", (res["report_id"],)).fetchone()["n"] == 17
    public = conn.execute("SELECT value FROM esg.public_metrics WHERE company_id = %s AND metric = 'energy_total' AND fiscal_year = 2026", (c,)).fetchone()
    assert round(public["value"], 3) == 6101.389


def test_the_list_of_companies_is_sound(conn):
    from greenorb_worker.directory import facts
    rows = facts()
    names = [r["company"].lower() for r in rows]
    assert len(names) == len(set(names))
    by = {r["company"].lower(): r for r in rows}
    for r in rows:
        assert not (r["same_as"] and by.get(r["same_as"].lower(), {}).get("same_as")), f"{r['company']} leads to an entry that leads on"
        assert r["same_as"].lower() != r["company"].lower()
        if r["sector"]:                       # a name the database itself would give
            # the database names sectors by the company's name as well: a fact it would turn into another one is set again every time
            assert conn.execute("SELECT esg.sector_name(%s, %s) AS s", (r["sector"], r.get("name") or r["company"])).fetchone()["s"] == r["sector"], r["company"]
    used = [a for r in rows for a in {a.lower() for a in r["also_known_as"]}]
    assert len(used) == len(set(used)), "one name for two companies"


def test_a_held_figure_is_read_again_with_its_reason_and_replaced(conn, monkeypatch, capsys):
    """Stored figures: only the measure and year that the company does not show anywhere else, and each page once."""
    from greenorb_worker import __main__ as cli
    from tests.test_again import Fake, f
    c, r = _report(conn, "Refused Co", status="processed", fiscal_year=2024)
    _page(conn, c, r, 5, "Emissions (tonnes CO2e) 2023 2024\nScope 1 emissions from combustion 44,000 42,000\nTotal Scope 1 emissions 76,020 71,305")
    ids = _from_table(conn, c, r, "ghg_scope1", "Scope 1 emissions from combustion", (2023, 2024), (44_000, 42_000), page=5)
    db.audit_company(conn, c)
    assert all(_held(conn, *ids.values()))
    pages = db.refused_pages
    mine = lambda: [p for p in pages(conn, 1000) if p["report_id"] == r]  # noqa: E731
    assert [(p["page"], len(p["figures"])) for p in mine()] == [(5, 2)] and mine()[0]["figures"][0]["held_reason"]
    llm = Fake([f("71,305"), f("76,020", 2023), f("42,000")])
    monkeypatch.setattr(cli, "LLMClient", lambda s: llm)
    monkeypatch.setattr(cli, "_connect", lambda s: conn)
    monkeypatch.setattr(db, "refused_pages", lambda _c, _n: mine())
    monkeypatch.setattr(type(conn), "close", lambda self: None)
    cli.cmd_again(None, 10, True)
    assert "2 figures found" in capsys.readouterr().out
    monkeypatch.undo()
    shown = {(x["metric"], x["fiscal_year"]): float(x["value"]) for x in conn.execute("SELECT metric, fiscal_year, value FROM esg.public_metrics WHERE company_id = %s", (c,)).fetchall()}
    assert shown == {("ghg_scope1", 2024): 71305.0, ("ghg_scope1", 2023): 76020.0}
    assert all(_held(conn, *ids.values()))                                              # the refused ones stay held
    assert not [p for p in db.refused_pages(conn, 1000) if p["report_id"] == r]          # and are not asked about again


def test_what_is_found_again_never_replaces_or_repeats_a_figure_on_show(conn):
    from greenorb_worker.tables import Candidate
    c, r = _report(conn, "Shown Already Co", status="processed", fiscal_year=2024)
    ids = _from_table(conn, c, r, "ghg_scope1", "Scope 1", (2024,), (1_200,), page=11)
    new = lambda y, v: Candidate("ghg_scope1", y, v, "tCO2e", f"{v:,.0f}", "t", 11, f"Scope 1 {v:,.0f}", method="llm")  # noqa: E731
    assert db.add_readings(conn, report_id=r, company_id=c, found=[new(2024, 1200.0)]) == 0      # the report has it already
    with conn.transaction():
        conn.execute("SELECT set_config('esg.checks', 'test', true)")
        conn.execute("UPDATE esg.metrics SET held_reason = NULL WHERE id = %s", (ids[2024],))
    assert db.add_readings(conn, report_id=r, company_id=c, found=[new(2024, 1300.0), new(2023, 1100.0)]) == 1
    row = conn.execute("SELECT fiscal_year, held_reason FROM esg.metrics WHERE report_id = %s AND method = 'llm'", (r,)).fetchone()
    assert (row["fiscal_year"], row["held_reason"]) == (2023, "Waiting for its check.")          # held until the checks have seen it


def test_the_mark_of_a_page_read_again_survives_a_blind_reading(conn):
    c, r = _report(conn, "Marks Co", status="processed", fiscal_year=2024)
    i = _from_table(conn, c, r, "ghg_scope1", "Scope 1", (2024,), (1_200,), page=11)[2024]
    db.mark_read_again(conn, [i])
    assert (r, 11) in {(p["report_id"], p["page"]) for p in db.pages_to_read_again(conn, 5000)} or _held(conn, i)[0].startswith("Waiting")
    db.save_second(conn, {i: {"v": 1, "by": "t", "figures": []}})
    assert _row(conn, "metrics", i)["second_read"] == {"v": 1, "by": "t", "figures": [], "again": 1}


def test_the_spot_check_rings_when_too_many_are_doubted(conn, monkeypatch, capsys):
    from greenorb_worker import __main__ as cli
    from greenorb_worker import second
    from tests.test_again import Fake, f
    c, r = _report(conn, "Spot Co", status="processed", fiscal_year=2024)
    years = range(2005, 2025)
    head, vals = " ".join(map(str, years)), [50_000 + 100 * k for k in range(20)]
    _page(conn, c, r, 7, f"Emissions (tonnes CO2e) {head}\nTotal Scope 1 emissions " + " ".join(f"{v:,}" for v in vals))
    _from_table(conn, c, r, "ghg_scope1", "Total Scope 1 emissions", years, vals, page=7)
    db.audit_company(conn, c)
    pick = lambda: [x for x in db.random_shown(conn, 5000) if x["report_id"] == r]  # noqa: E731
    rows = pick()
    assert len(rows) == 20
    monkeypatch.setattr(cli, "_connect", lambda s: conn)
    monkeypatch.setattr(type(conn), "close", lambda self: None)
    monkeypatch.setattr(db, "random_shown", lambda _c, _n: rows)
    right = [f(f"{v:,}", y) for y, v in zip(years, vals)]
    monkeypatch.setattr(second, "readers", lambda s: [Fake(right)])
    assert cli.cmd_spot(None, 20, False, 5.0) == 0 and "20 confirmed" in capsys.readouterr().out
    monkeypatch.setattr(second, "readers", lambda s: [Fake([{**x, "covers": "part", "part": "Germany"} if x["year"] > 2020 else x for x in right])] * 2)
    assert cli.cmd_spot(None, 20, True, 5.0) == 1 and "ACCURACY HAS DROPPED" in capsys.readouterr().out
    monkeypatch.undo()
    assert len(pick()) < 20                                                             # the doubted ones are held


def test_the_reader_is_measured_against_what_the_company_filed(conn):
    from types import SimpleNamespace
    c, r = _report(conn, "Filed And Read Co", status="processed", fiscal_year=2025)
    ids = _from_table(conn, c, r, "ghg_scope1", "Scope 1", (2024, 2025), (1_100, 1_200))
    _from_table(conn, c, r, "ghg_scope2", "Scope 2", (2025,), (9_000,))
    with conn.transaction():
        conn.execute("SELECT set_config('esg.checks', 'test', true)")
        conn.execute("UPDATE esg.metrics SET held_reason = NULL WHERE id = ANY(%s)", (list(ids.values()),))
    said = lambda m, y, v: SimpleNamespace(metric=m, fiscal_year=y, value=v, boundary=None)  # noqa: E731
    got = db.against_the_filing(conn, c, SimpleNamespace(candidates=[said("ghg_scope1", 2025, 1200.0), said("ghg_scope1", 2024, 1500.0), said("ghg_scope2", 2025, 9000.0)]))
    assert got == {"shown": [1, 1], "held": [1, 0], "wrong": ["ghg_scope1 2024"]}


def test_a_figure_found_again_with_an_open_year_is_shown_only_when_a_blind_reader_agrees(conn):
    from greenorb_worker import again, second
    from tests.test_again import f
    c, r = _report(conn, "Open Year Co", status="processed", fiscal_year=2024)
    page = "Greenhouse gas emissions (tonnes CO2e) 2022 2023 2024\nTotal Scope 1 emissions 82,100 79,400 76,020 74,310 71,305"
    _page(conn, c, r, 6, page)
    found = again.from_list([f("71,305")], page, page=6, by="t", company="Open Year Co", doc_year=2024)
    assert db.add_readings(conn, report_id=r, company_id=c, found=found) == 1
    db.audit_company(conn, c)
    i = conn.execute("SELECT id FROM esg.metrics WHERE report_id = %s", (r,)).fetchone()["id"]
    assert _held(conn, i)[0].startswith("Not shown until it is confirmed")
    assert (r, 6) in {(p["report_id"], p["page"]) for p in db.pages_to_read_again(conn, 5000)}           # it is in the blind reader's queue
    db.save_second(conn, {i: {"v": second.VERSION, "by": "t", "style": "us", "listed": 1, "times": 1, "figures": [{**f("71,305"), "printed": True}]}})
    db.audit_company(conn, c)
    assert _held(conn, i) == [None]
