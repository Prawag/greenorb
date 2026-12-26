"""Headquarters from a filing's own words, placed with a bundled city list. No external calls.

BRSR Section A states the registered office and the corporate address. The address is read from the
page, the city in it is looked up in data/cities.json (GeoNames, CC BY 4.0), and the company is placed
at that city. A company whose address names no known city stays at its country: nothing is guessed.
"""
from __future__ import annotations

import json
import re
import unicodedata
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from .pdf import Document

# Older or alternative spellings still printed in filings -> the name in the city list.
ALIASES = {
    "bombay": "mumbai", "bangalore": "bengaluru", "gurgaon": "gurugram", "calcutta": "kolkata", "madras": "chennai",
    "baroda": "vadodara", "trivandrum": "thiruvananthapuram", "cochin": "kochi", "ernakulam": "kochi", "mangalore": "mangaluru",
    "mysore": "mysuru", "poona": "pune", "vizag": "visakhapatnam", "pondicherry": "puducherry", "belgaum": "belagavi",
    "hubli": "hubballi", "tuticorin": "thoothukudi", "allahabad": "prayagraj", "panjim": "panaji", "secunderabad": "hyderabad",
    "greater noida": "noida", "new bombay": "navi mumbai", "bengalore": "bengaluru", "trichy": "tiruchirappalli",
}
# A city name followed by one of these is part of a street or building name ("Delhi Road", "Mysore House").
_STREETISH = re.compile(r"^\s*(?:road|rd|marg|street|st|lane|nagar|complex|towers?|house|bhavan|bhawan|chowk|circle|park|estate|highway|"
                        r"expressway|bypass|gate|chambers|plaza|centre|center|building|mill|mills|sarani|salai|path)\b", re.I)
_PIN = re.compile(r"(?<!\d)([1-8]\d{2})\s?(\d{3})(?!\d)")


# The first two digits of an Indian PIN code name the state: "Gorakhpur 273209" is in Uttar Pradesh, not in Haryana.
_PIN_STATES = {11: "Delhi", 12: "Haryana", 13: "Haryana", 14: "Punjab", 15: "Punjab", 16: "Chandigarh", 17: "Himachal Pradesh", 18: "Jammu and Kashmir", 19: "Jammu and Kashmir",
               **dict.fromkeys(range(20, 29), "Uttar Pradesh"), **dict.fromkeys(range(30, 35), "Rajasthan"), **dict.fromkeys(range(36, 40), "Gujarat"),
               **dict.fromkeys(range(40, 45), "Maharashtra"), **dict.fromkeys(range(45, 49), "Madhya Pradesh"), 49: "Chhattisgarh", 50: "Telangana",
               51: "Andhra Pradesh", 52: "Andhra Pradesh", 53: "Andhra Pradesh", **dict.fromkeys(range(56, 60), "Karnataka"), **dict.fromkeys(range(60, 65), "Tamil Nadu"),
               67: "Kerala", 68: "Kerala", 69: "Kerala", **dict.fromkeys(range(70, 75), "West Bengal"), 75: "Odisha", 76: "Odisha", 77: "Odisha", 78: "Assam"}


def _norm(s: str) -> str:
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", " ", s).strip()


@dataclass(frozen=True)
class City:
    name: str
    country: str      # ISO code
    state: str
    lat: float
    lng: float
    population: int


@lru_cache(maxsize=1)
def _gazetteer() -> tuple[dict[str, list[City]], dict[str, str], int]:
    raw = json.loads(Path(__file__).with_name("data").joinpath("cities.json").read_text(encoding="utf-8"))
    by_name: dict[str, list[City]] = {}
    for name, cc, state, lat, lng, pop in raw["cities"]:
        by_name.setdefault(_norm(name), []).append(City(name, cc, state, lat, lng, pop))
    countries = {_norm(v): k for k, v in raw["countries"].items()}
    countries.update({"usa": "US", "united states of america": "US", "uk": "GB", "u k": "GB", "uae": "AE", "south korea": "KR", "russia": "RU"})
    return by_name, countries, max(len(k.split()) for k in by_name)


