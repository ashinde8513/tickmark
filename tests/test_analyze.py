import unittest

from tickmark.analyze import ITEMS, altman, beneish, extract, flags, metrics, piotroski
from tickmark.__main__ import render


def row(**kw):
    r = {"end": "2024-12-31", **{k: None for k in ITEMS}}
    r.update(kw)
    return r


BASE = dict(rev=100.0, cogs=60.0, sga=20.0, ebit=20.0, ni=10.0, ni_cont=10.0, cfo=12.0, dep=5.0, shares=10.0,
            rec=10.0, inv=8.0, ap=6.0, ca=40.0, ppe=30.0, ta=100.0, cl=20.0, ltd=30.0, tl=60.0, eq=40.0, eq_all=40.0, re=25.0)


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
        self.assertNotIn("growth", metrics([a, b])[1])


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
    def test_manipulator_profile_is_flagged(self):
        prev = row(**BASE)
        cur = row(**{**BASE, "rev": 160.0, "cogs": 110.0, "rec": 40.0, "ni": 30.0, "ni_cont": 30.0, "cfo": -5.0, "ta": 140.0})
        found = {f[1].split(" ")[0]: f[0] for f in flags(metrics([prev, cur]), financial=False)}
        self.assertEqual(found["Beneish"], "red")
        self.assertEqual(found["Receivables"], "red")
        self.assertEqual(found["Profit"], "red")

    def test_bank_gets_one_caveat(self):
        out = flags(metrics([row(**BASE), row(**BASE)], financial=True), financial=True)
        self.assertEqual(len(out), 1)


class Render(unittest.TestCase):
    def test_script_tag_cannot_be_closed_by_data(self):
        html = render([{"name": "</script><b>x"}])
        self.assertNotIn("</script><b>", html)


if __name__ == "__main__":
    unittest.main()
