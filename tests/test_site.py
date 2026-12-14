import csv
import html as html_lib
import json
import re
import tempfile
import unittest
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

from tickmark import site
from tickmark.analyze import extract, flags, metrics
from tests.test_analyze import BANNED, BASE as B0, PROFILES, row
from tickmark.bulk import build
from tests.test_bulk import facts

BASE = "https://example.test/tm/"
NASTY = 'Beta <b>& "Q" \'x\'</b>'


class Slugs(unittest.TestCase):
    def test_share_class_punctuation(self):
        self.assertEqual(site.slug("BRK.B"), "brk-b")
        self.assertEqual(site.slug("BF-B"), "bf-b")
        self.assertEqual(site.slug("AAPL"), "aapl")

    def test_unique_and_safe(self):
        s = site.assign_slugs([("BRK-B", 1), ("BRK.B", 2), ("...", 3), ("BRK-B-2", 4), ("BRK-B", 1), ("BRK-B", 5)])
        self.assertEqual(s["BRK-B", 1], "brk-b")
        self.assertEqual(s["BRK.B", 2], "brk-b-2")  # clash: CIK appended
        self.assertEqual(s["...", 3], "3")  # nothing usable left: the CIK
        self.assertEqual(s["BRK-B-2", 4], "brk-b-2-4")
        self.assertEqual(s["BRK-B", 5], "brk-b-5")  # same ticker on two companies: two pages
        self.assertEqual(len(set(s.values())), len(s))
        self.assertTrue(all(c.isalnum() or c == "-" for v in s.values() for c in v))


class RetainedEarnings(unittest.TestCase):
    def test_no_altman_without_tagged_retained_earnings(self):
        """An IFRS filer that tags its equity lines but no retained earnings gets no Z'': nothing is derived."""
        fact = lambda y, v, flow=False: {"val": v, "end": f"{y}-12-31", "filed": f"{y + 1}-04-01", "form": "20-F",
                                         **({"start": f"{y}-01-01"} if flow else {})}
        tags = {"Revenue": {"units": {"EUR": [fact(y, 100, True) for y in (2023, 2024)]}}}
        parts = dict(EquityAttributableToOwnersOfParent=500, IssuedCapital=100, SharePremium=50, OtherReserves=30,
                     CurrentAssets=200, CurrentLiabilities=100, Assets=900, Liabilities=400, ProfitLossFromOperatingActivities=50)
        for k, v in parts.items():
            tags[k] = {"units": {"EUR": [fact(y, v, k.startswith("ProfitLoss")) for y in (2023, 2024)]}}
        rows = extract({"facts": {"ifrs-full": tags}})[0]
        self.assertEqual([r["re"] for r in rows], [None, None])
        self.assertEqual([y["z"] for y in metrics(rows)], [None, None])


class BreakNote(unittest.TestCase):
    def test_page_says_why_a_year_is_not_scored_and_ranking_leaves_it_blank(self):
        years = metrics([row(**B0), row(**{**B0, "end": "2025-12-31", "rev": 1100.0, "cogs": 660.0})])
        c = {"ticker": "JUMP", "cik": 9, "name": "Jump Co", "financial": False, "years": years, "currency": "USD",
             "form": "10-K", "taxonomy": "us-gaap", "flags": [{"level": l, "title": t, "detail": d} for l, t, d in flags(years, False)]}
        html = site.company_page(c, "jump", [], "2026-12-07", BASE)
        self.assertIn("Not scored for the year ended 2025-12-31: revenue changed more than ten times", html)
        self.assertIsNone(site.screen_row(c, "jump"))  # a year that is not scored is not ranked
        self.assertEqual(site.company_rows(c)[1][site.COMPANY_COLS.index("beneish_m")], None)


