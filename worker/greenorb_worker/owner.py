"""Whose report is this?

Reports were collected by searching for a company's name, and a search for "Bank of India" can bring back BNY's report,
one for "Consolidated Edison" Edison International's, one for "Galaxy Entertainment" Galaxy Digital's. Every figure of
such a report is wrong for the company it is filed under, and each looks perfectly sound on its own. On 25 December 2026
about one report in ten was somebody else's.

A company's own report names the company, again and again: on the cover, in the running head, in the text. So:

  own      its pages name the company it is filed under
  other    they name another company of the directory instead, or their running head is another organisation's
  part     their running head is a subsidiary's or a branch's ("BOC Hong Kong (Holdings)", "Carrefour Brasil")
  unseen   there is enough text, and no page names the company
  unknown  too little text to tell

Figures from a report that is not the company's own are not shown. `reviewed()` holds the reports a person (or a careful
second reading) has settled, and always wins over the count.
"""
from __future__ import annotations

import csv
import re
import unicodedata
from collections import Counter
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

VERSION = 3
DATA = Path(__file__).resolve().parent / "data"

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
# Stock exchanges, rating agencies, registrars and assurers stand in every listed company's report. For these the name in
# the text proves nothing: it has to be in the running head or the title.
_SAID_BY_ALL = frozenset(("bse", "nse", "national stock exchange of india", "central depository services", "crisil", "icra", "care ratings", "kfin technologies",
                          "computer age management services", "deloitte", "kpmg", "sgs", "dnv", "bureau veritas", "msci", "moody s", "s and p global"))
# After a company's name in a running head, these say the report is a branch's or a subsidiary's, not the group's.
_PART = frozenset("""
india uk usa us egypt brasil brazil mexico argentina chile colombia peru luxembourg poland polska italia italy france espana spain portugal germany deutschland austria
switzerland nederland netherlands belgium czech hungary romania turkey turkiye russia ukraine kazakhstan azerbaijan china taiwan japan korea singapore malaysia indonesia thailand
vietnam philippines pakistan bangladesh australia canada africa nigeria kenya ghana morocco tunisia israel jordan lebanon qatar kuwait bahrain oman uae ksa ireland norway sweden
denmark finland greece cyprus hong assurances assurance insurance reit foundation leasing arabia
""".split())


def plain(text: str) -> str:
    t = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().lower().replace("&", " and ")
    return " " + re.sub(r"[^a-z0-9]+", " ", t).strip() + " "


def core(name: str) -> str:
    """The name without its legal form: "Tata Steel Ltd." → " tata steel ", "AerCap Holdings N.V." → " aercap "."""
    words = plain(re.sub(r"\([^)]*\)?", " ", name)).split()
    while len(words) > 1:
        if words[-1] in _LEGAL:
            words.pop()
        elif len(words) > 2 and len(words[-1]) == 1 and len(words[-2]) == 1 and len(words[0]) > 1:    # "n v", "s p a"
            while len(words) > 1 and len(words[-1]) == 1:
                words.pop()
        else:
            break
    while len(words) > 1 and words[0] == "the":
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
    verdict: str = "unknown"       # own | other | part | unseen | unknown
    own: int = 0                   # pages that name the company
    weak: int = 0                  # pages with only part of its name
    pages: int = 0
    other: str | None = None       # the other company named most, or the running head
    other_pages: int = 0
    others: list[tuple[str, int]] = field(default_factory=list)
    by: str = "count"              # count | list (reviewed.csv) | reviewer

    @property
    def theirs(self) -> bool:
        return self.verdict in ("own", "unknown")

    @property
    def hidden(self) -> bool:
        """The report is known to be somebody else's, or a part's: it is not listed as the company's."""
        return self.verdict in ("other", "part")

    def reason(self) -> str | None:
        """Why figures from this report are not shown; None when they may be."""
        if self.verdict == "other":
            return (f"This report is another organisation's ({self.other})." if self.by != "count" else
                    f"This report names {self.other} on {self.other_pages} of its pages and this company on {self.own or 'none'}: it is somebody else's.")
        if self.verdict == "part":
            return f"This report is about a part of the company ({self.other}), not the whole."
        if self.verdict == "unseen":
            return f"None of the {self.pages} pages kept from this report names the company, so whose report it is has not been confirmed."
        return None

    def record(self) -> dict:
        """What is stored with the report (esg.reports.owner)."""
        out = {"v": VERSION, "verdict": self.verdict, "by": self.by, "own": self.own, "pages": self.pages}
        if self.other:
            out |= {"other": self.other, "other_pages": self.other_pages}
        return out

    @classmethod
    def stored(cls, record: dict | None) -> "Owner | None":
        """The stored verdict, when it still counts: a person's always does, a count only under today's rules."""
        if not record or (record.get("by") == "count" and record.get("v") != VERSION):
            return None
        return cls(record.get("verdict", "unknown"), record.get("own", 0), 0, record.get("pages", 0), record.get("other"), record.get("other_pages", 0), [], record.get("by", "count"))


