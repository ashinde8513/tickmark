import json
import tempfile
import unittest
import zipfile
from pathlib import Path

from tickmark.bulk import build


def facts(name, rev):
    usd = lambda vals, flow=True: {"units": {"USD": [
        {"val": v, "end": f"{y}-12-31", "filed": f"{y + 1}-02-01", "form": "10-K", **({"start": f"{y}-01-01"} if flow else {})}
        for y, v in vals]}}
    return {"entityName": name, "facts": {"us-gaap": {
        "Revenues": usd([(2022, rev), (2023, rev * 1.1)]),
        "NetIncomeLoss": usd([(2022, 10), (2023, 12)]),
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
        build(self.dir / "f.zip", self.dir / "t.json", out, min_companies=1, min_ifrs=0)
        index = json.loads((out / "data" / "index.json").read_text())
        self.assertEqual([r[0] for r in index], ["ALPH", "BETA", "ALPH-B"])
        self.assertEqual(index[2][2], 1)  # second ticker points at the same company file
        self.assertEqual(json.loads((out / "data" / "1.json").read_text())["ticker"], "ALPH")
        html = (out / "index.html").read_text()
        self.assertIn('"remote":{"data":"data/"', html)

    def test_refuses_to_publish_a_gutted_site(self):
        with self.assertRaises(SystemExit):
            build(self.dir / "f.zip", self.dir / "t.json", self.dir / "site", min_companies=5, min_ifrs=0)

    def test_refuses_when_ifrs_filers_vanish(self):
        with self.assertRaises(SystemExit):
            build(self.dir / "f.zip", self.dir / "t.json", self.dir / "site", min_companies=1, min_ifrs=1)


if __name__ == "__main__":
    unittest.main()
