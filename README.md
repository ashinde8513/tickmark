# Tickmark

An earnings-quality screen for any company that files annual reports with the SEC, built on the company's own 10-K, 20-F or 40-F data from SEC EDGAR. US and foreign filers, US GAAP and IFRS.
Give it tickers; it returns a one-page working paper with:

- **Beneish M-score**: the eight-ratio model from Beneish's 1999 study (cut-off -1.78), with each index plotted against the study's averages for its flagged sample and its comparison sample.
- **Altman Z''**: financial-distress score, book-equity form, so no share price is needed.
- **Piotroski F-score**: nine pass-or-fail checks on profitability, leverage, liquidity and efficiency.
- **Cash conversion and Sloan accruals**: whether reported profit shows up as operating cash.
- **Working-capital drift**: days sales outstanding, inventory and payables over six years.
- Plain-English findings, each marked with an auditor's tickmark: red, look closer, or no flag.

Stdlib-only Python 3.10+. No API keys, no accounts.

**Live:** [ashinde8513.github.io/tickmark](https://ashinde8513.github.io/tickmark/) screens about 5,960 companies (572 on IFRS in a local build on 2026-12-07 from SEC's 2026-12-04 bulk file): US filers plus foreign ones such as SAP, Toyota and TSMC. It is rebuilt every night from SEC's bulk data.

The hosted site has:

- **A page per company** at `c/<ticker>/` (for example `c/aapl/`, `c/brk-b/`): scores, findings, a plain-language reading and six years of figures, readable without JavaScript, with its own title, description, canonical link, Open Graph tags and JSON-LD. Other common-share tickers SEC lists under the same filer (GOOG beside GOOGL) redirect to one canonical page. Preferred shares, warrants, units and rights get no page, but search finds the filer's page by them; a filer SEC lists only under such tickers is left out. Revenue, net income, operating cash flow and total assets link to the filing's index page on EDGAR: the address is built from EDGAR's address pattern and the accession number in SEC's data, and the links are not fetched or checked at build time.
- **Rankings** under `screens/`: scored companies by Beneish M, Altman Z'', Piotroski F, cash conversion or accruals, sortable and filterable in the browser. Left out: companies with no current assets and no cost of revenue, data more than two years old, or a latest year that is not scored (a break). A company with no revenue under the tags read is not a break: it is ranked on the scores it has, with no Beneish M-score.
- **A method page** at `method/`: each model's formula, thresholds, why it misfires, and who is not scored.
- **Search** by company name or ticker on every page, keyboard accessible.
- `sitemap.xml`, `robots.txt` and `404.html`.
- A Content-Security-Policy meta tag on every page: scripts only from the site's own `site.js`, plus the home page's two inline scripts by SHA-256 hash; inline styles are allowed because the pages use style attributes.

A model flag is not an accusation and is not investment advice. Models misfire.

## Run it

```bash
export TICKMARK_UA="Your Name you@example.com"   # SEC requires a contact in the User-Agent
python3 -m tickmark SMCI AAPL PTON --out report.html
python3 -m tickmark NVDA --json                     # raw figures and scores
python3 -m unittest                                 # tests
```

Build the whole hosted site locally the same way the nightly job does:

```bash
curl -H "User-Agent: $TICKMARK_UA" -o companyfacts.zip https://www.sec.gov/Archives/edgar/daily-index/xbrl/companyfacts.zip
curl -H "User-Agent: $TICKMARK_UA" -o tickers.json https://www.sec.gov/files/company_tickers.json
python3 -m tickmark.bulk companyfacts.zip tickers.json site
```

CLI responses are cached for a day in `~/.cache/tickmark` (override with `TICKMARK_CACHE`).

## Open data

Every figure is free to reuse, as CSV:

- All companies, one row each: `https://ashinde8513.github.io/tickmark/data/summary.csv`
  Columns: `ticker, cik, name, page_url, csv_url, taxonomy, form, currency, fiscal_year_end, flag_level, red_flags, amber_flags, beneish_m, altman_z, piotroski_f, cash_conversion, accruals_to_assets, revenue, net_income, no_current_assets_or_cost_of_revenue, data_over_two_years_old, revenue_other_total`
- One company, one row per fiscal year: `https://ashinde8513.github.io/tickmark/csv/<ticker>.csv` (lower case, `.` and other punctuation become `-`: `brk-b.csv`)
  Columns: `fiscal_year_end, currency, revenue, net_income, operating_cash_flow, total_assets, revenue_growth, gross_margin, cash_conversion, accruals_to_assets, days_sales_outstanding, days_inventory, days_payables, beneish_m, altman_z, piotroski_f, revenue_filing_accession, revenue_other_total`

Column names are stable: new columns are only added at the end. `revenue_other_total` is a second revenue figure the filing tags for that year under another tag, more than 2% away from `revenue`, when the filing's own arithmetic does not settle which one is the income-statement total. It can be a part of revenue or another total; blank otherwise. Ratios are decimals (0.25 is 25%); amounts are in the company's reporting currency (`currency` column); blank means not reported or not computable. Text that starts with `=`, `+`, `-` or `@` gets a leading `'` so a spreadsheet will not run it.

**Google Sheets:** in any cell, `=IMPORTDATA("https://ashinde8513.github.io/tickmark/data/summary.csv")`. For one company, use its CSV address instead. Sheets refreshes it about once an hour.

**Excel (Power Query):** Data > Get Data > From Other Sources > From Web, paste the CSV address, then Load. Data > Refresh All pulls the latest nightly build.

The ranking pages read `screens/screens.json` (compact rows: slug, ticker, name, flag level, fiscal year end, M, Z'', F, cash conversion, accruals) and each company's full figures are in `data/<cik>.json`. Those two are internal formats and may change; the CSVs will not.

## How the numbers are built

- Only annual-report facts are used: 10-K, 20-F and 40-F, with amendments. Flow items must cover 350 to 380 days, so quarterly figures inside an annual filing are ignored.
- When a year is reported more than once, the latest filing wins, so restatements replace originals.
- Each line item tries several us-gaap tags in priority order, year by year, because filers switch tags (ASC 606 revenue in 2018 is the common case). SG&A is rebuilt from selling plus G&A when only those are tagged. Operating income falls back to pre-tax income.
- Revenue is read with more care, because a filing can tag several revenue figures for one year and they are not always the same number. In order:
  1. Two tags that differ by exactly 1,000 or 1,000,000 times (within 0.5%) form a pair. Each pair is tested on its own, and the filing's own data must name one figure to set aside. Totals: when exactly one of the two ties to the arithmetic in step 3, the other is set aside; when this test alone decides, it may not keep a figure under 0.001 of the year's total assets, or over 100 times them, beside one inside that range, because a whole income statement tagged 1,000 times apart from the balance sheet still ties to itself. Years: take the nearest other year, earlier or later, where the two tags agree within 2%; when exactly one of them moved more than ten times against its own figure for that year, it is set aside. If neither test names a figure, if they name different ones, or if both figures of a pair are set aside by other pairs, the year gets no revenue. The page names the figure set aside and the test that set it aside.
  2. A figure gross of excise taxes is dropped when the filing tags the excise, the excise is more than 2% of the net figure, and gross minus excise equals another revenue tag, so tobacco and beer makers stay net of excise.
  3. The figure that ties to the filing's own arithmetic is the total: revenue minus a tagged cost of revenue equals the tagged gross profit, or revenue minus the tagged total costs (or total operating expenses) equals the tagged operating income. Such a tie does not count when its cost and its profit are both rounded at least 100 times more coarsely than the year's level: the middle of the year's net income, pre-tax income and operating cash flow, counted in trailing zeros (the coarser of the two when only two are tagged, and a figure of exactly 0 left out). Mitsubishi UFJ tags a net revenue, costs and operating income rounded to 0.1 billion yen beside a pre-tax income tagged to the million, and that operating income does not lead to the pre-tax income. When no tie counts, the figure for which revenue minus the tagged total costs plus the tagged nonoperating income equals the tagged pre-tax income, within 0.05%, is the total (Ares Management tags no operating income).
  4. Failing that, a tag under half of the largest is a part of the total and is dropped (a filer can put a small line under a total-revenue tag).
  5. Of the rest, the total-revenue tag (`Revenues`, or `Revenue` under IFRS) comes before revenue from contracts with customers, which leaves out lease, interest and hedging lines and can sit a little above or below the total.

  When step 5 decides and the other figure differs by more than 2%, the page names both figures under the numbers table, because the filing's tags do not settle which one is the income-statement total. The second figure can be a part of revenue (revenue from contracts beside a larger total) or a total that leaves out other income.
- Two years are compared only when their fiscal years end 350 to 380 days apart, and, line by line, when one tag gives both figures: both years come from the same tag, or one of the two tags also reports the other year within 2% of the figure used there. A line that fails is left out of every year-over-year ratio and the page names it.
- Not scored across a break: when revenue is zero or negative in either of two adjacent years, changes more than ten times between them, or comes from two tags that disagree, or when the years do not end 350 to 380 days apart, that year gets no Beneish or Piotroski score and no year-over-year finding, and the page says why.
- A year with no revenue under the tags read is not a break, and neither is the year after it, even when that year's revenue is zero. It gets no M-score and the page says why; the checks that need no revenue still run.
- A gross margin outside -100% to 100% shows as n/m, and so do the days figures built on cost of revenue. An Altman Z'' below -100 (total assets near zero) shows as "below -100" and keeps its zone.
- Beneish indices with missing inputs are set to a neutral 1.0 and labelled. With more than two missing, no M-score is shown. No M-score either when any index is outside 0.1 to 10 (TATA outside -1 to 1); the page names the index. These bounds are this site's rule, not the study's: an index that far out comes from a figure near zero in one year.
- Foreign filers: IFRS tags (`ifrs-full`) are mapped to the same line items. When a company has both taxonomies, the one with the newest fiscal year wins (Toyota and Sony moved from US GAAP to IFRS).
- Each company is read in one reporting currency, the unit its annual facts use most, so a US-dollar convenience column beside yen never mixes into the ratios. Amounts are shown in that currency.
- Cash conversion is left blank when it would exceed 10x, which happens when net income is near zero and the ratio stops meaning anything.
- Under IFRS, where fallback tags differ in scope (receivables, debt, payables, PP&E, depreciation, operating profit, net profit, share count), a company's series uses one tag: the first that covers the two newest years. Years without it stay blank rather than mixing two definitions.
- Companies that report no current assets and no cost of revenue (banks, insurers, some holding companies) get a caveat instead of scores.
- A company whose latest annual figures end more than two years before the build gets no findings and no place in the rankings; its page says where SEC's data stops.
- Altman Z'' needs retained earnings. Filers that tag none (some IFRS filers) get no Z'' for those years; the figure is never derived from other equity lines.

## Limits

Screens tell you which filing to read and where to look. A model flag is not an accusation and is not investment advice; models misfire.
Search engines read `robots.txt` only at a domain's root, so the copy at `/tickmark/robots.txt` is a pointer for people; submit `sitemap.xml` in Google Search Console instead.
XBRL tags vary by filer; check the filing before relying on any single figure.
SEC's bulk data can lag a filer's newest annual report. As of December 2026 it has no figures from IFRS annual reports filed after mid-April 2026 (about 175 companies, TSMC, Toyota and Sony among them). The page says so when a company's latest year in the data is more than about 16 months old.

A company is marked stale when its latest annual figures in SEC's XBRL data end more than two years (730 days) before the nightly build: a fiscal year that ended on 31 December 2024 with nothing newer is marked stale from the build of 1 January 2027. Many foreign filers land there each January, because SEC's company-facts file lags their 20-F and 40-F filings: the newer report can be on EDGAR while the file still stops a year earlier. Their pages show the figures and where the data stops, with no findings and no place in the rankings. The build refuses to publish when fewer than 3,500 companies are ranked (`MIN_RANKED` in `tickmark/bulk.py`).

Known gaps, counted on SEC's bulk file of 2026-12-09 (5,977 companies):

- **No revenue shown.** 559 companies that the tool does not treat as financial show no revenue in their latest year, and 32 of them have total assets above 1 billion in their reporting currency. Either the company reports none, or it reports revenue under a tag this tool does not read (Novartis and Sanofi use `RevenueFromSaleOfGoods`), or the filing gives the full-year figure a period that is not a year. The checks that need revenue are not run for them. The other checks are.
- **Two revenue figures.** 65 companies tag revenue under two tags more than 2% apart in their latest year (138 in any year), and the filing's own arithmetic does not settle which is the income-statement total. The page uses the first of the two in its read order (the total-revenue tag when the filing has one) and names the other figure under the numbers table. The total-revenue tag can include other income (Chevron: $189.0 billion against sales of $184.4 billion), and the second figure can be a part of revenue (Berkshire Hathaway, Pfizer).
- **Bank revenue.** A bank's revenue here can be its gross total (interest and dividend income plus noninterest income, before interest expense) or its net revenue (after interest expense), depending on which tags the filing uses. When the filing tags both, its arithmetic does not settle which is the total, and the smaller is at least half of the larger, the page names the second figure under the numbers table. Mitsubishi UFJ's page shows the figure tagged `Revenues` beside the net revenue it tags rounded to 0.1 billion yen. `Revenues` is not the larger of the two in every year (FY22: ¥3.9T beside ¥4.0T), so read it as that tag's own figure, not always as a total before interest expense.
- **A part taken as the total.** Step 3 trusts the filing's arithmetic. A filer that tags product revenue, product cost and a gross profit on products alone, beside a larger total, can have product revenue taken as the total. So can a set of revenue, costs and operating income that does not lead to the filing's pre-tax income but is rounded like the rest of the filing: the rounding rule in step 3 catches only a set rounded at least 100 times more coarsely. On the listed companies that rule sets a tie aside in 64 company-years (45 companies). Most of those ties are the filer's own income statement and change nothing; the figure changes only for Mitsubishi UFJ (12 years). Its year to March 2020 is not caught: that year's pre-tax income and operating cash flow happen to end in 7 and 8 zeros. Where a filer tags no gross profit, operating income or pre-tax chain, nothing tests the figure.
- **Years that are not compared.** For 308 companies (all sectors) the latest year is not scored against the year before: revenue is zero or negative (170), revenue changed more than ten times (108), the fiscal years do not end a year apart (26), or no one tag gives both years' revenue (4). The page gives the reason.
- **Two tags 1,000 times apart.** In 10 company-years (4 companies, 2 of them in their latest year) a filing tags two revenue figures for the same year exactly 1,000 times apart. Step 1 settles all 10 from the filing's own data: the totals test alone settles 5 (Tigo Energy: the smaller figure equals cost of revenue plus gross profit), the years test alone 3 (FinVolution: `Revenues` equals contract revenue in 2022 and reads 1,000 times smaller from 2023), and both tests agree on 2. The page names the figure set aside. Across the whole bulk file, 28 of 29 such pair-years are settled and the balance-sheet check changes none of them. Tested on figures from the bulk file with one tag, or a whole income statement, scaled by 1,000: in a year that tags totals to test, none of 49,914 one-tag cases was settled the wrong way, and 188 got no revenue. A whole income statement scaled for one year was settled the wrong way in 454 of 54,684 cases (1,140 without the balance-sheet check), and in 4,363 (16,099 without) when the scaling ran on into later years. With the year's totals left out, so that only the years test can decide, 130 of 56,114 one-tag cases (0.2%) were settled the wrong way.
- **Partial cost of revenue.** A cost of revenue tag can cover only part of the costs, which overstates gross margin (Crown Castle shows 97%). The tool does not detect this.
- **Restated years.** Each year's figures come from the latest filing that reports that year, so an older year can hold restated figures beside a year that was not restated.

## Layout

- `tickmark/sec.py`: ticker lookup and company facts, with a disk cache.
- `tickmark/analyze.py`: extraction, the four models, and findings.
- `tickmark/template.html`: the report page. The CLI fills in the data.
- `tests/`: unit tests for extraction, each model, findings and HTML escaping.
- `tickmark/bulk.py`: scores every filer in SEC's nightly `companyfacts.zip` into a static site (one JSON file per company plus a ticker index).
- `tickmark/site.py`: the static pages (company, rankings, method, 404), sitemap, robots.txt and CSVs. `tickmark/site.js` is the one script they share (search, sortable rankings); their stylesheet is built from `template.html`'s.
- `.github/workflows/publish.yml`: runs `bulk.py` at 07:00 UTC daily and deploys to GitHub Pages. Needs the repo variable `TICKMARK_UA`.

A [Resonance Ventures](https://resonance-ventures.com) project. MIT licensed.
