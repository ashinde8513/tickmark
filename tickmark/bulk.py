"""Score every SEC filer that has a ticker, from SEC's nightly bulk file, into a static site.

python3 -m tickmark.bulk companyfacts.zip company_tickers.json site/

Writes site/index.html (interactive search), site/data/index.json ([ticker, name, cik, level, slug] per ticker, SEC's
ordering; a company's first row adds its other SEC-listed tickers, the ones that get no page, for search), site/data/<cik>.json per company, and through site.py: one static page per company at c/<slug>/, ranking
pages under screens/, method/, open-data CSVs (csv/<slug>.csv, data/summary.csv), sitemap.xml, robots.txt, 404.html.
"""
import json
import re
from collections import Counter
import sys
import zipfile
from datetime import date
from pathlib import Path

from . import site
from .__main__ import render
from .analyze import analyze
from .site import level

# Chips on the page; they still load from data/ like any other ticker.
FEATURED = ["AAPL", "MSFT", "NVDA", "AMZN", "GOOGL", "META", "TSLA", "COST", "WMT", "KO", "NKE", "BA",
            "INTC", "DIS", "F", "LULU", "PTON", "CVNA", "SMCI", "PLUG", "BYND", "GME", "MRNA", "JPM"]
MIN_COMPANIES = 4000  # fewer means SEC's file or our parser broke: fail rather than publish a gutted site
MIN_IFRS = 300  # 574 on 2026-12-04: far fewer means the IFRS mapping broke or SEC renamed the taxonomy
MAX_SKIP = 0.30  # 2026-12-04 baseline is 14% skipped (new listings, funds, filers with no XBRL financials)
MIN_RANKED = 3500  # 4,604 on the 2026-12-09 file; each January more foreign filers go stale, but not a thousand
# Preferred shares, warrants, units and rights: SEC's ticker file lists them under the issuer's CIK, sometimes with no
# common share beside them (SCE-PM is Southern California Edison's preferred, titled "Edison International").
SUFFIX = re.compile(r"[-.](P[A-Z]?|WTS?|WS|W|U|UN|RT?)$")
FIFTH = re.compile(r"^[A-Z]{4}[PONMWUR]$")  # Nasdaq's fifth letter: P, O, N, M preferred; W warrant; U unit; R right


# A break's reason (analyze.series_break and the period rule in metrics) -> its name in the build summary.
BREAKS = {"zero or negative": "revenue zero or negative", "ten times": "revenue changed more than ten times",
          "days earlier": "fiscal years not a year apart", "different XBRL tags": "revenue tags disagree",
          "does not settle which": "revenue tags 1,000 times apart, not settled"}


def common(tickers):
    """The common-share tickers among one CIK's tickers, in SEC's order. A five-letter ticker counts as preferred,
    warrant, unit or right by its fifth letter when that letter is W, U or R, or when another ticker of the same filer
    starts it (BAC beside BACRP) or shares its first four letters (NSARO beside NSARP). shortcut: no exchange listing
    data, so a lone five-letter ticker ending in P, O, N or M with no sibling stays in."""
    sibling = lambda t: any(o != t and (t.startswith(o) or o[:4] == t[:4]) for o in tickers)
    return [t for t in tickers if not SUFFIX.search(t) and not (FIFTH.match(t) and (t[4] in "WUR" or sibling(t)))]


def home(built, base, featured_links, companies):
    """The interactive page, with the head tags, navigation and no-JavaScript links the static pages have."""
    desc = (f"Earnings-quality screens for {companies:,} SEC filers from their annual reports: Beneish M, Altman Z'', "
            "Piotroski F, cash conversion, accruals. Not investment advice.")
    html = render([], remote={"data": "data/", "featured": featured_links})
    tags = site.head("Tickmark: earnings-quality screens for every SEC filer", desc, base, "", built)
    tags = tags[tags.index("<title>"):tags.index('<link rel="stylesheet"')]  # title, description, canonical, OG, Twitter
    links = "".join(f'<a href="c/{site.esc(s)}/">{site.esc(t)}</a> ' for t, _, s in featured_links)
    noscript = (f'<noscript><section class="band"><div class="wrap"><h1>Tickmark</h1><p>The search on this page needs '
                f'JavaScript. Every company also has a plain page: {links}, or browse the <a href="screens/">rankings</a>. '
                f'{site.esc(site.DISCLAIMER)}</p></div></section></noscript>')
    html = (html.replace("<title>Tickmark earnings screen</title>\n", tags)
            .replace("<!--NAV-->", site.nav(""))
            .replace('<main id="main"></main>', f'<main id="main">{noscript}</main>'))
    scripts = re.findall(r"<script>(.*?)</script>", html, re.S)  # the data and the page script, allowed by hash
    return html.replace('<meta charset="utf-8">\n', f'<meta charset="utf-8">\n{site.csp(*scripts)}\n', 1)


