"""One report, end to end: fetch → parse → extract → ground → validate → index → store."""
from __future__ import annotations

import hashlib
import logging
import time
from collections import Counter
from typing import Callable

from . import again, db
from .chunks import chunk_document, select_chunks
from .config import Settings
from .denominators import extract_denominators
from .directory import aliases_of
from .extract_llm import extract_with_llm
from .fetch import FetchError, fetch_pdf
from .geo import extract_hq
from .flags import evaluate
from .llm import LLMClient
from .metrics import METRICS
from .numbers import detect_locale, detect_report_year
from .owner import whose
from .pdf import open_document
from .products import extract_lca, extract_products
from .prose import extract_prose
from . import provenance as prov
from .select import merge
from .snapshots import cited_pages, render_pages
from .signals import detect_assurance, detect_claims, detect_frameworks
from .tables import extract_page, table_tail

log = logging.getLogger(__name__)


class PermanentError(RuntimeError):
    """Errors that retrying will not fix (bad PDF, blocked URL, ...). `code` is the stored reason."""

    def __init__(self, message: str, code: str = "error"):
        super().__init__(message)
        self.code = code


class TransientError(RuntimeError):
    """Errors worth another attempt (a busy source site). `code` is the stored reason."""

    def __init__(self, message: str, code: str = "error"):
        super().__init__(message)
        self.code = code


def _read_pages(doc, locale: str, year: int | None) -> list:
    """Every page's table readings, handing each page the header of a table left open on the one before."""
    out: list = []
    tail = None
    for p in doc.pages:
        out.extend(extract_page(p, locale=locale, doc_year=year, prev=tail))
        tail = table_tail(p, year, tail)
    return out


# Raise when the table reader learns something that changes many readings: `bulk --retry-old` then reads the files again
# that an earlier one read. 2: years by columns, totals by block, units in headings (December 2026). 3: refused figures are
# read again with the reason (again.py), and the model says of every figure whether it covers the whole company.
READER_VERSION = 3


def read_tables(doc, year_hint: int | None = None) -> tuple[list, int | None, str | None, str, str]:
    """The deterministic pass: every table reading, plus the report year it implies.

    Returns (candidates, fiscal_year, period_label, year_method, locale). Shared by `analyse` and the
    golden-corpus evaluation, so the corpus measures exactly what production runs."""
    texts = [p.text for p in doc.pages]
    locale = detect_locale("\n".join(texts))
    year, period_label, year_method = detect_report_year(texts, year_hint)
    table = _read_pages(doc, locale, year)
    # The latest year with GHG data in the tables is the most reliable report year.
    ghg_years = Counter(c.fiscal_year for c in table if c.metric.startswith("ghg_") and c.value is not None)
    if ghg_years:
        top = max(ghg_years)
        if year is None or abs(top - year) <= 2:
            if top != year:
                period_label = next((c.period_label for c in table if c.fiscal_year == top and c.period_label), period_label)
            if top != year:
                # "Current year" / "Previous year" columns were dated from the first guess: read them again.
                table = _read_pages(doc, locale, top)
            year, year_method = top, "tables"
    return table, year, period_label, year_method, locale


def zero_reason(doc, table: list, llm_status: str) -> str:
    """Why a report yielded no environmental figure, as one stable word for the pipeline summary:
      scanned_no_ocr      most pages are images and OCR did not read them
      no_keywords         no page mentions emissions, energy, water or waste: probably not an ESG disclosure
      truncated           the report is longer than MAX_PDF_PAGES and the unread part may hold the figures
      llm_missed          the topics are there, the table reader found nothing, and no LLM was available for prose
      values_rejected     readings were found but none survived (no unit, no period, or not on the page)
      keywords_no_tables  the topics are there but no figure could be read from tables or prose (often charts)
    """
    from .extract_llm import score_pages

    pages = len(doc.pages) or 1
    if sum(p.scanned and not p.ocr for p in doc.pages) > 0.5 * pages:
        return "scanned_no_ocr"
    if not any(score_pages(doc).values()):
        return "truncated" if doc.page_count > len(doc.pages) else "no_keywords"
    if doc.page_count > len(doc.pages) and not table:
        return "truncated"
    if table:
        return "values_rejected"
    if llm_status != "used":
        return "llm_missed"
    return "keywords_no_tables"


