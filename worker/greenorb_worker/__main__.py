"""GreenOrb worker CLI.

  python -m greenorb_worker run                 # long-running queue worker (Docker / Render / VPS)
  python -m greenorb_worker drain               # process everything queued, then exit (cron / GitHub Actions)
  python -m greenorb_worker analyse report.pdf  # analyse one PDF without a database, print JSON
  python -m greenorb_worker bulk ./reports      # register a folder of PDFs and process them (resumable)
  python -m greenorb_worker harvest             # queue new public reports from worker/seeds/*.csv
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import logging
import os
import re
import signal
import subprocess
import sys
import time
from dataclasses import asdict
from pathlib import Path

from . import __version__, db
from .config import Settings
from .llm import LLMClient
from .pipeline import analyse, process_job
from .screen import screen_pdf
from . import provenance as prov
from .fetch import FetchError, fetch_pdf
from .pdf import open_document
from .products import extract_lca, extract_products

log = logging.getLogger("greenorb_worker")
_stop = False


def _handle_stop(signum, _frame):
    global _stop
    _stop = True
    log.info("Signal %s received: finishing the current job, then exiting.", signum)


def _connect(settings: Settings):
    conn = db.connect(settings.database_url)
    if not db.schema_ready(conn):
        raise SystemExit("The esg schema is missing. Start the API once (it migrates on start) or run `npm run migrate` in Backend/.")
    return conn


def cmd_run(settings: Settings, *, drain: bool = False, max_jobs: int | None = None, local_files: bool = False,
            only_local: bool = False, retry_no_llm: int = 0) -> int:
    signal.signal(signal.SIGTERM, _handle_stop)
    signal.signal(signal.SIGINT, _handle_stop)
    llm = LLMClient(settings)
    llm_ok = False
    if llm.providers:
        for name, st in llm.check().items():
            (log.info if st.startswith("ok") else log.warning)("LLM %s: %s", name, st)
            llm_ok = llm_ok or st.startswith("ok, model")
    log.info("GreenOrb worker %s (%s) · LLM: %s · embeddings: %s", __version__, settings.worker_id,
             " → ".join(f"{p.name}({p.model})" for p in llm.providers) or "none (tables only)", llm.embeddings_provider)
    conn = _connect(settings)
    if retry_no_llm and llm_ok:
        n = db.requeue_llm_missed(conn, retry_no_llm)
        if n:
            log.info("Queued %d report(s) again that were read while the LLM was unavailable.", n)
    done = 0
    last_stale_check = 0.0
    last_beat = 0.0
    llm_names = " → ".join(f"{p.name}({p.model})" for p in llm.providers) or "none"
    mode = "drain" if drain else "local" if (local_files or only_local) else "run"

    def beat(state: str, force: bool = False) -> None:
        nonlocal last_beat
        if force or time.time() - last_beat > 30:
            try:
                db.heartbeat(conn, settings.worker_id, state=state, jobs_done=done, version=__version__, llm=llm_names, mode=mode)
            except Exception as exc:  # a heartbeat must never stop the worker
                log.debug("heartbeat failed: %s", exc)
            last_beat = time.time()

    while not _stop:
        try:
            beat("idle")
            if time.time() - last_stale_check > 60:
                n = db.requeue_stale(conn, settings.stale_lock_minutes)
                if n:
                    log.warning("Re-queued %d stale job(s)", n)
                last_stale_check = time.time()
            job = db.claim_job(conn, settings.worker_id, local_files=local_files, only_local=only_local)
        except Exception as exc:  # connection dropped (Neon idles out connections): reconnect
            log.warning("Database error (%s); reconnecting in 5s", exc)
            time.sleep(5)
            try:
                conn.close()
            except Exception:
                pass
            conn = _connect(settings)
            continue
        if not job:
            if drain:
                break
            time.sleep(settings.poll_seconds)
            continue
        beat("working", force=True)
        outcome = process_job(conn, job, settings, llm)
        log.info("Job %s → %s", job["id"], outcome)
        done += 1
        beat("idle", force=True)
        if max_jobs and done >= max_jobs:
            break
    log.info("Worker stopped after %d job(s).", done)
    try:
        beat("stopped", force=True)
    except Exception:
        pass
    conn.close()
    return 0


def cmd_analyse(settings: Settings, path: str, year: int | None, as_json: bool) -> int:
    data = Path(path).read_bytes()
    llm = LLMClient(settings)
    res = analyse(data, settings=settings, llm=llm, year_hint=year, progress=lambda s, m, p: log.info("[%s] %s", s, m))
    kept = [c for c in res["candidates"] if c.status != "rejected"]
    if as_json:
        out = {
            "fiscal_year": res["fiscal_year"],
            "assurance": asdict(res["assurance"]),
            "frameworks": res["frameworks"],
            "metrics": [asdict(c) for c in res["candidates"]],
            "flags": [asdict(f) for f in res["flags"]],
            "stats": res["stats"],
        }
        print(json.dumps(out, indent=2, default=str))
        return 0
    a = res["assurance"]
    print(f"\n{Path(path).name}: FY{res['fiscal_year']} · {res['page_count']} pages · assurance: {a.level}"
          f"{' by ' + a.provider if a.provider else ''} · frameworks: {', '.join(res['frameworks']) or 'none detected'}")
    print(f"{'metric':22} {'FY':>4} {'boundary':12} {'value':>18} {'unit':6} {'page':>4} {'method':10} conf")
    for c in sorted(kept, key=lambda c: (c.metric, -c.fiscal_year, -c.confidence)):
        v = "nil" if c.value is None else f"{c.value:,.2f}"
        print(f"{c.metric:22} {c.fiscal_year:>4} {c.boundary or '':12} {v:>18} {c.unit:6} {c.page:>4} {c.method:10} {c.confidence:.2f}")
    print("\nFlags:")
    for f in res["flags"]:
        print(f"  [{f.severity:6}] {f.code}: {f.title}")
    print(f"\n{res['stats']}")
    return 0


def cmd_suspects(settings: Settings, requeue: bool) -> int:
    """List stored figures the reader now reads differently: too small to be company totals (a dropped "lakh" or
    "'000"), bare years read as figures, and emissions or intensities no company reaches.
    A dry run by default: nothing changes unless --requeue is given, and then the reports are only read again."""
    from .units import SUSPECT_BELOW

    conn = _connect(settings)
    rows = db.suspect_metrics(conn, SUSPECT_BELOW)
    reports: dict[int, dict] = {}
    for r in rows:
        print(f"{r['company'][:38]:38} report #{r['report_id']:<6} p.{r['page'] or '?':<4} {r['metric']:20} FY{r['fiscal_year']} "
              f"{r['value']:>16,.2f} {r['unit']:5} (printed: {r['raw_value']} {r['raw_unit'] or ''})")
        reports[r["report_id"]] = r
    local = [r for r in reports.values() if not r["refetchable"]]
    print(f"\n{len(rows)} figure(s) in {len(reports)} report(s) need reading again. "
          f"{len(local)} of those reports came from a local folder: read them again with `bulk <folder> --retry-suspect`.")
    if requeue:
        n = sum(db.requeue_report(conn, r["report_id"], r["company_id"], "Read again: a figure looked too small for its unit.")
                for r in reports.values() if r["refetchable"])
        print(f"Queued {n} report(s) to be read again.")
    conn.close()
    return 0


def cmd_reflag(settings: Settings, folder: str | None, apply: bool) -> int:
    """Re-check stored signals about claims against the current rules. A dry run by default.

    Signals raised under older rules are hidden from public pages until this has judged them: each is kept
    (public again) or filed as a reader note. With a folder of PDFs, the two claim signals (net zero without
    an interim target; carbon neutral through offsets) are also recomputed from each report's full text.
    No LLM is used and no figure changes. The signals about numbers are renewed with the figures (`audit`)."""
    from collections import Counter

    from .flags import RULES_VERSION
    from .reflag import KEEP, claim_flags, judge
    from .signals import detect_claims

    conn = _connect(settings)
    if not db.has_column(conn, "flags", "rules_version"):
        print("The API has not applied migration 017 yet; nothing to re-check.")
        return 0
    if levels := db.recheck_assurance(conn, apply=apply):
        print("Levels of assurance judged again: " + ", ".join(f"{n} {k}" for k, n in sorted(levels.items())))
    rows = db.stored_signals(conn, RULES_VERSION)
    kept, filed = Counter(), Counter()
    pages: dict[int, dict] = {}
    for f in rows:
        rid = f["report_id"]
        if rid is not None and rid not in pages:
            pages[rid] = db.report_pages(conn, rid)
        verdict, change = judge(f, pages.get(rid, {}))
        (kept if verdict == KEEP else filed)[f["code"]] += 1
        if apply:
            db.settle_flag(conn, f["id"], RULES_VERSION, **change)
    repeated = db.repeated_claims(conn) if apply else 0
    print(f"Stored signals checked against rules v{RULES_VERSION}: {len(rows)}" + (f"; {repeated} repeated in a later report" if repeated else ""))
    for code in sorted(set(kept) | set(filed)):
        print(f"  {code:24} still a signal: {kept[code]:>5}    filed as a reader note: {filed[code]:>5}")
    if folder:
        todo = conn.execute(
            """SELECT r.id, r.company_id, r.file_sha256, r.file_size, c.name AS company FROM esg.reports r
                 JOIN esg.companies c ON c.id = r.company_id WHERE r.status = 'processed' AND r.file_sha256 IS NOT NULL""").fetchall()
        by_size: dict[int, list[dict]] = {}
        for r in todo:
            by_size.setdefault(int(r["file_size"] or 0), []).append(r)
        seen = found = 0
        from .pdf import open_document
        for path in sorted(Path(folder).rglob("*.pdf")):
            if _stop:
                break
            try:
                cands = by_size.get(path.stat().st_size)
            except OSError:
                continue
            if not cands:
                continue
            sha = _file_sha256(path)
            for r in [r for r in cands if r["file_sha256"] == sha]:
                try:
                    flags = claim_flags(detect_claims(open_document(path.read_bytes(), ocr_pages=0), r["company"]))
                except Exception as exc:  # one unreadable file must not stop the run
                    log.warning("report #%s: %s", r["id"], exc)
                    continue
                seen += 1
                found += len(flags)
                if apply:
                    db.replace_claim_flags(conn, r, flags)
                if seen % 100 == 0:
                    log.info("Claims: %d reports read in full, %d claim signals.", seen, found)
        if apply:
            db.repeated_claims(conn)
        print(f"Claims recomputed from the full text of {seen} report(s) in {folder}: {found} signal(s).")
    if not apply:
        print("\nNothing was changed. Add --apply to save these decisions.")
    conn.close()
    return 0


def cmd_audit(settings: Settings, apply: bool, everything: bool = False) -> int:
    """Check every figure against its own page and the company's other figures (audit.py), correct what the page settles
    and hold what nothing proves. A dry run by default, over all companies. With --apply only companies that have not been
    through the current checks are read from the database; --all reads every company again."""
    from .directory import tidy
    conn = _connect(settings)
    if not db.checks_ready(conn):
        print("The API has not applied migration 022 yet; nothing to check.")
        return 0
    # The log of a run on GitHub can be read by anybody while the repository is public: there, only the totals.
    listing = os.environ.get("GITHUB_ACTIONS") != "true"
    todo = tidy(conn, apply=apply, force=not apply)
    if todo and any(todo[k] for k in ("country", "city", "sector", "aliases", "name", "merge", "report")):
        print(f"Directory facts {'applied' if apply else 'to apply'}: {len(todo['country'])} countries, {len(todo['city'])} cities, {len(todo['sector'])} sectors, {len(todo['aliases'])} other names, "
              f"{len(todo['merge'])} double entries merged, {len(todo['name'])} names, {len(todo['report'])} reports moved to the company they belong to.")
        for keep, name, _dup, other in todo["merge"][:100] if listing else []:
            print(f"  {other} is {name}")
        for rid, wrong, _to, right in todo["report"][:200] if listing else []:
            print(f"  report {rid} of {right} was filed under {wrong}")
    ids = db.stale_companies(conn) if apply and not everything else None
    if ids is not None and not ids:
        print("Every company's figures have been through the current checks.")
        conn.close()
        return 0
    res = db.audit_company(conn, ids, apply=apply)
    print(f"Checked {res['checked']:,} figures: {res['held']:,} held in {res['companies']:,} companies "
          f"({res['new']:,} newly held, {res['released']:,} released), {len(res['fixes']):,} corrected for a scale that was not applied, "
          f"{res['moved']:,} moved to the year over their column, {res['renamed']:,} given the measure their label names, "
          f"{res['years']:,} reports with a corrected year, {len(res['misfiled']):,} reports that are not the company's own.")
    if res["signals"]:
        print(f"  Signals about numbers written, rewritten or filed as notes: {res['signals']:,}")
    if res["by_rule"]:
        print("  Held by check: " + ", ".join(f"{rule} {n:,}" for rule, n in sorted(res["by_rule"].items(), key=lambda kv: -kv[1])))
    if not listing:
        print("  The list is left out here. Run this on your own computer to see each figure.")
        conn.close()
        return 0
    names = {r["id"]: r["name"] for r in conn.execute("SELECT id, name FROM esg.companies").fetchall()} if res["changes"] or res["fixes"] else {}
    limit = 12 if apply else 2000        # a dry run lists every correction, so each can be read before it is made
    for cid, mid, old, new in res["fixes"][:limit]:
        print(f"  {names.get(cid, cid)!s:38.38} figure #{mid:<7} CORRECT {res['fixed'].get(mid, '')}: {old:,.6g} -> {new:,.6g}")
    if len(res["fixes"]) > limit:
        print(f"  ... and {len(res['fixes']) - limit} more corrections.")
    if apply:
        for cid, mid, reason in res["changes"][:40]:
            print(f"  {names.get(cid, cid)!s:38.38} figure #{mid:<7} {f'HOLD ({res['rule_of'].get(mid)}): ' + reason if reason else 'released'}")
        if len(res["changes"]) > 40:
            print(f"  ... and {len(res['changes']) - 40} more.")
    else:
        # One line for each row that would be newly held, with what the page says, so the rules can be judged by eye.
        seen: set[tuple] = set()
        for cid, mid, reason in res["changes"]:
            if mid in res["newly"]:
                what, quote = res["newly"][mid].split(" | ", 1)
                key = (cid, what.split()[0], quote[:60])
                if key not in seen:
                    seen.add(key)
                    print(f"  NEW {res['rule_of'].get(mid)} | {names.get(cid, cid)!s:.26} | {what} | {quote}")
        for cid, mid, reason in res["changes"]:
            if not reason:
                print(f"  RELEASED {names.get(cid, cid)!s:.38} #{mid}")
    if not apply:
        print("\nNothing was changed. Add --apply to correct and hold these figures.")
    conn.close()
    return 0


def cmd_backup(settings: Settings, file: str | None, everything: bool) -> int:
    """Save a copy of the database in one .zip on this computer (backup.py)."""
    from datetime import date

    from .backup import backup
    path = Path(file) if file else Path("backups") / f"greenorb-{date.today().isoformat()}{'-all' if everything else ''}.zip"
    conn = _connect(settings)
    print(f"Saving a copy of the database to {path.resolve()} ...")
    contents = backup(conn, path, everything=everything)
    conn.close()
    print(f"Saved {_mb(path.stat().st_size)}: " + ", ".join(f"{t} {x['rows']:,}" for t, x in contents["tables"].items()))
    print("Keep it somewhere private: it holds figures that are not public yet. To put it back: python -m greenorb_worker restore <file>")
    return 0


def cmd_restore(settings: Settings, file: str) -> int:
    """Load a copy into an empty database (backup.py). A database that already holds companies is refused."""
    from .backup import BackupError, contents_of, restore
    contents = contents_of(Path(file))
    print(f"This copy was made on {contents['made']} and holds " + ", ".join(f"{t} {x['rows']:,}" for t, x in contents["tables"].items()))
    conn = _connect(settings)
    try:
        loaded = restore(conn, Path(file))
    except BackupError as exc:
        print(f"Nothing was changed. {exc}")
        return 1
    finally:
        conn.close()
    print(f"Loaded {sum(loaded.values()):,} rows into {len(loaded)} tables.")
    return 0


def cmd_second(settings: Settings, pages: int, apply: bool, minutes: float = 15.0) -> int:
    """Have a language model read pages again, blind, and compare what it lists with the stored figures (second.py). Some
    pages per run, inside the free allowance that reading new reports needs too, and for `minutes` at the most: a model
    that is slow today must not keep the run from its other work. With --apply the readings are stored and the
    companies' figures go through the checks again."""
    from collections import Counter

    from .again import from_list
    from .directory import aliases_of
    from .llm import LLMUnavailable
    from .second import VERSION, read_until_agreed, readers, verdict

    conn = _connect(settings)
    models = readers(settings)
    if not db.has_column(conn, "metrics", "second_read"):
        print("The API has not applied migration 022 yet; nothing to read again.")
        return 0
    if not models:
        print("No language model is configured; nothing to read again.")
        return 0
    said: Counter[str] = Counter()
    companies: set[int] = set()
    done = missed = 0
    until = time.monotonic() + minutes * 60
    for p in db.pages_to_read_again(conn, pages):
        if _stop or time.monotonic() > until:
            break
        text = db.page_texts(conn, {(p["report_id"], p["page"])}).get((p["report_id"], p["page"]))
        heard: list = []
        if not text:
            records = {f["id"]: {"v": VERSION, "by": "no text stored", "listed": 0, "figures": []} for f in p["figures"]}
        else:
            try:
                records = read_until_agreed(models, p["name"], text, p["figures"], heard)
            except LLMUnavailable as exc:
                log.info("Second readings stop here: %s", str(exc)[:160])
                break
        done += 1
        for f in p["figures"]:
            v = verdict({**f, "second_read": records[f["id"]]})
            said[v["says"]] += 1
        # The list can hold a total that the first reading missed. The page has to prove it, like any other figure.
        found = [c for figures, by in heard[-1:] for c in from_list(figures, text, page=p["page"], by=by, company=p["name"], doc_year=p["report_year"],
                                                                    aliases=[*(p["aliases"] or []), *aliases_of(p["name"])])]
        if apply:
            db.save_second(conn, records)
            missed += db.add_readings(conn, report_id=p["report_id"], company_id=p["company_id"], found=found)
            companies.add(p["company_id"])
    print(f"Pages read a second time: {done}. " + ", ".join(f"{k} {n}" for k, n in said.most_common()) + (f". {missed} figures the first reading had missed." if missed else ""))
    if apply and companies:
        res = db.audit_company(conn, sorted(companies))
        print(f"Their companies' figures checked again: {res['released']:,} released, {res['new']:,} newly held.")
    conn.close()
    return 0


