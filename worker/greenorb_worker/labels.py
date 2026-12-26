"""Is every word of a row's label accounted for?

match_metric asks whether a label mentions a metric. That is not enough to show its number: "Argentina Scope 2",
"Scope 1 Energy (MWh)", "Scope 3.8: Leased vessels" and "Scope 2 GHG Emissions, page" all mention one. This module
asks the opposite question: once the words that say "this is the company's total of this metric" are taken away, is
anything left? A label with nothing left is the total. A label with something left names a part, another measure or a
piece of running text, unless other evidence says it is the total all the same (see evidence.py).

On 25 December 2026 the 10,855 table readings shown to the public had 683 different labels with words left over;
about a third of those labels were not the company's total.
"""
from __future__ import annotations

import re
import unicodedata

from .metrics import METRICS

# Words that fit any company-wide total.
_COMMON = """
total totals gross absolute overall aggregate aggregated sum amount volume quantity combined annual annually year yearly
group groupwide group-wide company company's companywide company-wide corporation organisation organization organisation's organization's
organisational organizational enterprise enterprise-wide consolidated worldwide global globally
our own owns owned controls its operation operations operational operated operating
the of in and an a from by for to at or as per on with which within into all both including includes included incl inclusive
only under through during that is are was were
reported reporting reports report value values figure figures indicator indicators metric metrics parameter parameters unit units uom
item items description category categories details detail type data kpi kpis performance topic disclosure disclosures
note notes footnote ref reference number no nos sr restated restatement revised updated recalculated previously formerly known
i ii iii iv v vi vii viii ix x b c d e f g h j k l m n s p
scope-wide boundary approach basis method methodology standard protocol ghgp iso according accordance calculated calculation measured
accounting financial control equity share operational-control standalone consolidated entity entities reporting
subtotal sub-total sub grand current previous prior fy cy py base baseline-year fiscal financial
break-up breakup break up breakdown if available applicable whether please specify provide form format following e.g eg etc
assured verified externally limited reasonable assurance third-party-assured
sites site facilities facility locations location premises
line lines rows row above below shown
gri sasb brsr esrs issb tcfd cdp sdg ungc a.1 quantitative accounting sbti
brake-up matric environmental footprint particulars para
amounted amount totalled totaled totaling totalling stood came reached equal equals equalled equaled we have had has been this it they generated emitted recorded measured estimated estimate estimates approximately about around
co2eq tco 2e
"""
_VOCABULARY = {
    "ghg": """
scope scopes one two three direct indirect other relevant ghg ghgs greenhouse gas gases emission emissions emitted carbon dioxide co co2 co2e
equivalent equivalents equiv equivalence equivalente eq e t te tq teq tonne tonnes ton tons tco2 tco2e tco2eq tco2-e tco2-eq mt mts mtco2 mtco2e mtco2eq
mtpa kg kgs kt kts ktco2 ktco2e ktco2eq kton ktons ktonnes ktonne kilotonne kilotonnes kiloton kilotons kilo gg mmt mmtco2 mmtco2e mm mn mio
million millions thousand thousands hundred ten billion 000s 000t 000tons 000tonnes ktonsco2e mtco tonco2 tonco2e tonco2eq co2equivalent equivalen ghg-dir-abs ghg-indir-abs plus
location market location-based market-based locationbased marketbased location-basis market-basis lb mb based dual
energy energy-related purchased purchase imported acquired bought electricity electric heat heating steam cooling chilled power consumption consumed
use used usage generation generated
ch4 n2o hfc hfcs pfc pfcs sf6 nf3 methane nitrous oxide co2-e co2-eq gwp ar4 ar5 ar6 dir indir abs
footprint value chain activities activity source sources climate change
related associated owned controlled control produced result resulting
fuel fuels combustion fossil grid operational
air pollutants pollution
émissions émission de et des scope emissioni emissionen
""",
    "energy": """
energy consumption consumed consume use used usage demand total primary final comprehensive
gj tj pj mj kj kwh mwh gwh twh gigajoule gigajoules terajoule terajoules petajoule petajoules megajoule megajoules joule joules
kilowatt megawatt gigawatt terawatt hour hours kilowatt-hours megawatt-hours gigawatt-hours watt toe ktoe mtoe tce mmbtu btu btus mbtu oil coal standard equivalent ce
million millions thousand thousands billion trillion ten hundred multiples giga tera peta mega kilo 000s
renewable non-renewable nonrenewable non renewables sources source fuel fuels electricity electric direct indirect purchased heat heating cooling steam power
natural gas diesel lpg fossil nuclear biomass solar wind self-generated
high climate impact sectors activities activity
""",
    "water": """
water withdrawal withdrawals withdrawl withdrawn withdraw consumption consumed use used usage intake abstraction abstracted extraction extracted drawn
m3 m³ cubic meter meters metre metres kilolitre kilolitres kiloliter kiloliters kl kls megalitre megalitres megaliter megaliters ml litre litres liter liters
million millions thousand thousands billion ten hundred gallon gallons mgal bn mcm mm3 hm3 kilo mega tonne tonnes ton tons metric
fresh freshwater areas area source sources surface ground groundwater municipal third party parties rainwater sea seawater others other supply
footprint domestic process industrial
""",
    "waste": """
waste wastes generated generation produced production output total ton tons tonne tonnes metric mt mts t kg kgs kilogram kilograms kt kts ktons ktonnes short
million millions thousand thousands ten hundred kilo
hazardous non-hazardous nonhazardous non and solid industrial operational operations created weight
composition material materials
""",
}

