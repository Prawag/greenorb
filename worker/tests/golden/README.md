# Golden corpus

Regression cases for the deterministic table reader. Each `*.json` holds the words of a few report
pages and the values a person confirmed on them; no PDFs are stored.

- `python -m greenorb_worker eval` prints precision and recall. `pytest` runs every case.
- `status: "pass"` cases must match exactly. `status: "known_gap"` cases document a miss; when a
  change fixes one, the test fails until its status is set to `pass`.
- Add a real report: `python -m greenorb_worker dump report.pdf --pages 41-44`, fill in `expected`
  from the printed pages, and move the file here. `expected` must list every value of each metric it names.
- The files whose `source` starts with "synthetic" are written by `make_cases.py`; edit that script, not the JSON.

The corpus starts with 11 synthetic layouts. Real BRSR and GRI pages should be added from the local
report archive, where the PDFs are.