def cmd_again(settings: Settings, pages: int, apply: bool, minutes: float = 10.0) -> int:
    """Read pages with held figures once more, telling the model which figures were refused and why (again.py). What it finds is
    stored only when the page proves it, and shown only after the company's other figures have been compared with it."""
    from .again import from_list, read_with_reasons
    from .directory import aliases_of
    from .llm import LLMUnavailable

    conn = _connect(settings)
    llm = LLMClient(settings)
    if not db.checks_ready(conn) or not llm.configured:
        print("Nothing to read again: " + ("no language model is configured." if not llm.configured else "the API has not applied migration 022 yet."))
        return 0
    done = found = 0
    companies: set[int] = set()
    until = time.monotonic() + minutes * 60
    for p in db.refused_pages(conn, pages):
        if _stop or time.monotonic() > until:
            break
        text = db.page_texts(conn, {(p["report_id"], p["page"])}).get((p["report_id"], p["page"]))
        new: list = []
        if text:
            try:
                figures, by = read_with_reasons(llm, p["name"], text, [(f, [f["held_reason"]]) for f in p["figures"]])
            except LLMUnavailable as exc:
                log.info("Reading again stops here: %s", str(exc)[:160])
                break
            new = from_list(figures, text, page=p["page"], by=by, company=p["name"], doc_year=p["report_year"], aliases=[*(p["aliases"] or []), *aliases_of(p["name"])])
        done += 1
        if apply:
            n = db.add_readings(conn, report_id=p["report_id"], company_id=p["company_id"], found=new)
            db.mark_read_again(conn, [f["id"] for f in p["figures"]])
            found += n
            if n:
                companies.add(p["company_id"])
        else:
            found += len(new)
    print(f"Pages read again with the reasons for refusal: {done}. {found} figures found that their page proves, or that wait only for a second reader.")
    if companies:
        res = db.audit_company(conn, sorted(companies))
        print(f"Their companies' figures checked again: {res['released']:,} released, {res['new']:,} newly held.")
    conn.close()
    return 0