# What a label must not say, whatever else it says. Each names a part, another measure, or a place in the report.
_CONTRADICTS = {
    "ghg": [
        (r"^(?!.*(?:emission|co\s?2|ghg)).*\b(?:[kmgt]wh|[gtp]j|mmbtu|joules?|kilowatt|megawatt|gigawatt)\b", "energy, not emissions"),
        (r"\benergy\b[^()]{0,30}\(?\s*(?:[kmgt]wh|[gtp]j)\b", "energy, not emissions"),
        (r"\benergy\s+(?:use|usage|consumption|consumed)\b(?!\s*\)?\s*(?:emission|ghg|co2))", "energy use, not emissions"),
        (r"=\s*\d+(?:\.\d+)?\s*%|\(\s*%\s*\)|\bpercent|\brate\b|\d\s*%\s*of\b|%\s*of\s+(?:total|group|the)", "a percentage"),
        (r"\bpages?\b\s*$|\bpage\s+(?:no|number)", "a page number"),
        (r"\boutsides?\s+of\s+scopes?\b|\bnon-?\s*scope|\bnot\s+(?:included\s+)?in\s+scope|\bnot\s+included\b|\bincluded\s+in\s+scope|\bscope\s*1\s+or\s+(?:scope\s*)?2", "emissions outside the scopes"),
        (r"\blike[\s-]for[\s-]like\b|\bnormali[sz]ed\b|\bpro\s*-?\s*forma\b|\bcumulative\b|\bfrom\s+founding\b", "an adjusted or cumulative figure"),
        (r"\bspecific\b|\bfactors?\b", "a rate, not an amount"),
        (r"\b(?:additional|avoided|saved|removed|offset|compensated)\b", "not the emissions themselves"),
        (r"\b(?:data\s+cent(?:er|re)s?|collocated|colocat\w+|head\s*office|branches|warehouses?|depots?)\b", "one kind of site"),
        (r"\b(?:only|excluding|excludes?|except|other\s+than)\s+(?:the\s+)?(?:transport|natural\s+gas|vehicles?|buildings?|india|electricity)\b", "a part"),
        (r"\b(?:transport|transportation|buildings?|facilities|cement|steel|mining|retail)\s+only\b", "a part"),
        (r"\btonnes?\s+of\s+(?:steel|cement|product)|\bemployees?\s+in\s+scope", "another measure"),
        (r"\blandfill\s+weight|\bwater\s+(?:intake|withdrawal|consumption)|\bnumber\s+of\b", "another measure"),
        (r"\bsbti?\b[^|]{0,24}\bboundar\w+|\bboundar\w+[^|]{0,16}\bsbti?\b|\b(?:covered\s+by|within|in\s+scope\s+of)\s+(?:the\s+|our\s+)?(?:science[\s-]based\s+)?targets?\b|\btarget\s+(?:boundary|scope|coverage)\b", "the part that a target covers"),
        (r"\bscope\s*3\b[^.;|]{0,40}\bcategory\s*\d{1,2}\b(?!\s*(?:[-–,&+/]|to|and)\s*\d)", "one category of Scope 3"),
        (r"\bscope\s*3\b[^|]*\bfrom\s+(?:financing|lending|loans?|investments?|(?:the\s+)?(?:loan|investment)\s+portfolio)\b(?!\s*(?:and|,|&))", "one category of Scope 3: what it finances"),
        (r"\bscope\s*3\b\W{0,4}category\W*$", "one category of Scope 3"),                          # "emissions (Scope 3), category | 15 – financed emissions"
        (r"\bscope\s*3\s*\.\s*\d|\bfuel-?\s+and\s+energy-?\s*related\s+activities", "one category of Scope 3"),
        (r"\bscope\s*3\b\W*other\b(?!\s+(?:indirect|energy|ghg|relevant))|\bother\s+scope\s*3\b(?!\s*\)?\s*(?:indirect|ghg))", "a part of Scope 3"),
        (r"\bby\s+(?:emissions?\s+)?(?:sources?|constituents?(?:\s+gas(?:es)?)?|gas(?:es)?|fuels?(?:\s+types?)?|activit(?:y|ies)|processe?s?)\b[^a-z]{0,6}"
         r"(?!(?:total|sum|all|overall|scopes?|and|or|for|in|of|the|as|ghg|co2\w*|t|mt|kt|tco2\w*|mtco2\w*|tonnes?|tons?|metric|million|thousand|units?|emissions?|\d)\b)[a-z]{3,}", "one source of it"),
        (r"\bfrom\s+(?:(?:other|stationary|mobile|fuel|on-?site)\s+)?(?:combustion|flar\w+|(?:other\s+)?vent\w+|process(?:es)?\b(?!\s+(?:and|&))|fugitive)", "one source"),
        (r"\(\s*(?:steel|mining|cement|upstream|downstream|refining|chemicals?|retail|logistics|power|agriculture|manufacturing|non-?\s*manufacturing)\s*\)", "one business"),
        (r"\bwaste\s+(?:disposal|generated)\s+in\s+operations", "one category of Scope 3"),
        (r"\btransmission\s+and\s+distribution\s+loss|\bdelivery\s+system\s+loss|\bsystem\s+losses\b", "one source"),
    ],
    "energy": [
        (r"直接能|間接能|间接能|非?可再生", "a part"),
        (r"\bfuel\s+consumption\b(?!.*\b(?:electricity|purchased|and\s+energy|total\s+energy)\b)", "fuel only"),
        (r"\benergy\s+(?:consumption|consumed|use|usage)\W{0,3}(?:purchased|grid|bought)\s+(?:electricity|power)\W*$", "one source of it: bought electricity"),
        (r"\bfrom\s+non[\s-]*renewable", "the non-renewable part"),
        (r"\bsent\s+out\b|\bsold\b|\bdeliver(?:ed|y)\b|\bexport", "energy supplied, not used"),
        (r"\bdegree[\s-]day|\bnormali[sz]ed\b|\blike[\s-]for[\s-]like\b", "an adjusted figure"),
        (r"\bfossil\s+sources?\b(?!.*\brenewable)|\bexcluding\b", "a part"),
        (r"\bfrom\s+(?:purchased\s+)?(?:electricity|heat|steam|vehicles?|buildings?)\b(?!\s*(?:,|and|&|\+))", "one source"),
        (r"\bdikirim|\bbatubara\b|\bdespatch|\bshipped\b", "another measure"),
        (r"\(\s*d\s*\+\s*e\s*\+\s*f\s*\)", "the non-renewable part"),
        (r"\bkiln\b|\bplant\)", "one part of the works"),
        (r"\bco2|\bemissions?\b", "emissions, not energy"),
    ],
    "water": [
        (r"\bwater\s+(?:withdrawn|withdrawals?|intake|consumed|consumption|used?)\W+(?:fresh\s?water|surface(?:\s+water)?|ground\s?water|sea\s?water|municipal(?:\s+water)?|third[\s-]party(?:\s+water)?)\W*$", "one source of it"),
        (r"\bstress(?:ed)?\b|\bwater\s+risk\b|\bscar(?:ce|city)\b|\bhigh(?:ly)?\s+(?:or\s+extremely\s+)?high\b", "sites in water-stressed areas only"),
        (r"\bdischarg(?!e\s*$)|\brecycl(?:ed|ing)\b(?!\s+and\s+fresh)|\breus", "another flow"),
        (r"\beach\s+facility\b|\bper\s+(?:employee|unit|tonne)", "one site or a ratio"),
        (r"\bfor\s+other\s+(?:uses?|purposes?)\b", "one use"),
        (r"\brate\b|%", "a percentage"),
    ],
    "waste": [
        (r"\bbatter(?:y|ies)\b|\be-?\s*waste\b|\bplastics?\b|\bfood\b|\bpaper\b|\bscrap\b|\bbio-?\s*medical\b|\bconstruction\b", "one kind of waste"),
        (r"\bprevented\b|\bavoided\b|\brecycled\b|\blan[d]?fil|\btreat(?:ed|ment)\b|\bmanaged\b|\bdiverted\b", "what was done with the waste"),
        (r"\bcoverage\b|\bby\s+area\b|\bm2\b|%|\bcompared\s+to\b", "not an amount of waste"),
        (r"\bby\s+segment\b|\bgrocery\b|\bstock\s+feed\b|\blike[\s-]for[\s-]like\b", "a part"),
        (r"\bco-?\s*products?\b|\bbeneficial", "waste and products together"),
    ],
}
_CONTRADICTS = {f: [(re.compile(p, re.I), why) for p, why in rules] for f, rules in _CONTRADICTS.items()}

