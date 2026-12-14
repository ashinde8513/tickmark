"""Static pages for the hosted site, so search engines, link previews and readers without JavaScript see real content.

Called by bulk.py: one page per company at c/<slug>/, ranking pages under screens/, a method page, open-data CSVs,
sitemap.xml, robots.txt and 404.html. Every string from SEC data goes through esc() (HTML) or _jsonld() (script).
"""
import base64
import csv
from decimal import ROUND_HALF_UP, Context, Decimal
import hashlib
import html
import io
import json
import re
from pathlib import Path
from urllib.parse import urlparse

from .analyze import BENEISH, M_THRESHOLD

BASE_URL = "https://ashinde8513.github.io/tickmark/"
REPO = "https://github.com/ashinde8513/tickmark"
TEMPLATE = Path(__file__).with_name("template.html")
JS = Path(__file__).with_name("site.js")
KNOWN_LIMITS = ("Known limits: a filer can report revenue under a tag this site does not read, or give the full-year figure a "
                "period that is not a year, and then no revenue is shown. A filing can tag revenue under two tags with "
                "different figures, such as total revenues beside revenue from contracts with customers. When its own "
                "arithmetic does not settle which is the total, the page uses the first of the two in its read order (the "
                "total-revenue tag when the filing has one) and names the other figure under the table. A total-revenue tag "
                "can include other income. A cost of revenue tag can cover only part of the costs, which overstates gross "
                "margin. An older year can hold restated figures beside a year that was not restated.")
# The interactive page's one-line note on figures the page cannot flag, repeated on every static page: one copy, no drift.
TOP_NOTE = re.search(r'<body>\s*(<div role="note".*?</div></div>)', TEMPLATE.read_text(), re.S).group(1)
DISCLAIMER = ("A model flag, not an accusation, and not investment advice. "
              "Models misfire: read the company's filing before drawing any conclusion.")
ACCN = re.compile(r"\d{10}-\d{2}-\d{6}")
FLOOR = -100  # Altman Z'' below this comes from total assets near zero: shown as "below −100", as the findings say
# Content-Security-Policy for every hosted page. Scripts: this site's own file, plus the home page's two inline scripts
# by hash. Styles allow inline because the pages use style attributes; no script runs from them.
CSP = ("default-src 'none'; script-src 'self'{}; style-src 'self' 'unsafe-inline'; img-src 'self' data:; connect-src 'self'; "
       "base-uri 'none'; form-action 'none'")

# Open data: column names are a public interface. Add columns at the end; never rename or reorder.
COMPANY_COLS = ["fiscal_year_end", "currency", "revenue", "net_income", "operating_cash_flow", "total_assets",
                "revenue_growth", "gross_margin", "cash_conversion", "accruals_to_assets", "days_sales_outstanding",
                "days_inventory", "days_payables", "beneish_m", "altman_z", "piotroski_f", "revenue_filing_accession",
                "revenue_other_total"]
SUMMARY_COLS = ["ticker", "cik", "name", "page_url", "csv_url", "taxonomy", "form", "currency", "fiscal_year_end",
                "flag_level", "red_flags", "amber_flags", "beneish_m", "altman_z", "piotroski_f", "cash_conversion",
                "accruals_to_assets", "revenue", "net_income", "no_current_assets_or_cost_of_revenue", "data_over_two_years_old",
                "revenue_other_total"]

# Ranking pages: (slug, field in screens.json, title, how it is ranked, higher values screen first?, decimals)
SCREENS = [
    ("beneish", "m", "Beneish M-score", "Highest first. Above −1.78 the model screens high.", True, 2),
    ("altman", "z", "Altman Z''", "Lowest first, scores below −100 last. Under 1.1 is the distress zone.", False, 2),
    ("piotroski", "f", "Piotroski F-score", "Lowest first. 0 to 3 is weak, 7 to 9 strong.", False, 0),
    ("cash-conversion", "cc", "Cash conversion", "Lowest first. Operating cash flow under 0.8x net income is weak.", False, 2),
    ("accruals", "acc", "Sloan accruals", "Highest first. Accruals above 10% of assets are high.", True, 3),
]
SCREEN_COLS = ["s", "t", "n", "lv", "end", "m", "z", "f", "cc", "acc"]  # compact keys of screens.json rows
STATIC_ROWS = 100  # rows in each ranking page's HTML for readers without JavaScript; the script loads the rest

esc = lambda v: "" if v is None else html.escape(str(v), quote=True)
# An empty figure: a dash on screen, words for a screen reader. The scripts write the same markup.
DASH = '<span aria-hidden="true">–</span><span class="sr">no data</span>'
NM = '<span aria-hidden="true">n/m</span><span class="sr">not meaningful</span>'


def cell(v):
    return f"<td>{DASH if v == '–' else v}</td>"


def slug(ticker):
    """URL-safe form of a ticker: BRK.B and BRK-B -> brk-b."""
    return re.sub(r"[^a-z0-9]+", "-", ticker.lower()).strip("-")


def assign_slugs(order):
    """[(ticker, cik)] in SEC order -> {(ticker, cik): unique slug}. First come keeps the plain slug; a later clash
    gets its CIK appended, so a page URL never points at two companies."""
    out, used = {}, set()
    for t, cik in order:
        if (t, cik) in out:
            continue
        s = slug(t) or str(cik)
        if s in used:
            s = f"{s}-{cik}"
        while s in used:  # a ticker that already looks like "abc-123"
            s += "-x"
        used.add(s)
        out[t, cik] = s
    return out


def filing_url(cik, accn):
    return f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/{accn.replace('-', '')}/{accn}-index.htm" if accn and ACCN.fullmatch(accn) else None


# Number formats, matching the interactive page.
SYMBOL = {"USD": "$", "EUR": "€", "GBP": "£", "JPY": "¥", "CNY": "CN¥", "CAD": "CA$", "INR": "₹", "KRW": "₩"}


def fixed(v, d):
    """v with d decimals, an exact tie rounded away from zero: the digits JavaScript's toFixed gives."""
    return str(Decimal(v + 0.0).quantize(Decimal(1).scaleb(-d), ROUND_HALF_UP, Context(prec=99)))


def money(v, cur):
    if v is None or abs(v) / 1e12 >= 1e21:  # toFixed writes 1e21 and up in exponent form: no data on both pages
        return "–"
    a, sign = abs(v), "−" if v < 0 else ""
    for n, s in ((1e12, "T"), (1e9, "B"), (1e6, "M"), (1e3, "K"), (1, "")):
        if a >= n or n == 1:
            amount = fixed(a / n, 1).removesuffix(".0") + s
            break
    sym = SYMBOL.get(cur)
    return f"{sign}{sym}{amount}" if sym else f"{sign}{esc(cur)} {amount}"


def num(v, d=2):
    return "–" if v is None or abs(v) >= 1e21 else fixed(v, d).replace("-", "−")


