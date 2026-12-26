"""Document-level signals: external assurance, frameworks, climate targets and claims."""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from .metrics import HYPHENS
from .pdf import Document

ASSURERS = [
    "KPMG", "Deloitte", "Ernst & Young", "EY", "PwC", "PricewaterhouseCoopers", "Price Waterhouse",
    "Bureau Veritas", "DNV", "SGS", "TÜV", "TUV", "Intertek", "LRQA", "Lloyd's Register", "ERM CVS",
    "Apex Companies", "BSI", "Grant Thornton", "BDO", "Mazars", "Forvis Mazars", "Carbon Trust", "RINA",
    "Det Norske Veritas", "SR Batliboi", "S.R. Batliboi", "Walker Chandiok", "BV India",
]
ASSURER_RE = re.compile(r"\b(" + "|".join(re.escape(a) for a in sorted(ASSURERS, key=len, reverse=True)) + r")\b")
_SUSTAIN_CTX = re.compile(r"ghg|greenhouse|emission|sustainab|brsr|non-financial|esg|isae\s*3410|isae\s*3000|aa1000|environmental", re.I)
# The levels of assurance. Every statement of limited assurance also names the other one, to say that it is not that: "the level of
# assurance obtained in a limited assurance engagement is substantially lower than the assurance that would have been obtained
# had a reasonable assurance engagement been performed". On 26 Dec, 90 of the 166 companies shown with reasonable assurance had
# limited (Ferrari, Fertiglobe, Covivio), or their page spoke of internal controls.
_LEVEL = re.compile(r"\b(reasonable|limited|moderate)\s+(?:level\s+of\s+)?assurance\b", re.I)
_COMPARED = re.compile(r"\b(?:than|less|lower|lesser|narrower|smaller|relative\s+to|had|rather|whereas|compared|higher|greater|opposed|contrast|would|might|could|unlike|not|neither|nor|without|required|if(?!\s+yes))\b", re.I)
# "a conclusion based on reasonable assurance" is what a review does not give; "limited or reasonable assurance" is at least limited.
_NOT_GIVEN = re.compile(r"\bconclusion\s+based\s+on\s+(?:a\s+)?$|\brequirements?\s+(?:for|of)\s+(?:a\s+)?$|\bno\s+$", re.I)
_AN_ENGAGEMENT = re.compile(r"\b(?:an?|every|any)\s+$", re.I)             # "a reasonable assurance engagement", of which nobody says that it was done
_DONE = re.compile(r"\b(?:our|we|undert\w+|perform\w*|conduct\w*|carr\w+\s+out|complet\w+|engag\w+)\b", re.I)
_AT_LEAST_LIMITED = re.compile(r"\b(?:limited|moderate)\s*(?:and|or|/|,|\s)+$", re.I)
_OTHER_ASSURANCE = re.compile(r"\binternal\s+(?:financial\s+)?controls?\b|\bquality\s+(?:control|management)\b|\bfinancial\s+(?:statements?|reporting)\b|\bsecretarial\b|\bsafeguard\w*|\bfrauds?\b|\bassets\b|\bESEF\b|\baudit\b|\b(?:annual|consolidated)\s+accounts\b|\brisk\s+(?:exposures?|management)\b|\bobjectives\b", re.I)
_DATA = re.compile(r"\bghg\b|greenhouse|emission|\bscopes?\s*[123]|\bbrsr\b|\besg\b|non-financial|sustainability\s+(?:information|report|statement|data|disclosure|indicator|metric)|\bindicators?\b|\bmetrics\b|subject\s+matter", re.I)
_NONE = re.compile(
    r"no\s+(?:independent\s+)?(?:external\s+)?(?:assessment|assurance)[^.]{0,60}?has\s+been\s+(?:carried\s+out|undertaken|obtained)|"
    r"external\s+agency\W{0,5}(?:-|:|–)?\s*no\b|"
    r"(?:emissions?|ghg|data)[^.]{0,80}?(?:have|has)\s+not\s+been\s+(?:externally\s+|independently\s+)?(?:assured|verified)",
    re.I,
)
_ENV_CTX = re.compile(r"ghg|greenhouse|emission|energy|water|waste|intensity|environment|scope\s*[123]", re.I)
_YES_ASSURED = re.compile(r"\byes\b[^.]{0,80}?(?:assurance|verification|verified|assured)", re.I)


