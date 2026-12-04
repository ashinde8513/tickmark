"""Turn SEC XBRL company facts into annual figures, earnings-quality scores and plain-English flags."""
from datetime import date

MONEY = "money"  # stands for the company's reporting currency, chosen per company in extract()
ANNUAL_FORMS = ("10-K", "20-F", "40-F")  # domestic, foreign private issuer, Canadian (amendments included)

# Each line item: (kind, [us-gaap concepts in priority order], unit).
# Filers switch concepts over time (e.g. ASC 606 revenue in 2018), so concepts fill gaps per year (see extract).
ITEMS = {
    "rev": ("flow", ["RevenueFromContractWithCustomerExcludingAssessedTax", "Revenues", "SalesRevenueNet",
                     "RevenueFromContractWithCustomerIncludingAssessedTax", "SalesRevenueGoodsNet"], MONEY),
    "cogs": ("flow", ["CostOfRevenue", "CostOfGoodsAndServicesSold", "CostOfGoodsSold", "CostOfServices"], MONEY),
    "sga": ("flow", ["SellingGeneralAndAdministrativeExpense"], MONEY),
    "s_m": ("flow", ["SellingAndMarketingExpense"], MONEY),
    "g_a": ("flow", ["GeneralAndAdministrativeExpense"], MONEY),
    # Pre-tax income stands in when a filer tags no operating income (e.g. Nike): conservative, it's after interest.
    "ebit": ("flow", ["OperatingIncomeLoss",
                      "IncomeLossFromContinuingOperationsBeforeIncomeTaxesExtraordinaryItemsNoncontrollingInterest"], MONEY),
    "ni": ("flow", ["NetIncomeLoss", "ProfitLoss"], MONEY),
    "ni_cont": ("flow", ["IncomeLossFromContinuingOperations", "NetIncomeLoss", "ProfitLoss"], MONEY),
    "cfo": ("flow", ["NetCashProvidedByUsedInOperatingActivities",
                     "NetCashProvidedByUsedInOperatingActivitiesContinuingOperations"], MONEY),
    "dep": ("flow", ["DepreciationDepletionAndAmortization", "DepreciationAndAmortization",
                     "DepreciationAmortizationAndAccretionNet", "Depreciation"], MONEY),
    "shares": ("flow", ["WeightedAverageNumberOfDilutedSharesOutstanding"], "shares"),
    "rec": ("instant", ["AccountsReceivableNetCurrent", "ReceivablesNetCurrent"], MONEY),
    "inv": ("instant", ["InventoryNet"], MONEY),
    "ap": ("instant", ["AccountsPayableCurrent"], MONEY),
    "ca": ("instant", ["AssetsCurrent"], MONEY),
    "ppe": ("instant", ["PropertyPlantAndEquipmentNet",
                        "PropertyPlantAndEquipmentAndFinanceLeaseRightOfUseAssetAfterAccumulatedDepreciationAndAmortization"], MONEY),
    "ta": ("instant", ["Assets"], MONEY),
    "cl": ("instant", ["LiabilitiesCurrent"], MONEY),
    "ltd": ("instant", ["LongTermDebtNoncurrent", "LongTermDebtAndCapitalLeaseObligations", "LongTermDebt"], MONEY),
    "tl": ("instant", ["Liabilities"], MONEY),
    "eq": ("instant", ["StockholdersEquity", "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest"], MONEY),
    "eq_all": ("instant", ["StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest", "StockholdersEquity"], MONEY),
    "le": ("instant", ["LiabilitiesAndStockholdersEquity"], MONEY),
    "re": ("instant", ["RetainedEarningsAccumulatedDeficit"], MONEY),
}

