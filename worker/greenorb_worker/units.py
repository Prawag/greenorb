"""Deterministic unit recognition and normalisation.

Canonical units: tCO2e (GHG), MWh (energy), m3 (water), t (waste), % (shares).
Every rule is explicit and unit-tested. In particular, "MT" in Indian BRSR filings means
*metric tonnes* and is NOT read as megatonnes; only "Mt", "MMT" or "million tonnes" scale by 10^6.
"""
from __future__ import annotations

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class UnitMatch:
    factor: float
    canonical: str
    label: str          # what we recognised, e.g. "million tonnes"
    ambiguous: bool = False


# "10³ m³", "10^6 t", "(103m3)" with its superscript lost: a scale written as a power of ten.
_POWERS = {"3": "thousand ", "4": "ten thousand ", "5": "lakh ", "6": "million ", "7": "crore ", "8": "hundred million ", "9": "billion "}
_SUPERSCRIPTS = str.maketrans("³⁴⁵⁶⁷⁸⁹", "3456789")


def _powers(s: str) -> str:
    s = re.sub(r"(?:(?<!\w)[x×*]\s*)?(?<![\d.,])10\s?\^?\s?([³⁴⁵⁶⁷⁸⁹])\s*(?:[x×]\s*)?", lambda m: _POWERS[m.group(1).translate(_SUPERSCRIPTS)], s)
    s = re.sub(r"(?:(?<!\w)[x×*]\s*)?(?<![\d.,])10\s?\^\s?([3-9])\s*(?:[x×]\s*)?", lambda m: _POWERS[m.group(1)], s)
    return re.sub(r"((?:^|[(\[])\s*)10\s?([34689])\s?(?=(?:m\s?[3³]|t\b|tco|t\s?co|gj|mwh|kwh|tonn|tons?\b|metric|cubic|kg))", lambda m: m.group(1) + _POWERS[m.group(2)], s, flags=re.I)


def _norm(s: str) -> str:
    s = _powers(s)
    s = s.replace("₂", "2").replace("²", "2").replace("³", "3").replace("’", "'").replace("‘", "'").replace("´", "'")
    s = re.sub(r"CO\s+e\b(?!\s*[-\w])", "CO2e", s)                          # "(in tCO e) 2": the small 2 slid out of its place
    s = re.sub(r"(?<![A-Za-z])([kKMG]?t)\s?\.?\s?C\s?O\s?2?\s?(?:eq|e|q)?(?![A-Za-z\d])", r"\1CO2e", s)      # "tCO 2e", "t C O", "t.CO2"
    s = re.sub(r"(?<![\d,.'])000\s?'\s?(?=[A-Za-z])", "'000 ", s)          # "000'kL"
    s = re.sub(r"\b([A-Za-z][\w³]*)\s*[x×*]\s*1[,. ]?000\b", r"'000 \1", s)   # "KL x 1000", "tCO2e x 1,000"
    return re.sub(r"\s+", " ", s).strip()