@dataclass
class Place:
    city: str
    state: str
    country: str      # ISO code
    lat: float
    lng: float
    matched: str      # the words in the address that named the city


def locate(address: str, country_hint: str | None = None) -> Place | None:
    """The city an address is in, or None. The city nearest the end of the address wins (addresses end
    "..., City - PIN, State, Country"); a state named in the address settles towns that share a name."""
    by_name, countries, longest = _gazetteer()
    text = _norm(address)
    if not text:
        return None
    words = text.split()
    cc = countries.get(_norm(country_hint or ""))
    # A country named in the address beats the hint; the one nearest the end counts ("1 Canada Square, London, United Kingdom").
    named = [(i + n, n, countries[" ".join(words[i:i + n])]) for n in (3, 2, 1) for i in range(len(words) - n + 1) if " ".join(words[i:i + n]) in countries]
    if named:
        cc = max(named)[2]
    if _PIN.search(address) and (cc is None or cc == "IN"):
        cc = "IN"
    pins = _PIN.findall(address) if cc == "IN" else []
    pin_state = _PIN_STATES.get(int(pins[-1][0][:2])) if pins else None
    candidates: list[tuple[tuple, City, str]] = []
    for i in range(len(words)):
        for n in range(min(longest, len(words) - i), 0, -1):
            phrase = " ".join(words[i:i + n])
            cities = by_name.get(ALIASES.get(phrase, phrase))
            if not cities:
                continue
            if len(phrase) < 4 or _STREETISH.match(" ".join(words[i + n:i + n + 1])):
                break
            for c in cities:
                if cc and c.country != cc:
                    continue
                if not cc and c.population < 1_000_000:
                    continue  # no country known: only a city too large to be mistaken
                state_named = bool(c.state) and f" {_norm(c.state)} " in f" {text} "
                candidates.append(((state_named, pin_state is not None and c.state == pin_state, i, c.population), c, phrase))
            break
    if not candidates:
        return None
    _, c, phrase = max(candidates, key=lambda x: x[0])
    return Place(c.name, c.state, c.country, c.lat, c.lng, phrase)


_ADDRESS = re.compile(
    r"(?:address\s+of\s+(?:the\s+)?)?(registered|corporate)\s+(?:office\s+)?address(?:\s+of\s+the\s+(?:listed\s+)?entity)?\s*[:\-–]?\s*",
    re.I,
)
_STOP = re.compile(r"\n\s*\d{1,2}\s*[.)]\s|corporate\s+(?:office\s+)?address|registered\s+(?:office\s+)?address|e-?mail|telephone|\btel\b|\bphone\b|website|"
                   r"financial\s+year|\bcin\b|corporate\s+identity", re.I)


def hq_in_text(text: str, page: int, country_hint: str | None = None, found: dict | None = None) -> dict:
    """Addresses stated in one page's text, by kind (registered, corporate); only ones that name a known city."""
    found = {} if found is None else found
    for m in _ADDRESS.finditer(text):
        kind = m.group(1).lower()
        if kind in found:
            continue
        rest = text[m.end(): m.end() + 400]
        stop = _STOP.search(rest)
        address = re.sub(r"\s+", " ", rest[: stop.start()] if stop else rest).strip(" :-–,")[:300]
        if len(address) < 8:
            continue
        place = locate(address, country_hint)
        if place:
            found[kind] = {"address": address, "kind": kind, "page": page, "quote": f"{m.group(0).strip()} {address}"[:300], "place": place}
    return found


def best_hq(found: dict) -> dict | None:
    """The corporate address (where the company is run from) is preferred to the registered office."""
    return found.get("corporate") or found.get("registered")


def extract_hq(doc: Document, country_hint: str | None = None) -> dict | None:
    """The headquarters stated in BRSR Section A: {address, kind, page, quote, place}."""
    found: dict[str, dict] = {}
    for page in doc.pages[:60]:
        if "ddress" in page.text:
            hq_in_text(page.text, page.number, country_hint, found)
        if "corporate" in found:
            break
    return best_hq(found)
