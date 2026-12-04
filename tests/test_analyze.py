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