# Order matters: most specific first. Patterns run on the original-case text with re.I unless noted.
# Chinese, Japanese and Korean reports count in ten thousands (万) and hundred millions (亿): "10,000 tonnes",
# "Ten thousand tons of", "0,000s", "100 million tonnes". The figure beside them is that many times larger.
_TEN_K = r"(?:\b(?:ten|10)[\s-]*thousands?|\b10\s?k\b|(?<![\d,.])10[,. ]?000|(?<![\d,.])0,000s?|[万萬])"
_HUNDRED_M = r"(?:\b(?:a\s+|one\s+)?(?:100|hundred)\s+millions?|[亿億])"
_TONNE = r"\s*-?\s*(?:of\s+)?(?:metric\s*)?(?:tonnes?\b|tons?\b|mt\b|t\b|tco2|吨|噸)"
# A tonne as it is written after a scale: "metric tons", "tCO2e", "MT", "t-CO2", "teq".
_TCO2 = r"(?:metric\s*)?(?:tonnes?|tons?|mt|teq|t)(?:\b|(?=[\s-]?co2))"
# The scale after the unit: "tCO2e in thousands", "MTCO2e (000s)", "CO2e, thousands".
_CO2_THEN = r"co2\w*\s*(?:-?\s*equivalents?\s*)?(?:,\s*|\(\s*|x\s*|in\s+)+(?:in\s+)?"
# "TMTCO2e", "in TMT", "(KMT)": thousand metric tonnes. Bare "TMT" is also a kind of steel bar.
_TMT = r"\b[tk]mt\s*-?\s*co2|\(\s*[tk]mt\s*\)|\bin\s+[tk]mt\b|^\s*[tk]mt\s*$|\bktpa\b"
_LATIN_TONNE = r"\s+(?:de\s+|di\s+|d'\s*)?(?:toneladas?|tonnes?|tonnellate|tonnen|tco2|t\b)"
_CUBIC = r"\s*-?\s*(?:of\s+)?(?:m3\b|cubic\s*met(?:re|er)s?|kl\b|立方米)"
_GHG = [
    (_HUNDRED_M + _TONNE, 1e8, "hundred million tonnes"),
    (_TEN_K + _TONNE, 1e4, "ten thousand tonnes"),
    (r"\b(?:billion|bn)\s*(?:metric\s*)?(?:tonnes?|tons?|t)\b|\bgt\s*-?\s*co2|\bgigatonn?es?\b", 1e9, "billion tonnes"),
    (rf"\b(?:millions?|mn|mio|mln|mil|mm)\b\.?\s*-?\s*(?:of\s+)?{_TCO2}|\bmmt\b|\bmmtpa\b|\bmmt\s*co2|\btg\s*-?\s*co2|\bmnt(?:\b|\s*co2)|(?<![£$€₹\w])(?<![£$€₹]\s)m\s+t\s*-?\s*co2|\b(?:millones|millions|milh[õo]es|milioni|millionen){_LATIN_TONNE}|\bmt\s*mn\b|\bmega\s*-?\s*tonn?e?s?\b|{_CO2_THEN}millions?\b", 1e6, "million tonnes"),
    (r"(?:^|[^A-Za-z])Mt\s*(?:CO2|CO|of\s+CO2|e\b|\b)", 1e6, "Mt (megatonnes)"),  # case-sensitive below
    (rf"\b(?:thousands?|thou|thsd|ths|tsd)\b\.?\s*-?\s*(?:of\s+)?{_TCO2}|\bk\s?-?tonn?e?s?\b|\bkilo\s*-?\s*tonn?e?s?\b|\bkt\b|\bkt\s*-?\s*co2|\bgg\b|\bgg\s*-?\s*co2|{_TMT}|(?<![\w.])k\s+t\s*-?\s*co2|\b(?:miles|milhares|milliers|migliaia){_LATIN_TONNE}|"
     rf"(?<![\d,.])(?<!\d\s)(?:1[,. ]?|['`]\s*)?000s?\s*-?\s*(?:of\s+)?{_TCO2}|\(\s*['`]?000s?\s*\)|\bin\s+(?:thousands?|thou|thsd)\b|{_CO2_THEN}(?:thousands?\b|thou\b|thsd\b|['`]?000s?\b)", 1e3, "thousand tonnes"),
    (r"\bshort\s*tons?\b|\bu\.?\s?s\.?\s+(?:short\s+)?tons?\b", 0.907185, "short tons"),
    (r"\bkg\s*co2|\bkilograms?\b|\bkgco2e?\b|\bco2\w*\s*\(?\s*kgs?\b|\bkgs?\s+(?:of\s+)?co2", 1e-3, "kilograms"),
    (r"\bmetric\s*tonnes?|\bmetric\s*tons?|\btonnes?|\btons?(?:\b|(?=co2))|\btco2e?\b|\bt\s*-?\s*co2|\btonn?e?s?\s*-?\s*co2|\bmtco2e?\b|\bmt\s*co2|\bmt\b|\bteq\s*co2|\btco2", 1.0, "tonnes"),
]

_ENERGY = [
    (r"\bpj\b|peta\s*-?\s*joules?", 277_777.778, "PJ"),
    (r"\btj\b|terr?a\s*-?\s*joules?", 277.777778, "TJ"),
    (r"\bgj\b|giga\s*-?\s*joules?", 0.277777778, "GJ"),
    (r"\bmj\b|mega\s*-?\s*joules?", 0.000277777778, "MJ"),
    (r"\btwh\b|terawatt[\s-]*hours?", 1e6, "TWh"),
    (r"\bgwh\b|gigawatt[\s-]*hours?", 1e3, "GWh"),
    (r"\bmwh\b|megawatt[\s-]*hours?", 1.0, "MWh"),
    (r"\bkwh\b|kilowatt[\s-]*hours?", 1e-3, "kWh"),
    (r"\bmmbtu\b", 0.293071, "MMBtu"),
    (r"\btce\b|tonn?e?s?\s+of\s+(?:standard\s+)?coal(?:\s+equivalent)?|standard\s+coal", 8.141, "tonnes of coal equivalent"),
    (r"\bktoe\b", 11_630.0, "ktoe"),
    (r"\btoe\b|tonnes?\s+of\s+oil\s+equivalent", 11.63, "toe"),
    (r"\bjoules?\b(?!\s+or\s+multiples)", 2.77777778e-10, "J"),
]