class Ranking(unittest.TestCase):
    rows = [["a", "A", "Acme", "red", "2024-12-31", -1.0, 3.0, 5, 1.2, 0.01],
            ["b", "B", "Bolt", "green", "2024-12-31", -3.0, 0.5, 8, None, 0.2],
            ["c", "C", "Ceres", "none", "2024-12-31", None, 2.0, None, 0.4, None],
            ["d", "D", "Alder", "amber", "2024-12-31", -1.0, 9.0, 2, 0.9, -0.1]]

    def test_beneish_highest_first_ties_by_name_unscored_left_out(self):
        self.assertEqual([r[0] for r in site.ranked(self.rows, "m", True)], ["a", "d", "b"])  # Acme, Alder tie on -1.0

    def test_altman_lowest_first(self):
        self.assertEqual([r[0] for r in site.ranked(self.rows, "z", False)], ["b", "c", "a", "d"])

    def test_altman_scores_below_minus_100_go_last(self):
        rows = self.rows + [["e", "E", "Ebb", "red", "2024-12-31", None, -150.0, None, None, None]]
        self.assertEqual([r[0] for r in site.ranked(rows, "z", False)], ["b", "c", "a", "d", "e"])

    def test_ties_are_ordered_by_name(self):
        rows = [["z", "Z", "Zed", "red", "2024-12-31", -1.0, 1.0, 5, 1.0, 0.1], ["a", "A", "Abe", "red", "2024-12-31", -1.0, 1.0, 5, 1.0, 0.1]]
        for field, desc in (("m", True), ("z", False), ("acc", True)):
            self.assertEqual([r[0] for r in site.ranked(rows, field, desc)], ["a", "z"])

    def test_rows_hold_the_rounded_figure_the_pages_print(self):
        c, _ = company({})
        c["years"][-1].update(m=-1.23456, z=2.34567, cash_conv=0.98765, accruals=0.70251)
        r = site.screen_row(c, "prof")
        self.assertEqual(r[5:], [-1.23, 2.35, c["years"][-1]["f"], 0.99, 0.703])
        c["years"][-1].update(m=1e100, z=-1e21)
        self.assertEqual(site.screen_row(c, "prof")[5:7], [None, None])

    def test_static_ranking_shows_at_most_the_first_100_rows_and_escapes_tickers(self):
        rows = [[f"s{i}", f"T{i}", f"N{i:03}", "green", "2024-12-31", -float(i), 1.0, 5, 1.0, 0.1] for i in range(150)]
        rows[0][1] = "<X>"
        html = site.screen_page("beneish", "2026-06-01", rows, BASE)
        self.assertEqual(html.count('<tr><td>'), 100)
        self.assertIn("Showing the first 100 of 150", html)
        self.assertIn("<td>&lt;X&gt;</td>", html)


