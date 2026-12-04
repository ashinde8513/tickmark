# PROJECT STATE — tickmark

Last updated: 2026-12-04

## Current status
- Stdlib Python CLI + HTML report: Beneish M, Altman Z'', Piotroski F, cash conversion and accruals from SEC 10-K XBRL company facts.
- 12 unit tests (`python3 -m unittest`), run in GitHub Actions on every push.
- Demo (24 companies) served by GitHub Pages from `docs/`: https://ashinde8513.github.io/tickmark/
- Listed on resonance-ventures.com under "What we're building".

## Known limits
- Beneish DEPI uses total D&A (cash-flow tag), not depreciation alone.
- Per-year "latest filing wins" can pair an older comparative with a newer restatement for years before the latest pair.
- XOM now maps to a newly registered holding-company CIK with under two 10-K years; it is skipped with a clear error.

## Exact next step
- Hosted "any ticker" mode: a small server (e.g. Cloudflare Worker) that proxies SEC company facts with a contact User-Agent, so the page can analyze tickers not in the demo. Needs Arya's approval for the hosting account and spend.

## Recent sessions
<!-- SESSIONS:newest-first -->
### 2026-12-04 — Claude — Initial build and publish
- Built engine, report, tests; independent review fixes applied; public repo + Pages demo.
