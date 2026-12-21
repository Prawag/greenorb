"""Read figures from a BRSR filing's structured data file (XBRL), not from its PDF.

Listed Indian companies file their Business Responsibility and Sustainability Report with the exchange twice:
as a PDF and as an XBRL file under SEBI's taxonomy (in-capmkt). The XBRL file carries each figure as a tagged
value with its unit and its period, so nothing has to be read off a page: no table layout, no scale words, no
OCR and no AI. A figure from the filing is the company's own filed number.

What this module reads (more of the ~400 tags can be added to TAGS):

  TotalScope1Emissions, TotalScope2Emissions, TotalScope3Emissions          tCO2e
  TotalEnergyConsumedFromRenewableAndNonRenewableSources                     GJ -> MWh
  TotalEnergyConsumedFromRenewableSources (as a share of the total)          %
  TotalVolumeOfWaterWithdrawal, TotalVolumeOfWaterConsumption                kL = m3
  TotalWasteGenerated                                                        t
  RevenueFromOperations (Turnover as a fallback)                             INR -> INR crore
  NumberOfEmployeesOrWorkersIncludingDifferentlyAbled, all employees         people

Units, as the filings use them:
  * "MtCO2e" in SEBI's taxonomy means metric tonnes, the unit BRSR asks for, not megatonnes: Cyient DLM files
    Scope 1 of "114 MtCO2e" for a company of 914 employees. Read as tCO2e.
  * A Scope 3 of 0 is how a filing leaves the field empty; it is not read as zero emissions.

The fiscal year is the year the period ends: 1 April 2025 to 31 March 2026 is FY2026, as everywhere in GreenOrb.
The file is untrusted input: it is parsed with defusedxml (no entities, no external references).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

from defusedxml import ElementTree as ET

from .tables import Candidate

XBRLI = "{http://www.xbrl.org/2003/instance}"
XBRLDI = "{http://xbrl.org/2006/xbrldi}"

# tag -> (metric, kind). kind: "ghg", "energy", "water", "waste", "inr", "people", "renewable"
TAGS = {
    "TotalScope1Emissions": ("ghg_scope1", "ghg"),
    "TotalScope2Emissions": ("ghg_scope2", "ghg"),
    "TotalScope3Emissions": ("ghg_scope3", "ghg"),
    "TotalEnergyConsumedFromRenewableAndNonRenewableSources": ("energy_total", "energy"),
    "TotalVolumeOfWaterWithdrawal": ("water_withdrawal", "water"),
    "TotalVolumeOfWaterConsumption": ("water_consumption", "water"),
    "TotalWasteGenerated": ("waste_generated", "waste"),
    "RevenueFromOperations": ("revenue", "inr"),
}
UNIT_OUT = {"ghg": "tCO2e", "energy": "MWh", "water": "m3", "waste": "t", "inr": "INR crore", "people": "people", "renewable": "%"}
# The unit a filing may use for each kind, and the factor to GreenOrb's unit.
UNIT_IN = {
    "ghg": {"tco2e": 1.0, "mtco2e": 1.0, "tonne": 1.0, "t": 1.0},
    "energy": {"gj": 1 / 3.6, "gigajoule": 1 / 3.6, "mwh": 1.0, "kwh": 0.001, "tj": 1000 / 3.6},
    "water": {"kl": 1.0, "kiloliters": 1.0, "kilolitres": 1.0, "m3": 1.0},
    "waste": {"t": 1.0, "tonne": 1.0, "mt": 1.0},
    "inr": {"inr": 1e-7},
}


@dataclass
class Filing:
    company: str | None = None
    cin: str | None = None
    isin: str | None = None
    fiscal_year: int | None = None
    boundary: str | None = None
    address: str | None = None
    candidates: list[Candidate] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _fy(end: str | None) -> int | None:
    try:
        return date.fromisoformat(end.strip()[:10]).year if end else None
    except ValueError:
        return None


def _num(text: str | None) -> float | None:
    try:
        return float((text or "").strip().replace(",", ""))
    except ValueError:
        return None


def parse(data: bytes) -> Filing:
    """The company, its fiscal year and its figures, from the bytes of a BRSR XBRL file."""
    root = ET.fromstring(data, forbid_dtd=True)
    contexts: dict[str, dict] = {}
    for c in root.iter(f"{XBRLI}context"):
        period = c.find(f"{XBRLI}period")
        end = period.findtext(f"{XBRLI}endDate") or period.findtext(f"{XBRLI}instant") if period is not None else None
        dims = {_local(m.get("dimension", "")).split(":")[-1]: (m.text or "").split(":")[-1] for m in c.iter(f"{XBRLDI}explicitMember")}
        contexts[c.get("id")] = {"fy": _fy(end), "dims": dims, "isin": c.findtext(f"{XBRLI}entity/{XBRLI}identifier")}
    units: dict[str, str] = {}
    for u in root.iter(f"{XBRLI}unit"):
        measures = [(m.text or "").split(":")[-1] for m in u.iter(f"{XBRLI}measure")]
        units[u.get("id")] = "/".join(measures) if len(measures) > 1 else (measures[0] if measures else "")

    f = Filing()
    plain: dict[tuple[str, int], tuple[float, str, str, str]] = {}   # (tag, fy) -> (value, unit, raw, context)
    staff: dict[int, float] = {}
    for el in root:
        tag, cid = _local(el.tag), el.get("contextRef")
        if not cid or cid not in contexts:
            continue
        ctx = contexts[cid]
        text = (el.text or "").strip()
        if tag == "NameOfTheCompany":
            f.company = text
        elif tag == "CorporateIdentityNumber":
            f.cin = text
        elif tag == "ReportingBoundary":
            f.boundary = "standalone" if "standalone" in text.lower() else "consolidated" if "consolidated" in text.lower() else None
        elif tag in ("AddressOfCorporateOfficeOfCompany", "AddressOfRegisteredOfficeOfCompany") and not f.address:
            f.address = " ".join(text.split())
        elif tag == "DateOfEndOfFinancialYear":
            f.fiscal_year = _fy(text)
        if ctx["isin"] and not f.isin:
            f.isin = ctx["isin"]
        value = _num(text)
        if value is None or ctx["fy"] is None:
            continue
        if tag == "NumberOfEmployeesOrWorkersIncludingDifferentlyAbled":
            d = ctx["dims"]
            if d.get("DetailsOfEmployeesAndWorkersIncludingDifferentlyAbledAxis") == "EmployeesMember" and d.get("GenderAxis", "GenderMember") == "GenderMember":
                staff[ctx["fy"]] = value
            continue
        if ctx["dims"]:
            continue                                     # totals only; breakdowns by source, type or site carry dimensions
        if tag in TAGS or tag in ("Turnover", "TotalEnergyConsumedFromRenewableSources"):
            plain[(tag, ctx["fy"])] = (value, units.get(el.get("unitRef"), ""), text, cid)

    def add(metric: str, fy: int, value: float, unit: str, raw: str, raw_unit: str, tag: str, cid: str, notes: list[str]) -> None:
        f.candidates.append(Candidate(
            metric=metric, fiscal_year=fy, value=round(value, 6), unit=unit, raw_value=raw, raw_unit=raw_unit or None, page=0,
            quote=f"{tag} = {raw} {raw_unit} (filed XBRL, context {cid})".strip(), method="xbrl", confidence=0.99, grounded=True,
            boundary=f.boundary, notes=notes))

    for (tag, fy), (value, unit, raw, cid) in sorted(plain.items()):
        if tag not in TAGS:
            continue
        metric, kind = TAGS[tag]
        factor = UNIT_IN.get(kind, {}).get(unit.lower())
        if factor is None:
            f.skipped.append(f"{tag} FY{fy}: unit {unit!r} not understood")
            continue
        if kind == "ghg" and value == 0:
            f.skipped.append(f"{tag} FY{fy}: 0 (left empty in the filing)")
            continue
        notes = ["'MtCO2e' in SEBI's taxonomy is metric tonnes"] if unit.lower() == "mtco2e" else []
        add(metric, fy, value * factor, UNIT_OUT[kind], raw, unit, tag, cid, notes)
    for fy in {fy for (_, fy) in plain}:
        if ("RevenueFromOperations", fy) not in plain and ("Turnover", fy) in plain:
            value, unit, raw, cid = plain[("Turnover", fy)]
            if unit.lower() == "inr":
                add("revenue", fy, value * 1e-7, "INR crore", raw, unit, "Turnover", cid, [])
        total, ren = plain.get(("TotalEnergyConsumedFromRenewableAndNonRenewableSources", fy)), plain.get(("TotalEnergyConsumedFromRenewableSources", fy))
        if total and ren and total[0] > 0 and total[1] == ren[1]:
            add("energy_renewable_pct", fy, ren[0] / total[0] * 100, "%", ren[2], ren[1], "TotalEnergyConsumedFromRenewableSources", ren[3],
                [f"renewable {ren[2]} of total {total[2]} {total[1]}"])
    for fy, n in staff.items():
        add("employees_total", fy, n, "people", f"{n:g}", "people", "NumberOfEmployeesOrWorkersIncludingDifferentlyAbled", "employees, all genders", [])
    return f