def analyse(
    data: bytes,
    *,
    settings: Settings,
    llm: LLMClient,
    year_hint: int | None = None,
    history: dict | None = None,
    country_hint: str | None = None,
    company_name: str | None = None,
    aliases: list[str] | None = None,
    directory: list[tuple[str, str]] | None = None,
    progress: Callable[[str, str, int], None] = lambda *_: None,
) -> dict:
    """Pure analysis (no database): returns candidates, flags, chunks and report metadata."""
    t0 = time.time()
    timings: dict[str, float] = {}
    mark = [t0]

    def lap(stage: str) -> None:
        now = time.time()
        timings[stage] = round(timings.get(stage, 0.0) + now - mark[0], 2)
        mark[0] = now

    progress("parse", "Reading PDF layout", 15)
    try:
        doc = open_document(data, max_pages=settings.max_pages, ocr_pages=settings.ocr_pages)
    except Exception as exc:  # corrupt, encrypted or not a PDF
        raise PermanentError(f"Could not read the PDF: {exc}", "encrypted" if "password" in str(exc).lower() else "unreadable_pdf") from exc
    if not doc.pages:
        raise PermanentError("The PDF has no pages.", "unreadable_pdf")
    text_pages = sum(1 for p in doc.pages if len(p.text) > 40)
    if text_pages == 0:
        raise PermanentError("The PDF has no extractable text (scanned images and OCR unavailable).", "no_text")
    progress("parse", f"{doc.page_count} pages, {text_pages} with text, {sum(p.ocr for p in doc.pages)} OCR'd", 25)

    lap("parse")
    progress("extract", "Parsing tables", 35)
    table, year, period_label, year_method, locale = read_tables(doc, year_hint)
    # Figures stated in sentences, only for metric and year pairs no table gave.
    prose = extract_prose(doc, year, locale, {(c.metric, c.fiscal_year) for c in table if c.value is not None})
    table = table + prose
    lap("tables")
    progress("extract", f"Table parser found {len(table)} readings", 45)

    have_families = {METRICS[c.metric].family for c in table if c.value is not None and c.fiscal_year == year}
    missing = {"ghg", "energy", "water", "waste"} - have_families
    llm_cands, llm_notes = [], []
    if llm.configured:
        progress("extract", f"Asking the LLM to read the key pages (missing: {', '.join(sorted(missing)) or 'none, cross-checking'})", 50)
        llm_cands, llm_notes = extract_with_llm(
            llm, doc, locale=locale, missing_families=missing,
            chars_per_call=settings.llm_chars_per_call, max_calls=settings.llm_max_calls,
            log_fn=lambda m: progress("extract", m, 60),
        )
    else:
        llm_notes.append("No LLM configured: table extraction only.")
    for n in llm_notes:
        progress("extract", n, 65)
    lap("llm")

    candidates, conflicts = merge(table, llm_cands)
    # The checks that decide what is shown look at each reading now, while the whole report is at hand. A page with a reading
    # they would refuse goes back to the model with the reasons, so the right figure is stored the first time.
    reread = {"pages": 0, "found": 0, "replaced": 0}
    if llm.configured and settings.reread_pages > 0:
        candidates, reread = again.improve(candidates, {p.number: p.text for p in doc.pages}, llm, company=company_name, aliases=aliases, doc_year=year, max_pages=settings.reread_pages)
        if reread["pages"]:
            progress("extract", f"Read {reread['pages']} page(s) again after a refusal: {reread['found']} proven figure(s) found, {reread['replaced']} replaced", 68)
    lap("again")
    if year is None:
        ys = [c.fiscal_year for c in candidates if c.status != "rejected"]
        year = max(ys) if ys else None
    candidates += extract_denominators(doc, year)

    products = extract_products(doc)
    lca = extract_lca(doc)
    if products:
        progress("extract", f"Products and services: {len(products)} lines from page {products[0].page}", 70)

    progress("validate", "Checking assurance, targets and consistency", 72)
    assurance = detect_assurance(doc)
    claims = detect_claims(doc, company_name)
    frameworks = detect_frameworks(doc)
    chart_pages = [p.number for p in doc.pages if p.chart]
    flags = evaluate(candidates, report_year=year, assurance=assurance, claims=claims, conflicts=conflicts, history=history or {},
                     chart_pages=chart_pages)

    lap("checks")
    progress("index", "Building passages for Ask-the-report", 80)
    cited = {c.page for c in candidates if c.page}
    for f in flags:
        ev = getattr(f, "evidence", None) or {}
        cited.update(p for p in [ev.get("page"), *(ev.get("pages") or [])] if isinstance(p, int))
    if assurance and isinstance(getattr(assurance, "page", None), int):
        cited.add(assurance.page)
    cited |= {p.page for p in products if p.page}                 # the products table and the LCA answer are linked from
    if lca and getattr(lca, "page", None):                         # the company and report pages: keep their text too
        cited.add(lca.page)
    chunks = select_chunks(chunk_document(doc), cited, settings.passage_limit, settings.passage_char_budget)
    embeddings = None
    if llm.embeddings_provider != "none" and chunks:
        try:
            embeddings = []
            for i in range(0, len(chunks), 64):
                embeddings.extend(llm.embed([c.content for c in chunks[i:i + 64]]) or [])
                progress("index", f"Embedded {min(i + 64, len(chunks))}/{len(chunks)} passages", 85)
            if len(embeddings) != len(chunks):
                embeddings = None
        except Exception as exc:  # embeddings are optional: fall back to full-text search
            progress("index", f"Embeddings failed ({exc}); full-text search only", 85)
            embeddings = None

    kept = [c for c in candidates if c.status != "rejected" and c.value is not None]
    llm_status = "not_configured" if not llm.configured else "unavailable" if any(n.startswith("LLM unavailable") for n in llm_notes) else "used"
    lap("index")
    environmental = [c for c in kept if METRICS[c.metric].kind != "denominator"]
    stats = {
        "reader": READER_VERSION,
        "llm_status": llm_status,
        "zero_reason": zero_reason(doc, table, llm_status) if not environmental else None,
        "pages_read": len(doc.pages),
        "pages_not_read": max(0, doc.page_count - len(doc.pages)),
        "locale": locale,
        "year_method": year_method,
        "table_readings": len(table) - len(prose),
        "prose_readings": len(prose),
        "chart_pages": chart_pages[:20],
        "llm_readings": len(llm_cands),
        "llm_rejected": sum(1 for c in llm_cands if c.status == "rejected"),
        "metrics_kept": len(kept),
        "conflicts": len(conflicts),
        "read_again": reread,
        "ocr_pages": sum(p.ocr for p in doc.pages),
        "scanned_pages": sum(p.scanned for p in doc.pages),
        "seconds": round(time.time() - t0, 1),
        "timings": timings,   # seconds per stage: parse, tables, llm, again, checks, index (fetch, snapshots and store are added by process_job)
        "llm_notes": llm_notes,
    }
    title = (doc.metadata.get("title") or "").strip() or None
    owner = whose(company_name, [p.text for p in doc.pages], directory, aliases=aliases, title=title) if company_name and directory else None
    if owner and not owner.theirs:
        progress("validate", f"Whose report this is: {owner.reason()}", 90)
    return {
        "owner": owner,
        "candidates": candidates,
        "flags": flags,
        "chunks": chunks,
        "embeddings": embeddings,
        "assurance": assurance,
        "frameworks": frameworks,
        "fiscal_year": year,
        "period_label": period_label,
        "page_count": doc.page_count,
        "title": title[:300] if title and len(title) > 4 else None,
        "stats": stats,
        "sha256": hashlib.sha256(data).hexdigest(),
        "size": len(data),
        "products": products,
        "lca": lca,
        "hq": extract_hq(doc, country_hint),
        "pdf_metadata": dict(doc.metadata or {}),
    }