# The same line items in the IFRS taxonomy (ifrs-full), used by most foreign filers on 20-F and 40-F.
IFRS = {
    "rev": ["Revenue", "RevenueFromContractsWithCustomers"],
    "cogs": ["CostOfSales"],
    "sga": ["SellingGeneralAndAdministrativeExpense", "DistributionAndAdministrativeExpense"],
    "s_m": ["SalesAndMarketingExpense", "DistributionCosts", "SellingExpense"],
    "g_a": ["GeneralAndAdministrativeExpense", "AdministrativeExpense"],
    "ebit": ["ProfitLossFromOperatingActivities", "ProfitLossBeforeTax"],
    "ni": ["ProfitLossAttributableToOwnersOfParent", "ProfitLoss"],
    "ni_cont": ["ProfitLossFromContinuingOperations", "ProfitLoss"],
    "cfo": ["CashFlowsFromUsedInOperatingActivities"],
    "dep": ["DepreciationAndAmortisationExpense", "AdjustmentsForDepreciationAndAmortisationExpense",
            "DepreciationAmortisationAndImpairmentLossReversalOfImpairmentLossRecognisedInProfitOrLoss",
            "AdjustmentsForDepreciationAndAmortisationExpenseAndImpairmentLossReversalOfImpairmentLossRecognisedInProfitOrLoss",
            "AdjustmentsForDepreciationExpense", "DepreciationExpense", "DepreciationPropertyPlantAndEquipment"],
    "shares": ["AdjustedWeightedAverageShares", "WeightedAverageShares"],
    "rec": ["CurrentTradeReceivables", "TradeAndOtherCurrentReceivables", "TradeReceivables", "TradeAndOtherReceivables"],
    "inv": ["Inventories"],
    "ap": ["TradeAndOtherCurrentPayablesToTradeSuppliers", "TradeAndOtherCurrentPayables"],
    "ca": ["CurrentAssets", "CurrentAssetsOtherThanAssetsOrDisposalGroupsClassifiedAsHeldForSaleOrAsHeldForDistributionToOwners"],
    "ppe": ["PropertyPlantAndEquipment", "PropertyPlantAndEquipmentIncludingRightofuseAssets"],
    "ta": ["Assets"],
    "cl": ["CurrentLiabilities", "CurrentLiabilitiesOtherThanLiabilitiesIncludedInDisposalGroupsClassifiedAsHeldForSale"],
    "ltd": ["LongtermBorrowings", "Borrowings"],  # Borrowings includes short-term: fine for year-over-year ratios
    "tl": ["Liabilities"],
    "eq": ["EquityAttributableToOwnersOfParent", "Equity"],
    "eq_all": ["Equity", "EquityAttributableToOwnersOfParent"],
    "le": ["EquityAndLiabilities"],
    "re": ["RetainedEarnings"],
}

# Beneish (1999) sample means: manipulators vs non-manipulators.
BENEISH = {  # name: (weight, manipulator mean, non-manipulator mean, plain meaning)
    "DSRI": (0.920, 1.465, 1.031, "Receivables growing faster than sales"),
    "GMI": (0.528, 1.193, 1.014, "Gross margin shrinking"),
    "AQI": (0.404, 1.254, 1.039, "More assets that are neither current nor PP&E"),
    "SGI": (0.892, 1.607, 1.134, "Sales growth"),
    "DEPI": (0.115, 1.077, 1.001, "Depreciating assets more slowly"),
    "SGAI": (-0.172, 1.041, 1.054, "Overhead rising relative to sales"),
    "LVGI": (-0.327, 1.111, 1.037, "Leverage rising"),
    "TATA": (4.679, 0.031, 0.018, "Earnings made of accruals, not cash"),
}
M_THRESHOLD = -1.78


# IFRS fallbacks for these differ in scope (trade vs trade-and-other receivables, long-term vs all borrowings,
# owners' vs total profit, diluted vs basic shares): one concept per company, never a mix across years.
LOCKED = {"rec", "ltd", "ap", "ppe", "dep", "ebit", "ni", "shares"}


