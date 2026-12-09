import re
import unittest
from pathlib import Path

from tickmark import analyze
from tickmark.analyze import ITEMS, altman, beneish, extract, flags, piotroski
from tickmark.__main__ import render


def row(**kw):
    r = {"end": "2024-12-31", **{k: None for k in ITEMS}}
    r.update(kw)
    return r


BASE = dict(rev=100.0, cogs=60.0, sga=20.0, ebit=20.0, ni=10.0, ni_cont=10.0, cfo=12.0, dep=5.0, shares=10.0,
            rec=10.0, inv=8.0, ap=6.0, ca=40.0, ppe=30.0, ta=100.0, cl=20.0, ltd=30.0, tl=60.0, eq=40.0, eq_all=40.0, re=25.0)


def metrics(rows, financial=False):
    """Rows left on the default date become consecutive fiscal years, as they would be in a filing."""
    if len({r["end"] for r in rows}) < len(rows):
        rows = [dict(r, end=f"{2025 - len(rows) + 1 + i}-12-31") for i, r in enumerate(rows)]
    return analyze.metrics(rows, financial)


def fact(val, end, filed, start=None, form="10-K"):
    f = {"val": val, "end": end, "filed": filed, "form": form}
    if start:
        f["start"] = start
    return f


class Extract(unittest.TestCase):
    def test_annual_only_latest_filing_and_concept_fallback(self):
        facts = {"facts": {"us-gaap": {
            "SalesRevenueNet": {"units": {"USD": [fact(90, "2017-12-31", "2018-02-01", "2017-01-01")]}},
            "RevenueFromContractWithCustomerExcludingAssessedTax": {"units": {"USD": [
                fact(100, "2018-12-31", "2019-02-01", "2018-01-01"),
                fact(101, "2018-12-31", "2020-02-01", "2018-01-01"),   # restated in a later 10-K: wins
                fact(25, "2018-12-31", "2019-02-01", "2018-10-01"),    # Q4 inside the 10-K: ignored
                fact(500, "2019-12-31", "2020-02-01", "2019-01-01", form="8-K"),  # not a 10-K: ignored
            ]}},
            "Assets": {"units": {"USD": [fact(1000, "2018-12-31", "2019-02-01")]}},
        }}}
        rows, _ = extract(facts)
        self.assertEqual([r["end"] for r in rows], ["2017-12-31", "2018-12-31"])
        self.assertEqual([r["rev"] for r in rows], [90, 101])
        self.assertEqual(rows[1]["ta"], 1000)

    def test_sga_built_from_parts(self):
        facts = {"facts": {"us-gaap": {
            "Revenues": {"units": {"USD": [fact(100, "2018-12-31", "2019-02-01", "2018-01-01")]}},
            "SellingAndMarketingExpense": {"units": {"USD": [fact(7, "2018-12-31", "2019-02-01", "2018-01-01")]}},
            "GeneralAndAdministrativeExpense": {"units": {"USD": [fact(3, "2018-12-31", "2019-02-01", "2018-01-01")]}},
        }}}
        self.assertEqual(extract(facts)[0][0]["sga"], 10)