def cmd_xbrl(settings: Settings, paths: list[str], apply: bool) -> int:
    """Read BRSR filings' XBRL data files (files, or folders of .xml files) and, with --apply, store their figures.
    A dry run by default. Files are read from disk only: this command fetches nothing."""
    from .xbrl import parse

    files: list[Path] = []
    for p in paths:
        q = Path(p)
        files += sorted(q.rglob("*.xml")) if q.is_dir() else [q]
    conn = _connect(settings) if apply else None
    read = stored = 0
    shown, held = [0, 0], [0, 0]
    for path in files:
        try:
            data = path.read_bytes()
            filing = parse(data)
        except Exception as exc:     # one bad file must not stop the rest
            print(f"{path.name}: not a readable XBRL file ({str(exc).splitlines()[0][:120]})")
            continue
        if not filing.company or not filing.candidates:
            print(f"{path.name}: no company name or no figures GreenOrb reads")
            continue
        read += 1
        print(f"{path.name}: {filing.company} (CIN {filing.cin or '-'}, ISIN {filing.isin or '-'}), FY{filing.fiscal_year}, {filing.boundary or 'boundary not stated'}")
        for c in sorted(filing.candidates, key=lambda c: (c.metric, -c.fiscal_year)):
            print(f"    {c.metric:22} FY{c.fiscal_year}  {c.value:>16,.2f} {c.unit}")
        for s in filing.skipped:
            print(f"    skipped: {s}")
        if conn is not None:
            res = db.save_filing(conn, filing, source=f"xbrl:{_file_sha256(path)}")
            stored += res["figures"]
            same = db.against_the_filing(conn, res["company_id"], filing)
            shown, held = ([a + b for a, b in zip(x, y)] for x, y in ((shown, same["shown"]), (held, same["held"])))
            if same["wrong"]:
                print(f"    the PDF reading differs from the filing: {', '.join(same['wrong'][:6])}")
            print(f"    stored {res['figures']} figures as report #{res['report_id']}{' (new)' if res['created'] else ''}")
    print(f"\n{read} filing(s) read" + (f", {stored} figures stored." if apply else ". Nothing was changed: add --apply to store them."))
    if sum(shown) or sum(held):
        print(f"Read from PDFs before, against what was filed: {shown[0]} of {sum(shown)} figures on show were right, and {held[0]} of {sum(held)} that were held.")
    if conn is not None:
        conn.close()
    return 0


def cmd_geocode(settings: Settings, apply: bool) -> int:
    """Place companies that sit at their country using the office address in page text already stored.
    A dry run by default; no PDF, no LLM and no network are needed."""
    from .geo import best_hq, hq_in_text

    conn = _connect(settings)
    todo = db.unplaced_companies(conn)
    placed = 0
    for c in todo:
        found: dict = {}
        report_id = None
        for row in db.address_passages(conn, c["id"]):
            if hq_in_text(row["content"], row["page"], c["country"], found) and report_id is None:
                report_id = row["report_id"]
        hq = best_hq(found)
        if not hq:
            continue
        placed += 1
        p = hq["place"]
        print(f"{c['name'][:40]:40} -> {p.city}{', ' + p.state if p.state else ''} ({p.country})   [{hq['kind']}: {hq['address'][:70]}]")
        if apply:
            db.save_hq(conn, c["id"], report_id, hq)
    print(f"\n{placed} of {len(todo)} companies without a city can be placed from stored page text." + ("" if apply else " Nothing was changed; add --apply to save."))
    conn.close()
    return 0


COMPACT_MARGIN_MB = 16          # kept free throughout: catalog growth, writes from the site and the queue, estimate error


def _mb(b: float) -> str:
    return f"{b / 1048576:,.0f} MB"


def _print_steps(steps: list[dict]) -> None:
    for n, st in enumerate(steps, 1):
        name = st["table"].removeprefix("esg.")
        if st["action"] == "rewrite":
            how = f"rewrite it (needs {_mb(st['need'])} free while it runs)"
        elif st["action"] == "rewrite-without-indexes":
            how = (f"drop its other {len(st['drop'])} indexes ({_mb(st['freed'])}), rewrite it (needs {_mb(st['need'])}), "
                   f"then rebuild the indexes ({_mb(st['rebuild'])})")
        else:
            how = "vacuum only: there is not room to rewrite it, so new rows reuse its free space but the size stays"
        print(f"  {n}. {name}: {how}.  {_mb(st['before'])} -> {_mb(st['after'])}")


