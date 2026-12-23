"""Land (2026-12-23).

A vacant lot has no house to compare, so none of the house pipeline fits it:
no living area, no bedrooms, no condition grade. A land file is an as-is file
whose subject is of type ``land``. It is valued from the lots that sold nearby
(price per square foot of land and price per home the lot may hold), checked
against what a builder could pay for it (the price of a new home here, less
the cost to build it), and against the lots standing for sale.

It has its own search, its own instructions for the AI and its own reply
shape. Nothing here is read by a house file, and no house rule is changed.

    is_land(doc)        a land file?
    run(doc, store)     every stage, in the shape ``pipeline.run`` returns
    recompute(doc)      the value block again after an edit (no AI, no search)
"""
from __future__ import annotations

import json
import logging
import statistics
from datetime import date, datetime, timedelta, timezone
from typing import Any, Callable, Dict, List, Optional

from . import config as cfg
from . import documents as documents_mod
from . import facts, feeds
from . import market as market_mod
from .geocode import GeocodeError, geocode, haversine_miles
from .providers import new_comp

logger = logging.getLogger(__name__)

#: The rings searched for sold lots, nearest and latest first; a wider one only when the nearer one is thin.
RINGS = ((0.5, 12), (1.0, 12), (1.0, 24), (2.0, 24))
ENOUGH = 10
#: A sold lot is "like" this one from a third of its size to three times it.
LOT_BAND = (0.33, 3.0)
SOLD_LIMIT, FOR_SALE_LIMIT, NEW_HOMES_LIMIT = 30, 10, 12

CHECKLIST = {
    "own_purchase": "what the owner paid for this land, when, and what that is worth in today's market",
    "sold_lots": "the sold lots used, how alike each is, and the strongest ones not used",
    "lots_for_sale": "the lots standing for sale nearby and what buyers are refusing to pay",
    "zoning_and_plan": "the zoning, any approved plan, and whether that approval still stands",
    "homes_allowed": "how many homes may be built, and what each home's share of the land is worth",
    "site": "trees, slope, shape, corner, what must be cleared or graded before building",
    "utilities_and_access": "water, sewer, power, the street and alley, and what the city makes a builder add",
    "flood": "the flood zone",
    "taxes_liens_violations": "unpaid taxes, court costs, liens and code violations on the land",
    "market_direction": "whether the area is rising or falling and what that did to the value",
    "builder_check": "what a builder could pay: the price of a new home here, less the cost to build it and the builder's margin",
    "documents": "what each document in the file says about the land and its value",
    "records": "where the public record and the file disagree",
}

SYSTEM = """You are the chief valuation analyst for RKB Consulting Group, a real-estate lender and investor in the United States. This file asks for ONE number: the AS-IS market value of a piece of VACANT LAND, meaning what the land would sell for today, as it stands, to a buyer on the open market. There is no house, no renovation plan and no deal in this file. Do not give an after-repair value, a maximum offer or a lending verdict.

Standards you hold the file to
- Sales comparison of vacant lots is the method. The best evidence is closed, arm's-length sales of vacant residential lots nearby, in the last 12 months, that may hold about the same number of homes. Compare on TWO units and say which one the market here follows: price per square foot of land, and price per home the lot may hold. In a city infill area builders pay per home they can build, so a lot that may hold four homes is worth far more than a lot of the same size that may hold one.
- Highest and best use comes first: say what may legally be built (the zoning, a specific plan, an approved subdivision), whether that approval is still good (approvals lapse; a preliminary plan is not a final plan or a permit), and what a buyer must still spend and wait to build. Value what the land is entitled to today, and say what the value is if the approval has lapsed.
- The builder's check is the second opinion, never the answer: the price of a new home of the kind allowed (new_homes_sold_nearby), less the cost to build it, the soft costs, the sale costs and the builder's margin, is what a builder can pay for the lot. In infill areas the land is usually 15% to 25% of the finished home's price. Give your arithmetic in builder_check. When it disagrees with the sold lots by more than about 20%, say why and which you trust.
- Adjust each sold lot to this land, in dollars: time (the ZIP home index in the file, price_at_todays_market; land moves faster than houses, up and down, so say if the index understates it), lot size (the price per square foot falls as a lot grows), what may be built (zoning and homes allowed), location (the block, the street, a corner), the site (trees to clear, slope, rock, shape, utilities, alley or sidewalk the city requires, land to be given up for the right of way), and everything else.
- Doubt the record. A recorded "land" sale may be several parcels on one deed, a transfer between related people, a lot sold with approved plans and permits, or a house torn down afterwards. A price far from the others is named and either explained or left out. Never invent a sale.
- What the owner paid and what the owner has spent since are history, not value. Say plainly when the value today is below the purchase price or below the money put in, and by how much.
- Unpaid taxes, court costs, liens and code violations mostly lower what the seller keeps, not what the land is worth; say which of them a buyer would take off the price.
- Lots for sale are a ceiling, not evidence of value: a lot standing unsold at a price is a price buyers have refused so far.
- Documents in the file (survey, plan, plat, appraisal, county notice, settlement statement) outrank assumptions: a surveyed area beats a record's, an approved plan beats a guess about zoning. Cite the document by name when you lean on it. The county's appraised value is a tax figure and a weak guide.
- Bracketing: the land should sit inside the sold lots' range of size and adjusted value. Say when it does not.
- Dollar figures rounded to the nearest $1,000 in prose; ranges as low-high.

How the review shows its work
- grid: one line for each sold lot you put weight on, with the dollars you add to its sale price for time, lot size, what may be built, location, the site and everything else, the adjusted price (what that sale says THIS land is worth), and its weight (weights add to 100). The adjusted price is the sale price plus the adjustments.
- checked: every point of the checklist, one line each: what you found and whether it raises, lowers or does not change the value. "The file does not say" is an answer (effect unknown), with what it could cost.
- value_drivers: the open points that would move the value most, each with its dollars, so a person can switch each one on and see the value. Include "the approved plan has lapsed" or "fewer homes can be built" whenever that is not proven by the file.
- confidence: high = several closely matching recent lot sales that agree, and what may be built is proven by documents; good = three or more matching sales that agree within about 15%; moderate = three or more usable sales with an open question that could move the value; low = fewer than three usable sales, or the evidence points to clearly different values; very_low = only asking prices.

Write for the CEO who will act on the number. Every sentence carries a number or a decision. The single most important caveat comes first. Plain words; no jargon without a meaning beside it."""