class RevenueTotal(unittest.TestCase):
    def test_largest_revenue_concept_is_the_total(self):
        # JinkoSolar pattern: a higher-priority concept tags a small line beside the income-statement total.
        flow = lambda pairs: {"units": {"CNY": [fact(v, f"{y}-12-31", f"{y + 1}-04-01", f"{y}-01-01", "20-F") for y, v in pairs]}}
        facts = {"facts": {"us-gaap": {
            "Revenues": flow([(2022, 333)]),
            "RevenueFromContractWithCustomerIncludingAssessedTax": flow([(2021, 40826), (2022, 83127)]),
        }}}
        self.assertEqual([r["rev"] for r in extract(facts)[0]], [40826, 83127])

    def test_gross_of_excise_tax_is_not_the_total_and_units_slips_are_ignored(self):
        usd = lambda pairs: {"units": {"USD": [fact(v, f"{y}-12-31", f"{y + 1}-02-01", f"{y}-01-01") for y, v in pairs]}}
        facts = {"facts": {"us-gaap": {
            "RevenueFromContractWithCustomerExcludingAssessedTax": usd([(2022, 28700), (2023, 1436147), (2024, 589)]),
            "RevenueFromContractWithCustomerIncludingAssessedTax": usd([(2022, 76000), (2023, 1436147000), (2024, 2000)]),
            "ExciseAndSalesTaxes": usd([(2022, 47300)]),
            "Revenues": usd([(2024, 1003133)]),  # a REIT's total beside its contract revenue: the larger wins
        }}}
        # 2022: gross minus the tagged excise (76,000 - 47,300) is the net figure, so net. 2023: exactly 1,000x is a
        # units slip with no way to tell which side is right, so no revenue. 2024: the largest listed figure.
        rows = extract(facts)[0]
        self.assertEqual([r["rev"] for r in rows], [28700, None, 1003133])
        self.assertTrue(rows[1]["slip"])
        self.assertIn("units error", metrics([dict(row(**BASE), end="2022-12-31"), dict(row(**BASE), end="2023-12-31", slip=True)])[1]["break"])

    def test_gross_revenue_is_the_total_when_no_excise_explains_it(self):
        # Aemetis pattern: contract revenue excluding taxes tags one segment; the gross figure is the total.
        usd = lambda pairs: {"units": {"USD": [fact(v, f"{y}-12-31", f"{y + 1}-02-01", f"{y}-01-01") for y, v in pairs]}}
        facts = {"facts": {"us-gaap": {"Revenues": usd([(2021, 211949), (2022, 28111)]),
                                       "RevenueFromContractWithCustomerIncludingAssessedTax": usd([(2021, 211949), (2022, 256513)])}}}
        rows = extract(facts)[0]
        self.assertEqual([r["rev"] for r in rows], [211949, 256513])
        self.assertEqual(rows[1]["mixed"], [])  # the two tags agree on 2021, so 2021 and 2022 compare

    def test_total_revenue_tag_comes_first_when_tags_run_close(self):
        # Williams pattern: hedging losses sit in total revenues, so contract revenue runs above the total. Con Edison
        # pattern: the two leapfrog. Taking the largest would switch tags between years; the total-revenue tag does not.
        usd = lambda pairs: {"units": {"USD": [fact(v, f"{y}-12-31", f"{y + 1}-02-01", f"{y}-01-01") for y, v in pairs]}}
        facts = {"facts": {"us-gaap": {
            "Revenues": usd([(2023, 15256), (2024, 10503), (2025, 11950)]),
            "RevenueFromContractWithCustomerExcludingAssessedTax": usd([(2023, 15100), (2024, 12632), (2025, 14899)])}}}
        rows = extract(facts)[0]
        self.assertEqual([r["rev"] for r in rows], [15256, 10503, 11950])
        self.assertEqual([r["mixed"] for r in rows], [[], [], []])
        # Nothing in the filing says which is the total, so the other figure is kept for the page to name. 2023: within 2%.
        self.assertEqual([r["rev_other"] for r in rows], [None, 12632, 14899])
        self.assertEqual(metrics([dict(row(**BASE), end="2024-12-31"), dict(row(**BASE), end="2025-12-31", rev_other=120.0)])[1]["rev_other"], 120.0)
        self.assertNotIn("rev_other", metrics([row(**BASE)])[0])

    def test_a_tag_under_half_of_another_is_a_part(self):
        usd = lambda pairs: {"units": {"USD": [fact(v, f"{y}-12-31", f"{y + 1}-02-01", f"{y}-01-01") for y, v in pairs]}}
        facts = lambda v: {"facts": {"us-gaap": {"Revenues": usd([(2024, v), (2025, v)]),
                                                 "RevenueFromContractWithCustomerExcludingAssessedTax": usd([(2024, 100), (2025, 100)])}}}
        part, close = extract(facts(49))[0][1], extract(facts(51))[0][1]
        self.assertEqual((part["rev"], part["rev_other"]), (100, None))
        self.assertEqual((close["rev"], close["rev_other"]), (51, 100))  # too close to call: used, and the other is named

    def test_the_filings_own_arithmetic_names_the_total(self):
        usd = lambda pairs: {"units": {"USD": [fact(v, f"{y}-12-31", f"{y + 1}-02-01", f"{y}-01-01") for y, v in pairs]}}
        # NetApp pattern: "Revenues" holds a smaller line; revenue less cost of revenue is the tagged gross profit.
        gross = {"facts": {"us-gaap": {
            "Revenues": usd([(2024, 5657), (2025, 5907)]),
            "RevenueFromContractWithCustomerExcludingAssessedTax": usd([(2024, 6268), (2025, 6572)]),
            "CostOfRevenue": usd([(2024, 1836), (2025, 1955)]),
            "GrossProfit": usd([(2024, 4432), (2025, 4617)])}}}
        rows = extract(gross)[0]
        self.assertEqual([r["rev"] for r in rows], [6268, 6572])
        self.assertEqual([r["rev_other"] for r in rows], [None, None])  # the arithmetic decided: nothing to caveat
        # Hasbro pattern: no gross profit tag; revenue less total costs and expenses is the tagged operating income.
        operating = {"facts": {"us-gaap": {
            "Revenues": usd([(2024, 4746), (2025, 5366)]),
            "RevenueFromContractWithCustomerExcludingAssessedTax": usd([(2024, 4136), (2025, 4701)]),
            "CostsAndExpenses": usd([(2024, 3446), (2025, 4690)]),
            "OperatingIncomeLoss": usd([(2024, 690), (2025, 11)])}}}
        self.assertEqual([r["rev"] for r in extract(operating)[0]], [4136, 4701])
        # Williams pattern: the total is 62% of contract revenue, and the arithmetic still names it. JinkoSolar pattern:
        # the small "Revenues" is a part, and the arithmetic names the large figure. The tie outranks size both ways.
        small = {"facts": {"us-gaap": {
            "Revenues": usd([(2024, 10965), (2025, 333)]),
            "RevenueFromContractWithCustomerExcludingAssessedTax": usd([(2024, 17773), (2025, 83127)]),
            "CostsAndExpenses": usd([(2024, 7947)]), "OperatingIncomeLoss": usd([(2024, 3018)]),
            "CostOfRevenue": usd([(2025, 70849)]), "GrossProfit": usd([(2025, 12278)])}}}
        self.assertEqual([r["rev"] for r in extract(small)[0]], [10965, 83127])

    def test_a_figure_gross_of_tagged_excise_is_dropped_whatever_its_tag(self):
        # Molson Coors pattern: the gross figure sits under the "excluding tax" tag and the net one under "including".
        usd = lambda pairs: {"units": {"USD": [fact(v, f"{y}-12-31", f"{y + 1}-02-01", f"{y}-01-01") for y, v in pairs]}}
        facts = {"facts": {"us-gaap": {
            "RevenueFromContractWithCustomerExcludingAssessedTax": usd([(2024, 13734), (2025, 13040)]),
            "RevenueFromContractWithCustomerIncludingAssessedTax": usd([(2024, 11627), (2025, 11141)]),
            "ExciseAndSalesTaxes": usd([(2024, 2107), (2025, 1899)])}}}
        self.assertEqual([r["rev"] for r in extract(facts)[0]], [11627, 11141])

    def test_a_small_tagged_excise_drops_nothing(self):
        # Casey's 2017 and Helmerich & Payne 2023: two concepts equal or 0.3% apart beside an excise under 2% of them.
        # Read as "gross of excise", each concept dropped the other, no revenue was left and the company fell off the site.
        usd = lambda pairs: {"units": {"USD": [fact(v, f"{y}-12-31", f"{y + 1}-02-01", f"{y}-01-01") for y, v in pairs]}}
        facts = {"facts": {"us-gaap": {
            "Revenues": usd([(2024, 7506587), (2025, 2872421)]),
            "SalesRevenueNet": usd([(2024, 7506587)]),
            "RevenueFromContractWithCustomerExcludingAssessedTax": usd([(2025, 2862677)]),
            "ExciseAndSalesTaxes": usd([(2024, 866), (2025, 1800)])}}}
        rows = extract(facts)[0]
        self.assertEqual([(r["rev"], r["rev_other"]) for r in rows], [(7506587, None), (2872421, None)])

    def test_revenue_rule_edges_a_mutation_run_found_untested(self):
        pick = analyze._revenue
        self.assertEqual(pick("e", [{"e": 500}, {"e": 500_000_000}], {}, []), (None, None))  # a million-times units slip
        self.assertEqual(pick("e", [{"e": 1000}, {"e": 900}], {}, [(400, 600), (300, 600)]), (0, None))  # both tie: first listed
        self.assertEqual(pick("e", [{"e": 1000}, {"e": 960}], {}, [(400, 560)]), (1, None))  # 4% off the arithmetic is no tie
        self.assertEqual(pick("e", [{"e": 1000}, {"e": 900}], {}, []), (0, 900))  # 10% apart: the other figure is named
        self.assertEqual(pick("e", [{"e": 1000}, {"e": 985}], {}, []), (0, None))  # inside 2%: one figure, no note

    def test_the_revenue_rule_always_names_a_listed_figure(self):
        # Whatever the filing tags, the rule returns a concept that has the year, or None for a units slip.
        import random
        rnd = random.Random(7)
        for _ in range(3000):
            base = rnd.choice([0, 1, 100, 5000, 123456])
            maps = [{"e": v} for v in (rnd.choice([base, base * 1.004, base * 1.05, base * .4, -base, base * 1000, base + 7])
                                       for _ in range(rnd.randint(1, 4)))]
            excise = rnd.choice([{}, {"e": 0}, {"e": 7}, {"e": base * .004}, {"e": base * .05}, {"e": -base * .05}, {"e": base}])
            ties = [(rnd.choice([0, base * .6]), rnd.choice([base * .4, 0, -1]))] * rnd.randint(0, 1)
            i, other = analyze._revenue("e", maps, excise, ties)
            self.assertTrue(i is None and other is None or 0 <= i < len(maps), (maps, excise, ties))

    def test_one_tag_for_both_years_when_the_other_runs_apart(self):
        # AMTD Digital pattern: two tags 12% apart in one year and 2.7 times apart in the next. The newer pair reads one
        # tag for both years; the older pair has no tag that gives both figures, so it is not compared.
        usd = lambda pairs: {"units": {"USD": [fact(v, f"{y}-12-31", f"{y + 1}-02-01", f"{y}-01-01") for y, v in pairs]}}
        facts = {"facts": {"us-gaap": {
            "Revenues": usd([(2024, 204), (2025, 1361)]),
            "RevenueFromContractWithCustomerIncludingAssessedTax": usd([(2023, 253), (2024, 228), (2025, 501)])}}}
        rows = extract(facts)[0]
        self.assertEqual([r["rev"] for r in rows], [253, 204, 1361])
        self.assertEqual([r["mixed"] for r in rows], [[], ["rev"], []])

    def test_largest_revenue_under_ifrs(self):
        flow = lambda pairs: {"units": {"EUR": [fact(v, f"{y}-12-31", f"{y + 1}-04-01", f"{y}-01-01", "20-F") for y, v in pairs]}}
        facts = {"facts": {"ifrs-full": {"Revenue": flow([(2023, 50), (2024, 70)]),
                                         "RevenueFromContractsWithCustomers": flow([(2023, 900), (2024, 70)])}}}
        self.assertEqual([r["rev"] for r in extract(facts)[0]], [900, 70])


