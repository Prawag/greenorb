"""Is this percentage the company's renewable share, and a share of what?

Of all metrics this one was read worst. On 25 December 2026 the 412 renewable shares shown to the public included the
share of suppliers that had committed to renewable energy, of renewable packaging, of installed capacity, of plants that
run on renewables, of the fleet's fuel, of a bank's power-generation clients, and goals ("100% by 2030") kept as results.
Two different measures also stood under one name: the share of all energy, and the share of electricity. A company that
buys only green electricity and burns gas has 100% of one and perhaps 30% of the other.

So the words beside the number are read in full. In a table row every word must belong to the measure; in a sentence the
number must be tied to "renewable" and to energy or electricity used by the company, and to no goal.
"""
from __future__ import annotations

import re

from .labels import words_of

ENERGY, ELECTRICITY = "energy_renewable_pct", "electricity_renewable_pct"
KEYS = (ENERGY, ELECTRICITY)

_RENEWABLE = re.compile(r"\brenew\w*(?:\s*wable)?|\brenewbale\b|\bRE\b|\bgreen\s+(?:electricity|power|energy)\b|再生|可再生", re.I)
_ELECTRIC = re.compile(r"\bre\s?100\b|\belectric\w*|\bpower\b|\bppas?\b|[電电]", re.I)
_ENERGY = re.compile(r"\benerg\w+|\bresources?\s+in\s+total\s+energy|能源", re.I)

# What the number counts instead of the company's use of energy.
_OTHER = [(re.compile(p, re.I), why) for p, why in (
    (r"\bmaterials?\b|\bpackag\w+|\bplastics?\b|\bfib(?:er|re)s?\b|\binflows?\b|\brecycled\b|\bcontent\b|\bfeedstock", "materials, not energy"),
    (r"\b(?:cent(?:er|re)s|stores|sites|offices|facilities|buildings|plants|locations|factories|markets|countries)\b.{0,40}\b(?:with|by|on|using)\s+100\s?%", "it counts the places that run on 100% renewable power"),
    (r"\bcapacit(?:y|ies)\b|\binstalled\b|\bgeneration\s+(?:mix|fleet|capacity|revenue|portfolio)|\bpower\s+generation\b|\bgeneration\s+of\b|\bgenerating\b|\bplant\s+load", "plants the company builds or runs, not the energy it uses"),
    (r"\bsold\b|\bsales?\b|\bdeliver\w*|\bcustomers?\b|\bclients?\b|\bconsumers?\b|\bdistributed\b|\btransmitted\b", "energy sold, not used"),
    (r"\bsuppliers?\b|\bvendors?\b|\bfranchise\w*|\btenants?\b|\bvalue\s+chain\b", "other companies"),
    (r"\brevenues?\b|\bturnover\b|\binvest\w*|\bfinanc\w+|\blending\b|\bloans?\b|\bportfolio\b|\bcounterpart\w*|\bexposure\b|\bcapex\b|\bfunds?\b|\bbonds?\b", "money, not energy"),
    (r"\bnumber\s+of\b|\blocations?\s+with\b|\bsites?\s+(?:using|with|running|powered|operating|that)\b|\b(?:data\s+cent(?:er|re)s|plants|factories|facilities|stores|offices|buildings|branches)\s+(?:matched|using|running|powered|that|with)\b", "places counted, not energy"),
    (r"\bfuels?\b|\bfleet\b|\bvehicles?\b|\bdistrict\s+heat\w*|\bheating\b|\bcombustibles\b|\bdiesel\b|\bbiofuels?\b", "one use of energy"),
    (r"\bcountry'?s\b|\bnational\s+grid\b|\bindia'?s\b|\bgrid\s+mix\b|\bcoal\s+continues\b|\bin\s+(?:the\s+)?(?:country|nation)\b|\bworld'?s\b|\bglobal\s+(?:electricity|power)\s+(?:mix|grid|generation)", "a country's energy"),
    (r"\bexclud\w+|\bexcept\b|\bother\s+than\b", "a part of the company"),
    (r"\bnon[\s-]*renewable\b(?!.*\bfrom\s+renewable)", "the share that is not renewable"),
    (r"\bfossil\b|\bnuclear\b|\bcarbon[\s-]free\b", "another kind of energy"),
    (r"\bintensity\b|\breduc\w+|\bemissions?\b|\bco2\b|\bghg\b", "another measure"),
)]
_AIM = re.compile(
    r"\b(?:targets?|goals?|aims?|aiming|aspir\w+|commit\w*|ambitions?|pledg\w+|intend\w*|plan(?:s|ned|ning)?|objectives?|roadmap|re100|"
    r"will|should|by\s*$|to\s+(?:reach|achieve|increase|source|use|meet|power|obtain|cover|raise|expand|switch|transition)|transition\w*|by\s+(?:the\s+end\s+of\s+)?(?:fy\s?)?'?(?:20)?[2-5]\d|on\s+(?:a|the|our)\s+path)\b", re.I)