@dataclass
class Assurance:
    level: str = "unknown"          # none | limited | reasonable | unknown
    provider: str | None = None
    page: int | None = None
    quote: str | None = None


def _snippet(text: str, start: int, end: int, pad: int = 140) -> str:
    """Text around a match, widened/narrowed to whole words."""
    a, b = max(0, start - pad), min(len(text), end + pad)
    while a > 0 and not text[a - 1].isspace() and start - a < pad + 25:
        a -= 1
    while b < len(text) and not text[b].isspace() and b - end < pad + 25:
        b += 1
    out = re.sub(r"\s+", " ", text[a:b]).strip()
    return ("…" if a > 0 else "") + out + ("…" if b < len(text) else "")


def assurance_said(text: str) -> tuple[str, int, int] | None:
    """(level, start, end): the highest level of assurance that a page says was given on the company's data, and where."""
    best = None
    for m in _LEVEL.finditer(text):
        level = "reasonable" if m.group(1).lower() == "reasonable" and not _AT_LEAST_LIMITED.search(text[max(0, m.start() - 30): m.start()]) else "limited"
        if best and (best[0] == level or best[0] == "reasonable"):
            continue
        near = text[max(0, m.start() - 600): m.end() + 600]
        if not _SUSTAIN_CTX.search(near) or re.search(r"\bbonds?\b", near, re.I) and not re.search(r"\bghg\b|greenhouse|\bemissions\b|\bscopes?\s*[123]", near, re.I):
            continue                                            # about the accounts, or about what a sustainability bond was spent on
        a, b = _sentence(text, m.start(), m.end())
        before, after = text[max(a, m.start() - 130): m.start()], text[m.end(): m.end() + 160]
        if _COMPARED.search(before) or level == "reasonable" and _NOT_GIVEN.search(before) or re.match(r"\s*(?:engagement\s+)?(?:had|would)\b|\s+is\s+a\s+high\s+level", after, re.I) \
                or level == "reasonable" and re.match(r"\s+engagement\b", after, re.I) and _AN_ENGAGEMENT.search(before) and not _DONE.search(before[-70:]):
            continue                                            # "less in extent than for a reasonable assurance engagement", "is not required to undertake"
        if re.search(r"\bwhether\b", before, re.I) and re.match(r"[^?]{0,120}\?\s*(?:\(\s*Y(?:es)?\s*/\s*No?\s*\)\s*)?No\b", after, re.I):
            continue                                            # "Whether the company has undertaken reasonable assurance of the BRSR Core? No"
        if _OTHER_ASSURANCE.search(text[a:b]) and not _DATA.search(text[a:b]) or re.search(r"\bESEF\b|\bannual\s+report\s+is\s+prepared\b", text[max(0, m.start() - 200): m.end() + 300]):
            continue                                            # "internal controls that provide reasonable assurance regarding financial reporting"; the file format of the accounts
        best = (level, m.start(), m.end())
    return best