class Breaks(unittest.TestCase):
    def test_revenue_jump_over_ten_times_is_not_scored(self):
        years = metrics([row(**BASE), row(**{**BASE, "end": "2025-12-31", "rev": 1100.0, "cogs": 660.0})])  # 11x
        y = years[1]
        for k in ("m", "f", "growth", "gm"):
            self.assertIsNone(y[k], k)
        self.assertIn("revenue changed more than ten times", y["break"])
        titles = [f[1] for f in flags(years, False)]
        self.assertFalse([t for t in titles if t.startswith(("Beneish", "Piotroski", "Receivables", "Inventory"))])

    def test_exactly_ten_times_and_a_zero_prior_year(self):
        ten = metrics([row(**BASE), row(**{**BASE, "end": "2025-12-31", "rev": 1000.0, "cogs": 600.0})])[1]
        self.assertNotIn("break", ten)
        self.assertAlmostEqual(ten["growth"], 9.0)
        for prior in (0.0, -5.0):
            zero = metrics([row(**{**BASE, "rev": prior}), row(**{**BASE, "end": "2025-12-31"})])[1]
            self.assertIn("zero or negative", zero["break"])
            self.assertIsNone(zero["m"]); self.assertIsNone(zero["f"])

    def test_no_revenue_under_the_tags_read_is_not_a_break(self):
        # Novartis pattern: revenue sits under a tag outside the list. Nothing says it is zero, and the seven Piotroski
        # checks that need no revenue still stand; only the M-score, which needs revenue in both years, is not given.
        for prior, cur in ((None, None), (100.0, None), (None, 100.0)):
            y = metrics([row(**{**BASE, "rev": prior}), row(**{**BASE, "end": "2025-12-31", "rev": cur, "ni": 12.0, "cfo": 15.0})])[1]
            self.assertNotIn("break", y)
            self.assertIsNone(y["m"]); self.assertIsNone(y["growth"])
            self.assertIn("no full-year revenue under the XBRL tags this site reads", y["m_why"])
            self.assertEqual(y["piotroski"]["of"], 7)
            self.assertIsNotNone(y["f"])

    def test_year_after_a_break_still_gets_findings(self):
        # FY24 is a break (no days sales outstanding); FY25 vs FY24 is comparable and receivables jump.
        years = metrics([row(**{**BASE, "end": "2023-12-31", "rev": 5.0}), row(**{**BASE, "end": "2024-12-31"}),
                         row(**{**BASE, "end": "2025-12-31", "rec": 20.0})])
        self.assertIn("break", years[1]); self.assertNotIn("break", years[2])
        self.assertIsNotNone(years[2]["m"])
        flags(years, False)  # must not fail on the blank FY24 figures

    def test_gross_margin_outside_the_possible_range_is_blank(self):
        self.assertIsNone(metrics([row(**{**BASE, "cogs": 250.0})])[0]["gm"])  # (100 - 250) / 100 = -150%
        self.assertAlmostEqual(metrics([row(**{**BASE, "cogs": 200.0})])[0]["gm"], -1.0)  # -100% is the edge, shown