_WATER = [
    (_HUNDRED_M + _CUBIC, 1e8, "hundred million m3"),
    (_TEN_K + _CUBIC, 1e4, "ten thousand m3"),
    (r"\bbillion\s*lit(?:re|er)s?\b", 1e6, "billion litres"),
    (r"\bmillions?\s*(?:of\s+)?(?:m3|cubic\s*met(?:re|er)s?|kl\b|kilo\s*-?\s*lit(?:re|er)s?)|\bmcm\b|\bmn\s*m3\b|\bmm3\b|\bhm3\b|\bgigalit(?:re|er)s?\b", 1e6, "million m3"),
    (r"\bmillion\s*gallons?\b", 3785.41, "million gallons"),
    (r"\bmegalit(?:re|er)s?\b|\bmega\s*lit(?:re|er)s?\b|\bmillion\s*lit(?:re|er)s?\b|\bML\b", 1e3, "megalitres"),  # ML case-sensitive
    (r"\b(?:thousands?|ths\.?)\s*(?:of\s+)?(?:m3|cubic\s*met(?:re|er)s?)\b|\b(?:m3|cubic\s*met(?:re|er)s?)\s+thousands?\b|['’]\s*000\s*(?:m3|kl)|(?<![\d,.])1?000\s*(?:m3|kl)\b|\bthousands?\s*(?:of\s+)?(?:kl\b|kilo\s*-?\s*lit(?:re|er)s?)", 1e3, "thousand m3"),
    (r"\bkilo\s*-?\s*lit(?:re|er)s?\b|\bkl\b|\bm3\b|\bcubic\s*met(?:re|er)s?\b|\bcbm\b", 1.0, "m3"),
    (r"\bgallons?\b", 0.00378541, "gallons"),
    (r"\blit(?:re|er)s?\b", 1e-3, "litres"),
]

_WASTE = [
    (_HUNDRED_M + _TONNE, 1e8, "hundred million tonnes"),
    (_TEN_K + _TONNE, 1e4, "ten thousand tonnes"),
    (rf"\b(?:millions?|mn|mio|mln|mm)\b\.?\s*-?\s*(?:of\s+)?{_TCO2}|\bmmt\b", 1e6, "million tonnes"),
    (rf"\b(?:thousands?|ths|tsd)\b\.?\s*-?\s*(?:of\s+)?{_TCO2}|\bk\s?-?tonn?e?s?\b|\bkilo\s*-?\s*tonn?e?s?\b|\bkt\b|{_TMT}|"
     rf"(?<![\d,.])(?<!\d\s)(?:1[,. ]?|['`]\s*)?000s?\s*-?\s*(?:of\s+)?{_TCO2}", 1e3, "thousand tonnes"),
    (r"\bshort\s*tons?\b|\bu\.?\s?s\.?\s+(?:short\s+)?tons?\b", 0.907185, "short tons"),
    (r"\bkg\b|\bkilograms?\b", 1e-3, "kilograms"),
    (r"\bmetric\s*tonnes?|\bmetric\s*tons?|\btonnes?|\btons?\b|\bmt\b|\bt\b", 1.0, "tonnes"),
]

FAMILIES = {
    "ghg": (_GHG, "tCO2e"),
    "energy": (_ENERGY, "MWh"),
    "water": (_WATER, "m3"),
    "waste": (_WASTE, "t"),
}

_CASE_SENSITIVE = {"Mt (megatonnes)", "megalitres"}


def match_unit(text: str | None, family: str) -> UnitMatch | None:
    """Recognise the unit for a metric family in free text (a unit cell, a label or a caption)."""
    if not text:
        return None
    if family == "pct":
        return UnitMatch(1.0, "%", "%") if "%" in text or re.search(r"percent|percentage|share", text, re.I) else None
    rules, canonical = FAMILIES[family]
    t = _norm(text)
    for pattern, factor, label in rules:
        if label in _CASE_SENSITIVE:
            # "Mt" = megatonnes but "MT" = metric tonnes; "ML" = megalitres but "ml" = millilitres.
            if label == "megalitres":
                if re.search(r"megalit|mega\s*lit|million\s*lit", t, re.I) or re.search(r"\bML\b", t):
                    return UnitMatch(factor, canonical, label)
                continue
            if re.search(pattern, t):
                return UnitMatch(factor, canonical, label)
            continue
        if re.search(pattern, t, re.I):
            ambiguous = family == "ghg" and label == "tonnes" and re.search(r"\bMT\b", t) is not None and not re.search(r"metric", t, re.I)
            return UnitMatch(factor, canonical, label, ambiguous=ambiguous)
    return None


