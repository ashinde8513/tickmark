"""Turn SEC XBRL company facts into annual figures, earnings-quality scores and plain-English flags."""
from datetime import date

MONEY = "money"  # stands for the company's reporting currency, chosen per company in extract()
ANNUAL_FORMS = ("10-K", "20-F", "40-F")  # domestic, foreign private issuer, Canadian (amendments included)

# Each line item: (kind, [us-gaap concepts in priority order], unit).
# Filers switch concepts over time (e.g. ASC 606 revenue in 2018), so concepts fill gaps per year (see extract).
ITEMS = {
    # Total-revenue concepts first, then revenue from contracts with customers, which leaves out lease, interest and
    # hedging lines and so can sit below or above the income-statement total (see _revenue).
    "rev": ("flow", ["Revenues", "RegulatedAndUnregulatedOperatingRevenue", "RevenuesNetOfInterestExpense", "SalesRevenueNet",
                     "RevenueFromContractWithCustomerExcludingAssessedTax",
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
    # The next four are read only to tell which revenue concept the income statement totals (see _revenue).
    "excise": ("flow", ["ExciseAndSalesTaxes"], MONEY),
    "gp": ("flow", ["GrossProfit"], MONEY),
    "costs": ("flow", ["CostsAndExpenses", "OperatingExpenses", "OperatingCostsAndExpenses", "BenefitsLossesAndExpenses"], MONEY),
    "nonop": ("flow", ["NonoperatingIncomeExpense"], MONEY),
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
    "excise": [],
    "gp": ["GrossProfit"],
    "costs": [],
    "nonop": [],
}

# Beneish (1999) sample means: the study's flagged sample vs its comparison sample.
BENEISH = {  # name: (weight, flagged-sample mean, comparison-sample mean, plain meaning)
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
# Latest annual figures older than this at build time (the company stopped filing, or SEC's XBRL data lags its newest
# report): no flags and no place in the rankings.
STALE_DAYS = 730
# This site's rule, not the study's: an index outside these bounds comes from a near-zero figure in one year, and one
# such index can carry the whole score (Kelso's AQI of 78,086), so no M-score is given.
INDEX_RANGE, TATA_RANGE = (0.1, 10), (-1, 1)
# The lines each comparison with the year before uses. A line whose two years come from tags that disagree is left out.
SAME = 0.02   # two tags give "the same figure" for a year when they are within 2% of each other
PART = 0.5    # a revenue tag under half of another listed one for the year is a part of the total, not the total
NEEDS = {"DSRI": ("rec", "rev"), "GMI": ("rev", "cogs"), "AQI": ("ca", "ppe", "ta"), "SGI": ("rev",), "DEPI": ("dep", "ppe"),
         "SGAI": ("sga", "rev"), "LVGI": ("cl", "ltd", "ta"), "TATA": (),
         "Return on assets improved": ("ni", "ta"), "Long-term leverage fell": ("ltd", "ta"),
         "Current ratio improved": ("ca", "cl"), "No share dilution": ("shares",), "Gross margin improved": ("rev", "cogs"),
         "Asset turnover improved": ("rev", "ta")}
PLAIN = {"rev": "revenue", "cogs": "cost of revenue", "rec": "receivables", "ca": "current assets", "ppe": "property and equipment",
         "ta": "total assets", "dep": "depreciation", "sga": "overhead (SG&A)", "cl": "current liabilities", "ltd": "long-term debt",
         "ni": "net income", "shares": "share count", "inv": "inventory"}


# IFRS fallbacks for these differ in scope (trade vs trade-and-other receivables, long-term vs all borrowings,
# owners' vs total profit, diluted vs basic shares): one concept per company, never a mix across years.
LOCKED = {"rec", "ltd", "ap", "ppe", "dep", "ebit", "ni", "shares"}
SOURCED = ("rev", "ni", "cfo", "ta")  # figures shown on the company page, each linked to the filing it came from


def _annual(facts, concept, kind, unit, accn=False):
    """end date -> value for one concept, from annual filings only, latest filing wins (picks up restatements).
    accn=True: end date -> accession number of that filing instead."""
    best = {}
    for f in facts.get(concept, {}).get("units", {}).get(unit, []):
        if "end" not in f or "filed" not in f or (not accn and "val" not in f):
            continue  # one malformed unit entry must not sink an otherwise readable company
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
            best[f["end"]] = (key, f.get("accn") if accn else f["val"])
    return {end: val for end, (_, val) in best.items()}


def _currency(facts, concepts):
    """The reporting currency: the unit of the newest annual fact on core lines, the most-used unit on ties.
    A convenience translation (a USD column beside JPY in a Japanese 20-F) shares the newest date but has fewer
    facts, so it loses; a company that changed its reporting currency gets the new one."""
    seen = {}  # unit -> (newest end, count)
    for c in concepts:
        for unit, fs in facts.get(c, {}).get("units", {}).items():
            ends = [f["end"] for f in fs if "end" in f and f.get("form", "").startswith(ANNUAL_FORMS)]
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


def _zeros(x):
    """Trailing zeros of a whole figure: 5,991,300,000,000 has 8. Zero, fractions, NaN and infinity count as none."""
    s = str(abs(int(x))) if x and x % 1 == 0 else "1"
    return len(s) - len(s.rstrip("0"))


def _revenue(end, maps, excise, ties, sure=None, chain=(), assets=None):
    """-> (index of the concept that gives one year's revenue, the other total the filing tags or None,
    (the figure step 1 set aside, "totals", "years" or "both" for the test that set it aside) or None).
    Several listed concepts can report the same year, and they are not always the same figure. In order:
    1. Two that differ by exactly 1,000 or 1,000,000 times (within 0.5%) form a pair, and each pair is tested on its own:
       a. Totals: when exactly one of the two ties to the arithmetic of step 3, the other is set aside (Tigo Energy:
          the smaller figure ties to cost of revenue plus gross profit). When this test alone decides, it must not keep
          a figure under 0.001 of the year's total assets, or over 100 times them, beside one inside that range: a whole
          income statement tagged 1,000 times apart from the balance sheet ties to itself.
       b. Years: take the nearest other year, earlier or later (the earlier of two as near), where the two tags agree
          within 2%. When exactly one of them moved more than ten times against its own figure for that year, it is set
          aside (FinVolution: `Revenues` equals contract revenue in 2022 and reads 1,000 times smaller from 2023).
       Each pair needs exactly one figure set aside, by one test or by both. When neither test names one, when they
       name different ones, or when both figures of a pair are set aside by other pairs, the year has no revenue,
       index None. On SEC's file of 2026-12-09 this settles all 10 such company-years (4 companies): totals alone 5,
       years alone 3, both 2; the balance-sheet check changes none of them.
    2. A concept gross of excise taxes is dropped when the filing tags the excise and the concept less the excise equals
       another listed one (Philip Morris; Molson Coors, whose gross figure sits under the "excluding tax" tag).
    3. The one the filing's own arithmetic ties to is the total: revenue less a listed cost of revenue is the tagged
       gross profit, or revenue less the tagged total costs is the tagged operating income (JinkoSolar, NetApp, Hasbro,
       Williams, whose contract revenue runs a third above its total). Such a tie does not count when its cost and its
       profit are both rounded at least 100 times more coarsely than the year's level (sure): the middle of net income,
       pre-tax income and operating cash flow in trailing zeros, the coarser of two, figures of 0 left out. Mitsubishi
       UFJ tags a net revenue, costs and operating income rounded to 0.1 billion yen, beside a pre-tax income to the
       million that its operating income does not lead to. When no tie counts, the total is the one where revenue less
       the tagged total costs plus the tagged nonoperating income is the tagged pre-tax income (chain), within 0.05%
       (Ares Management tags no operating income). Step 1 reads only the ties, not these two changes. On SEC's file of
       2026-12-09 the rounding test sets a tie aside in 151 company-years (65 on the ticker list); most are the filer's
       own income statement and change nothing. It changes the figure in 13: Mitsubishi UFJ 12, and ONE 4 ART 2013 (no
       ticker), whose figure falls from 15,000 to 8,000. It misses Mitsubishi UFJ's year to March 2020, where pre-tax income
       and cash flow happen to end in 7 and 8 zeros. The chain changes the figure in 16 company-years on the ticker list
       (5 companies), 23 in the whole file.
    4. Failing that, a concept under half of the largest is a part, not the total (ADM's contract revenue is $25B of
       $80B). Where both figures could be tested against step 3, the largest was the total in 41 of 45 such years.
    5. Of the rest, the first in the listed order, total-revenue concepts before contract revenue. Taking the largest
       instead switches tags from year to year where contract revenue runs a little above or below the total
       (utilities, miners, energy), and it agreed with step 3 less often.
    When step 5 decides and another concept left after step 4 differs by more than 2%, that figure is returned too, so
    the page can say the filing tags two totals: between half and 98% of the largest, the tests against step 3 split.
    The figure step 1 set aside is returned too, so the page can name it and the test that set it aside."""
    got = {i: m[end] for i, m in enumerate(maps) if end in m}
    tie = lambda v: any(abs(v - less - left) <= .005 * abs(v) for less, left in ties)
    # Revenue under 0.001 of total assets or over 100 times them is on another scale than the balance sheet.
    off = lambda v: bool(assets) and not .001 <= v / assets <= 100
    drop, why, pairs = set(), set(), [(i, j) for i, v in got.items() for j, w in got.items()
                          if w and any(abs(v / w / k - 1) < .005 for k in (1e3, 1e6))]
    for i, j in pairs:
        tied = {x for x, y in ((i, j), (j, i)) if tie(got[y])}  # the side that does not tie is set aside
        agree = [e for e in maps[i] if e in maps[j] and maps[i][e] and abs(maps[j][e] / maps[i][e] - 1) <= SAME]
        moved = []
        if agree:
            a = min(agree, key=lambda e: (abs((date.fromisoformat(e) - date.fromisoformat(end)).days), e))
            moved = [x for x in (i, j) if not 0.1 <= maps[x][end] / maps[x][a] <= 10]
        moved = moved if len(moved) == 1 else []
        says = tied | set(moved)
        if len(says) != 1:
            return None, None, None
        (x,) = says
        # The tie alone cannot keep a figure out of scale with total assets beside one in scale: when a whole income
        # statement is tagged 1,000 times apart from the balance sheet, its cost and profit tie to that figure.
        if not moved and off(got[i + j - x]) and not off(got[x]):
            return None, None, None
        drop.add(x)
        why.update(w for w, hit in (("totals", tied), ("years", moved)) if hit)
    if any(i in drop and j in drop for i, j in pairs):
        return None, None, None
    # shortcut: names the first figure when a year sets more than one aside; list them all if a filing ever does.
    aside = (got[min(drop)], "both" if len(why) == 2 else min(why)) if drop else None
    got = {i: v for i, v in got.items() if i not in drop}
    # Only an excise above 2% of the net figure counts: under that the two are the same figure, and a small tagged
    # excise beside two equal concepts would drop both (Casey's 2017, Helmerich & Payne 2023). The smallest figure
    # is never dropped, so one always remains.
    tax = excise.get(end) or 0
    got = {g: v for g, v in got.items()
           if not any(tax > SAME * abs(w) and abs(v - tax - w) <= .01 * abs(w) for i, w in got.items() if i != g)}
    near = lambda v, ts, tol=.005: any(abs(v - less - left) <= tol * abs(v) for less, left in ts)
    # The chain adds four figures. On SEC's file of 2026-12-09, of 2,452 totals a tie confirms, 72 close the chain
    # between 0.005% and 0.5%; the nearest wrong figure is 0.1012% off, so 0.05% lets no wrong figure through.
    fits = ([i for i, v in got.items() if near(v, ties if sure is None else sure)]
            or [i for i, v in got.items() if near(v, chain, .0005)])
    if fits:
        return min(fits), None, aside
    top = max(got.values())
    if top > 0:
        got = {i: v for i, v in got.items() if v >= PART * top}
    i = min(got)
    other = max(got.values(), key=lambda v: abs(v - got[i]))
    return i, None if abs(other - got[i]) <= SAME * abs(got[i]) else other, aside


def _agree(ms, i, j, a, b):
    """Year a, read from concept i, and year b, read from concept j, may be compared when one concept gives both figures:
    it is the same concept, or one of the two also reports the other year within 2% of the figure used there. Anything
    looser compares two definitions: 25% let AMTD Digital's two revenue tags, 2.7 times apart in the newer year, pass."""
    return i == j or any(e in ms[t] and used and abs(ms[t][e] / used - 1) <= SAME
                         for t, e, used in ((i, b, ms[j][b]), (j, a, ms[i][a])))


def _form(facts, concepts):
    """The annual form of the newest figures (10-K, 20-F or 40-F), for wording and filing links."""
    newest = max(((f["end"], f["filed"], f["form"][:4]) for c in concepts for fs in facts.get(c, {}).get("units", {}).values()
                  for f in fs if "end" in f and "filed" in f and f.get("form", "").startswith(ANNUAL_FORMS)), default=None)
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
    # pick[k][end] is the concept a year came from, so two years from disagreeing concepts are never compared.
    series, pick = {}, {}
    for k, ms in maps.items():
        if tax == "ifrs-full" and k in LOCKED:
            series[k] = _one(ms, keep)
            pick[k] = dict.fromkeys(series[k], next((i for i, m in enumerate(ms) if m is series[k]), -1))  # one concept
            continue
        if k == "rev":
            excise, gross, opinc, nonop = (maps[x][0] if maps[x] else {} for x in ("excise", "gp", "ebit", "nonop"))
            pretax = next((m for c, m in zip(names["ebit"], maps["ebit"]) if c in (
                "IncomeLossFromContinuingOperationsBeforeIncomeTaxesExtraordinaryItemsNoncontrollingInterest", "ProfitLossBeforeTax")), {})
            # (what comes off revenue, what is left) for each identity the filing tags that year
            ties = lambda e: ([(m[e], gross[e]) for m in maps["cogs"] if e in m and e in gross]
                              + [(m[e], opinc[e]) for m in maps["costs"] if e in m and e in opinc])
            # Revenue less total costs plus nonoperating income is the tagged pre-tax income (Ares Management).
            chain = lambda e: [(m[e], pretax[e] - nonop[e]) for m in maps["costs"] if e in m and e in pretax and e in nonop]
            # The year's rounding in trailing zeros: the middle of net income, pre-tax income and operating cash flow, so
            # one figure with a chance zero or from another filing does not set it (the coarser of two, the one of one).
            # A figure of exactly 0 says nothing about rounding and is left out.
            fine = lambda e: (lambda z: z[len(z) // 2] if z else None)(
                sorted(_zeros(m[e]) for m in (maps["ni"][0], pretax, maps["cfo"][0]) if m.get(e)))
            # A cost and profit both rounded 100 times more coarsely do not count (Mitsubishi UFJ: to 0.1 billion yen).
            sure = lambda e: [t for t in ties(e) if fine(e) is None or min(map(_zeros, t)) < fine(e) + 2]
            assets = maps["ta"][0] if maps["ta"] else {}
            found = {e: _revenue(e, ms, excise, ties(e), sure(e), chain(e), assets.get(e)) for e in set().union(*ms)}
            slips = {e for e, (i, _, _) in found.items() if i is None}
            other = {e: v for e, (_, v, _) in found.items()}
            aside = {e: s for e, (_, _, s) in found.items()}
            pick[k] = {e: i for e, (i, _, _) in found.items() if i is not None}
        else:
            pick[k] = {e: i for i in reversed(range(len(ms))) for e in ms[i]}
        series[k] = {e: ms[i][e] for e, i in pick[k].items()}
    # SG&A from selling plus G&A when only those are tagged: a concept of its own for the comparison rule.
    parts = {e: v + series["g_a"][e] for e, v in series["s_m"].items() if e in series["g_a"]}
    maps["sga"] = maps["sga"] + [parts]
    for e, v in parts.items():
        if e not in series["sga"]:
            series["sga"][e], pick["sga"][e] = v, len(maps["sga"]) - 1
    accns = {k: [_annual(facts[tax], c, ITEMS[k][0], cur, accn=True) for c in names[k]] for k in SOURCED}
    rows = []
    for e in keep:
        r = {"end": e, **{k: s.get(e) for k, s in series.items()}, "mixed": [], "slip": e in slips, "rev_other": other.get(e),
             "rev_aside": aside.get(e)}
        r["src"] = {k: accns[k][pick[k][e]].get(e) for k in SOURCED if pick[k].get(e, -1) >= 0 and accns[k][pick[k][e]].get(e)}
        if r["tl"] is None and r["eq_all"] is not None and (r["le"] is not None or r["ta"] is not None):
            r["tl"] = (r["le"] if r["le"] is not None else r["ta"]) - r["eq_all"]  # liabilities = assets - equity
        if rows:
            a = rows[-1]["end"]
            r["mixed"] = [k for k in PLAIN if a in pick[k] and e in pick[k] and not _agree(maps[k], pick[k][a], pick[k][e], a, e)]
        rows.append(r)
    return rows, meta


def div(a, b):
    return None if a is None or b is None or b == 0 else a / b


def sub(a, b):
    return None if a is None or b is None else a - b


def beneish(c, p, mixed=()):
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
    across = [k for k in raw if set(NEEDS[k]) & set(mixed)]  # the two years' tags disagree: no comparison
    raw.update(dict.fromkeys(across))
    imputed = [k for k, v in raw.items() if v is None]
    if raw["SGI"] is None or raw["TATA"] is None or len(imputed) > 2:
        return None  # too little data for the model to mean anything
    idx = {k: (v if v is not None else 1.0) for k, v in raw.items()}  # standard practice: missing index = neutral 1
    outside = [(k, v) for k, v in raw.items() if v is not None
               and not (TATA_RANGE if k == "TATA" else INDEX_RANGE)[0] <= v <= (TATA_RANGE if k == "TATA" else INDEX_RANGE)[1]]
    m = None if outside else -4.84 + sum(BENEISH[k][0] * v for k, v in idx.items())
    return {"m": m, "idx": idx, "imputed": imputed, "mixed": across, "outside": outside}


def altman(c):
    """Altman Z'' (non-manufacturer, book-equity form): needs no share price."""
    x = [div(sub(c["ca"], c["cl"]), c["ta"]), div(c["re"], c["ta"]), div(c["ebit"], c["ta"]), div(c["eq_all"], c["tl"])]
    if None in x:
        return None
    return 6.56 * x[0] + 3.26 * x[1] + 6.72 * x[2] + 1.05 * x[3]


def piotroski(c, p, mixed=()):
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
    across = {n for n, _ in checks if set(NEEDS.get(n, ())) & set(mixed)}
    checks = [(n, None if n in across else ok) for n, ok in checks]
    scored = [ok for _, ok in checks if ok is not None]
    return {"f": sum(scored), "of": len(scored),
            "checks": [{"name": n, "ok": ok, **({"mixed": True} if n in across else {})} for n, ok in checks]}


def series_break(c, p, mixed=()):
    """Why two adjacent years' revenue can't be compared, or None. A year with no revenue under the tags read is not a
    break: the checks that need no revenue still stand (Novartis and Sanofi report it under a tag outside the list)."""
    if c.get("slip") or p.get("slip"):
        return ("two revenue tags for this year or the one before differ by exactly 1,000 or 1,000,000 times and the "
                "filing's own data does not settle which to use, so revenue is not known")
    cr, pr = c["rev"], p["rev"]
    if cr is None or pr is None:
        return None  # only the checks built on revenue lack data, and metrics() says why there is no M-score
    if cr <= 0 or pr <= 0:
        return "revenue is zero or negative in this year or the one before"
    if not 0.1 <= cr / pr <= 10:
        return ("revenue changed more than ten times from the year before, which usually means a first year of sales, "
                "a merger, or a change in how the figures are tagged")
    if "rev" in mixed:
        return ("revenue in the two years comes from different XBRL tags, and neither tag gives the other year's "
                "figure within 2%")
    return None


def _no_margin(r):
    """Gross margin outside -100% to 100%: cost of revenue negative or over twice revenue, so it is not a real margin
    and nothing built on cost of revenue (days inventory, days payables, the margin comparisons) means anything."""
    gm = div(sub(r["rev"], r["cogs"]), r["rev"])
    return gm is not None and not -1 <= gm <= 1


def _listing(names):
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]


def metrics(rows, financial=False):
    rows = [dict(r, cogs=None, nm=True) if _no_margin(r) else r for r in rows]
    out = []
    for i, c in enumerate(rows):
        p = rows[i - 1] if i else None
        y = {"end": c["end"]}
        y["rev"], y["ni"], y["cfo"], y["ta"] = c["rev"], c["ni"], c["cfo"], c["ta"]
        y["src"] = c.get("src", {})
        if c.get("rev_other") is not None:
            y["rev_other"] = c["rev_other"]  # the filing tags a second revenue total, and nothing in it says which is which
        if c.get("rev_aside") is not None:
            y["rev_aside"] = c["rev_aside"]  # (figure set aside, which test set it aside)
        y["gm"] = div(sub(c["rev"], c["cogs"]), c["rev"])
        if c.get("nm"):
            y["nm"] = ["gm", "dio", "dpo"]  # shown as n/m, not as a number or a blank
        cc = div(c["cfo"], c["ni"]) if (c["ni"] or 0) > 0 else None
        y["cash_conv"] = cc if cc is not None and cc <= 10 else None  # net income near zero: the ratio explodes (BP: 445x)
        y["dso"] = None if div(c["rec"], c["rev"]) is None else 365 * c["rec"] / c["rev"]
        y["dio"] = None if div(c["inv"], c["cogs"]) is None else 365 * c["inv"] / c["cogs"]
        y["dpo"] = None if div(c["ap"], c["cogs"]) is None else 365 * c["ap"] / c["cogs"]
        y["z"] = None if financial else altman(c)
        if p:
            mixed = [k for k in c.get("mixed", ()) if k in PLAIN]
            days = (date.fromisoformat(c["end"]) - date.fromisoformat(p["end"])).days
            gap = not 350 <= days <= 380
            why = (f"the previous fiscal year in the data ends {days} days earlier, not about a year earlier" if gap
                   else None if financial else series_break(c, p, mixed))
            y["growth"] = None if why or "rev" in mixed or div(c["rev"], p["rev"]) is None else c["rev"] / p["rev"] - 1
            avg_ta = None if gap or "ta" in mixed or None in (c["ta"], p["ta"]) else (c["ta"] + p["ta"]) / 2
            y["accruals"] = div(sub(c["ni"], c["cfo"]), avg_ta)
            y["beneish"], y["m"], y["piotroski"], y["f"] = None, None, None, None
            if why:
                y["break"] = f"Not scored for the year ended {c['end']}: {why}. The models that compare two years do not apply."
                if not gap:
                    y.update(gm=None, dso=None)  # this year's revenue is in doubt: no ratio built on it
                    y.pop("nm", None)
            elif not financial:
                b = beneish(c, p, mixed)
                if b and b["outside"]:
                    said = _listing([f"{k} is {v:,.2f}" for k, v in b["outside"]])
                    y["m_why"] = (f"Not scored for the year ended {c['end']}: {said}, outside the range this site accepts "
                                  "for the model's inputs (0.1 to 10, and -1 to 1 for TATA). A value that far out usually "
                                  "comes from a figure near zero in one of the two years.")
                elif b:
                    y["beneish"], y["m"] = b, b["m"]
                elif c["rev"] is None or p["rev"] is None:
                    y["m_why"] = (f"Not scored for the year ended {c['end']}: no full-year revenue under the XBRL tags this "
                                  "site reads, in this year or the one before, and the M-score needs both. The filing may "
                                  "report revenue under another tag, or with a period other than a year.")
                elif mixed:
                    y["m_why"] = (f"Not scored for the year ended {c['end']}: too many of the model's inputs come from tags "
                                  "that differ between the two years.")
                y["piotroski"] = pio = piotroski(c, p, mixed)
                # Scale to the usual 0-9 range when a check had no data, so thresholds mean the same thing.
                y["f"] = round(9 * pio["f"] / pio["of"]) if pio["of"] >= 7 else None
                if mixed:
                    y["mixed"] = mixed
                    y["pair_note"] = (f"This year's {_listing([PLAIN[k] for k in mixed])} come{'s' if len(mixed) == 1 else ''} "
                                      "from a different XBRL tag than last year's, and neither tag gives the other year's "
                                      "figure within 2%, so no year-over-year ratio is built on "
                                      f"{'it' if len(mixed) == 1 else 'them'}.")
        out.append(y)
    return out


def flags(years, financial):
    """Plain-English findings for the latest year. level: red | amber | green."""
    if financial:
        return [("amber", "No current assets or cost of revenue reported: most screens don't apply",
                 "Beneish, Altman and Piotroski were built on industrial companies and need current assets and cost of "
                 "revenue, so they are not computed here. Banks, insurers and some holding companies report this way.")]
    if len(years) < 2:
        return []
    c, p = years[-1], years[-2]
    out = []
    b = c.get("beneish")
    if c.get("m") is not None:
        if c["m"] > M_THRESHOLD:
            top = sorted(((BENEISH[k][0] * (v - (0 if k == "TATA" else 1)), k) for k, v in b["idx"].items()), reverse=True)[0][1]
            out.append(("red", f"Beneish M-score {c['m']:.2f} is above the study's {M_THRESHOLD} cut-off",
                        f"The model screens high on this year's figures. The largest contribution comes from {top}: "
                        f"{BENEISH[top][3].lower()}. Read the notes behind that line in the annual report."
                        + (" Sales growth alone often lifts the score, so compare the other indices." if top == "SGI" else "")))
        elif c["m"] < -2.22:
            out.append(("green", f"Beneish M-score {c['m']:.2f} is below -2.22",
                        "Below -2.22 the model rarely screens a company high."))
    if b and b["idx"]["DSRI"] > 1.3 and "DSRI" not in b["imputed"] and None not in (c.get("dso"), p.get("dso")):
        out.append(("red" if b["idx"]["DSRI"] > 1.465 else "amber", "Receivables grew faster than sales",
                    f"Days sales outstanding went from {p['dso']:.0f} to {c['dso']:.0f} in one year. "
                    "Read the receivables note and the revenue-recognition policy in the annual report."))
    cc = [y["cash_conv"] for y in years[-3:] if y.get("cash_conv") is not None]
    if c.get("cash_conv") is not None and c["cash_conv"] < 0.8:
        weak = sum(v < 0.8 for v in cc)
        said = ("Operating cash flow was negative while net income was positive this year" if c["cash_conv"] < 0
                else f"Operating cash flow was {c['cash_conv']:.0%} of net income this year")
        out.append(("red" if weak >= 2 or c["cash_conv"] < 0 else "amber", "Cash conversion below 0.8", said
                    + (f", and under 80% in {weak} of the last {len(cc)} years." if weak >= 2 else ".")
                    + " Read the cash flow statement and the working-capital notes."))
    elif c.get("cash_conv") is not None and c["cash_conv"] > 1.1:
        out.append(("green", "Operating cash flow above net income", f"Operating cash flow was {c['cash_conv']:.1f}x net income."))
    if c.get("accruals") is not None and c["accruals"] > 0.1:
        out.append(("amber", "Accruals above 10% of assets", f"Net income exceeded operating cash flow by {c['accruals']:.0%} "
                    "of average assets (Sloan's 1996 accruals measure). Read the reconciliation from net income to "
                    "operating cash flow in the cash flow statement."))
    # Adjacent years only: a break covers a gap in the years, and the inventory and cost lines must share a tag.
    if (not c.get("break") and not {"inv", "cogs"} & set(c.get("mixed", ())) and c.get("dio") and p.get("dio")
            and c["dio"] > 1.2 * p["dio"] and c["dio"] - p["dio"] >= 10 and (c.get("growth") or 0) < c["dio"] / p["dio"] - 1):
        out.append(("amber", "Inventory days rose faster than sales", f"Days inventory went from {p['dio']:.0f} to "
                    f"{c['dio']:.0f} in one year, while revenue grew {c.get('growth') or 0:.0%}. Read the inventory note "
                    "in the annual report."))
    if c.get("z") is not None:
        z = "below -100" if c["z"] < -100 else f"of {c['z']:.2f}"  # total assets near zero: the figure itself means nothing
        if c["z"] < 1.1:
            out.append(("red", f"Altman Z'' {z} is in the model's distress zone", "Below 1.1 is the model's distress zone. "
                        "Read the liquidity and debt notes in the annual report."
                        + (" A figure this far below zero usually means total assets are close to zero." if c["z"] < -100 else "")))
        elif c["z"] < 2.6:
            out.append(("amber", f"Altman Z'' {z} is in the model's grey zone", "Between 1.1 and 2.6 the model is inconclusive."))
        else:
            out.append(("green", f"Altman Z'' {z} is in the model's safe zone", "Above 2.6 is the model's safe zone."))
    if c.get("f") is not None:
        pio = c["piotroski"]
        scaled = "" if pio["of"] == 9 else f" Scaled from {pio['f']} of {pio['of']} checks with data."
        if c["f"] <= 3:
            out.append(("red", f"Piotroski F-score {c['f']} of 9", "Most of the nine checks failed." + scaled))
        elif c["f"] >= 7:
            out.append(("green", f"Piotroski F-score {c['f']} of 9", "Most of the nine checks passed." + scaled))
    order = {"red": 0, "amber": 1, "green": 2}
    return sorted(out, key=lambda f: order[f[0]])


def analyze(ticker, cik, name, companyfacts, today=None):
    """today: build date (ISO). With it, a company whose latest year ends more than STALE_DAYS earlier gets no flags."""
    rows, meta = extract(companyfacts)
    if len(rows) < 2:
        raise ValueError(f"{ticker}: fewer than two annual-report years in SEC XBRL data")
    financial = rows[-1]["ca"] is None and rows[-1]["cogs"] is None
    years = metrics(rows, financial)
    stale = bool(today) and (date.fromisoformat(today) - date.fromisoformat(years[-1]["end"])).days > STALE_DAYS
    return {
        "ticker": ticker.upper(), "cik": cik, "name": str(companyfacts.get("entityName") or name),
        "financial": financial, "years": years, **meta, "stale": stale,
        "flags": [] if stale else [{"level": l, "title": t, "detail": d} for l, t, d in flags(years, financial)],
        "source": f"https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&CIK={cik:010d}&type={meta['form']}",
    }