class Pages(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dir = Path(tempfile.mkdtemp())
        f1 = facts("Alpha Corp", 100)
        for fs in f1["facts"]["us-gaap"].values():
            for x in fs["units"]["USD"]:
                x["accn"] = "0000000001-25-000001"
        with zipfile.ZipFile(cls.dir / "f.zip", "w") as z:
            z.writestr("CIK0000000001.json", json.dumps(f1))
            z.writestr("CIK0000000002.json", json.dumps(facts(NASTY, 50)))
            z.writestr("CIK0000000004.json", json.dumps(facts("=HYPERLINK(1)", 70)))
            z.writestr("CIK0000000005.json", json.dumps(facts("Edison Sub Co", 90)))
        (cls.dir / "t.json").write_text(json.dumps({
            "0": {"cik_str": 1, "ticker": "ALPH", "title": "Alpha"},
            "1": {"cik_str": 2, "ticker": "BRK.B", "title": "Beta"},
            "2": {"cik_str": 1, "ticker": "ALPH-B", "title": "Alpha"},
            "3": {"cik_str": 4, "ticker": "EQ", "title": "Eq"},
            "4": {"cik_str": 1, "ticker": "ALPH-PA", "title": "Alpha"},  # preferred share: no page, not in search
            "5": {"cik_str": 5, "ticker": "SCE-PM", "title": "Edison Parent"},  # only preferred listed: left out
            "6": {"cik_str": 5, "ticker": "EDSNP", "title": "Edison Parent"},
            "7": {"cik_str": 5, "ticker": "EDSNO", "title": "Edison Parent"},
        }))
        cls.out = cls.dir / "site"
        build(cls.dir / "f.zip", cls.dir / "t.json", cls.out, min_companies=1, min_ifrs=0, min_ranked=0, base=BASE, built="2024-06-01")

    def test_company_page_has_its_own_meta_and_disclaimer(self):
        html = (self.out / "c" / "alph" / "index.html").read_text()
        self.assertIn("<title>Alpha Corp (ALPH) earnings quality", html)
        self.assertIn(f'<link rel="canonical" href="{BASE}c/alph/">', html)
        self.assertIn('property="og:title"', html)
        self.assertIn('application/ld+json', html)

        self.assertIn("https://www.sec.gov/Archives/edgar/data/1/000000000125000001/0000000001-25-000001-index.htm", html)
        self.assertIn('href="../../assets/site.css', html)

    def test_second_ticker_points_at_the_canonical_page(self):
        html = (self.out / "c" / "alph-b" / "index.html").read_text()
        self.assertIn(f'<link rel="canonical" href="{BASE}c/alph/">', html)
        self.assertIn('url=../alph/', html)
        self.assertIn("ALPH-B is listed in SEC's ticker file under Alpha Corp:", html)
        self.assertNotIn("share class", html)
        self.assertIn('<meta name="robots" content="noindex">', html)
        nasty = site.redirect_page("<T>", "x", NASTY, BASE)
        self.assertIn("&lt;T&gt; is listed in SEC's ticker file under Beta &lt;b&gt;", nasty)
        self.assertIn('<meta name="robots" content="noindex">', (self.out / "404.html").read_text())

    def test_names_are_escaped_everywhere(self):
        pages = [self.out / "c" / "brk-b" / "index.html", self.out / "screens" / "cash-conversion" / "index.html",
                 self.out / "screens" / "accruals" / "index.html"]
        for p in pages:
            html = p.read_text()
            self.assertNotIn("<b>&", html, p)
            self.assertNotIn('"Q"', html.split("application/ld+json")[0], p)
        html = pages[0].read_text()
        self.assertIn("Beta &lt;b&gt;&amp; &quot;Q&quot; &#x27;x&#x27;&lt;/b&gt;", html)
        ld = html.split('<script type="application/ld+json">')[1].split("</script>")[0]
        self.assertNotIn("<", ld)
        self.assertEqual(json.loads(ld)["about"]["name"], NASTY)

    def test_sitemap_lists_canonical_pages_only(self):
        ns = {"s": "http://www.sitemaps.org/schemas/sitemap/0.9"}
        urls = [u.text for u in ET.parse(self.out / "sitemap.xml").getroot().findall("s:url/s:loc", ns)]
        self.assertIn(BASE, urls)
        self.assertIn(f"{BASE}c/alph/", urls)
        self.assertIn(f"{BASE}c/brk-b/", urls)
        self.assertIn(f"{BASE}screens/beneish/", urls)
        self.assertIn(f"{BASE}method/", urls)
        self.assertNotIn(f"{BASE}c/alph-b/", urls)
        self.assertIn(f"Sitemap: {BASE}sitemap.xml", (self.out / "robots.txt").read_text())
        self.assertTrue((self.out / "404.html").read_text().count('href="/tm/screens/"'))

    def test_csv_columns_and_rows(self):
        with open(self.out / "csv" / "alph.csv", newline="") as fh:
            rows = list(csv.reader(fh))
        self.assertEqual(rows[0], site.COMPANY_COLS)
        self.assertEqual([r[0] for r in rows[1:]], ["2022-12-31", "2023-12-31"])
        self.assertEqual(rows[2][site.COMPANY_COLS.index("revenue")], "110.00000000000001")
        self.assertEqual(rows[2][site.COMPANY_COLS.index("revenue_filing_accession")], "0000000001-25-000001")
        with open(self.out / "data" / "summary.csv", newline="") as fh:
            summary = list(csv.DictReader(fh))
        self.assertEqual(list(summary[0]), site.SUMMARY_COLS)
        names = {r["ticker"]: r["name"] for r in summary}
        self.assertEqual(names["BRK.B"], NASTY)
        self.assertEqual(names["EQ"], "'=HYPERLINK(1)")  # a spreadsheet must not run it as a formula
        self.assertEqual({r["ticker"]: r["page_url"] for r in summary}["ALPH"], f"{BASE}c/alph/")

    def test_index_carries_the_slug_and_home_keeps_hash_links(self):
        index = json.loads((self.out / "data" / "index.json").read_text())
        self.assertEqual(index[1][0::4], ["BRK.B", "brk-b"])
        self.assertEqual(index[2][4], "alph")  # second share class -> the company's canonical page
        home = (self.out / "index.html").read_text()
        self.assertIn("location.hash", home)
        self.assertIn(f'<link rel="canonical" href="{BASE}">', home)
        self.assertIn('href="screens/"', home)

    def test_disclaimer_is_beside_the_results(self):
        line = "A model flag, not an accusation, and not investment advice."
        company = (self.out / "c" / "alph" / "index.html").read_text()
        self.assertIn(line, company.split("<footer")[0])
        self.assertLess(company.index(line), company.index('class="kpis"'))  # above the scores, not only in the footer
        ranking = (self.out / "screens" / "beneish" / "index.html").read_text()
        self.assertLess(ranking.index(line), ranking.index("<table"))

    def test_no_accusing_or_advice_words(self):
        bad = re.compile(r"manipulat|fraud|\b(buy|buys|buying|sell|sells|selling|avoid|watch)\b", re.I)
        for p in self.out.rglob("*"):
            if p.is_file() and p.suffix in (".html", ".csv", ".json", ".js", ".css", ".xml", ".txt"):
                self.assertIsNone(bad.search(p.read_text()), p)
        self.assertIsNone(bad.search((Path(site.__file__).with_name("template.html")).read_text()))

    def test_preferred_warrant_and_unit_tickers_get_no_page(self):
        self.assertFalse((self.out / "c" / "alph-pa").exists())
        self.assertFalse((self.out / "c" / "sce-pm").exists())
        self.assertFalse((self.out / "c" / "edsnp").exists())
        tickers = [r[0] for r in json.loads((self.out / "data" / "index.json").read_text())]
        self.assertNotIn("ALPH-PA", tickers)
        self.assertNotIn("SCE-PM", tickers)
        index = json.loads((self.out / "data" / "index.json").read_text())
        self.assertEqual(index[0][5], ["ALPH-PA"])  # search finds Alpha's page by its preferred ticker
        self.assertEqual([len(r) for r in index[1:]], [5, 5, 5])
        self.assertNotIn("SCE-PM", json.dumps(index))  # its filer has no page, so nothing to find
        self.assertEqual(site_common(["GOOGL", "GOOG", "GOOGN", "JPM-PC", "BAC", "BACRP", "ABCDW", "XYZU", "BF-B", "NSARO", "NSARP"]),
                         ["GOOGL", "GOOG", "BAC", "XYZU", "BF-B"])

    def test_every_page_has_a_content_security_policy_that_allows_its_scripts(self):
        import base64, hashlib
        pages = [p for p in self.out.rglob("*.html")]
        self.assertGreater(len(pages), 10)
        for p in pages:
            html = p.read_text()
            m = re.search(r'<meta http-equiv="Content-Security-Policy" content="([^"]+)">', html)
            self.assertIsNotNone(m, p)
            self.assertIn("script-src 'self'", m.group(1))
            self.assertNotRegex(m.group(1), r"https?:|font-src")  # every page loads from its own host only
            self.assertNotRegex(html, r'<(script|img)[^>]+src="(https?:)?//|<link(?![^>]*rel="canonical")[^>]+href="(https?:)?//', p)
            self.assertLess(html.index("Content-Security-Policy"), html.find("<script") if "<script" in html else len(html))
            self.assertNotRegex(html, r"<[^>]+\son[a-z]+=", p)  # no inline event handlers
            for body in re.findall(r"<script>(.*?)</script>", html, re.S):  # inline scripts must be allowed by hash
                digest = base64.b64encode(hashlib.sha256(body.encode()).digest()).decode()
                self.assertIn(f"'sha256-{digest}'", m.group(1), p)
        self.assertEqual(len(re.findall(r"<script>", (self.out / "index.html").read_text())), 2)

    def test_headings_do_not_skip_a_level_and_table_headers_have_scope(self):
        for p in [self.out / "c" / "alph" / "index.html", self.out / "screens" / "beneish" / "index.html",
                  self.out / "method" / "index.html", self.out / "screens" / "index.html"]:
            html = p.read_text()
            levels = [int(h) for h in re.findall(r"<h([1-6])[ >]", html)]
            self.assertEqual(levels[0], 1, p)
            self.assertTrue(all(b <= a + 1 for a, b in zip(levels, levels[1:])), (p, levels))
            self.assertNotRegex(html, r"<th(?![^>]*scope=)[ >]", p)

    def test_meta_description_keeps_the_advice_line(self):
        c = {"name": "A Very Long Company Name Holdings International Incorporated Group of Subsidiaries", "ticker": "LONG",
             "form": "20-F", "years": [{"end": "2025-12-31", "m": -1.5, "z": -5000.0, "f": 3}]}
        d = site.describe(c)
        self.assertLessEqual(len(d), 160)
        self.assertTrue(d.endswith(" Not investment advice."), d)
        self.assertIn("below −100", site.describe({**c, "name": "Short"}))

    def test_meta_descriptions_fit_in_160_characters(self):
        for p in self.out.rglob("*.html"):
            for d in re.findall(r'<meta name="description" content="([^"]*)"', p.read_text()):
                self.assertLessEqual(len(html_lib.unescape(d)), 160, p)

    def test_static_pages_open_with_the_top_note(self):
        html = (self.out / "c" / "alph" / "index.html").read_text()
        self.assertIn('<body class="static">\n' + site.TOP_NOTE + "\n<header", html)
        self.assertIn("Some figures can be off.", site.TOP_NOTE)

    def test_ranking_json_and_static_rows(self):
        data = json.loads((self.out / "screens" / "screens.json").read_text())
        self.assertEqual(data["cols"], site.SCREEN_COLS)
        self.assertEqual(len(data["rows"]), 3)
        html = (self.out / "screens" / "cash-conversion" / "index.html").read_text()
        self.assertIn('href="../../c/alph/"', html)
        self.assertIn("not an accusation", html)


def site_common(tickers):
    from tickmark.bulk import common
    return common(tickers)


def company(cur, financial=False, end=None, built="2026-06-01"):
    """A company page for the latest year cur (a PROFILES entry), compared with row(**B0)."""
    prev = row(**B0)
    rows = [dict(prev, end="2024-12-31"), dict(row(**{**B0, **cur}), end=end or "2025-12-31")]
    years = metrics(rows, financial)
    c = {"ticker": "PROF", "cik": 7, "name": "Profile Co", "financial": financial, "years": years, "currency": "USD",
         "form": "10-K", "taxonomy": "us-gaap", "flags": [{"level": l, "title": t, "detail": d} for l, t, d in flags(years, financial)]}
    return c, site.company_page(c, "prof", [], built, BASE)


class Wording(unittest.TestCase):
    """Pages that carry every finding the models write: no accusing or advice words, the disclaimer on screen."""
    def test_rendered_pages_state_measures_not_accusations_or_advice(self):
        seen = ""
        for cur in PROFILES:
            c, html = company(cur)
            seen += html
            self.assertIsNone(BANNED.search(html), cur)
            tag = re.search(r"<p([^>]*)>A model flag, not an accusation, and not investment advice\.", html)
            self.assertIsNotNone(tag)
            self.assertNotRegex(tag.group(1), r"hidden|style=|aria-hidden")
            self.assertLess(tag.start(), html.index('class="kpis"'))
        for want in ('aria-label="Red flag"', "screens high", "distress zone", "red flags from FY25 10-K data", "below −100"):
            self.assertIn(want, seen)  # the wording under test was really rendered
        ranking = site.screen_page("beneish", "2026-06-01", [site.screen_row(company(x)[0], "prof") for x in PROFILES], BASE)
        self.assertIsNone(BANNED.search(ranking))
        callout = re.search(r'<p class="callout">([^<]*)</p>', ranking).group(1)
        self.assertIn("A model flag, not an accusation, and not investment advice.", callout)
        self.assertLess(ranking.index(callout), ranking.index("<table"))

    def test_disclaimer_class_is_not_hidden_by_the_stylesheet(self):
        css = site.css()
        for cls in ("disc", "callout"):
            for rule in re.findall(r"\." + cls + r"\{([^}]*)\}", css):
                self.assertNotRegex(rule, r"display\s*:\s*none|visibility\s*:\s*hidden|opacity\s*:\s*0[;}]|font-size\s*:\s*0")

    def test_source_has_no_accusing_or_advice_words(self):
        """Catches wording in branches the fixtures never reach."""
        for name in ("site.py", "site.js", "template.html", "analyze.py", "bulk.py"):
            text = Path(site.__file__).with_name(name).read_text()
            text = re.sub(r"BANNED = .*", "", text)
            self.assertIsNone(BANNED.search(text), (name, BANNED.search(text)))


class Edges(unittest.TestCase):
    def test_no_change_vs_prior_across_a_break(self):
        c, html = company({"rev": 1100.0, "cogs": 660.0})  # revenue up eleven times, a year apart
        self.assertIn("revenue changed more than ten times", html)
        self.assertIsNotNone(c["years"][-1]["z"])
        self.assertNotIn("vs prior", html)
        self.assertIn("vs prior", company({"ni": 12.0})[1])  # an ordinary pair still shows it

    def test_two_revenue_totals_named_under_the_numbers_and_in_the_csv(self):
        c, _ = company({})
        c["years"][-1]["rev_other"] = 95.0
        html = site.company_page(c, "prof", [], "2026-06-01", BASE)
        self.assertIn("The filing also tags revenue under a second tag with a different figure for FY25 ($100 and $95). This page uses the first figure of each pair.", html)
        self.assertEqual(site.company_rows(c)[-1][site.COMPANY_COLS.index("revenue_other_total")], 95.0)

    def test_missing_revenue_is_not_a_break_and_stays_ranked(self):
        c, html = company({"rev": None})
        last = c["years"][-1]
        self.assertIsNone(last.get("break"))
        self.assertIn("no full-year revenue under the XBRL tags this site reads", html)
        r = site.screen_row(c, "prof")
        self.assertIsNone(r[site.SCREEN_COLS.index("m")])
        self.assertIsNotNone(r[site.SCREEN_COLS.index("f")])

    def test_method_page_and_readme_state_the_same_revenue_rules(self):
        import html as h
        readme = (Path(site.__file__).parent.parent / "README.md").read_text()
        sec = readme[readme.index("- Revenue is read with more care"):readme.index("- A gross margin outside -100%")]
        page = h.unescape(re.sub(r"<[^>]+>", "", site.method_page("2026-06-01", BASE)))
        for line in sec.splitlines():
            text = re.sub(r"^\s*(-|\d\.)\s*", "", line).replace("`", "").strip()
            if text:
                self.assertIn(text, page)

    def test_known_limits_match_the_interactive_page(self):
        self.assertIn(site.KNOWN_LIMITS, site.TEMPLATE.read_text())
        self.assertIn(site.esc(site.KNOWN_LIMITS), site.method_page("2026-06-01", BASE))

    def test_no_cash_conversion_chart_without_current_assets_and_cost_of_revenue(self):
        c, html = company({"ca": None, "cogs": None}, financial=True)
        self.assertNotIn("below 0.8 is weak", html)
        self.assertNotIn('class="spark"', html)
        self.assertIsNone(site.screen_row(c, "prof"))

    def test_overlapping_periods_get_no_year_over_year_figure_and_say_why(self):
        c, html = company({}, end="2025-06-30")
        self.assertIn("ends 181 days earlier, not about a year earlier", html)
        self.assertNotIn("vs prior", html)
        self.assertIsNone(c["years"][-1]["growth"])
        self.assertIsNone(site.screen_row(c, "prof"))

    def test_stale_company_gets_no_flags_no_ranking_and_says_where_data_stops(self):
        out = Path(tempfile.mkdtemp())
        with zipfile.ZipFile(out / "f.zip", "w") as z:
            z.writestr("CIK0000000001.json", json.dumps(facts("Alpha Corp", 100)))
        (out / "t.json").write_text(json.dumps({"0": {"cik_str": 1, "ticker": "ALPH", "title": "Alpha"}}))
        build(out / "f.zip", out / "t.json", out / "site", min_companies=1, min_ifrs=0, min_ranked=0, base=BASE, built="2026-01-05")
        html = (out / "site" / "c" / "alph" / "index.html").read_text()
        self.assertIn("data for this company stops at FY23", html)
        self.assertIn("no findings", html)
        self.assertEqual(json.loads((out / "site" / "screens" / "screens.json").read_text())["rows"], [])
        self.assertEqual(json.loads((out / "site" / "data" / "1.json").read_text())["flags"], [])


class Checks(unittest.TestCase):
    def test_csv_guard_covers_every_formula_lead(self):
        for v in ("=1", "+1", "-1", "@SUM(1)", "\tx", "\rx"):
            self.assertEqual(site._cell(v), "'" + v)
        self.assertEqual(site._cell("ok"), "ok")

    def test_filing_links_need_a_whole_accession_number(self):
        self.assertIsNotNone(site.filing_url(1, "0000000001-25-000001"))
        for bad in ("x", "0000000001-25-000001x", "0000000001-25-00000", "../../evil"):
            self.assertIsNone(site.filing_url(1, bad), bad)
        c, _ = company({})
        c["years"][-1]["src"] = {"rev": "0000000001-25-000001x"}
        self.assertIsNone(site.company_rows(c)[-1][site.COMPANY_COLS.index("revenue_filing_accession")])

    def test_a_company_with_no_findings_has_level_none(self):
        self.assertEqual(site.level({"flags": []}), "none")
        self.assertEqual(site.level({"flags": [{"level": "green"}]}), "green")

    def test_altman_below_minus_100_has_no_change_vs_prior(self):
        c, html = company({"ta": 0.01, "ca": 0.005, "re": 0.0, "ebit": 0.0})  # latest Z'' far below -100
        self.assertLess(c["years"][-1]["z"], site.FLOOR)
        kpi = re.search(r"<span>Altman Z''</span><b>([^<]*)</b>(<i[^>]*>[^<]*</i>)?", html)
        self.assertEqual((kpi.group(1), kpi.group(2)), ("below −100", None))
        c, _ = company({})
        c["years"][0]["z"] = -5000.0  # the year before was below -100: no change is shown from it
        html = site.company_page(c, "prof", [], "2026-06-01", BASE)
        self.assertIsNone(re.search(r"<span>Altman Z''</span><b>[^<]*</b><i", html))
        self.assertIsNotNone(re.search(r"<span>Cash conversion</span><b>[^<]*</b><i", html))

    def stale(self):
        c, _ = company({"ni": -5.0, "cfo": -1.0})  # some Piotroski checks fail
        c.update(stale=True, flags=[])
        return c, site.company_page(c, "prof", [], "2026-06-01", BASE)

    def test_stale_page_says_where_data_stops_and_labels_no_red_flag(self):
        c, html = self.stale()
        self.assertIn("No findings: SEC's data for this company stops at FY25", html)
        self.assertIn('<p class="old">SEC\'s data for this company stops at FY25.', html)
        self.assertIn('aria-label="Check not passed"', html)
        self.assertNotIn('aria-label="Red flag"', html)  # a failed check is not a flag, and the headline says 0 flags
        self.assertEqual(site.summary_row(c, "prof")[site.SUMMARY_COLS.index("data_over_two_years_old")], 1)
        self.assertEqual(site.summary_row(company({})[0], "prof")[site.SUMMARY_COLS.index("data_over_two_years_old")], 0)

    def test_flag_text_and_other_tickers_are_escaped(self):
        c, _ = company({})
        c["flags"] = [{"level": "red", "title": "<i>T</i>", "detail": "<i>D</i>"}]
        html = site.company_page(c, "prof", [("<O>", "o")], "2026-06-01", BASE)
        for raw in ("<i>T</i>", "<i>D</i>", "<O>"):
            self.assertNotIn(raw, html)
        self.assertIn("&lt;O&gt;", html)

    def test_titles_name_only_the_scores_the_page_has(self):
        c, html = company({})
        self.assertIn("earnings quality FY25: Beneish, Altman, Piotroski | Tickmark</title>", html)
        c, html = company({"ca": None, "cogs": None}, financial=True)
        title = re.search(r"<title>([^<]*)</title>", html).group(1)
        self.assertNotRegex(title, "Beneish|Altman|Piotroski")
        self.assertEqual(title, "Profile Co (PROF) earnings quality FY25 | Tickmark")

    def test_long_names_wrap_and_the_flag_filter_is_tall_enough(self):
        css = site.css()
        self.assertIn("overflow-wrap:anywhere", re.search(r"\.slab h1\{([^}]*)\}", css).group(1))
        self.assertRegex(re.search(r"\.tools input,\.tools select\{([^}]*)\}", css).group(1), r"(?<!-)height:44px")

    def test_no_page_asks_another_host_for_fonts(self):
        page = site.TEMPLATE.read_text()
        self.assertNotIn("fonts.g", page)
        self.assertNotIn("fonts.g", site.CSP)

    def test_method_page_and_readme_say_when_a_company_is_stale(self):
        import html as h
        readme = (Path(site.__file__).parent.parent / "README.md").read_text()
        para = next(l for l in readme.splitlines() if l.startswith("A company is marked stale"))
        page = h.unescape(re.sub(r"<[^>]+>", "", site.method_page("2026-06-01", BASE)))
        self.assertIn(para.split(" The build refuses")[0], page)
        self.assertIn("each January", para)
        self.assertIn('<p id="stale">', site.method_page("2026-06-01", BASE))


def contrast(a, b):
    def lum(h):
        h = h[1:] if len(h) == 7 else "".join(x * 2 for x in h[1:])  # #fff -> ffffff
        c = [int(h[i:i + 2], 16) / 255 for i in (0, 2, 4)]
        c = [v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4 for v in c]
        return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]
    hi, lo = sorted((lum(a), lum(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


class Access(unittest.TestCase):
    """Accessibility audit 2026-12-11: what the static markup must carry."""
    def test_the_numbers_table_holds_each_chart_s_series(self):
        c, html = company({})
        self.assertEqual(html.count('<svg class="spark"'), 4)
        self.assertNotIn("aria-describedby=\"nums\"", html)  # the label and the named table say it; a flat copy did not help
        table = re.search(r'<table aria-labelledby="hn">.*?</table>', html, re.S).group(0)
        for label, k, d in (("Beneish M-score", "m", 2), ("Altman Z''", "z", 2), ("Piotroski F-score", "f", 0)):
            row = re.search(rf'<tr><th scope="row">{re.escape(label)}</th>(.*?)</tr>', table).group(1)
            self.assertEqual(re.findall(r"<td>(.*?)</td>", row), [site.num(y[k], d) if y.get(k) is not None else site.DASH for y in c["years"]])

    def test_tables_are_named_by_their_heading_and_wide_ones_scroll_by_keyboard(self):
        for html in (company({})[1], site.screen_page("altman", "2026-06-01", [["a", "A", "Ace", "red", "2024-12-31", -1.0, 1.0, 5, 1.0, 0.1]], BASE)):
            tables = re.findall(r"<table[^>]*>", html)
            self.assertTrue(tables)
            for t in tables:
                hid = re.search(r'aria-labelledby="(\w+)"', t).group(1)
                self.assertRegex(html, rf'<h[12] id="{hid}"')
            scrollers = re.findall(r'<div class="scroll[^>]*>', html)
            self.assertEqual(len(scrollers), len(tables))
            for s in scrollers:
                self.assertIn('tabindex="0" role="region" aria-label="', s)

    def test_empty_and_meaningless_figures_have_words(self):
        c, html = company({})
        c["years"][-1].update(nm=["gm"], dso=None)
        html = site.company_page(c, "prof", [], "2026-06-01", BASE)
        self.assertNotIn("<td>–</td>", html)
        self.assertNotIn("<td>n/m</td>", html)
        self.assertIn(f"<td>{site.DASH}</td>", html)
        self.assertIn(f"<td>{site.NM}</td>", html)
        rank = site.screen_page("beneish", "2026-06-01", [["a", "A", "Ace", "red", "2024-12-31", -1.0, None, 5, 1.0, 0.1]], BASE)
        self.assertNotIn("<td>–</td>", rank)
        self.assertIn('<th scope="row"><a href="../../c/a/">Ace</a></th>', rank)

    def test_change_vs_prior_says_toward_or_away_from_the_flag(self):
        html = company({"ni": 12.0})[1]
        deltas = re.findall(r"<i style=\"color:([^\"]+)\">([▲▼■])[^<]*vs prior([^<]*)</i>", html)
        self.assertTrue(any(col != "inherit" for col, _, _ in deltas))
        for col, arrow, word in deltas:
            self.assertEqual(word, "" if col == "inherit" else ", away from the flag" if col == "#14562f" else ", toward the flag", (col, arrow))

    def test_beneish_cells_carry_both_study_averages(self):
        html = company({})[1]
        for k, (_, man, non, _) in site.BENEISH.items():
            self.assertIn(f"Study averages: flagged sample {site.num(man, 3)}, comparison sample {site.num(non, 3)}", html)
        self.assertNotIn('class="meter" role="img"', html)

    def test_search_box_placeholder_and_border_contrast(self):
        css = site.css()
        theme = {k: (a, b) for k, a, b in re.findall(r"--(\w+):light-dark\((#\w+),(#\w+)\)", css)}
        self.assertIn("color:var(--slate)", re.search(r"input::placeholder\{([^}]*)\}", css).group(1))
        for rule in (r"\.find input\{([^}]*)\}", r"\.tools input,\.tools select\{([^}]*)\}"):
            self.assertIn("border:1px solid var(--slate)", re.search(rule, css).group(1))
        for i in (0, 1):  # light, dark
            self.assertGreaterEqual(contrast(theme["slate"][i], theme["panel"][i]), 4.5)
            self.assertGreaterEqual(contrast(theme["slate"][i], theme["bg"][i]), 3)

    def test_headline_counts_items_to_look_into_as_the_interactive_page_does(self):
        c, _ = company({})
        flag = lambda lv: {"level": lv, "title": "t", "detail": "d"}
        cases = [([flag("red"), flag("amber")], "red flag from FY25 10-K data, plus 1 to look into."),
                 ([flag("red"), flag("red")], "red flags from FY25 10-K data."),
                 ([flag("amber"), flag("amber")], "red flags. 2 items to look into."),
                 ([flag("green")], "red flags. Every finding is green."), ([], "red flags, and nothing stood out either way.")]
        for flags, want in cases:
            self.assertEqual(site.headline(dict(c, flags=flags), "10-K"), want)
        self.assertEqual(site.headline(dict(c, flags=[], stale=True), "10-K"), "flags: SEC's data stops at FY25, so no findings are shown.")

    def test_screen_reader_text_is_hidden_on_screen_only(self):
        rule = re.search(r"\.sr\{([^}]*)\}", site.css()).group(1)
        for want in ("position:absolute", "width:1px", "height:1px", "overflow:hidden", "clip-path:inset(50%)"):
            self.assertIn(want, rule)

    def test_flag_dots_differ_by_shape_and_hide_from_screen_readers(self):
        css = site.css()
        marks = re.findall(r'\.dot(?:\.(\w+))?::before\{content:"([^"]+)"\}', css)
        self.assertEqual(dict(marks), {"": "✓", "red": "✕", "amber": "!", "none": "–"})
        for src in (site.TEMPLATE.read_text(), site.JS.read_text()):
            self.assertEqual(src.count('<span class="dot '), src.count('<span class="dot ${esc(x.lv)}" aria-hidden="true">'))
        self.assertNotIn("white-space:nowrap", re.search(r"\.kpi b\{([^}]*)\}", css).group(1))  # "below −100" wraps at 320 px

    def test_company_heading_wraps_a_long_name(self):
        rule = re.search(r"\.slab h1\{([^}]*)\}", site.css()).group(1)
        self.assertIn("overflow-wrap:anywhere", rule)
        self.assertIn("text-wrap:wrap", rule)  # balance and pretty run long names (GWTI, NTIP, HSTI) off a 320 px screen in Chromium

    def test_pressed_chip_shows_in_forced_colours_and_grids_fit_doubled_text(self):
        css = site.css()
        self.assertIn("@media (forced-colors:active){.chips button[aria-pressed=true]{forced-color-adjust:none;background:Highlight;"
                      "color:HighlightText;border-color:Highlight}}", css)
        self.assertIn("repeat(auto-fit,minmax(min(15em,100%),1fr))", re.search(r"\.checks\{([^}]*)\}", css).group(1))
        self.assertIn("repeat(2,minmax(0,1fr))", re.search(r"\.kpis\{([^}]*)\}", css).group(1))  # 2 x 2 at every width at normal size
        self.assertIn("overflow-wrap:break-word", re.search(r"(?<![\w,])body\{([^}]*)\}", css).group(1))  # long words wrap when text is doubled
        self.assertNotRegex(css, r"minmax\(\d+(?:\.\d+)?em,")  # an em minimum wider than a phone with text doubled scrolls sideways

    def test_table_regions_are_not_described_by_the_narrow_screen_hint(self):
        self.assertNotIn('aria-describedby="hint"', company({})[1])  # the ranking page's region is built in the same file
        self.assertNotIn('aria-describedby="hint"', site.TEMPLATE.read_text())
        self.assertNotIn('aria-describedby="hint"', Path(site.__file__).read_text())

    def test_focused_heading_has_a_ring_on_every_ground(self):
        css = site.css()
        self.assertIn("outline:2px solid var(--ink)", re.search(r"h1:focus\{([^}]*)\}", css).group(1))
        self.assertIn("outline-color:var(--slabink)", re.search(r"\.slab h1:focus\{([^}]*)\}", css).group(1))
        theme = {k: (a, b) for k, a, b in re.findall(r"--(\w+):light-dark\((#\w+),(#\w+)\)", css)}
        slabink = re.search(r"--slabink:(#\w+)", css).group(1)
        for i in (0, 1):
            self.assertGreaterEqual(contrast(theme["ink"][i], theme["bg"][i]), 3)
            self.assertGreaterEqual(contrast(slabink, theme["slab"][i]), 3)

    def test_set_aside_revenue_is_named_with_its_test(self):
        c, _ = company({})
        c["years"][-1]["rev_aside"] = [100_000.0, "totals"]
        html = site.company_page(c, "prof", [], "2026-06-01", BASE)
        self.assertIn(" The filing also tags revenue under two tags 1,000 or 1,000,000 times apart for FY25 ($100 used, $100K set aside: "
                      "it does not tie to the filing's own totals and the figure used does).", html)
        self.assertNotIn("units error", html + site.method_page("2026-06-01", BASE))

    def test_scrollers_holding_hidden_text_are_positioned(self):
        css = site.css()  # else hidden text in a column scrolled out of view widens the page (1,617 px at 320 px wide)
        for rule in (r"\.scroll\{([^}]*)\}", r"\.chips\{([^}]*)\}", r"\.list\{([^}]*)\}"):
            self.assertRegex(re.search(rule, css).group(1), r"position:(relative|absolute)", rule)

    def test_listbox_is_not_a_tab_stop_and_chips_are_a_plain_group(self):
        page = site.TEMPLATE.read_text()
        for html in (page, company({})[1]):
            self.assertIn('role="listbox" tabindex="-1"', html)
        self.assertNotIn('role="toolbar"', page)
        self.assertIn('id="live" class="sr" role="status"', page)
        self.assertIn('id="alert" class="sr" role="alert"', page)


if __name__ == "__main__":
    unittest.main()