def pct(v):
    return "–" if v is None or abs(v * 100) >= 1e21 else f"{fixed(v * 100, 1)}%".replace("-", "−")


def fy(end):
    """52/53-week years ending in early January belong to the prior fiscal year (2021-01-02 is FY20)."""
    y = int(end[:4]) - (end[5:7] == "01" and int(end[8:10]) <= 15)
    return f"FY{str(y)[2:]}"


def level(c):
    levels = {f["level"] for f in c["flags"]}
    return "red" if "red" in levels else "amber" if "amber" in levels else "green" if levels else "none"


def zone(z):
    return "distress" if z < 1.1 else "grey" if z < 2.6 else "safe"


def _jsonld(obj):
    return json.dumps(obj, separators=(",", ":"), ensure_ascii=False).replace("<", "\\u003c")


def css():
    """The interactive page's stylesheet plus a few rules for the static pages: one file, no second copy to drift."""
    base = re.search(r"<style>(.*?)</style>", TEMPLATE.read_text(), re.S).group(1)
    return base + """
.static .mark{text-decoration:none;color:inherit}
.spark{display:block;width:100%;height:auto;overflow:visible}
.reading{font-size:18px;max-width:70ch;margin:0 0 6px}
.prose{max-width:74ch}.prose h2{margin-top:32px}.prose p,.prose li{color:var(--ink)}
.prose code{font-size:14px;background:var(--panel);padding:1px 5px;border-radius:4px;overflow-wrap:anywhere}
.tools{display:flex;flex-wrap:wrap;gap:10px;align-items:center;margin:0 0 12px}
.tools input{flex:1 1 14em}
.tools input,.tools select{font:inherit;min-height:44px;height:44px;padding:8px 12px;border:1px solid var(--slate);border-radius:10px;background:var(--panel);color:var(--ink)}
th button{font:inherit;color:inherit;background:none;border:0;padding:0;cursor:pointer;min-height:32px}
th[aria-sort] button{color:var(--ink)}
.rank tbody th{font-size:inherit;font-weight:inherit;color:inherit;white-space:normal;text-align:left;min-width:10em}
.rank thead th:nth-child(2){text-align:left}
@media(max-width:600px){.static .multi{grid-template-columns:minmax(0,1fr)}}
"""


def csp(*scripts):
    """The CSP meta tag, allowing these inline scripts by their SHA-256 hash."""
    hashes = "".join(f" 'sha256-{base64.b64encode(hashlib.sha256(x.encode()).digest()).decode()}'" for x in scripts)
    return f'<meta http-equiv="Content-Security-Policy" content="{CSP.format(hashes)}">'


def head(title, desc, url, root, built, jsonld=None, extra=""):
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
{csp()}
<meta name="viewport" content="width=device-width, initial-scale=1">
<link rel="icon" href="data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 32 32'%3E%3Cpath d='M6 17l6 6L26 8' fill='none' stroke='%23c9302c' stroke-width='4' stroke-linecap='round' stroke-linejoin='round'/%3E%3C/svg%3E">
<title>{esc(title)}</title>
<meta name="description" content="{esc(desc)}">
<link rel="canonical" href="{esc(url)}">
<meta property="og:type" content="website">
<meta property="og:site_name" content="Tickmark">
<meta property="og:title" content="{esc(title)}">
<meta property="og:description" content="{esc(desc)}">
<meta property="og:url" content="{esc(url)}">
<meta name="twitter:card" content="summary">
<meta name="twitter:title" content="{esc(title)}">
<meta name="twitter:description" content="{esc(desc)}">
<link rel="stylesheet" href="{root}assets/site.css?v={esc(built)}">
<script src="{root}assets/site.js?v={esc(built)}" defer></script>
{f'<script type="application/ld+json">{_jsonld(jsonld)}</script>' if jsonld else ''}{extra}
</head>
<body class="static">
{TOP_NOTE}
<header class="band top"><div class="wrap">
  <a class="mark" href="{root}"><svg class="tm" viewBox="0 0 32 32" aria-hidden="true" style="width:26px;height:26px"><path d="M6 17l6 6L26 8" fill="none" stroke="var(--red)" stroke-width="4" stroke-linecap="round" stroke-linejoin="round"/></svg>Tickmark</a>
  {nav(root)}
  <div class="find" data-find="{root}">
    <label for="q" class="sr">Find a company by name or ticker</label>
    <input id="q" type="search" autocomplete="off" role="combobox" aria-autocomplete="list" aria-expanded="false" aria-controls="ql" placeholder="Find a company: name or ticker">
    <ul class="list" id="ql" role="listbox" tabindex="-1" hidden></ul>
  </div>
</div></header>
<main id="main">
"""


def nav(root):
    return (f'<nav class="nav" aria-label="Site"><a href="{root}">Search</a><a href="{root}screens/">Rankings</a>'
            f'<a href="{root}method/">Method</a><a href="{root}method/#open-data">Open data</a></nav>')


def foot(root, built):
    return f"""</main>
<footer class="band method"><div class="wrap">
  <div><h2>Read this first</h2><p>{esc(DISCLAIMER)}</p></div>
  <div><h2>Source</h2><p>Figures are each company's own XBRL tags from 10-K, 20-F and 40-F filings on SEC EDGAR. Built {esc(built)}.</p><p>{esc(KNOWN_LIMITS)}</p></div>
  <div><h2>More</h2><p><a href="{root}method/">How the screens work</a> · <a href="{root}screens/">Rankings</a> · <a href="{root}method/#open-data">Open data</a> · <a href="{REPO}">Source code</a></p></div>
