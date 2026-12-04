# Tickmark

An earnings-quality screen for any US public company, built on the company's own 10-K data from SEC EDGAR.
Give it tickers; it returns a one-page working paper with:

- **Beneish M-score**: the eight-ratio model that flags earnings manipulators (threshold -1.78), with each index plotted against the 1999 study's manipulator and non-manipulator averages.
- **Altman Z''**: bankruptcy risk, book-equity form, so no share price is needed.
- **Piotroski F-score**: nine pass-or-fail checks on profitability, leverage, liquidity and efficiency.
- **Cash conversion and Sloan accruals**: whether reported profit shows up as operating cash.
- **Working-capital drift**: days sales outstanding, inventory and payables over six years.
- Plain-English findings, each marked with an auditor's tickmark: red, look closer, or clean.

Stdlib-only Python 3.10+. No API keys, no accounts.

**Live:** [ashinde8513.github.io/tickmark](https://ashinde8513.github.io/tickmark/) screens any US company that files 10-Ks with the SEC. It is rebuilt every night from SEC's bulk data.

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

- Only 10-K and 10-K/A facts are used. Flow items must cover 350 to 380 days, so quarterly figures inside an annual filing are ignored.
- When a year is reported more than once, the latest filing wins, so restatements replace originals.
- Each line item tries several us-gaap tags in priority order, year by year, because filers switch tags (ASC 606 revenue in 2018 is the common case). SG&A is rebuilt from selling plus G&A when only those are tagged. Operating income falls back to pre-tax income.
- Beneish indices with missing inputs are set to a neutral 1.0 and labelled. With more than two missing, no M-score is shown.
- Banks and insurers (no current assets and no cost of revenue) get a caveat instead of scores.

## Limits

Screens tell you which filing to read and where to look. They are not verdicts and not investment advice.
XBRL tags vary by filer; check the filing before relying on any single figure.

## Layout

- `tickmark/sec.py`: ticker lookup and company facts, with a disk cache.
- `tickmark/analyze.py`: extraction, the four models, and findings.
- `tickmark/template.html`: the report page. The CLI fills in the data.
- `tests/`: unit tests for extraction, each model, findings and HTML escaping.
- `tickmark/bulk.py`: scores every filer in SEC's nightly `companyfacts.zip` into a static site (one JSON file per company plus a ticker index).
- `.github/workflows/publish.yml`: runs `bulk.py` at 07:00 UTC daily and deploys to GitHub Pages. Needs the repo variable `TICKMARK_UA`.

A [Resonance Ventures](https://resonance-ventures.com) project. MIT licensed.
