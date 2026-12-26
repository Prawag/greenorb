from greenorb_worker import provenance as prov
from greenorb_worker.pdf import Cell, Document, Page, Row
from greenorb_worker.products import extract_lca, extract_products


def row(y, *cells):
    """cells: (x0, x1, text)"""
    return Row(y=y, cells=[Cell(x0, x1, t) for x0, x1, t in cells])


def doc(*rows, width=600.0):
    page = Page(number=3, text="\n".join(r.text for r in rows), rows=list(rows), width=width)
    return Document(pages=[page], page_count=1, metadata={})


HEAD = row(100, (50, 420, "17. Products/Services sold by the entity (accounting for 90% of the entity’s Turnover):"))
COLS = row(115, (70, 90, "S. No."), (96, 170, "Product/Service"), (305, 350, "NIC Code"), (400, 530, "% of total Turnover contributed"))


def test_simple_table_with_wrapped_names_and_stop():
    d = doc(
        HEAD, COLS,
        row(130, (70, 80, "1."), (96, 200, "Construction"), (315, 336, "2824"), (460, 490, "93.07")),
        row(141, (96, 200, "Equipment Products")),
        row(155, (70, 80, "2."), (96, 260, "Agri Machinery Products."), (315, 336, "2821"), (460, 490, "6.93")),
        row(170, (70, 120, "Total"), (460, 490, "100")),
        row(185, (50, 200, "III. Operations")),
        row(200, (96, 200, "Plants in Jaipur")),
    )
    ps = extract_products(d)
    assert [(p.name, p.nic_code, p.turnover_pct, p.page) for p in ps] == [
        ("Construction Equipment Products", "2824", 93.07, 3),
        ("Agri Machinery Products", "2821", 6.93, 3),
    ]


def test_centred_first_name_amounts_and_missing_codes():
    d = doc(
        HEAD, COLS,
        row(128, (96, 290, "Manufacture of chemical substances used in")),
        row(139, (70, 80, "1"), (96, 290, "pharmaceuticals: antibiotics"), (315, 336, "24231"), (360, 400, "1,234.50"), (460, 490, "2.89")),
        row(150, (96, 290, "and vitamins")),
        row(163, (70, 80, "2"), (96, 290, "Sale of Non-Steel Products"), (315, 336, "-"), (360, 400, "11,631.75"), (460, 490, "5%")),
        row(176, (70, 80, "3"), (96, 290, "Unitary Products (room air conditioners 28191/28192"), (460, 490, "49%")),
    )
    ps = extract_products(d)
    assert ps[0].name == "Manufacture of chemical substances used in pharmaceuticals: antibiotics and vitamins"
    assert (ps[0].nic_code, ps[0].turnover_pct) == ("24231", 2.89)
    assert (ps[1].nic_code, ps[1].turnover_pct) == (None, 5.0)
    assert (ps[2].name, ps[2].nic_code, ps[2].turnover_pct) == ("Unitary Products (room air conditioners", "28191/28192", 49.0)


def test_two_column_page_ignores_the_other_column():
    head = row(100, (320, 590, "17. Products/services sold by the entity (accounting for 90% of the entity’s turnover):"))
    d = doc(
        head,
        row(115, (40, 200, "2. Name of the Listed Entity"), (330, 360, "S."), (365, 450, "Product/Service"), (500, 540, "NIC Code")),
        row(130, (40, 200, "Reliance Industries Limited"), (330, 340, "1"), (365, 480, "Production of liquid fuels"), (500, 530, "19201"), (550, 580, "65.02%")),
        row(141, (40, 200, "on a consolidated basis"), (365, 480, "and lubricating oils")),
        row(155, (40, 200, "3. Year of incorporation"), (330, 340, "2"), (365, 480, "Manufacture of plastic"), (500, 530, "20131"), (550, 580, "13.74%")),
    )
    ps = extract_products(d)
    assert [(p.name, p.turnover_pct) for p in ps] == [("Production of liquid fuels and lubricating oils", 65.02), ("Manufacture of plastic", 13.74)]


def test_no_table_means_no_products():
    assert extract_products(doc(row(100, (50, 300, "Our products are sold in 40 countries")))) == []


def test_lca_answers():
    q = row(100, (50, 560, "1. Has the entity conducted Life Cycle Perspective / Assessments (LCA) for any of its products"))
    cont = row(111, (50, 560, "industry) or for its services (for service industry)? If yes, provide details in the following format."))
    assert extract_lca(doc(q, cont, row(125, (50, 300, "No, LCA study has not been conducted for any product.")))).status == "no"
    assert extract_lca(doc(q, cont, row(125, (50, 300, "Yes, Tata Steel conducts LCA for most of its products")))).status == "yes"
    assert extract_lca(doc(q, cont, row(125, (50, 400, "The Company has initiated the process of Life Cycle Assessment for 3 products")))).status == "planned"
    assert extract_lca(doc(q, cont, row(125, (50, 400, "Please refer to page 155")))).status == "unclear"
    assert extract_lca(doc(row(100, (50, 300, "Energy consumption")))) is None


def test_pdf_dates_and_headers():
    assert prov.pdf_date("D:20250715014546+05'30'") == "2025-07-15T01:45:46+05:30"
    assert prov.pdf_date("D:20240507155823Z") == "2024-05-07T15:58:23+00:00"
    assert prov.pdf_date("D:2023") == "2023-01-01T00:00:00+00:00"
    assert prov.pdf_date("garbage") is None and prov.pdf_date(None) is None
    h = prov.http_info({"Last-Modified": "Tue, 15 Jul 2025 09:12:00 GMT", "ETag": '"abc"', "Content-Length": "2048", "Content-Type": "application/pdf"})
    assert h == {"last_modified": "2025-07-15T09:12:00+00:00", "etag": '"abc"', "content_type": "application/pdf", "content_length": 2048}


def test_provenance_record_keeps_only_the_file_name_of_local_paths():
    meta = {"title": "BRSR FY2025-26", "author": "Someone", "producer": "Adobe PDF Library 17.0", "creationDate": "D:20260601120000Z", "format": "PDF 1.7"}
    local = prov.build(data=b"%PDF-1.7 x", metadata=meta, page_count=12, report={},
                       local_path=r"C:\Users\someone\Desktop\GreenOrb\Backend\downloaded_reports\tata_2026.pdf")
    assert local["source"] == {"kind": "local", "file_name": "tata_2026.pdf", "folder": "downloaded_reports"}
    assert local["pdf"]["title"] == "BRSR FY2025-26" and local["pdf"]["pages"] == 12 and local["pdf"]["created"].startswith("2026-06-01")
    assert len(local["file"]["sha256"]) == 64 and local["file"]["size"] == 10
    web = prov.build(data=b"%PDF", metadata={}, page_count=1, report={}, source_url="https://www.tatasteel.com/media/25901/brsr.pdf",
                     final_url="https://cdn.tatasteel.com/brsr.pdf", http={"etag": "x"})
    assert web["source"]["host"] == "www.tatasteel.com" and web["source"]["final_host"] == "cdn.tatasteel.com"
    assert web["source"]["http"] == {"etag": "x"} and "fetched_at" in web["source"]