def detect_assurance(doc: Document) -> Assurance:
    best = Assurance()
    rank = {"unknown": 0, "none": 1, "limited": 2, "reasonable": 3}
    for p in doc.pages:
        t = p.text
        if not _SUSTAIN_CTX.search(t):
            continue
        said = assurance_said(t)
        if said and rank[said[0]] > rank[best.level]:
            level, a, b = said
            prov = ASSURER_RE.search(t[max(0, a - 600): b + 600])
            best = Assurance(level, prov.group(1) if prov else None, p.number, _snippet(t, a, b))
        if best.level == "unknown":
            m = _NONE.search(t)
            if m and _ENV_CTX.search(t[max(0, m.start() - 600): m.end() + 200]):
                best = Assurance("none", None, p.number, _snippet(t, m.start(), m.end()))
        if best.level == "unknown" and not best.provider:
            # "Yes, Independent Assurance Statement issued by DNV …": assured, level not stated.
            for m in _YES_ASSURED.finditer(t):
                window = t[m.start(): m.end() + 250]
                prov = ASSURER_RE.search(window)
                if prov and _SUSTAIN_CTX.search(t[max(0, m.start() - 400): m.end() + 200]):
                    best = Assurance("unknown", prov.group(1), p.number, _snippet(t, m.start(), m.end()))
                    break
    if best.level in ("limited", "reasonable") and not best.provider:
        for p in doc.pages:
            if re.search(r"assurance\s+statement|independent\s+(?:limited\s+|reasonable\s+)?assurance", p.text, re.I):
                prov = ASSURER_RE.search(p.text)
                if prov:
                    best.provider = prov.group(1)
                    break
    return best


FRAMEWORKS = {
    "BRSR": r"business\s+responsibility\s+(?:and|&)\s+sustainability\s+report|\bBRSR\b",
    "GRI": r"\bGRI\s*(?:standards|\d{3}(?:-\d+)?)\b",
    "SASB": r"\bSASB\b",
    "TCFD": r"\bTCFD\b|task\s+force\s+on\s+climate[- ]related",
    "ESRS": r"\bESRS\b|\bCSRD\b",
    "ISSB": r"\bISSB\b|IFRS\s+S[12]\b",
    "CDP": r"\bCDP\b",
    "SBTi": r"science[- ]based\s+targets?\s+initiative|\bSBTi\b",
}


def detect_frameworks(doc: Document) -> list[str]:
    text = "\n".join(p.text for p in doc.pages)
    return [name for name, pat in FRAMEWORKS.items() if re.search(pat, text, re.I)]


@dataclass
class Claims:
    """Climate claims the company makes about itself, each with the words that carry it.

    A flag raised from these says something about a company, so a claim counts only when the sentence is the
    company speaking of itself ("we", "our", "the Group", its name) and is not about a country's, a region's
    or a scenario's goal ("India's 2070 net-zero goal", "a carbon-neutral economy", "the IEA net-zero scenario").
    """
    net_zero_year: int | None = None        # the company's earliest own net-zero year
    net_zero_page: int | None = None
    net_zero_quote: str | None = None
    has_interim_target: bool = False        # any nearer milestone anywhere in the document
    interim_quote: str | None = None
    carbon_neutral_claim: bool = False      # neutrality claimed as reached or under way, not a future goal
    neutral_page: int | None = None
    neutral_quote: str | None = None
    offsets_mentioned: bool = False         # offsets, credits or certificates within a few lines of that claim
    offsets_page: int | None = None
    pages_scanned: int = 0
    pages_with_text: int = 0
    notes: list[str] = field(default_factory=list)


_NET_ZERO = re.compile(r"\bnet[\s-]?zero\b", re.I)
_NEUTRAL = re.compile(r"\b(?:carbon|climate)[\s-]?neutral(?:ity)?\b", re.I)
_TARGET_YEAR = re.compile(r"\b(?:by|in|before|until|till|year|FY)\s*(?:the\s+)?(?:end\s+of\s+)?(?:year\s+|FY\s?)?(20[2-9]\d|2100)\b", re.I)
_YEAR_LABEL = re.compile(r"\b(20[2-9]\d|2100)\s+net[\s-]?zero\b", re.I)
# The sentence is the company speaking of itself.
_OWN = re.compile(
    r"\b(?:we|our|ours|us)\b|\bthe\s+(?:company|group|bank|firm|organi[sz]ation|corporation|business)\b|"
    r"\b(?:company|group|bank|corporation)(?:'s|’s)", re.I)