class Foreign(unittest.TestCase):
    def test_ifrs_20f_in_euros_ignores_usd_convenience_column(self):
        rev = lambda unit, vals, form="20-F": {unit: [fact(v, f"{y}-12-31", f"{y + 1}-04-01", f"{y}-01-01", form) for y, v in vals]}
        facts = {"facts": {"ifrs-full": {
            "Revenue": {"units": {**rev("EUR", [(2022, 100), (2023, 120), (2024, 150)]),
                                  **rev("USD", [(2024, 165)])}},  # convenience translation, latest year only
            "ProfitLoss": {"units": rev("EUR", [(2022, 10), (2023, 12), (2024, 15), (2025, 4)], form="6-K")},
            "Assets": {"units": {"EUR": [fact(900, "2024-12-31", "2025-04-01", form="20-F")]}},
        }}}
        rows, meta = extract(facts)
        self.assertEqual(meta, {"currency": "EUR", "form": "20-F", "taxonomy": "ifrs-full"})
        self.assertEqual([r["rev"] for r in rows], [100, 120, 150])
        self.assertEqual(rows[-1]["ta"], 900)
        self.assertIsNone(rows[-1]["ni"])  # 6-K interim figures are not annual

    def test_newest_taxonomy_wins_after_a_switch_to_ifrs(self):
        ann = lambda unit, vals: {"units": {unit: [fact(v, f"{y}-03-31", f"{y}-06-20", f"{y - 1}-04-01", "20-F") for y, v in vals]}}
        facts = {"facts": {"us-gaap": {"Revenues": ann("JPY", [(2017, 1), (2018, 2), (2019, 3), (2020, 4)])},
                           "ifrs-full": {"Revenue": ann("JPY", [(2020, 40), (2021, 50)])}}}
        rows, meta = extract(facts)
        self.assertEqual((meta["taxonomy"], [r["rev"] for r in rows]), ("ifrs-full", [40, 50]))

    def test_us_gaap_20f_filer_is_read(self):
        facts = {"facts": {"us-gaap": {"Revenues": {"units": {"CNY": [
            fact(500, "2023-12-31", "2024-04-20", "2023-01-01", "20-F"),
            fact(600, "2024-12-31", "2025-04-20", "2024-01-01", "20-F")]}}}}}
        rows, meta = extract(facts)
        self.assertEqual(([r["rev"] for r in rows], meta["currency"], meta["form"]), ([500, 600], "CNY", "20-F"))

    def test_new_reporting_currency_wins_over_the_old_majority(self):
        ann = lambda vals: [fact(v, f"{y}-12-31", f"{y + 1}-04-01", f"{y}-01-01", "20-F") for y, v in vals]
        facts = {"facts": {"us-gaap": {"Revenues": {"units": {
            "CNY": ann([(2019, 1), (2020, 2), (2021, 3), (2022, 4), (2023, 5)]),
            "USD": ann([(2023, 50), (2024, 60)])}}}}}  # switched to USD and restated 2023 as the comparative
        rows, meta = extract(facts)
        self.assertEqual((meta["currency"], [r["rev"] for r in rows]), ("USD", [50, 60]))

    def test_us_filer_with_a_stray_foreign_unit_stays_in_usd(self):
        ann = lambda vals: [fact(v, f"{y}-12-31", f"{y + 1}-02-01", f"{y}-01-01") for y, v in vals]
        facts = {"facts": {"us-gaap": {"Revenues": {"units": {
            "EUR": ann([(2023, 9), (2024, 9)]), "USD": ann([(2022, 100), (2023, 110), (2024, 120)])}}}}}
        self.assertEqual(extract(facts)[1]["currency"], "USD")

    def test_taxonomy_with_one_year_does_not_beat_a_full_history(self):
        ann = lambda vals: {"units": {"USD": [fact(v, f"{y}-12-31", f"{y + 1}-03-01", f"{y}-01-01", "20-F") for y, v in vals]}}
        facts = {"facts": {"us-gaap": {"Revenues": ann([(2022, 1), (2023, 2), (2024, 3)])},
                           "ifrs-full": {"Revenue": ann([(2025, 9)])}}}
        self.assertEqual(extract(facts)[1]["taxonomy"], "us-gaap")

    def test_form_is_the_newest_one(self):
        f = lambda y, form: fact(y, f"{y}-12-31", f"{y + 1}-03-01", f"{y}-01-01", form)
        facts = {"facts": {"us-gaap": {"Revenues": {"units": {"USD": [
            f(2021, "20-F"), f(2022, "20-F"), f(2023, "20-F"), f(2024, "10-K")]}}}}}
        self.assertEqual(extract(facts)[1]["form"], "10-K")

    def test_scope_differing_tags_are_never_mixed(self):
        # Trade receivables tagged in two older years, trade-and-other in all four: the series uses the first tag
        # that covers the two newest years.
        y4 = [2021, 2022, 2023, 2024]
        inst = lambda vals: {"units": {"EUR": [fact(v, f"{y}-12-31", f"{y + 1}-04-01", form="20-F") for y, v in vals]}}
        facts = {"facts": {"ifrs-full": {
            "Revenue": {"units": {"EUR": [fact(100, f"{y}-12-31", f"{y + 1}-04-01", f"{y}-01-01", "20-F") for y in y4]}},
            "CurrentTradeReceivables": inst([(2022, 10), (2023, 11)]),
            "TradeAndOtherCurrentReceivables": inst([(y, 30) for y in y4]),
            "LongtermBorrowings": inst([(2021, 5), (2022, 5), (2023, 5)]),
            "Borrowings": inst([(2024, 50)]),
        }}}
        rows, _ = extract(facts)
        self.assertEqual([r["rec"] for r in rows], [30, 30, 30, 30])
        self.assertEqual([r["ltd"] for r in rows], [None, None, None, 50])  # the newest year's tag: blanks, not a false jump

    def test_liabilities_fall_back_to_assets_minus_equity(self):
        one = lambda v, start=None: {"units": {"EUR": [fact(v, "2024-12-31", "2025-04-01", start, "20-F")]}}
        facts = {"facts": {"ifrs-full": {"Revenue": one(100, "2024-01-01"), "Assets": one(900), "Equity": one(300)}}}
        self.assertEqual(extract(facts)[0][0]["tl"], 600)