_ORDER = re.compile(r"^\W*(?:achieve|use|source|power|reach|procure|obtain|meet|run|increase)\s", re.I)        # "Power our operations with 25% of renewable electricity"
_DONE = re.compile(r"%\s*achieved|\bachieved\b|\bprogress\b|\bresults?\b|\bactual\b|\bstatus\b|\bperformance\b|\bmaintain\w*|\bsourc(?:ed|ing)\b|\bas\s+of\b", re.I)
_CHANGE = re.compile(r"\b(?:increas\w+|grew|rose|up|decreas\w+|fell|improv\w+)\b[^.;]{0,25}\bby\s*$", re.I)

_ROW_WORDS = frozenset("""
total totals overall group company company's companies global globally worldwide consolidated entity whole all entire annual annually
our own operations operational operation operated operating direct in of the from for by as a an and at to on with per that which is are was were used use uses using usage
consumed consumption consume consumes consuming supply supplied sourced sourcing source sources purchased procured purchase procurement bought acquired imported generated generation self self-generated
self-generation self-produced produced onsite on-site offsite off-site incl including include includes included inclusive rec recs irec irecs i-recs certificates certificate guarantees guarantee origin ppa ppas
contracts contract percent percentage percentages pct proportion portion share shares rate ratio quota part covered covering matched match certified
renewable renewables renewwable renewbale re green energy energies electricity electric electrical power heat steam cooling mix kpi kpis indicator indicators unit units terms term fy cy year years
index code codes contracted-for achieved progress result results actual actuals performance maintain maintained achieve achieving met status current level resources resource primary final thereof amount quantity basis
mwh kwh gwh gj tj pj value values data figure figures note i ii iii reporting reported period disclosure gri sasb esrs metric metrics category topic number no our
related across within over estimated approximately sites facilities manufacturing office offices business activities organization organisation
""".split())


def _ends(text: str, where: int, forward: bool) -> int:
    """The end of the sentence around a place in a text."""
    if forward:
        m = re.search(r"[.!?](?=\s+[A-Z(•●])|\n\s*\n|[•●]", text[where:])
        return where + m.start() if m else len(text)
    marks = [m.end() for m in re.finditer(r"[.!?](?=\s+[A-Z(•●])|\n\s*\n|[•●]", text[:where])]
    return marks[-1] if marks else 0


def basis_of(words: str) -> str | None:
    """Which of the two measures the words name; None when they name neither. "Renewable electricity as a share of total
    energy" is the share of energy."""
    if _NAMED_ELECTRICITY.search(words):
        return ELECTRICITY
    if re.search(r"\b(?:total|overall|all)\s+(?:primary\s+|final\s+)?energy\b|\bof\s+(?:our\s+|the\s+|its\s+)?(?:total\s+)?energy\b|\benergy\s+(?:consumed|consumption|use|mix)\b", words, re.I) \
            and not re.search(r"\bof\s+(?:our\s+|the\s+|its\s+)?(?:total\s+|purchased\s+)*(?:electricity|power)\b", words, re.I):
        return ENERGY
    if _ELECTRIC.search(words):
        return ELECTRICITY
    if _ENERGY.search(words) or re.search(r"\brenewables?\s+(?:share|percentage|%)|\b(?:share|percentage|proportion|portion|%)\s*(?:of\s+)?renewables?\b", words, re.I):
        return ENERGY
    return None


