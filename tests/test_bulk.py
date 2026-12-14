import json
import tempfile
import unittest
import zipfile
from pathlib import Path

from tickmark.analyze import series_break
from tickmark.bulk import BREAKS, MIN_RANKED, build


def facts(name, rev):
    usd = lambda vals, flow=True: {"units": {"USD": [
        {"val": v, "end": f"{y}-12-31", "filed": f"{y + 1}-02-01", "form": "10-K", **({"start": f"{y}-01-01"} if flow else {})}
        for y, v in vals]}}
    return {"entityName": name, "facts": {"us-gaap": {
        "Revenues": usd([(2022, rev), (2023, rev * 1.1)]),
        "NetIncomeLoss": usd([(2022, 10), (2023, 12)]),
        "CostOfRevenue": usd([(2022, rev * 0.6), (2023, rev * 0.66)]),  # not a bank: scored and ranked
        "NetCashProvidedByUsedInOperatingActivities": usd([(2022, 12), (2023, 14)]),
        "Assets": usd([(2022, 100), (2023, 110)], flow=False),
    }}}


class Bulk(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        with zipfile.ZipFile(self.dir / "f.zip", "w") as z:
            z.writestr("CIK0000000001.json", json.dumps(facts("Alpha Corp", 100)))
            z.writestr("CIK0000000002.json", json.dumps(facts("Beta <b>Inc", 50)))
            z.writestr("CIK0000000003.json", json.dumps({"facts": {}}))  # no tickers row: ignored
        (self.dir / "t.json").write_text(json.dumps({
            "0": {"cik_str": 1, "ticker": "ALPH", "title": "Alpha"},
            "1": {"cik_str": 2, "ticker": "BETA", "title": "Beta"},
            "2": {"cik_str": 1, "ticker": "ALPH-B", "title": "Alpha"},
        }))

    def test_writes_index_and_company_files(self):
        out = self.dir / "site"
        build(self.dir / "f.zip", self.dir / "t.json", out, min_companies=1, min_ifrs=0, min_ranked=0)
        index = json.loads((out / "data" / "index.json").read_text())
        self.assertEqual([r[0] for r in index], ["ALPH", "BETA", "ALPH-B"])
        self.assertEqual(index[2][2], 1)  # second ticker points at the same company file
        self.assertEqual(json.loads((out / "data" / "1.json").read_text())["ticker"], "ALPH")
        html = (out / "index.html").read_text()
        self.assertIn('"remote":{"data":"data/"', html)

    def test_the_unsettled_revenue_pair_has_its_own_summary_name(self):
        why = series_break({"slip": True, "rev": 1.0}, {"rev": 1.0})
        self.assertEqual([v for k, v in BREAKS.items() if k in why], ["revenue tags 1,000 times apart, not settled"])
        self.assertNotIn("units error", " ".join(BREAKS.values()))

    def test_refuses_to_publish_a_gutted_site(self):
        with self.assertRaises(SystemExit):
            build(self.dir / "f.zip", self.dir / "t.json", self.dir / "site", min_companies=5, min_ifrs=0, min_ranked=0)

    def test_refuses_when_too_many_listed_filers_are_skipped(self):
        # CIK 3 is listed but has no annual-report figures: 1 skipped of 3 is over the 30% ceiling.
        rows = json.loads((self.dir / "t.json").read_text())
        rows["3"] = {"cik_str": 3, "ticker": "THIN", "title": "Thin"}
        (self.dir / "t3.json").write_text(json.dumps(rows))
        with self.assertRaises(SystemExit) as e:
            build(self.dir / "f.zip", self.dir / "t3.json", self.dir / "site", min_companies=1, min_ifrs=0, min_ranked=0)
        self.assertIn("skipped 1", str(e.exception))
        self.assertFalse((self.dir / "site" / "data" / "index.json").exists())

    def test_builds_when_skips_stay_under_the_ceiling(self):
        # 1 skipped of 4 listed is 25%, under the ceiling: with the test above (33%), this pins MAX_SKIP between the two.
        with zipfile.ZipFile(self.dir / "f.zip", "a") as z:
            z.writestr("CIK0000000004.json", json.dumps(facts("Delta Co", 70)))
        rows = json.loads((self.dir / "t.json").read_text())
        rows["3"] = {"cik_str": 3, "ticker": "THIN", "title": "Thin"}
        rows["4"] = {"cik_str": 4, "ticker": "DELT", "title": "Delta"}
        (self.dir / "t4.json").write_text(json.dumps(rows))
        build(self.dir / "f.zip", self.dir / "t4.json", self.dir / "site", min_companies=1, min_ifrs=0, min_ranked=0)
        self.assertEqual(len(json.loads((self.dir / "site" / "data" / "index.json").read_text())), 4)

    def test_refuses_when_ifrs_filers_vanish(self):
        with self.assertRaises(SystemExit):
            build(self.dir / "f.zip", self.dir / "t.json", self.dir / "site", min_companies=1, min_ifrs=1, min_ranked=0)

    def test_refuses_when_too_few_companies_are_ranked(self):
        self.assertEqual(MIN_RANKED, 3500)
        with self.assertRaises(SystemExit) as e:  # both companies rank on a 2024 build date; three are required
            build(self.dir / "f.zip", self.dir / "t.json", self.dir / "site", min_companies=1, min_ifrs=0, min_ranked=3, built="2024-06-01")
        self.assertIn("2 ranked", str(e.exception))
        build(self.dir / "f.zip", self.dir / "t.json", self.dir / "site", min_companies=1, min_ifrs=0, min_ranked=2, built="2024-06-01")

    def test_a_malformed_record_skips_that_company_not_the_build(self):
        with zipfile.ZipFile(self.dir / "f.zip", "a") as z:
            z.writestr("CIK0000000007.json", json.dumps(facts("Bad \ud800 Co", 80)))  # a lone surrogate
            z.writestr("CIK0000000008.json", json.dumps({**facts("x", 90), "entityName": 12345}))
        rows = json.loads((self.dir / "t.json").read_text())
        rows["7"] = {"cik_str": 7, "ticker": "BADC", "title": "Bad"}
        rows["8"] = {"cik_str": 8, "ticker": "NUMB", "title": "Numb"}
        (self.dir / "t8.json").write_text(json.dumps(rows))
        out = self.dir / "site"
        build(self.dir / "f.zip", self.dir / "t8.json", out, min_companies=1, min_ifrs=0, min_ranked=0, built="2024-06-01")
        index = json.loads((out / "data" / "index.json").read_text())
        self.assertEqual([r[:2] for r in index if r[0] in ("BADC", "NUMB")], [["NUMB", "12345"]])
        self.assertFalse((out / "data" / "7.json").exists())  # nothing half-written for the skipped company
        self.assertFalse((out / "c" / "badc").exists())
        self.assertFalse((out / "csv" / "badc.csv").exists())
        self.assertIn("12345", (out / "screens" / "screens.json").read_text())


if __name__ == "__main__":
    unittest.main()
