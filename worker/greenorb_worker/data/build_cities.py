"""Builds cities.json, the offline gazetteer used to place company headquarters (run once, by hand).

    pip install geonamescache && python greenorb_worker/data/build_cities.py

Source: GeoNames (https://www.geonames.org), CC BY 4.0, through the geonamescache package: every Indian
city of 15,000 people or more, and cities elsewhere of 300,000 or more. The worker never calls a
geocoding service; it reads this file.
"""
import json
import unicodedata
from pathlib import Path

import geonamescache

IN_STATES = {
    "01": "Andaman and Nicobar Islands", "02": "Andhra Pradesh", "03": "Assam", "05": "Chandigarh", "07": "Delhi", "09": "Gujarat",
    "10": "Haryana", "11": "Himachal Pradesh", "12": "Jammu and Kashmir", "13": "Kerala", "14": "Lakshadweep", "16": "Maharashtra",
    "17": "Manipur", "18": "Meghalaya", "19": "Karnataka", "20": "Nagaland", "21": "Odisha", "22": "Puducherry", "23": "Punjab",
    "24": "Rajasthan", "25": "Tamil Nadu", "26": "Tripura", "28": "West Bengal", "29": "Sikkim", "30": "Arunachal Pradesh",
    "31": "Mizoram", "33": "Goa", "34": "Bihar", "35": "Madhya Pradesh", "36": "Uttar Pradesh", "37": "Chhattisgarh",
    "38": "Jharkhand", "39": "Uttarakhand", "40": "Telangana", "41": "Ladakh", "52": "Dadra and Nagar Haveli and Daman and Diu",
}


def ascii_name(s: str) -> str:
    return unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode()


def main() -> None:
    g = geonamescache.GeonamesCache()
    countries = {c["iso"]: c["name"] for c in g.get_countries().values()}
    rows = []
    for c in g.get_cities().values():
        india = c["countrycode"] == "IN"
        if not india and c["population"] < 300_000:
            continue
        rows.append([ascii_name(c["name"]), c["countrycode"], IN_STATES.get(c["admin1code"], "") if india else "",
                     round(c["latitude"], 4), round(c["longitude"], 4), c["population"]])
    rows.sort(key=lambda r: (r[1] != "IN", -r[5], r[0]))
    used = sorted({r[1] for r in rows})
    out = {"source": "GeoNames (geonames.org), CC BY 4.0, via geonamescache " + geonamescache.__version__,
           "fields": ["name", "country", "state", "lat", "lng", "population"],
           "countries": {k: countries[k] for k in used if k in countries}, "cities": rows}
    target = Path(__file__).with_name("cities.json")
    target.write_text(json.dumps(out, ensure_ascii=True, separators=(",", ":")) + "\n", encoding="utf-8")
    print(f"{len(rows)} cities, {target.stat().st_size // 1024} KB")


if __name__ == "__main__":
    main()
