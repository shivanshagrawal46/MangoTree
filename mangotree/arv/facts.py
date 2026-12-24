"""What the AI analyst is given, and the checks on what it gives back (2026-12-18).

The AI's value is the number RKB uses, so the facts it reads are prepared here
in code and not left for it to notice:

  price_kind       is this comp a sold home, an asking price, an estimate, a
                   monthly rent or a transfer that was not a market sale
  comp_pool        sold homes only; asking prices only when no sold home exists
  baths            full and half baths kept apart (the feeds count them
                   differently: RealEstateAPI gives full baths alone,
                   HouseCanary counts a half bath as one)
  market_direction is the ZIP falling, flat or rising, and what each sale price
                   is worth at today's level (the index of the month it sold,
                   not a yearly average)
  fact_conflicts   where the file and the public records disagree
  evidence_facts   the counts the confidence scale is read from
  check_review     the AI's own grid must add up and follow the rules

Nothing here calls a model, and nothing here changes the engine's arithmetic.
"""
from __future__ import annotations

import math
import re
from datetime import date, datetime
from statistics import median
from typing import Any, Dict, List, Optional, Tuple

RULES_VERSION = "2026-12-22"

#: A "sold price" under this share of the house's own value is a monthly rent the feed filed as a sale.
RENT_SHARE = 0.03
#: No house in these files sells for less; a deed below it is a nominal transfer.
NOMINAL_PRICE = 10_000

CONDITION_RANK = {"C1": 1, "C2": 2, "C3": 3, "C4": 4, "C5": 5, "C6": 6}
CONFIDENCE_ORDER = ["very_low", "low", "moderate", "good", "high"]


def _f(v) -> Optional[float]:
    try:
        if v is None or v == "":
            return None
        return float(v)
    except (TypeError, ValueError):
        return None


def _day(v) -> Optional[date]:
    try:
        return datetime.fromisoformat(str(v)[:10]).date()
    except (TypeError, ValueError):
        return None


# ------------------------------------------------------------------- baths
def split_baths(total) -> Tuple[Optional[int], Optional[int]]:
    """2.5 -> (2, 1). A total is full baths plus 0.5 for each half bath."""
    t = _f(total)
    if t is None or t < 0:
        return None, None
    full = math.trunc(t)
    return full, (1 if t - full >= 0.4 else 0)


def total_baths(full, half) -> Optional[float]:
    if full is None and half is None:
        return None
    return float(full or 0) + 0.5 * float(half or 0)


def baths_text(full, half, total=None) -> str:
    if full is None and half is None:
        return "unknown" if total is None else "%g (split unknown)" % float(total)
    return "%s full, %s half" % ("?" if full is None else int(full), "?" if half is None else int(half))


# -------------------------------------------------------------- what a comp is
def price_kind(c: Dict[str, Any]) -> str:
    """sold | asking | estimate | rent | not_market | no_price"""
    price = _f(c.get("sale_price"))
    if not price:
        return "no_price"
    basis = c.get("price_basis") or "closed"
    if basis == "listed":
        return "asking"
    if basis == "estimated":
        return "estimate"
    if c.get("source") in ("manual", "document"):      # a person or an appraisal put it there
        return "sold" if c.get("arms_length") is not False else "not_market"
    worth = _f((c.get("evidence") or {}).get("estimated_value")) or _f((c.get("raw") or {}).get("estimated_value"))
    if worth and price < worth * RENT_SHARE:
        return "rent"
    if price < NOMINAL_PRICE or c.get("arms_length") is False:
        return "not_market"
    return "sold"


def sold_instead(c: Dict[str, Any], months: int, today: Optional[date] = None) -> bool:
    """An asking price whose deed record shows a market sale inside the window
    becomes that sale: the deed's price and date, with the asking price kept
    beside it. Returns True when the comp was turned into a sold home."""
    today = today or date.today()
    for s in (c.get("evidence") or {}).get("sales") or []:
        price, day = _f(s.get("price")), _day(s.get("date"))
        if not price or price < NOMINAL_PRICE or s.get("arms_length") is False or not day:
            continue
        if (today - day).days > months * 30.4375 or day > today:
            continue
        asked = _f(c.get("sale_price"))
        c["listing_price"] = c.get("listing_price") or asked
        c["sale_price"], c["sale_date"], c["price_basis"] = price, day.isoformat(), "closed"
        c["arms_length"] = True if s.get("arms_length") else None
        c["months_since_sale"] = None            # the engine works the age out again from the new date
        c["was_listing"] = True
        bit = "found as a listing at $%s; the deed shows it sold for $%s on %s" % (format(int(asked or 0), ","), format(int(price), ","), day.isoformat())
        c["note"] = ", ".join(x for x in [c.get("note"), bit] if x)
        return True
    return False


def is_subject(c: Dict[str, Any], doc: Dict[str, Any]) -> bool:
    """The house itself, found again as a "comp" (its own listing or last sale)."""
    def key(a):
        head = re.sub(r"[^a-z0-9 ]", " ", str(a or "").split(",")[0].lower()).split()
        return tuple(head[:2] if len(head) < 3 or len(head[1]) > 2 else head[:3])
    mine = key((doc.get("geocode") or {}).get("formatted") or (doc.get("subject") or {}).get("address"))
    d = _f(c.get("distance_mi"))
    # Feeds place one house up to a third of a mile apart on a large lot (88 Wheatley Rd: 0.27).
    return len(mine) >= 2 and key(c.get("address")) == mine and (d is None or d <= 0.6)


def same_district(subject_id: Optional[str], c: Dict[str, Any]) -> Optional[bool]:
    """True / False, or None when either district is not known."""
    cid = (c.get("school_district") or {}).get("id")
    if not subject_id or not cid:
        return None
    return cid == subject_id


# ---------------------------------------------------------------- how alike
#: A comp within this share of the subject's above-grade area is "similar size".
SIZE_BAND = 0.20
#: The rings searched, nearest and latest first. A wider one is used only when the nearer one has too few homes alike.
RINGS = ((1.0, 12), (2.0, 18), (3.0, 24))
#: A row house or a townhouse is searched nearer first: a third of a mile, then half a mile, and a mile only when
#: those hold too few homes alike. In a city a mile crosses into streets that sell at other prices (a DC broker, 2026-12-23).
#: Miles, months, and how many homes alike the ring must hold for the search to stop there: a third of a mile has to
#: nearly fill the list the AI chooses from; at half a mile the usual count is enough.
NEAR_RINGS = ((0.33, 12, 10), (0.5, 12, 6))
ENOUGH = 5
#: "Similar age": built within this many years. The search goes on until it has ENOUGH_AGED of those as well.
AGE_BAND = 30
ENOUGH_AGED = 3


def kind_from(*texts) -> Optional[str]:
    """Detached, or attached (a townhouse, a row house, a twin), from what a feed
    calls the house. The county type is "single family" for both, so it does not
    say; RealEstateAPI's property use and RentCast's type do (2026-12-18)."""
    for t in texts:
        s = str(t or "").lower().replace("_", " ").replace("-", " ")
        if not s:
            continue
        if any(w in s for w in ("townhouse", "town house", "townhome", "row house", "rowhouse", "row home", "semi detached", "twin")) or ("attached" in s and "detached" not in s):
            return "attached"
        if "detached" in s or "single family" in s:
            return "detached"
    return None


#: A lot under this is a row house's or a townhouse's; one over the second is a detached house's (the lots in 20 files, 2026-12-18).
ATTACHED_LOT, DETACHED_LOT = 2200.0, 4000.0


