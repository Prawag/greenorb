"""Metric catalogue and row-label recognition.

The catalogue itself is metrics_catalog.json; see _load_catalogue().
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class MetricDef:
    key: str
    label: str
    family: str      # ghg | energy | water | waste | pct | intensity
    unit: str
    kind: str = "absolute"   # absolute | share | intensity | denominator
    of: str | None = None    # for an intensity: the family of its numerator


def _load_catalogue() -> dict[str, MetricDef]:
    """metrics_catalog.json is identical to Backend/src/metrics.catalog.json (tests compare the two)."""
    raw = json.loads((Path(__file__).with_name("metrics_catalog.json")).read_text(encoding="utf-8"))
    return {m["key"]: MetricDef(m["key"], m["label"], m["family"], m["unit"], m.get("kind", "absolute"), m.get("of")) for m in raw["metrics"]}


METRICS: dict[str, MetricDef] = _load_catalogue()

# Labels that describe ratios, targets, changes or sub-categories, never an absolute total.
_NOT_ABSOLUTE = re.compile(
    r"intensity|\bper\b|%\s*of\b|\bpart\s+of\b|/\s*(?:employee|unit|revenue|turnover|tonne|ton|crore|million|mn|usd|inr|₹|m2|sq)|"
    r"\breduction|\btarget|\bgoal|\bbaseline|\bavoided|\bsaved|\bsavings|\boffset|% ?change|\bchange\b|"
    r"\bbiogenic|\bremovals?\b|\bratio\b|\bshare of\b|\bpercentage\b|\bnet\b",
    re.I,
)
# Sub-categories of Scope 3 (we only want the total).
_SCOPE3_CATEGORY = re.compile(
    r"category\s*\d|\bcat\.?\s*\d|purchased goods|capital goods|fuel[- ]and[- ]energy|transportation and distribution|"
    r"waste generated in operations|business travel|commut|leased assets|processing of sold|use of sold|end[- ]of[- ]life|franchis|investments|"
    r"purchases?\s+of\s+goods|sold\s+products|company\s+business|business\s+trips?",
    re.I,
)

_S1 = re.compile(r"scope\s*[-–]?\s*(?:1|i|one)\b(?!\s*(?:and|&|\+|,|/)\s*(?:scope\s*)?(?:2|ii|two)\b)|\bdirect\s+(?:ghg\s+)?emissions", re.I)
_S2 = re.compile(r"scope\s*[-–]?\s*(?:2|ii|two)\b(?!\s*(?:and|&|\+|,|/)\s*(?:scope\s*)?(?:3|iii|three)\b)|indirect\s+(?:ghg\s+)?emissions\s+from\s+(?:purchased\s+)?(?:energy|electricity)|emissions\s+from\s+purchased\s+electricity", re.I)
_S3 = re.compile(r"scope\s*[-–]?\s*(?:3|iii|three)\b|other\s+indirect\s+\(?(?:scope\s*3\)?\s*)?ghg\s+emissions|value[- ]chain\s+emissions|emissions\s+from\s+indirect\s+sources", re.I)
_S12 = re.compile(r"scopes?\s*[-–]?\s*(?:1|i)\d?\s*(?:and|plus|&|\+|,|/)\s*(?:(?:the\s+)?\(?(?:location|market)[\s-]*based\)?\s+|total\s+|direct\s+|indirect\s+)?(?:scopes?\s*)?[-–]?\s*(?:2\d?|ii)\b", re.I)
# The hyphens that designed PDFs print: "Location‑based" is "Location-based". Read as they are, Autodesk's two Scope 2 rows
# looked like two sources of one figure.
HYPHENS = str.maketrans("‐‑", "--")
# "Direct (Scope 1) and indirect emissions": the two scopes in one figure, whatever it is called.
_DIRECT_AND_INDIRECT = re.compile(r"\bdirect\b[^|]{0,24}?(?:\band\b|&|\+)\s*(?:energy\s+)?indirect|scope\s*1\)?\s*(?:and|&|\+)\s*(?:energy\s+)?indirect", re.I)
# One gas of the breakdown ("Hydrofluorocarbons (HFCs) (Scope 1)"), not the scope's total. CO2 is not listed:
# many reports head their Scope 1 row "CO2 emissions, Scope 1".
_ONE_GAS = re.compile(r"^\W*(?:hydrofluoro|perfluoro|hfcs?\b|pfcs?\b|sf6\b|nf3\b|ch4\b|n2o\b|methane|nitrous|sulphur\s+hexa|sulfur\s+hexa|nitrogen\s+tri)", re.I)
# A Scope 3 category. Categories 1 and 2 are left out: under ISO 14064-1 they are Scope 1 and Scope 2 themselves.
_CATEGORY_ROW = re.compile(r"\bcategory\s*(?:[3-9]|1[0-5])\b|\bcat\.?\s*(?:[3-9]|1[0-5])\b|purchased\s+(?:goods|products)|business\s+travel|commuting|use\s+of\s+sold", re.I)
# "Electricity usage (primary source of Scope 2 emissions)" is the electricity, in kWh.
_ELECTRICITY_ROW = re.compile(r"^\W*(?:purchased\s+)?electricity\s+(?:usage|used?|consum\w+)\b", re.I)
_S123 = re.compile(r"scopes?\s*(?:1|i)\d?\s*(?:,|and|&|\+|/)\s*(?:scope\s*)?(?:2|ii)\d?\s*(?:,\s*and|,\s*&|,|and|&|\+|/)\s*(?:scope\s*)?(?:3|iii)|scopes?\s*1\s*(?:[-–—]|to)\s*(?:scope\s*)?3\b|scope\s*1\b.{1,40}scope\s*2\b.{0,30}(?:\+|\band\b|&)\s*scope\s*3\b", re.I)
_JOINED = re.compile(r"\bscopes?\s*[-–]?\s*([1-3])\d?\s*(?:and|plus|&|\+|/|,)\s*(?:scopes?\s*)?[-–]?\s*([1-3])\b(?![\d.,%])", re.I)
_LOCATION = re.compile(r"location[- ]?based", re.I)
_MARKET = re.compile(r"market[- ]?based", re.I)
_ENERGY_TOTAL = re.compile(
    r"total\s+energy\s+(?:consumption|consumed|use|usage)|energy\s+consumption\s*\(?\s*total|"
    r"total\s+energy\s+consumption\s*\(\s*a\s*\+|^\s*total\s+energy\b|total\s+(?:primary\s+)?energy\s+(?:consumed|used)",
    re.I,
)
_ENERGY_EXCL = re.compile(r"\(\s*(?:non[\s-]*)?renewables?\s*\)|from\s+(?:non[- ]?)?renewable|non[- ]renewable\s+sources|renewable\s+sources\s*\(|electricity\s+consumption\s*\(", re.I)
# Energy that is not what the company used: what it delivered, sold, produced or saved, or one source of it.
_ENERGY_NOT_USED = re.compile(
    r"\bdeliver|\bsold\b|\bsales\b|\bproduc(?:ed|tion)\b|\bgenerat(?:ed|ion)\b|\bexport|\bsavings?\b|\bsaved\b|self[- ]generat|"
    r"from\s+(?:fuels?|nuclear|coal|gas|oil|biomass|solar|wind)\b|total\s+renewable|energy\s+mix", re.I)
# A label that says "total energy consumption" outright is excluded only for naming one source or a saving
# ("... including primary energy for electricity generation" is still the total).
_ENERGY_USED = re.compile(r"total\s+energy\s+(?:consumption|consumed|use\b|usage)", re.I)
_ENERGY_ONE_SOURCE = re.compile(r"from\s+(?:fuels?|nuclear|coal|gas|oil|biomass|solar|wind)\b|total\s+renewable|\bsavings?\b|\bsaved\b", re.I)
_RENEWABLE_PCT = re.compile(
    r"(?:renewable|re)\s+(?:energy|electricity)\s+(?:share|percentage|%)|%\s+(?:of\s+)?renewable|share\s+of\s+renewable|"
    r"renewable\s+energy\s*\(\s*%|percentage\s+of\s+renewable|%\s*of\s+(?:total\s+)?energy\s+(?:consumed\s+|consumption\s+)?from\s+renewable|"
    r"renewable\s+electricity\s*\(\s*%|renewable\s+(?:energy|electricity)\s+as\s+(?:a\s+)?(?:%|percent\w*\b|share\b)|"
    r"(?:share|percentage|proportion|%)\s+of\s+(?:total\s+)?(?:electricity|energy)\s+(?:used\s+|consumed\s+|consumption\s+|purchased\s+)?(?:coming\s+)?(?:that\s+is\s+|from\s+)renewable",
    re.I,
)
_WATER_WITHDRAWAL = re.compile(r"total\s+(?:volume\s+of\s+)?water\s+withdrawa?l|water\s+withdrawa?l\s*\(?\s*total|total\s+water\s+withdrawn|water\s+withdrawn\s*\(\s*total", re.I)
_WATER_CONSUMPTION = re.compile(r"total\s+(?:volume\s+of\s+)?water\s+consumption|water\s+consumption\s*\(?\s*total|total\s+water\s+consumed", re.I)
_WATER_EXCL = re.compile(r"\bsurface\b|\bground\s*water\b|third[- ]party|\bseawater\b|desalinated|\bothers?\b\s*\(", re.I)
_WASTE_TOTAL = re.compile(r"total\s+waste\s+generated|waste\s+generated\s*\(?\s*total|total\s+(?:amount\s+of\s+)?waste\b(?!\s+(?:recovered|disposed|recycled|diverted|water|gas|gases|heat))", re.I)
# What happened to the waste, not how much there was.
_WASTE_FATE = re.compile(r"divert|dispos|recycl|recover|reus|landfill|incinerat|directed\s+to|sent\s+to|treated", re.I)
_BRSR_WASTE_TOTAL = re.compile(r"^\s*total\s*\(\s*a\s*\+\s*b\s*\+\s*c", re.I)


# ── Rows that are part of the total, not the total ───────────────────────────────────────────────
# One place or one business of the company. Case matters: "US" is a region, "us" is not.
ONE_PLACE = re.compile(r"\b(?:UK|USA|US|EMEA|APAC|Asia[- ]Pacific|North America|Latin America|South America|Europe)\b(?!\s+(?:gallons?|GAAP|EPA|dollars?|SEC))")
_ONE_BUSINESS = re.compile(r"same[- ]store|\bhead\s+office|\boffice\s+(?:energy|vehicles?|buildings?)|\brefiner(?:y|ies)\b|\bby\s+(?:segment|division|region|country)\b|business\s+(?:unit|division)", re.I)
_NOT_ALL = re.compile(
    r"^\W*proportion\s+of|\bnot\s+(?:included\s+in\s+)?\(?scope|"
    r"\b(?:without|excluding|excl\.?)\s+(?:the\s+)?(?:uk\b|fugitives?|renewable|power\b)|\bsale\s+of\s+(?:energy|power|electricity)", re.I)
_SOURCES = [re.compile(x, re.I) for x in (
    r"\bstationary\b", r"\bmobile\s+(?:combustion|sources?)", r"\bfugitive", r"\brefrigerants?\b", r"\b(?:vehicles?|fleet)\b",
    r"\bnatural\s+gas\b", r"\bdiesel\b", r"\b(?:petrol|gasoline)\b", r"\bcoal\b", r"\bdistrict\s+(?:heat|cool)", r"\bsteam\b",
    r"\bprocess\s+emissions?\b", r"\bflaring\b", r"\bvent(?:ing|ed)\b", r"\belectricity\b")]
_ELECTRICITY = len(_SOURCES) - 1


def is_part(label: str, metric: str) -> bool:
    """The row is one source, place or business of the company ("Scope 1 Fugitive Emissions", "Scope 1 UK"), so its
    figure is smaller than the company's. A label naming several sources lists what the total covers."""
    if METRICS[metric].family not in ("ghg", "energy"):
        return False
    t = re.sub(r"\s+", " ", label)
    plain = re.sub(r"\([^()]*\)", " ", t)
    if _NOT_ALL.search(t) or _ONE_BUSINESS.search(plain) or ONE_PLACE.search(plain):
        return True
    if metric == "ghg_scope3":
        up, down = re.search(r"\bupstream(?![a-z])", t, re.I), re.search(r"\bdownstream(?![a-z])", t, re.I)
        return bool(up) != bool(down)
    if re.search(r"\bfinanced\b|(?:up|down)stream\s+transport", t, re.I):
        return True
    if metric.startswith("ghg") and re.search(r"\bwater\s+(?:intake|withdrawal|consumption)|\bwaste\s+generat", t, re.I):
        return True                   # the heading of several charts side by side: whose number it is cannot be told
    named = {i for i, pat in enumerate(_SOURCES) if pat.search(re.sub(r"\b(?:includ\w+|incl\.?)\b.*", " ", plain, flags=re.I))}
    if metric.startswith("ghg_scope2") and _ELECTRICITY in named:
        return False                  # Scope 2 is bought electricity: naming it is naming the total
    return len(named) == 1 and not (metric == "energy_total" and named == {_ELECTRICITY})