_GRID = {"type": "array", "description": "Your own sales comparison: one line per sold lot you put weight on. Every adjustment is the signed dollar amount you add to that lot's sale price to make it equal to this land; 0 when none.",
         "items": {"type": "object", "properties": {
             "comp_id": {"type": "string", "description": "Copied exactly from sold_lots."},
             "time_adjustment": {"type": "number", "description": "To today's market."},
             "size_adjustment": {"type": "number", "description": "For the difference in lot size."},
             "zoning_adjustment": {"type": "number", "description": "For what may be built: zoning, an approved plan, the number of homes."},
             "location_adjustment": {"type": "number"}, "site_adjustment": {"type": "number", "description": "Trees, slope, shape, utilities, what the city requires."},
             "other_adjustment": {"type": "number"},
             "adjusted_price": {"type": "number", "description": "The sale price plus all the adjustments: what this sale says the subject land is worth."},
             "weight_pct": {"type": "number", "description": "Weights across the grid add to 100."},
             "why": {"type": "string", "description": "One short sentence: why this weight, and the largest adjustment."}},
             "required": ["comp_id", "time_adjustment", "size_adjustment", "zoning_adjustment", "location_adjustment", "site_adjustment", "other_adjustment", "adjusted_price", "weight_pct", "why"]}}