def _annual(facts, concept, kind, unit):
    """end date -> value for one concept, from annual filings only, latest filing wins (picks up restatements)."""
    best = {}
    for f in facts.get(concept, {}).get("units", {}).get(unit, []):
        if not f.get("form", "").startswith(ANNUAL_FORMS):
            continue
        if kind == "flow":
            if "start" not in f:
                continue
            days = (date.fromisoformat(f["end"]) - date.fromisoformat(f["start"])).days
            if not 350 <= days <= 380:
                continue
        elif "start" in f:
            continue
        key = (f["filed"], f["form"])  # same-day tie: "10-K/A" sorts after "10-K", so the amendment wins
        if f["end"] not in best or key > best[f["end"]][0]:
            best[f["end"]] = (key, f["val"])
    return {end: val for end, (_, val) in best.items()}


def _currency(facts, concepts):
    """The reporting currency: the unit of the newest annual fact on core lines, the most-used unit on ties.
    A convenience translation (a USD column beside JPY in a Japanese 20-F) shares the newest date but has fewer
    facts, so it loses; a company that changed its reporting currency gets the new one."""
    seen = {}  # unit -> (newest end, count)
    for c in concepts:
        for unit, fs in facts.get(c, {}).get("units", {}).items():
            ends = [f["end"] for f in fs if f.get("form", "").startswith(ANNUAL_FORMS)]
            if ends and len(unit) == 3 and unit.isascii() and unit.isalpha() and unit.isupper():  # ISO 4217 code
                newest, n = seen.get(unit, ("", 0))
                seen[unit] = (max(newest, max(ends)), n + len(ends))
    return max(seen, key=seen.get) if seen else "USD"


def _one(maps, keep):
    """One concept for a whole series: the first in priority order that covers the two newest years (the pair
    the findings compare), else the newest year, else whichever covers the most years."""
    for need in (keep[-2:], keep[-1:]):
        for m in maps:
            if all(e in m for e in need):
                return m
    return max(maps, key=lambda m: sum(e in m for e in keep), default={})


def _form(facts, concepts):
    """The annual form of the newest figures (10-K, 20-F or 40-F), for wording and filing links."""
    newest = max(((f["end"], f["filed"], f["form"][:4]) for c in concepts for fs in facts.get(c, {}).get("units", {}).values()
                  for f in fs if f.get("form", "").startswith(ANNUAL_FORMS)), default=None)
    return newest[2] if newest else "10-K"


def extract(companyfacts, years=6):
    """-> (rows oldest first, {"currency", "form", "taxonomy"})."""
    facts = companyfacts.get("facts", {})
    options = []
    for tax, names in (("us-gaap", {k: v[1] for k, v in ITEMS.items()}), ("ifrs-full", IFRS)):
        if facts.get(tax):
            cur = _currency(facts[tax], names["rev"] + names["ni"] + names["ta"])
            maps = {k: [_annual(facts[tax], c, kind, cur if unit == MONEY else unit) for c in names[k]]
                    for k, (kind, _, unit) in ITEMS.items()}
            ends = max((set().union(*maps[k]) for k in ("rev", "ni")), key=len)  # revenue on ties
            options.append((len(ends) >= 2, max(ends, default=""), len(ends), tax == "us-gaap", ends, maps, cur, tax, names))
    if not options:
        return [], {"currency": "USD", "form": "10-K", "taxonomy": None}
    # A taxonomy with two or more years first; then the newest fiscal year wins (Toyota and Sony moved from
    # US GAAP to IFRS); then the most years.
    _, _, _, _, ends, maps, cur, tax, names = max(options, key=lambda o: o[:4])
    meta = {"currency": cur, "form": _form(facts[tax], names["rev"] + names["ni"]), "taxonomy": tax}
    # Drop fiscal-year ends that are too close together (transition periods and stray comparatives).
    keep = []
    for e in sorted(ends):
        if not keep or (date.fromisoformat(e) - date.fromisoformat(keep[-1])).days > 300:
            keep.append(e)
        else:
            keep[-1] = e
    keep = keep[-years:]
    # Concepts fill gaps year by year in priority order (filers move between synonyms over time). Under IFRS the
    # LOCKED items take a single concept instead: a blank year beats a false jump between two definitions.
    # US GAAP keeps the year-by-year fill for now: changing it moves existing results, so measure first.
    series = {k: _one(ms, keep) if tax == "ifrs-full" and k in LOCKED else {e: v for m in reversed(ms) for e, v in m.items()}
              for k, ms in maps.items()}
    rows = []
    for e in keep:
        r = {"end": e, **{k: s.get(e) for k, s in series.items()}}
        if r["tl"] is None and r["eq_all"] is not None and (r["le"] is not None or r["ta"] is not None):
            r["tl"] = (r["le"] if r["le"] is not None else r["ta"]) - r["eq_all"]  # liabilities = assets - equity
        if r["sga"] is None and r["s_m"] is not None and r["g_a"] is not None:
            r["sga"] = r["s_m"] + r["g_a"]
        rows.append(r)
    return rows, meta