def cmd_storage(settings: Settings, apply: bool, text_chars: int, snapshot_bytes: int) -> int:
    """Show what takes space in the database and what `--apply` would free. A dry run by default."""
    conn = _connect(settings)
    limit = db.size_limit_mb(conn, settings.storage_limit_mb)
    before, server = db.database_mb(conn), db.cluster_mb(conn)
    print(f"Database: {before:,.0f} MB (every database on the server: {server:,.0f} MB) of {limit} MB"
          f"{'  (near the limit: new reports store no snapshots or extra page text)' if db.storage_tight(conn, settings) else ''}\n")
    for t in db.storage_report(conn):
        rows = f"{t['rows']:>10,} rows" if t["rows"] >= 0 else f"{'-':>10} rows"
        split = (f"   table {t['heap_mb']:,.0f}, long values {t['toast_mb']:,.0f}, indexes {t['index_mb']:,.0f}"
                 if t["mb"] >= 10 else "")
        print(f"  {t['name']:24} {t['mb']:8.1f} MB  {rows}{split}")
    for table in ("esg.chunks", "esg.page_images"):
        for ix in db.table_indexes(conn, table) if conn.execute("SELECT to_regclass(%s) AS t", (table,)).fetchone()["t"] else []:
            if ix["bytes"] >= 5 * 1048576:
                print(f"      {ix['name'].removeprefix('esg.'):26} {ix['method']:6} {ix['bytes'] / 1048576:8.1f} MB")
    pending = db.pending_index_defs(conn)
    if pending:
        print(f"\nAn earlier compaction stopped before rebuilding {', '.join(n for n, _ in pending)}."
              f" {'Rebuilding now.' if apply else 'Run with --apply to rebuild them (search is slower until then).'}")
        if apply:
            db.restore_indexes(conn, pending)
    plan = db.trim_plan(conn, text_chars=text_chars, snapshot_bytes=snapshot_bytes)
    print(f"\nTrim to {text_chars:,} characters of page text and {snapshot_bytes:,} bytes of snapshots a report:")
    print(f"  page text: {plan['text_pages']:,} pages in {plan['text_reports']:,} reports, {plan['text_chars'] / 1e6:,.1f} M characters")
    print(f"  snapshots: {plan['image_pages']:,} pages in {plan['image_reports']:,} reports, {plan['image_bytes'] / 1048576:,.1f} MB")
    print("  Pages a figure, flag, assurance statement, products table or LCA answer links to, and each report's")
    print("  most-cited snapshot, are always kept. No figure changes.")
    free = (limit - server - COMPACT_MARGIN_MB) * 1048576
    steps = db.plan_compaction(db.measure_tables(conn, trimmed=True), free)
    saved = sum(st["before"] - st["after"] for st in steps)
    print(f"\nThen compact, never using more than {limit - COMPACT_MARGIN_MB} MB while it runs:")
    _print_steps(steps)
    verdict = "fits" if steps and all(st["action"] != "vacuum" for st in steps) else "does not fully fit"
    print(f"  Compaction {verdict}: the database goes from about {before:,.0f} MB to about {before - saved / 1048576:,.0f} MB.")
    if not apply:
        print("\nNothing was changed. Add --apply to delete these rows and compact the tables"
              " (search and the evidence pages pause for a minute or two while a table is rewritten).")
        conn.close()
        return 0
    n_text, n_img = db.trim_apply(conn)
    print(f"\nDeleted {n_text:,} passages and {n_img:,} snapshots. Compacting as planned above...")
    conn.autocommit = True
    for st in steps:                    # deleting rows does not shrink the files, so the room the plan counted on is unchanged
        started = time.monotonic()
        try:
            db.compact(conn, st)
        except Exception as exc:
            log.warning("%s: %s failed (%s); vacuuming it instead.", st["table"], st["action"], str(exc).splitlines()[0])
            db.compact(conn, {**st, "action": "vacuum"})
        print(f"  {st['table'].removeprefix('esg.')}: done in {time.monotonic() - started:,.0f} s; database now {db.database_mb(conn):,.0f} MB")
    conn.execute("ANALYZE esg.chunks")
    left = db.pending_index_defs(conn)
    if left:
        print(f"\nCould not rebuild {', '.join(n for n, _ in left)}; run `storage --apply` again to retry (they are recorded in esg.storage_pending).")
    print(f"\nDatabase: {before:,.0f} MB -> {db.database_mb(conn):,.0f} MB")
    conn.close()
    return 1 if left else 0


def _page_set(spec: str | None) -> set[int] | None:
    """"41-44,60" -> {41, 42, 43, 44, 60}."""
    if not spec:
        return None
    out: set[int] = set()
    for part in spec.split(","):
        a, _, b = part.strip().partition("-")
        out.update(range(int(a), int(b or a) + 1))
    return out


