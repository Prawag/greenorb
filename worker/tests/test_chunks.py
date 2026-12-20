from greenorb_worker.chunks import Chunk, select_chunks

ESG = "Total Scope 1 emissions were 8,56,434 tCO2e and energy consumption 12,34,567 GJ; water withdrawal and waste generated are assured. "
PLAIN = "The board met six times during the year and reviewed the financial statements of the company in detail. "


def doc():
    chunks = []
    for page in range(1, 41):
        text = (ESG if page in (5, 6, 7, 20, 21) else PLAIN) * 8
        chunks += [Chunk(page, 0, text), Chunk(page, 1, text)]
    chunks.append(Chunk(30, 0, PLAIN * 8 + "One line mentions carbon."))  # a passing mention
    return chunks


def test_cited_pages_and_whole_esg_pages_are_kept_within_the_budget():
    chunks = doc()
    page_chars = 2 * len(ESG * 8)
    kept = select_chunks(chunks, {12}, 0, char_budget=2 * len(PLAIN * 8) + 3 * page_chars + 10)
    pages = sorted({c.page for c in kept})
    assert 12 in pages                                   # cited page, although it has no ESG words
    assert len(pages) == 4 and set(pages) - {12} < {5, 6, 7, 20, 21}
    assert all(sum(c.page == p for c in kept) == 2 for p in pages)   # whole pages only
    assert 30 not in pages and 1 not in pages


def test_cited_pages_survive_a_budget_that_is_too_small_and_no_budget_keeps_all():
    chunks = doc()
    assert {c.page for c in select_chunks(chunks, {5, 12}, 0, char_budget=10)} == {5, 12}
    assert select_chunks(chunks, {5}, 0, 0) == chunks
    capped = select_chunks(chunks, {12}, 4, 0)             # the older flat cap still works
    assert len(capped) == 4 and {c.page for c in capped} >= {12}


def test_default_budgets_fit_a_512_mb_database():
    from greenorb_worker.config import Settings
    s = Settings(database_url="x", worker_id="t")
    assert (s.passage_limit, s.passage_char_budget, s.snapshot_bytes, s.snapshot_pages) == (0, 25000, 40_000, 2)
    assert (s.storage_limit_mb, s.storage_reserve_mb) == (512, 64)
