"""Score every SEC filer that has a ticker, from SEC's nightly bulk file, into a static site.

python3 -m tickmark.bulk companyfacts.zip company_tickers.json site/

Writes site/index.html, site/data/index.json ([ticker, name, cik, level] per ticker, SEC's
ordering) and site/data/<cik>.json per company. The page fetches those on demand.
"""
import json
import sys
import zipfile
from datetime import date
from pathlib import Path

from .__main__ import render
from .analyze import analyze

# Chips on the page; they still load from data/ like any other ticker.
FEATURED = ["AAPL", "MSFT", "NVDA", "AMZN", "GOOGL", "META", "TSLA", "COST", "WMT", "KO", "NKE", "BA",
            "INTC", "DIS", "F", "LULU", "PTON", "CVNA", "SMCI", "PLUG", "BYND", "GME", "MRNA", "JPM"]
MIN_COMPANIES = 4000  # fewer means SEC's file or our parser broke: fail rather than publish a gutted site
MAX_SKIP = 0.30  # 2026-12-04 baseline is 14% skipped (new listings, funds, filers with no XBRL financials)


def level(c):
    levels = {f["level"] for f in c["flags"]}
    return "red" if "red" in levels else "amber" if "amber" in levels else "green" if levels else "none"


def build(zip_path, tickers_path, out, min_companies=MIN_COMPANIES):
    out = Path(out)
    (out / "data").mkdir(parents=True, exist_ok=True)
    tickers = {}  # cik -> [tickers], SEC lists bigger companies first
    order = []
    for row in json.loads(Path(tickers_path).read_text()).values():
        cik = int(row["cik_str"])
        if cik not in tickers:
            tickers[cik] = []
        tickers[cik].append((row["ticker"], row["title"]))
        order.append((row["ticker"], cik))
    done, skipped, odd = {}, 0, 0
    with zipfile.ZipFile(zip_path) as z:
        for name in z.namelist():
            if not name.startswith("CIK") or not name.endswith(".json") or not name[3:-5].isdigit():
                continue
            cik = int(name[3:-5])
            if cik not in tickers:
                continue
            try:
                facts = json.loads(z.read(name))
                c = analyze(tickers[cik][0][0], cik, tickers[cik][0][1], facts)
            except Exception as e:  # thin or odd filers: leave them out of the index
                skipped += 1
                if not isinstance(e, ValueError) and odd < 5:  # ValueError = too few annual-report years, expected
                    odd += 1
                    print(f"  unexpected error on CIK {cik}: {e!r}", file=sys.stderr)
                continue
            (out / "data" / f"{cik}.json").write_text(json.dumps(c, separators=(",", ":")))
            done[cik] = (c["name"], level(c))
    if len(done) < min_companies or skipped > MAX_SKIP * (len(done) + skipped):
        sys.exit(f"only {len(done)} companies scored (skipped {skipped}); refusing to publish")
    index = [[t, done[cik][0], cik, done[cik][1]] for t, cik in order if cik in done]
    (out / "data" / "index.json").write_text(json.dumps(index, separators=(",", ":")))
    have = {t: lv for t, _, _, lv in index}
    featured = [[t, have[t]] for t in FEATURED if t in have]
    (out / "index.html").write_text(render([], remote={"data": "data/", "featured": featured}))
    (out / ".nojekyll").touch()
    print(f"{date.today()}: scored {len(done)} companies, {len(index)} tickers, skipped {skipped}", file=sys.stderr)


if __name__ == "__main__":
    if len(sys.argv) != 4:
        sys.exit(__doc__)
    build(*sys.argv[1:])