_FINITE_VERB = re.compile(
    r"\b(?:are|is|was|were|has|have|had|will|can|could|should|include|includes|expects?|aims?|reached|confirmed|focus(?:es)?|"
    r"continues?|requires?|reflects?|covers?|represents?|comprises?|we|marks|rose|fell)\b", re.I)
_FORM_LABEL = re.compile(r"break\s*-?\s*up|if\s+available|please\s+(?:specify|provide)|\bparameter\b|\(y\s*/\s*n\)|independent\s+(?:assessment|assurance|evaluation)", re.I)
_ENDS_AT_FIGURE = re.compile(r"(?:\b(?:was|were|is|are|of|at|to|reached|totall?ed)|[:=])\s*$", re.I)


def reads_as_sentence(label: str, raw: str | None = None, *, count: int = 1, unit_cell: bool = False) -> bool:
    """The "label" is running text that happened to sit beside a number, not a row of a table. Figures in sentences
    are the prose reader's job, which checks what the number belongs to. A sentence that ends right at a figure of
    four digits or more ("Our total energy consumption was | 815,158") is an exception, and so is a real table row
    whose label picked up words from the next column: it prints its own unit cell and several years, or three or
    more figures and starts or ends with the metric's name."""
    plain = re.sub(r"\([^()]*\)", " ", re.sub(r"\s+", " ", label)).strip()
    if len(plain.split()) < 8 or _FORM_LABEL.search(label) or not _FINITE_VERB.search(plain):
        return False
    if unit_cell and count >= 2:
        return False
    words = label.split()
    if count >= 3 and not _ENDS_AT_FIGURE.search(plain) and (_match(" ".join(words[-6:])) or _match(" ".join(words[:6]))):
        return False
    return not (_ENDS_AT_FIGURE.search(plain) and len(re.sub(r"\D", "", str(raw or ""))) >= 4)


