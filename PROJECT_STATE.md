# PROJECT STATE — tickmark

Last updated: 2026-12-09

## Current status
- Stdlib Python CLI + HTML report: Beneish M, Altman Z'', Piotroski F, cash conversion and accruals from SEC annual-report XBRL company facts (10-K, 20-F, 40-F; US GAAP and IFRS).
- 57 unit tests (`python3 -m unittest`) plus a page-script syntax check, run in GitHub Actions on every push.
- Hosted any-ticker site: `.github/workflows/publish.yml` runs nightly at 07:00 UTC, downloads SEC `companyfacts.zip`, runs `python -m tickmark.bulk`, deploys to GitHub Pages (build type: workflow): https://ashinde8513.github.io/tickmark/
- First full build (2026-12-04): 4,790 companies / 5,807 tickers scored in 58 s, 220 MB RSS, 30 MB site. Skipped 2,175: under two 10-K years, IFRS foreign filers, funds. Refuses to publish under 3,000 companies.
- SEC User-Agent comes from repo variable `TICKMARK_UA` (studio address, approved by Arya 2026-12-04).
- Listed on resonance-ventures.com under "What we're building".
- Revenue fix (2026-12-08): revenue is chosen per year by the filing's own arithmetic, and a year is not scored against the year before across a break. The same change removed the "figures under review" notice that `main` carried from c7f550c and put one narrower line in its place ("Some figures can be off": partial cost of revenue, restated years).

## Known limits
- Beneish DEPI uses total D&A (cash-flow tag), not depreciation alone.
- Per-year "latest filing wins" can pair an older comparative with a newer restatement for years before the latest pair.
- XOM now maps to a newly registered holding-company CIK with under two 10-K years; it is skipped with a clear error.
- Revenue, counted on the 2026-12-04 bulk file (README "Limits" has the full list): 560 non-financial companies show none in the latest year (none reported, a tag not read, or a period that is not a year); 68 pages name a second revenue figure; a partial cost of revenue tag is not detected.
- Not reviewed against the papers: the model constants. Not checked: the figures on tonight's SEC file, real Safari, a screen reader.

## Exact next step
- Next build, local branch `feat/screener-foreign-altman`: a page per company, search, rankings. Merge this fix into it first and show the two-totals note on its static company pages.
- Candidates after that: read `RevenueFromSaleOfGoods` and `RevenueAndOperatingIncome` under IFRS (Novartis, Sanofi, argenx show no revenue today); pick the cost of revenue tag by the same arithmetic test as revenue.
- Check the nightly run's log once a week: `gh run list -R ashinde8513/tickmark -w publish`.
- Coverage gaps left: IFRS filers that present expenses by nature have no cost of sales, so GMI is imputed; about 94 IFRS filers tag no `RetainedEarnings`, so they get no Altman Z''. Next candidate: derive retained earnings from equity components.
- US GAAP series still fill year by year in priority order, which can mix differently-scoped tags across years (for example `AccountsReceivableNetCurrent` and `ReceivablesNetCurrent`). IFRS series lock one tag. Measure before changing US GAAP: a coverage-first lock moved 27 company levels and dropped 33 M-scores on the 2026-12-04 build.
- Upstream gap to watch: SEC's `companyfacts.zip` (2026-12-04) carries no `ifrs-full` facts from annual reports filed after mid-April 2026, so about 175 IFRS filers show their prior year with an "older data" note. Nothing to fix here; re-check with the nightly build.

## Recent sessions
<!-- SESSIONS:newest-first -->
### 2026-12-09 — Claude — Revenue fix published
- The revenue fix is on `main` as 7f4b585 (pull request 4, "Fix revenue read from the wrong tag and scores across a revenue break"). The `publish` run it started, 48247198099, succeeded: 5,974 companies scored, 571 of them on IFRS.
- Recount on SEC's bulk file of 2026-12-09, old rules against new, 5,977 companies: the five figures measured on the 2026-12-04 file came out the same (583 to 412, 131 to 1, 149 pages, 280 companies, 62 levels). The 280 counts a latest-year revenue change of more than 0.5% or a figure that appears or disappears. An exact comparison gives 308. The README "Limits" counts (309, 560, 32, 68, 141) are unchanged too.
- Ten companies' latest revenue falls by more than 2% under the new rules. Each traces to the excise step, the arithmetic step or the tag order, and most were not checked against the filing. Two companies lose their latest-year revenue to the units-slip step.
- Live pages read in the Chromium and WebKit engines after the run: the one-line note sits at the top, JinkoSolar shows -1.25 (FY2022) and -0.75 (FY2025), American Tower shows $10.6B, Chevron names its second figure and Casey's has a page. The data files for those four companies are byte-identical to a local build of the same SEC file.

### 2026-12-08 — Claude — Revenue fix
- Fault: for 208 companies some year's revenue came from a partial tag, and 96 of 583 red M-scores were carried by one index (JinkoSolar showed 200.66 and 140.81).
- `analyze.py`: revenue chosen per year in five steps (units slip, gross of excise, the filing's own arithmetic, parts under half, total-revenue tag first); two years compared on a line only when one tag gives both within 2%; no Beneish or Piotroski score across a break; a year with no revenue is not a break; impossible ratios show n/m. Page: neutral wording, reasons shown, a note when a filing tags a second revenue figure, "Known limits" in the footer, the "figures under review" notice replaced by one line on the two faults a page cannot show.
- Measured on the 2026-12-04 bulk file, old rules against new, 5,977 companies: red Beneish findings 583 to 412; latest M-scores above 10 in size 131 to 1; 149 pages lose red or amber findings that rested on a comparison across a break; latest-year revenue changes for 280 companies; 62 page levels change (59 less severe, 3 more).
- Independent re-review (code, 36 mutants, 54 real companies; no full-file recount): publish after two text fixes, both made here. The note no longer calls the second revenue figure a total (Berkshire Hathaway and Pfizer tag contract revenue, a part). Chevron is worse than before the fix: its total-revenue tag includes other income ($189.0B against sales of $184.4B), and the page names both. Ten of 36 mutants survived on 6a0c893, three in page text and seven in `analyze.py`. Tests added since catch the page-text ones and four of the seven (a million-times units slip, which tie wins, the tie tolerance, the 2% note threshold). Still untested: a negative excise, a tie through a second cost tag, IFRS tag order.
- A first version of the excise step dropped both of two equal revenue tags beside a small tagged excise, and 13 companies (Casey's, Helmerich & Payne) fell off the build. The full-data comparison caught it; fixed with two tests.
### 2026-12-04 — Claude — IFRS and foreign filers
- `analyze.py`: `IFRS` tag map, 20-F/40-F accepted, one reporting currency per company, newest taxonomy wins, cash conversion blank near break-even, liabilities = assets - equity fallback. Page shows currency and form. Coverage 4,790 -> about 5,980 companies. Publish guards tightened (4,000 companies minimum, 300 IFRS minimum, 30% skip maximum).
- Review fixes: reporting currency = unit of the newest annual fact (handles a currency change), form = newest filing's form, a taxonomy needs two years to win, IFRS line items lock one tag, cash conversion blank above 10x, "older data" note on the page.