# Sources of Scope 1. A label that names two or more lists what the total covers ("fuel and refrigerant"); a label that
# names one is that source's row ("Scope 1 Kerosene", "Scope 1 (TCO2e) Mobile").
_SOURCE_GROUPS = [frozenset(x.split()) for x in (
    "refrigerant refrigerants coolant coolants", "stationary", "mobile vehicle vehicles fleet cars car transport", "process",
    "fugitive fugitives", "natural gas-natural", "diesel hsd", "gasoline petrol", "lpg propane", "kerosene jet aviation saf", "coal lignite",
    "generator generators dg gensets", "flaring venting vented flared")]
_SOURCE_WORDS = frozenset().union(*_SOURCE_GROUPS)

_COMMON_WORDS = frozenset(_COMMON.split())
_WORDS = {f: _COMMON_WORDS | frozenset(w.split()) for f, w in _VOCABULARY.items()}
_CODE = re.compile(r"^(?:g4-?)?en\d{1,2}$|^(?:30[1-6]|e[1-5]|a[1-3]|if|em|rt|cg|tc|hc|rr|sv|fn|tr|fb)[-–.][\w\-.]*$", re.I)        # GRI 305-1, ESRS E1-6, SASB EM-EP-110a.1, HKEX A1.2
_FORMULA = re.compile(r"^[a-z](?:\d)?(?:[+\-–/&,][a-z]\d?)+$", re.I)                                           # A+B+C, i+ii+iii
_NUMBER = re.compile(r"^[-–(]?[\d][\d.,/\-–]*[)%]?$")
_SUPERSCRIPT = re.compile(r"[⁰¹²³⁴⁵⁶⁷⁸⁹ᵃᵇᶜᵈᵉ†‡§*#^]+")
_BRSR_NOISE = re.compile(r"\(\s*break\s*-?\s*up.*$|\(\s*(?:in|unit|units)\s*[:\-]?\s*[^)]*\)", re.I)