</div></footer>
</body>
</html>
"""


TICK = {
    "red": '<svg class="tm" viewBox="0 0 32 32" role="img" aria-label="Red flag"><circle cx="16" cy="16" r="13" fill="none" stroke="var(--red)" stroke-width="2.5"/><path d="M11 11l10 10M21 11L11 21" stroke="var(--red)" stroke-width="3" stroke-linecap="round"/></svg>',
    "amber": '<svg class="tm" viewBox="0 0 32 32" role="img" aria-label="Look closer"><path d="M16 4l13 23H3z" fill="none" stroke="var(--amber)" stroke-width="2.5" stroke-linejoin="round"/><path d="M16 12v7" stroke="var(--amber)" stroke-width="3" stroke-linecap="round"/><circle cx="16" cy="23" r="1.8" fill="var(--amber)"/></svg>',
    "green": '<svg class="tm" viewBox="0 0 32 32" role="img" aria-label="No flag"><path d="M7 17l6 6L25 9" fill="none" stroke="var(--green)" stroke-width="3.5" stroke-linecap="round" stroke-linejoin="round"/></svg>',
}
# Why step 1 of the revenue rule set a figure aside (analyze: rev_aside), as the interactive page words it.
ASIDE = {"totals": "it does not tie to the filing's own totals and the figure used does",
         "years": "it moved more than ten times against the nearest year the two tags agreed, and the figure used did not",
         "both": "it does not tie to the filing's own totals, and it moved more than ten times against the nearest year the two tags agreed"}
CHECK = {True: TICK["green"].replace("No flag", "Check passed"), False: TICK["red"].replace("Red flag", "Check not passed")}
INF = float("inf")
PANES = [  # field, title, reading, reference lines, bad(v), shaded zone, fixed range, decimals
    ("m", "Beneish M-score", "Above −1.78: the study's cut-off", [-1.78], lambda v: v > -1.78, (-1.78, INF), None, 2),
    ("z", "Altman Z''", "Below 1.1 is distress, above 2.6 safe", [1.1, 2.6], lambda v: v < 1.1, (-INF, 1.1), None, 2),
    ("f", "Piotroski F-score", "0 to 9; 3 or less is weak", [3, 7], lambda v: v <= 3, (-INF, 3.5), (0, 9), 0),
    ("cash_conv", "Cash conversion", "Operating cash ÷ net income; below 0.8 is weak", [0.8], lambda v: v < 0.8, (-INF, 0.8), None, 2),
]


def zval(v, d=2):
    """Altman Z'' as shown: below FLOOR the figure means nothing (total assets near zero)."""
    return "below −100" if v is not None and v < FLOOR else num(v, d)


def spark(ys, k, title, lines, bad, zn, fix, d):
    """A small static SVG chart of one score over the years, the same design the interactive page draws."""
    W, H, L, R, T, B = 320, 150, 8, 44, 10, 22
    shown = zval if k == "z" else num
    raw = [y.get(k) for y in ys]
    vals = [max(v, FLOOR) if k == "z" and v is not None else v for v in raw]
    have = [v for v in vals if v is not None]
    label = f"{title} by fiscal year: " + (", ".join(f"{fy(y['end'])} {shown(v, d)}" for y, v in zip(ys, raw) if v is not None) or "not enough data")
    if not have:
        return f'<svg class="spark" viewBox="0 0 {W} {H}" role="img" aria-label="{esc(label)}"><text x="{W / 2}" y="{H / 2}" text-anchor="middle">Not enough data</text></svg>'
    lo, hi = fix or (min(have + lines), max(have + lines))
    if not fix:
        pad = (hi - lo) * 0.12 or 1
        lo, hi = lo - pad, hi + pad
    x = lambda i: round(L + (W - L - R) * (i / (len(ys) - 1) if len(ys) > 1 else .5), 1)
    y = lambda v: round(T + (H - T - B) * (1 - (v - lo) / (hi - lo)), 1)
    z0, z1 = y(min(hi, max(lo, zn[1]))), y(max(lo, min(hi, zn[0])))
    s = [f'<rect x="{L}" y="{z0}" width="{W - L - R}" height="{max(0, z1 - z0)}" fill="var(--redwash)"/>']
    s += [f'<line x1="{L}" x2="{W - R}" y1="{y(v)}" y2="{y(v)}" stroke="var(--slate)" stroke-dasharray="3 4"/><text x="{W - R + 6}" y="{y(v) + 4}">{num(v, d)}</text>' for v in lines]
    s += [f'<text x="{x(i)}" y="{H - 4}" text-anchor="middle">{fy(q["end"])}</text>' for i, q in enumerate(ys)]
    seg, segs = [], []
    for i, v in enumerate(vals + [None]):
        if v is None:
            segs += [seg] if seg else []
            seg = []
        else:
            seg.append(f"{x(i)},{y(v)}")
    s += [f'<polyline fill="none" stroke="var(--ink)" stroke-width="2" points="{" ".join(g)}"/>' for g in segs]
    s += [f'<circle cx="{x(i)}" cy="{y(v)}" r="{5.5 if i == len(ys) - 1 else 3.5}" fill="{"var(--red)" if bad(v) else "var(--ink)"}" stroke="var(--bg)" stroke-width="1.5"/>'
          for i, v in enumerate(vals) if v is not None]
    return f'<svg class="spark" viewBox="0 0 {W} {H}" role="img" aria-label="{esc(label)}">{"".join(s)}</svg>'


def reading(c):
    """The plain-language summary at the top of a company page."""
    last, name, form = c["years"][-1], c["name"], c.get("form") or "10-K"
    if c.get("stale"):
        return (f"SEC's XBRL data for {name} stops at {fy(last['end'])}, the year ended {last['end']}: more than two years "
                "before this page was built. Tickmark shows the figures it has but no findings, and leaves the company out "
                "of the rankings. A newer annual report may be on EDGAR.")
    if c["financial"]:
        return (f"{name} reports no current assets and no cost of revenue. Banks, insurers and some holding companies "
                "report this way. The Beneish, Altman and Piotroski models were built on industrial companies and need "
                "those lines, so this page shows the reported figures but none of those scores, and the company is left "
                "out of the rankings.")
    parts = []
    if last.get("m") is not None:
        parts.append(f"Beneish M-score {num(last['m'])}, " + ("above the −1.78 line, so the model screens high"
                                                              if last["m"] > M_THRESHOLD else "below the −1.78 line"))
    if last.get("z") is not None:
        parts.append(f"Altman Z'' {zval(last['z'])}, in the model's {zone(last['z'])} zone")
    if last.get("f") is not None:
        parts.append(f"Piotroski F-score {last['f']} of 9")
    if last.get("cash_conv") is not None:
        parts.append(f"operating cash flow {num(last['cash_conv'], 1)}x net income")
    reds = sum(f["level"] == "red" for f in c["flags"])
    ambers = sum(f["level"] == "amber" for f in c["flags"])
    s = lambda n, w: f"{n} {w}{'' if n == 1 else 's'}"
    out = f"From {name}'s {fy(last['end'])} {form} data, the screens give {s(reds, 'red flag')} and {s(ambers, 'item')} to look into."
    out += (" " + "; ".join(parts)[0].upper() + "; ".join(parts)[1:] + "." if parts else " Too few line items are reported to compute the scores.")
    return out + "".join(" " + last[k] for k in ("break", "m_why") if last.get(k))


def describe(c):
    """Meta description: 160 characters at most, cut on a word, always ending with the advice line."""
    last, tail = c["years"][-1], " Not investment advice."
    bits = [f"Beneish M {num(last.get('m'))}" if last.get("m") is not None else "",
            f"Altman Z'' {zval(last.get('z'))}" if last.get("z") is not None else "",
            f"Piotroski F {last['f']}/9" if last.get("f") is not None else ""]
    d = (f"{c['name']} ({c['ticker']}) {fy(last['end'])} earnings-quality screens from SEC {c.get('form') or '10-K'} data"
         + (": " + ", ".join(b for b in bits if b) if any(bits) else ""))
    room = 160 - len(tail)
    return (d + "." if len(d) < room else d[:room - 1].rsplit(" ", 1)[0] + "…") + tail


def company_page(c, s, others, built, base=BASE_URL):
    """c: analyze() output for the company's main ticker. s: its slug. others: [(ticker, slug)] of other share classes."""
    root, url = "../../", f"{base}c/{s}/"
    ys, cur, form = c["years"], c.get("currency") or "USD", esc(c.get("form") or "10-K")
    # Changes "vs prior" only between fiscal years about a year apart and with no break between them.
    last = ys[-1]
    prev = ys[-2] if len(ys) > 1 and 350 <= (_days(ys[-2]["end"], last["end"]) or 0) <= 380 and not last.get("break") else {}
    scores = [n for k, n in (("m", "Beneish"), ("z", "Altman"), ("f", "Piotroski")) if last.get(k) is not None]
    title = f"{c['name']} ({c['ticker']}) earnings quality {fy(last['end'])}{': ' + ', '.join(scores) if scores else ''} | Tickmark"
    desc = describe(c)
    ld = {"@context": "https://schema.org", "@type": "WebPage", "name": title, "description": desc, "url": url,
          "dateModified": built, "isPartOf": {"@type": "WebSite", "name": "Tickmark", "url": base},
          "about": {"@type": "Corporation", "name": c["name"], "tickerSymbol": c["ticker"]},
          "isBasedOn": f"https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&CIK={int(c['cik']):010d}"}
    reds = sum(f["level"] == "red" for f in c["flags"])
    stale = c.get("stale")
    verdict = headline(c, form)

    def kpi(label, k, d, good):
        a, b = last.get(k), prev.get(k)
        if k == "z" and a is not None and a < FLOOR:
            return f'<div class="kpi"><span>{label}</span><b>{zval(a)}</b></div>'
        delta = ""
        if a is not None and b is not None and not (k == "z" and b < FLOOR):
            ch = a - b
            better = ch > 0 if good > 0 else ch < 0
            same = num(abs(ch), d) == num(0.0, d)  # a change that rounds to zero reads as none
            col = "inherit" if same else "#14562f" if better else "#8f1d1a"
            word = "" if same else ", away from the flag" if better else ", toward the flag"
            delta = f'<i style="color:{col}">{"■" if same else "▲" if ch > 0 else "▼"} {num(abs(ch), d)} vs prior{word}</i>'
        return f'<div class="kpi"><span>{label}</span><b>{DASH if a is None else num(a, d)}</b>{delta}</div>'

    b, pio = last.get("beneish"), last.get("piotroski")
    flags = "".join(f'<li>{TICK[f["level"]]}<div><h3>{esc(f["title"])}</h3><p>{esc(f["detail"])}</p></div></li>' for f in c["flags"])
    flags = (f'<ul class="flags">{flags}</ul>' if flags else
             f'<p class="empty">No findings: SEC\'s data for this company stops at {fy(last["end"])}, more than two years ago.</p>' if stale
             else '<p class="empty">No screen fired in either direction: every score sits in its middle band.</p>')
    if b:
        rows = []
        for k, (_, man, non, plain) in BENEISH.items():
            v = b["idx"][k]
            lo, hi = min(v, non, man) - .1, max(v, non, man) + .1
            at = lambda t: f"{(t - lo) / (hi - lo) * 100:.1f}"
            why = " · tags differ between years, set to 1" if k in b.get("mixed", ()) else " · not reported, set to 1" if k in b["imputed"] else ""
            rows.append(f'<tr><th scope="row"><b>{k}</b><br><span class="note">{esc(plain)}{why}</span></th>'
                        f'{cell(num(v, 3))}<td><span class="sr">Study averages: flagged sample {num(man, 3)}, comparison sample {num(non, 3)}</span><div class="meter" aria-hidden="true">'
                        f'<i class="non" style="left:{at(non)}%"></i><i class="man" style="left:{at(man)}%"></i><i class="you" style="left:{at(v)}%"></i></div></td></tr>')
        beneish = (f'<div class="scroll" tabindex="0" role="region" aria-label="Beneish indexes, scrolls sideways"><table aria-labelledby="hb"><thead><tr><th scope="col">Index</th><th scope="col">Value</th><th scope="col">Versus the study\'s firms</th></tr></thead><tbody>{"".join(rows)}</tbody></table></div>'
                   f'<div class="legend"><span><i style="background:var(--ink);border-radius:50%"></i>{esc(c["ticker"])}</span><span><i style="background:var(--red)"></i>Study average, flagged sample</span><span><i style="background:var(--green)"></i>Study average, comparison sample</span></div>')
    else:
        why = ("Not computed: the company reports no current assets and no cost of revenue." if c["financial"]
               else "Not scored for this year: the reason is under “What the working paper says”." if last.get("break")
               else last.get("m_why") or "Too few line items reported to compute the model.")
        beneish = f'<p class="empty">{esc(why)}</p>'
    beneish += f'<p class="note">{esc(last["pair_note"])}</p>' if last.get("pair_note") else ""
    checks = ""
    if pio:
        items = "".join(f'<div class="check">{"<span class=tm aria-hidden=true style=width:22px;text-align:center>–</span>" if k["ok"] is None else CHECK[bool(k["ok"])]}'
                        f'<span>{esc(k["name"])}{" <span class=note>(" + ("tags differ between years" if k.get("mixed") else "no data") + ")</span>" if k["ok"] is None else ""}</span></div>'
                        for k in pio["checks"])
        checks = f'<section class="band" style="padding-top:0"><div class="wrap"><h2>Piotroski checks: {pio["f"]} of {pio["of"]} passed</h2><div class="checks">{items}</div></div></section>'

    def linked(y, k):
        u = filing_url(c["cik"], (y.get("src") or {}).get(k))
        v = money(y.get(k), cur)
        return f'<a href="{u}" title="SEC filing index for this figure">{v}</a>' if u and y.get(k) is not None else v

    nm = lambda y, k, v: NM if k in y.get("nm", ()) else v  # cost of revenue outside any real margin
    table = [("Revenue", lambda y: linked(y, "rev")), ("Revenue growth", lambda y: pct(y.get("growth"))),
             ("Gross margin", lambda y: nm(y, "gm", pct(y.get("gm")))), ("Net income", lambda y: linked(y, "ni")),
             ("Operating cash flow", lambda y: linked(y, "cfo")), ("Cash conversion", lambda y: num(y.get("cash_conv"))),
             ("Accruals ÷ avg. assets", lambda y: pct(y.get("accruals"))), ("Days sales outstanding", lambda y: num(y.get("dso"), 0)),
             ("Days inventory", lambda y: nm(y, "dio", num(y.get("dio"), 0))), ("Days payables", lambda y: nm(y, "dpo", num(y.get("dpo"), 0))),
             ("Total assets", lambda y: linked(y, "ta")), ("Altman Z''", lambda y: zval(y.get("z"))),
             ("Beneish M-score", lambda y: num(y.get("m"))), ("Piotroski F-score", lambda y: num(y.get("f"), 0))]
    numbers = "".join(f'<tr><th scope="row">{l}</th>{"".join(cell(f(y)) for y in ys)}</tr>' for l, f in table)
    gaps = "".join(f" {fy(y['end'])}: {esc(y['break'])}" for y in ys[:-1] if y.get("break"))
    brk = f'<p class="callout">{esc(last["break"])}</p>' if last.get("break") else ""
    old = (f'<p class="old">SEC\'s data for this company stops at {fy(last["end"])}. A newer annual report may be on EDGAR.</p>'
           if stale or (_days(last["end"], built) or 0) > 500 else "")
    two = [f"{fy(y['end'])} ({money(y['rev'], cur)} and {money(y['rev_other'], cur)})" for y in ys if y.get("rev_other") is not None]
    two = (f" The filing also tags revenue under a second tag with a different figure for {', '.join(two)}. This page uses "
           "the first figure of each pair. The second can be a part of revenue or another total, and ratios built on revenue "
           "would differ with it.") if two else ""
    aside = [f"{fy(y['end'])} ({money(y['rev'], cur)} used, {money(y['rev_aside'][0], cur)} set aside: {ASIDE[y['rev_aside'][1]]})"
             for y in ys if y.get("rev_aside") is not None]
    aside = f" The filing also tags revenue under two tags 1,000 or 1,000,000 times apart for {'; '.join(aside)}." if aside else ""
    also = (" Also listed as " + ", ".join(f'<a href="../{esc(o)}/">{esc(t)}</a>' for t, o in others) + ".") if others else ""
    # No charts for a company with no current assets and no cost of revenue: the scores don't apply, and "below 0.8 is
    # weak" is an industrial-company reading.
    multi = "" if c["financial"] else "".join(f'<div class="pane"><h2>{t}</h2><p>{d}</p>{spark(ys, k, t, ln, bad, zn, fx, dd)}</div>'
                                              for k, t, d, ln, bad, zn, fx, dd in PANES)
    return head(title, desc, url, root, built, ld) + f"""<section class="band"><div class="wrap hero">
  <div class="slab">
    <div><div class="who">{esc(c['ticker'])} · fiscal year ended {esc(last['end'])}</div><h1>{esc(c['name'])}</h1>
    {old}</div>
    <p class="disc">{esc(DISCLAIMER)}</p>
    <div class="verdict"><span class="n">{reds}</span><p>{verdict}</p></div>
    <div class="kpis">{kpi('Beneish M', 'm', 2, -1)}{kpi("Altman Z''", 'z', 2, 1)}{kpi('Piotroski F', 'f', 0, 1)}{kpi('Cash conversion', 'cash_conv', 2, 1)}</div>
  </div>
  {f'<div class="multi">{multi}</div>' if multi else ''}
</div></section>
<section class="band" style="padding-top:0"><div class="wrap"><h2>In plain words</h2><p class="reading">{esc(reading(c))}</p></div></section>
<section class="band" style="padding-top:0"><div class="wrap two">
  <div><h2>What the working paper says</h2>{brk}{flags}</div>
  <div><h2 id="hb">Beneish breakdown, {fy(last['end'])}</h2>{beneish}</div>
</div></section>
{checks}
<section class="band" style="padding-top:0"><div class="wrap"><h2 id="hn">The numbers behind it</h2>
<p class="note hint" id="hint">The table is wider than the screen: scroll or swipe it sideways for every year.</p>
<div class="scroll cue" tabindex="0" role="region" aria-label="Figures by fiscal year, scrolls sideways"><table aria-labelledby="hn"><thead><tr><th scope="col">Fiscal year</th>{''.join(f'<th scope="col">{fy(y["end"])}</th>' for y in ys)}</tr></thead><tbody>{numbers}</tbody></table></div>
<p class="note">From {esc(c['name'])}'s {form} XBRL data{f', in {esc(cur)}' if cur != 'USD' else ''}.{' n/m: cost of revenue gives a gross margin outside −100% to 100%, so ratios built on it mean nothing.' if any(y.get('nm') for y in ys) else ''}{' Not compared with the year before:' + gaps if gaps else ''}</p>
<p class="note">Linked figures point at the filing's index page on SEC EDGAR, built from EDGAR's address pattern and the accession number in the data; the links were not opened when this page was built.</p>
<p class="note"><a href="../../csv/{esc(s)}.csv" download>Download these figures as CSV</a> · <a href="../../#{esc(c['ticker'].lower())}">Interactive charts</a> · <a href="{esc(ld['isBasedOn'])}&amp;type={form}">All filings on SEC EDGAR</a>.{two}{aside}{also}</p>
</div></section>
""" + foot(root, built)


