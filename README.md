# Tickmark

An earnings-quality screen for any company that files annual reports with the SEC, built on the company's own 10-K, 20-F or 40-F data from SEC EDGAR. US and foreign filers, US GAAP and IFRS.
Give it tickers; it returns a one-page working paper with:

- **Beneish M-score**: the eight-ratio model from Beneish's 1999 study (cut-off -1.78), with each index plotted against the study's averages for its flagged sample and its comparison sample.
- **Altman Z''**: bankruptcy risk, book-equity form, so no share price is needed.
- **Piotroski F-score**: nine pass-or-fail checks on profitability, leverage, liquidity and efficiency.
- **Cash conversion and Sloan accruals**: whether reported profit shows up as operating cash.
- **Working-capital drift**: days sales outstanding, inventory and payables over six years.
- Plain-English findings, each marked with an auditor's tickmark: red, look closer, or clean.

Stdlib-only Python 3.10+. No API keys, no accounts.

**Live:** [ashinde8513.github.io/tickmark](https://ashinde8513.github.io/tickmark/) screens about 6,000 companies: US filers plus foreign ones such as SAP, Toyota and TSMC. It is rebuilt every night from SEC's bulk data.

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

## How the numbers are built

- Only annual-report facts are used: 10-K, 20-F and 40-F, with amendments. Flow items must cover 350 to 380 days, so quarterly figures inside an annual filing are ignored.
- When a year is reported more than once, the latest filing wins, so restatements replace originals.
- Each line item tries several us-gaap tags in priority order, year by year, because filers switch tags (ASC 606 revenue in 2018 is the common case). Revenue is the exception: when several listed revenue tags report the same year, the largest is taken as the income-statement total, because a filer can tag a smaller line with a higher-priority tag. Two exceptions: when two tags differ by exactly 1,000 or 1,000,000 times (a units slip) the year has no revenue, because nothing says which side is right, and revenue gross of excise taxes gives way to the net figure when the filing tags the excise and gross minus excise equals another revenue tag, so tobacco and spirits makers stay net of excise. SG&A is rebuilt from selling plus G&A when only those are tagged. Operating income falls back to pre-tax income.
- Two years are compared only when their fiscal years end 350 to 380 days apart, and, line by line, when both years come from the same tag, or when one of the two tags also reports the other year within 25% of the figure used there. A line that fails is left out of every year-over-year ratio and the page names it.
- Not scored across a break: when revenue is missing, zero or negative in either of two adjacent years, changes more than ten times between them, or comes from two tags that disagree, or when the years do not end 350 to 380 days apart, that year gets no Beneish or Piotroski score and no year-over-year finding, and the page says why.
- A gross margin outside -100% to 100% shows as n/m, and so do the days figures built on cost of revenue. An Altman Z'' below -100 (total assets near zero) shows as "below -100" and keeps its zone.
- Beneish indices with missing inputs are set to a neutral 1.0 and labelled. With more than two missing, no M-score is shown. No M-score either when any index is outside 0.1 to 10 (TATA outside -1 to 1); the page names the index. These bounds are this site's rule, not the study's: an index that far out comes from a figure near zero in one year.
- Foreign filers: IFRS tags (`ifrs-full`) are mapped to the same line items. When a company has both taxonomies, the one with the newest fiscal year wins (Toyota and Sony moved from US GAAP to IFRS).
- Each company is read in one reporting currency, the unit its annual facts use most, so a US-dollar convenience column beside yen never mixes into the ratios. Amounts are shown in that currency.
- Cash conversion is left blank when it would exceed 10x, which happens when net income is near zero and the ratio stops meaning anything.
- Under IFRS, where fallback tags differ in scope (receivables, debt, payables, PP&E, depreciation, operating profit, net profit, share count), a company's series uses one tag: the first that covers the two newest years. Years without it stay blank rather than mixing two definitions.
- Companies that report no current assets and no cost of revenue (banks, insurers, some holding companies) get a caveat instead of scores.

## Limits

Screens tell you which filing to read and where to look. They are not verdicts and not investment advice.
XBRL tags vary by filer; check the filing before relying on any single figure.
SEC's bulk data can lag a filer's newest annual report. As of December 2026 it has no figures from IFRS annual reports filed after mid-April 2026 (about 175 companies, TSMC, Toyota and Sony among them). The page says so when a company's latest year in the data is more than about 16 months old.

## Layout

- `tickmark/sec.py`: ticker lookup and company facts, with a disk cache.
- `tickmark/analyze.py`: extraction, the four models, and findings.
- `tickmark/template.html`: the report page. The CLI fills in the data.
- `tests/`: unit tests for extraction, each model, findings and HTML escaping.
- `tickmark/bulk.py`: scores every filer in SEC's nightly `companyfacts.zip` into a static site (one JSON file per company plus a ticker index).
- `.github/workflows/publish.yml`: runs `bulk.py` at 07:00 UTC daily and deploys to GitHub Pages. Needs the repo variable `TICKMARK_UA`.

A [Resonance Ventures](https://resonance-ventures.com) project. MIT licensed.
