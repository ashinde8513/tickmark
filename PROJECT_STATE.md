# PROJECT STATE — tickmark

Last updated: 2026-12-04

## Current status
- Stdlib Python CLI + HTML report: Beneish M, Altman Z'', Piotroski F, cash conversion and accruals from SEC annual-report XBRL company facts (10-K, 20-F, 40-F; US GAAP and IFRS).
- 46 unit tests (`python3 -m unittest`) plus a page-script syntax check, run in GitHub Actions on every push.
- Hosted any-ticker site: `.github/workflows/publish.yml` runs nightly at 07:00 UTC, downloads SEC `companyfacts.zip`, runs `python -m tickmark.bulk`, deploys to GitHub Pages (build type: workflow): https://ashinde8513.github.io/tickmark/
- First full build (2026-12-04): 4,790 companies / 5,807 tickers scored in 58 s, 220 MB RSS, 30 MB site. Skipped 2,175: under two 10-K years, IFRS foreign filers, funds. Refuses to publish under 3,000 companies.
- SEC User-Agent comes from repo variable `TICKMARK_UA` (studio address, approved by Arya 2026-12-04).
- Listed on resonance-ventures.com under "What we're building".

## Known limits
- Beneish DEPI uses total D&A (cash-flow tag), not depreciation alone.
- Per-year "latest filing wins" can pair an older comparative with a newer restatement for years before the latest pair.
- XOM now maps to a newly registered holding-company CIK with under two 10-K years; it is skipped with a clear error.

## Exact next step
- Check the nightly run's log once a week: `gh run list -R ashinde8513/tickmark -w publish`.
- Coverage gaps left: IFRS filers that present expenses by nature have no cost of sales, so GMI is imputed; about 94 IFRS filers tag no `RetainedEarnings`, so they get no Altman Z''. Next candidate: derive retained earnings from equity components.
- US GAAP series still fill year by year in priority order, which can mix differently-scoped tags across years (for example `AccountsReceivableNetCurrent` and `ReceivablesNetCurrent`). IFRS series lock one tag. Measure before changing US GAAP: a coverage-first lock moved 27 company levels and dropped 33 M-scores on the 2026-12-04 build.
- Upstream gap to watch: SEC's `companyfacts.zip` (2026-12-04) carries no `ifrs-full` facts from annual reports filed after mid-April 2026, so about 175 IFRS filers show their prior year with an "older data" note. Nothing to fix here; re-check with the nightly build.

## Recent sessions
<!-- SESSIONS:newest-first -->
### 2026-12-04 — Claude — IFRS and foreign filers
- `analyze.py`: `IFRS` tag map, 20-F/40-F accepted, one reporting currency per company, newest taxonomy wins, cash conversion blank near break-even, liabilities = assets - equity fallback. Page shows currency and form. Coverage 4,790 -> about 5,980 companies. Publish guards tightened (4,000 companies minimum, 300 IFRS minimum, 30% skip maximum).
- Review fixes: reporting currency = unit of the newest annual fact (handles a currency change), form = newest filing's form, a taxonomy needs two years to win, IFRS line items lock one tag, cash conversion blank above 10x, "older data" note on the page.
### 2026-12-04 — Claude — Hosted any-ticker version
- Added `tickmark/bulk.py`, nightly Pages workflow (actions pinned to SHAs), remote mode in the page (index search, on-demand fetch, skeleton, race guard), growth caveat on Beneish flags; removed static `docs/` demo. 14 tests + JS syntax check in CI.
### 2026-12-04 — Claude — Initial build and publish
- Built engine, report, tests; independent review fixes applied; public repo + Pages demo.
