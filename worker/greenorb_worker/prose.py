"""Figures stated in running text: "Scope 1 emissions were 45,000 tCO2e in FY 2023-24".

A deterministic reader for sentences, used only where the table reader found no value for that metric
and year. It is strict on purpose. A figure is taken only when
  - the words right before the number name one metric (metrics.match_metric), with nothing between
    the label and the number but a linking word ("were", "of", "stood at", ":"),
  - the number is followed by a recognised unit,
  - the sentence is not about a change, a target or a comparison ("reduced by", "target", "will").
Every reading is grounded by construction: it is the text of the page, and its quote is the sentence.
"""
from __future__ import annotations

import re

from .metrics import METRICS, match_metric
from .numbers import find_periods, parse_number
from .pdf import Document
from .tables import Candidate
from .units import SCALED_LABELS, credible_total, match_unit, plausible, plausible_for, scale_label

_UNIT = (r"(?:(?:million|mn|thousand|lakh|crore|billion)\s+)?(?:metric\s+)?(?:tonnes?|tons?)(?:\s+of)?\s+(?:CO2(?:\s*-?\s*e(?:quivalent)?)?|carbon dioxide equivalent)"
         r"|(?:Mt|kt|t|MT)\s*CO2\s*-?e?|[Mk]?tCO2e?|MMT\s*CO2e?"
         r"|(?:million|mn|thousand|lakh|crore|billion)?\s*(?:GJ|TJ|PJ|MWh|GWh|TWh|kWh|kilolit(?:re|er)s?|megalit(?:re|er)s?|kL|ML|m3|cubic\s+met(?:re|er)s?|lit(?:re|er)s?)\b"
         r"|(?:(?:million|mn|thousand|lakh)\s+)?(?:metric\s+)?tonnes?\b|\bMT\b|%|per\s*cent")
_FIGURE = re.compile(r"(?<![\w.,/-])(?P<num>\d{1,3}(?:[,\u00a0 ]\d{2,3})+(?:\.\d+)?|\d+(?:\.\d+)?)\s*(?P<unit>" + _UNIT + r")", re.I)
# Words that make the sentence about a change, a goal or a comparison rather than a reported total.
_NOT_A_TOTAL = re.compile(
    r"reduc|\bcut\b|\bsav|avoid|offset|target|\baim|\bgoal|increas|decreas|\blower|\bhigher|\bfell\b|\brose\b|\bup\b|\bdown\b|compar|"
    r"baseline|base\s+year|\bwill\b|\bplan|expect|intend|commit|\bby\s+20\d\d|\bper\b|intensity|more than|less than|over\s*$|nearly|approx|about|around|~", re.I)
_LINK = re.compile(r"(?:\b(?:was|were|is|are|of|at|to|totalled|totaled|amounted\s+to|stood\s+at|reached|came\s+to|equalled)|[:=–-])\s*$", re.I)


def read_page(text: str, page: int, doc_year: int | None, locale: str = "us") -> list[Candidate]:
    out: list[Candidate] = []
    flat = re.sub(r"\s+", " ", text)
    for sentence in re.split(r"(?<=[.;])\s+(?=[A-Z0-9])", flat):
        if len(sentence) < 20 or not re.search(r"\d", sentence):
            continue
        prev_end = 0
        for m in _FIGURE.finditer(sentence):
            clause = sentence[prev_end:m.start()]
            prev_end = m.end()
            clause = re.split(r",|\band\b|\bwhile\b|\bwhereas\b", clause)[-1] if len(clause) > 90 else clause
            label = _LINK.sub("", clause).strip(" ,")
            if not label or _NOT_A_TOTAL.search(clause) or not (_LINK.search(clause) or len(label.split()) <= 8):
                continue
            metric = match_metric(label)
            if metric is None:
                continue
            mdef = METRICS[metric]
            unit_text = m.group("unit")
            if mdef.family == "pct":
                if "%" not in unit_text and "cent" not in unit_text.lower():
                    continue
                factor, canonical, unit_label = 1.0, "%", "%"
            else:
                u = match_unit(unit_text, mdef.family)
                if u is None:
                    continue
                scale = scale_label(unit_text)[0] if u.label not in SCALED_LABELS else 1.0
                factor, canonical, unit_label = u.factor * scale, u.canonical, u.label
            num = parse_number(m.group("num"), locale)
            if num is None:
                continue
            value = num * factor
            if value <= 0 or not plausible(value, canonical) or not plausible_for(metric, value) or not credible_total(metric, value):
                continue
            # The period named in this sentence, nearest the figure; otherwise the report's own year.
            periods = find_periods(sentence) or [(int(y), y) for y in re.findall(r"(?<![\d-])(20\d\d)(?![\d-])", sentence)]
            notes = ["Read from a sentence, not a table."]
            if periods:
                year, period_label = periods[-1] if len(periods) == 1 else periods[0]
                if len({p[0] for p in periods}) > 1:
                    continue  # two periods in one sentence: which one the figure belongs to is not certain
                conf = 0.6
            elif doc_year:
                year, period_label, conf = doc_year, f"FY{doc_year} (report year)", 0.5
                notes.append("No period in the sentence; the report year is assumed.")
            else:
                continue
            if year > (doc_year or year):
                continue  # a year after the report's own is a target
            out.append(Candidate(metric, year, round(value, 4), canonical, m.group("num"), unit_label, page, sentence.strip()[:300],
                                 method="prose", confidence=conf, period_label=period_label, notes=notes))
    return out


def extract_prose(doc: Document, doc_year: int | None, locale: str, have: set[tuple[str, int]]) -> list[Candidate]:
    """Sentence readings for (metric, year) pairs the table reader has no value for. One reading per pair:
    the first found, unless two sentences disagree, in which case neither is kept."""
    found: dict[tuple[str, int], list[Candidate]] = {}
    for p in doc.pages:
        if len(p.text) < 40:
            continue
        for c in read_page(p.text, p.number, doc_year, locale):
            if (c.metric, c.fiscal_year) not in have:
                found.setdefault((c.metric, c.fiscal_year), []).append(c)
    out = []
    for cands in found.values():
        values = {round(c.value, 2) for c in cands}
        if len(values) == 1:
            out.append(cands[0])
    return out