_GRI_CODE = re.compile(r"\b30[2-6]\s*[-–]\s*\d")
_CUT_OFF = re.compile(r"(?:\band|&|\+|,|/)\s*$", re.I)
_ENERGY_WORDS = re.compile(r"\benergy\s+(?:consum|use\b|usage)|\bfuel\s+consum", re.I)
_EMISSION_WORDS = re.compile(r"emission|co2|\bghg|carbon|greenhouse", re.I)


def not_a_figure(label: str, raw: str | None, count: int, unit_stated: bool, metric: str) -> str | None:
    """Why the number beside a matching label is not that metric's figure, or None.

    `count` is how many numbers the row prints and `unit_stated` whether its unit is printed near it."""
    digits = re.sub(r"[^\d.,]", "", str(raw or ""))
    small = bool(re.fullmatch(r"\d{1,3}", digits))
    if small and _GRI_CODE.search(label) and (count == 1 or not unit_stated):
        return "a page number in a GRI index"
    if re.fullmatch(r"[1-9]", digits) and _CUT_OFF.search(label):
        return "the next word of a label that was cut off (\"Scope 1 and 2\")"
    if metric == "ghg_scope1" and re.search(r"scope\s*(?:1|i)\s*(?:\band|&|\+|,|/)\s*$", label, re.I):
        return "the row is \"Scope 1 and ...\", cut off: more than Scope 1"
    if METRICS[metric].family == "ghg" and not unit_stated and _ENERGY_WORDS.search(label) and not _EMISSION_WORDS.search(label):
        return "the row is energy use, not emissions"
    return None