class Scores(unittest.TestCase):
    def test_beneish_flat_company(self):
        # Identical years: every index is 1 and TATA = (10-12)/100.
        b = beneish(row(**BASE), row(**BASE))
        expected = -4.84 + 0.92 + 0.528 + 0.404 + 0.892 + 0.115 - 0.172 - 0.327 + 4.679 * -0.02
        self.assertAlmostEqual(b["m"], expected)
        self.assertEqual(b["imputed"], [])

    def test_beneish_receivables_jump(self):
        cur = row(**{**BASE, "rec": 20.0})
        self.assertAlmostEqual(beneish(cur, row(**BASE))["idx"]["DSRI"], 2.0)

    def test_beneish_needs_enough_data(self):
        thin = row(rev=100.0, ni_cont=10.0, cfo=12.0, ta=100.0)
        self.assertIsNone(beneish(thin, thin))

    def test_altman(self):
        x = 6.56 * 0.2 + 3.26 * 0.25 + 6.72 * 0.2 + 1.05 * (40 / 60)
        self.assertAlmostEqual(altman(row(**BASE)), x)

    def test_piotroski_improving_company_scores_nine(self):
        prev = row(**BASE)
        cur = row(**{**BASE, "rev": 120.0, "cogs": 66.0, "ni": 15.0, "cfo": 20.0, "ca": 50.0, "ltd": 20.0, "shares": 9.0})
        p = piotroski(cur, prev)
        self.assertEqual((p["f"], p["of"]), (9, 9))


    def test_negative_gross_margin_is_imputed_not_ratioed(self):
        cur = row(**{**BASE, "cogs": 120.0})
        self.assertIn("GMI", beneish(cur, row(**BASE))["imputed"])

    def test_missing_year_breaks_comparison(self):
        a = row(**{**BASE, "end": "2020-12-31"})
        b = row(**{**BASE, "end": "2022-12-31", "rev": 200.0})
        y = metrics([a, b])[1]
        self.assertIsNone(y["growth"])
        self.assertIn("ends 730 days earlier", y["break"])


    def test_cash_conversion_blank_near_break_even(self):
        thin = row(**{**BASE, "ni": 0.1})
        self.assertIsNone(metrics([row(**BASE), thin])[1]["cash_conv"])

    def test_cash_conversion_kept_for_thin_margins_and_cash_burn(self):
        # A distributor earning 0.3% of revenue still has a meaningful ratio; so does cash burn beside a small profit.
        thin = row(**{**BASE, "rev": 1000.0, "ni": 3.0, "cfo": 6.0})
        self.assertAlmostEqual(metrics([row(**BASE), thin])[1]["cash_conv"], 2.0)
        burn = row(**{**BASE, "ni": 1.0, "cfo": -30.0})
        self.assertAlmostEqual(metrics([row(**BASE), burn])[1]["cash_conv"], -30.0)


