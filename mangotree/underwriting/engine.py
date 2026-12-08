"""The three tests, the kind of deal and the verdict. Arithmetic only.

The rules, as decided on 2026-11-20:

* **The 65% rule** (as corrected on 2026-11-20: "instead of note amount in the 65%
  calculation we need the 90% of builder cost + 2 + 14 + rkb gave to roi at closing").
  Every mortgage that stays on the house, plus RKB's own money in the deal, may not
  pass 65% of the after-repair value. RKB's money is: 90% of the builder's cost (what
  RKB funds), 2 points on that, 14% interest on that for six months, and what RKB
  pays ROI Blocks at closing. Those four parts and nothing else. The NOTE is not used
  here. The same 65% applies in first and in second position.
* **The foreclosure test.** If the house never sells: the value marked down 15%,
  less 8% selling cost, less the mortgage ahead of RKB and what it grows by while
  the foreclosure runs, less that state's foreclosure cost and holding cost, must
  still cover RKB's money in the deal (the same figure as in the 65% rule). It is
  asked once, at the after-repair value. The case before any work is done is left
  out: RKB has funded almost nothing then.
* **The note** is the homeowner's number. It is what the documents and the file
  carry, and nothing else. The builder's cost is between RKB and ROI Blocks only.
* **ROI Blocks' commission.** (the note, less the builder's cost, less RKB's 2 points
  and six months' interest on 90% of the builder's cost) divided by four is paid to
  ROI Blocks at closing, and the same amount again when the house sells. It is
  worked out here, never typed in.
* **The budget test.** The builder's cost per square foot against the usual range
  for that scope in that state, and a contingency of at least 10% on its own line.
  A budget outside the range is not refused; one person looks and says yes or no.
* **No second mortgage.** RKB may stand behind one mortgage, never behind two.

A deal is one of four kinds, decided by who owns the house, whether anyone lives
in it, and the mortgage on it. A person living in the house they own stops the
deal: our terms cannot be used on someone's own home.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from mangotree.arv.rehab import SCOPE_TIERS, STATE_COST_INDEX

from . import states as S

LIMIT = 0.65                 # of ARV
MARKDOWN = 0.15              # value lost in a forced sale
SELLING_COST = 0.08          # commission, transfer tax, settlement
FUNDED_SHARE = 0.90          # of each draw; the rest is held to the sale
#: RKB's own charge on what it funds (90% of the builder's cost): 2 points and 14% a year
#: for the first six months. Fixed between RKB and ROI Blocks; not the note's rate.
COST_POINTS = 2.0
COST_RATE = 14.0
COST_MONTHS = 6
MORTGAGE_MONEY_RATE = 18.0   # a year, on money RKB pays for a mortgage at closing; the owner repays it at the sale
ROI_SHARE = 0.25             # of the margin at closing, and the same again at the sale
MIN_CONTINGENCY = 0.10       # of the builder's cost of work
SENIOR_RATE_GUESS = 0.07     # a year, when the senior lender's payment is not known
REVIEW_CHANGE = 0.07         # a verified figure this far from the one the check ran on re-opens the check

#: No second mortgage (2026-11-20, "the property should not have the second mortgage if it has
#: then automatically reject the deal"). RKB may sit behind ONE mortgage, never behind two.
#: A house that would still carry two mortgages ahead of RKB is rejected, with no exception
#: route. When the second one is paid off and released at closing, RKB is behind one mortgage
#: only and the deal goes on (Rakesh Sir on Michele Dr, 19 Nov 2026: "Aqua must be paid off and
#: released at closing; I won't close behind it"). Set this to False to reject every house that
#: has a second mortgage today, paid off or not.
SECOND_MORTGAGE_OK_IF_PAID_OFF = True

DEFAULT_RATE = 18.0
#: Points charged to the OWNER on top of the note. None, unless a person enters them: RKB's own 2 points
#: are inside the note and come out of ROI Blocks' margin (COST_POINTS above). On 21st St the papers first
#: charged the owner 2 points as well, and they had to be taken out of five documents (24 Nov 2026).
DEFAULT_POINTS = 0.0
DEFAULT_TERM = 12

#: How interest is charged to the owner. It is chosen on every file, never assumed: on 21st St "interest
#: from day one" was carried in from a letter when the signed loans before it (Marmon, Lodestone) were six
#: months interest-free, and every paper had to be redone. key -> (interest-free months, what the screen says)
INTEREST_PLANS = {"free_6": (6, "Interest-free for 6 months, then interest (the usual terms)"),
                  "free_3": (3, "Interest-free for 3 months, then interest"),
                  "free_12": (12, "Interest-free for 12 months"),
                  "day_one": (0, "Interest from day one")}


#: What kind of deal the file is, chosen on page one (asked for on 4 Dec 2026):
#: "renovation" = the house stays the owner's, RKB funds the renovation and is repaid when it is sold (every deal until now);
#: "purchase"   = a fix and flip: the house is bought first, then renovated and sold.
#: Rakesh Sir's rule for a purchase (to Wes, 1 Dec 2026): "Purchase price plus renovation must stay within 65% of ARV."
#: What RKB funds on a purchase, the rate, the points and ROI Blocks' share were NOT set when this was written
#: (his email of 2 Dec 2026), so nothing here assumes them: ROI Blocks' share is not worked out for a purchase,
#: and the loan papers are not written for one.
RENOVATION, PURCHASE = "renovation", "purchase"
DEALS = {RENOVATION: "Fund the renovation only: the owner keeps the house until it is sold",
         PURCHASE: "Purchase the house, then renovate and sell it (fix and flip)"}


def is_purchase(facts: Dict[str, Any]) -> bool:
    return (facts or {}).get("deal") == PURCHASE


def interest_plan(facts: Dict[str, Any]) -> Optional[str]:
    """The plan chosen on the file. A file from before the choice existed says it by its number of
    interest-free months, when that was entered."""
    if facts.get("interest") in INTEREST_PLANS:
        return facts["interest"]
    if facts.get("interest_free_months") not in (None, ""):
        return next((k for k, (months, _) in INTEREST_PLANS.items() if months == int(_n(facts["interest_free_months"]))), None)
    return None

LIEN_CURRENT, LIEN_LATE_30, LIEN_LATE_MORE, LIEN_FORECLOSURE = "current", "late_30", "late_more", "foreclosure"
LIEN_STATUS_LABEL = {LIEN_CURRENT: "Paid up to date", LIEN_LATE_30: "Up to 30 days late", LIEN_LATE_MORE: "More than 30 days late", LIEN_FORECLOSURE: "In foreclosure"}

KIND_A, KIND_B, KIND_C, KIND_D = "A", "B", "C", "D"
KIND_LABEL = {KIND_A: "First lien", KIND_B: "Second lien", KIND_C: "Pay off the first", KIND_D: "Guaranteed price or cash to the owner"}

FITS, EXCEPTION, DOES_NOT_FIT, INCOMPLETE = "fits", "exception", "does_not_fit", "incomplete"

#: What the quick check cannot run without. Who owns the house is asked after the quick check
#: (2026-11-21: "the user should only add the builder cost and if any mortgages ... then can do a
#: quick check"), so it is not here; the check is run again when it comes in.
ESSENTIAL = (("state", "the state"), ("arv", "the after-repair value"), ("builder_cost", "the builder's cost"))


def _n(v: Any) -> float:
    try:
        return float(v) if v not in (None, "") else 0.0
    except (TypeError, ValueError):
        return 0.0


def _money(v: float) -> str:
    return "${:,.0f}".format(round(v))


def _liens(facts: Dict[str, Any]) -> List[Dict[str, Any]]:
    out = []
    for l in facts.get("liens") or []:
        bal = _n(l.get("balance"))
        if bal <= 0 and not (l.get("holder") or "").strip():
            continue
        status = l.get("status") if l.get("status") in LIEN_STATUS_LABEL else LIEN_CURRENT
        out.append({"holder": (l.get("holder") or "").strip() or "Lender not named", "balance": bal, "status": status,
                    "payoff_at_closing": bool(l.get("payoff_at_closing")), "monthly_payment": _n(l.get("monthly_payment")), "arrears": _n(l.get("arrears"))})
    return out


def kind_of(facts: Dict[str, Any]) -> str:
    liens = _liens(facts)
    if _n(facts.get("cash_to_owner")) > 0 or facts.get("guaranteed_price"):
        return KIND_D
    if any(l["status"] in (LIEN_LATE_MORE, LIEN_FORECLOSURE) for l in liens):
        return KIND_C
    if any(not l["payoff_at_closing"] for l in liens):
        return KIND_B
    return KIND_A


def lien_position(facts: Dict[str, Any]) -> str:
    return S.SECOND if any(not l["payoff_at_closing"] for l in _liens(facts)) else S.FIRST


def money(facts: Dict[str, Any]) -> Dict[str, Any]:
    """Sources and uses: what RKB pays out, what the note is for, what sits ahead."""
    liens = _liens(facts)
    work = _n(facts.get("builder_cost"))
    contingency = _n(facts.get("contingency"))
    closing = _n(facts.get("closing_costs"))
    cash_owner = _n(facts.get("cash_to_owner"))
    payoffs = sum(l["balance"] for l in liens if l["payoff_at_closing"])
    arrears = sum(l["arrears"] for l in liens if not l["payoff_at_closing"])
    # An insurance premium RKB pays at closing for the owner (Michele Dr: "They would like to have RKB pay for the insurance and
    # past due mortgage at the signing", Wes, 2 Dec 2026). It is the owner's cost, not the renovation's: it is treated like the
    # missed mortgage payments RKB pays, repaid by the owner at the sale with 18% interest, and counted with RKB's money.
    premium = _n(facts.get("premium_at_closing"))
    staying = sum(l["balance"] for l in liens if not l["payoff_at_closing"])
    contract = _n(facts.get("contract_price"))
    # What RKB funds, and RKB's own charge on it.
    funded = work * FUNDED_SHARE
    # RKB's 2 points and its 14% for six months are on 90% of the builder's cost, and come out of ROI Blocks' margin.
    rkb_points = funded * COST_POINTS / 100.0
    rkb_interest = funded * COST_RATE / 100.0 * COST_MONTHS / 12.0
    # The money RKB pays for a mortgage at closing is different (his final word of 4 Dec 2026, on Michele Dr): "it
    # will not be cut from the roi blocks comission it will be get from the homeowner at the time of selling of the
    # property with 18% interest but this interest will also be included in waterfall for around 6 months". So it
    # carries no points and nothing from ROI's margin; the owner repays it at the sale with interest, and six
    # months of that interest is counted with RKB's money in the 65% rule and the foreclosure test.
    mortgage_interest = (payoffs + arrears + premium) * MORTGAGE_MONEY_RATE / 100.0 * COST_MONTHS / 12.0
    # ROI Blocks' commission: a quarter of the margin at closing, a quarter at the sale.
    # Money in the note that is not the renovation (a mortgage paid off, missed payments,
    # cash to the owner) is not margin, so it is taken out of the note first.
    beside = payoffs + arrears + premium + cash_owner
    retail = (contract - beside) if contract > 0 else 0.0
    margin = (retail - work - rkb_points - rkb_interest) if contract > 0 else 0.0
    roi = round(max(0.0, margin) * ROI_SHARE, 2)
    buying = is_purchase(facts)
    purchase = _n(facts.get("purchase_price")) if buying else 0.0
    if buying:
        roi = 0.0           # ROI Blocks' share on a purchase has not been set: nothing is assumed
    before_tax = purchase + work + contingency + roi + closing + payoffs + arrears + premium + cash_owner
    principal = contract if contract > 0 else before_tax
    tax = S.recording_tax(facts.get("state") or "", facts.get("county"), principal)
    if contract <= 0:
        principal += tax["amount"]      # with no contract price entered, the note is every dollar RKB pays, the recording tax included
    lines = [
        {"key": "purchase", "label": "Purchase price of the house", "amount": purchase},
        {"key": "draws", "label": "Work, paid in draws at 90%", "amount": round(work * FUNDED_SHARE, 2)},
        {"key": "holdback", "label": "Held back 10%, paid to the contractor at the sale", "amount": round(work * (1 - FUNDED_SHARE), 2)},
        {"key": "contingency", "label": "Contingency, released only on approved change orders", "amount": contingency},
        {"key": "roi", "label": "Paid to ROI Blocks at closing", "amount": roi},
        {"key": "closing", "label": "Closing costs (title, settlement, recording)", "amount": closing},
        {"key": "tax", "label": "Recording tax: " + tax["basis"], "amount": tax["amount"], "note": tax.get("note")},
        {"key": "payoff", "label": "Mortgage paid off at closing", "amount": payoffs},
        {"key": "arrears", "label": "Missed payments on the mortgage, brought up to date", "amount": arrears},
        {"key": "premium", "label": "Insurance premium paid at closing for the owner", "amount": premium},
        {"key": "owner", "label": "Cash to the owner", "amount": cash_owner},
    ]
    lines = [l for l in lines if l["amount"] > 0]
    cash_out = round(sum(l["amount"] for l in lines), 2)
    day_one = round(purchase + roi + closing + tax["amount"] + payoffs + arrears + premium + cash_owner, 2)
    # RKB's money in the deal: the figure the 65% rule and the foreclosure test use. Not the note.
    # Exactly four parts (2026-11-20, said three times): "90% of the builder's costs plus roi comission
    # plus 2% points plus 14% interest for 6 months". Money RKB may pay at closing for something else
    # (a mortgage paid off, missed payments, cash to the owner) is NOT in it: it is shown beside the
    # tests as a notice, for Rakesh Sir to see.
    at_risk = round(funded + rkb_points + rkb_interest + roi, 2)
    if buying:
        # A purchase is counted as Rakesh Sir wrote it: the purchase price plus the renovation, in full.
        at_risk = round(purchase + work, 2)
    # Money RKB pays for a mortgage at closing is RKB's money in the house too (4 Dec 2026, on Evesham:
    # "on foreclosure the first mortgage will be paid first ... mortgage will also be added right"). A
    # mortgage that stays is ahead of RKB and was always counted; one RKB pays off, and missed payments RKB
    # brings up to date, are now counted as well. This replaces the "four parts and nothing else" rule of
    # 20 Nov 2026 for a house with a mortgage. Cash to the owner is still only said in a notice.
    for_mortgage = round(payoffs + arrears + premium, 2)
    at_risk = round(at_risk + for_mortgage + mortgage_interest, 2)
    return {"lines": lines, "cash_out": cash_out, "day_one": day_one, "principal": round(principal, 2), "principal_is_contract": contract > 0,
            "staying": round(staying, 2), "liens": liens, "work": work, "contingency": contingency, "tax_sure": tax["sure"],
            "funded": round(funded, 2), "rkb_points": round(rkb_points, 2), "rkb_interest": round(rkb_interest, 2), "roi_at_closing": roi,
            "payoffs": round(payoffs, 2), "arrears": round(arrears, 2), "premium": round(premium, 2), "cash_owner": round(cash_owner, 2), "at_risk": at_risk,
            "purchase": round(purchase, 2), "buying": buying, "for_mortgage": for_mortgage, "mortgage_interest": round(mortgage_interest, 2),
            "commission": {"known": contract > 0 and not buying, "not_set": buying, "note": round(contract, 2), "beside": round(beside, 2), "retail": round(retail, 2), "builder_cost": round(work, 2),
                           "points": round(rkb_points, 2), "interest": round(rkb_interest, 2), "margin": round(margin, 2),
                           "at_closing": roi, "at_sale": roi, "to_roi": round(2 * roi, 2)}}


def rule_65(facts: Dict[str, Any], m: Dict[str, Any]) -> Dict[str, Any]:
    arv = _n(facts.get("arv"))
    rate = _n(facts.get("rate")) or DEFAULT_RATE
    points = _n(facts.get("points")) if facts.get("points") not in (None, "") else DEFAULT_POINTS
    term = int(_n(facts.get("term_months")) or DEFAULT_TERM)
    free = INTEREST_PLANS[facts["interest"]][0] if facts.get("interest") in INTEREST_PLANS else int(_n(facts.get("interest_free_months")))
    # The note and its rate are the homeowner's terms: shown, and checked against the state's
    # limits, but NOT what the 65% counts. The 65% counts the mortgage that stays and RKB's own money.
    exposure = m["staying"] + m["at_risk"]
    limit = arv * LIMIT
    ratio = exposure / arv if arv > 0 else None
    return {"passed": bool(arv > 0 and exposure <= limit + 0.005), "ratio": ratio, "limit": LIMIT, "exposure": round(exposure, 2), "limit_amount": round(limit, 2),
            "room": round(limit - exposure, 2), "rkb_money": m["at_risk"],
            # On a purchase: the most that can be paid for the house and still stay inside the limit.
            "max_purchase": round(max(0.0, limit - m["staying"] - m["for_mortgage"] - m["work"]), 2) if m.get("buying") else None,
            "parts": ([{"label": "Mortgage that stays ahead of RKB", "amount": m["staying"]},
                       {"label": "Purchase price of the house", "amount": m["purchase"]},
                       {"label": "Renovation: the builder's cost, in full", "amount": m["work"]}] if m.get("buying") else
                      [{"label": "Mortgage that stays ahead of RKB", "amount": m["staying"]},
                       {"label": "90% of the builder's cost, funded by RKB", "amount": m["funded"]},
                       {"label": "RKB's %.2g points on that" % COST_POINTS, "amount": m["rkb_points"]},
                       {"label": "Interest at %.4g%% for %d months on that" % (COST_RATE, COST_MONTHS), "amount": m["rkb_interest"]},
                       {"label": "Paid to ROI Blocks at closing", "amount": m["roi_at_closing"]}])
                     + [{"label": "Mortgage paid off at closing with RKB's money", "amount": m["payoffs"]},
                        {"label": "Missed mortgage payments brought up to date with RKB's money", "amount": m["arrears"]},
                        {"label": "Insurance premium paid at closing with RKB's money", "amount": m.get("premium", 0.0)},
                        {"label": "Interest at %.4g%% for %d months on that money, repaid by the owner at the sale" % (MORTGAGE_MONEY_RATE, COST_MONTHS), "amount": m["mortgage_interest"]}],
            "rate": rate, "points": points, "term_months": term, "interest_free_months": free}


#: The sale of a house RKB's deal bought (a fix and flip), asked for on 4 Dec 2026 on Walbrook: "the waterfall should
#: show all the fees with interest RKB will collect in 6 months at 18% then all the closing and selling fees, brokerage
#: plus taxes if any include everything". Rakesh Sir had not set the terms of a purchase (his email of 2 Dec 2026), so
#: what is not on the file is taken from RKB's own ARV sheet for a flip and marked as an estimate on the screen:
FLIP_MONTHS = 6                   # how long the money is out, as in every other rule here
FLIP_COMMISSION = 5.0             # % of the sale price to the agents; "sale_commission_pct" on the file replaces it
FLIP_SELLER_SETTLEMENT = 900.0    # the seller's side of the settlement: broker's flat fee 300, home warranty 450, title 150
FLIP_HOLDING_MONTHLY = 600.0      # insurance 300, utilities 250, upkeep 50; "monthly_holding" on the file replaces it and the tax below
FLIP_PROPERTY_TAX = 0.011         # of the value a year, when no tax bill is entered


def flip(facts: Dict[str, Any], m: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """A purchase from the sale down to what is left: the selling costs, the money that bought and renovated the
    house, what RKB collects on its money (the file's points, and the file's rate for six months), and the rest.
    It answers no rule: the 65% rule for a purchase stays as Rakesh Sir wrote it (purchase price plus renovation)."""
    if not m.get("buying"):
        return None
    arv, state, county = _n(facts.get("arv")), facts.get("state") or "", facts.get("county")
    rate = _n(facts.get("rate")) or DEFAULT_RATE
    points = _n(facts.get("points")) if facts.get("points") not in (None, "") else DEFAULT_POINTS
    entered = facts.get("sale_commission_pct") not in (None, "")
    commission = _n(facts.get("sale_commission_pct")) if entered else FLIP_COMMISSION
    loan = m["purchase"] + m["work"]                     # RKB's money: the same figure the 65% rule counts
    on_sale = S.transfer_taxes(state, county, arv)
    on_purchase = S.transfer_taxes(state, county, m["purchase"], recordation=False)
    closing = _n(facts.get("closing_costs"))
    recording = sum(l["amount"] for l in m["lines"] if l["key"] == "tax")
    held = facts.get("monthly_holding") not in (None, "")
    holding = (_n(facts.get("monthly_holding")) if held else FLIP_HOLDING_MONTHLY + arv * FLIP_PROPERTY_TAX / 12.0) * FLIP_MONTHS
    rkb_points, rkb_interest = loan * points / 100.0, loan * rate / 100.0 * FLIP_MONTHS / 12.0

    def row(label: str, amount: float, note: str = "", estimate: bool = False, more: Optional[str] = None) -> Dict[str, Any]:
        return {"label": label, "amount": round(amount, 2), "note": note, "estimate": estimate, "more": more}

    groups = [
        {"key": "sale", "title": "Selling", "rows": [
            row("Brokerage", arv * commission / 100.0, "%.4g%% of the sale price" % commission, not entered),
            row("Transfer and recordation tax", on_sale["amount"], "the seller's share of %s" % _money(on_sale["total"]), not on_sale["sure"], "%s. %s" % (on_sale["basis"], on_sale["note"])),
            row("Seller's settlement", FLIP_SELLER_SETTLEMENT, "broker's fee, home warranty, title", True)]},
        # short names: on the screen each line sits in a narrow column under its own step of the waterfall
        {"key": "buy", "title": "Buying", "rows": [
            row("Purchase price", m["purchase"]),
            row("Closing costs", closing, "title, settlement, recording"),
            row("Recording tax", recording, "on the deed of trust", not m["tax_sure"]),
            row("Transfer tax", on_purchase["amount"], "the buyer's share of %s" % _money(on_purchase["total"]), not on_purchase["sure"], "%s. %s" % (on_purchase["basis"], on_purchase["note"]))]},
        {"key": "work", "title": "Work and holding", "rows": [
            row("Renovation", m["work"], "the builder's cost"),
            row("Contingency", m["contingency"], "only if it is used"),
            row("Holding the house", holding, "%d months: %s" % (FLIP_MONTHS, "as entered" if held else "insurance, utilities, upkeep, property tax"), not held)]},
        {"key": "rkb", "title": "RKB collects", "rows": [
            row("Points", rkb_points, "%.4g points on %s" % (points, _money(loan))),
            row("Interest", rkb_interest, "%.4g%% a year for %d months on %s" % (rate, FLIP_MONTHS, _money(loan)))]},
    ]
    for g in groups:
        g["rows"] = [r for r in g["rows"] if r["amount"] > 0]
        g["total"] = round(sum(r["amount"] for r in g["rows"]), 2)
    total = {g["key"]: g["total"] for g in groups}
    return {"months": FLIP_MONTHS, "rate": rate, "points": points, "loan": round(loan, 2), "sale_price": round(arv, 2), "groups": [g for g in groups if g["rows"]],
            "net_sale": round(arv - total["sale"], 2), "rkb_collects": total["rkb"], "rkb_back": round(loan + total["rkb"], 2),
            "left": round(arv - sum(total.values()), 2)}


def _forced_sale(value: float, m: Dict[str, Any], st: Optional[Dict[str, Any]], facts: Dict[str, Any], *, occupied: bool) -> Dict[str, Any]:
    fc = (st or {}).get("foreclosure") or S.WORST_CASE
    months = int(fc.get("months_owner_occupied" if occupied else "months") or 0)
    marked = value * (1 - MARKDOWN)
    net = marked * (1 - SELLING_COST)
    carry = 0.0
    guessed = False
    for l in m["liens"]:
        if l["payoff_at_closing"]:
            continue
        if l["monthly_payment"] > 0:
            carry += l["monthly_payment"] * months
        else:
            carry += l["balance"] * SENIOR_RATE_GUESS / 12.0 * months
            guessed = True
    holding = _n(facts.get("monthly_holding")) * months
    cost = float(fc.get("cost") or 0)
    left = net - m["staying"] - carry - holding - cost
    return {"value": round(value, 2), "marked_down": round(marked, 2), "after_selling": round(net, 2), "mortgage_ahead": m["staying"], "mortgage_growth": round(carry, 2),
            "mortgage_growth_guessed": guessed, "holding": round(holding, 2), "foreclosure_cost": cost, "months": months, "left_for_rkb": round(left, 2)}


def foreclosure_test(facts: Dict[str, Any], m: Dict[str, Any]) -> Dict[str, Any]:
    """One case only, at the after-repair value (2026-11-20: "foreclosure test will be in two states,
    one without any work done, then the RKB funded is nearly zero so leave that case; take only the
    case when construction is complete or mid way, at ARV"). The value of the house as it stands
    today is not used."""
    st = S.state_of(facts.get("state"))
    arv = _n(facts.get("arv"))
    occupied = bool(facts.get("anyone_lives_there") or facts.get("owner_lives_there"))
    done = _forced_sale(arv, m, st, facts, occupied=occupied)
    done.update({"rkb_out": m["at_risk"], "passed": done["left_for_rkb"] >= m["at_risk"] - 0.005,
                 "cover": (done["left_for_rkb"] / m["at_risk"]) if m["at_risk"] > 0 else None})
    fc = (st or {}).get("foreclosure") or S.WORST_CASE
    return {"passed": bool(done["passed"]), "finished": done, "state_route": fc.get("route"), "estimate": bool(fc.get("estimate")),
            "worst_case": st is None}


def budget_test(facts: Dict[str, Any], m: Dict[str, Any]) -> Dict[str, Any]:
    above, below = _n(facts.get("sqft_above")), _n(facts.get("sqft_below"))
    area = above + below
    work = m["work"]
    looks: List[str] = []
    # Not answered yet (asked on the remaining-details page, after the quick check). Not a finding:
    # nobody is sent to look at a budget because a question has not been reached.
    pending: List[str] = []
    scope = facts.get("scope") if facts.get("scope") in SCOPE_TIERS else None
    psf = work / area if area > 0 and work > 0 else None
    low = high = None
    if facts.get("measured") in (None, ""):
        pending.append("whether the area has been measured")
    elif not facts.get("measured"):
        looks.append("The area has not been measured. A CubiCasa scan (or a sketch signed by whoever measured) is on Wes's list.")
    if psf is None:
        looks.append("Area or builder's cost is missing, so cost per square foot cannot be checked.")
    elif scope:
        idx = STATE_COST_INDEX.get((facts.get("state") or "").upper(), 1.0)
        tier = SCOPE_TIERS[scope]
        low, high = round(tier["low"] * idx), round(tier["high"] * idx)
        if psf < low:
            looks.append("$%.0f a square foot is under the usual $%d to $%d for a %s in this state. Can this budget finish the work?" % (psf, low, high, tier["label"].lower()))
        elif psf > high:
            looks.append("$%.0f a square foot is above the usual $%d to $%d for a %s in this state. Which lines carry the difference?" % (psf, low, high, tier["label"].lower()))
    else:
        pending.append("the scope of the work")
    need = work * MIN_CONTINGENCY
    if facts.get("contingency") in (None, ""):
        pending.append("the contingency")
    elif work > 0 and m["contingency"] + 0.005 < need:
        looks.append("Contingency is %s; at least 10%% of the work (%s) should sit on its own line." % (_money(m["contingency"]), _money(need)))
    return {"passed": not looks and not pending, "looks": looks, "pending": pending, "per_sqft": round(psf, 2) if psf is not None else None, "range": [low, high] if low else None,
            "area": area, "scope": scope, "contingency_share": (m["contingency"] / work) if work > 0 else None}


def assess(facts: Dict[str, Any]) -> Dict[str, Any]:
    """Everything the quick check shows: kind, the three tests, the verdict and why."""
    facts = facts or {}
    missing = [label for key, label in ESSENTIAL if not facts.get(key) or (key in ("arv", "builder_cost") and _n(facts.get(key)) <= 0)]
    if is_purchase(facts) and _n(facts.get("purchase_price")) <= 0:
        missing.append("the purchase price")
    st = S.state_of(facts.get("state"))
    new_state = bool((facts.get("state") or "").strip()) and not st
    kind = kind_of(facts)
    position = lien_position(facts)
    m = money(facts)
    r65 = rule_65(facts, m)
    fc = foreclosure_test(facts, m)
    bud = budget_test(facts, m)
    owner = facts.get("owner_kind")

    stops: List[str] = []
    if owner == S.INDIVIDUAL and facts.get("owner_lives_there"):
        stops.append("The owner is a person who still lives in the house. A loan at our rate with one payment at the end cannot be made on a person's own home. "
                     "The owner must have moved out, with proof, before this can go further.")
    staying_liens = [l for l in m["liens"] if not l["payoff_at_closing"]]
    rejected_second = len(staying_liens) >= 2 or (len(m["liens"]) >= 2 and not SECOND_MORTGAGE_OK_IF_PAID_OFF)
    if rejected_second:
        names = " and ".join(l["holder"] for l in (staying_liens if len(staying_liens) >= 2 else m["liens"])[:3])
        stops.append("The house has a second mortgage (%s). RKB does not lend behind a second mortgage: this deal is rejected." % names)
    cured: List[str] = []
    for l in m["liens"]:
        if l["payoff_at_closing"] or l["status"] not in (LIEN_LATE_MORE, LIEN_FORECLOSURE):
            continue
        if l["status"] == LIEN_LATE_MORE and l["arrears"] > 0:
            # Behind by more than 30 days, but every missed payment is paid at closing with RKB's money
            # (Michele Dr, 19 Nov 2026). The July guideline calls this ineligible, so it is never
            # automatic: it goes to Rakesh Sir as an exception.
            cured.append("%s is more than 30 days late. Its missed payments (%s) are brought up to date at closing with RKB's money and added to the loan." % (l["holder"], _money(l["arrears"])))
            continue
        stops.append("%s is %s. RKB does not sit behind a mortgage in default: it is paid off at closing%s or the deal does not go."
                     % (l["holder"], LIEN_STATUS_LABEL[l["status"]].lower(), ", or its missed payments are entered and brought up to date at closing," if l["status"] == LIEN_LATE_MORE else ""))
    if m["principal_is_contract"] and m["cash_out"] > m["principal"] + 0.005:
        stops.append("RKB would pay out %s but hold a note for only %s. The note must cover every dollar RKB pays." % (_money(m["cash_out"]), _money(m["principal"])))
    pricing = S.pricing_problems(state=facts.get("state") or "", lien=position, owner_kind=owner or "", rate=r65["rate"], points=r65["points"],
                                 term_months=r65["term_months"], interest_free_months=r65["interest_free_months"], principal=m["principal"]) if st else []

    reasons: List[str] = []
    if not missing:
        if not r65["passed"]:
            reasons.append("65%% rule: what stands against the house is %s, which is %.1f%% of the %s value. The limit is %s, so it is over by %s."
                           % (_money(r65["exposure"]), (r65["ratio"] or 0) * 100, _money(_n(facts.get("arv"))), _money(r65["limit_amount"]), _money(-r65["room"])))
        if not fc["finished"]["passed"]:
            reasons.append("Foreclosure test: if the finished house had to be sold in a foreclosure, %s would be left for RKB against %s of RKB's money in the deal."
                           % (_money(fc["finished"]["left_for_rkb"]), _money(fc["finished"]["rkb_out"])))
        reasons.extend(pricing)
    reasons = stops + reasons

    notices: List[str] = []
    if is_purchase(facts) and not missing:
        notices.append("This is a purchase (fix and flip). It is counted as Rakesh Sir wrote it on 1 Dec 2026: the purchase price plus the renovation must stay within 65%% "
                       "of the after-repair value. At this builder's cost the most that can be paid for the house is %s." % _money(r65["max_purchase"] or 0))
        notices.append("The sale waterfall counts RKB's money as the purchase price plus the renovation, with the file's own rate and points for %d months. "
                       "Not set yet for a purchase: ROI Blocks' share and how the profit is shared. The loan papers are written once Rakesh Sir has set the terms." % FLIP_MONTHS)
    if new_state:
        notices.append("%s is a state RKB has not lent in. The tests above use the slowest and costliest foreclosure we know (%d months, %s). "
                       "The file and the documents open once this state's rules have been written and approved."
                       % ((facts.get("state") or "").upper(), S.WORST_CASE["months"], _money(S.WORST_CASE["cost"])))
    if st and owner == S.INDIVIDUAL:
        notices.append(st["lender_licence"])
    notices.extend(S.required_terms(state=facts.get("state") or "", lien=position, owner_kind=owner or "") if st else [])
    if len(m["liens"]) >= 2 and not rejected_second:
        gone = [l["holder"] for l in m["liens"] if l["payoff_at_closing"]]
        notices.append("The house has more than one mortgage today. %s must be paid off and released at closing, so that RKB stands behind one mortgage only." % " and ".join(gone))
    if m["for_mortgage"] > 0 and not missing:
        notices.append("%s of RKB's money goes to the mortgage at closing (%s). The owner repays it at the sale with %.4g%% interest; it is not taken from ROI Blocks' share. "
                       "It is counted in the 65%% rule and the foreclosure test with %d months of that interest (%s)."
                       % (_money(m["for_mortgage"]), ", ".join("%s %s" % (n, _money(v)) for n, v in (("paid off", m["payoffs"]), ("missed payments", m["arrears"]), ("insurance premium", m["premium"])) if v > 0),
                          MORTGAGE_MONEY_RATE, COST_MONTHS, _money(m["mortgage_interest"])))
    # If the owner stops paying the mortgage that stays (Michele Dr, call of 8 Dec 2026: "are we willing to continue to make the
    # payments?" ... Rakesh Sir: "everything is a business decision ... if it makes sense, we'll do it"). Shown, never a rule:
    # what six months of those payments would add to RKB's money, and where the 65% rule would then stand.
    carry = None
    pay = sum(l["monthly_payment"] for l in m["liens"] if not l["payoff_at_closing"])
    if pay > 0 and not missing and not is_purchase(facts):
        six = pay * COST_MONTHS
        arv = _n(facts.get("arv"))
        ratio_if = (r65["exposure"] + six) / arv if arv > 0 else None
        carry = {"monthly": round(pay, 2), "months": COST_MONTHS, "total": round(six, 2), "ratio_if": ratio_if,
                 "room_if": round(r65["limit_amount"] - r65["exposure"] - six, 2), "passes_if": bool(arv > 0 and r65["exposure"] + six <= r65["limit_amount"] + 0.005)}
        notices.append("If the owner stopped paying the mortgage that stays (%s a month) and RKB paid it for %d months to protect its lien, that is %s more of RKB's money: "
                       "the 65%% rule would then read %.1f%%, %s." % (_money(pay), COST_MONTHS, _money(six), (ratio_if or 0) * 100,
                                                                     ("still inside the limit by %s" % _money(carry["room_if"])) if carry["passes_if"] else ("over the limit by %s" % _money(-carry["room_if"]))))
    if m["cash_owner"] > 0 and not missing:
        notices.append("As entered, %s is also paid to the owner at closing. This is not counted in the 65%% rule or the foreclosure test. "
                       "If RKB pays it, RKB's money in this deal is %s, not %s." % (_money(m["cash_owner"]), _money(m["at_risk"] + m["cash_owner"]), _money(m["at_risk"])))
    if m["commission"]["known"] and m["commission"]["margin"] <= 0 and not missing:
        notices.append("The note leaves no margin after the builder's cost and RKB's points and interest (%s short), so nothing is paid to ROI Blocks."
                       % _money(-m["commission"]["margin"]))
    if fc["finished"].get("mortgage_growth_guessed"):
        notices.append("The senior lender's monthly payment is not entered; its growth during a foreclosure is estimated at 7% a year.")
    if not m["tax_sure"] and st:
        notices.append("The recording tax is an estimate until the county is confirmed.")

    if missing:
        verdict = INCOMPLETE
    elif reasons:
        verdict = DOES_NOT_FIT
    elif kind == KIND_D or cured:
        verdict = EXCEPTION
    else:
        verdict = FITS
    notices = cured + notices
    why = []
    if kind == KIND_D:
        why.append("money to the owner or a promised price is never standard")
    if cured:
        why.append("the mortgage ahead of RKB is more than 30 days late and is brought up to date at closing")
    headline = {
        INCOMPLETE: "Still needed: " + ", ".join(missing) + ".",
        DOES_NOT_FIT: "Rejected: the house has a second mortgage." if rejected_second else "Does not fit RKB's rules as entered.",
        EXCEPTION: "The 65%% rule and the foreclosure test pass, but %s. Rakesh Sir's decision." % "; and ".join(why),
        FITS: "RKB can fund the deal. %s of room under the 65%% limit." % _money(r65["room"]),
    }[verdict]
    return {"verdict": verdict, "headline": headline, "reasons": reasons, "notices": notices, "missing": missing,
            "rejected_second_mortgage": rejected_second, "new_state": new_state,
            "deal": PURCHASE if is_purchase(facts) else RENOVATION,
            "kind": kind, "kind_label": ("Purchase · " + KIND_LABEL[kind].lower()) if is_purchase(facts) else KIND_LABEL[kind], "lien_position": position, "state": (facts.get("state") or "").upper() or None,
            "state_name": (st or {}).get("name") or ((facts.get("state") or "").upper() or None), "money": m, "rule_65": r65, "foreclosure": fc, "budget": bud, "carry": carry,
            "flip": flip(facts, m) if not missing else None,
            "person_checks": ([{"who": "manjunath", "what": "Can this budget finish the work?", "why": bud["looks"]}] if bud["looks"] and not missing else [])}


#: The figures a verified document can move. If one moves by more than REVIEW_CHANGE
#: from what the quick check ran on, the check is run again and the file says so.
WATCHED = ("arv", "builder_cost", "contract_price", "closing_costs")


def moved(before: Dict[str, Any], after: Dict[str, Any]) -> List[Dict[str, Any]]:
    out = []
    for k in WATCHED:
        a, b = _n(before.get(k)), _n(after.get(k))
        if a > 0 and abs(b - a) / a > REVIEW_CHANGE:
            out.append({"field": k, "was": a, "now": b, "change": (b - a) / a})
    la = sum(l["balance"] for l in _liens(before) if not l["payoff_at_closing"])
    lb = sum(l["balance"] for l in _liens(after) if not l["payoff_at_closing"])
    if la > 0 and abs(lb - la) / la > REVIEW_CHANGE:
        out.append({"field": "mortgage_ahead", "was": la, "now": lb, "change": (lb - la) / la})
    return out


def details_missing(facts: Dict[str, Any]) -> List[str]:
    """Page one: the property (which the ARV file fills in), the builder's cost and the
    mortgage on the house. That is all the quick check needs (2026-11-21: "when ARV details
    get automatically entered then the user should only add the builder cost and if any
    mortgages as well, that's it, then can do a quick check"). An empty list means page one
    is complete and the quick check can be read."""
    f = facts or {}
    need: List[str] = []

    def want(ok: bool, label: str) -> None:
        if not ok:
            need.append(label)
    want(bool((f.get("address") or "").strip()), "Property address")
    want(len((f.get("state") or "").strip()) == 2, "State")
    if (f.get("state") or "").upper() == "MD":
        want(bool((f.get("county") or "").strip()), "County (Maryland recording tax is by county)")
    want(_n(f.get("arv")) > 0, "Value after repair (ARV)")
    want(_n(f.get("sqft_above")) > 0, "Square feet above grade")
    want(_n(f.get("builder_cost")) > 0, "Builder's cost of the work")
    if is_purchase(f):
        want(_n(f.get("purchase_price")) > 0, "Purchase price of the house")
    want(f.get("has_mortgage") in (True, False), "Whether there is a mortgage on the house")
    if f.get("has_mortgage"):
        liens = _liens(f)
        want(bool(liens), "The mortgage: lender and balance")
        for l in liens:
            want(l["balance"] > 0 and l["holder"] != "Lender not named", "The mortgage: lender's name and balance")
    return list(dict.fromkeys(need))


def more_missing(facts: Dict[str, Any]) -> List[str]:
    """The remaining-details page, after the quick check: the owner, the rest of the work,
    the loan. Everything the file and the documents are built from that the quick check did
    not need. An empty list means the page is complete and the file can open."""
    f = facts or {}
    need: List[str] = []

    def want(ok: bool, label: str) -> None:
        if not ok:
            need.append(label)
    want(f.get("owner_kind") in S.OWNER_KINDS, "Who owns the house")
    want(bool((f.get("owner_name") or "").strip()), "Owner's name as on the deed")
    want(f.get("owner_lives_there") in (True, False), "Whether the owner lives in the house")
    want(f.get("scope") in SCOPE_TIERS, "Scope of the work")
    want(f.get("contingency") not in (None, ""), "Contingency (0 if none)")
    want(f.get("measured") in (True, False), "Whether the area has been measured")
    want(_n(f.get("contract_price")) > 0, "Price to the owner (the note)")
    want(interest_plan(f) is not None, "How interest is charged (interest-free for a time, or from day one)")
    want(f.get("closing_costs") not in (None, ""), "Closing costs, estimated (0 if not known yet)")
    return need