def headline(c, form):
    """The words after the red-flag count, the same as the interactive page's."""
    last, reds = c["years"][-1], sum(f["level"] == "red" for f in c["flags"])
    ambers = sum(f["level"] == "amber" for f in c["flags"])
    if c.get("stale"):
        return f"flags: SEC's data stops at {fy(last['end'])}, so no findings are shown."
    if reds:
        return f"red flag{'s' if reds > 1 else ''} from {fy(last['end'])} {form} data{f', plus {ambers} to look into' if ambers else ''}."
    if ambers:
        return f"red flags. {ambers} item{'s' if ambers > 1 else ''} to look into."
    return "red flags. Every finding is green." if c["flags"] else "red flags, and nothing stood out either way."


def _days(a, b):
    from datetime import date
    try:
        return (date.fromisoformat(b) - date.fromisoformat(a)).days
    except ValueError:
        return None


def redirect_page(ticker, target_slug, name, base=BASE_URL):
    """Another common-share ticker SEC lists under the same filer (GOOG beside GOOGL) points at its one canonical page."""
    url = f"{base}c/{target_slug}/"
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">{csp()}<title>{esc(ticker)}: {esc(name)} | Tickmark</title>
<link rel="canonical" href="{esc(url)}"><meta name="robots" content="noindex"><meta http-equiv="refresh" content="0; url=../{esc(target_slug)}/">
</head><body><p>{esc(ticker)} is listed in SEC's ticker file under {esc(name)}: <a href="../{esc(target_slug)}/">open its Tickmark page</a>. {esc(DISCLAIMER)}</p></body></html>
"""


def _r(v, d=3):
    return None if v is None else round(v, d)


def screen_row(c, s):
    """One compact row of screens.json (SCREEN_COLS order), or None for a company the rankings leave out: no current
    assets and no cost of revenue, data over two years old, or a latest year that is not scored (a break)."""
    last = c["years"][-1]
    if c["financial"] or c.get("stale") or last.get("break"):
        return None
    # Rounded to what the pages show, so the static table and the script's table print the same figure (+ 0.0: no -0.0,
    # which Python prints with a sign and JavaScript without).
    r = lambda v, d: None if v is None or abs(v) >= 1e21 else float(fixed(v, d)) + 0.0
    return [s, c["ticker"], c["name"], level(c), last["end"], r(last.get("m"), 2), r(last.get("z"), 2), last.get("f"),
            r(last.get("cash_conv"), 2), r(last.get("accruals"), 3)]


def ranked(rows, field, desc):
    """Rows that have this score, the screening end first (highest or lowest), ties by name. An Altman Z'' below FLOOR
    comes from total assets near zero and means nothing, so those rows go last."""
    i = SCREEN_COLS.index(field)
    have = [r for r in rows if r[i] is not None]
    return sorted(have, key=lambda r: (field == "z" and r[i] < FLOOR, (-r[i] if desc else r[i]), r[2].lower()))


def _rank_cells(r, n):
    cells = [esc(r[1]), fy(r[4]), num(r[5]), zval(r[6]), num(r[7], 0), num(r[8]), pct(r[9])]
    return f'<tr><td>{n}</td><th scope="row"><a href="../../c/{esc(r[0])}/">{esc(r[2])}</a></th>' + "".join(map(cell, cells)) + "</tr>"


def screen_page(key, built, rows, base=BASE_URL):
    sl, field, title, how, desc_, d = next(x for x in SCREENS if x[0] == key)
    top = ranked(rows, field, desc_)
    url = f"{base}screens/{sl}/"
    t = f"{title} ranking of {len(top):,} SEC filers | Tickmark"
    blurb = f"SEC filers ranked by {title} from their latest annual report. {how} Not investment advice."
    cols = [("#", None), ("Company", "n"), ("Ticker", "t"), ("Year", "end"), ("Beneish M", "m"), ("Altman Z''", "z"),
            ("Piotroski F", "f"), ("Cash conv.", "cc"), ("Accruals", "acc")]
    sort = ' aria-sort="descending"' if desc_ else ' aria-sort="ascending"'
    th = "".join(f'<th scope="col"{sort if k == field else ""}>'
                 + (f'<button type="button" data-k="{k}">{esc(lbl)}</button>' if k else lbl) + "</th>" for lbl, k in cols)
    other = " · ".join(f'<a href="../{x[0]}/">{esc(x[2])}</a>' for x in SCREENS if x[0] != sl)
    return head(t, blurb, url, "../../", built) + f"""<section class="band"><div class="wrap">