_WATER_TONNES = re.compile(r"\b(?:metric\s+)?(?:tonnes?|tons?)\b", re.I)


def match_row_unit(text: str | None, family: str) -> UnitMatch | None:
    """match_unit for text that belongs to the row itself (its unit cell or label). There, and only there, a tonne of
    water is a cubic metre: a caption that says "tonnes" may be about another row."""
    u = match_unit(text, family)
    if u is None and family == "water" and text and _WATER_TONNES.search(_norm(text)):
        if re.search(_TEN_K + _TONNE, _norm(text), re.I):
            return UnitMatch(1e4, "m3", "ten thousand m3")
        return UnitMatch(1.0, "m3", "m3")
    return u


# Unit labels that already include their scale ("million tonnes", "megalitres"): never scale these twice.
SCALED_LABELS = {
    "billion tonnes", "million tonnes", "Mt (megatonnes)", "thousand tonnes", "billion litres", "million m3",
    "million gallons", "megalitres", "thousand m3",
    "ten thousand tonnes", "hundred million tonnes", "ten thousand m3", "hundred million m3",
}

_MONEY = r"(?:₹|\brs\.?|\binr\b|\brupees?\b|\busd\b|\$|€|\beur\b)"
# "per ₹ crore", "/ crore of turnover", "₹ in lakh": a money amount or an intensity denominator, not a scale.
_NOT_A_SCALE = re.compile(
    rf"(?:\bper\b|/)\s*(?:{_MONEY}\s*)?(?:in\s+)?(?:lakhs?|lacs?|crores?|millions?|mn|thousands?|ten\s+thousand|10\s*thousand|10[,.]?000)\b"
    rf"|{_MONEY}\s*(?:in\s+)?(?:lakhs?|lacs?|crores?|millions?|mn|billions?|bn|thousands?)\b"
    rf"|(?:lakhs?|lacs?|crores?)\s+(?:of\s+)?(?:rupees|turnover|revenue)",
    re.I,
)
_COUNTED = r"\s*-?\s*(?:of\s+)?(?:metric|standard|tonnes?\b|tons?\b|t\b|tce\b|m3\b|cubic|kl\b|kwh\b|mwh\b|gj\b|tj\b|mj\b|kilowatt|lit(?:re|er)s?)"
_SCALES = [
    (re.compile(_HUNDRED_M + _COUNTED, re.I), 1e8, "hundred million"),
    # "10,000" counts as a scale only right before a unit: "10,000 employees" is not one.
    (re.compile(rf"\b(?:ten|10)[\s-]*thousands?\b|\b10\s?k\b{_COUNTED}|(?<![\d,.])0,000s?\b|(?<![\d,.])10[,.]?000{_COUNTED}|[万萬]", re.I), 1e4, "ten thousand"),
    (re.compile(r"\bcrores?\b|\bcr\.?(?=\s*(?:kl|lit|gj|kwh|units?)\b)", re.I), 1e7, "crore"),
    (re.compile(r"\blakhs?\b|\blacs?\b", re.I), 1e5, "lakh"),
    (re.compile(r"\bin\s+billions?\b|\(\s*billions?\s*\)|\b(?:billion|bn)\s+(?=[a-z])", re.I), 1e9, "billion"),
    (re.compile(r"\bin\s+millions?\b|\(\s*(?:in\s+)?(?:millions?|mn)\s*\)|\b(?:millions?|mn)\s+(?:of\s+)?(?=[a-z])", re.I), 1e6, "million"),
    (re.compile(r"(?<![A-Za-z])MM?\s?(?=(?:GJ|MWh|kWh|KWH|m3|m³|KL|kL)\b)"), 1e6, "million"),
    (re.compile(r"(?<![\w.,])k\s+(?=(?:gj|mwh|m3|m³|kl)\b)|(?:^|[(\[]\s*|\bin\s+)1000\s*(?=(?:gj|tj|mj|mwh|kwh|kl|m3|m³|gigajoule|megawatt|kilowatt|cubic)s?\b)", re.I), 1e3, "thousand"),
    # Reports in Italian, French, Spanish, Portuguese and German print the scale in their own words.
    (re.compile(r"\bmilioni\b|\bmillones\b|\bmilh[õo]es\b|\bmillionen\b|\bmio\b\.?", re.I), 1e6, "million"),
    (re.compile(r"\bmigliaia\b|\bmilliers\b|\bmiles\s+de\b|\bmilhares\b|\btausend\b|\btsd\b\.?", re.I), 1e3, "thousand"),
    (re.compile(r"\bin\s+thousands?\b|\(\s*(?:in\s+)?thousands?\s*\)|['’`]\s*000s?\b|\b000s\b|\(\s*000s?\s*\)|\bthousands?\s+(?:of\s+)?(?=[a-z])|\b1[,.]000\s*(?=[a-z])", re.I), 1e3, "thousand"),
]