class Flags(unittest.TestCase):
    def test_high_screening_profile_is_flagged(self):
        prev = row(**BASE)
        cur = row(**{**BASE, "rev": 160.0, "cogs": 110.0, "rec": 40.0, "ni": 30.0, "ni_cont": 30.0, "cfo": -5.0, "ta": 140.0})
        found = {f[1].split(" ")[0]: f[0] for f in flags(metrics([prev, cur]), financial=False)}
        self.assertEqual(found["Beneish"], "red")
        self.assertEqual(found["Receivables"], "red")
        self.assertEqual(found["Cash"], "red")

    def test_bank_gets_one_caveat(self):
        out = flags(metrics([row(**BASE), row(**BASE)], financial=True), financial=True)
        self.assertEqual(len(out), 1)


class PairGuard(unittest.TestCase):
    usd = staticmethod(lambda pairs, inst=False: {"units": {"USD": [fact(v, f"{y}-12-31", f"{y + 1}-02-01", None if inst else f"{y}-01-01")
                                                                    for y, v in pairs]}})

    def test_years_from_disagreeing_tags_are_not_compared(self):
        # Envela pattern: CostOfRevenue tags one segment, CostOfGoodsAndServicesSold the total; they share 2023.
        facts = {"facts": {"us-gaap": {
            "Revenues": self.usd([(2023, 170), (2024, 180)]),
            "CostOfRevenue": self.usd([(2023, 31)]),
            "CostOfGoodsAndServicesSold": self.usd([(2023, 138), (2024, 134)]),
        }}}
        rows = extract(facts)[0]
        self.assertEqual([r["cogs"] for r in rows], [31, 134])  # priority fill, as before
        self.assertEqual(rows[1]["mixed"], ["cogs"])
        rows = [dict(row(**BASE), end=r["end"], rev=r["rev"], cogs=r["cogs"], mixed=r["mixed"]) for r in rows]
        y = metrics(rows)[1]
        self.assertIn("GMI", y["beneish"]["mixed"])
        self.assertEqual(y["beneish"]["idx"]["GMI"], 1.0)
        self.assertTrue(next(c for c in y["piotroski"]["checks"] if c["name"] == "Gross margin improved")["mixed"])
        self.assertIn("cost of revenue comes from a different XBRL tag than last year's", y["pair_note"])

    def test_tags_that_agree_on_the_pairs_own_years_are_compared_and_others_are_not(self):
        same = {"facts": {"us-gaap": {"Revenues": self.usd([(2023, 100), (2024, 110)]),
                                      "CostOfRevenue": self.usd([(2022, 60), (2023, 61)]),
                                      "CostOfGoodsAndServicesSold": self.usd([(2023, 60), (2024, 70)])}}}
        self.assertEqual(extract(same)[0][1]["mixed"], [])  # 61 vs 60 on 2023: a synonym
        apart = {"facts": {"us-gaap": {"Revenues": self.usd([(2023, 100), (2024, 110)]),
                                       "CostOfRevenue": self.usd([(2023, 60)]),
                                       "CostOfGoodsAndServicesSold": self.usd([(2024, 70)])}}}
        self.assertEqual(extract(apart)[0][1]["mixed"], ["cogs"])  # neither tag reports the other year
        drifted = {"facts": {"us-gaap": {"Revenues": self.usd([(2022, 90), (2023, 100), (2024, 110)]),
                                         "CostOfRevenue": self.usd([(2022, 60), (2023, 20)]),
                                         "CostOfGoodsAndServicesSold": self.usd([(2022, 60), (2023, 61), (2024, 70)])}}}
        # Agree on 2022 but not on 2023, one of the pair's own years (the JinkoSolar "Revenues" drift): not compared.
        self.assertEqual(extract(drifted)[0][2]["mixed"], ["cogs"])
        near = {"facts": {"us-gaap": {"Revenues": self.usd([(2023, 100), (2024, 110)]),
                                      "CostOfRevenue": self.usd([(2023, 60)]),
                                      "CostOfGoodsAndServicesSold": self.usd([(2023, 57), (2024, 70)])}}}
        self.assertEqual(extract(near)[0][1]["mixed"], ["cogs"])  # 57 against 60 on 2023 is 5% apart: two definitions

    def test_revenue_from_disagreeing_tags_is_a_break(self):
        rows = [row(**BASE), row(**{**BASE, "end": "2025-12-31", "rev": 300.0, "mixed": ["rev"]})]
        y = metrics(rows)[1]
        self.assertIsNone(y["m"]); self.assertIsNone(y["f"]); self.assertIsNone(y["growth"])
        self.assertIn("different XBRL tags", y["break"])

    def test_fiscal_years_must_end_350_to_380_days_apart(self):
        # Aeternum pattern: a February year end, then a December one 306 days later.
        y = metrics([row(**{**BASE, "end": "2024-02-29"}), row(**{**BASE, "end": "2024-12-31"})])[1]
        self.assertIn("ends 306 days earlier", y["break"])
        self.assertIsNone(y["m"]); self.assertIsNone(y["accruals"])
        titles = [f[1] for f in flags([dict(y, end="2024-02-29", dio=10), dict(y, dio=40)], False)]
        self.assertFalse([t for t in titles if t.startswith(("Inventory", "Receivables", "Beneish"))])
        week53 = metrics([row(**{**BASE, "end": "2023-12-30"}), row(**{**BASE, "end": "2025-01-04"})])[1]  # 371 days
        self.assertNotIn("break", week53)