<h1 id="hr" style="font-size:clamp(30px,4vw,44px);font-weight:800;margin-bottom:10px">{esc(title)}: scored companies</h1>
<p class="callout">{esc(DISCLAIMER)} A company near the top of this list sits at one end of one model's range; that is a reason to read its filing, nothing more.</p>
<p class="reading">{esc(how)} Latest fiscal year per company, {len(top):,} companies with this score. Left out: companies with no current assets and no cost of revenue, data more than two years old, or a latest year that is not scored (<a href="../../method/#not-scored">who is not scored</a>). A company with no revenue under the tags this site reads is ranked without a Beneish M-score. Click a column to sort; <a href="../../method/">how each model works</a>.</p>
<p class="note">Other rankings: {other}</p>
<div class="tools" data-screen data-src="../screens.json" data-key="{field}" data-desc="{1 if desc_ else 0}">
  <label for="filter" class="sr">Filter by company or ticker</label><input id="filter" type="search" placeholder="Filter by name or ticker" hidden>
  <label for="lvl" class="sr">Filter by overall flag</label><select id="lvl" hidden><option value="">All flag levels</option><option value="red">Red flags</option><option value="amber">Look closer</option><option value="green">No flag</option></select>
  <span class="note" id="count" aria-live="polite">Showing the first {min(STATIC_ROWS, len(top))} of {len(top):,}. Turn on JavaScript to sort and filter all of them, or <a href="../../data/summary.csv">download the CSV</a>.</span>