def words_of(label: str) -> list[str]:
    """The label's words in plain lower case, with footnote marks, punctuation and digits glued to words removed."""
    t = unicodedata.normalize("NFKC", re.sub(r"[‐‑‒–—−]", "-", _SUPERSCRIPT.sub(" ", re.sub(r"[\u200b-\u200f\u2060\ufeff\u00ad]", "", label)))).lower()
    t = re.sub(r"\bco\s*[₂2]\b", "co2", t).replace("co₂", "co2")
    t = re.sub(r"\bgreen\s+house\b", "greenhouse", t)
    t = re.sub(r"[\u2e80-\u9fff\uf900-\ufaff\uac00-\ud7af\u3000-\u30ff、。Δδ∆✔✓⚫◆■□▪]+", " ", t)      # the same words again in another script, and marks
    t = re.sub(r"\b(ch|n|sf|nf)\s+([2346])\s*(o?)\b", r"\1\2\3", t)
    t = re.sub(r"[()\[\]{}:;,\"“”'’‘`|►●•·_=<>?!®™★~≈]", " ", t)
    t = re.sub(r"(?<!\w)[-/&+.]+|[-/&+.]+(?!\w)", " ", t)
    out: list[str] = []
    for w in t.split():
        w = re.sub(r"^([a-z]{4,})\d{1,2}$", r"\1", w.strip(".-/&+"))       # "emissions2": a footnote number
        if not w:
            continue
        for part in ([w] if _CODE.match(w) or _FORMULA.match(w) or "-" in w else re.split(r"[/&+]", w)):
            if part:
                out.append(part)
    return out