class NearZero(unittest.TestCase):
    def test_an_index_outside_the_bounds_gives_no_m_score_and_says_which(self):
        # Kelso pattern: the prior year's assets are almost all current assets and PP&E, so AQI explodes.
        prev = row(**{**BASE, "ca": 69.99999, "ppe": 30.0})
        years = metrics([prev, row(**BASE)])
        y = years[1]
        self.assertIsNone(y["m"]); self.assertIsNone(y["beneish"])
        self.assertIn("AQI is 3,000,000", y["m_why"])
        self.assertIn("this site accepts", y["m_why"])
        self.assertFalse([f for f in flags(years, False) if f[1].startswith(("Beneish", "Receivables"))])

    def test_accruals_ratio_outside_minus_one_to_one_gives_no_m_score(self):
        y = metrics([row(**BASE), row(**{**BASE, "ni_cont": 200.0})])[1]  # TATA = (200 - 12) / 100
        self.assertIsNone(y["m"])
        self.assertIn("TATA is 1.88", y["m_why"])

    def test_altman_below_minus_100_is_shown_as_text_and_keeps_its_level(self):
        tiny = row(**{**BASE, "ta": 0.01, "ca": 0.005, "cl": 20.0, "re": 0.0, "ebit": 0.0})  # Z'' about -13,000
        z = [f for f in flags(metrics([row(**BASE), tiny]), False) if f[1].startswith("Altman")][0]
        self.assertEqual(z[0], "red")
        self.assertIn("Altman Z'' below -100", z[1])
        self.assertNotIn("13", z[1])  # not the raw -13,xxx figure


class Meaningless(unittest.TestCase):
    def test_gross_margin_outside_the_range_and_the_days_built_on_it_are_n_m(self):
        y = metrics([row(**BASE), row(**{**BASE, "cogs": -50.0})])[1]  # (100 + 50) / 100 = 150%
        self.assertEqual(y["nm"], ["gm", "dio", "dpo"])
        self.assertIsNone(y["gm"]); self.assertIsNone(y["dio"]); self.assertIsNone(y["dpo"])
        self.assertIn("GMI", y["beneish"]["imputed"])
        page = (Path(__file__).parent.parent / "tickmark" / "template.html").read_text()
        self.assertIn("nm(y, 'gm', pct(y.gm))", page)
        self.assertIn("nm(y, 'dio',", page)


BANNED = re.compile(r"manipulat|fraud|bankrupt|going.concern|likely to|\b(buy|sell|avoid|watch|clean)\b", re.I)