def cmd_dump(path: str, pages: str | None, out: str | None, name: str | None) -> int:
    """Write a golden-corpus case skeleton for a PDF: its pages' words, with `expected` left to fill in."""
    from .golden import dump_document

    src = Path(path)
    case = {"name": name or src.stem.lower().replace(" ", "-"), "source": src.name, "status": "pass", "expected": [],
            "pages": dump_document(src.read_bytes(), _page_set(pages))}
    target = Path(out) if out else src.with_suffix(".case.json")
    target.write_text(json.dumps(case, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")
    print(f"Wrote {target} ({len(case['pages'])} pages). Fill in \"expected\" with the values printed on those pages, "
          "then move it to worker/tests/golden/.")
    return 0


def cmd_spot(settings: Settings, sample: int, apply: bool, limit: float) -> int:
    """The weekly spot check: figures picked at random among those the public sees, read again blind by two models. Ends with
    an error, which GitHub reports by email, when more than `limit` percent of them are doubted by both. With --apply a doubted
    figure is held until somebody has looked at it. Prints numbers of figures and pages, never a report's text."""
    from . import second
    from .directory import aliases_of
    from .evidence import look
    from .llm import LLMUnavailable

    conn = _connect(settings)
    models = list(reversed(second.readers(settings)))     # the strong model first: the light one has seen most of these pages already
    if not db.checks_ready(conn) or not models:
        print("The spot check needs a language model and migration 022.")
        return 1
    right, doubted = 0, []
    companies: set[int] = set()
    rows = db.random_shown(conn, sample)
    for r in rows:
        text = db.page_texts(conn, {(r["report_id"], r["page"])}).get((r["report_id"], r["page"]))
        if not text:
            continue
        try:
            record = second.read_until_agreed(models, r["name"], text, [r])[r["id"]]
        except LLMUnavailable as exc:
            log.info("The spot check stops here: %s", str(exc)[:160])
            break
        now = {**r, "second_read": record}
        k = look(r, text, company=r["name"], aliases=[*(r["aliases"] or []), *aliases_of(r["name"])], doc_year=r["report_year"])
        said = second.verdict(now)["says"]
        if second.objection(now, k):
            doubted.append(f"figure {r['id']} ({r['metric']} {r['fiscal_year']}, report {r['report_id']} page {r['page']}): {said}")
            if apply:
                db.save_second(conn, {r["id"]: record})
                companies.add(r["company_id"])
        elif said == "yes":
            right += 1
    if companies:
        db.audit_company(conn, sorted(companies))
    conn.close()
    judged = right + len(doubted)
    share = 100 * len(doubted) / judged if judged else 0.0
    lines = [f"Spot check of {len(rows)} public figures: {right} confirmed by a blind reading, {len(doubted)} doubted, {len(rows) - judged} that could not be judged.",
             f"Doubted: {share:.1f}% of the {judged} judged. The alarm goes off above {limit:g}%.", *(f"- {d}" for d in doubted)]
    print("\n".join(lines))
    if (path := os.environ.get("GITHUB_STEP_SUMMARY")):
        with open(path, "a", encoding="utf-8") as fh:
            fh.write("\n".join(lines) + "\n")
    if judged < min(20, sample / 2):
        print("Too few could be judged for a verdict (the models' free allowance may be used up). Run it again later.")
        return 1
    if len(doubted) >= 3 and share > limit:
        print("ACCURACY HAS DROPPED. Look at the figures above before new reports are read.")
        return 1
    return 0


def cmd_eval(folder: str | None, strict: bool) -> int:
    """Precision and recall of the table reader over the golden corpus, and what the checks would then let the public see."""
    from .golden import evaluate, mark_to_beat

    r = evaluate(Path(folder) if folder else None)
    bad = 0
    for x in r["results"]:
        if x.status == "known_gap":
            mark = "gap  " if not x.ok else "FIXED"   # FIXED: the case now passes; set its status to "pass"
            bad += x.ok
        else:
            mark = "ok   " if x.ok else "FAIL "
            bad += not x.ok
        print(f"{mark} {x.name:36} {x.found}/{x.expected}" + (f"  +{len(x.wrong)} wrong" if x.wrong else "") + (f"  {len(x.shown_wrong)} WRONG WOULD BE SHOWN" if x.shown_wrong else ""))
        for line in (x.missed + x.wrong + x.shown_wrong) if mark in ("FAIL ", "gap  ") else []:
            print(f"        {line}")
    print(f"\n{r['cases']} cases · recall {r['found']}/{r['expected']} = {r['recall']} · precision {r['precision']} · {r['wrong']} wrong")
    print(f"After the checks a visitor would see {r['shown']} of {r['showable']} from these pages alone · {r['shown_wrong']} wrong")
    for what, least in mark_to_beat(Path(folder) if folder else None).items():
        if r[what] < least:
            bad += 1
            print(f"LOWER SCORE: {what} {r[what]}, and it was {least} before this change")
        elif r[what] > least:
            print(f"Better than before: {what} {r[what]} (was {least}). Write it in score.txt, so that it stays.")
    return 1 if strict and bad else 0


_FILENAME = re.compile(r"^(?P<name>.+?)[_\s-]+(?:sustainability|esg|brsr|annual|integrated|csr|impact)[_\s-]*(?:report)?[_\s-]*(?P<year>(?:19|20)\d{2})?", re.I)


def company_from_filename(stem: str) -> tuple[str, int | None]:
    m = _FILENAME.match(stem)
    name = (m.group("name") if m else stem).replace("_", " ").strip(" .-")
    year = int(m.group("year")) if m and m.group("year") else None
    name = re.sub(r"\s+", " ", name)
    if name == name.lower():  # "tata steel ltd." -> "Tata Steel Ltd."
        name = " ".join(_tidy_word(w) for w in name.split())
    return name, year


def _tidy_word(w: str) -> str:
    if re.fullmatch(r"(?:[a-z]\.){2,}[a-z]?\.?", w) or (len(w) <= 4 and re.search(r"\d", w) and re.search(r"[a-z]", w)):
        return w.upper()  # "d.r." -> "D.R.", "s.p.a." -> "S.P.A.", "3m" -> "3M", "a2a" -> "A2A"
    return w[:1].upper() + w[1:]


def plausible_company(name: str) -> bool:
    """Reject names the old downloader made from file titles, e.g. "2025 Q-1,2" or "2024-santanderus",
    but keep short real names such as "3M", "A2A S.p.A." or "77 Bank"."""
    if re.match(r"^(19|20)\d{2}\b", name):
        return False
    return bool(re.search(r"[A-Za-z]", name)) and len(re.sub(r"[^A-Za-z0-9]", "", name)) >= 2


def _db_size_mb(conn) -> float:
    return conn.execute("SELECT pg_database_size(current_database()) / 1048576.0 AS mb").fetchone()["mb"]


def _local_jobs_left(conn) -> int:
    return conn.execute("SELECT count(*) AS n FROM esg.jobs WHERE status IN ('queued', 'running')").fetchone()["n"]


def _start_workers(n: int) -> list[subprocess.Popen]:
    """Extra worker processes that read queued local files while this process keeps registering."""
    procs = []
    for i in range(n):
        env = dict(os.environ, WORKER_ID=f"{os.environ.get('WORKER_ID', 'bulk')}-{i + 1}")
        # These workers also take download jobs (public report links), since this machine has internet access.
        procs.append(subprocess.Popen([sys.executable, "-m", "greenorb_worker", "run", "--local-files"], env=env))
    return procs


def _report_llm(settings: Settings) -> bool:
    """Say clearly at start-up whether the LLM keys work: without them, figures written in prose are missed."""
    llm = LLMClient(settings)
    if not llm.providers:
        log.warning("No LLM key set (GROQ_API_KEY / GEMINI_API_KEY in worker\\.env): reading tables only.")
        return False
    status = llm.check()
    for name, st in status.items():
        (log.info if st.startswith("ok") else log.warning)("LLM %s: %s", name, st)
    if not any(st.startswith("ok") for st in status.values()):
        log.warning("No LLM key works. Put a current key in worker\\.env (GROQ_API_KEY or GEMINI_API_KEY); until then only tables are read.")
        return False
    return True


def cmd_bulk(settings: Settings, folder: str, limit: int | None, store: bool, process: bool, pattern: str, batch: int,
             retry_empty: bool = False, workers: int = 1, screen: bool = True, db_limit_mb: float = 0,
             harvest: int = 0, seeds: list[str] | None = None, retry_no_llm: bool = False, retry_suspect: bool = False, retry_old: bool = False) -> int:
    """Register local PDFs and read them, so figures appear while it runs.

    Safe to stop and restart: files already registered (by content hash) are skipped. Files that are not
    sustainability reports, or are about a different company than the file name says, are skipped and
    listed in bulk-skipped.csv next to the folder.
    """
    signal.signal(signal.SIGINT, _handle_stop)
    signal.signal(signal.SIGTERM, _handle_stop)
    conn = _connect(settings)
    from .pipeline import READER_VERSION

    suspect_ids: set[int] = set()
    if retry_suspect:
        from .units import SUSPECT_BELOW
        suspect_ids = {r["report_id"] for r in db.suspect_metrics(conn, SUSPECT_BELOW)}
        log.info("%d report(s) hold a figure too small for its unit; their files will be read again.", len(suspect_ids))
    llm_ok = _report_llm(settings)
    if retry_no_llm and not llm_ok:
        log.warning("Not re-reading reports that missed the LLM: no working LLM key (see above).")
        retry_no_llm = False
    files = sorted(Path(folder).glob(pattern))
    skip_log = Path(folder).resolve().parent / "bulk-skipped.csv"
    new_log = not skip_log.exists()
    skip_fh = skip_log.open("a", encoding="utf-8", newline="")
    skip_csv = csv.writer(skip_fh)
    if new_log:
        skip_csv.writerow(["file", "reason"])
    log.info("%d files in %s; skipped files are listed in %s", len(files), folder, skip_log)

    if harvest:
        cmd_harvest(settings, seeds or [str(Path(__file__).resolve().parent.parent / "seeds")], harvest)
    procs = _start_workers(workers) if process and workers > 1 else []
    counts = {"queued": 0, "reread": 0, "known": 0, "skipped": 0, "pruned": 0}
    pending = 0
    started = time.time()

    def skip(f: Path, reason: str) -> None:
        counts["skipped"] += 1
        skip_csv.writerow([f.name, reason])
        log.info("skip %s: %s", f.name, reason)

    def maybe_process(force: bool = False) -> None:
        nonlocal pending
        if not process or (pending < batch and not force):
            return
        if procs:
            # Workers are reading in the background; don't let the queue run far ahead of them.
            while not _stop and _local_jobs_left(conn) > batch * len(procs):
                time.sleep(5)
        else:
            cmd_run(settings, drain=True, max_jobs=pending + 5, local_files=True)
        db.merge_duplicate_companies(conn)
        pending = 0
        done = sum(counts[k] for k in ("queued", "reread", "known", "skipped"))
        rate = done / max(1.0, time.time() - started) * 3600
        log.info("Progress: %d of %d files looked at (%d queued, %d re-read, %d already in, %d skipped), about %d files/hour.",
                 done, len(files), counts["queued"], counts["reread"], counts["known"], counts["skipped"], rate)

    try:
        for f in files:
            if _stop or (limit and counts["queued"] + counts["reread"] >= limit):
                break
            if db_limit_mb and pending == 0 and _db_size_mb(conn) > db_limit_mb:
                log.warning("Stopping: the database is over %.0f MB (the free Neon plan holds 512 MB). "
                            "Upgrade the plan or raise --db-limit-mb, then run this again to continue.", db_limit_mb)
                break
            try:
                if f.stat().st_size < 10_000:
                    skip(f, "too small to be a report")
                    continue
                data = f.read_bytes()
            except OSError as exc:
                skip(f, f"could not read the file ({exc.strerror or exc})")
                continue
            if b"%PDF-" not in data[:1024]:
                skip(f, "not a PDF")
                continue
            name, _year = company_from_filename(f.stem)
            if not plausible_company(name):
                skip(f, "no company name in the file name")
                continue
            sha = hashlib.sha256(data).hexdigest()
            same = db.report_with_sha(conn, sha)
            redo = same and same["status"] in ("processed", "failed") and (
                (retry_empty and not same["metric_count"]) or (retry_no_llm and same.get("llm_missed")) or same["id"] in suspect_ids
                or (retry_old and same["reader"] < READER_VERSION))
            if same and not redo:
                counts["known"] += 1  # the old downloader saved one PDF under several names and years
                continue
            if screen:
                verdict = screen_pdf(data, same["company"] if same else name)
                if not verdict.ok:
                    if same:
                        db.delete_report(conn, same["id"], reason=f"bulk screening: {verdict.reason}")
                        counts["pruned"] += 1
                        log.info("removed report #%s (%s): %s", same["id"], same["company"], verdict.reason)
                    skip(f, verdict.reason)
                    continue
            if same:
                job_id = db.requeue_local(conn, same, str(f.resolve()), "Read again with the current reader")
                counts["reread"] += 1
                pending += 1
                log.info("re-reading %s (report #%s, job #%s)", f.name, same["id"], job_id)
            else:
                company = db.resolve_company(conn, name)
                report_id, job_id, created = db.register_local_report(
                    conn, company=company, path=str(f.resolve()), sha256=sha, size=len(data), year_hint=None,
                    store_bytes=data if store else None,
                )
                if created:
                    counts["queued"] += 1
                    pending += 1
                    log.info("queued %s → %s (report #%s, job #%s)", f.name, company["name"], report_id, job_id)
            maybe_process()
        if not _stop:
            maybe_process(force=True)
            while procs and not _stop and _local_jobs_left(conn) > 0:
                time.sleep(5)
    finally:
        for p in procs:
            p.terminate()
        for p in procs:
            try:
                p.wait(timeout=30)
            except subprocess.TimeoutExpired:
                p.kill()
        skip_fh.close()
        merged = db.merge_duplicate_companies(conn)
        conn.close()
    log.info("Done: %d new report(s), %d re-read, %d already loaded, %d skipped (see %s), %d empty report(s) removed, "
             "%d company name variant(s) merged.", counts["queued"], counts["reread"], counts["known"], counts["skipped"],
             skip_log.name, counts["pruned"], merged)
    return 0


def load_seeds(paths: list[Path]) -> list[dict]:
    """Seed rows: company, country, sector, year, url (CSV with a header; '#' lines are comments)."""
    out: list[dict] = []
    for p in paths:
        with p.open(encoding="utf-8") as fh:
            rows = csv.DictReader(line for line in fh if line.strip() and not line.lstrip().startswith("#"))
            for row in rows:
                url = (row.get("url") or "").strip()
                company = (row.get("company") or "").strip()
                if not url.startswith(("http://", "https://")) or not company:
                    continue
                year = (row.get("year") or "").strip()
                out.append({
                    "company": company,
                    "country": (row.get("country") or "").strip() or None,
                    "sector": (row.get("sector") or "").strip() or None,
                    "year": int(year) if year.isdigit() else None,
                    "url": url,
                    "source": p.name,
                })
    return out


def cmd_harvest(settings: Settings, seed_paths: list[str], count: int) -> int:
    """Queue up to `count` public reports from the seed lists that GreenOrb hasn't read yet."""
    paths: list[Path] = []
    for sp in seed_paths:
        p = Path(sp)
        if p.is_dir():
            paths.extend(sorted(p.glob("*.csv")))
        elif p.is_file():
            paths.append(p)
        else:
            log.warning("Seed list %s not found; skipping.", p)
    seeds = load_seeds(paths)
    conn = _connect(settings)
    queued = conn.execute("SELECT count(*) AS n FROM esg.jobs WHERE status = 'queued' AND NOT (payload ? 'local_path')").fetchone()["n"]
    if queued >= count:
        log.info("Harvest skipped: %d report(s) already waiting in the queue.", queued)
        conn.close()
        return 0
    count -= queued
    known = db.known_source_urls(conn)
    todo = [s for s in seeds if s["url"] not in known]
    # Newest reports first, then spread across companies so one firm's archive doesn't fill a run.
    todo.sort(key=lambda s: -(s["year"] or 0))
    seen: set[str] = set()
    picked: list[dict] = []
    for s in todo:
        if len(picked) >= count:
            break
        key = db.name_key(s["company"])
        if key in seen:
            continue
        seen.add(key)
        picked.append(s)
    for s in todo:
        if len(picked) >= count:
            break
        if s not in picked:
            picked.append(s)
    for s in picked:
        company = db.resolve_company(conn, s["company"], country=s["country"])
        db.update_company_facts(conn, company["id"], country=s["country"], sector=s["sector"])
        report_id, job_id = db.register_url_report(conn, company=company, url=s["url"], year_hint=s["year"],
                                                   note=f"Found in seed list {s['source']}")
        log.info("queued %s %s → report #%s", company["name"], s["year"] or "", report_id)
    conn.commit()
    conn.close()
    log.info("Harvest: %d queued, %d seeds left to read, %d seeds in total.", len(picked), max(0, len(todo) - len(picked)), len(seeds))
    return 0


def _file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def _record_extras(conn, settings: Settings, report: dict, data: bytes, **source) -> int:
    """Read provenance, products and the LCA answer from one PDF and store them on its report."""
    doc = open_document(data, max_pages=settings.max_pages, ocr_pages=0)
    products = extract_products(doc)
    record = prov.build(data=data, metadata=doc.metadata, page_count=doc.page_count, report=report, **source)
    with conn.transaction():
        n = db.save_extras(conn, report_id=report["id"], company_id=report["company_id"], fiscal_year=report["fiscal_year"],
                           products=products, lca=extract_lca(doc), provenance=record)
    return n


def cmd_provenance(settings: Settings, folder: str | None, urls: bool, limit: int | None, force: bool) -> int:
    """Backfill provenance, products and LCA answers for reports processed before they were recorded."""
    conn = db.connect(settings.database_url)
    if not db.has_schema(conn, "provenance"):
        log.error("This database doesn't have migration 006 yet. Deploy the API (it migrates on start), then run this again.")
        return 1
    todo = conn.execute(
        """SELECT r.id, r.company_id, r.fiscal_year, r.file_sha256, r.file_size, r.source_url, r.source_type, r.file_name, r.created_at,
                  (rf.report_id IS NOT NULL) AS has_file
             FROM esg.reports r LEFT JOIN esg.report_files rf ON rf.report_id = r.id
            WHERE r.status = 'processed' AND (%s OR r.provenance IS NULL)
            ORDER BY r.id""",
        (force,),
    ).fetchall()
    log.info("Provenance: %d processed reports to describe.", len(todo))
    done = products = failed = 0

    def record(report: dict, data: bytes, **source) -> None:
        nonlocal done, products, failed
        try:
            products += _record_extras(conn, settings, report, data, **source)
            done += 1
        except Exception as exc:  # one unreadable file must not stop the run
            failed += 1
            log.warning("report #%s: %s", report["id"], exc)
        if done and done % 25 == 0:
            log.info("Provenance: %d described, %d product lines so far.", done, products)

    pending = {r["id"]: r for r in todo}
    # 1. Files in a local archive folder, matched by fingerprint (sizes first, so most files aren't hashed).
    if folder:
        by_size: dict[int, list[dict]] = {}
        for r in pending.values():
            if r["file_sha256"] and r["file_size"]:
                by_size.setdefault(int(r["file_size"]), []).append(r)
        for path in sorted(Path(folder).rglob("*.pdf")):
            if limit and done >= limit:
                break
            try:
                cands = by_size.get(path.stat().st_size)
            except OSError:
                continue
            if not cands:
                continue
            sha = _file_sha256(path)
            hit = next((r for r in cands if r["file_sha256"] == sha and r["id"] in pending), None)
            if hit:
                record(hit, path.read_bytes(), local_path=str(path))
                pending.pop(hit["id"], None)
    # 2. Uploads whose PDF is stored in the database.
    for r in [r for r in pending.values() if r["has_file"]]:
        if limit and done >= limit:
            break
        data = db.load_file(conn, r["id"])
        if data:
            record(r, data, source_url=r["source_url"] if r["source_type"] == "url" else None)
            pending.pop(r["id"], None)
    # 3. Public links: download again to read the file and the server's headers.
    if urls:
        for r in [r for r in pending.values() if r["source_url"]]:
            if limit and done >= limit:
                break
            info: dict = {}
            try:
                data, final = fetch_pdf(r["source_url"], max_mb=settings.max_download_mb, timeout_s=settings.download_timeout_s, info=info)
            except Exception as exc:  # noqa: BLE001 - a dead link is reported, not fatal
                failed += 1
                log.warning("report #%s: %s", r["id"], exc)
                continue
            record(r, data, source_url=r["source_url"], final_url=final, http=prov.http_info(info.get("headers")))
            pending.pop(r["id"], None)
    conn.close()
    log.info("Provenance: %d reports described, %d product lines, %d failed, %d left without a readable file.",
             done, products, failed, len(pending))
    return 0


def reread_columns(conn, report: dict, data: bytes, vector: bool) -> int:
    """Rewrite the stored passages of pages laid out in columns, so evidence and Ask read them column by
    column instead of line by line across the page. Figures are not touched. Returns pages rewritten."""
    import pymupdf

    from .chunks import chunk_page
    from .layout import page_text
    from .pdf import _clean_block

    vec = "embedding IS NOT NULL" if vector else "false"
    stored: dict[int, list[dict]] = {}
    for row in conn.execute(
        f"SELECT page, ord, content, {vec} AS vec FROM esg.chunks WHERE report_id = %s ORDER BY page, ord", (report["id"],)
    ).fetchall():
        stored.setdefault(row["page"], []).append(row)
    if not stored:
        return 0
    changed = 0
    doc = pymupdf.open(stream=data, filetype="pdf")
    with doc:
        for n, old in sorted(stored.items()):
            if not n or n > doc.page_count or any(o["vec"] for o in old):
                continue  # pages with embeddings would need new vectors: leave them for a full re-read
            text, columns = page_text(doc[n - 1])
            if not columns:
                continue
            new = chunk_page(n, _clean_block(text))
            if not new or [c.content for c in new] == [o["content"] for o in old]:
                continue
            with conn.transaction():
                conn.execute("DELETE FROM esg.chunks WHERE report_id = %s AND page = %s", (report["id"], n))
                with conn.cursor() as cur:
                    cur.executemany(
                        "INSERT INTO esg.chunks (report_id, company_id, page, ord, content) VALUES (%s,%s,%s,%s,%s)",
                        [(report["id"], report["company_id"], n, c.ord, c.content.replace("\x00", "")) for c in new],
                    )
            changed += 1
    return changed


def fill_pages(conn, report: dict, data: bytes, settings: Settings) -> int:
    """Store the text of ESG-relevant pages that an earlier, smaller passage limit left out, up to today's
    character budget. No LLM, figures untouched, pages already stored are left as they are. Returns pages added."""
    from .chunks import chunk_document, select_chunks
    from .pdf import open_document

    stored = {r["page"] for r in conn.execute("SELECT DISTINCT page FROM esg.chunks WHERE report_id = %s", (report["id"],)).fetchall()}
    cited = db.linked_pages(conn, report["id"])
    doc = open_document(data, max_pages=settings.max_pages, ocr_pages=0)
    keep = select_chunks(chunk_document(doc), stored | cited, settings.passage_limit, settings.passage_char_budget)
    new = [c for c in keep if c.page not in stored]
    if not new:
        return 0
    with conn.transaction(), conn.cursor() as cur:
        cur.executemany("INSERT INTO esg.chunks (report_id, company_id, page, ord, content) VALUES (%s,%s,%s,%s,%s)",
                        [(report["id"], report["company_id"], c.page, c.ord, c.content.replace("\x00", "")) for c in new])
    return len({c.page for c in new})


def cmd_retext(settings: Settings, folder: str | None, limit: int | None, fill: bool = False) -> int:
    """Re-read the page text of processed reports whose pages are laid out in columns (no LLM, figures unchanged)."""
    conn = db.connect(settings.database_url)
    vector = db.has_vector(conn)
    todo = conn.execute(
        """SELECT r.id, r.company_id, r.file_sha256, r.file_size, (rf.report_id IS NOT NULL) AS has_file
             FROM esg.reports r LEFT JOIN esg.report_files rf ON rf.report_id = r.id
            WHERE r.status = 'processed' AND EXISTS (SELECT 1 FROM esg.chunks c WHERE c.report_id = r.id)
            ORDER BY r.id"""
    ).fetchall()
    log.info("Column layout: checking %d processed reports for pages laid out in columns.", len(todo))
    pending = {r["id"]: r for r in todo}
    seen = reports = pages = failed = 0

    def handle(r: dict, data: bytes) -> None:
        nonlocal seen, reports, pages, failed
        seen += 1
        try:
            n = reread_columns(conn, r, data, vector)
            if fill and db.storage_tight(conn, settings):
                log.warning("Stopping --fill: the database is within %d MB of its %d MB limit. Run `trim` first.",
                            settings.storage_reserve_mb, settings.storage_limit_mb)
                fill = False
            if fill:
                n += fill_pages(conn, r, data, settings)
                # Page snapshots for reports read before they were kept (evidence view).
                if not conn.execute("SELECT 1 FROM esg.page_images WHERE report_id = %s LIMIT 1", (r["id"],)).fetchone():
                    from .snapshots import cited_pages, render_pages
                    db.save_snapshots(conn, r["id"], render_pages(data, cited_pages(db.stored_figures(conn, r["id"])), width=settings.snapshot_width,
                                                                 byte_budget=settings.snapshot_bytes, max_pages=settings.snapshot_pages))
        except Exception as exc:  # one unreadable file must not stop the run
            failed += 1
            log.warning("report #%s: %s", r["id"], exc)
            return
        if n:
            reports += 1
            pages += n
        if seen % 50 == 0:
            log.info("Column layout: %d reports checked, %d pages re-read in %d reports.", seen, pages, reports)

    if folder:
        by_size: dict[int, list[dict]] = {}
        for r in pending.values():
            if r["file_sha256"] and r["file_size"]:
                by_size.setdefault(int(r["file_size"]), []).append(r)
        for path in sorted(Path(folder).rglob("*.pdf")):
            if _stop or (limit and seen >= limit):
                break
            try:
                cands = by_size.get(path.stat().st_size)
            except OSError:
                continue
            if not cands:
                continue
            sha = _file_sha256(path)
            hit = next((r for r in cands if r["file_sha256"] == sha and r["id"] in pending), None)
            if hit:
                handle(hit, path.read_bytes())
                pending.pop(hit["id"], None)
    for r in [r for r in pending.values() if r["has_file"]]:
        if _stop or (limit and seen >= limit):
            break
        data = db.load_file(conn, r["id"])
        if data:
            handle(r, data)
            pending.pop(r["id"], None)
    conn.close()
    log.info("Column layout: %d reports checked, %d pages re-read in %d reports, %d failed, %d without a local file.",
             seen, pages, reports, failed, len(pending))
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="greenorb_worker", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("-v", "--verbose", action="store_true")
    sub = parser.add_subparsers(dest="cmd", required=True)
    rn = sub.add_parser("run", help="run the queue worker forever")
    rn.add_argument("--local-files", action="store_true", help="also take bulk-import jobs whose PDF is on this machine")
    rn.add_argument("--only-local", action="store_true", help=argparse.SUPPRESS)
    d = sub.add_parser("drain", help="process queued jobs then exit")
    d.add_argument("--max-jobs", type=int, default=None)
    d.add_argument("--local-files", action="store_true", help="also take bulk-import jobs whose PDF is on this machine")
    d.add_argument("--harvest", type=int, default=0, metavar="N", help="first queue up to N new reports from the seed lists")
    d.add_argument("--retry-no-llm", type=int, default=5, metavar="N",
                   help="also read again up to N reports that missed the LLM, when a provider works now (default 5; 0 turns it off)")
    d.add_argument("--seeds", nargs="*", default=[str(Path(__file__).resolve().parent.parent / "seeds")])
    h = sub.add_parser("harvest", help="queue public reports from seed lists (CSV: company,country,sector,year,url)")
    h.add_argument("--count", type=int, default=20)
    h.add_argument("seeds", nargs="*", default=[str(Path(__file__).resolve().parent.parent / "seeds")])
    a = sub.add_parser("analyse", help="analyse one PDF (no database needed)")
    a.add_argument("pdf")
    a.add_argument("--year", type=int, default=None)
    a.add_argument("--json", action="store_true")
    b = sub.add_parser("bulk", help="register a folder of local PDFs and process them")
    b.add_argument("folder")
    b.add_argument("--limit", type=int, default=None)
    b.add_argument("--pattern", default="*.pdf")
    b.add_argument("--store-files", action="store_true", help="also store PDFs in Postgres so citations open in the browser")
    b.add_argument("--no-process", action="store_true", help="only register and queue; process later with `drain` or `run`")
    b.add_argument("--batch", type=int, default=20, help="process after every N newly registered files (default 20)")
    b.add_argument("--retry-empty", action="store_true", help="also re-read files whose earlier pass found no figures")
    b.add_argument("--retry-no-llm", action="store_true", help="also re-read files read while no LLM was available (needs a working key)")
    b.add_argument("--retry-suspect", action="store_true", help="also re-read files with a figure too small for its unit (see `suspects`)")
    b.add_argument("--retry-old", action="store_true", help="also re-read files that an earlier version of the table reader read; stop and start it as you like")
    b.add_argument("--workers", type=int, default=1, help="read this many PDFs at once (default 1; 3 suits most laptops)")
    b.add_argument("--no-screen", action="store_true", help="load every PDF, even ones that don't look like this company's sustainability report")
    b.add_argument("--harvest", type=int, default=0, metavar="N", help="also download up to N public reports from worker/seeds/*.csv")
    b.add_argument("--db-limit-mb", type=float, default=float(os.environ.get("DB_LIMIT_MB", 0) or 0),
                   help="stop before the database grows past this size (free Neon: use 470)")
    dm = sub.add_parser("dump", help="write a golden-corpus case skeleton (page words) for a PDF")
    dm.add_argument("pdf")
    dm.add_argument("--pages", default=None, help='pages to keep, e.g. "41-44,60" (default: all)')
    dm.add_argument("--out", default=None)
    dm.add_argument("--name", default=None)
    ev = sub.add_parser("eval", help="precision and recall of the table reader over worker/tests/golden")
    ev.add_argument("folder", nargs="?", default=None)
    ev.add_argument("--strict", action="store_true", help="exit 1 if a passing case fails or a known gap is fixed but not relabelled")
    st = sub.add_parser("storage", help="show what takes space in the database and trim page text and snapshots (dry run)")
    st.add_argument("--apply", action="store_true", help="delete the rows shown and compact the tables")
    st.add_argument("--text-chars", type=int, default=None, help="page text to keep per report (default: PASSAGE_CHAR_BUDGET)")
    st.add_argument("--snapshot-bytes", type=int, default=None, help="snapshots to keep per report (default: SNAPSHOT_BYTES)")
    gc = sub.add_parser("geocode", help="place companies at the city their filing states, from stored page text (dry run)")
    gc.add_argument("--apply", action="store_true", help="save the places found")
    xb = sub.add_parser("xbrl", help="read BRSR filings' XBRL data files from disk (dry run; --apply stores the figures)")
    xb.add_argument("paths", nargs="+", help="XBRL files, or folders of .xml files")
    xb.add_argument("--apply", action="store_true", help="store the figures")
    rf = sub.add_parser("reflag", help="re-check stored signals against the current rules (dry run; no LLM)")
    rf.add_argument("folder", nargs="?", default=None, help="folder of PDFs: also recompute claim signals from each report's full text")
    rf.add_argument("--apply", action="store_true", help="save the decisions")
    au = sub.add_parser("audit", help="check every figure against its page and the company's other figures (dry run)")
    au.add_argument("--apply", action="store_true", help="correct and hold them; only companies not yet checked under the current rules")
    au.add_argument("--all", action="store_true", help="with --apply: check every company again")
    bk = sub.add_parser("backup", help="save a copy of the database in one .zip on this computer")
    bk.add_argument("file", nargs="?", default=None, help="where to write it (default: backups/greenorb-<date>.zip)")
    bk.add_argument("--all", action="store_true", help="also page text, page snapshots and stored PDFs, which can be made again from the reports")
    rs = sub.add_parser("restore", help="load such a copy into an empty database")
    rs.add_argument("file")
    sr = sub.add_parser("second", help="have a language model read pages again, blind, and compare (dry run)")
    sr.add_argument("--pages", type=int, default=12, help="pages per run (default 12)")
    sr.add_argument("--minutes", type=float, default=15.0, help="stop after this long (default 15)")
    sr.add_argument("--apply", action="store_true", help="store the readings and check the figures again")
    ag = sub.add_parser("again", help="read pages with held figures once more, with the reasons they were refused (dry run)")
    ag.add_argument("--pages", type=int, default=20, help="pages per run (default 20)")
    ag.add_argument("--minutes", type=float, default=10.0, help="stop after this long (default 10)")
    ag.add_argument("--apply", action="store_true", help="store what the pages prove and check the figures again")
    sp = sub.add_parser("spot", help="weekly spot check: read public figures picked at random again, blind; an error when too many are doubted")
    sp.add_argument("--sample", type=int, default=60)
    sp.add_argument("--limit", type=float, default=10.0, help="percent doubted by two readers that sets off the alarm (default 10: readers are wrong at times too, and 5 to 7 is usual)")
    sp.add_argument("--apply", action="store_true", help="hold the doubted figures")
    su = sub.add_parser("suspects", help="list stored figures too small to be company totals (dry run)")
    su.add_argument("--requeue", action="store_true", help="queue the affected reports to be read again")
    rt = sub.add_parser("retext", help="re-read stored page text of reports laid out in columns (no LLM; figures unchanged)")
    rt.add_argument("folder", nargs="?", default=None, help="local archive folder to match files from (by SHA-256)")
    rt.add_argument("--limit", type=int, default=None)
    rt.add_argument("--fill", action="store_true", help="also store ESG-relevant pages an earlier passage limit left out (PASSAGE_CHAR_BUDGET)")
    pv = sub.add_parser("provenance", help="record where each processed PDF came from, its products table and LCA answer")
    pv.add_argument("folder", nargs="?", default=None, help="local archive folder to match files from (by SHA-256)")
    pv.add_argument("--urls", action="store_true", help="also download linked reports again to read them")
    pv.add_argument("--limit", type=int, default=None)
    pv.add_argument("--force", action="store_true", help="redo reports that already have provenance")
    args = parser.parse_args(argv)

    handlers: list[logging.Handler] = [logging.StreamHandler()]
    if args.cmd == "bulk":
        # Keep a log next to the folder so a long run can be checked later.
        handlers.append(logging.FileHandler(Path(args.folder).resolve().parent / "bulk-log.txt", encoding="utf-8"))
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO, format="%(asctime)s %(levelname)s %(message)s",
                        handlers=handlers)
    logging.getLogger("httpx").setLevel(logging.WARNING)
    if args.cmd == "dump":
        return cmd_dump(args.pdf, args.pages, args.out, args.name)
    if args.cmd == "eval":
        return cmd_eval(args.folder, args.strict)
    if args.cmd == "analyse":
        os.environ.setdefault("DATABASE_URL", "unused")
    settings = Settings.from_env()
    if args.cmd == "run":
        return cmd_run(settings, local_files=args.local_files, only_local=args.only_local)
    if args.cmd == "drain":
        if args.harvest:
            cmd_harvest(settings, args.seeds, args.harvest)
        return cmd_run(settings, drain=True, max_jobs=args.max_jobs, local_files=args.local_files, retry_no_llm=args.retry_no_llm)
    if args.cmd == "harvest":
        return cmd_harvest(settings, args.seeds, args.count)
    if args.cmd == "analyse":
        return cmd_analyse(settings, args.pdf, args.year, args.json)
    if args.cmd == "storage":
        return cmd_storage(settings, args.apply, args.text_chars if args.text_chars is not None else settings.passage_char_budget,
                           args.snapshot_bytes if args.snapshot_bytes is not None else settings.snapshot_bytes)
    if args.cmd == "geocode":
        return cmd_geocode(settings, args.apply)
    if args.cmd == "xbrl":
        return cmd_xbrl(settings, args.paths, args.apply)
    if args.cmd == "reflag":
        return cmd_reflag(settings, args.folder, args.apply)
    if args.cmd == "audit":
        return cmd_audit(settings, args.apply, args.all)
    if args.cmd == "backup":
        return cmd_backup(settings, args.file, args.all)
    if args.cmd == "restore":
        return cmd_restore(settings, args.file)
    if args.cmd == "second":
        return cmd_second(settings, args.pages, args.apply, args.minutes)
    if args.cmd == "again":
        return cmd_again(settings, args.pages, args.apply, args.minutes)
    if args.cmd == "spot":
        return cmd_spot(settings, args.sample, args.apply, args.limit)
    if args.cmd == "suspects":
        return cmd_suspects(settings, args.requeue)
    if args.cmd == "retext":
        return cmd_retext(settings, args.folder, args.limit, args.fill)
    if args.cmd == "provenance":
        return cmd_provenance(settings, args.folder, args.urls, args.limit, args.force)
    if args.cmd == "bulk":
        return cmd_bulk(settings, args.folder, args.limit, args.store_files, not args.no_process, args.pattern, args.batch,
                        args.retry_empty, args.workers, not args.no_screen, args.db_limit_mb, args.harvest,
                        retry_no_llm=args.retry_no_llm, retry_suspect=args.retry_suspect, retry_old=args.retry_old)
    return 1


if __name__ == "__main__":
    sys.exit(main())