def div(a, b):
    return None if a is None or b is None or b == 0 else a / b


def sub(a, b):
    return None if a is None or b is None else a - b


def beneish(c, p):
    pos = lambda v: v if v is not None and v > 0 else None  # a ratio of negative margins means nothing
    gm = lambda r: pos(div(sub(r["rev"], r["cogs"]), r["rev"]))
    aq = lambda r: None if None in (r["ca"], r["ppe"]) or not r["ta"] else pos(1 - (r["ca"] + r["ppe"]) / r["ta"])
    dr = lambda r: None if None in (r["dep"], r["ppe"]) else div(r["dep"], r["dep"] + r["ppe"])
    lev = lambda r: None if r["cl"] is None else div(r["cl"] + (r["ltd"] or 0), r["ta"])
    raw = {
        "DSRI": div(div(c["rec"], c["rev"]), div(p["rec"], p["rev"])),
        "GMI": div(gm(p), gm(c)),
        "AQI": div(aq(c), aq(p)),
        "SGI": div(c["rev"], p["rev"]),
        "DEPI": div(dr(p), dr(c)),
        "SGAI": div(div(c["sga"], c["rev"]), div(p["sga"], p["rev"])),
        "LVGI": div(lev(c), lev(p)),
        "TATA": div(sub(c["ni_cont"], c["cfo"]), c["ta"]),
    }
    imputed = [k for k, v in raw.items() if v is None]
    if raw["SGI"] is None or raw["TATA"] is None or len(imputed) > 2:
        return None  # too little data for the model to mean anything
    idx = {k: (v if v is not None else 1.0) for k, v in raw.items()}  # standard practice: missing index = neutral 1
    m = -4.84 + sum(BENEISH[k][0] * v for k, v in idx.items())
    return {"m": m, "idx": idx, "imputed": imputed}


def altman(c):
    """Altman Z'' (non-manufacturer, book-equity form): needs no share price."""
    x = [div(sub(c["ca"], c["cl"]), c["ta"]), div(c["re"], c["ta"]), div(c["ebit"], c["ta"]), div(c["eq_all"], c["tl"])]
    if None in x:
        return None
    return 6.56 * x[0] + 3.26 * x[1] + 6.72 * x[2] + 1.05 * x[3]


