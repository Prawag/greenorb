"""Re-check stored signals against the current rules, without reading any report again.

A signal raised under older rules is hidden from public pages (esg.public_flags). Each one is judged here from
what is already stored: the figures it is about, and the page text kept for the report. It either holds under
the current rule (and becomes public again), or is filed as a reader note for reviewers. Nothing is deleted.
"""
from __future__ import annotations

from types import SimpleNamespace

from .audit import label_hold
from .flags import MIN_PAGES_FOR_ABSENCE, SCOPE2_KEYS, net_zero_gap, restatement_ok, spike_ok, sum_mismatch_ok
from .signals import detect_claims

KEEP, READER = "keep", "reader"


def _doc(pages: dict[int, str]):
    return SimpleNamespace(pages=[SimpleNamespace(number=n, text=t or "") for n, t in sorted(pages.items())])


CLAIM_RULES = 3      # the rules version that last changed how climate claims are read (signals.py)


def judge(flag: dict, figures: dict[tuple[str, int], dict], pages: dict[int, str]) -> tuple[str, dict]:
    """(verdict, changes) for one stored signal. `figures` are the report's primary figures by (metric, year);
    `pages` is the report's stored page text. `changes` may carry a new code, severity or title."""
    code, ev = flag["code"], flag.get("evidence") or {}
    metric, year, value = flag.get("metric"), flag.get("fiscal_year"), flag.get("value")
    note = {"code": "READING_CHECK", "severity": "info"}

    def unsound(fig: dict | None) -> bool:
        """The figure is held, or its row label does not read as its metric: nothing to build a signal on."""
        return bool(fig) and bool(fig.get("held") or (fig.get("metric") and label_hold(fig)))

    if code in ("YOY_SWING", "SCOPE_SUM_MISMATCH", "RESTATEMENT") and unsound(flag):
        return READER, note
    if code in ("MARKET_SCOPE2_ZERO", "SCOPE1_NIL"):
        return KEEP, {}

    if code == "YOY_SWING":
        prev = figures.get((metric, year - 1)) if metric and year else None
        latest = max((y for (m, y) in figures if m == metric), default=None)
        if not value or not prev or not prev["value"] or year != latest or unsound({**prev, "metric": metric}):
            return READER, note
        same_table = prev["page"] == flag.get("page") and prev["method"] == "table" and flag.get("method") == "table"
        if not spike_ok(metric, float(prev["value"]), float(value), same_table=same_table):
            return READER, note
        return KEEP, {"severity": "medium" if value / prev["value"] - 1 >= 1 else "low"}

    if code == "SCOPE_SUM_MISMATCH":
        s1 = figures.get(("ghg_scope1", year)) if year else None
        options = [figures[(k, year)] for k in SCOPE2_KEYS if (k, year) in figures] if year else []
        if not value or not s1 or not options:
            return READER, note
        s2 = min(options, key=lambda o: abs(value - (s1["value"] + o["value"])))
        if unsound({**s1, "metric": "ghg_scope1"}) or unsound({**s2, "metric": "ghg_scope2"}):
            return READER, note
        same_table = all(x["page"] == flag.get("page") and x["method"] == "table" for x in (s1, s2)) and flag.get("method") == "table"
        ok = sum_mismatch_ok(float(value), float(s1["value"] + s2["value"]), same_table=same_table)
        return (KEEP, {"severity": "low"}) if ok else (READER, note)

    if code == "RESTATEMENT":
        earlier = ev.get("previous_value")
        if not value or not earlier:
            return READER, note
        if flag.get("previous_id") and (flag.get("previous_fy") or 0, flag["previous_id"]) > (flag.get("report_fy") or 9999, flag.get("report_id") or 0):
            return READER, {"code": "RESTATED_LATER", "severity": "info"}      # the later report carries this restatement
        ok = restatement_ok(float(value), float(earlier), both_tables=flag.get("method") == "table")
        return (KEEP, {}) if ok else (READER, note)

    unconfirmed = {"code": "CLAIM_UNCONFIRMED", "severity": "info"}
    if code in ("NEUTRALITY_VIA_OFFSETS", "NET_ZERO_NO_INTERIM") and (flag.get("rules_version") or 0) >= CLAIM_RULES:
        # Judged under the claim rules in force, perhaps from the full PDF. The stored pages can only know less:
        # on 22 Dec re-judging from them filed six confirmed net-zero signals that no rule had changed for.
        return KEEP, {}
    if code == "NEUTRALITY_VIA_OFFSETS":
        page = ev.get("page")
        text = pages.get(page) if isinstance(page, int) else None
        claims = detect_claims(_doc({page or 0: text or ev.get("quote") or ""}), flag.get("company"))
        ok = claims.carbon_neutral_claim and claims.offsets_mentioned
        return (KEEP, {"title": "Carbon-neutral claim that rests on offsets or certificates"}) if ok else (READER, unconfirmed)

    if code == "NET_ZERO_NO_INTERIM":
        # "No nearer target anywhere" can only be said of a document read in full: enough of its pages must be stored.
        claims = detect_claims(_doc(pages), flag.get("company"))
        claims.pages_scanned = max(claims.pages_scanned, int(flag.get("page_count") or 0))
        ok = net_zero_gap(claims) and claims.pages_with_text >= MIN_PAGES_FOR_ABSENCE
        return (KEEP, {"severity": "low", "title": f"Net-zero by {claims.net_zero_year} without an interim target"}) if ok else (READER, unconfirmed)

    return READER, note


def claim_flags(claims) -> list:
    """The claim signals a fully read document supports (the same two rules flags.evaluate applies)."""
    from .flags import evaluate
    from .signals import Assurance
    found = evaluate([], report_year=None, assurance=Assurance(), claims=claims, conflicts=[], history={})
    return [f for f in found if f.code in ("NET_ZERO_NO_INTERIM", "NEUTRALITY_VIA_OFFSETS")]