def scale_label(text: str | None) -> tuple[float, str | None]:
    """Multiplier and name of a scale word attached to a unit or caption: ("in lakh kilolitres") -> (1e5, "lakh").

    Indian filings state volumes in lakh (10^5) and crore (10^7); others use "in millions", "'000" or
    "thousand GJ". Money amounts and intensity denominators ("per ₹ crore of turnover") are not scales."""
    if not text:
        return 1.0, None
    t = _norm(text)
    if _NOT_A_SCALE.search(t):
        return 1.0, None
    for pattern, factor, name in _SCALES:
        if pattern.search(t):
            return factor, name
    return 1.0, None


def scale_words(text: str | None) -> float:
    """Multiplier implied by scale words attached to a value or caption ("in millions", "lakh")."""
    return scale_label(text)[0]


# ── Ratio units for reported revenue intensity ────────────────────────────────────────────────
_INR = re.compile(r"₹|\brs\.?(?![a-z])|\binr\b|\brupees?\b|\bcrores?\b|\blakhs?\b|\blacs?\b", re.I)
_FOREIGN = re.compile(r"\$|\busd\b|€|\beur\b|£|\bgbp\b|\bdollars?\b|\byen\b", re.I)
# How many of the printed denominator make one crore rupees: a value per rupee is 10^7 times smaller than per crore.
_DENOMINATORS = [
    (re.compile(r"\bcrores?\b|\bcr\b\.?", re.I), 1.0, "INR crore"),
    (re.compile(r"\blakhs?\b|\blacs?\b", re.I), 100.0, "INR lakh"),
    (re.compile(r"\bbillions?\b|\bbn\b", re.I), 0.01, "INR billion"),
    (re.compile(r"\bmillions?\b|\bmn\b", re.I), 10.0, "INR million"),
    (re.compile(r"\bthousands?\b", re.I), 1e4, "INR thousand"),
    (re.compile(r"₹|\brs\.?(?![a-z])|\binr\b|\brupees?\b", re.I), 1e7, "rupee"),
]


def ratio_unit(unit_text: str | None, label: str, family: str, *, with_source: bool = False):
    """Unit of a reported revenue intensity, normalised to <canonical unit> per INR crore.

    The numerator must be a recognised unit ("tCO2e", "GJ", "kL") and the denominator must be rupees
    ("/ crore", "per rupee of turnover", "/ ₹ lakh"); anything else returns None, so nothing is guessed."""
    none = (None, None) if with_source else None
    unit_text, label = _norm(unit_text or ""), _norm(label)
    both = f"{unit_text} {label}"
    if _FOREIGN.search(both) or not _INR.search(both):
        return none
    if not unit_text.strip() or not match_unit(re.split(r"/|\bper\b", unit_text, maxsplit=1, flags=re.I)[0], family):
        # The unit is often printed inside the label, after the formula: "... (Total energy consumed / Revenue from
        # operations) (GJ / Rs in Crores)". The last bracketed ratio whose top is a unit is the unit.
        for top, bottom in reversed(re.findall(r"\(([^()/]{1,40})/([^()]{1,40})\)", label)):
            if match_unit(top, family) and _INR.search(bottom):
                unit_text = f"{top}/{bottom}"
                break
    parts = re.split(r"/|\bper\b", unit_text, maxsplit=1, flags=re.I)
    numerator_text, denominator_text = (parts[0], parts[1]) if len(parts) == 2 and parts[1].strip() else (unit_text, "")
    source = "unit" if denominator_text else "label"
    numerator = match_unit(numerator_text, family) or match_unit(re.split(r"\bper\b|/", label, maxsplit=1, flags=re.I)[0], family)
    if numerator is None:
        return none
    if not denominator_text:
        tail = re.split(r"\bper\b|/", label, maxsplit=1, flags=re.I)
        denominator_text = tail[1] if len(tail) == 2 else ""
    for pattern, per_crore, name in _DENOMINATORS:
        if pattern.search(denominator_text):
            canonical = FAMILIES[family][1]
            scale, scale_name = scale_label(numerator_text) if numerator.label not in SCALED_LABELS else (1.0, None)
            match = UnitMatch(numerator.factor * scale * per_crore, f"{canonical}/INR crore",
                              f"{(scale_name + ' ') if scale_name else ''}{numerator.label} per {name}")
            if not _INR.search(denominator_text) and source == "unit":
                source = "label"  # the unit cell named no currency: the rupee came from the row's wording
            return (match, source) if with_source else match
    return none