def build(zip_path, tickers_path, out, min_companies=MIN_COMPANIES, min_ifrs=MIN_IFRS, base=site.BASE_URL, built=None,
          min_ranked=MIN_RANKED):
    out = Path(out)
    built = built or date.today().isoformat()
    for d in ("data", "c", "csv", "screens", "method", "assets"):
        (out / d).mkdir(parents=True, exist_ok=True)
    rows = list(json.loads(Path(tickers_path).read_text()).values())
    listed = {}  # cik -> every ticker SEC lists for it
    for row in rows:
        listed.setdefault(int(row["cik_str"]), []).append(row["ticker"])
    keep = {cik: set(common(ts)) for cik, ts in listed.items()}
    tickers, order = {}, []  # cik -> [(ticker, title)] of common shares; SEC lists bigger companies first
    for row in rows:
        cik = int(row["cik_str"])
        if row["ticker"] in keep[cik]:
            tickers.setdefault(cik, []).append((row["ticker"], row["title"]))
            order.append((row["ticker"], cik))
    slugs = site.assign_slugs(order)
    done, skipped, odd, ifrs, no_common = {}, 0, 0, 0, 0
    unranked = Counter()  # why a company is not in the rankings
    no_m = 0  # ranked without an M-score: no revenue under the tags read in the latest pair (not a break)
    screen_rows, summary = [], []
    with zipfile.ZipFile(zip_path) as z:
        for name in z.namelist():
            if not name.startswith("CIK") or not name.endswith(".json") or not name[3:-5].isdigit():
                continue
            cik = int(name[3:-5])
            if cik not in tickers:
                no_common += cik in listed  # listed by SEC, but only as preferred shares, warrants, units or rights
                continue
            try:
                facts = json.loads(z.read(name))
                c = analyze(tickers[cik][0][0], cik, tickers[cik][0][1], facts, built)
                s = slugs[tickers[cik][0][0], cik]
                others = [(t, slugs[t, cik]) for t, _ in tickers[cik][1:] if slugs[t, cik] != s]
                # Every file for this company is built and encoded before any is written: one bad record (a name SEC
                # sent with a lone surrogate) skips the company instead of stopping the build or leaving half its files.
                files = {f"data/{cik}.json": json.dumps(c, separators=(",", ":")),
                         f"c/{s}/index.html": site.company_page(c, s, others, built, base),
                         **{f"c/{o}/index.html": site.redirect_page(t, s, c["name"], base) for t, o in others},
                         f"csv/{s}.csv": site.csv_text(site.COMPANY_COLS, site.company_rows(c))}
                files = {k: v.encode() for k, v in files.items()}
                summary_row, row = site.summary_row(c, s, base), site.screen_row(c, s)
            except Exception as e:  # thin or odd filers: leave them out of the index
                skipped += 1
                if not isinstance(e, ValueError) and odd < 5:  # ValueError = too few annual-report years, expected
                    odd += 1
                    print(f"  unexpected error on CIK {cik}: {e!r}", file=sys.stderr)
                continue
            for k, v in files.items():
                (out / k).parent.mkdir(exist_ok=True)
                (out / k).write_bytes(v)
            summary.append(summary_row)
            screen_rows += [row] if row else []
            if not row:
                unranked["no current assets or cost of revenue" if c["financial"] else "data over two years old" if c["stale"]
                         else "not scored, " + next((v for k, v in BREAKS.items() if k in c["years"][-1]["break"]), "other break")] += 1
            no_m += bool(row) and "no full-year revenue" in (c["years"][-1].get("m_why") or "")
            done[cik] = (c["name"], level(c), s)
            ifrs += c["taxonomy"] == "ifrs-full"
    if (len(done) < min_companies or ifrs < min_ifrs or skipped > MAX_SKIP * (len(done) + skipped)
            or len(screen_rows) < min_ranked):
        sys.exit(f"only {len(done)} companies scored ({ifrs} on IFRS, {len(screen_rows)} ranked, skipped {skipped}); "
                 "refusing to publish")
    index = [[t, done[cik][0], cik, done[cik][1], done[cik][2]] for t, cik in order if cik in done]
    first = {}
    for r in index:
        first.setdefault(r[2], r)
    for cik, r in first.items():  # a preferred or warrant ticker finds its issuer's page in search, with no page of its own
        r += [[t for t in listed[cik] if t not in keep[cik]]] if set(listed[cik]) - keep[cik] else []
    (out / "data" / "index.json").write_text(json.dumps(index, separators=(",", ":")))
    have = {r[0]: r for r in index}
    featured = [[t, have[t][3], have[t][4]] for t in FEATURED if t in have]
    (out / "index.html").write_text(home(built, base, featured, len(done)))
    pos = {cik: i for i, (_, cik) in reversed(list(enumerate(order)))}  # a company's first row in SEC's list
    summary.sort(key=lambda r: pos[r[1]])  # SEC's order, biggest companies first
    site.write_csv(out / "data" / "summary.csv", site.SUMMARY_COLS, summary)
    (out / "screens" / "screens.json").write_text(
        json.dumps({"built": built, "cols": site.SCREEN_COLS, "rows": screen_rows}, separators=(",", ":"), ensure_ascii=False))
    (out / "screens" / "index.html").write_text(site.screens_index(built, screen_rows, base))
    for key, *_ in site.SCREENS:
        (out / "screens" / key).mkdir(exist_ok=True)
        (out / "screens" / key / "index.html").write_text(site.screen_page(key, built, screen_rows, base))
    (out / "method" / "index.html").write_text(site.method_page(built, base))
    (out / "assets" / "site.css").write_text(site.css())
    (out / "assets" / "site.js").write_text(site.JS.read_text())
    (out / "404.html").write_text(site.not_found(built, base))
    (out / "robots.txt").write_text(site.robots(base))
    pages = ["", "screens/", "method/"] + [f"screens/{k}/" for k, *_ in site.SCREENS] + [f"c/{s}/" for _, _, s in done.values()]
    (out / "sitemap.xml").write_text(site.sitemap([base + p for p in pages], built))
    (out / ".nojekyll").touch()
    print(f"{built}: {len(done)} companies ({ifrs} on IFRS), {len(index)} tickers, {len(screen_rows)} ranked; not ranked: "
          + "; ".join(f"{n} {k}" for k, n in unranked.most_common()) + f"; ranked without an M-score for missing revenue: {no_m}"
          + f"; left out: {skipped} with too few annual years or odd data, {no_common} with no common-share ticker", file=sys.stderr)


if __name__ == "__main__":
    if len(sys.argv) != 4:
        sys.exit(__doc__)
    build(*sys.argv[1:])