# The goal belongs to someone else: a country, a region, the economy, a treaty or a published scenario.
_NOT_OWN = re.compile(
    r"\b(?:india|china|japan|korea|indonesia|brazil|taiwan|thailand|vietnam|malaysia|singapore|australia|canada|germany|france|"
    r"europe|eu|uk|us|country|nation|government|state|city|sector|industry)(?:'s|’s)|"
    r"\bnational(?:ly)?\b|\bgovernment\s+of\b|\bstate\s+council\b|\bparis\s+agreement\b|\bcop\s?\d\d\b|\bdual[\s-]carbon\b|"
    r"\bcarbon\s+peak\w*|\bpeak\s+(?:co2|carbon)\b|"
    r"\b(?:carbon|climate)[\s-]?neutral\s+(?:economy|society|continent|world|future|europe|country|nation)\b|"
    r"\bnet[\s-]?zero\s+(?:economy|world|future|transition\b|emissions?\s+(?:economy|scenario)|scenario|by\s+2050\s+scenario)|"
    r"\b(?:IEA|NGFS|IPCC|NZE)\b|\b(?:economy|society|continent)\b|"
    r"\bglobal(?:ly)?\b|\bworld(?:wide)?\b|\bplanet\b|"
    # helping someone else reach their goal: "support Canada in achieving its net-zero target"
    r"\b(?:support|help|enabl|assist|contribut|align)\w*\s+(?:[\w’'-]+\s+){0,6}?(?:in|to|towards?|with)\s+(?:achiev|meet|reach|deliver|realis|realiz)|"
    r"\b(?:canada|america|united\s+states|u\.s\.|mexico|saudi|uae|emirates|qatar|egypt|south\s+africa|nigeria|kenya|turkey|russia|italy|"
    r"spain|netherlands|sweden|norway|denmark|finland|switzerland|ireland|new\s+zealand|philippines|chile|colombia|argentina|peru|"
    r"bangladesh|pakistan|sri\s+lanka|hong\s+kong|scotland|wales|england|california|ontario|alberta|quebec)\b", re.I)
# A pledge, not a mention: words that commit the company to the year.
_COMMIT = re.compile(
    r"\b(?:commit\w*|pledg\w*|target\w*|aim\w*|aspir\w*|ambition\w*|goal\w*|plans?|planning|strive|striving|roadmap|intend\w*|"
    r"become|becoming|achieve|achieving|reach|reaching|attain|attaining)\b", re.I)
# Neutrality the company says it has: reached, kept or certified, not aimed at, and of the company as a whole. Read on 26 Dec,
# half of the public ones were about a product (ARM & HAMMER Baking Soda), a building (PetroChina's head office), a plant, one
# country, a subsidiary, a printed brochure, "40%" of the way, or a goal. So the sentence has to say who: "we", "the Group",
# the company's name, or its operations.
_WHOLE = r"(?:(?:own|global|entire|whole|overall|corporate|business|direct|internal|operational|worldwide)\s+){0,3}(?:operations?|emissions|organi[sz]ation|company|group|bank|business|footprint)"
_FIRM = r"the\s+(?:company|group|bank|firm|organi[sz]ation|corporation|business)"
_STATE = r"(?:carbon|climate)[\s-]?neutral(?:ity)?\b"
_HAS = (r"(?:(?:have|has|had|['’]ve|also|now|again|already|successfully|been|proudly|officially|first)\s+){0,4}"
        r"(?:been|become|became|remain(?:s|ed)?|stayed|achieved|attained|maintain(?:s|ed)|reached|retained|are|is|was|were|certified(?:\s+as)?)\s+")