def piotroski(c, p):
    roa = lambda r: div(r["ni"], r["ta"])
    lev = lambda r: div(r["ltd"] or 0, r["ta"])
    cr = lambda r: div(r["ca"], r["cl"])
    gm = lambda r: div(sub(r["rev"], r["cogs"]), r["rev"])
    at = lambda r: div(r["rev"], r["ta"])
    gt = lambda a, b: None if a is None or b is None else a > b
    checks = [
        ("Profitable", gt(roa(c), 0)),
        ("Cash from operations positive", gt(c["cfo"], 0)),
        ("Return on assets improved", gt(roa(c), roa(p))),
        ("Cash flow beats net income", gt(c["cfo"], c["ni"])),
        ("Long-term leverage fell", None if lev(c) is None or lev(p) is None else lev(c) < lev(p) or lev(c) == lev(p) == 0),
        ("Current ratio improved", gt(cr(c), cr(p))),
        ("No share dilution", None if c["shares"] is None or p["shares"] is None else c["shares"] <= p["shares"]),
        ("Gross margin improved", gt(gm(c), gm(p))),
        ("Asset turnover improved", gt(at(c), at(p))),
    ]
    scored = [ok for _, ok in checks if ok is not None]
    return {"f": sum(scored), "of": len(scored), "checks": [{"name": n, "ok": ok} for n, ok in checks]}


def metrics(rows, financial=False):
    out = []
    for i, c in enumerate(rows):
        p = rows[i - 1] if i else None
        if p and (date.fromisoformat(c["end"]) - date.fromisoformat(p["end"])).days > 400:
            p = None  # a missing year: never compare non-adjacent years
        y = {"end": c["end"]}
        y["rev"], y["ni"], y["cfo"], y["ta"] = c["rev"], c["ni"], c["cfo"], c["ta"]
        y["gm"] = div(sub(c["rev"], c["cogs"]), c["rev"])
        cc = div(c["cfo"], c["ni"]) if (c["ni"] or 0) > 0 else None
        y["cash_conv"] = cc if cc is not None and cc <= 10 else None  # net income near zero: the ratio explodes (BP: 445x)
        y["dso"] = None if div(c["rec"], c["rev"]) is None else 365 * c["rec"] / c["rev"]
        y["dio"] = None if div(c["inv"], c["cogs"]) is None else 365 * c["inv"] / c["cogs"]
        y["dpo"] = None if div(c["ap"], c["cogs"]) is None else 365 * c["ap"] / c["cogs"]
        y["z"] = None if financial else altman(c)
        if p:
            y["growth"] = None if div(c["rev"], p["rev"]) is None else c["rev"] / p["rev"] - 1
            avg_ta = None if None in (c["ta"], p["ta"]) else (c["ta"] + p["ta"]) / 2
            y["accruals"] = div(sub(c["ni"], c["cfo"]), avg_ta)
            y["beneish"] = None if financial else beneish(c, p)
            y["m"] = y["beneish"]["m"] if y["beneish"] else None
            y["piotroski"] = None if financial else piotroski(c, p)
            pio = y["piotroski"]
            # Scale to the usual 0-9 range when a check had no data, so thresholds mean the same thing.
            y["f"] = round(9 * pio["f"] / pio["of"]) if pio and pio["of"] >= 7 else None
        out.append(y)
    return out


