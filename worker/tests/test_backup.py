"""A copy of the database goes out and comes back the same (needs TEST_DATABASE_URL, like test_queue.py)."""
import os
from pathlib import Path

import pytest

from greenorb_worker import db
from greenorb_worker.backup import CORE, REBUILT, BackupError, backup, contents_of, restore

URL = os.environ.get("TEST_DATABASE_URL")
MIGRATIONS = Path(__file__).resolve().parents[2] / "Backend" / "migrations"


def _fresh():
    c = db.connect(URL)
    c.execute("DROP SCHEMA IF EXISTS esg CASCADE")
    for f in sorted(MIGRATIONS.glob("*.sql")):
        if not f.name.endswith(".optional.sql"):
            c.execute(f.read_text(encoding="utf-8"))
    db._COLUMNS.clear()
    return c


@pytest.fixture
def full():
    if not URL:
        pytest.skip("TEST_DATABASE_URL not set")
    c = _fresh()
    cid = c.execute("INSERT INTO esg.companies (slug, name, sector, aliases) VALUES ('tab-co', E'Tab\\tand \\\\ Ünïcode Co', 'Banking', ARRAY['T,C', 'T\"C']) RETURNING id").fetchone()["id"]
    rid = c.execute("INSERT INTO esg.reports (company_id, source_type, status, fiscal_year, stats, title) VALUES (%s, 'local', 'processed', 2024, '{\"a\": [1, null]}', E'two\\nlines') RETURNING id", (cid,)).fetchone()["id"]
    for y in (2023, 2024):
        c.execute("""INSERT INTO esg.metrics (company_id, report_id, metric, fiscal_year, value, unit, raw_value, method, confidence, grounded, is_primary, page, quote)
                     VALUES (%s, %s, 'ghg_scope1', %s, %s, 'tCO2e', '1,234.5', 'table', 0.9, true, true, 3, 'Scope 1 | 1,234.5')""", (cid, rid, y, 1234.5 + y / 1e6))
    c.execute("INSERT INTO esg.metrics (company_id, report_id, metric, fiscal_year, value, unit, method, confidence, status) VALUES (%s, %s, 'ghg_scope3', 2024, 7, 'tCO2e', 'manual', 1, 'verified')", (cid, rid))
    c.execute("INSERT INTO esg.flags (company_id, report_id, code, severity, title) VALUES (%s, %s, 'YOY_SWING', 'low', 't')", (cid, rid))
    c.execute("INSERT INTO esg.products (company_id, report_id, ord, name) VALUES (%s, %s, 0, 'Pumps')", (cid, rid))
    c.execute("INSERT INTO esg.chunks (report_id, company_id, page, ord, content) VALUES (%s, %s, 3, 0, 'Scope 1 emissions were 1,234.5 tonnes')", (rid, cid))
    c.execute("INSERT INTO esg.page_images (report_id, page, width, height, format, content) VALUES (%s, 3, 1, 1, 'webp', %s)", (rid, bytes(range(256))))
    yield c
    c.close()


def _all(c, table):
    cols = [r["column_name"] for r in c.execute("SELECT column_name FROM information_schema.columns WHERE table_schema = 'esg' AND table_name = %s ORDER BY 1", (table,)).fetchall()]
    return c.execute(f"SELECT {', '.join(cols)} FROM esg.{table} ORDER BY 1, 2").fetchall()


def test_out_and_back(full, tmp_path):
    before = {t: _all(full, t) for t in CORE + REBUILT}
    file = tmp_path / "copies" / "all.zip"
    backup(full, file, everything=True)
    assert not list(file.parent.glob("*.part")) and contents_of(file)["tables"]["metrics"]["rows"] == 3
    with pytest.raises(BackupError, match="already holds companies"):
        restore(full, file)
    full.close()
    empty = _fresh()
    restore(empty, file)
    for t, rows in before.items():
        assert _all(empty, t) == rows, t
    # Ids go on from where they were.
    new = empty.execute("INSERT INTO esg.companies (slug, name) VALUES ('next', 'Next') RETURNING id").fetchone()["id"]
    assert new > max(r["id"] for r in before["companies"])
    assert empty.execute("SELECT count(*) AS n FROM esg.chunks WHERE tsv @@ to_tsquery('english', 'emissions')").fetchone()["n"] == 1
    empty.close()


def test_the_usual_copy_leaves_out_what_the_reports_give_again(full, tmp_path):
    file = tmp_path / "core.zip"
    assert set(backup(full, file)["tables"]) == set(CORE)
    full.close()
    empty = _fresh()
    restore(empty, file)
    assert empty.execute("SELECT count(*) AS n FROM esg.metrics").fetchone()["n"] == 3
    empty.close()


def test_a_copy_that_does_not_fit_changes_nothing(full, tmp_path):
    file = tmp_path / "core.zip"
    backup(full, file)
    full.close()
    empty = _fresh()
    empty.execute("ALTER TABLE esg.products DROP COLUMN raw_pct CASCADE")
    with pytest.raises(BackupError, match="no column raw_pct"):
        restore(empty, file)
    assert empty.execute("SELECT count(*) AS n FROM esg.companies").fetchone()["n"] == 0
    empty.close()