_FILL = r"(?:(?:a|an|our|its|the|full|fully|net|now|again|officially|company[\s-]?wide|group[\s-]?wide|certified|100\s?%|completely)\s+){0,3}"
_KEPT = re.compile(rf"\bmaintain(?:s|ed|ing)?\s+(?:(?:our|its|the)\s+)?{_STATE}\s+(?:status|certifi\w+)", re.I)
_REACHED = re.compile(rf"\b(?:achieved|attained|reached|maintain(?:s|ed|ing)?)\s+{_FILL}{_STATE}(?:\s+status)?\s+(?:in|for|across|of)\s+"
                      rf"(?:(?:our|its|{_FIRM}['’]s?)\s+{_WHOLE}|(?:our\s+)?scopes?\s*1)", re.I)
_PART = re.compile(
    r"\b(?:products?|brands?|labels?|buildings?|headquarters|head\s+office|plants?|factor(?:y|ies)|facilit(?:y|ies)|sites?|branch(?:es)?|"
    r"data\s+cent(?:er|re)s?|warehouses?|hotels?|stores?|shops?|airports?|publications?|reports?|events?|conferences?|meetings?|flights?|cargo(?:es)?|"
    r"shipments?|deliver(?:y|ies)|funds?|bonds?|cards?|subsidiar\w+|mill(?:s|ing)?|cloud|websites?|fleets?|vehicles?|packaging|travel|sales)\b", re.I)
_A_PLACE = re.compile(r"\bin\s+(?:the\s+)?(?!Scopes?\b|FY|Q\d|[A-Z][a-z]+\s+(?:19|20)\d\d)[A-Z][A-Za-z]+")
_CLAUSE_END = re.compile(r"\b(?:by|through|via|thanks|with|since|which|that|and|as|under|because|while|where|when|has|have|is|are)\b|[;:,()]|\.(?=\s+[A-Z][a-z]|\s*$)")      # not the point in "U.S. flour milling"
_MODAL_BEFORE = re.compile(r"\b(?:will|would|shall|could|may|might|to|once|when|if)\s+(?:(?:we|also|then|be|have)\s+)*$", re.I)


def _about(text: str, a: int, b: int, name_re: re.Pattern | None) -> set[str]:
    """What the sentence text[a:b] says is carbon or climate neutral: "whole" (the company's operations or its Scope 1 and
    2), "plain" (the company, without saying what of it) or "part" (one product, building, business or country of it)."""
    who = "|".join([r"we", _FIRM, rf"our\s+{_WHOLE}", rf"{_FIRM}['’]s?\s+{_WHOLE}", *([name_re.pattern + rf"(?:\s+(?:group|bank|holdings?|inc|ltd|limited|plc|corp(?:oration)?|company|financial|management|mellon)\.?)*(?:['’]s?(?:\s+{_WHOLE})?|\s+operations)?"] if name_re else [])])
    says = re.compile(rf"(?<![\w’'-])(?:{who})\s*{_HAS}{_FILL}{_STATE}", re.I)
    sentence, out = text[a:b], set()
    for how in (says, _REACHED, _KEPT):
        for m in how.finditer(sentence):
            if how is not _KEPT and _MODAL_BEFORE.search(sentence[max(0, m.start() - 24):m.start()]):
                continue                                        # "will be carbon neutral", "once we have achieved"
            rest = text[a + m.end():a + m.end() + 110]
            if re.search(r"\bby\s+(?:FY\s?|the\s+end\s+of\s+)?20(?:2[7-9]|[3-9]\d)\b", rest[:60], re.I) or re.match(r"\W*(?:(?:of|at|to|status)\s+)?\d{1,3}\s?%", rest):
                continue                                        # "is carbon neutral by 2040" is a target, "carbon neutrality of 40%" a part of the way
            end = _CLAUSE_END.search(rest)
            what = rest[: end.start() if end else 90]
            if how is _REACHED or re.search(rf"\b(?:our|its)\s+{_WHOLE}|\bscopes?\s*1\b|\bacross\s+(?:all\s+(?:of\s+)?)?(?:our|its)\b", what, re.I):
                out.add("whole")
            else:                                               # "at the Amadeus Data Center", "for our U.S. flour milling operations", "a carbon neutral facility"
                out.add("part" if _PART.search(what) or _A_PLACE.search(what) else "plain")
    return out