def match_metric(label: str, page_context: str = "") -> str | None:
    """Map a row label (possibly spanning wrapped lines) to a metric key, or None."""
    label = label.translate(HYPHENS)
    metric = _match(label, page_context)
    return None if metric and is_part(label, metric) else metric


def _match(label: str, page_context: str = "") -> str | None:
    t = re.sub(r"\s+", " ", label).strip()
    if not t or len(t) > 400:
        return None
    # "Total scope 1, 2 (location-based), 3 emissions": what the inner brackets say must not hide the third scope.
    bare = re.sub(r"[(\[](?![^()\[\]]*scope)[^()\[\]\d]*[)\]]", " ", t, flags=re.I)
    if _S123.search(t) or _S123.search(bare):
        return None  # Scope 1+2+3 combined totals are not stored
    if _DIRECT_AND_INDIRECT.search(t) and not _S12.search(t):
        return None  # both scopes in one figure, under a label that names only one of them
    if _ONE_GAS.search(t) and not re.search(r"\btotal\b", t, re.I):
        return None
    if _ELECTRICITY_ROW.search(t):
        return None
    if _CATEGORY_ROW.search(t) and (_S1.search(t) or _S2.search(t) or _S12.search(t)) and not _S3.search(t):
        return None  # "Scope 2 (tCO2e) Category 7 – Employee commuting": a Scope 3 category under a stray heading
    if _S12.search(t) or _S12.search(bare):              # "Scope 1 (direct) and Scope 2 (indirect) emissions"
        return None if _NOT_ABSOLUTE.search(t) else "ghg_scope12_total"
    if (pair := _JOINED.search(bare)) and pair.group(1) != pair.group(2):
        both = {pair.group(1), pair.group(2)} == {"1", "2"}
        return "ghg_scope12_total" if both and not _NOT_ABSOLUTE.search(t) else None          # "Scope 2 and Scope 1"; "Scope 2 (indirect) and Scope 3 (other)"
    if _NOT_ABSOLUTE.search(t) and not _RENEWABLE_PCT.search(t):
        return None
    if _S1.search(t) and not _S2.search(t) and not _S3.search(t):
        return "ghg_scope1"
    if _S2.search(t) and not _S3.search(t):
        if _LOCATION.search(t):
            return "ghg_scope2_location"
        if _MARKET.search(t):
            return "ghg_scope2_market"
        return "ghg_scope2"
    if _S3.search(t) and not _SCOPE3_CATEGORY.search(t) and not re.search(r"\+\s*scope\s*3", t, re.I):
        return "ghg_scope3"
    if _RENEWABLE_PCT.search(t):
        from .share import ENERGY, basis_of      # a share of electricity is not a share of all energy
        return basis_of(t) or ENERGY
    plain = re.sub(r"\([^()]*\)", " ", t)   # what the brackets say is detail, not what the row is
    if _ENERGY_TOTAL.search(t) and not _ENERGY_EXCL.search(t) and not (_ENERGY_ONE_SOURCE if _ENERGY_USED.search(plain) else _ENERGY_NOT_USED).search(plain):
        return "energy_total"
    if _WATER_WITHDRAWAL.search(t) and not _WATER_EXCL.search(t):
        return "water_withdrawal"
    if _WATER_CONSUMPTION.search(t) and not _WATER_EXCL.search(t):
        return "water_consumption"
    if _WASTE_TOTAL.search(t) and not (_WASTE_FATE.search(plain) and not re.search(r"generated", plain, re.I)):
        return "waste_generated"
    if _BRSR_WASTE_TOTAL.search(t) and re.search(r"waste\s+generated", page_context, re.I):
        return "waste_generated"
    return None