def process_job(conn, job: dict, settings: Settings, llm: LLMClient) -> str:
    job_id = job["id"]
    report_id = (job.get("payload") or {}).get("report_id") or job.get("report_id")

    def progress(stage: str, message: str, pct: int) -> None:
        db.job_log(conn, job_id, message, stage=stage, progress=pct)
        log.info("[job %s] %s", job_id, message)

    report = db.load_report(conn, report_id) if report_id else None
    if not report:
        db.job_failed(conn, job, f"Report {report_id} no longer exists.", retryable=False, code="no_source")
        return "failed"
    conn.execute("UPDATE esg.reports SET status = 'processing', error = NULL WHERE id = %s", (report_id,))
    progress("fetch", f"Processing {report['company_name']} report #{report_id}", 5)
    t_fetch = time.time()
    try:
        data = db.load_file(conn, report_id)
        store_file = None
        final_url = None
        fetch_info: dict = {}
        local_path = (job.get("payload") or {}).get("local_path")
        if data is None and local_path:
            try:
                with open(local_path, "rb") as fh:
                    data = fh.read()
            except OSError as exc:
                raise PermanentError(f"Local file is not readable on this worker: {local_path} ({exc.strerror})", "missing_file") from exc
        if data is None:
            if not report.get("source_url"):
                raise PermanentError("Nothing to process: no uploaded file and no source URL.", "no_source")
            progress("fetch", f"Downloading {report['source_url']}", 8)
            try:
                data, final_url = fetch_pdf(report["source_url"], max_mb=settings.max_download_mb, timeout_s=settings.download_timeout_s,
                                            info=fetch_info, year_hint=report.get("fiscal_year"))
            except FetchError as exc:
                # A busy or unreachable site is retried with backoff; a refusal or a non-PDF is final.
                raise (TransientError if exc.transient else PermanentError)(str(exc), exc.code) from exc
            progress("fetch", f"Downloaded {len(data) / 1_048_576:.1f} MB", 12)
            if settings.store_fetched_pdfs:
                store_file = data
        fetch_s = round(time.time() - t_fetch, 2)
        result = analyse(
            data, settings=settings, llm=llm, year_hint=report.get("fiscal_year"),
            history=db.history(conn, report["company_id"], report_id), company_name=report.get("company_name"), country_hint=report.get("company_country"), progress=progress,
            aliases=[*(report.get("company_aliases") or []), *aliases_of(report.get("company_name") or "")], directory=db.directory_names(conn) if db.checks_ready(conn) else None,
        )
        result["final_url"] = final_url if final_url and final_url != report.get("source_url") else None
        result["provenance"] = prov.build(
            data=data, metadata=result["pdf_metadata"], page_count=result["page_count"], report=report,
            source_url=None if local_path else report.get("source_url"), final_url=final_url,
            http=prov.http_info(fetch_info.get("headers")), local_path=local_path,
        )
        result["stats"]["timings"]["fetch"] = fetch_s
        t_snap = time.time()
        if db.storage_tight(conn, settings):
            # Near the database limit: keep what the figures need (their pages' text), leave the extras.
            cited = {c.page for c in result["candidates"] if c.page}
            result["chunks"] = [c for c in result["chunks"] if c.page in cited]
            result["embeddings"] = None
            result["snapshots"] = []
            result["stats"]["storage_tight"] = True
            progress("store", "The database is near its size limit: storing only the cited pages' text and no snapshots", 91)
        else:
            result["snapshots"] = render_pages(data, cited_pages(result["candidates"]), width=settings.snapshot_width,
                                               byte_budget=settings.snapshot_bytes, max_pages=settings.snapshot_pages)
        result["stats"]["timings"]["snapshots"] = round(time.time() - t_snap, 2)
        progress("store", f"Saving metrics, flags, passages and {len(result['snapshots'])} page snapshot(s)", 92)
        counts = db.save_results(conn, report=report, result=result, store_file=store_file)
        try:   # hold figures that now disagree with this company's other years, and lift holds that no longer apply
            db.audit_company(conn, report["company_id"])
        except Exception as exc:  # a cross-check must never fail a report that was read and saved
            log.warning("Cross-check of company #%s failed: %s", report["company_id"], str(exc).splitlines()[0])
        kept = result["stats"]["metrics_kept"]
        db.job_succeeded(conn, job_id, f"Done: {kept} metrics, {counts['flags']} flags, {counts['chunks']} passages in {result['stats']['seconds']}s.")
        return "succeeded"
    except PermanentError as exc:
        return db.job_failed(conn, job, str(exc), retryable=False, code=exc.code)
    except TransientError as exc:
        return db.job_failed(conn, job, str(exc), retryable=True, code=exc.code)
    except Exception as exc:  # network blips, provider outages, DB hiccups: retry with backoff
        log.exception("job %s failed", job_id)
        return db.job_failed(conn, job, f"{type(exc).__name__}: {exc}", retryable=True, code="error")