_INTERIM = re.compile(
    r"(?:reduc\w*|cut|lower\w*|decreas\w*|halv\w*)\s[^.]{0,100}?\b(?:by|until|till|before)\s+(?:FY\s?)?(20[2-3]\d)\b|"
    r"\b(?:by|until|till|before)\s+(?:FY\s?)?(20[2-3]\d)\b[^.]{0,100}?(?:reduc\w*|cut|lower\w*|decreas\w*|halv\w*)|"
    r"\d{1,3}\s?%[^.]{0,80}?\b(?:by|until|till|before)\s+(?:FY\s?)?20[2-3]\d\b|"
    r"\b(?:interim|near[\s-]term|short[\s-]term|medium[\s-]term|mid[\s-]term|intermediate)\s+(?:[\w-]+\s+){0,3}?(?:target|goal|milestone|ambition)s?\b|"
    r"\b20[2-3]\d\s+(?:\w+\s+){0,2}?(?:target|goal|milestone|ambition|commitment)s?\b|"
    r"\b(?:carbon|climate)[\s-]?neutral(?:ity)?\b[^.]{0,60}?\bby\s+(?:FY\s?)?20[2-3]\d\b|"
    r"science[\s-]based\s+targets?|\bSBTi\b|\b1\.5\s?°?\s?C[\s-]aligned\b",
    re.I,
)
_OFFSETS = re.compile(
    r"\boffset(?:s|ting)?\b|carbon\s+credits?|\bcredits?\s+(?:were|was|are|is)?\s*(?:retired|purchased|bought)|retir(?:e|ed|ing)\s+[^.]{0,30}?credits?|"
    r"\bRECs?\b|renewable\s+energy\s+certificates?|\bI-?RECs?\b|green\s+credits?|guarantees?\s+of\s+origin|"
    r"compensat(?:e|ed|es|ing|ion)\b", re.I)
# Neutrality as something reached or kept, as against something aimed at.
_ACHIEVED = re.compile(
    r"\b(?:is|are|was|were|been|became|remain(?:s|ed)?|achiev(?:ed|ing)|attain(?:ed|ing)|maintain(?:s|ed|ing)?|certified|accredited)\b[^.]{0,40}?"
    r"\b(?:carbon|climate)[\s-]?neutral|\b(?:carbon|climate)[\s-]?neutral(?:ity)?\b[^.]{0,30}?\b(?:since|certifi\w+|status|accredit\w+|achieved|maintained)\b", re.I)
_FUTURE = re.compile(
    r"\bby\s+(?:FY\s?|the\s+year\s+|the\s+end\s+of\s+)?20(?:2[7-9]|[3-9]\d)\b|\b20(?:2[7-9]|[3-9]\d)[\s:–-]{1,3}(?:carbon|climate)[\s-]?neutral|"
    r"\b(?:will|aims?|aiming|aspir\w+|plans?\s+to|planning\s+to|intends?\s+to|seeks?\s+to|striv\w+|to\s+becom\w+|to\s+be|to\s+achieve|to\s+reach|"
    r"goal\s+of|target\s+of|ambition|roadmap|journey\s+to|towards?)\b", re.I)
_SENTENCE_END = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9\"“(])|\n\s*\n|[•▪■●]")


def _sentence(text: str, start: int, end: int, cap: int = 320) -> tuple[int, int]:
    """The sentence around text[start:end], at most `cap` characters either side."""
    a = max(0, start - cap)
    for m in _SENTENCE_END.finditer(text, a, start):
        a = m.end()
    m = _SENTENCE_END.search(text, end, min(len(text), end + cap))
    return a, (m.start() if m else min(len(text), end + cap))


def _is_own(sentence: str, name_re: re.Pattern | None) -> bool:
    return bool(not _NOT_OWN.search(sentence) and (_OWN.search(sentence) or (name_re and name_re.search(sentence))))


