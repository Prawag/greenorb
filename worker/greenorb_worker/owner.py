"""Whose report is this?

Reports were collected by searching for a company's name, and a search for "Bank of India" can bring back "BNY", one for
"Consolidated Edison" Edison International, one for "Galaxy Entertainment" Galaxy Digital. Every figure of such a report
is wrong for the company it is filed under, and each looks perfectly sound on its own. A company's own report names the
company, again and again. This module counts, over all the text kept from a report, how many pages name the company it
is filed under and how many name each other company in the directory.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field

VERSION = 1

# Legal forms and words so common in company names that they identify nobody.
_LEGAL = frozenset("ltd limited plc inc incorporated llc corporation corp co company companies sa ag nv se spa ab asa oyj bhd kgaa gmbh group holdings holding the of and "
                   "de la le und pref shs adr class".split())
GENERIC = frozenset("""
international global india indian industries industry technologies technology services service solutions enterprises systems energy power bank banco financial
finance capital resources trust new first general national american america united china chinese japan usa us uk products pharmaceuticals pharmaceutical
pharma chemicals chemical foods food motors motor electric electrical electronics insurance cement steel oil gas telecom communications communication
infrastructure projects engineering life health healthcare materials mining metals properties property real estate development investment investments
management asset retail stores brands beverages laboratories sciences science medical auto automotive airlines airport airports ports logistics shipping
transport hotels entertainment media networks network software data digital water utilities utility petroleum fertilizers sugar paper textiles
machinery equipment semiconductor construction housing home homes wealth fund partners consulting commercial industrial city state central southern
northern eastern western north south east west pacific asia asian europe european canadian canada africa thai hong kong singapore taiwan korea korean saudi arabian
abu dhabi dubai royal great green public republic people peoples financials securities property-casualty business consumer products edison galaxy
""".split())
# Names in the directory that are also ordinary words, assurers or suppliers named in everyone's report.
_ORDINARY = frozenset("""
total target gap shell apple ball visa orange next sage dover intel block snap mosaic progressive best workday carbon vale sun star unity match international
waste-management partners waters booking investor agile urban first-financial global-health bank-of legend equitable clean-harbors sistema kingdom general
universal continental alliance southern deloitte deloitte-and-associes kpmg ernst-and-young pwc sgs dnv intertek bureau-veritas microsoft google alphabet amazon cargill
s-and-p-global moody-s msci cdp sustainalytics power-grid national-grid data-patterns trade-desk linkedin facebook meta-platforms zoom oracle sap salesforce
""".split())


def plain(text: str) -> str:
    t = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().lower().replace("&", " and ")
    return " " + re.sub(r"[^a-z0-9]+", " ", t).strip() + " "


def core(name: str) -> str:
    """The name without its legal form: "Tata Steel Ltd." → " tata steel "."""
    words = plain(re.sub(r"\([^)]*\)?", " ", name)).split()
    while words and words[-1] in _LEGAL:
        words.pop()
    while words and words[0] in ("the",):
        words.pop(0)
    return " " + " ".join(words) + " " if words else ""


def distinct(name: str) -> list[str]:
    return [w for w in core(name).split() if w not in GENERIC and w not in _LEGAL and (len(w) >= 3 or any(c.isdigit() for c in w))]


def acronym(name: str) -> str | None:
    words = [w for w in core(name).split() if w not in ("of", "and", "the", "de", "for")]
    a = "".join(w[0] for w in words)
    return a.upper() if 3 <= len(a) <= 6 else None


@dataclass
class Owner:
    verdict: str = "unknown"       # own | other | unseen (no page names the company) | unknown (too little text)
    own: int = 0                   # pages that name the company
    weak: int = 0                  # pages with only part of its name
    pages: int = 0
    other: str | None = None       # the other company named most
    other_pages: int = 0
    others: list[tuple[str, int]] = field(default_factory=list)


def whose(name: str, texts: list[str], directory: list[tuple[str, str]], *, aliases: list[str] | None = None, title: str | None = None) -> Owner:
    """`texts` are the stored pages of the report; `directory` is (name, core) of every company."""
    out = Owner(pages=len(texts))
    mine = core(name)
    words = distinct(name)
    also = [core(a) for a in aliases or [] if len(core(a).strip()) >= 3]
    short = acronym(name)
    pages = [plain(t) for t in texts] + ([plain(title)] if title else [])
    raw = list(texts) + ([title] if title else [])
    for p, r in zip(pages, raw):
        squashed = p.replace(" ", "")
        named = (mine.strip() and (mine in p or mine.replace(" ", "") in squashed)) or any(a in p for a in also) \
            or (short and re.search(rf"\b{short}\b", r)) or (words and len(words) >= 2 and all(f" {w} " in p for w in words)) \
            or (len(words) == 1 and len(words[0]) >= 4 and (words[0] in squashed) and len(core(name).split()) <= 2)
        if named:
            out.own += 1
        elif any(f" {w} " in p for w in (words or core(name).split())):
            out.weak += 1
    counts: dict[str, int] = {}
    for other_name, c in directory:
        key = c.strip().replace(" ", "-")
        if len(c.strip()) < 5 or key in _ORDINARY or c == mine or c.strip() in mine or mine.strip() in c or key.split("-")[0] in GENERIC and len(key.split("-")) == 1:
            continue
        n = sum(1 for p in pages if c in p)
        if n:
            counts[other_name] = n
    out.others = sorted(counts.items(), key=lambda kv: -kv[1])[:4]
    if out.others:
        out.other, out.other_pages = out.others[0]
    chars = sum(len(t) for t in texts)
    if out.own and not (out.other_pages >= 5 and out.other_pages >= 4 * out.own):
        out.verdict = "own"
    elif out.other_pages >= 3 and out.other_pages >= 3 * max(1, out.own):
        out.verdict = "other"
    elif chars < 6000 or len(texts) < 4:
        out.verdict = "unknown"
    else:
        out.verdict = "unseen"
    return out