# ── Intensities the report prints itself (BRSR Core: "... per rupee of turnover") ─────────────────
_PER_REVENUE = re.compile(r"(?:per|/)\s*(?:₹|rs\.?|inr|rupees?)?\s*(?:\w+\s+){0,2}?(?:of\s+)?(?:turnover|revenue)|per\s+rupee|/\s*(?:₹|rs\.?|inr)|intensity", re.I)
# Other bases are different metrics and are not read as revenue intensity.
_OTHER_BASIS = re.compile(r"purchasing\s+power|\bppp\b|physical\s+output|per\s+(?:employee|fte|tonne|ton|unit|mt|kg|sq)|/\s*(?:employee|fte|tonne|mt|unit)|optional|scope\s*3|1\s*\+\s*2\s*\+\s*3|1\s*,\s*2\s*(?:,|and|&)\s*3|\badjus\w*", re.I)
_INTENSITY_OF = [
    ("intensity_ghg_revenue", re.compile(r"scope\s*[-–]?\s*1.{0,30}scope\s*[-–]?\s*2|scope\s*1\s*(?:and|&|\+)\s*2|\bghg\b|emissions?\s+intensity|emission\s+intensity", re.I)),
    ("intensity_energy_revenue", re.compile(r"\benergy\b", re.I)),
    ("intensity_water_revenue", re.compile(r"\bwater\b", re.I)),
    ("intensity_waste_revenue", re.compile(r"\bwaste\b", re.I)),
]