@lru_cache(maxsize=1)
def _list() -> dict[tuple[int, str], dict]:
    with (DATA / "report_owners.csv").open(encoding="utf-8") as fh:
        rows = csv.DictReader(line for line in fh if line.strip() and not line.startswith("#"))
        return {(int(r["report"]), r["file"].strip().lower()): r for r in rows}


def same_name(a: str | None, b: str | None) -> bool:
    return bool(core(a or "").strip()) and core(a or "") == core(b or "")


def reviewed(report_id: int | None, file_name: str | None, company: str | None = None) -> Owner | None:
    """The verdict of a careful reading, for the reports in data/report_owners.csv. Both the report's number and its
    file name must match, so a better copy loaded later under the same file name is judged afresh. A report that has been
    moved to the company it belongs to is that company's own."""
    row = _list().get((int(report_id or 0), (file_name or "").strip().lower()))
    if not row:
        return None
    whose_ = "own" if same_name(company, row.get("entry")) else row["whose"].strip()
    return Owner("own" if whose_ == "own" else "other", other=None if whose_ == "own" else whose_, by="list")


def to_move() -> list[dict]:
    """The reports on the list that belong to another company of our own directory."""
    return [r for r in _list().values() if (r.get("entry") or "").strip()]


_REPORT_WORDS = re.compile(r"\b(?:report|esg|csr|sustainab|annual|integrated|environmental|responsib|brsr|disclosure|statement|review)", re.I)
_HEAD_NOISE = frozenset("""
report reports annual sustainability sustainable esg csr corporate responsibility social environmental environment governance integrated business and the of for our we in to at on a
an is by with from page contents index appendix introduction overview about this tcfd gri sasb climate related financial disclosures disclosure performance data key figures
strategy people planet statements statement review message chairman ceo impact progress goals approach consolidated non information year fiscal fy summary global group company
limited ltd plc inc corporation co strategic directors director additional shareholders investors management compliance overview statutory value creation back next home menu
""".split())


def running_heads(texts: list[str], share: float = 0.3) -> list[tuple[str, int]]:
    """Lines that stand at the top or bottom of many pages (their numbers left out), the commonest first."""
    seen: Counter[str] = Counter()
    for t in texts:
        lines = [x.strip() for x in t.split("\n") if x.strip()]
        for line in {re.sub(r"[\d|•·/\\–-]+", " ", x) for x in lines[:2] + lines[-2:]}:
            line = re.sub(r"\s+", " ", line).strip()
            if 6 <= len(line) <= 120:
                seen[line] += 1
    least = max(3, share * len(texts))
    return [(line, n) for line, n in seen.most_common(6) if n >= least]


def _part_of(name: str, line: str) -> str | None:
    """"carrefour brasil" when a running head names the company and right after it a country or unit its own name lacks."""
    mine = core(name).strip()
    if not mine:
        return None
    m = re.search(rf"\b{re.escape(mine)}(?: (?:group|limited|ltd|bank|company|sa|ag|the|in|of))* ([a-z]+)\b", plain(line))
    if m and m.group(1) in _PART and m.group(1) not in plain(name).split():
        return m.group(0).strip()
    return None