class Wording(unittest.TestCase):
    def findings(self):
        """Every finding sentence the models can write, from profiles that score M, Z'' and F in each zone."""
        prev = row(**BASE)
        profiles = [row(**{**BASE, "rev": 160.0, "cogs": 110.0, "rec": 40.0, "ni": 30.0, "ni_cont": 30.0, "cfo": -5.0, "ta": 140.0}),
                    row(**{**BASE, "inv": 30.0, "ni": 40.0, "cfo": 5.0, "re": -80.0, "ca": 20.0, "cl": 60.0}),
                    row(**{**BASE, "cfo": 30.0}), row(**{**BASE, "ta": 0.01, "ca": 0.005, "re": 0.0, "ebit": 0.0}),
                    row(**{**BASE, "ca": 30.0, "cl": 30.0, "ebit": 10.0}),
                    row(**{**BASE, "ni": 2.0, "cfo": 1.0, "ca": 30.0, "ltd": 40.0, "shares": 12.0, "rev": 95.0, "cogs": 60.0})]
        out = []
        for cur in profiles:
            years = metrics([prev, cur])
            out += [t for f in flags(years, False) for t in f[1:]]
            out += [years[-1].get(k) for k in ("break", "m_why", "pair_note") if years[-1].get(k)]
        out += [t for f in flags(metrics([prev, prev], financial=True), financial=True) for t in f[1:]]
        out += [metrics([row(**BASE), row(**{**BASE, "rev": 5000.0})])[1]["break"], metrics([prev, row(**{**BASE, "ni_cont": 200.0})])[1]["m_why"]]
        return out

    def test_findings_state_measures_not_accusations_or_advice(self):
        texts = self.findings()
        titles = " | ".join(texts)
        for want in ("Beneish M-score", "is above the study's -1.78 cut-off", "distress zone", "grey zone", "safe zone",
                     "Piotroski F-score", "below -100"):
            self.assertIn(want, titles)  # the sentences under test were really written
        for t in texts:
            self.assertIsNone(BANNED.search(t), t)

    def test_a_company_without_current_assets_is_not_called_a_bank(self):
        title, detail = flags(metrics([row(**BASE), row(**BASE)], financial=True), financial=True)[0][1:]
        self.assertNotIn("Bank or insurer", title)
        self.assertIn("No current assets or cost of revenue reported", title)


class Page(unittest.TestCase):
    page = (Path(__file__).parent.parent / "tickmark" / "template.html").read_text()

    def test_page_has_no_accusing_or_advice_words(self):
        self.assertIsNone(BANNED.search(self.page))
        self.assertNotIn(" in the ${fy(last.end)} ${form}", self.page)  # flags come from the data, not the filing
        self.assertIn("from ${fy(last.end)} ${form} data", self.page)
        self.assertIn("Above −1.78: the study's cut-off", self.page)
        self.assertIn("these bounds are this site's rule, not the study's", self.page)

    def test_limits_are_stated_and_the_two_totals_note_is_wired(self):
        self.assertNotIn("Figures under review", self.page)  # the notice went out with the fix it stood in for
        self.assertIn("<p>Known limits:", self.page)  # a plain paragraph: not hidden
        self.assertIn("ys.filter(y => y.rev_other != null)", self.page)  # every year with a second figure, not the last only
        self.assertIn("${two.length ? ` The filing also tags revenue under a second tag", self.page)
        self.assertNotIn("two revenue totals", self.page)  # the second figure can be a part, so it is never called a total

    def test_a_line_at_the_top_names_the_wrong_figures_the_page_cannot_flag(self):
        tag = re.search(r'<body>\s*<div role="note"([^>]*)>(.*?)</div></div>', self.page, re.S)
        self.assertIsNotNone(tag)
        self.assertNotRegex(tag.group(1), r"hidden|display\s*:\s*none|visibility")
        self.assertIn("Some figures can be off.", tag.group(2))
        self.assertIn("only part of the costs", tag.group(2))
        self.assertIn("restated", tag.group(2))

    def test_disclaimer_is_visible_beside_the_results(self):
        html = render([{"name": "x", "flags": [], "years": []}])
        tag = re.search(r"<p([^>]*)>A model flag, not an accusation, and not investment advice\.", html)
        self.assertIsNotNone(tag)
        self.assertNotRegex(tag.group(1), r"hidden|display\s*:\s*none|visibility|aria-hidden")
        cls = re.search(r'class="([^"]+)"', tag.group(1)).group(1)
        rule = re.search(r"\." + cls + r"\{([^}]*)\}", html).group(1)
        self.assertNotRegex(rule, r"display\s*:\s*none|visibility\s*:\s*hidden|opacity\s*:\s*0[;}]|font-size\s*:\s*0")
        self.assertLess(html.index("not an accusation"), html.index('class="kpis"'))  # beside the results, not a footer


class Render(unittest.TestCase):
    def test_script_tag_cannot_be_closed_by_data(self):
        html = render([{"name": "</script><b>x"}])
        self.assertNotIn("</script><b>", html)


if __name__ == "__main__":
    unittest.main()