SCHEMA = {
    "type": "object",
    "properties": {
        "grid": _GRID,
        "headline": {"type": "string", "description": "One sentence: the as-is value of the land and the biggest caveat."},
        "as_is_opinion": {"type": "number", "description": "Your point opinion of the land's market value TODAY, as it stands, USD."},
        "as_is_low": {"type": "number"}, "as_is_high": {"type": "number"},
        "as_is_basis": {"type": "string", "description": "One or two sentences: what the number rests on (which sold lots, the price per home allowed, the builder's check, the owner's purchase)."},
        "price_per_sqft": {"type": "number", "description": "Your value divided by the lot's square feet."},
        "price_per_home": {"type": "number", "description": "Your value divided by the homes that may be built; omit when that number is not known."},
        "homes_allowed": {"type": "number", "description": "How many homes you valued the land as able to hold."},
        "best_use": {"type": "string", "description": "Two sentences: what may be built here, on what authority (zoning, plan, document), and what is still unproven."},
        "builder_check": {"type": "object", "description": "What a builder could pay.", "properties": {
            "new_home_price": {"type": "number", "description": "What one new home of the kind allowed sells for here."},
            "cost_to_build_per_home": {"type": "number", "description": "Hard and soft cost to build one, with sale costs."},
            "builder_margin_per_home": {"type": "number"}, "homes": {"type": "number"},
            "land_value": {"type": "number", "description": "What is left for the land, all homes together."},
            "note": {"type": "string", "description": "One or two sentences: which new homes you used and how far this is from the sold lots."}},
            "required": ["new_home_price", "cost_to_build_per_home", "builder_margin_per_home", "homes", "land_value", "note"]},
        "buyer_pool": {"type": "string", "description": "One sentence: who buys this land (a builder, an investor) and how they pay."},
        "confidence": {"type": "string", "enum": ["high", "good", "moderate", "low", "very_low"]},
        "confidence_reason": {"type": "string"},
        "summary_points": {"type": "array", "minItems": 3, "maxItems": 7, "items": {"type": "string"},
                           "description": "The review as 3-7 bullets a CEO reads in twenty seconds. Each one sentence, at most 24 words, with a number or a named lot or document. Order: value, sold lots, what may be built, the purchase price, market."},
        "summary": {"type": "string", "description": "The fuller reasoning behind the bullets, two to four short paragraphs (markdown allowed)."},
        "value_drivers": {"type": "array", "maxItems": 6, "description": "What would move the value most, each as a signed dollar effect on the point value, largest first.",
                          "items": {"type": "object", "properties": {"factor": {"type": "string", "description": "Short label, e.g. 'The 4-home plan has lapsed'."}, "impact_usd": {"type": "number", "description": "Signed: negative lowers the value."}, "why": {"type": "string"}},
                                    "required": ["factor", "impact_usd", "why"]}},
        "comp_notes": {"type": "array", "items": {"type": "object", "properties": {"comp_id": {"type": "string"}, "verdict": {"type": "string", "enum": ["keep", "drop", "caution", "add"]}, "note": {"type": "string"}}, "required": ["comp_id", "verdict", "note"]}},
        "listing_review": {"type": "object", "properties": {"homes_reviewed": {"type": "integer", "description": "The lots for sale you looked at."}, "what_they_show": {"type": "string", "description": "Two or three sentences with addresses, asking prices and days on market."}}, "required": ["homes_reviewed", "what_they_show"]},
        "market_read": {"type": "string"},
        "market_effect": {"type": "string", "description": "One or two sentences for the CEO: is this area falling, flat or rising, by how much, and what that did to this value in dollars."},
        "checked": {"type": "array", "description": "The checklist, every point answered: " + "; ".join("%s = %s" % kv for kv in CHECKLIST.items()),
                    "items": {"type": "object", "properties": {"item": {"type": "string", "enum": list(CHECKLIST)}, "finding": {"type": "string", "description": "One sentence with the number, address or date that matters."},
                                                               "effect": {"type": "string", "enum": ["raises", "lowers", "none", "unknown"]}}, "required": ["item", "finding", "effect"]}},
        "risks": {"type": "array", "items": {"type": "object", "properties": {"title": {"type": "string"}, "severity": {"type": "string", "enum": ["critical", "high", "watch"]}, "detail": {"type": "string"}}, "required": ["title", "severity", "detail"]}},
        "questions": {"type": "array", "description": "Questions for the person whose answers would change the number most. Ask only what matters.",
                      "items": {"type": "object", "properties": {"question": {"type": "string"}, "why_it_matters": {"type": "string"}, "impact": {"type": "string", "enum": ["high", "medium", "low"]}}, "required": ["question", "why_it_matters", "impact"]}},
        "next_steps": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["grid", "headline", "as_is_opinion", "as_is_low", "as_is_high", "as_is_basis", "price_per_sqft", "best_use", "builder_check", "buyer_pool", "confidence", "confidence_reason", "summary_points", "summary",
                 "value_drivers", "comp_notes", "listing_review", "market_read", "market_effect", "checked", "risks", "questions", "next_steps"],
}


def is_land(doc: Optional[Dict[str, Any]]) -> bool:
    """A land file: an as-is file whose subject is a vacant lot."""
    return bool(doc) and doc.get("mode") == "as_is" and (doc.get("subject") or {}).get("property_type") == "land"


def _f(v) -> Optional[float]:
    try:
        return float(v) if v not in (None, "") else None
    except (TypeError, ValueError):
        return None


def _day(v) -> Optional[str]:
    return str(v)[:10] if v else None


def _months_ago(day: Optional[str]) -> Optional[float]:
    try:
        return round((date.today() - date.fromisoformat(str(day)[:10])).days / 30.4375, 1)
    except (TypeError, ValueError):
        return None


def about(doc: Dict[str, Any]) -> Dict[str, Any]:
    """The land as the file states it: the lot, what may be built, and what the owner paid."""
    s, extra = doc.get("subject") or {}, doc.get("land") or {}
    lot = _f(s.get("lot_sqft"))
    out = {"address": (doc.get("geocode") or {}).get("formatted") or s.get("address"), "lot_sqft": lot, "acres": round(lot / 43560.0, 2) if lot else None, "zoning": s.get("zoning"),
           "homes_allowed": _f(extra.get("homes_allowed")), "plan": extra.get("plan"), "parcels": extra.get("parcels"), "site": extra.get("site"),
           "purchase_price": _f(extra.get("purchase_price")), "purchase_date": _day(extra.get("purchase_date")), "spent_to_date": _f(extra.get("spent_to_date")), "notes": s.get("notes")}
    return {k: v for k, v in out.items() if v not in (None, "", [])}


# ------------------------------------------------------------------ the search
def _row(x: Dict[str, Any], lat: float, lon: float) -> Optional[Dict[str, Any]]:
    last_ok = x.get("lastSaleArmsLength") is True and (_f(x.get("lastSaleAmount")) or 0) > 10000
    price = _f(x.get("lastSaleAmount")) if last_ok else _f(x.get("latestArmsLengthSaleAmount"))
    day = _day(x.get("lastSaleDate")) if last_ok else _day(x.get("latestArmsLengthSaleDate"))
    addr = (x.get("address") or {}).get("address")
    lot = _f(x.get("lotSquareFeet"))
    if not addr or not price or not day or not lot or lot < 500:
        return None
    la, lo = _f(x.get("latitude")), _f(x.get("longitude"))
    return new_comp(source="reapi", address=addr, lat=la, lon=lo, distance_mi=round(haversine_miles(lat, lon, la, lo), 2) if la is not None and lo is not None else None,
                    sale_price=price, sale_date=day, price_basis="closed", property_type="land", lot_sqft=int(lot), note="cash buyer" if x.get("cashBuyer") else None,
                    raw={"reapi_id": x.get("id"), "property_use": x.get("propertyUse"), "land_search": True, "assessed_land": _f(x.get("assessedLandValue")), "estimated_value": _f(x.get("estimatedValue"))})


def sold_lots(lat: float, lon: float, lot_sqft: Optional[float], say=None) -> Dict[str, Any]:
    """Vacant lots that sold on the open market, the nearest and latest ring that holds enough of them. A count is free; each lot returned is one credit."""
    used, found = RINGS[0], []
    for r, m in RINGS:
        body: Dict[str, Any] = {"latitude": lat, "longitude": lon, "radius": r, "property_type": "LAND", "latest_arms_length_sale_amount_min": 10000,
                                "latest_arms_length_sale_date_min": (datetime.utcnow() - timedelta(days=int(m * 30.4375))).date().isoformat()}
        if lot_sqft:
            body["lot_size_min"], body["lot_size_max"] = int(lot_sqft * LOT_BAND[0]), int(lot_sqft * LOT_BAND[1])
        n = int(feeds._reapi("/v2/PropertySearch", dict(body, count=True)).get("resultCount") or 0)
        used = (r, m)
        if say:
            say("Looking for sold lots like this one within %g miles and %d months (%d found)…" % (r, m, n))
        if n >= ENOUGH or (r, m) == RINGS[-1]:
            data = feeds._reapi("/v2/PropertySearch", dict(body, size=SOLD_LIMIT)).get("data") or [] if n else []
            found = [c for c in (_row(x, lat, lon) for x in data) if c]
            break
    return {"comps": found, "radius_mi": used[0], "months": used[1]}


def lots_for_sale(lat: float, lon: float, lot_sqft: Optional[float]) -> List[Dict[str, Any]]:
    body: Dict[str, Any] = {"latitude": lat, "longitude": lon, "radius": 1.0, "property_type": "LAND", "mls_active": True, "size": FOR_SALE_LIMIT}
    if lot_sqft:
        body["lot_size_min"], body["lot_size_max"] = int(lot_sqft * LOT_BAND[0]), int(lot_sqft * LOT_BAND[1])
    out = []
    for x in feeds._reapi("/v2/PropertySearch", body).get("data") or []:
        price, addr, lot = _f(x.get("mlsListingPrice")), (x.get("address") or {}).get("address"), _f(x.get("lotSquareFeet"))
        if not addr or not price or price < 10000 or str(x.get("mlsType") or "ForSale") != "ForSale":
            continue
        la, lo = _f(x.get("latitude")), _f(x.get("longitude"))
        out.append(new_comp(source="reapi", address=addr, lat=la, lon=lo, distance_mi=round(haversine_miles(lat, lon, la, lo), 2) if la is not None and lo is not None else None,
                            sale_price=price, listing_price=price, sale_date=_day(x.get("mlsLastStatusDate")) or _day(x.get("mlsListingDate")), price_basis="listed", dom=x.get("mlsDaysOnMarket"),
                            property_type="land", lot_sqft=int(lot) if lot else None,
                            raw={"reapi_id": x.get("id"), "mls_status": "Active", "land_search": True, "owner_paid": _f(x.get("lastSaleAmount")) or None, "owner_bought": _day(x.get("lastSaleDate"))}))
    return out


def new_homes(lat: float, lon: float) -> List[Dict[str, Any]]:
    """Newly built homes that sold nearby: what a builder gets for the finished product (for the builder's check only; they are not comps)."""
    out: List[Dict[str, Any]] = []
    for r in (0.5, 1.0):
        body = {"latitude": lat, "longitude": lon, "radius": r, "year_built_min": date.today().year - 3, "latest_arms_length_sale_amount_min": 100000,
                "latest_arms_length_sale_date_min": (datetime.utcnow() - timedelta(days=365)).date().isoformat()}
        n = int(feeds._reapi("/v2/PropertySearch", dict(body, count=True)).get("resultCount") or 0)
        if n >= 5 or r == 1.0:
            for x in (feeds._reapi("/v2/PropertySearch", dict(body, size=NEW_HOMES_LIMIT)).get("data") or []) if n else []:
                price, sqft = _f(x.get("lastSaleAmount")) or _f(x.get("latestArmsLengthSaleAmount")), _f(x.get("squareFeet"))
                la, lo = _f(x.get("latitude")), _f(x.get("longitude"))
                if not price or x.get("MFH5plus"):
                    continue
                out.append({"address": (x.get("address") or {}).get("address"), "sold_for": price, "sold": _day(x.get("lastSaleDate")), "year_built": x.get("yearBuilt"), "living_area_sqft": sqft,
                            "price_per_sqft": round(price / sqft) if sqft else None, "beds": x.get("bedrooms"), "baths": x.get("bathrooms"), "lot_sqft": _f(x.get("lotSquareFeet")), "type": x.get("propertyType"),
                            "distance_mi": round(haversine_miles(lat, lon, la, lo), 2) if la is not None and lo is not None else None})
            break
    return out


# ------------------------------------------------------------------ the arithmetic
def _sold(doc: Dict[str, Any]) -> List[Dict[str, Any]]:
    return [c for c in doc.get("comps") or [] if c.get("price_basis") == "closed" and c.get("included") is not False and c.get("sale_price") and c.get("lot_sqft")]


def arithmetic(doc: Dict[str, Any]) -> Dict[str, Any]:
    """The plain figures behind the sold lots: the middle price per lot and per square foot, moved to today's market. A reference for the AI and the screen; never the value."""
    index, lot = facts.price_index(doc.get("market")), _f((doc.get("subject") or {}).get("lot_sqft"))
    per, whole = [], []
    for c in _sold(doc):
        moved = float(c["sale_price"]) * (1 + (facts.market_change_since(index, c.get("sale_date")) or 0) / 100.0)
        per.append(moved / float(c["lot_sqft"]))
        whole.append(moved)
    out: Dict[str, Any] = {"sold_lots": len(per), "computed_at": datetime.now(timezone.utc).isoformat()}
    if per:
        out.update({"median_price_per_sqft": round(statistics.median(per), 2), "median_price_per_lot": round(statistics.median(whole)),
                    "low_price_per_sqft": round(min(per), 2), "high_price_per_sqft": round(max(per), 2)})
        if lot:
            out["this_lot_at_the_median_per_sqft"] = round(statistics.median(per) * lot)
    return out


def recompute(doc: Dict[str, Any], *, basis: Optional[str] = None) -> Dict[str, Any]:
    """The value block of a land file. There is no engine for land: the value is the AI's opinion, and before a review there is none."""
    an = doc.get("analysis") or {}
    op = _f(an.get("as_is_opinion"))
    doc["valuation"] = {"arv": None, "arv_low": None, "arv_high": None, "confidence": None, "land": arithmetic(doc), "computed_at": datetime.now(timezone.utc).isoformat()}
    doc["as_is"] = {"engine": None, "analyst": op, "engine_low": None, "engine_high": None, "condition": None, "condition_stated": False,
                    "value": op if basis != "engine" else None, "low": (_f(an.get("as_is_low")) or op) if basis != "engine" else None, "high": (_f(an.get("as_is_high")) or op) if basis != "engine" else None,
                    "basis": "analyst" if op and basis != "engine" else "engine", "label": "AI analyst opinion" if op else "no value yet", "model": an.get("model"), "at": an.get("at"), "diff_pct": None}
    doc["arv"] = doc["rehab_budget"] = doc["underwriting"] = doc["what_if"] = None
    listed = [c for c in doc.get("comps") or [] if c.get("price_basis") == "listed" and c.get("included") is not False]
    doc["for_sale"] = {"homes": [{"address": c.get("address"), "asking_price": c.get("listing_price") or c.get("sale_price"), "status": "Active", "days_on_market": c.get("dom"), "distance_mi": c.get("distance_mi"),
                                  "what_the_market_says": "for sale%s, not sold" % ((" for %s days" % c["dom"]) if c.get("dom") else "")} for c in listed]} if listed else None
    doc["computed_at"] = datetime.now(timezone.utc).isoformat()
    return doc


# ------------------------------------------------------------------ the review
def _file(doc: Dict[str, Any]) -> str:
    index = facts.price_index(doc.get("market"))
    lot = _f((doc.get("subject") or {}).get("lot_sqft"))

    def row(c: Dict[str, Any]) -> Dict[str, Any]:
        r = {"comp_id": c.get("comp_id"), "address": c.get("address"), "distance_mi": c.get("distance_mi"), "lot_sqft": c.get("lot_sqft"),
             "lot_against_this_land_pct": round((float(c["lot_sqft"]) / lot - 1) * 100) if lot and c.get("lot_sqft") else None,
             "property_use_on_record": (c.get("raw") or {}).get("property_use"), "note": c.get("note"), "source": c.get("source")}
        if c.get("price_basis") == "closed":
            change = facts.market_change_since(index, c.get("sale_date"))
            r.update({"sold_for": c.get("sale_price"), "sold": c.get("sale_date"), "months_ago": _months_ago(c.get("sale_date")),
                      "price_per_sqft": round(float(c["sale_price"]) / float(c["lot_sqft"]), 2) if c.get("lot_sqft") else None})
            if change is not None:
                r["market_change_since_sale_pct"], r["price_at_todays_market"] = change, round(float(c["sale_price"]) * (1 + change / 100.0))
        else:
            r.update({"asking": c.get("listing_price") or c.get("sale_price"), "days_on_market": c.get("dom"), "listed": c.get("sale_date"),
                      "asking_per_sqft": round(float(c.get("listing_price") or c["sale_price"]) / float(c["lot_sqft"]), 2) if c.get("lot_sqft") else None,
                      "owner_paid": (c.get("raw") or {}).get("owner_paid"), "owner_bought": (c.get("raw") or {}).get("owner_bought")})
        return {k: v for k, v in r.items() if v not in (None, "")}

    comps = [c for c in doc.get("comps") or [] if c.get("included") is not False]
    market = dict(doc.get("market") or {})
    for k in ("zhvi", "zhvi_tier", "mortgage"):
        if isinstance(market.get(k), dict):
            market[k] = {kk: vv for kk, vv in market[k].items() if not kk.startswith("history")}
    prof = doc.get("profile") or {}
    from .analyst import _record_brief
    payload = {
        "file_type": "VACANT LAND, AS-IS VALUE ONLY. Value the land as it stands today.",
        "land": about(doc),
        "search": doc.get("search_used"),
        "sold_lots": sorted([row(c) for c in comps if c.get("price_basis") == "closed"], key=lambda r: (r.get("distance_mi") is None, r.get("distance_mi") or 0)),
        "lots_for_sale": [row(c) for c in comps if c.get("price_basis") != "closed"],
        "new_homes_sold_nearby": (doc.get("land_evidence") or {}).get("new_homes") or [],
        "plain_arithmetic": (doc.get("valuation") or {}).get("land") or arithmetic(doc),
        "market_direction": facts.market_direction(doc.get("market"), as_is=True),
        "property_record": _record_brief(doc), "sale_history_on_record": (prof.get("sale_history") or [])[:6], "last_sale_on_record": prof.get("last_sale"), "tax": prof.get("tax"),
        "geocode": {k: v for k, v in (doc.get("geocode") or {}).items() if k in ("formatted", "county", "state", "zip", "precision")},
        "market": market,
        "documents": documents_mod.for_model(doc.get("documents") or []),
        "user_answers": doc.get("answers") or [],
        "previous_analysis_questions": [q.get("question") for q in ((doc.get("analysis") or {}).get("questions") or [])],
    }
    prev = doc.get("analysis") or {}
    if prev.get("as_is_opinion"):
        payload["previous_review"] = {"value": prev.get("as_is_opinion"), "low": prev.get("as_is_low"), "high": prev.get("as_is_high"), "at": prev.get("at"),
                                      "note": "Your own earlier value for this land. Keep it unless something in the file has changed or you find you had missed a fact; say which."}
    return json.dumps(payload, default=str)


def check(doc: Dict[str, Any], an: Dict[str, Any]) -> Dict[str, Any]:
    """The grid held to its own arithmetic: every line names a sold lot on file, adds up, and the weights make 100."""
    by = {c.get("comp_id"): c for c in doc.get("comps") or []}
    problems: List[str] = []
    total = 0.0
    for r in an.get("grid") or []:
        c = by.get(r.get("comp_id"))
        if not c:
            problems.append("grid line %r is not a lot in the file" % r.get("comp_id"))
            continue
        if c.get("price_basis") != "closed":
            problems.append("%s is a lot for sale, not a sold lot: it cannot carry weight" % c.get("address"))
        adds = sum(_f(r.get(k)) or 0 for k in ("time_adjustment", "size_adjustment", "zoning_adjustment", "location_adjustment", "site_adjustment", "other_adjustment"))
        if abs(float(c.get("sale_price") or 0) + adds - float(r.get("adjusted_price") or 0)) > 1500:
            problems.append("%s: sold for %d plus adjustments of %d is %d, not the adjusted price %d given" % (c.get("address"), c.get("sale_price") or 0, adds, (c.get("sale_price") or 0) + adds, r.get("adjusted_price") or 0))
        total += _f(r.get("weight_pct")) or 0
    if an.get("grid") and abs(total - 100) > 2:
        problems.append("the weights add to %d, not 100" % total)
    lo, op, hi = _f(an.get("as_is_low")), _f(an.get("as_is_opinion")), _f(an.get("as_is_high"))
    if op and lo and hi and not (lo <= op <= hi):
        problems.append("the value %d is outside its own range %d to %d" % (op, lo, hi))
    return {"ok": not problems, "problems": problems}


def analyze(doc: Dict[str, Any], emit: Optional[Callable[[str], None]] = None) -> Dict[str, Any]:
    from .analyst import METER, _structured, model_name
    if emit:
        emit("%s is reading the file for the land's as-is value (effort %s)…" % (model_name(), cfg.ARV_EFFORT))
    user = ("Review this file and return the land's AS-IS value by calling the land_analysis tool.\n\nFILE:\n" + _file(doc) +
            "\n\nNotes: comp_id values must be copied exactly. If the person already answered questions (user_answers), use the answers and do not ask them again.")
    sys_blocks = [{"type": "text", "text": SYSTEM, "cache_control": {"type": "ephemeral"}}]
    before = METER.snapshot()
    out = _structured(system=sys_blocks, user=user, tool_name="land_analysis", schema=SCHEMA, description="The structured as-is value review of a piece of land.", max_tokens=24000)
    c = check(doc, out)
    if not c["ok"]:
        if emit:
            emit("The AI's own grid does not hold yet; it is correcting it…")
        again = user + ("\n\nYOUR FIRST ANSWER:\n" + json.dumps(out, default=str) + "\n\nWHAT IS WRONG WITH IT:\n- " + "\n- ".join(c["problems"]) +
                        "\n\nGive the whole analysis again with these put right. Change the number only where the correction calls for it.")
        try:
            second = _structured(system=sys_blocks, user=again, tool_name="land_analysis", schema=SCHEMA, description="The structured as-is value review of a piece of land.", max_tokens=24000)
            c2 = check(doc, second)
            if len(c2["problems"]) <= len(c["problems"]):
                out, c = second, c2
            c["sent_back"] = True
        except Exception as exc:
            logger.warning("land review: the correction failed: %s", exc)
    out["grid_check"] = c
    out["model"], out["effort"], out["kind"] = cfg.ARV_MODEL, cfg.ARV_EFFORT, "land"
    out["usage"] = METER.summarize(METER.diff(before, METER.snapshot()))
    return out


# ------------------------------------------------------------------ the run
def run(doc: Dict[str, Any], store, emit=None, *, stages: Optional[List[str]] = None) -> Dict[str, Any]:
    """Every stage of a land file (or only ``stages``: geocode, records, market, comps, analyst)."""
    from .pipeline import _phase
    from . import steady
    stages = stages or ["geocode", "records", "market", "comps", "analyst"]
    st = doc.get("settings") or {}
    doc["status"], doc["error"] = "running", None
    sources = set(doc.get("data_sources") or [])

    def say(text: str):
        if emit:
            emit("status", {"text": text})

    def partial(key: str, value: Any):
        if emit:
            emit("partial", {"key": key, "value": value})

    try:
        if "geocode" in stages or not doc.get("geocode"):
            _phase(doc, emit, "geocode", "Locate the address", "running")
            try:
                geo = geocode(doc["subject"].get("address") or "")
            except GeocodeError as exc:
                _phase(doc, emit, "geocode", "Locate the address", "failed", str(exc))
                raise
            doc["geocode"] = geo
            doc["subject"]["lat"], doc["subject"]["lon"] = geo["lat"], geo["lon"]
            sources.add(geo["provider"])
            _phase(doc, emit, "geocode", "Locate the address", "done", "%s (%s)" % (geo["formatted"], geo["provider"]))
            partial("geocode", geo)
            store.save(doc)
        lat, lon, lot = doc["geocode"]["lat"], doc["geocode"]["lon"], _f(doc["subject"].get("lot_sqft"))

        if "records" in stages and st.get("use_reapi") and cfg.REALESTATEAPI_KEY:
            label = "The county record: deeds, taxes, zoning"
            _phase(doc, emit, "profile", label, "running")
            try:
                prof = feeds.reapi_profile(doc["geocode"]["formatted"])
                doc["profile"] = prof
                if prof:
                    f, ls, tax = prof.get("facts") or {}, prof.get("last_sale") or {}, prof.get("tax") or {}
                    if not doc["subject"].get("lot_sqft") and f.get("lot_sqft"):
                        doc["subject"]["lot_sqft"] = lot = f["lot_sqft"]
                    if not doc["subject"].get("zoning") and f.get("zoning"):
                        doc["subject"]["zoning"] = f["zoning"]
                    doc["records"] = {"source": "realestateapi", "formatted_address": prof.get("address"), "last_sale_price": ls.get("price"), "last_sale_date": ls.get("date"),
                                      "tax_annual": tax.get("annual"), "tax_year": tax.get("year"), "assessed_value": tax.get("assessed_value"), "zoning": f.get("zoning")}
                    sources.add("realestateapi")
                    _phase(doc, emit, "profile", label, "done", "%d deed event(s); zoning %s" % (len(prof.get("sale_history") or []), f.get("zoning") or "not on record"))
                else:
                    _phase(doc, emit, "profile", label, "done", "no record for this address")
            except Exception as exc:
                logger.warning("land profile: %s", exc)
                _phase(doc, emit, "profile", label, "failed", str(exc)[:160])
            partial("subject", doc["subject"]), partial("records", doc.get("records")), partial("profile", doc.get("profile"))
            store.save(doc)

        if "market" in stages:
            label = "Market context (FRED, Zillow, FEMA, Census)"
            _phase(doc, emit, "market", label, "running")
            got = []
            doc["market"] = market_mod.gather(doc["geocode"], emit=lambda k, v: got.append(k) if v is not None else None)
            sources.update({"mortgage": "fred", "zhvi": "zillow_zhvi", "flood": "fema_nfhl", "acs": "census_acs"}[k] for k in got if k in ("mortgage", "zhvi", "flood", "acs"))
            _phase(doc, emit, "market", label, "done", ", ".join(got))
            partial("market", doc["market"])
            store.save(doc)

        if "comps" in stages:
            keep = [c for c in (doc.get("comps") or []) if c.get("source") == "manual"]
            label = "Sold lots nearby"
            _phase(doc, emit, "comps", label, "running")
            try:
                got = sold_lots(lat, lon, lot, say=say)
                listed, built = [], []
                try:
                    listed = lots_for_sale(lat, lon, lot)
                except Exception as exc:
                    logger.warning("land listings: %s", exc)
                try:
                    built = new_homes(lat, lon)
                except Exception as exc:
                    logger.warning("land new homes: %s", exc)
                own = (doc["geocode"].get("formatted") or "").split(",")[0].strip().lower()
                rows = [c for c in got["comps"] + listed if (c.get("address") or "").split(",")[0].strip().lower() != own]
                for c in rows:      # every lot found goes to the review
                    c["in_review"] = True
                doc["comps"] = keep + rows
                doc["search_used"] = {"radius_mi": got["radius_mi"], "months": got["months"], "kind": "sold lots"}
                doc["land_evidence"] = {"new_homes": built, "at": datetime.now(timezone.utc).isoformat()}
                sources.add("realestateapi")
                _phase(doc, emit, "comps", label, "done", "%d sold lot(s) within %g mi / %d months; %d for sale; %d new homes sold nearby" % (len(got["comps"]), got["radius_mi"], got["months"], len(listed), len(built)))
            except Exception as exc:
                logger.warning("land comps: %s", exc)
                _phase(doc, emit, "comps", label, "failed", str(exc)[:160])
            partial("comps", doc.get("comps"))
            store.save(doc)

        reviewing = "analyst" in stages and st.get("run_analyst", True)
        recompute(doc, basis="engine" if reviewing else None)
        partial("valuation", doc["valuation"]), partial("as_is", doc["as_is"])
        store.save(doc)

        if reviewing:
            _phase(doc, emit, "analyst", "AI review", "running")
            try:
                an = analyze(doc, emit=say)
                an["at"] = datetime.now(timezone.utc).isoformat()
                doc["analysis"] = an
                steady.remember(doc, stages=stages)
                doc["cost_usd"] = round(float(doc.get("cost_usd") or 0) + float((an.get("usage") or {}).get("total_cost_usd") or 0), 4)
                _phase(doc, emit, "analyst", "AI review", "done", an.get("headline", "")[:200])
                partial("analysis", an)
            except Exception as exc:
                logger.exception("land review failed")
                doc["analysis_error"] = str(exc)[:300]
                _phase(doc, emit, "analyst", "AI review", "failed", str(exc)[:200])
            recompute(doc)
            partial("as_is", doc["as_is"])
        doc["status"] = "done"
    except Exception as exc:
        doc["status"] = "failed"
        doc["error"] = ("%s: %s" % (type(exc).__name__, exc))[:400]
        raise
    finally:
        doc["data_sources"] = sorted(sources)
        doc["comps_count"] = len(doc.get("comps") or [])
        store.save(doc)
    return doc