def names_of(company: str | None) -> frozenset[str]:
    """Words of the company's own name ("Exor Scope 1 emissions" is Exor's Scope 1)."""
    return frozenset(w for w in words_of(company or "") if len(w) >= 2)


def _lists_sources(text: str) -> bool:
    """Two or more sources side by side ("fuel and refrigerant", "natural gas, diesel and gasoline"): what the total covers.
    "Stationary Combustion Natural Gas" is a source within a source, "fuel consumption of company vehicles" one source."""
    parts = [set(words_of(p)) for p in re.split(r"\band\b|&|,|\+|/|;", text, flags=re.I)]
    groups = [{i for i, g in enumerate(_SOURCE_GROUPS) if g & p} | ({-1} if p & {"fuel", "fuels", "fossil", "combustion"} else set()) for p in parts]
    found = [g for g in groups if g]
    return len(found) >= 2 and len(set().union(*found)) >= 2


_GLUED_MARK = re.compile(r"^(.{3,}?)(?:\d{1,2}|[a-e]|note|notes|la|ra|[ivxlc]{1,7})$")


def _known(w: str, known: frozenset[str]) -> bool:
    """In the vocabulary, or there once a footnote mark printed against it is taken off ("ghg3", "consumptiona",
    "totalla" for limited assurance, "methodiv")."""
    if w in known:
        return True
    m = _GLUED_MARK.match(w)
    return bool(m and m.group(1) in known)


def left_over(label: str, metric: str, company: str | None = None, aliases: list[str] | None = None) -> list[str]:
    """The words of a label that the metric's own vocabulary does not account for."""
    family = METRICS[metric].family
    known = _WORDS.get(family)
    if known is None:
        return []
    names = names_of(" ".join([company or "", *(aliases or [])]))
    out = []
    words = words_of(label)
    if family == "ghg":
        # What follows "including" is covered by the figure, not its name.
        spelled = re.sub(r"\b(?:includ\w+|incl\.?|covers?|covering|considers?)\b.*", " ", label, flags=re.I)
        if not (set(words_of(spelled)) & _SOURCE_WORDS) or _lists_sources(spelled):
            known = known | _SOURCE_WORDS
    for w in words:
        if _known(w, known) or w in names or _NUMBER.match(w) or _CODE.match(w) or _FORMULA.match(w):
            continue
        if re.fullmatch(r"(?:fy|cy|py)\d{2,4}(?:-\d{2,4})?", w) or len(w) <= 1:
            continue
        if "-" in w and all(_known(p, known) or p in names or _NUMBER.match(p) or len(p) <= 1 for p in w.split("-")):
            continue
        out.append(w)
    return out


def _one_class_of_waste(label: str) -> bool:
    """"Total non-hazardous waste" without the hazardous, or the other way round."""
    rest = re.sub(r"\bnon[\s-]*hazardous\b", " ", label, flags=re.I)
    return (rest != label) != bool(re.search(r"\bhazardous\b", rest, re.I))


# "TOTAL EMISSIONS (with Scope 2 - “Location-based”) 819 918 985": all scopes, with Scope 2 counted one way or the other.
_WITH_SCOPE_2 = re.compile(r"\btotal\s+(?:[a-z0-9₂-]+\s+){0,3}emissions?\s*[(,–-]*\s*(?:with|incl\w*|using|based\s+on|considering)\s+(?:the\s+)?scope\s*2\b", re.I)


def contradiction(label: str, metric: str) -> str | None:
    """What the label says it is, when that is not the company's total of this metric; None when nothing says so."""
    if metric == "waste_generated" and _one_class_of_waste(label):
        return "one class of waste"
    if metric.startswith("ghg_scope2") and _WITH_SCOPE_2.search(label):
        return "a total with Scope 2 in it"
    for pat, why in _CONTRADICTS.get(METRICS[metric].family, []):
        if pat.search(label):
            return why
    return None