</div>
<p class="note hint" id="hint">The table is wider than the screen: scroll or swipe it sideways for every column.</p>
<div class="scroll cue" tabindex="0" role="region" aria-label="Ranking table, scrolls sideways"><table class="rank" aria-labelledby="hr"><thead><tr>{th}</tr></thead><tbody id="rows">{''.join(_rank_cells(r, n) for n, r in enumerate(top[:STATIC_ROWS], 1))}</tbody></table></div>
</div></section>
""" + foot("../../", built)


def screens_index(built, rows, base=BASE_URL):
    items = "".join(f'<li><a href="{x[0]}/"><b>{esc(x[2])}</b></a>: {esc(x[3])} {len(ranked(rows, x[1], x[4])):,} companies.</li>' for x in SCREENS)
    return head("Earnings-quality rankings of SEC filers | Tickmark",
                f"Rank {len(rows):,} SEC filers by Beneish M-score, Altman Z'', Piotroski F-score, cash conversion or accruals. Not investment advice.",
                f"{base}screens/", "../", built) + f"""<section class="band"><div class="wrap prose">
<h1 style="font-size:clamp(30px,4vw,44px);font-weight:800;margin-bottom:10px">Rankings</h1>
<p class="callout">{esc(DISCLAIMER)}</p>
<ul>{items}</ul>
<p>The rankings cover {len(rows):,} companies, each from its latest annual report. Left out: companies with no current assets and no cost of revenue, data more than two years old, or a latest year that is not scored; their company pages still show the figures. <a href="../method/">How each model works and why it can misfire</a>.</p>
</div></section>
""" + foot("../", built)


METHOD = """<section class="band"><div class="wrap prose">
<h1 style="font-size:clamp(30px,4vw,44px);font-weight:800;margin-bottom:10px">How Tickmark screens a company</h1>
<p class="callout">{disc}</p>
<p>Tickmark reads each company's own annual-report figures (10-K, 20-F and 40-F, US GAAP or IFRS) from SEC EDGAR's XBRL data, compares the latest year with the one before, and runs five long-published screens. Each screen points at a part of the filing worth reading. None of them is a verdict.</p>

<h2 id="beneish">Beneish M-score</h2>
<p><b>In plain words:</b> eight ratios that compare this year with last: receivables against sales, gross margin, soft assets, sales growth, depreciation, overhead, leverage and accruals. Beneish (1999) fitted the weights on a sample of firms the study flagged for overstated earnings and on a comparison sample of other firms; on company pages these are the "flagged sample" and the "comparison sample". A score above the cut-off says a company's ratios resemble the flagged sample's, nothing about the company's conduct.</p>
<p><b>Formula:</b> <code>M = −4.84 + 0.920·DSRI + 0.528·GMI + 0.404·AQI + 0.892·SGI + 0.115·DEPI − 0.172·SGAI + 4.679·TATA − 0.327·LVGI</code></p>
<p><b>Thresholds:</b> above −1.78 the model screens high; below −2.22 it rarely flags a company. A ratio with missing inputs is set to a neutral 1.0 and labelled; with more than two missing, no score is shown. No score either when any of the eight ratios is outside 0.1 to 10 (TATA outside −1 to 1): these bounds are this site's rule, not the study's, because a ratio that far out comes from a figure near zero in one year.</p>
<p><b>Not scored across a break:</b> see <a href="#revenue">revenue, and which years are compared</a>. A gross margin outside −100% to 100% is shown as n/m, with the days figures built on cost of revenue.</p>
<p><b>Why it misfires:</b> fast growth alone pushes the score up (SGI has a large weight), so young and acquisitive companies often screen high. Acquisitions, disposals, a change of fiscal year or an accounting change move the ratios without any change in reporting quality. The study's sample was US manufacturers from the 1980s and 1990s.</p>