def comp_kind(c: Dict[str, Any]) -> Optional[str]:
    """Detached or attached, for one comp: what its record says, else what its
    lot says. The nearest-sales feed does not carry the property use, so most
    comps are told apart by the lot until their own record is read."""
    known = c.get("house_kind") or kind_from((c.get("hc") or {}).get("property_type") if (c.get("hc") or {}).get("property_type") == "townhouse" else None)
    lot = _f(c.get("lot_sqft"))
    if known or not lot or c.get("property_type") == "condo":
        return known
    return "attached" if lot < ATTACHED_LOT else ("detached" if lot >= DETACHED_LOT else None)


def row_house(subject: Dict[str, Any]) -> bool:
    """A row house or a townhouse, which is searched nearer first: attached by
    its record, or, when the record does not say, standing on a lot as small as
    a row house's."""
    if (subject or {}).get("property_type") in ("condo", "multi_2_4", "manufactured", "land"):
        return False
    kind = (subject or {}).get("house_kind")
    if kind:
        return kind == "attached"
    lot = _f((subject or {}).get("lot_sqft"))
    return bool(lot and lot < ATTACHED_LOT)


_QUADRANTS = ("NE", "NW", "SE", "SW")


def quadrant(address) -> Optional[str]:
    """The part of the city an address names (NE, NW, SE, SW), as in "2617 3rd
    St NE" or "500 NW 5th St". Washington DC is divided this way, and a few
    blocks across the line sell at other prices. None when the address has none."""
    head = re.sub(r"[^A-Za-z0-9 ]", " ", str(address or "").split(",")[0]).upper().split()
    found = [t for t in head[1:] if t in _QUADRANTS]
    return found[-1] if found else None


def quadrant_of(doc: Dict[str, Any]) -> Optional[str]:
    """The house's own quadrant: from the address as the map service wrote it, else as it was typed."""
    return quadrant((doc.get("geocode") or {}).get("formatted")) or quadrant((doc.get("subject") or {}).get("address"))


def other_side(subject: Dict[str, Any], c: Dict[str, Any]) -> bool:
    """Known to be across the quadrant line from the house (NW for a house in NE)."""
    mine, theirs = (subject or {}).get("quadrant"), quadrant(c.get("address"))
    return bool(mine and theirs and mine != theirs)


def other_kind(subject: Dict[str, Any], c: Dict[str, Any]) -> bool:
    """Known to be the other kind of house: a townhouse beside a detached house."""
    mine, theirs = (subject or {}).get("house_kind"), comp_kind(c)
    return bool(mine and theirs and mine != theirs)


def kind_of(doc: Dict[str, Any]) -> Optional[str]:
    """The subject's kind: what the person said, else the county's property use, HouseCanary, RentCast."""
    prof, hc, rec = doc.get("profile") or {}, (doc.get("housecanary") or {}).get("subject") or {}, doc.get("records") or {}
    typed = (doc.get("subject_input") or {}).get("house_kind") or ((doc.get("subject_input") or {}).get("property_type") == "townhouse" and "attached") or None
    return typed or kind_from((prof.get("facts") or {}).get("property_use"), "townhouse" if hc.get("property_type") == "townhouse" else None,
                              rec.get("property_type") if rec.get("property_type") in ("townhouse", "single_family") else None)


def lot_gap(subject: Dict[str, Any], c: Dict[str, Any]) -> Optional[float]:
    """How far the comp's lot is from the house's, as a share of the house's (0.45 = 45% larger or smaller)."""
    s, q = _f(subject.get("lot_sqft")), _f(c.get("lot_sqft"))
    return (q - s) / s if s and q else None


