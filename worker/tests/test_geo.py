from greenorb_worker.geo import extract_hq, locate
from greenorb_worker.pdf import open_document
from tests.conftest import make_pdf


def at(address, hint=None):
    p = locate(address, hint)
    return (p.city, p.state, p.country) if p else None


def test_indian_addresses_resolve_to_the_city_before_the_pin():
    assert at("3rd Floor, Maker Chambers IV, 222, Nariman Point, Mumbai - 400 021, Maharashtra, India") == ("Mumbai", "Maharashtra", "IN")
    assert at("Bombay House, 24, Homi Mody Street, Fort, Mumbai 400001") == ("Mumbai", "Maharashtra", "IN")
    assert at("Electronics City, Hosur Road, Bangalore 560 100, Karnataka") == ("Bengaluru", "Karnataka", "IN")
    assert at("Plot No. 5, Delhi Road, Sector 44, Gurgaon - 122003, Haryana") == ("Gurugram", "Haryana", "IN")
    assert at("Mysore House, 12 Race Course Road, Vadodara 390007, Gujarat, India") == ("Vadodara", "Gujarat", "IN")
    assert at("Jubilee Building, Bistupur, Jamshedpur - 831001") == ("Jamshedpur", "Jharkhand", "IN")


def test_a_state_in_the_address_settles_towns_that_share_a_name():
    assert at("Civil Lines, Raipur 492001, Chhattisgarh, India") == ("Raipur", "Chhattisgarh", "IN")
    assert at("Station Road, Aurangabad - 431001, Maharashtra")[1] == "Maharashtra"


def test_addresses_abroad_need_a_country_or_a_very_large_city():
    assert at("1 Canada Square, London E14 5AB, United Kingdom") == ("London", "", "GB")
    assert at("2-1 Otemachi, Chiyoda-ku, Tokyo") == ("Tokyo", "", "JP")
    assert at("Hauptstrasse 1, Stuttgart", "Germany") == ("Stuttgart", "", "DE")
    assert at("Hauptstrasse 1, Stuttgart") is None          # mid-sized city, no country: not guessed
    assert at("Survey No. 12, Village Road") is None
    assert at("") is None


def test_section_a_address_is_read_with_its_page_and_corporate_is_preferred():
    a = [(40, 60, "SECTION A: GENERAL DISCLOSURES"), (40, 80, "I. Details of the listed entity"),
         (40, 100, "1. Corporate Identity Number (CIN) of the Listed Entity: L27100MH1907PLC000260"),
         (40, 114, "2. Name of the Listed Entity: Example Steel Limited"), (40, 128, "3. Year of incorporation: 1907"),
         (40, 142, "4. Registered office address: Example House, 24 Homi Mody Street, Fort, Mumbai - 400 001"),
         (40, 156, "5. Corporate address: Plot 7, Bistupur, Jamshedpur - 831 001, Jharkhand"),
         (40, 170, "6. E-mail: cosec@example.com"), (40, 184, "7. Telephone: +91 22 6665 8282")]
    doc = open_document(make_pdf([[(40, 80, "Business Responsibility and Sustainability Report, a cover page")], a]))
    hq = extract_hq(doc)
    assert (hq["kind"], hq["page"], hq["place"].city, hq["place"].state) == ("corporate", 2, "Jamshedpur", "Jharkhand")
    assert hq["address"] == "Plot 7, Bistupur, Jamshedpur - 831 001, Jharkhand" and "Corporate address" in hq["quote"]
    only_registered = open_document(make_pdf([a[:6]]))
    assert extract_hq(only_registered)["place"].city == "Mumbai"
    assert extract_hq(open_document(make_pdf([[(40, 80, "No addresses on this page, only narrative text about the year.")]]))) is None


def test_a_pin_code_tells_towns_of_one_name_apart():
    from greenorb_worker.geo import locate
    assert locate("GIDA, Sahjanwa, Gorakhpur 273209, India").state == "Uttar Pradesh"
    assert locate("Plot 5, Mumbai Highway, Peenya, Bengaluru - 560058").city == "Bengaluru"


def test_the_cities_in_the_list_are_known():
    from greenorb_worker.directory import facts
    from greenorb_worker.geo import locate
    for f in facts():
        if f["city"]:
            place = locate(f"{f['city']}, {f['country']}")
            assert place and place.city == f["city"].split(",")[0], f["company"]