# Plausibility bounds on normalised values (largest emitters are ~10^9 tCO2e incl. Scope 3).
BOUNDS = {
    "tCO2e": (0.0, 5e9),
    "MWh": (0.0, 5e9),
    "m3": (0.0, 5e11),
    "t": (0.0, 5e9),
    "%": (0.0, 100.0),
}


# Company-wide totals below these are almost always a dropped scale ("12.5" lakh kL read as 12.5 m3) or a
# ratio read as a total. They are kept, but flagged for review (flags.py, UNIT_SCALE_SUSPECT).
SUSPECT_BELOW = {
    "energy_total": 50.0,        # MWh: one small office uses more in a year
    "water_withdrawal": 100.0,   # m3
    "water_consumption": 100.0,  # m3
    "ghg_scope1": 10.0,          # tCO2e
    "ghg_scope2": 10.0,
    "ghg_scope2_location": 10.0,
    "ghg_scope12_total": 10.0,
    "ghg_scope3": 10.0,
}


def suspiciously_small(metric: str, value: float | None) -> bool:
    limit = SUSPECT_BELOW.get(metric)
    return limit is not None and value is not None and 0 < value < limit


# The largest any one company reports: NTPC's Scope 1 is about 0.3 Gt and Saudi Aramco's Scope 3 about
# 1.6 Gt. Scope 2 is bought electricity and heat: the largest buyers stay well under 0.1 Gt. A figure above these is a year, a target or a unit read wrongly, never a company's emissions.
METRIC_MAX = {
    "ghg_scope1": 1e9, "ghg_scope2": 1e8, "ghg_scope2_location": 1e8, "ghg_scope2_market": 1e8,
    "ghg_scope12_total": 1.5e9, "ghg_scope3": 3e9,
}


def plausible_for(metric: str, value: float) -> bool:
    return value <= METRIC_MAX.get(metric, float("inf"))


def plausible(value: float, canonical: str) -> bool:
    lo, hi = BOUNDS.get(canonical, (float("-inf"), float("inf")))
    return lo <= value <= hi


# Totals smaller than these are a dropped scale, a footnote number or a unit printed wrongly ("Joule" for
# gigajoule), never a company's year: one household uses about 5 MWh.
TOTAL_MIN = {"energy_total": 100.0, "water_withdrawal": 50.0, "water_consumption": 50.0}


def credible_total(metric: str, value: float | None) -> bool:
    """False for a company-wide total too small to be one (see TOTAL_MIN). Zero and None are for the caller."""
    low = TOTAL_MIN.get(metric)
    return not (low is not None and value is not None and 0 < value < low)


def total_factor(unit_text: str | None, family: str) -> float | None:
    """What one printed unit is worth in the canonical unit, scale words included: "Thousand MT" -> 1000,
    "million GJ" -> 277,777.8. None when the unit is not recognised. "Mt" is left out: whether it means
    megatonnes or metric tonnes is settled by the figure, not by the text."""
    u = match_unit(unit_text, family)
    if u is None or u.label == "Mt (megatonnes)":
        return None
    scale = scale_label(unit_text)[0] if u.label not in SCALED_LABELS else 1.0
    return u.factor * scale


def counted_in(text: str | None) -> str | None:
    """"ten thousand" or "hundred million" when a row's own text says its figures are counted that way."""
    name = scale_label(text)[1]
    if name in ("ten thousand", "hundred million"):
        return name
    t = _norm(text or "")
    for family in ("ghg", "water"):
        u = match_unit(t, family)
        if u and u.label.startswith(("ten thousand", "hundred million")):
            return " ".join(u.label.split()[:2])
    return None
