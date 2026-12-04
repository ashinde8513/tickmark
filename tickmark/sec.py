"""SEC EDGAR access: ticker lookup and XBRL company facts, cached on disk for a day."""
import json
import os
import re
import time
import urllib.request
from pathlib import Path

# SEC fair-access policy rejects requests without a User-Agent naming a contact: TICKMARK_UA="Your Name you@domain.com".
CACHE = Path(os.environ.get("TICKMARK_CACHE", Path.home() / ".cache" / "tickmark"))
TTL = 24 * 3600


def _get(url, name):
    CACHE.mkdir(parents=True, exist_ok=True)
    path = CACHE / name
    if path.exists() and time.time() - path.stat().st_mtime < TTL:
        return json.loads(path.read_text())
    ua = os.environ.get("TICKMARK_UA", "")
    if "@" not in ua:
        raise RuntimeError('SEC requires a contact in the User-Agent: export TICKMARK_UA="Your Name you@domain.com"')
    req = urllib.request.Request(url, headers={"User-Agent": ua, "Accept-Encoding": "identity"})
    with urllib.request.urlopen(req, timeout=30) as r:
        body = r.read()
    data = json.loads(body)
    path.write_bytes(body)
    time.sleep(0.15)  # stay well under SEC's 10 requests/second limit
    return data


def lookup(ticker):
    """Return (cik, title) for a ticker, e.g. 'AAPL' -> (320193, 'Apple Inc.')."""
    t = ticker.strip().upper().replace(".", "-")
    if not re.fullmatch(r"[A-Z0-9-]{1,10}", t):
        raise ValueError(f"not a ticker: {ticker!r}")
    for row in _get("https://www.sec.gov/files/company_tickers.json", "tickers.json").values():
        if row["ticker"] == t:
            return int(row["cik_str"]), row["title"]
    raise LookupError(f"{t} is not in SEC's ticker list")


def company_facts(cik):
    return _get(f"https://data.sec.gov/api/xbrl/companyfacts/CIK{cik:010d}.json", f"facts-{cik}.json")