def match_intensity(label: str) -> str | None:
    """Map a row label to a reported revenue-intensity metric, or None.

    Only intensity per turnover or revenue is read ("Total Scope 1 and Scope 2 emissions per rupee of
    turnover", "Energy intensity per rupee of turnover"). PPP-adjusted, physical-output, per-employee and
    Scope 3 intensities are left out: they are different measures."""
    t = re.sub(r"\s+", " ", label).strip()
    if not t or len(t) > 400 or not _PER_REVENUE.search(t) or _OTHER_BASIS.search(t):
        return None
    if not re.search(r"turnover|revenue|rupee|₹|\brs\b|\binr\b", t, re.I):
        return None
    for key, pat in _INTENSITY_OF:
        if pat.search(t):
            return key
    return None


# Keywords used to rank pages before LLM extraction.
PAGE_KEYWORDS = {
    "ghg": [r"scope\s*1", r"scope\s*2", r"scope\s*3", r"tco2", r"co2e", r"ghg", r"greenhouse", r"emissions"],
    "energy": [r"energy consumption", r"\bgj\b", r"\bmwh\b", r"\bgwh\b", r"joule", r"renewable"],
    "water": [r"water withdrawal", r"water consumption", r"\bkl\b", r"kilolit", r"\bm3\b", r"megalit"],
    "waste": [r"waste generated", r"hazardous waste", r"tonnes", r"metric tons"],
}