def settle_size(doc: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """One size above grade before anything is searched or valued. RentCast's
    square footage is the whole building, finished basement included (10 of 10
    files checked, 2026-12-18: 154 11th St NE 2,097 = 1,478 above + 619 below);
    the county figure in RealEstateAPI is the area above grade. A size the
    person typed is never changed."""
    typed = _f((doc.get("subject_input") or {}).get("sqft"))
    county = _f(((doc.get("profile") or {}).get("facts") or {}).get("sqft"))
    rec = doc.get("records") or {}
    other = _f(rec.get("sqft")) if rec.get("source") == "rentcast" else None
    s = doc.get("subject") or {}
    if typed or not county or not other or abs(other - county) / county <= 0.03:
        return None
    below = max(_f(s.get("sqft_below_total")) or 0.0, _f(s.get("sqft_below")) or 0.0)
    if other > county and below and abs(other - (county + below)) / other <= 0.05:
        why = "RentCast's %s sq ft is the whole building: %s above grade plus %s below." % (format(int(other), ","), format(int(county), ","), format(int(below), ","))
    elif other > county and abs(other - 2 * county) / other <= 0.05:
        why = "RentCast's %s sq ft counts a basement as large as the floor above; the county records %s sq ft above grade." % (format(int(other), ","), format(int(county), ","))
    else:
        why = "The county records %s sq ft above grade and RentCast %s; the difference is not explained by the basement on record, so ask for a measured size." % (format(int(county), ","), format(int(other), ","))
    s["sqft"] = county
    out = {"above_grade_sqft": county, "other_figure_sqft": other, "why": why}
    doc["size_settled"] = out
    return out


def land(doc: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """The house's lot beside the lots of the sold homes it is compared with,
    and what the assessor puts on a square foot of land here. Not for an
    attached house, whose lot is its footprint."""
    subj = doc.get("subject") or {}
    mine = _f(subj.get("lot_sqft"))
    if not mine or subj.get("house_kind") == "attached":
        return None
    sold = [c for c in usable_comps(doc)["comps"] if price_kind(c) == "sold" and _f(c.get("lot_sqft")) and not other_kind(subj, c)]
    if len(sold) < 3:
        return None
    lots = sorted(_f(c["lot_sqft"]) for c in sold)
    mid = lots[len(lots) // 2]
    rates = sorted(_f((c.get("raw") or {}).get("assessed_land")) / _f(c["lot_sqft"]) for c in sold if _f((c.get("raw") or {}).get("assessed_land")))
    own = _f(((doc.get("profile") or {}).get("tax") or {}).get("assessed_land"))
    rate = (own / mine) if own else (rates[len(rates) // 2] if len(rates) >= 3 else None)
    pct = round((mine / mid - 1) * 100)
    out = {"house_lot_sqft": mine, "typical_lot_of_the_sold_homes_sqft": mid, "house_lot_is_pct": "%+d%% against the typical lot" % pct,
           "assessor_land_value_per_sqft_here": round(rate, 2) if rate else None,
           "the_difference_in_land_at_the_assessors_rate": round((mine - mid) * rate, -3) if rate and abs(pct) >= 25 else None}
    if abs(pct) >= 25:
        out["what_it_means"] = ("The house has much %s land than the homes it is compared with. Adjust each comp for its lot. The assessor's rate is a floor for land, not the market price of it; "
                                "a lot that can be split or rebuilt on may be worth more again." % ("more" if pct > 0 else "less"))
    return {k: v for k, v in out.items() if v is not None}


def size_gap(subject: Dict[str, Any], c: Dict[str, Any]) -> Optional[float]:
    s, q = _f(subject.get("sqft")), _f(c.get("sqft"))
    return abs(q - s) / s if s and q else None


def age_gap(subject: Dict[str, Any], c: Dict[str, Any]) -> Optional[float]:
    s, q = _f(subject.get("year_built")), _f(c.get("year_built"))
    return abs(q - s) if s and q else None


def unlikeness(subject: Dict[str, Any], c: Dict[str, Any], today: Optional[date] = None) -> float:
    """How far a sold home is from being the same house: the kind of house,
    size and age first, then the lot, distance and how long ago it sold. Lower
    is better."""
    day = _day(c.get("sale_date"))
    months = ((today or date.today()) - day).days / 30.4375 if day else 18.0
    gap, years = size_gap(subject, c), age_gap(subject, c)
    beds = abs(float(subject["beds"]) - float(c["beds"])) if subject.get("beds") is not None and c.get("beds") is not None else 0.5
    lot = lot_gap(subject, c) if subject.get("house_kind") != "attached" else None
    return ((gap if gap is not None else 0.30) / 0.10 + min(years if years is not None else 40.0, 80.0) / 25.0
            + (_f(c.get("distance_mi")) if c.get("distance_mi") is not None else 1.5) / 1.5 + months / 12.0 + 0.3 * min(beds, 4)
            + (3.0 if other_kind(subject, c) else 0.0) + (min(abs(lot), 1.5) if lot is not None else 0.0) + (1.0 if other_side(subject, c) else 0.0))


def alike_pool(subject: Dict[str, Any], comps: List[Dict[str, Any]], *, district_id: Optional[str], limit: int) -> Dict[str, Any]:
    """The sold homes the AI chooses from, most alike first. In order: the same
    school district and similar size; the same district within 30%; another
    district but similar size; the same district at any size. Each step is
    taken only while there are fewer than five. Homes of the other kind (a
    townhouse for a detached house) come after all of those."""
    sold = [c for c in comps if price_kind(c) == "sold"]
    has_size = bool(_f(subject.get("sqft")))
    mine = lambda c: same_district(district_id, c) is not False
    gap = lambda c: size_gap(subject, c)
    kind = lambda c: not other_kind(subject, c)
    steps = ((lambda c: kind(c) and mine(c) and (not has_size or (gap(c) is not None and gap(c) <= SIZE_BAND))),
             (lambda c: kind(c) and mine(c) and gap(c) is not None and gap(c) <= 0.30),
             (lambda c: kind(c) and gap(c) is not None and gap(c) <= SIZE_BAND),
             (lambda c: kind(c) and mine(c)), (lambda c: kind(c)), (lambda c: True))
    like = [c for c in sold if steps[0](c)]
    if (subject or {}).get("quadrant"):
        # An address with a quadrant (2026-12-24): the homes on the house's own side of the line come first, and one from across it is taken only while there are fewer than five.
        steps = ((lambda c: c in like and not other_side(subject, c)),) + steps
    near = [c for c in like if not other_side(subject, c)]
    pool: List[Dict[str, Any]] = []
    for ok in steps:
        if len(pool) >= ENOUGH:
            break
        pool += sorted([c for c in sold if c not in pool and ok(c)], key=lambda c: unlikeness(subject, c))
    old_enough = lambda c: age_gap(subject, c) is not None and age_gap(subject, c) <= AGE_BAND
    aged, aged_near = sum(1 for c in like if old_enough(c)), sum(1 for c in near if old_enough(c))
    # Enough to stop looking wider: similar in size, and some of them in age. Where no size or year is known that part is not asked for.
    no_age = not _f(subject.get("year_built")) or not has_size
    return {"pool": pool[:limit], "alike": len(like), "aged": aged, "sold": len(sold), "enough": len(like) >= ENOUGH + 1 and (aged >= ENOUGH_AGED or no_age),
            # The same count on the house's own side of the quadrant line; the same figures when the address has no quadrant.
            "alike_near": len(near), "enough_near": len(near) >= ENOUGH + 1 and (aged_near >= ENOUGH_AGED or no_age)}


def price_pattern(doc: Dict[str, Any], subject: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Price per above-grade square foot, at today's market, of the sold homes on
    file by size and age. Large old houses sell for far less a foot than small
    or new ones; this says by how much here."""
    if not _f(subject.get("sqft")):
        return None
    did, index = (district_of(doc) or {}).get("id"), price_index(doc.get("market"))
    rows = [c for c in doc.get("comps") or [] if price_kind(c) == "sold" and c.get("included") is not False and _f(c.get("sqft"))
            and not any("property type" in f or "no sale price" in f for f in c.get("fails") or [])]
    same = [c for c in rows if same_district(did, c) is True]
    rows, where = (same, "the same school district") if len(same) >= 8 else (rows, "all the sold homes on file")

    mid = median([float(c["sale_price"]) / float(c["sqft"]) for c in rows]) if rows else 0
    rows = [c for c in rows if float(c["sale_price"]) / float(c["sqft"]) >= 0.25 * mid]      # a shell or a tax-sale price says nothing about the pattern

    def group(pick):
        per = sorted(float(c["sale_price"]) * (1 + (market_change_since(index, c.get("sale_date")) or 0) / 100.0) / float(c["sqft"]) for c in rows if pick(c))
        return {"homes": len(per), "median": round(median(per)), "low": round(per[0]), "high": round(per[-1])} if len(per) >= 2 else None
    s, gap, age = float(subject["sqft"]), (lambda c: size_gap(subject, c)), (lambda c: age_gap(subject, c))
    out = {"similar_size_and_similar_age": group(lambda c: gap(c) <= SIZE_BAND and age(c) is not None and age(c) <= AGE_BAND),
           "similar_size_any_age": group(lambda c: gap(c) <= SIZE_BAND),
           "similar_size_but_30_or_more_years_newer": group(lambda c: gap(c) <= SIZE_BAND and _f(subject.get("year_built")) and _f(c.get("year_built")) and c["year_built"] - subject["year_built"] >= 30),
           "smaller_homes": group(lambda c: float(c["sqft"]) < s * (1 - SIZE_BAND)), "larger_homes": group(lambda c: float(c["sqft"]) > s * (1 + SIZE_BAND))}
    out = {k: v for k, v in out.items() if v}
    return {"dollars_per_above_grade_sqft_at_todays_market": out, "from": where} if out else None


# ---------------------------------------------------- the house's own sales
def own_sales(doc: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Market sales of the subject itself, newest first, from the deed records."""
    prof, hc, rec = doc.get("profile") or {}, (doc.get("housecanary") or {}).get("subject") or {}, doc.get("records") or {}
    rows = [{"date": s.get("date"), "price": _f(s.get("price"))} for s in prof.get("sale_history") or [] if s.get("arms_length")]
    rows += [{"date": s.get("date"), "price": _f(s.get("price"))} for s in hc.get("sales") or [] if s.get("event") == "arms_length_sale"]
    rows += [{"date": rec.get("last_sale_date"), "price": _f(rec.get("last_sale_price"))}]
    out: List[Dict[str, Any]] = []
    for r in sorted([r for r in rows if _day(r["date"]) and (r["price"] or 0) >= NOMINAL_PRICE], key=lambda r: str(r["date"]), reverse=True):
        if not any(abs(o["price"] - r["price"]) < 1 and abs((_day(o["date"]) - _day(r["date"])).days) < 200 for o in out):
            out.append(r)
    return out


def own_history(doc: Dict[str, Any], today: Optional[date] = None) -> Dict[str, Any]:
    """The house's own market sales for the AI, newest first."""
    today = today or date.today()
    index = price_index(doc.get("market"))
    rows = []
    for r in own_sales(doc):
        months = round((today - _day(r["date"])).days / 30.4375, 1)
        change = market_change_since(index, r["date"])
        rows.append(dict(r, months_ago=months, price_at_todays_market=round(r["price"] * (1 + change / 100.0)) if change is not None else None))
    return {"market_sales": rows[:4], "sold_in_the_last_12_months": bool(rows and rows[0]["months_ago"] <= 12)}


#: The comp_id of the line the AI gives the house's own earlier sale in its grid.
OWN_SALE = "own_sale"
OWN_SALE_MONTHS = 144        # up to twelve years back; the older it is, the less it should weigh


def own_sale_comp(doc: Dict[str, Any], *, as_is: bool) -> Optional[Dict[str, Any]]:
    """The house's own latest market sale as a line of the grid: the same house,
    size and street, so only the market and any work since separate it from
    today. Within twelve years; only where the house is valued as it stands."""
    rows = own_history(doc)["market_sales"]
    if not as_is or not rows or rows[0]["months_ago"] > OWN_SALE_MONTHS or not rows[0].get("price_at_todays_market"):
        return None
    s, r = doc.get("subject") or {}, rows[0]
    return {"comp_id": OWN_SALE, "address": "This house itself", "source": "reapi", "price_basis": "closed", "sale_price": r["price"], "sale_date": r["date"], "sqft": s.get("sqft"),
            "year_built": s.get("year_built"), "arms_length": True, "months_ago": r["months_ago"], "price_at_todays_market": r["price_at_todays_market"], "school_district": district_of(doc)}


#: An own sale this far below the other lines of the grid, on a house stated as renovated, is the price paid before the work.
BEFORE_THE_WORK = 0.80
#: The most weight such a purchase may carry in the grid, percent.
BEFORE_THE_WORK_WEIGHT = 5.0


def stated_renovated(doc: Dict[str, Any]) -> bool:
    """The file says the house stands renovated today: condition C1 or C2, or the person's own words."""
    s = doc.get("subject") or {}
    text = " ".join([str(s.get("notes") or "")] + [str(a.get("answer") or "") for a in doc.get("answers") or []]).lower()
    return s.get("condition_current") in ("C1", "C2") or bool(re.search(r"fully renovated|full renovation|gut rehab|gutted|complete flip|full flip", text))


def work_shown(doc: Dict[str, Any]) -> bool:
    """Does anything in the file say the house was renovated: the condition typed, the note, or a document?"""
    s = doc.get("subject") or {}
    text = " ".join([str(s.get("notes") or "")] + [str(a.get("answer") or "") for a in doc.get("answers") or []]).lower()
    return s.get("condition_current") in ("C1", "C2") or bool(re.search(r"renovat|rehab|remodel|rebuilt|gut", text)) or any(
        (d.get("extracted") or {}).get("doc_type") in ("appraisal", "inspection", "photos", "permit", "contractor_bid") for d in doc.get("documents") or [] if d.get("status") == "done")


# ------------------------------------------------- homes for sale: the review
#: Days without a sale after which the market has answered an asking price.
STALE_DAYS = 90


def stale_after(typical_days: Optional[float]) -> int:
    """How long is too long here: half again the usual time to sell, between 45 and 120 days."""
    return int(min(120, max(45, round(1.5 * typical_days)))) if typical_days else STALE_DAYS


def days_unsold(dom, listed_on, events: List[Dict[str, Any]], status: str, today: Optional[date] = None) -> Optional[int]:
    """Days a home has been offered without selling, counted from the first time
    it was listed. A withdrawal and a new listing starts the feed's own count
    again (844 50th Pl NE: 18 days shown, listed 86 days before), so the dates
    decide. A gap of more than four months, or a sale, is a new attempt."""
    today = today or date.today()
    days = int(dom) if dom is not None else None
    if not any(w in status.lower() for w in ("active", "for sale", "unknown", "coming")):
        return days                                       # under contract or taken off: the count stopped there
    marks = sorted([d for d in [_day(listed_on)] + [_day(e.get("date")) for e in events or [] if str(e.get("status") or "").lower() not in ("closed", "sold")] if d and d <= today], reverse=True)
    if not marks:
        return days
    closed = max([d for d in (_day(e.get("date")) for e in events or [] if str(e.get("status") or "").lower() in ("closed", "sold")) if d] or [date.min])
    first = marks[0]
    if (today - first).days > 120 and days is not None and days < 120:
        return days
    for d in marks[1:]:
        if d <= closed or (first - d).days > 120:
            break
        first = d
    return max(days or 0, (today - first).days)


def listing_row(c: Dict[str, Any], subject: Dict[str, Any], *, district_id: Optional[str], typical_days: Optional[float] = None, sold_pct: Optional[int] = None) -> Dict[str, Any]:
    """One home for sale as the AI reads it: the price asked, how long it has
    stood there, the cuts, and what that says."""
    raw, ev = c.get("raw") or {}, c.get("evidence") or {}
    status = str(raw.get("mls_status") or (ev.get("mls_listing") or {}).get("status") or raw.get("status") or "").strip() or "unknown"
    s = status.lower()
    shown = c.get("dom") if c.get("dom") is not None else (ev.get("mls_listing") or {}).get("dom")
    days = days_unsold(shown, raw.get("mls_listing_date"), ev.get("mls_events") or [], status)
    ask = _f(c.get("sale_price"))
    worth = _f(ev.get("estimated_value")) or _f(raw.get("estimated_value")) or ask
    past = [{"date": m.get("date"), "status": m.get("status"), "asked": m["price"]} for m in ev.get("mls_events") or [] if _f(m.get("price")) and _f(m["price"]) > (worth or 0) * RENT_SHARE]
    first = max([_f(m["asked"]) for m in past[:5]] or [0])
    stale = stale_after(typical_days)
    if any(w in s for w in ("pending", "contract", "contingent")):
        says = "under contract; the price agreed is not public yet%s" % (" (homes here have closed at about %d%% of asking)" % sold_pct if sold_pct else "")
    elif any(w in s for w in ("taken off", "cancel", "withdrawn", "expired", "inactive", "terminated")):
        says = "taken off the market without selling%s: buyers did not pay this price" % (" after %d days" % days if days else "")
    elif days is None:
        says = "for sale; days on market not known"
    elif days >= stale:
        says = "%d days on the market and not sold: buyers have not paid this price" % days
    elif days < 30:
        says = "listed %d days ago: the market has not answered yet" % days
    else:
        says = "%d days on the market, no sale yet" % days
    return {"address": c.get("address"), "asking_price": ask, "asked_at_first": first if ask and first > ask * 1.01 else None, "status": status, "days_on_market": days, "days_shown_by_the_feed": shown if shown != days else None, "listed_on": raw.get("mls_listing_date"),
            "what_the_market_says": says, "school_district": (c.get("school_district") or {}).get("name"), "same_school_district": same_district(district_id, c), "distance_mi": c.get("distance_mi"),
            "above_grade_sqft": c.get("sqft"), "below_grade_finished_sqft": c.get("sqft_below"), "asking_per_above_grade_sqft": round(ask / c["sqft"]) if ask and c.get("sqft") else None,
            "year_built": c.get("year_built"), "beds": c.get("beds"), "baths_full": c.get("baths_full") if c.get("baths_full") is not None else split_baths(c.get("baths"))[0], "baths_half": c.get("baths_half"),
            "lot_sqft": c.get("lot_sqft"), "condition": c.get("condition"), "price_history": past[:5] or None, "owner_paid": raw.get("owner_paid"), "owner_bought": raw.get("owner_bought")}


def listings_alike(subject: Dict[str, Any], comps: List[Dict[str, Any]], *, district_id: Optional[str], limit: int = 10) -> List[Dict[str, Any]]:
    """The homes for sale most like the house, its own school district first."""
    rows = [c for c in comps if price_kind(c) == "asking" and c.get("included") is not False and (size_gap(subject, c) is None or size_gap(subject, c) <= 0.30)]
    mine = [c for c in rows if same_district(district_id, c) is not False]

    def key(c):
        return unlikeness(subject, dict(c, sale_date=None))
    return (sorted(mine, key=key) + (sorted([c for c in rows if c not in mine], key=key) if len(mine) < 3 else []))[:limit]


def market_for_listings(doc: Dict[str, Any]) -> Dict[str, Any]:
    """Every home for sale the AI reviews, and what they add up to."""
    did = (district_of(doc) or {}).get("id")
    subj = valued_house(doc, as_is=doc.get("mode") == "as_is")
    sold = [c for c in doc.get("comps") or [] if price_kind(c) == "sold" and c.get("included") is not False]
    near = [c for c in sold if c.get("in_pool")] or sold
    days = [c["dom"] for c in near if c.get("dom") is not None and 0 < c["dom"] < 1500]
    typical = median(days) if len(days) >= 3 else None
    ratio = [_f(c["sale_price"]) / _f(c["listing_price"]) for c in sold if _f(c.get("listing_price")) and 0.6 <= _f(c["sale_price"]) / _f(c["listing_price"]) <= 1.25]
    pct = round(median(ratio) * 100) if len(ratio) >= 3 else None
    rows = [listing_row(c, subj, district_id=did, typical_days=typical, sold_pct=pct) for c in doc.get("comps") or [] if c.get("in_review") and price_kind(c) == "asking" and c.get("included") is not False]
    waiting = [r for r in rows if "have not paid" in r["what_the_market_says"] or "did not pay" in r["what_the_market_says"]]
    per = [r["asking_per_above_grade_sqft"] for r in waiting if r["asking_per_above_grade_sqft"]]
    return {"note": "Asking prices, for information. Never a line of the grid while there are sold homes.", "homes": rows,
            "summary": {"homes_for_sale_like_this_one": len(rows), "refused_by_the_market": len(waiting), "under_contract": sum(1 for r in rows if "under contract" in r["what_the_market_says"]),
                        "lowest_asking_per_sqft_the_market_has_refused": min(per) if per else None, "typical_days_to_sell_here": typical,
                        "sold_homes_got_this_pct_of_the_asking_price": pct}}


def unsold_below(doc: Dict[str, Any], value: Optional[float]) -> List[Dict[str, Any]]:
    """Homes like this one that buyers have left standing, or that came off the
    market unsold, at a price under ``value``. Those asking under two thirds of
    it are another kind of house (a shell beside a renovated one)."""
    if not value:
        return []
    subj = valued_house(doc, as_is=doc.get("mode") == "as_is")
    out = []
    for h in market_for_listings(doc)["homes"]:
        refused = "have not paid" in h["what_the_market_says"] or "did not pay" in h["what_the_market_says"]
        gap = size_gap(subj, {"sqft": h["above_grade_sqft"]})
        if refused and h["same_school_district"] is not False and (gap is None or gap <= 0.25) and value * 0.67 <= (h["asking_price"] or 0) < value:
            out.append(h)
    return sorted(out, key=lambda h: h["asking_price"])


#: What an appraiser looks at before signing. The AI answers every one, on every file.
CHECKLIST = {
    "own_past_sales": "this house's own past sales and what they are worth today",
    "own_listing": "whether it is for sale now, how long it has really stood unsold, and what that says",
    "sold_homes": "the sold homes used, whether each is the same kind of house (detached or attached), and the strongest ones not used",
    "unsold_homes": "similar homes standing unsold or taken off the market, and at what prices",
    "under_contract": "similar homes under contract",
    "market_trend": "whether the ZIP is falling, flat or rising, and what that did to older prices",
    "school_district": "the school district of the house and of each comp",
    "size": "area above and below grade, and whether the recorded size is right",
    "beds_and_baths": "bedrooms, full baths and half baths",
    "condition": "the condition stated, what proves it, and what contradicts it",
    "age_and_systems": "age, roof, heating, cooling, plumbing, electrical, foundation, water",
    "lot_and_zoning": "the lot against each comp's lot and what the difference is worth, zoning, units, anything that can be added or split",
    "street_and_location": "the street, traffic, neighbours, distance to better or worse blocks",
    "occupancy_and_title": "tenant, vacancy, liens, foreclosure notices, unpermitted work",
    "flood_taxes_hoa": "flood zone, property taxes, HOA",
    "conflicting_facts": "every fact on which the file and the records disagree",
    "who_buys_it": "who the real buyer is and how they pay",
    "worst_case": "what could make this number wrong by the most, and the value then",
}


def rarity(doc: Dict[str, Any]) -> Dict[str, Any]:
    """Is this a house with few like it, where one number can be far out?"""
    subj = valued_house(doc, as_is=doc.get("mode") == "as_is")
    did = (district_of(doc) or {}).get("id")
    sold = [c for c in usable_comps(doc)["comps"] if price_kind(c) == "sold" and same_district(did, c) is not False]
    why = []
    if _f(subj.get("sqft")):
        alike = [c for c in sold if size_gap(subj, c) is not None and size_gap(subj, c) <= SIZE_BAND]
        if len(alike) < 3:
            why.append("only %d sold home%s of similar size in the school district" % (len(alike), "" if len(alike) == 1 else "s"))
        elif _f(subj.get("year_built")) and sum(1 for c in alike if age_gap(subj, c) is not None and age_gap(subj, c) <= AGE_BAND) < 4 and _f(subj["sqft"]) >= 4500:
            why.append("few sold homes of similar size are also of similar age")
        if _f(subj["sqft"]) >= 4500:
            per = [_f(c["sale_price"]) / _f(c["sqft"]) for c in alike if _f(c.get("sqft"))]
            if len(per) >= 4 and max(per) > 2.2 * min(per):
                why.append("homes of this size sold here for anything from $%d to $%d a foot" % (min(per), max(per)))
    photos = any((d.get("extracted") or {}).get("doc_type") in _CONDITION_DOCS for d in doc.get("documents") or [] if d.get("status") == "done")
    return {"rare": bool(why), "why": why, "photos_or_inspection_on_file": photos}


def notices(profile: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Foreclosure and court notices on the house, each with its date and whether
    it came before the present owner bought. A count alone misleads: both on
    844 50th Pl NE were the last owner's."""
    raw = (profile.get("flags") or {}).get("foreclosureInfo")
    bought = max([d for d in (_day(s.get("date")) for s in profile.get("sale_history") or []) if d] or [date.min])
    out = []
    for f in raw if isinstance(raw, list) else []:
        day = _day(f.get("recordingDate"))
        out.append({"kind": f.get("documentType") or f.get("noticeType"), "recorded": day.isoformat() if day else None, "auction": str(f.get("auctionDate") or "")[:10] or None, "filed_by": f.get("lenderName"),
                    "still_active": f.get("active"), "from_before_the_present_owner": bool(day and bought != date.min and day < bought)})
    return out


def own_listing(doc: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """This house's own listing, when it is or lately was for sale."""
    prof = doc.get("profile") or {}
    m = prof.get("mls") or {}
    price, worth = _f(m.get("listing_price")), _f(prof.get("estimated_value"))
    if not price or price < NOMINAL_PRICE or (worth and price < worth * RENT_SHARE) or str(m.get("status") or "").lower() in ("closed", "sold", ""):
        return None
    typical = market_for_listings(doc)["summary"]["typical_days_to_sell_here"]
    c = {"address": "this house", "sale_price": price, "dom": m.get("dom"), "raw": {"mls_status": m.get("status"), "mls_listing_date": m.get("listing_date"), "estimated_value": worth}, "evidence": {"mls_events": m.get("history") or []}}
    r = listing_row(c, doc.get("subject") or {}, district_id=None, typical_days=typical)
    return {k: r[k] for k in ("days_shown_by_the_feed", "asking_price", "asked_at_first", "status", "days_on_market", "listed_on", "what_the_market_says", "price_history")}


def comp_pool(comps: List[Dict[str, Any]], *, district_id: Optional[str], size: int) -> Dict[str, Any]:
    """Which of the ranked comps the AI may choose from. Sold homes only; with
    ``size`` or more of them in the subject's school district, only those. An
    asking price is let in only when there is no sold home at all."""
    sold = [c for c in comps if price_kind(c) == "sold"]
    if sold:
        same = [c for c in sold if same_district(district_id, c) is True]
        if len(same) >= size:
            return {"kind": "sold", "pool": same, "other_district": [c for c in sold if same_district(district_id, c) is False]}
        # Too few in the district to choose from: keep the rest, the subject's own district first.
        order = {True: 0, None: 1, False: 2}
        return {"kind": "sold", "pool": sorted(sold, key=lambda c: order[same_district(district_id, c)]), "other_district": []}
    asking = [c for c in comps if price_kind(c) == "asking"]
    return {"kind": "asking" if asking else "none", "pool": asking, "other_district": []}


# ------------------------------------------------------------------- market
def price_index(market: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """The home-value index that fits this house: its own third of the ZIP when
    that was looked up, else the ZIP's typical home."""
    return (market or {}).get("zhvi_tier") or (market or {}).get("zhvi") or {}


def _index(zhvi: Dict[str, Any]) -> List[Tuple[str, float]]:
    return sorted((str(h["date"])[:7], float(h["value"])) for h in (zhvi.get("history_long") or zhvi.get("history") or []) if h.get("value"))


def monthly_pace(zhvi: Dict[str, Any]) -> Optional[float]:
    """Percent a month over the last three index months."""
    c3 = _f(zhvi.get("change_3m_pct"))
    if c3 is None:
        return _f(zhvi.get("monthly_rate_pct"))
    return round(((1 + c3 / 100.0) ** (1 / 3.0) - 1) * 100, 3)


def market_change_since(zhvi: Optional[Dict[str, Any]], sale_date, today: Optional[date] = None) -> Optional[float]:
    """Percent the ZIP's home values moved from the month of the sale to today.
    Up to the last index month this is the index itself; from there to today the
    recent monthly pace is carried on. None when the ZIP has no index or the
    sale is older than the index history on file."""
    day = _day(sale_date)
    idx = _index(zhvi or {})
    if not day or not idx:
        return None
    today = today or date.today()
    last_month, last = idx[-1]
    sold_month = day.isoformat()[:7]
    if sold_month < idx[0][0]:
        return None
    base = next((v for m, v in idx if m >= sold_month), last)
    ly, lm = int(last_month[:4]), int(last_month[5:7])
    index_end = date(ly + (lm == 12), lm % 12 + 1, 1)           # the index value stands at the end of its month
    gap = max(0.0, (today - max(index_end, day)).days / 30.4375)
    pace = monthly_pace(zhvi) or 0.0
    return round(((last / base) * (1 + pace / 100.0 * min(gap, 6)) - 1) * 100, 2)


def market_direction(market: Optional[Dict[str, Any]], *, months_held: Optional[float] = None, as_is: bool = False) -> Dict[str, Any]:
    z = price_index(market)
    c12, c3 = _f(z.get("change_12m_pct")), _f(z.get("change_3m_pct"))
    if c12 is None and c3 is None:
        return {"direction": "unknown", "what_it_means": "No home-value index for this ZIP. Read the direction from the dates and prices of the sold homes themselves, and say so."}
    c12 = c12 if c12 is not None else 0.0
    if c12 <= -1.0 or (c3 is not None and c3 <= -0.5 and c12 < 1.0):
        direction = "falling"
    elif c12 >= 1.0 and not (c3 is not None and c3 <= -0.5):
        direction = "rising"
    else:
        direction = "flat"
    out: Dict[str, Any] = {"direction": direction, "zip": z.get("zip"), "typical_home_value": z.get("value"), "index_as_of": z.get("as_of"),
                           "change_12_months_pct": z.get("change_12m_pct"), "change_3_months_pct": z.get("change_3m_pct"), "change_36_months_pct": z.get("change_36m_pct"),
                           "recent_monthly_pace_pct": monthly_pace(z), "source": z.get("source")}
    if direction == "falling":
        out["what_it_means"] = ("Home values in this ZIP are falling, so a home that sold earlier sold in a better market than today's. Its price must come DOWN to today's level "
                                "before it says anything about this house (price_at_todays_market on each comp).")
        if not as_is and months_held:
            pace = min(_f(z.get("monthly_rate_pct")) or 0.0, monthly_pace(z) or 0.0)
            out["further_change_while_the_work_is_done_pct"] = round(pace * float(months_held), 1)
            out["months_until_it_is_sold"] = months_held
    elif direction == "rising":
        out["what_it_means"] = "Home values in this ZIP are rising, so an earlier sale is worth a little more at today's level (price_at_todays_market on each comp)."
    else:
        out["what_it_means"] = "Home values in this ZIP are about flat; the time adjustment is small."
    return out


# ---------------------------------------------------------- the file's facts
def house_table(subject: Dict[str, Any], *, as_is: bool) -> Dict[str, Any]:
    """Size and baths the way the rules talk about them."""
    s = subject or {}
    bf, bh = s.get("baths_full"), s.get("baths_half")
    if bf is None and bh is None:
        bf, bh = split_baths(s.get("baths"))
    today = {"above_grade_sqft": s.get("sqft"), "below_grade_finished_sqft": s.get("sqft_below"), "below_grade_total_sqft": s.get("sqft_below_total"), "basement": s.get("basement"),
             "bedrooms": s.get("beds"), "full_baths": bf, "half_baths": bh}
    if as_is:
        return {"today": today}
    af, ah = s.get("baths_full_after"), s.get("baths_half_after")
    if af is None and ah is None and s.get("baths_after") is not None:
        af, ah = split_baths(s.get("baths_after"))
    pick = lambda after, now: after if after is not None else now
    return {"today": today, "after_the_work": {
        "above_grade_sqft": s.get("sqft_after") or s.get("sqft"), "below_grade_finished_sqft": pick(s.get("sqft_below_after"), s.get("sqft_below")),
        "bedrooms": s.get("beds_after") or s.get("beds"), "full_baths": pick(af, bf), "half_baths": pick(ah, bh)}}


def fact_conflicts(doc: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Facts on which the file and a public record differ enough to move the value."""
    s = doc.get("subject") or {}
    rec = doc.get("records") if (doc.get("records") or {}).get("source") == "rentcast" else {}
    prof = (doc.get("profile") or {}).get("facts") or {}
    hc = (doc.get("housecanary") or {}).get("subject") or {}
    sources = (("RentCast record", rec or {}), ("RealEstateAPI record", prof), ("HouseCanary", hc))
    out: List[Dict[str, Any]] = []

    def check(label: str, mine, pick, differs):
        if mine in (None, "", "unknown"):
            return
        other = []
        for name, src in sources:
            v = pick(name, src)
            if v not in (None, "", "unknown", 0) and differs(mine, v):
                other.append({"source": name, "says": v})
        if other:
            out.append({"fact": label, "in_the_file": mine, "records": other})

    check("bedrooms", s.get("beds"), lambda n, r: r.get("beds"), lambda a, b: abs(float(a) - float(b)) >= 1)
    # HouseCanary counts a half bath as one, so its total is not compared.
    check("baths", s.get("baths"), lambda n, r: None if n == "HouseCanary" or (n.startswith("RealEstate") and r.get("baths_full") is None) else r.get("baths"), lambda a, b: abs(float(a) - float(b)) >= 0.5)
    check("above-grade sqft", s.get("sqft"), lambda n, r: r.get("sqft_above") or (None if n == "HouseCanary" else r.get("sqft")), lambda a, b: abs(float(a) - float(b)) / max(float(a), 1) > 0.08)
    check("finished below-grade sqft", s.get("sqft_below") if s.get("sqft_below") is not None else (0 if s.get("basement") in ("none", "unfinished") else None),
          lambda n, r: r.get("sqft_below"), lambda a, b: abs(float(a) - float(b)) > 150)
    check("year built", s.get("year_built"), lambda n, r: r.get("year_built"), lambda a, b: abs(float(a) - float(b)) > 5)
    check("condition today", s.get("condition_current"), lambda n, r: r.get("condition") if n == "HouseCanary" else None,
          lambda a, b: a in CONDITION_RANK and b in CONDITION_RANK and a != b)
    for row in out:
        if row["fact"] == "condition today":
            row["grades_apart"] = abs(CONDITION_RANK[row["in_the_file"]] - CONDITION_RANK[row["records"][0]["says"]])
    return out


_CONDITION_DOCS = ("inspection", "appraisal", "photos", "bpo", "listing")


def condition_support(doc: Dict[str, Any]) -> Dict[str, Any]:
    s = doc.get("subject") or {}
    stated = s.get("condition_current")
    hc = ((doc.get("housecanary") or {}).get("subject") or {}).get("condition")
    docs = [d for d in doc.get("documents") or [] if d.get("status") == "done" and (d.get("extracted") or {}).get("doc_type") in _CONDITION_DOCS]
    out = {"stated_in_the_file": stated, "housecanary_grade": hc,
           "county_condition": ((doc.get("profile") or {}).get("facts") or {}).get("county_condition") or ((doc.get("housecanary") or {}).get("subject") or {}).get("county_condition"),
           "documents_that_show_the_condition": [d.get("filename") for d in docs]}
    apart = abs(CONDITION_RANK[stated] - CONDITION_RANK[hc]) if stated in CONDITION_RANK and hc in CONDITION_RANK else None
    out["proof"] = "documents" if docs else "two sources agree" if apart is not None and apart == 0 else "they disagree by %d grade(s) and nothing settles it" % apart if apart else "stated only, no proof" if stated else "nobody stated it"
    return out


def evidence_facts(doc: Dict[str, Any], today: Optional[date] = None) -> Dict[str, Any]:
    """The counts behind the confidence scale, over the comps the AI may use."""
    today = today or date.today()
    did = (district_of(doc) or {}).get("id")
    usable = usable_comps(doc)
    sold = [c for c in usable["comps"] if price_kind(c) == "sold"]
    recent = [c for c in sold if _day(c.get("sale_date")) and (today - _day(c["sale_date"])).days <= 183]
    subj = doc.get("subject") or {}
    return {"sold_homes_available": len(sold), "sold_of_similar_size_in_the_same_district": sum(1 for c in sold if same_district(did, c) is True and size_gap(subj, c) is not None and size_gap(subj, c) <= SIZE_BAND),
            "sold_in_the_last_6_months": len(recent), "sold_in_the_same_school_district": sum(1 for c in sold if same_district(did, c) is True),
            "sold_price_confirmed_by_a_deed": sum(1 for c in sold if c.get("price_verified") or ((c.get("evidence") or {}).get("latest_sale") or {}).get("price")),
            "only_asking_prices": usable["kind"] == "asking", "condition": condition_support(doc)}


def district_of(doc: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    return (doc.get("geocode") or {}).get("school_district") or None


def usable_comps(doc: Dict[str, Any]) -> Dict[str, Any]:
    """The comps the AI reads. Asking prices, estimates, rents and transfers that
    were not market sales are kept out (named, without their price) as long as
    there is a sold home. With three or more sold homes in the subject's school
    district, one from another district stays only if the AI picked it for a
    stated reason. A comp a person switched on by hand always stays."""
    comps = [c for c in doc.get("comps") or [] if c.get("included") is not False]
    sold = [c for c in comps if price_kind(c) == "sold" and not (set(_hard_fails(c)) and not c.get("ai_pick") and c.get("included") is not True)]
    did = (district_of(doc) or {}).get("id")
    if any(c.get("in_pool") for c in comps):            # the homes alike were chosen by rule: those, and no others
        sold = [c for c in comps if c.get("in_pool") and price_kind(c) == "sold"]
    elif sum(1 for c in sold if same_district(did, c) is True) >= 3:
        sold = [c for c in sold if same_district(did, c) is not False or c.get("ai_pick") or c.get("included") is True]
    by_hand = [c for c in comps if c.get("included") is True and c not in sold and _f(c.get("sale_price"))]
    if sold:
        keep, kind = sold + by_hand, "sold"
    else:
        keep, kind = [c for c in comps if price_kind(c) == "asking" or c in by_hand], "asking"
    out = [c for c in doc.get("comps") or [] if c not in keep and _f(c.get("sale_price")) and not (c.get("in_review") and price_kind(c) == "asking")]
    return {"kind": kind if keep else "none", "comps": keep, "left_out": out}


def _hard_fails(c: Dict[str, Any]) -> List[str]:
    """Too far, too old, another type or far off in size: not evidence, whatever its price."""
    return [f for f in (c.get("fails") or []) if "arm's-length" not in f]


def left_out_summary(left_out: List[Dict[str, Any]], kind: str) -> Dict[str, Any]:
    why = {"asking": "asking price, not a sale", "estimate": "a website estimate, not a sale", "rent": "a monthly rent, not a sale", "not_market": "a transfer that was not a market sale",
           "sold": "sold, but less alike: size, age, distance, date, type or school district"}
    rows = [{"address": c.get("address"), "why": why.get(price_kind(c), "no price")} for c in left_out]
    doms = [c["dom"] for c in left_out if price_kind(c) == "asking" and c.get("dom") is not None]
    out: Dict[str, Any] = {"note": "Not evidence of value and not to be used. Prices are left out on purpose.", "homes": rows[:40]}
    if doms and kind == "sold":
        out["homes_for_sale_nearby_median_days_on_market"] = median(doms)
    return out


# ------------------------------------------------------ the check on the review
_GRID_KEYS = ("time_adjustment", "above_grade_adjustment", "below_grade_adjustment", "full_bath_adjustment", "half_bath_adjustment", "condition_adjustment", "age_adjustment", "other_adjustment")


def check_review(doc: Dict[str, Any], out: Dict[str, Any], *, as_is: bool) -> Dict[str, Any]:
    """Safety checks on the AI's answer, and nothing more: every line is a sale
    it was given, the arithmetic holds, a falling market brings an old price
    down, and the number is near its own grid. Which comps to use, what to
    adjust and how to weigh them is the AI's judgement."""
    usable = usable_comps(doc)
    allowed = {c["comp_id"]: c for c in usable["comps"]}
    itself = own_sale_comp(doc, as_is=as_is)
    if itself:
        allowed[OWN_SALE] = itself
    falling = market_direction(doc.get("market"))["direction"] == "falling"
    problems: List[str] = []
    rows = [r for r in (out.get("grid") or []) if isinstance(r, dict)]
    good: List[Tuple[float, float]] = []
    if not rows:
        problems.append("The grid is empty. Give one line per comp you used.")
    for r in rows:
        c = allowed.get(r.get("comp_id"))
        if c is None:
            problems.append("comp_id %s is not a sold home in the file. Asking prices and homes left out cannot carry weight." % r.get("comp_id"))
            continue
        price, adj, w = _f(c.get("sale_price")) or 0.0, _f(r.get("adjusted_price")) or 0.0, _f(r.get("weight_pct")) or 0.0
        added = price + sum(_f(r.get(k)) or 0.0 for k in _GRID_KEYS)
        if price and abs(added - adj) > max(1000.0, price * 0.01):
            problems.append("%s: the price $%s plus your adjustments is $%s, but you wrote $%s." % (c.get("address"), format(int(price), ","), format(int(added), ","), format(int(adj), ",")))
        took = _f(r.get("time_adjustment")) or 0.0
        moved = market_change_since(price_index(doc.get("market")), c.get("sale_date"))
        if falling and price and took > price * 0.002:
            problems.append("%s: the market is falling, so an earlier sale cannot be adjusted upward for time." % c.get("address"))
        elif falling and price and moved is not None and moved <= -2 and took > price * moved / 100.0 * 0.4:
            problems.append("%s: homes here lost %.1f%% since it sold, so its price has to come down before it says anything about today (you took $%s)." % (c.get("address"), -moved, format(int(-took), ",")))
        if w > 0 and adj > 0:
            good.append((adj, w))
    tw = sum(w for _, w in good)
    # A purchase made before the renovation is the price of another house: the same walls, before the work (2026-12-18, 3405 Parkside Dr:
    # bought at $137,850, renovated, sold at $350,000, and its purchase carried 20% of the grid).
    mine = next((r for r in rows if r.get("comp_id") == OWN_SALE), None)
    if mine and itself and stated_renovated(doc) and tw:
        rest = [(_f(r.get("adjusted_price")) or 0.0, _f(r.get("weight_pct")) or 0.0) for r in rows if r.get("comp_id") != OWN_SALE and allowed.get(r.get("comp_id")) is not None]
        rw = sum(w for a, w in rest if a > 0)
        others = sum(a * w for a, w in rest if a > 0) / rw if rw else None
        was, share = _f(itself.get("price_at_todays_market")), (_f(mine.get("weight_pct")) or 0.0) / tw * 100
        if others and was and was < others * BEFORE_THE_WORK and share > BEFORE_THE_WORK_WEIGHT:
            problems.append("This house's own sale of %s ($%s, about $%s in today's market) stands %.0f%% below the sold homes in your grid, and the file states the house is renovated: "
                            "that was the price before the work. It cannot carry %.0f%% of the weight. Take it out of the grid, or give it %d%% at most, and name it only as what the house was worth before the work."
                            % (itself.get("sale_date"), format(int(itself["sale_price"]), ","), format(int(was), ","), (1 - was / others) * 100, share, int(BEFORE_THE_WORK_WEIGHT)))
    subj = doc.get("subject") or {}
    same = [c for c in allowed.values() if not other_kind(subj, c) and comp_kind(c)]
    off = sum(_f(r.get("weight_pct")) or 0.0 for r in rows if allowed.get(r.get("comp_id")) is not None and other_kind(subj, allowed[r.get("comp_id")]))
    if tw and off / tw > 0.34 and len(same) >= 3:
        problems.append("%.0f%% of the weight is on %s homes, but this is a%s house and %d sold homes of its own kind are in the file. Use those first; a home of the other kind carries weight only when there are too few."
                        % (off / tw * 100, "attached (townhouse or row)" if subj.get("house_kind") == "detached" else "detached", " detached" if subj.get("house_kind") == "detached" else "n attached", len(same)))
    if rows and not 95 <= tw <= 105:
        problems.append("The weights add up to %.0f%%, not 100%%." % tw)
    weighted = round(sum(a * w for a, w in good) / tw) if tw else None
    name = "as_is_opinion" if as_is else "arv_opinion"
    op = _f(out.get(name))
    lo, hi = _f(out.get("as_is_low" if as_is else "arv_low")), _f(out.get("as_is_high" if as_is else "arv_high"))
    if weighted and op and abs(op - weighted) / weighted > 0.10:
        problems.append("Your %s of $%s is %+.0f%% away from your own grid, $%s. Bring them together: correct the grid or the number." % (
            name, format(int(op), ","), (op - weighted) / weighted * 100, format(int(weighted), ",")))
    if op and lo and hi and not lo <= op <= hi:
        problems.append("Your %s is outside your own range." % name)
    # Homes standing unsold cap the value: a buyer takes one of those first.
    review = out.get("listing_review") if isinstance(out.get("listing_review"), dict) else {}
    below = unsold_below(doc, op)
    if len(below) >= 2 and len(str(review.get("why_this_house_is_worth_more_than_the_unsold_ones") or "").strip()) < 40:
        problems.append("%d homes like this one stand unsold for less than your $%s: %s. A buyer would take one of those first. Bring the value below them, or write in listing_review.why_this_house_is_worth_more_than_the_unsold_ones what the file SHOWS is worse about their condition or PROVES is better about this house; a condition that is not stated is not worse." % (
            len(below), format(int(op), ","), "; ".join("%s at $%s, %s days" % (str(h["address"]).split(",")[0], format(int(h["asking_price"]), ","), h["days_on_market"]) for h in below[:5])))
    mine = own_listing(doc) if as_is else None
    if mine and op and mine["days_on_market"] is not None and "have not paid" in mine["what_the_market_says"] and op > mine["asking_price"] * 0.97:
        problems.append("This house itself has stood unsold at $%s for %d days, longer than homes here take to sell. Its value is below that price, not at it; your %s is $%s." % (
            format(int(mine["asking_price"]), ","), mine["days_on_market"], name, format(int(op), ",")))
    # Nothing on the appraiser's list may be skipped.
    done = {str(x.get("item")) for x in out.get("checked") or [] if isinstance(x, dict) and len(str(x.get("finding") or "").strip()) >= 8}
    missed = [k for k in CHECKLIST if k not in done]
    if missed:
        problems.append("You did not answer these points of the checklist: %s. Answer each one; where the file says nothing, say so and say what it could cost." % ", ".join(missed))
    return {"weighted_value": weighted, "ok": not problems, "problems": problems, "evidence": usable["kind"], "comps_used": len(good)}


def valued_house(doc: Dict[str, Any], *, as_is: bool) -> Dict[str, Any]:
    """The subject at the size it is valued at: after the work on an ARV file."""
    s = dict(doc.get("subject") or {})
    if not as_is and s.get("sqft_after"):
        s["sqft"] = s["sqft_after"]
    return s


def confidence_limit(doc: Dict[str, Any], out: Dict[str, Any]) -> Tuple[str, str]:
    """The highest confidence the evidence allows, and why."""
    allowed = {c["comp_id"]: c for c in usable_comps(doc)["comps"]}
    if doc.get("mode") == "as_is" and own_sale_comp(doc, as_is=True):
        allowed[OWN_SALE] = own_sale_comp(doc, as_is=True)
    used = {r.get("comp_id") for r in (out.get("grid") or []) if isinstance(r, dict) and (_f(r.get("weight_pct")) or 0) > 0}
    sold = sum(1 for i in used if i in allowed and price_kind(allowed[i]) == "sold")
    if sold == 0:
        return "very_low", "no sold home supports the value, only asking prices"
    if sold < 3:
        return "low", "only %d sold home%s support the value" % (sold, "" if sold == 1 else "s")
    proof = condition_support(doc)["proof"]
    if proof.startswith("they disagree") and not proof.startswith("they disagree by 1"):
        return "moderate", "the condition in the file and the HouseCanary grade are far apart and no photo or inspection settles it"
    if proof in ("stated only, no proof", "nobody stated it"):
        return "good", "no photo, inspection or second source supports the condition"
    return "high", ""


def apply_confidence_limit(doc: Dict[str, Any], out: Dict[str, Any]) -> None:
    said = str(out.get("confidence") or "").lower().replace(" ", "_")
    if said not in CONFIDENCE_ORDER:
        said = "moderate"
    limit, why = confidence_limit(doc, out)
    if CONFIDENCE_ORDER.index(said) > CONFIDENCE_ORDER.index(limit):
        out["confidence_before_limit"] = said
        out["confidence_reason"] = ("Held at %s: %s. %s" % (limit.replace("_", " "), why, out.get("confidence_reason") or "")).strip()
        said = limit
    out["confidence"] = said
