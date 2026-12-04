# Tickmark

An earnings-quality screen for any company that files annual reports with the SEC, built on the company's own 10-K, 20-F or 40-F data from SEC EDGAR. US and foreign filers, US GAAP and IFRS.
Give it tickers; it returns a one-page working paper with:

- **Beneish M-score**: the eight-ratio model that flags earnings manipulators (threshold -1.78), with each index plotted against the 1999 study's manipulator and non-manipulator averages.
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
- Each line item tries several us-gaap tags in priority order, year by year, because filers switch tags (ASC 606 revenue in 2018 is the common case). SG&A is rebuilt from selling plus G&A when only those are tagged. Operating income falls back to pre-tax income.
- Beneish indices with missing inputs are set to a neutral 1.0 and labelled. With more than two missing, no M-score is shown.
- Foreign filers: IFRS tags (`ifrs-full`) are mapped to the same line items. When a company has both taxonomies, the one with the newest fiscal year wins (Toyota and Sony moved from US GAAP to IFRS).
- Each company is read in one reporting currency, the unit its annual facts use most, so a US-dollar convenience column beside yen never mixes into the ratios. Amounts are shown in that currency.
- Cash conversion is left blank when it would exceed 10x, which happens when net income is near zero and the ratio stops meaning anything.
- Under IFRS, where fallback tags differ in scope (receivables, debt, payables, PP&E, depreciation, operating profit, net profit, share count), a company's series uses one tag: the first that covers the two newest years. Years without it stay blank rather than mixing two definitions.
- Banks and insurers (no current assets and no cost of revenue) get a caveat instead of scores.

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