<h2 id="altman">Altman Z''</h2>
<p><b>In plain words:</b> a financial-distress score from four balance-sheet and profit ratios. This is the book-equity version for non-manufacturers, so it needs no share price.</p>
<p><b>Formula:</b> <code>Z'' = 6.56·X1 + 3.26·X2 + 6.72·X3 + 1.05·X4</code>, where X1 is working capital ÷ total assets, X2 retained earnings ÷ total assets, X3 operating income ÷ total assets and X4 book equity ÷ total liabilities.</p>
<p><b>Thresholds:</b> below 1.1 distress, 1.1 to 2.6 grey, above 2.6 safe. Scores below −100 come from total assets near zero and are shown as "below −100".</p>
<p><b>Why it misfires:</b> companies that pay out most of their earnings, or that repurchased a lot of stock, carry low or negative retained earnings and score low while being sound. Young companies with accumulated start-up losses do too. Operating income falls back to pre-tax income when a filer tags none.</p>
<p><b>Retained earnings must be tagged:</b> some filers, mostly on IFRS, tag no retained earnings for a year. Those years get no Z''. The figure is never derived from other equity lines.</p>

<h2 id="piotroski">Piotroski F-score</h2>
<p><b>In plain words:</b> nine pass-or-fail checks: profitable, positive operating cash, return on assets up, cash flow above net income, long-term leverage down, current ratio up, no new shares, gross margin up, asset turnover up.</p>
<p><b>Thresholds:</b> 0 to 9; 7 to 9 is strong, 0 to 3 weak. When a check has no data, the score is scaled to 9 from at least seven checks; with fewer, no score is shown.</p>
<p><b>Why it misfires:</b> it was built to sort cheap value stocks, and each check is a coin flip on a small change, so one unusual year can move the score by several points.</p>

<h2 id="cash-conversion">Cash conversion</h2>
<p><b>In plain words:</b> operating cash flow divided by net income. When profit keeps outrunning operating cash, the cash flow statement and working-capital notes explain the gap.</p>
<p><b>Thresholds:</b> below 0.8 is weak, above 1.1 strong. Left blank when net income is zero or negative, and when the ratio exceeds 10x because net income is near zero.</p>
<p><b>Why it misfires:</b> growing companies tie up cash in receivables and inventory; timing of tax payments and one-off gains also move it.</p>

<h2 id="accruals">Sloan accruals</h2>
<p><b>In plain words:</b> net income minus operating cash flow, divided by average total assets. Sloan (1996) studied how the accrual part of earnings differs from the cash part.</p>
<p><b>Thresholds:</b> above 10% of assets is high.</p>
<p><b>Why it misfires:</b> large non-cash items, such as gains on investments, and fast growth raise accruals for reasons unrelated to reporting quality.</p>

<h2 id="revenue">Revenue, and which years are compared</h2>
<p>Revenue is read with more care, because a filing can tag several revenue figures for one year and they are not always the same number. In order:</p>
<ol>
<li>Two tags that differ by exactly 1,000 or 1,000,000 times (within 0.5%) form a pair. Each pair is tested on its own, and the filing's own data must name one figure to set aside. Totals: when exactly one of the two ties to the arithmetic in step 3, the other is set aside; when this test alone decides, it may not keep a figure under 0.001 of the year's total assets, or over 100 times them, beside one inside that range, because a whole income statement tagged 1,000 times apart from the balance sheet still ties to itself. Years: take the nearest other year, earlier or later, where the two tags agree within 2%; when exactly one of them moved more than ten times against its own figure for that year, it is set aside. If neither test names a figure, if they name different ones, or if both figures of a pair are set aside by other pairs, the year gets no revenue. The page names the figure set aside and the test that set it aside.</li>
<li>A figure gross of excise taxes is dropped when the filing tags the excise, the excise is more than 2% of the net figure, and gross minus excise equals another revenue tag, so tobacco and beer makers stay net of excise.</li>
<li>The figure that ties to the filing's own arithmetic is the total: revenue minus a tagged cost of revenue equals the tagged gross profit, or revenue minus the tagged total costs (or total operating expenses) equals the tagged operating income. Such a tie does not count when its cost and its profit are both rounded at least 100 times more coarsely than the year's level: the middle of the year's net income, pre-tax income and operating cash flow, counted in trailing zeros (the coarser of the two when only two are tagged, and a figure of exactly 0 left out). Mitsubishi UFJ tags a net revenue, costs and operating income rounded to 0.1 billion yen beside a pre-tax income tagged to the million, and that operating income does not lead to the pre-tax income. When no tie counts, the figure for which revenue minus the tagged total costs plus the tagged nonoperating income equals the tagged pre-tax income, within 0.05%, is the total (Ares Management tags no operating income).</li>
<li>Failing that, a tag under half of the largest is a part of the total and is dropped (a filer can put a small line under a total-revenue tag).</li>
<li>Of the rest, the total-revenue tag (<code>Revenues</code>, or <code>Revenue</code> under IFRS) comes before revenue from contracts with customers, which leaves out lease, interest and hedging lines and can sit a little above or below the total.</li>
</ol>
<p>When step 5 decides and the other figure differs by more than 2%, the page names both figures under the numbers table, because the filing's tags do not settle which one is the income-statement total. The second figure can be a part of revenue (revenue from contracts beside a larger total) or a total that leaves out other income.</p>
<p>Two years are compared only when their fiscal years end 350 to 380 days apart, and, line by line, when one tag gives both figures: both years come from the same tag, or one of the two tags also reports the other year within 2% of the figure used there. A line that fails is left out of every year-over-year ratio and the page names it.</p>
<p>Not scored across a break: when revenue is zero or negative in either of two adjacent years, changes more than ten times between them, or comes from two tags that disagree, or when the years do not end 350 to 380 days apart, that year gets no Beneish or Piotroski score and no year-over-year finding, and the page says why.</p>
<p>A year with no revenue under the tags read is not a break, and neither is the year after it, even when that year's revenue is zero. It gets no M-score and the page says why; the checks that need no revenue still run.</p>