# Of places that only some of the company's work is done in: "65.8% of the electricity at decorative paint manufacturing units".
_ANY_PLACE = r"units?|sites?|facilit(?:y|ies)|locations?|buildings?|premises|operations"
_SOME_PLACE = r"plants?|factor(?:y|ies)|mills?|stores?|shops?|hotels?|warehouses?|campus(?:es)?|data\s+cent(?:er|re)s?|laborator(?:y|ies)|branches|mines?|refiner(?:y|ies)"
_ALL_WORDS = frozenset("all our its the own owned operated controlled managed global globally worldwide company company's group group's entire total own-operated direct business various operational".split())
_AT_PLACES = re.compile(rf"\b(?:at|in|for|across|within)\s+((?:[\w&'’-]+\s+){{0,5}}?)(?:({_SOME_PLACE})|(?:{_ANY_PLACE}))\b", re.I)


def some_places(text: str) -> str | None:
    """The places a sentence limits itself to, when they are not the whole company."""
    for m in _AT_PLACES.finditer(text):
        if re.search(r"-\s", m.group(1)):
            continue                      # "for both continu- | Own operations": two columns of a page
        left = [w for w in re.findall(r"[a-z][\w&'’-]*", m.group(1).lower()) if w not in _ALL_WORDS]
        if not re.search(r"\b(?:and|or|of|from|with|by|is|was|were|are|total|consumption|consumed|used)\b", " ".join(left)) and (left or m.group(2)):
            return m.group(0).strip()
    return None


# "% Renewable electricity | percent of total energy" (Apple); "Percentage of total energy | Electricity | Percent" (Boston Scientific).
_NAMED_ELECTRICITY = re.compile(r"^\W*(?i:(?:%|percent(?:age)?)\s+(?:of\s+)?renewable\s+electricity)|\b[Tt]otal\s+energy\s+Electricity\b")
_POWER_MIX = re.compile(r"\bshare\s+of\s+(?:coal|gas|natural\s+gas|nuclear|oil|hydro)\b|\bgco2e?\s*/\s*kwh", re.I)
_FORMULA = re.compile(r"^[\[(]?[a-z][/+(][a-z/+()]*[\])]?$", re.I)


def row_verdict(label: str, raw: str, values: str = "", around: str = "") -> tuple[str | None, str | None]:
    """(measure, None) for a table row's label that is the company's renewable share, (None, why not) otherwise.
    `values` is what the row prints and `around` the rows next to it."""
    if not _RENEWABLE.search(label):
        return None, "the row does not say renewable"
    for pat, why in _OTHER:
        if pat.search(label):
            return None, why
    label = re.sub(r"%\s?age\b", "percentage", label, flags=re.I)
    if _POWER_MIX.search(around) and not re.search(r"\bconsum\w+|\buse[ds]?\b|\bpurchas\w+|\bprocure\w*|\bown\s+operations", label, re.I):
        return None, "a mix of power plants, not the energy the company uses"
    basis = basis_of(label)
    if basis is None:
        return None, "the row does not say energy or electricity"
    goal = re.sub(r"\([^()]*\)", " ", label)
    hundred = re.search(r"(?<!\d)100\s?%", label)
    several = len(re.findall(r"\d+(?:[.,]\d+)?\s?%?", re.sub(r"(?<![\d.,])20\d\d(?![\d.,]*\d|\s?%)", " ", values))) >= 2          # "... by | 2027 41"
    if (_AIM.search(goal) or _ORDER.search(goal)) and not _DONE.search(label) and not (hundred and several):
        return None, "a goal, not what was reached"
    if hundred and not _DONE.search(label) and (not several or re.fullmatch(r"\D*(?:100|0)(?:[.,]0+)?\D*", raw)):
        return None, "the row is named after its goal of 100%, and what was reached cannot be told from it"
    plain = " ".join(w for w in re.sub(r"\d+(?:[.,]\d+)?\s?%", " ", label).split() if not _FORMULA.match(w))
    left = [w for w in words_of(plain) if w not in _ROW_WORDS and not re.search(r"\d", w) and len(w) > 1
            and not all(p in _ROW_WORDS or len(p) <= 1 for p in w.split("-"))]
    if left:
        return None, "words not accounted for: " + ", ".join(left[:5])
    return basis, None