def _name_pattern(company_name: str | None) -> re.Pattern | None:
    """The company's distinctive first word ("Capgemini", "Mahindra"), so "Mahindra is carbon neutral" counts as its own."""
    generic = {"the", "bank", "group", "india", "indian", "china", "limited", "ltd", "corporation", "company", "international", "national", "global", "first", "new", "united"}
    for word in re.findall(r"[A-Za-z][A-Za-z&]{3,}", company_name or ""):
        if word.lower() not in generic:
            others = "|".join(re.escape(w) for w in re.findall(r"[A-Za-z&]{2,}", company_name) if w != word)
            return re.compile(r"\b" + re.escape(word) + r"\b" + (rf"(?:\s+(?:{others})\b)*" if others else ""), re.I)
    return None


def _net_zero_years(sentence: str) -> list[int]:
    """Target years tied to a net-zero mention: "net zero ... by 2050" or "our 2050 net-zero target"."""
    years = [int(m.group(1)) for m in _YEAR_LABEL.finditer(sentence)]
    for nz in _NET_ZERO.finditer(sentence):
        after = _TARGET_YEAR.search(sentence, nz.end(), min(len(sentence), nz.end() + 120))
        if after:
            years.append(int(after.group(1)))
            continue
        before = [m for m in _TARGET_YEAR.finditer(sentence, max(0, nz.start() - 60), nz.start())]
        if before and "%" not in sentence[before[-1].end():nz.start()]:
            years.append(int(before[-1].group(1)))
    return years


def detect_claims(doc: Document, company_name: str | None = None) -> Claims:
    c = Claims()
    name_re = _name_pattern(company_name)
    own_years: list[tuple[int, int, str]] = []
    for p in doc.pages:
        t = p.text.translate(HYPHENS)
        c.pages_scanned += 1
        if len(t.strip()) >= 200:
            c.pages_with_text += 1
        if not c.has_interim_target and (m := _INTERIM.search(t)):
            c.has_interim_target = True
            c.interim_quote = _snippet(t, m.start(), m.end(), 60)
        for m in _NET_ZERO.finditer(t):
            a, b = _sentence(t, m.start(), m.end())
            sentence = t[a:b]
            if _is_own(sentence, name_re) and _COMMIT.search(sentence):
                own_years += [(y, p.number, _snippet(t, a, b, 0)) for y in _net_zero_years(sentence)]
        if not c.carbon_neutral_claim:
            said = [(a, b, _about(t, a, b, name_re)) for a, b in dict.fromkeys(_sentence(t, m.start(), m.end()) for m in _NEUTRAL.finditer(t)) if _is_own(t[a:b], name_re)]
            # "In 2021, we achieved net carbon neutral status for our U.S. flour milling operations ... We achieved net carbon
            # neutral status through ...": what the page has called a part once, it means the second time as well.
            enough = {"whole"} if any("part" in what for *_, what in said) else {"whole", "plain"}
            for a, b, what in said:
                if not what & enough:
                    continue
                pa, _ = _sentence(t, max(0, a - 2), max(0, a - 1)) if a > 2 else (a, a)
                _, nb = _sentence(t, min(len(t), b + 1), min(len(t), b + 2)) if b + 2 < len(t) else (b, b)
                off = _OFFSETS.search(t, pa, nb)               # the sentence itself, the one before or the one after
                if not off:
                    continue
                c.carbon_neutral_claim, c.offsets_mentioned = True, True
                c.neutral_page = c.offsets_page = p.number
                oa, ob = _sentence(t, off.start(), off.end())   # through the end of the sentence naming the offsets
                c.neutral_quote = _snippet(t, min(a, oa), max(b, ob), 0)
                break
    if own_years:
        c.net_zero_year, c.net_zero_page, c.net_zero_quote = min(own_years)[0], *min(own_years)[1:]
    return c
