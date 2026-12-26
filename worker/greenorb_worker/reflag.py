"""Re-check stored signals about a company's claims against the current rules, without reading any report again.

A signal raised under older rules is hidden from public pages (esg.public_flags). Each one is judged here from the page
text kept for the report. It either holds under the current rule (and becomes public again), or is filed as a reader
note for reviewers. Nothing is deleted. The signals about numbers follow the figures instead (number_signals.py).
"""
from __future__ import annotations

from types import SimpleNamespace

from .flags import MIN_PAGES_FOR_ABSENCE, net_zero_gap
from .signals import detect_claims

KEEP, READER = "keep", "reader"
CLAIMS = ("NEUTRALITY_VIA_OFFSETS", "NET_ZERO_NO_INTERIM")


def _doc(pages: dict[int, str]):
    return SimpleNamespace(pages=[SimpleNamespace(number=n, text=t or "") for n, t in sorted(pages.items())])


CLAIM_RULES = {"NEUTRALITY_VIA_OFFSETS": 6, "NET_ZERO_NO_INTERIM": 3}      # the rules version that last changed how each claim is read (signals.py)


def judge(flag: dict, pages: dict[int, str]) -> tuple[str, dict]:
    """(verdict, changes) for one stored signal about a claim. `pages` is the report's stored page text. `changes` may
    carry a new code, severity or title."""
    code, ev = flag["code"], flag.get("evidence") or {}
    unconfirmed = {"code": "CLAIM_UNCONFIRMED", "severity": "info"}
    if (flag.get("rules_version") or 0) >= CLAIM_RULES[code]:
        # Judged under the claim rules in force, perhaps from the full PDF. The stored pages can only know less:
        # on 22 Dec re-judging from them filed six confirmed net-zero signals that no rule had changed for.
        return KEEP, {}
    if code == "NEUTRALITY_VIA_OFFSETS":
        page = ev.get("page")
        text = pages.get(page) if isinstance(page, int) else None
        claims = detect_claims(_doc({page or 0: text or ev.get("quote") or ""}), flag.get("company"))
        ok = claims.carbon_neutral_claim and claims.offsets_mentioned
        return (KEEP, {"title": "Carbon-neutral claim that rests on offsets or certificates"}) if ok else (READER, unconfirmed)

    # "No nearer target anywhere" can only be said of a document read in full: enough of its pages must be stored.
    claims = detect_claims(_doc(pages), flag.get("company"))
    claims.pages_scanned = max(claims.pages_scanned, int(flag.get("page_count") or 0))
    ok = net_zero_gap(claims) and claims.pages_with_text >= MIN_PAGES_FOR_ABSENCE
    return (KEEP, {"severity": "low", "title": f"Net-zero by {claims.net_zero_year} without an interim target"}) if ok else (READER, unconfirmed)


def claim_flags(claims) -> list:
    """The claim signals a fully read document supports (the same two rules flags.evaluate applies)."""
    from .flags import evaluate
    from .signals import Assurance
    found = evaluate([], report_year=None, assurance=Assurance(), claims=claims, conflicts=[], history={})
    return [f for f in found if f.code in CLAIMS]