<h2 id="not-scored">Who is not scored, and why</h2>
<ul>
<li><b>No current assets and no cost of revenue.</b> Banks, insurers and some holding companies report this way, and the three models were built on industrial companies. Their pages show the figures with a caveat and no scores, and they are left out of the rankings.</li>
<li><b>Data more than two years old.</b> When the latest annual figures in SEC's XBRL data end more than two years before the build, the company stopped filing or SEC's data lags its newest report. Its page shows the figures and where the data stops, with no findings, and it is left out of the rankings.</li>
<li><b>A latest year that is not scored.</b> A break (above) in the newest year keeps the company out of the rankings; its page says why.</li>
<li><b>No revenue under the tags read.</b> That is not a break: the company stays in the rankings for the scores it has, with no Beneish M-score, because Altman, Piotroski, cash conversion and accruals do not depend on the year's revenue figure being comparable. Its page says why there is no M-score.</li>
<li><b>Preferred shares, warrants, units and rights.</b> Only common-share tickers get pages; search still finds the filer's page by any ticker SEC lists for it. A filer listed in SEC's ticker file with no common-share ticker is left out.</li>
<li><b>Funds and trusts.</b> Most file no annual-report financial statements in XBRL, so there is nothing to score.</li>
<li><b>Fewer than two annual reports.</b> Every screen compares two years, so new listings and filers with one annual report in SEC's XBRL data are left out.</li>
<li><b>Odd data.</b> A filer whose figures cannot be read is left out rather than shown with guesses.</li>
</ul>
<p id="stale">A company is marked stale when its latest annual figures in SEC's XBRL data end more than two years (730 days) before the nightly build: a fiscal year that ended on 31 December 2024 with nothing newer is marked stale from the build of 1 January 2027. Many foreign filers land there each January, because SEC's company-facts file lags their 20-F and 40-F filings: the newer report can be on EDGAR while the file still stops a year earlier. Their pages show the figures and where the data stops, with no findings and no place in the rankings.</p>

<h2 id="data">Where the figures come from</h2>
<p>Only annual-report facts are used, flow items must cover 350 to 380 days, and when a year is reported more than once the latest filing wins, so restatements replace originals. Each company is read in one reporting currency. XBRL tags vary by filer: check the filing before relying on any single figure. On each company page, revenue, net income, operating cash flow and total assets link to the filing's index page on SEC EDGAR. Those links are built from EDGAR's address pattern and the accession number in SEC's data; they were not opened when the site was built.</p>
<p>The sitemap lists the home page, the rankings, this page and one page per company; pages for another ticker SEC lists under the same filer point at the company's page and are marked noindex, as is the not-found page. Search engines read robots.txt only at a domain's root, so this site's copy, which sits under a path, is a pointer for people; the sitemap has to be submitted to a search engine directly.</p>

<h2 id="open-data">Open data</h2>
<p>Every figure is free to reuse. Column names are stable: new columns are only ever added at the end.</p>
<ul>
<li>All companies, one row each: <a href="../data/summary.csv"><code>data/summary.csv</code></a>. Columns: <code>{summary}</code>.</li>
<li>One company, one row per fiscal year: <code>csv/&lt;ticker&gt;.csv</code>, for example <a href="../csv/aapl.csv"><code>csv/aapl.csv</code></a>. Columns: <code>{company}</code>.</li>
<li><code>revenue_other_total</code>: a second revenue figure the filing tags for that year under another tag, more than 2% away from <code>revenue</code>, when the filing's own arithmetic does not settle which one is the income-statement total. It can be a part of revenue or another total. Blank otherwise.</li>
<li>Ratios are decimals (0.25 is 25%). Amounts are in the company's reporting currency, in the <code>currency</code> column.</li>
<li>Google Sheets: <code>=IMPORTDATA("{base}data/summary.csv")</code>. Excel: Data, From Web, paste the same address (Power Query).</li>
</ul>
<p>Source code and issue tracker: <a href="{repo}">{repo}</a>.</p>
</div></section>
"""


def method_page(built, base=BASE_URL):
    return head("How Tickmark screens earnings quality: Beneish, Altman, Piotroski, accruals | Tickmark",
                "Each model in plain language with its formula and thresholds, why it can misfire, and who is not scored. Not investment advice.",
                f"{base}method/", "../", built) + METHOD.format(
        disc=esc(DISCLAIMER), summary=", ".join(SUMMARY_COLS), company=", ".join(COMPANY_COLS), base=esc(base), repo=REPO) + foot("../", built)


def not_found(built, base=BASE_URL):
    root = urlparse(base).path  # served at any missing path, so links are absolute
    return head("Page not found | Tickmark", "This page does not exist.", base, root, built).replace(
        '<link rel="canonical"', '<meta name="robots" content="noindex"><link rel="canonical"') + f"""<section class="band"><div class="wrap">
<h1>Page not found</h1><p class="empty">Search for a company above, or start from the <a href="{root}">home page</a> or the <a href="{root}screens/">rankings</a>.</p>
</div></section>
""" + foot(root, built)


def sitemap(urls, built):
    body = "".join(f"<url><loc>{esc(u)}</loc><lastmod>{esc(built)}</lastmod></url>\n" for u in urls)
    return f'<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n{body}</urlset>\n'


def robots(base=BASE_URL):
    return f"User-agent: *\nAllow: /\nSitemap: {base}sitemap.xml\n"


def _cell(v):
    """CSV value. Text that a spreadsheet would run as a formula gets a leading apostrophe."""
    if isinstance(v, str) and v[:1] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + v
    return "" if v is None else v


def csv_text(cols, rows):
    fh = io.StringIO()
    w = csv.writer(fh)
    w.writerow(cols)
    w.writerows([_cell(v) for v in r] for r in rows)
    return fh.getvalue()


def write_csv(path, cols, rows):
    Path(path).write_bytes(csv_text(cols, rows).encode())


def company_rows(c):
    acc = lambda y: (y.get("src") or {}).get("rev")
    return [[y["end"], c.get("currency"), y.get("rev"), y.get("ni"), y.get("cfo"), y.get("ta"), _r(y.get("growth"), 6),
             _r(y.get("gm"), 6), _r(y.get("cash_conv"), 6), _r(y.get("accruals"), 6), _r(y.get("dso"), 2), _r(y.get("dio"), 2),
             _r(y.get("dpo"), 2), _r(y.get("m"), 4), _r(y.get("z"), 4), y.get("f"),
             acc(y) if acc(y) and ACCN.fullmatch(acc(y)) else None, y.get("rev_other")] for y in c["years"]]


def summary_row(c, s, base=BASE_URL):
    last = c["years"][-1]
    return [c["ticker"], c["cik"], c["name"], f"{base}c/{s}/", f"{base}csv/{s}.csv", c.get("taxonomy"), c.get("form"),
            c.get("currency"), last["end"], level(c), sum(f["level"] == "red" for f in c["flags"]),
            sum(f["level"] == "amber" for f in c["flags"]), _r(last.get("m"), 4), _r(last.get("z"), 4),
            last.get("f"), _r(last.get("cash_conv"), 6), _r(last.get("accruals"), 6),
            last.get("rev"), last.get("ni"), int(bool(c["financial"])), int(bool(c.get("stale"))), last.get("rev_other")]