def whose(name: str, texts: list[str], directory: list[tuple[str, str]], *, aliases: list[str] | None = None, title: str | None = None) -> Owner:
    """`texts` are the pages of the report (all of them when it is read, the stored ones later); `directory` is
    (name, core) of every company."""
    out = Owner(pages=len(texts))
    mine = core(name)
    words = distinct(name)
    aliases = [a for a in aliases or [] if len(re.sub(r"[^A-Za-z0-9]", "", a)) >= 3]
    capitals = [re.compile(rf"(?<![A-Za-z0-9]){re.escape(a)}(?![A-Za-z0-9])") for a in aliases if a == a.upper()]     # "FACT", "BEL": never "in fact"
    also = [core(a) for a in aliases if a != a.upper() and len(core(a).strip()) >= 3]
    short = acronym(name)
    # "Tata Power" and "Tata Motors": in a family of companies the shared word proves nothing, only the full name does.
    family = len(words) == 1 and any(words[0] in c.split() for _, c in directory if c != mine)
    if mine.strip() in _SAID_BY_ALL:
        edges = ["\n".join([x for x in t.split("\n") if x.strip()][:2] + [x for x in t.split("\n") if x.strip()][-2:]) for t in texts]
    else:
        edges = list(texts)
    pages = [plain(t) for t in edges] + ([plain(title)] if title else [])
    raw = edges + ([title] if title else [])

    def names(p: str, r: str) -> bool:
        squashed = p.replace(" ", "")
        return bool((mine.strip() and (mine in p or (len(mine.replace(" ", "")) >= 5 and mine.replace(" ", "") in squashed))) or any(a in p for a in also) or any(a.search(r) for a in capitals)
                    or (short and re.search(rf"\b{short}\b", r)) or (words and len(words) >= 2 and all(f" {w} " in p for w in words))
                    or (len(words) == 1 and not family and len(words[0]) >= 4 and (words[0] in squashed) and len(core(name).split()) <= 2))

    for p, r in zip(pages, raw):
        if names(p, r):
            out.own += 1
        elif any(f" {w} " in p for w in (words or core(name).split())):
            out.weak += 1
    counts: dict[str, int] = {}
    full = pages if edges == list(texts) else [plain(t) for t in texts]
    for other_name, c in directory:
        key = c.strip().replace(" ", "-")
        if len(c.strip()) < 5 or key in _ORDINARY or c == mine or c.strip() in mine or mine.strip() in c or any(c == core(a) for a in aliases) \
                or key.split("-")[0] in GENERIC and len(key.split("-")) == 1:
            continue
        n = sum(1 for p in full if c in p)
        if n:
            counts[other_name] = n
    out.others = sorted(counts.items(), key=lambda kv: -kv[1])[:4]
    if out.others:
        out.other, out.other_pages = out.others[0]
    chars = sum(len(t) for t in texts)
    heads = running_heads(texts) + ([(title, len(texts))] if title and _REPORT_WORDS.search(title) else [])
    if out.own and not (out.other_pages >= 5 and out.other_pages >= 4 * out.own):
        part = next(((p, n) for line, n in heads if (p := _part_of(name, line))), None)
        if part:
            return Owner("part", out.own, out.weak, out.pages, part[0], part[1], out.others)
        out.verdict = "own"
    elif out.other_pages >= 3 and out.other_pages >= 3 * max(1, out.own):
        out.verdict = "other"
    elif chars < 6000 or len(texts) < 4:
        out.verdict = "unknown"
    else:
        out.verdict = "unseen"
        # A running head that names a report and somebody, on every page, and not this company: that somebody's report.
        for line, n in heads:
            rest = [w for w in plain(line).split() if w not in _HEAD_NOISE and len(w) > 1]
            if rest and _REPORT_WORDS.search(line) and not set(rest) & set(words or mine.split()) and len(rest) <= 6:
                out.other, out.other_pages = line.strip()[:80], n
                break
    return out
