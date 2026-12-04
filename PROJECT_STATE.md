# PROJECT STATE — tickmark

Last updated: 2026-12-04

## Current status
- Stdlib Python CLI + HTML report: Beneish M, Altman Z'', Piotroski F, cash conversion and accruals from SEC 10-K XBRL company facts.
- 12 unit tests (`python3 -m unittest`), run in GitHub Actions on every push.
- Hosted any-ticker site: `.github/workflows/publish.yml` runs nightly at 07:00 UTC, downloads SEC `companyfacts.zip`, runs `python -m tickmark.bulk`, deploys to GitHub Pages (build type: workflow): https://ashinde8513.github.io/tickmark/
- First full build (2026-12-04): 4,790 companies / 5,807 tickers scored in 58 s, 220 MB RSS, 30 MB site. Skipped 2,175: under two 10-K years, IFRS foreign filers, funds. Refuses to publish under 3,000 companies.
- SEC User-Agent comes from repo variable `TICKMARK_UA` (studio address, approved by Arya 2026-12-04).
- Listed on resonance-ventures.com under "What we're building".

## Known limits
- Beneish DEPI uses total D&A (cash-flow tag), not depreciation alone.
- Per-year "latest filing wins" can pair an older comparative with a newer restatement for years before the latest pair.
- XOM now maps to a newly registered holding-company CIK with under two 10-K years; it is skipped with a clear error.

## Exact next step
- IFRS support: map `ifrs-full` tags (Revenue, ProfitLoss, CashFlowsFromUsedInOperatingActivities, Assets...) in `tickmark/analyze.py` `ITEMS` so 20-F filers (about 120 per 1,500 sampled) get scored.
- Then: check the nightly run's log once a week (`gh run list -R ashinde8513/tickmark -w publish`).

## Recent sessions
<!-- SESSIONS:newest-first -->
### 2026-12-04 — Claude — Hosted any-ticker version
- Added `tickmark/bulk.py`, nightly Pages workflow (actions pinned to SHAs), remote mode in the page (index search, on-demand fetch, skeleton, race guard), growth caveat on Beneish flags; removed static `docs/` demo. 14 tests + JS syntax check in CI.
### 2026-12-04 — Claude — Initial build and publish
- Built engine, report, tests; independent review fixes applied; public repo + Pages demo.