def flags(years, financial):
    """Plain-English findings for the latest year. level: red | amber | green."""
    if financial:
        return [("amber", "Bank or insurer: most screens don't apply",
                 "No current assets or cost of revenue are reported. Beneish, Altman and Piotroski were built on "
                 "industrial companies, so read the scores below with caution.")]
    if len(years) < 2:
        return []
    c, p = years[-1], years[-2]
    out = []
    b = c.get("beneish")
    if c.get("m") is not None:
        if c["m"] > M_THRESHOLD:
            top = sorted(((BENEISH[k][0] * (v - (0 if k == "TATA" else 1)), k) for k, v in b["idx"].items()), reverse=True)[0][1]
            out.append(("red", f"Beneish M-score {c['m']:.2f} is above {M_THRESHOLD}",
                        f"That profile resembles the earnings manipulators in Beneish's sample. "
                        f"The biggest push comes from {top}: {BENEISH[top][3].lower()}."
                        + (" Fast-growing companies often trip the model on growth alone, so check the other indices."
                           if top == "SGI" else "")))
        elif c["m"] < -2.22:
            out.append(("green", f"Beneish M-score {c['m']:.2f} is well clear of the line",
                        "Below -2.22, Beneish's model rarely flags a company."))
    if b and b["idx"]["DSRI"] > 1.3 and "DSRI" not in b["imputed"]:
        out.append(("red" if b["idx"]["DSRI"] > 1.465 else "amber", "Receivables outran sales",
                    f"Days sales outstanding went from {p['dso']:.0f} to {c['dso']:.0f}. "
                    "Sales booked but not yet collected can be pulled forward or simply uncollectable."))
    cc = [y["cash_conv"] for y in years[-3:] if y.get("cash_conv") is not None]
    if c.get("cash_conv") is not None and c["cash_conv"] < 0.8:
        weak = sum(v < 0.8 for v in cc)
        said = ("Operating cash flow was negative while net income was positive this year" if c["cash_conv"] < 0
                else f"Operating cash flow was {c['cash_conv']:.0%} of net income this year")
        out.append(("red" if weak >= 2 or c["cash_conv"] < 0 else "amber", "Profit is not turning into cash", said
                    + (f", and under 80% in {weak} of the last {len(cc)} years." if weak >= 2 else ".")))
    elif c.get("cash_conv") is not None and c["cash_conv"] > 1.1:
        out.append(("green", "Cash flow backs up earnings", f"Operating cash flow was {c['cash_conv']:.1f}x net income."))
    if c.get("accruals") is not None and c["accruals"] > 0.1:
        out.append(("amber", "High accruals", f"Net income exceeded operating cash flow by {c['accruals']:.0%} of assets. "
                    "Sloan (1996) found high-accrual firms tend to see earnings fall back."))
    if c.get("dio") and p.get("dio") and c["dio"] > 1.2 * p["dio"] and c["dio"] - p["dio"] >= 10 and (c.get("growth") or 0) < c["dio"] / p["dio"] - 1:
        out.append(("amber", "Inventory piling up", f"Days inventory rose from {p['dio']:.0f} to {c['dio']:.0f}, faster than sales grew. "
                    "Watch for write-downs or discounting."))
    if c.get("z") is not None:
        if c["z"] < 1.1:
            out.append(("red", f"Altman Z'' of {c['z']:.2f} is in the distress zone", "Below 1.1 the model reads elevated bankruptcy risk."))
        elif c["z"] < 2.6:
            out.append(("amber", f"Altman Z'' of {c['z']:.2f} is in the grey zone", "Between 1.1 and 2.6 the model is inconclusive."))
        else:
            out.append(("green", f"Altman Z'' of {c['z']:.2f} is in the safe zone", "Above 2.6 the model reads low bankruptcy risk."))
    if c.get("f") is not None:
        pio = c["piotroski"]
        scaled = "" if pio["of"] == 9 else f" Scaled from {pio['f']} of {pio['of']} checks with data."
        if c["f"] <= 3:
            out.append(("red", f"Piotroski F-score {c['f']} of 9", "Fundamentals weakened on most of the checks." + scaled))
        elif c["f"] >= 7:
            out.append(("green", f"Piotroski F-score {c['f']} of 9", "Fundamentals improved on most of the checks." + scaled))
    order = {"red": 0, "amber": 1, "green": 2}
    return sorted(out, key=lambda f: order[f[0]])


def analyze(ticker, cik, name, companyfacts):
    rows, meta = extract(companyfacts)
    if len(rows) < 2:
        raise ValueError(f"{ticker}: fewer than two annual-report years in SEC XBRL data")
    financial = rows[-1]["ca"] is None and rows[-1]["cogs"] is None
    years = metrics(rows, financial)
    return {
        "ticker": ticker.upper(), "cik": cik, "name": companyfacts.get("entityName") or name,
        "financial": financial, "years": years, **meta,
        "flags": [{"level": l, "title": t, "detail": d} for l, t, d in flags(years, financial)],
        "source": f"https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&CIK={cik:010d}&type={meta['form']}",
    }
