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


def test_compaction_shrinks_the_table_and_rebuilds_its_indexes(conn, tmp_path):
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
    pending = tmp_path / "pending.sql"
    db.compact(conn, step, pending)
    after = conn.execute("SELECT pg_total_relation_size('esg.chunks') AS b").fetchone()["b"]
    assert after < t["total"] / 2
    assert _chunk_indexes(conn) == indexes and not pending.exists()
    assert conn.execute("SELECT count(*) AS n FROM esg.chunks").fetchone()["n"] == t["rows"]


def test_a_failed_rewrite_still_rebuilds_the_dropped_indexes(conn, tmp_path):
    indexes = _chunk_indexes(conn)
    t = next(t for t in db.measure_tables(conn, trimmed=False) if t["table"] == "esg.chunks")
    step = {"table": "esg.chunks", "action": "rewrite-without-indexes", "drop": [i for i in t["indexes"] if not i["owned"]]}

    class FullServer:                                   # the rewrite fails as Neon fails it past its size limit
        def execute(self, sql, *args):
            if sql.startswith("VACUUM FULL"):
                raise RuntimeError("could not extend file because project size limit (512 MB) has been exceeded")
            return conn.execute(sql, *args)

    pending = tmp_path / "pending.sql"
    with pytest.raises(RuntimeError):
        db.compact(FullServer(), step, pending)
    assert _chunk_indexes(conn) == indexes and not pending.exists()
    # An interrupted run leaves its pending file; the next run rebuilds what it lists.
    tsv = next(i for i in t["indexes"] if i["name"].endswith("chunks_tsv_idx"))
    pending.write_text(f"-- {tsv['name']}\n{tsv['def']};\n", encoding="utf-8")
    conn.execute(f"DROP INDEX {tsv['name']}")
    assert db.restore_indexes(conn, db.pending_index_defs(pending)) == []
    assert _chunk_indexes(conn) == indexes


def test_server_size_and_limit_read_from_the_server(conn):
    assert db.cluster_mb(conn) >= db.database_mb(conn) > 0
    assert db.size_limit_mb(conn, 512) == 512                       # plain Postgres has no neon.max_cluster_size
    names = [t["name"] for t in db.storage_report(conn)]
    assert "chunks" in names and all({"heap_mb", "toast_mb", "index_mb"} <= set(t) for t in db.storage_report(conn))