_NO_NAME = ("the row does not say renewable", "the row does not say energy or electricity")


def is_final(why: str | None) -> bool:
    """A label that names the measure and was turned down is not saved by the sentence around the number."""
    return why is not None and why not in _NO_NAME and not why.startswith("words not accounted for")


_PLANS = re.compile(r"\b(?:initiatives?|actions|measures|levers?|targets?|goals?|commitments?|ambitions?|roadmap|pathways?|plans?|objectives?)\b[^.;\n]{0,50}?\b(?:fy\s?)?20[2-5]\d\b|"
                    r"\b20[3-5]\d\s+(?:targets?|goals?|ambitions?|commitments?|objectives?|roadmap|plan|vision)\b", re.I)


def under_plans(lines: list[str], i: int, years_in) -> str | None:
    """"Main initiatives by 2030": what stands in this list is still to come. Not where the heading has a column of
    results, or a year that has passed."""
    for u in range(i - 1, max(-1, i - 14), -1):
        if _DONE.search(lines[u]) or years_in(lines[u]):
            return None
        if _PLANS.search(lines[u]) and len(lines[u].split()) <= 10:
            return " ".join(lines[u].split())
    return None


def sentence_verdict(text: str, at: int, end: int) -> tuple[str | None, str | None]:
    """The same for a number inside running text: `at` and `end` are where it stands."""
    a, b = max(_ends(text, at, False), at - 190), min(_ends(text, end, True), end + 170)
    before, after = " ".join(text[a:at].split()), " ".join(text[end:b].split())
    if not re.match(r"\s*(?:%|per\s?cent|percent)", text[end:end + 12], re.I) and not re.search(r"%\)?\s*$|percent\w*\W*$", before[-14:], re.I):
        return None, "the number is not printed as a percentage"
    # Another percentage between the number and the word "renewable" means the word belongs to that one.
    tail = re.sub(r"^\s*(?:%|per\s?cent|percent)\)?", "", after)
    tail = re.split(r"\d+(?:[.,]\d+)?\s?%|;|\bwhile\b|\bcompared\b|\bup\s+from\b|\bfrom\s+\d", tail)[0]
    head = re.split(r"\d+(?:[.,]\d+)?\s?%\)?|;", before)[-1]
    near = head if _RENEWABLE.search(head) else tail if _RENEWABLE.search(tail) else ""
    if not near:
        return None, "the sentence does not tie it to renewable energy"
    # Only the clause that holds the number and the word "renewable", with a little on either side, says what it is.
    m = _RENEWABLE.search(near)
    both = f"{head[max(0, m.start() - 60):]} {tail[:45]}" if near is head else f"{head[-60:]} {tail[:m.end() + 60]}"
    for pat, why in _OTHER:
        if pat.search(both):
            return None, why
    if _AIM.search(both):
        return None, "a goal, not what was reached"
    if (places := some_places(f"{head[-70:]} 0% {tail}")):
        return None, f"a part of the company: \"{places}\""
    if _CHANGE.search(head):
        return None, "a change, not the share"
    if re.search(r"\bpercentage\s+renew\w*(?:\s*wable)?\b(?!\s+(?:electric|power))", near, re.I):
        return ENERGY, None                 # SASB: "(1) total energy consumed, (2) percentage grid electricity, (3) percentage renewable"
    basis = basis_of(both)
    return (basis, None) if basis else (None, "the sentence does not say energy or electricity")
