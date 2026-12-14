"""The page scripts, run in node against a stub page. Skipped when node is not installed."""
import json
from html import unescape
import re
import shutil
import subprocess
import unittest
from pathlib import Path

from tickmark import site
from tickmark.__main__ import render
from tests.test_site import company

NODE = shutil.which("node")
# A stub page: every selector gets one element that keeps what the script writes, and its listeners.
STUB = """
const els = {};
const el = () => { const o = {innerHTML: '', textContent: '', value: '', hidden: true, dataset: {}, style: {}, L: {}};
  return new Proxy(o, {get: (t, k) => k in t ? t[k] : k === 'addEventListener' ? (e, f) => (t.L[e] ||= []).push(f) : () => el()}); };
const $el = s => els[s] ||= el();
globalThis.document = {querySelector: $el, querySelectorAll: () => [], addEventListener() {}, set title(v) {}};
globalThis.location = {hash: '', href: ''};
globalThis.history = {replaceState() {}};
globalThis.window = {addEventListener() {}};
globalThis.ResizeObserver = class { observe() {} disconnect() {} };
const tick = () => new Promise(r => setTimeout(r, 20));
"""


def node(script):
    r = subprocess.run([NODE, "-"], input=script, capture_output=True, text=True, timeout=60)
    if r.returncode:
        raise AssertionError(r.stderr)
    return json.loads(r.stdout)


