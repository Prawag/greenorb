"""Scratch: which reports' level of assurance changed when they were judged again. Numbers of reports and pages only, no text."""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from greenorb_worker import db

c = db.connect(os.environ["DATABASE_URL"])
rows = c.execute("SELECT id, assurance_level AS level, assurance_page AS page FROM esg.reports WHERE status = 'processed' ORDER BY id").fetchall()
if sys.argv[1] == "before":
    json.dump({r["id"]: r["level"] for r in rows}, open("/tmp/assure.json", "w"))
    raise SystemExit
was = json.load(open("/tmp/assure.json"))
groups = {}
for r in rows:
    if r["level"] in ("limited", "reasonable") or was[str(r["id"])] in ("limited", "reasonable"):
        groups.setdefault(f"{was[str(r['id'])]}>{r['level']}", []).append(f"{r['id']}:{r['page'] or ''}")
for k, ids in sorted(groups.items()):
    print("ASR", k, len(ids), " ".join(ids))
