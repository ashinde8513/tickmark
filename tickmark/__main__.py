"""python3 -m tickmark AAPL PTON [--out report.html] [--json]"""
import argparse
import json
import sys
from datetime import date
from pathlib import Path

from .analyze import analyze
from .sec import company_facts, lookup

TEMPLATE = Path(__file__).with_name("template.html")


def run(tickers):
    out = []
    for t in tickers:
        try:
            cik, name = lookup(t)
            out.append(analyze(t, cik, name, company_facts(cik), date.today().isoformat()))
            print(f"  {t.upper():6} ok  {len(out[-1]['flags'])} findings", file=sys.stderr)
        except Exception as e:  # one bad ticker shouldn't sink a batch
            print(f"  {t.upper():6} skipped: {e}", file=sys.stderr)
    return out


def render(companies, remote=None):
    """remote: {"data": "data/", "featured": [[ticker, level], ...]} makes the page fetch companies on demand."""
    payload = {"built": date.today().isoformat(), "companies": companies, "remote": remote}
    # No raw "<" inside the script element: blocks </script> and <!-- tricks from SEC-sourced strings.
    blob = json.dumps(payload, separators=(",", ":")).replace("<", "\\u003c")
    return TEMPLATE.read_text().replace("/*DATA*/null", blob)


def main(argv=None):
    ap = argparse.ArgumentParser(prog="tickmark", description="Earnings-quality screen from SEC 10-K data.")
    ap.add_argument("tickers", nargs="+")
    ap.add_argument("--out", default="tickmark.html")
    ap.add_argument("--json", action="store_true", help="print JSON instead of writing HTML")
    a = ap.parse_args(argv)
    companies = run(a.tickers)
    if not companies:
        sys.exit("no companies analyzed")
    if a.json:
        print(json.dumps(companies, indent=1))
    else:
        Path(a.out).write_text(render(companies))
        print(f"wrote {a.out}", file=sys.stderr)


if __name__ == "__main__":
    main()