@unittest.skipUnless(NODE, "node is not installed")
class SiteScript(unittest.TestCase):
    js = site.JS.read_text()

    def run_site(self, setup, after):
        return node(STUB + setup + self.js + f"\n(async () => {{ await tick(); {after} }})();")

    def test_ranking_escapes_names_and_puts_altman_below_minus_100_last(self):
        cols = site.SCREEN_COLS
        rows = [["a", "A", "<img src=x>", "red", "2024-12-31", -1.0, -150.0, 5, 1.0, 0.1],
                ["b", "B", "Bolt", "green", "2024-12-31", -2.0, 0.5, 6, 1.2, 0.2],
                ["c", "C", "Ceres", "green", "2024-12-31", -2.0, 3.0, 6, 1.2, 0.2]]
        html = self.run_site(f"""
Object.assign($el('[data-screen]').dataset, {{key: 'z', desc: '0', src: 'x'}});
globalThis.fetch = async () => ({{ok: true, json: async () => ({json.dumps({"cols": cols, "rows": rows})})}});
""", "console.log(JSON.stringify($el('#rows').innerHTML));")
        self.assertNotIn("<img", html)
        self.assertIn("&lt;img src=x&gt;", html)
        names = re.findall(r'c/(\w)/', html)
        self.assertEqual(names, ["b", "c", "a"])  # 0.5, 3.0, then the one below -100
        self.assertIn("<td>below −100</td>", html)
        static = site.screen_page("altman", "2026-06-01", rows, "https://x/")
        self.assertEqual(re.findall(r'c/(\w)/', static.split('id="rows"')[1]), names)  # the same order without the script

    def test_static_and_script_tables_print_the_same_figure(self):
        fmt = "\n".join(re.search(rf"^const {f} = .*$", self.js, re.M).group(0) for f in ("num", "pct"))
        c, _ = company({})
        for raw in (0.7025, 0.1235, 1.005, 0.125, 2.675, -0.0005):  # halves, where rounding twice can differ
            c["years"][-1].update(m=raw, z=raw, cash_conv=raw, accruals=raw)
            r = site.screen_row(c, "prof")
            py = [site.num(r[5]), site.num(r[6]), site.num(r[8]), site.pct(r[9])]
            js = node(fmt + f"\nconst r = {json.dumps(r)}; console.log(JSON.stringify([num(r[5]), num(r[6]), num(r[8]), pct(r[9])]));")
            self.assertEqual(js, py, raw)

    def search(self, query, rows):
        return self.run_site(f"""
Object.assign($el('[data-find]').dataset, {{find: '../'}});
globalThis.fetch = async () => ({{ok: true, json: async () => ({json.dumps(rows)})}});
""", f"""const q = $el('#q'); q.value = {json.dumps(query)}; for (const f of q.L.input) await f(); await tick();
console.log(JSON.stringify($el('#ql').innerHTML));""")

    INDEX = [["COF", "Capital One Financial Corp", 927628, "green", "cof"],
             ["MRK", "Merck & Co., Inc.", 310158, "green", "mrk"],
             ["LOW", "LOWE’S COMPANIES INC", 60667, "green", "low"],
             ["BRK-B", "BERKSHIRE HATHAWAY INC", 1067983, "green", "brk-b"],
             ["ABR", "Arbor Realty Trust", 1253986, "amber", "abr", ["ABR-PD", "ABR-PE"]],
             ["EVIL", "<img src=x onerror=alert(1)>", 1, "red", "evil"],
             ["ATTT", "RAYTECH HOLDING LTD", 2, "green", "attt"], ["T", "AT&T INC.", 732717, "green", "t"]]

    def test_search_normalises_names_and_finds_every_listed_ticker(self):
        for query, ticker in (("capital one", "COF"), ("merck & co", "MRK"), ("lowe's", "LOW"), ("lowes", "LOW"),
                              ("brk.b", "BRK-B"), ("brk b", "BRK-B"), ("ABR-PD", "ABR"), ("abr pe", "ABR")):
            html = self.search(query, self.INDEX)
            self.assertIn(f"<b>{ticker}</b>", html, query)
        html = self.search("evil", self.INDEX)
        self.assertNotIn("<img", html)

    def test_no_match_message_is_true(self):
        html = self.search("google", self.INDEX)
        self.assertIn("No Tickmark page matches that name or ticker", html)
        self.assertIn("former names such as Google or Facebook are not matched", html)

    def test_ranking_rows_match_the_static_rows(self):
        rows = [["a", "A", "Ace", "red", "2024-12-31", None, -150.0, 5, 1.0, None],
                ["b", "B", "Bolt", "green", "2024-12-31", -2.0, 0.5, None, 1.2, 0.2]]
        html = self.run_site(f"""
Object.assign($el('[data-screen]').dataset, {{key: 'z', desc: '0', src: 'x'}});
globalThis.fetch = async () => ({{ok: true, json: async () => ({json.dumps({"cols": site.SCREEN_COLS, "rows": rows})})}});
""", "console.log(JSON.stringify($el('#rows').innerHTML));")
        static = site.screen_page("altman", "2026-06-01", rows, "https://x/")
        self.assertEqual(html, re.search(r'<tbody id="rows">(.*?)</tbody>', static).group(1))
        self.assertIn('<th scope="row">', html)
        self.assertIn(site.DASH, html)

    def test_empty_result_is_an_option_and_escape_closes_in_one_press(self):
        out = self.run_site("""
const A = {}; Object.assign($el('#q'), {setAttribute: (k, v) => A[k] = v, removeAttribute: k => delete A[k]});
Object.assign($el('[data-find]').dataset, {find: '../'});
globalThis.fetch = async () => ({ok: true, json: async () => []});
""", """const q = $el('#q'); q.value = 'google'; for (const f of q.L.input) await f(); await tick();
const html = $el('#ql').innerHTML, open = $el('#ql').hidden, active = A['aria-activedescendant'];
let stopped = false; for (const f of q.L.keydown) f({key: 'Escape', preventDefault: () => stopped = true});
console.log(JSON.stringify([html, open, active, stopped, $el('#ql').hidden, A['aria-expanded']]));""")
        html, was_hidden, active, stopped, hidden, expanded = out
        self.assertRegex(html, r'^<li class="empty" role="option" id="o0" aria-disabled="true"')
        self.assertEqual([was_hidden, active, stopped, hidden, expanded], [False, "o0", True, True, "false"])

    def test_search_results_say_the_flag_level_in_words(self):
        html = self.search("abr", self.INDEX)
        self.assertIn('<b>ABR</b><span class="sr">, look closer</span>', html)

    def test_a_name_word_comes_before_a_longer_ticker_and_punctuation_alone_matches_nothing(self):
        for query in ("att", "at&t", "AT&T"):
            self.assertEqual(re.findall(r"<b>([^<]+)</b>", self.search(query, self.INDEX))[:2], ["T", "ATTT"], query)
        self.assertIn("No Tickmark page matches", self.search("&&&", self.INDEX))
        # Four letters or more that start a name count as a name word: UnitedHealth, Coca-Cola.
        rows = [["UNH", "UnitedHealth Group Inc", 731766, "green", "unh"], ["UPS", "United Parcel Service, Inc", 1090727, "green", "ups"],
                ["COKE", "COCA-COLA CONSOLIDATED, INC.", 317540, "green", "coke"], ["KO", "COCA COLA CO", 21344, "green", "ko"],
                ["UNTDX", "Fund", 1, "none", "untdx"], ["COCAX", "Fund", 2, "none", "cocax"]]
        self.assertEqual(re.findall(r"<b>([^<]+)</b>", self.search("united", rows))[:2], ["UNH", "UPS"])
        self.assertEqual(re.findall(r"<b>([^<]+)</b>", self.search("coca", rows))[:3], ["COKE", "KO", "COCAX"])
        self.assertEqual(re.findall(r"<b>([^<]+)</b>", self.search("coc", rows))[:1], ["COCAX"])
        c, _ = company({})
        home = HomeScript.home(self, "const q = $el('#q'); q.value = '&&&'; q.L.input[0](); console.log(JSON.stringify($el('#ql').innerHTML));", [c])
        self.assertIn("No Tickmark page matches", home)

    def test_ranking_count_says_one_company_and_speaks_only_a_change(self):
        rows = [["a", "A", "Ace", "red", "2024-12-31", -1.0, 1.0, 5, 1.0, 0.1], ["b", "B", "Bolt", "green", "2024-12-31", -2.0, 0.5, 6, 1.2, 0.2]]
        out = self.run_site(f"""
let W = 0; Object.defineProperty($el('#count'), 'textContent', {{get() {{ return this._t ?? ''; }}, set(v) {{ W++; this._t = v; }}}});
Object.assign($el('[data-screen]').dataset, {{key: 'z', desc: '0', src: 'x'}});
globalThis.fetch = async () => ({{ok: true, json: async () => ({json.dumps({"cols": site.SCREEN_COLS, "rows": rows})})}});
""", """const f = $el('#filter'), w0 = W; f.value = 'ace'; f.L.input[0](); const one = $el('#count').textContent, w1 = W;
f.L.input[0](); f.value = 'acE'; f.L.input[0](); console.log(JSON.stringify([w0, one, w1, W]));""")
        self.assertEqual(out, [1, "1 company", 2, 2])

    def test_both_pages_use_the_same_tab_stop_rule(self):
        line = re.search(r"^const stops = .*$", self.js, re.M).group(0)
        self.assertIn(line, site.TEMPLATE.read_text())
        self.assertIn("scrollWidth > s.clientWidth", line)
        out = self.run_site("""const tableRegion = w => ({scrollWidth: w, clientWidth: 300, dataset: {}, A: {tabindex: '0', 'aria-label': 'Figures by fiscal year, scrolls sideways'}, getAttribute(k) { return this.A[k]; }, setAttribute(k, v) { this.A[k] = v; }, removeAttribute(k) { this.A[k] = null; }});
const R = [tableRegion(900), tableRegion(300)], Q = [];
document.querySelectorAll = s => s.startsWith('.scroll[role=region]') ? (Q.push(s), R) : [];
globalThis.ResizeObserver = class { constructor(f) { this.f = f; } observe(e) { setTimeout(this.f, 0); } disconnect() {} };
""", "console.log(JSON.stringify([Q[0], R.map(r => r.A.tabindex), R.map(r => r.A['aria-label'])]));")
        self.assertEqual(out, [".scroll[role=region], .scroll[role=region] > table", ["0", None],  # a static table that fits is not a Tab stop
                               ["Figures by fiscal year, scrolls sideways", "Figures by fiscal year"]])  # nor says it scrolls

    def test_both_searches_use_the_same_keys(self):
        page = site.TEMPLATE.read_text()
        for name in ("norm", "keyed", "rank"):
            line = re.search(rf"^const {name} = .*$", self.js, re.M).group(0)
            self.assertIn(line, page, name)


