import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tickmark import sec


TICKERS = {
    "0": {"cik_str": 320193, "ticker": "AAPL", "title": "Apple Inc."},
    "1": {"cik_str": 1067983, "ticker": "BRK-B", "title": "BERKSHIRE HATHAWAY INC"},
}


class Lookup(unittest.TestCase):
    def test_dot_and_case_normalise_to_sec_ticker(self):
        with mock.patch.object(sec, "_get", return_value=TICKERS) as get:
            self.assertEqual(sec.lookup(" brk.b "), (1067983, "BERKSHIRE HATHAWAY INC"))
        get.assert_called_once_with("https://www.sec.gov/files/company_tickers.json", "tickers.json")

    def test_invalid_tickers_raise_before_any_fetch(self):
        with mock.patch.object(sec, "_get") as get:
            for bad in ("", "  ", "AA PL", "AAPL!", "ABCDEFGHIJK"):
                with self.assertRaises(ValueError):
                    sec.lookup(bad)
        get.assert_not_called()

    def test_unknown_ticker_raises_lookup_error(self):
        with mock.patch.object(sec, "_get", return_value=TICKERS):
            with self.assertRaises(LookupError):
                sec.lookup("ZZZZ")

    def test_company_facts_zero_pads_cik(self):
        with mock.patch.object(sec, "_get", return_value={}) as get:
            sec.company_facts(320193)
        get.assert_called_once_with(
            "https://data.sec.gov/api/xbrl/companyfacts/CIK0000320193.json", "facts-320193.json")


class Get(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.cache = Path(self.tmp.name)
        patcher = mock.patch.object(sec, "CACHE", self.cache)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_fresh_cache_hit_needs_no_user_agent_or_network(self):
        (self.cache / "tickers.json").write_text(json.dumps(TICKERS))
        with mock.patch.dict(os.environ, {}, clear=True), \
                mock.patch.object(sec.urllib.request, "urlopen") as urlopen:
            self.assertEqual(sec._get("https://example.invalid/x", "tickers.json"), TICKERS)
        urlopen.assert_not_called()

    def test_cache_miss_without_contact_user_agent_raises(self):
        with mock.patch.dict(os.environ, {"TICKMARK_UA": "No Contact Here"}, clear=True), \
                mock.patch.object(sec.urllib.request, "urlopen") as urlopen:
            with self.assertRaises(RuntimeError):
                sec._get("https://example.invalid/x", "tickers.json")
        urlopen.assert_not_called()


if __name__ == "__main__":
    unittest.main()