@unittest.skipUnless(NODE, "node is not installed")
class HomeScript(unittest.TestCase):
    js_site = site.JS.read_text()
    def main_html(self, c):
        """The interactive page for one company, as the CLI writes it; returns what show() puts in #main."""
        scripts = re.findall(r"<script>(.*?)</script>", render([c]), re.S)
        return node(STUB + "\n".join(scripts) + "\n(async () => { await tick(); console.log(JSON.stringify($el('#main').innerHTML)); })();")

    def home(self, after, companies=(), remote=None, setup=""):
        """Runs the interactive page with a stub DOM; after is code run once the page has loaded."""
        scripts = re.findall(r"<script>(.*?)</script>", render(list(companies), remote), re.S)
        return node(STUB + """
Object.defineProperty(document, 'title', {set(v) { globalThis.T = v; }, get() { return globalThis.T; }});
globalThis.F = 0; $el('#main h1').focus = () => F++;
""" + setup + "\n".join(scripts) + f"\n(async () => {{ await tick(); {after} }})();")

    @staticmethod
    def parts(html):
        """The pieces both builders write for a company, whitespace between tags dropped."""
        html = re.sub(r">\s+<", "><", html).replace("&#x27;", "&#39;")  # two spellings of one apostrophe
        cut = lambda a, b: re.search(a + ".*?" + b, html, re.S).group(0)
        return {"verdict": cut(r'<div class="verdict">', "</div>"), "kpis": cut(r'<div class="kpis">', "</div></div>"),
                "charts": [tuple(map(unescape, t)) for t in re.findall(r'<h2>([^<]*)</h2><p>([^<]*)</p>(?:<div class="fig">)?<svg[^>]*role="img" aria-label="([^"]*)"([^>]*)>', html)],
                "findings": cut(r"<h2>What the working paper says</h2>", r'(?=</div><div><h2 id="hb">)'),
                "beneish": cut(r'<h2 id="hb">', r"(?=</div></div></section>)"), "checks": re.findall(r'<div class="checks">.*?</div></div></section>', html),
                "numbers": cut(r'<table aria-labelledby="hn">', "</table>"), "hint": cut(r'<p class="note hint"', '</p><div class="scroll cue"[^>]*>'),
                "notes": re.findall(r" The filing also tags revenue[^<]*", html), "nm": re.findall(r" n/m: [^.]*\.", html)}

    def test_static_and_script_pages_write_the_same_company(self):
        def odd(c):  # what the parity has to hold on: signs, ties, currency, floors, gaps, notes
            y = c["years"][-1]
            y.update(z=-150.0, ni=-5_000_000.0, rev=1_250_000.0, dpo=912.5, gm=0.125, m=None, nm=["dio"], rev_other=2_000_000.0,
                     rev_aside=[1_250.0, "years"])
            c["years"][0]["rev_aside"] = [7_000.0, "totals"]
            c["years"].insert(0, dict(c["years"][0], end="2023-12-31", rev_aside=[5.0, "both"]))  # all three tests on one page
            c["currency"] = "BRL"
            return c
        cases = [company({})[0], company({"ni": 12.0})[0], company({"rev": 1100.0, "cogs": 660.0})[0], odd(company({})[0]),
                 dict(company({})[0], flags=[], stale=True), company({"ca": None, "cogs": None}, financial=True)[0]]
        for c in cases:
            static, script = self.parts(site.company_page(c, "prof", [], "2026-06-01", "https://x/")), self.parts(self.main_html(c))
            for k in static:
                self.assertEqual(script[k], static[k], (k, c["ticker"], c.get("currency"), c["years"][-1].get("break")))
        odd_static = self.parts(site.company_page(cases[3], "prof", [], "2026-06-01", "https://x/"))
        self.assertIn("FY25 (BRL 1.3M used, BRL 1.3K set aside: it moved more than ten times against the nearest year the two tags agreed, "
                      "and the figure used did not)", odd_static["notes"][-1])
        for why in site.ASIDE.values():
            self.assertIn(why, odd_static["notes"][-1])
        self.assertIn("<td>below −100</td>", odd_static["numbers"])
        self.assertIn("<td>913</td>", odd_static["numbers"])  # 912.5 days: a tie goes away from zero on both pages
        self.assertIn(f"<b>{site.DASH}</b>", odd_static["kpis"])
        self.assertIn('<p class="callout">', self.parts(site.company_page(cases[2], "prof", [], "2026-06-01", "https://x/"))["findings"])
        self.assertIn(", toward the flag</i>", self.parts(site.company_page(cases[1], "prof", [], "2026-06-01", "https://x/"))["kpis"])
        for c in cases[:1]:
            self.assertEqual(len(self.parts(self.main_html(c))["charts"]), 4)

    def test_edge_values_print_the_same_on_both_pages(self):
        lines = lambda src, names: "\n".join(re.search(rf"^(?:const|let) {n} = [^\n]*(?:\n  [^\n]*)?$", src, re.M).group(0) for n in names)
        js = lines(site.TEMPLATE.read_text(), ["esc", "SYMBOL", "cur", "money", "pct", "num"])
        vals = [-0.0, 0.0, -0.001, 1e20, 1e21, -1e21, 1e100, 1e33, 1e19, 0.125, -2.5]
        out = node(js + f"\nconst V = {json.dumps(vals)}; V[0] = -0;\n"
                   "console.log(JSON.stringify(V.map(v => [num(v), num(v, 0), pct(v), money(v)])));")
        self.assertEqual(out, [[site.num(v), site.num(v, 0), site.pct(v), site.money(v, "USD")] for v in vals])
        self.assertEqual(out[0], ["0.00", "0", "0.0%", "$0"])  # -0 has no minus sign
        self.assertEqual([out[4][0], out[6][0], out[6][3], out[8][2]], ["–"] * 4)  # 1e21 and up would print in exponent form: no data
        sjs = lines(self.js_site, ["num", "pct"])
        self.assertEqual(node(sjs + f"\nconst V = {json.dumps(vals)}; V[0] = -0;\nconsole.log(JSON.stringify(V.map(v => [num(v), pct(v)])));"),
                         [o[:1] + o[2:3] for o in out])

    def test_a_change_that_rounds_to_zero_reads_as_none_on_both_pages(self):
        c, _ = company({})
        y, p = c["years"][-1], c["years"][-2]
        p["m"], y["m"] = -2.5, -2.504
        p["f"] = y["f"]
        static = self.parts(site.company_page(c, "prof", [], "2026-06-01", "https://x/"))["kpis"]
        self.assertEqual(self.parts(self.main_html(c))["kpis"], static)
        self.assertIn('<i style="color:inherit">■ 0.00 vs prior</i>', static)
        self.assertIn('<i style="color:inherit">■ 0 vs prior</i>', static)

    def test_beneish_labels_are_the_model_module_s(self):
        from tickmark.analyze import BENEISH
        page = site.TEMPLATE.read_text()
        for k, v in BENEISH.items():
            self.assertRegex(page, rf"{k}:\[{v[1]},{v[2]},'{re.escape(v[3])}'\]")

    def test_a_load_is_announced_and_a_search_moves_focus_to_the_result(self):
        c, _ = company({})
        out = self.home("""const live = $el('#live').textContent, f0 = F;
const chip = pressed => ({dataset: {t: 'PROF'}, getAttribute: () => String(pressed)});
$el('#live').textContent = 'quiet'; $el('#chips').L.click[0]({target: {closest: () => chip(true)}}); await tick(); const again = $el('#live').textContent;
$el('#chips').L.click[0]({target: {closest: () => chip(false)}}); await tick();
const f1 = F, q = $el('#q'); q.value = 'zzzz'; q.L.input[0](); q.L.keydown[0]({key: 'Enter', preventDefault() {}}); await tick();
const f2 = F, live2 = $el('#live').textContent, alert = $el('#alert').textContent, title = T;
q.value = 'prof'; q.L.input[0](); q.L.keydown[0]({key: 'Enter', preventDefault() {}}); await tick();
console.log(JSON.stringify([live, f0, f1, f2, live2, alert, title, F, $el('#live').textContent, $el('#main').innerHTML.includes('<h1 tabindex="-1">'), again]));""", [c])
        live, f0, f1, f, live2, alert, title, f3, live3, h1, again = out
        self.assertEqual(again, 'quiet')  # an already pressed chip says nothing again
        self.assertRegex(live, r"^PROF, Profile Co: the screens give \d+ red flag")
        self.assertTrue(h1)
        self.assertEqual([f0, f1, f, f3, alert], [0, 0, 1, 2, ""])  # a chip keeps focus; a search lands on the heading
        self.assertEqual(live3, live)
        self.assertTrue(live2.startswith("No annual-report data for ZZZZ."))
        self.assertEqual(title, "No annual-report data for ZZZZ · Tickmark")

    def test_a_shown_company_sets_its_table_tab_stops(self):
        c, _ = company({})
        out = self.home("await tick(); console.log(JSON.stringify([...Q, R.map(r => r.A.tabindex)]));", [c], setup="""const Q = [];
const tableRegion = w => ({scrollWidth: w, clientWidth: 300, dataset: {}, A: {'aria-label': 'Figures by fiscal year, scrolls sideways'}, getAttribute(k) { return this.A[k]; }, setAttribute(k, v) { this.A[k] = v; }, removeAttribute(k) { this.A[k] = null; }});
const R = [tableRegion(900), tableRegion(300)];
document.querySelectorAll = s => s.startsWith('.scroll[role=region]') ? (Q.push(s), R) : [];
globalThis.ResizeObserver = class { constructor(f) { this.f = f; } observe(e) { Q.push('observe'); setTimeout(this.f, 0); } disconnect() {} };
""")
        self.assertIn("observe", out)  # a later change of width is caught too
        self.assertIn(".scroll[role=region], .scroll[role=region] > table", out)
        self.assertIn(["0", None], out)  # a wide table is a Tab stop, one that fits is not

    def test_a_failed_load_is_an_alert_and_chips_say_their_flag_level(self):
        out = self.home("console.log(JSON.stringify([$el('#alert').textContent, $el('#live').textContent, T, $el('#chips').innerHTML]));",
                        remote={"data": "d/", "featured": [["AAA", "red"]]},
                        setup="""globalThis.fetch = async u => u.endsWith('index.json') ? {ok: true, json: async () => [["AAA", "Aaa Co", 1, "red", "aaa"]]} : {ok: false, status: 404};\n""")
        alert, live, title, chips = out
        self.assertTrue(alert.startswith("Couldn't load AAA."))
        self.assertEqual([live, title], ["", "Couldn't load AAA · Tickmark"])
        self.assertIn('AAA<span class="sr">, red flag</span>', chips)

    def test_no_change_vs_prior_across_a_break(self):
        c, _ = company({"rev": 1100.0, "cogs": 660.0})
        self.assertNotIn("vs prior", self.main_html(c))
        self.assertIn("vs prior", self.main_html(company({"ni": 12.0})[0]))

    def test_stale_headline_says_no_findings_are_shown(self):
        c, _ = company({})
        c.update(stale=True, flags=[])
        html = self.main_html(c)
        self.assertIn("flags: SEC's data stops at FY25, so no findings are shown.", html)
        self.assertNotIn('aria-label="Red flag"', html)


if __name__ == "__main__":
    unittest.main()
