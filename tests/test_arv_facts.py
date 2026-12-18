"""What the AI analyst is given and how its answer is checked (2026-12-18):
sold homes only, the school district, baths, above / below grade, the ZIP's
market direction, the AI's own grid and the confidence scale. No network and
no model call: the feeds and the model are stand-ins."""
from __future__ import annotations

import copy
import json
from datetime import date, datetime, timedelta

import pytest

from mangotree.arv import analyst, facts, feeds, pipeline
from mangotree.arv.providers import dedupe, new_comp



@pytest.fixture(autouse=True)
def _no_network(monkeypatch):
    """No test asks a feed or Census for anything; a test that needs an answer puts its own in."""
    monkeypatch.setattr(feeds, "reapi_similar", lambda *a, **kw: 0 if kw.get("count_only") else [])
    monkeypatch.setattr(feeds, "reapi_listings", lambda *a, **kw: [])
    monkeypatch.setattr(feeds, "reapi_evidence", lambda c: None)
    monkeypatch.setattr(pipeline, "school_district", lambda *a: None)
    monkeypatch.setattr(pipeline, "school_districts", lambda pts: [None] * len(pts))
    monkeypatch.setattr(pipeline.market_mod, "zhvi_tier", lambda *a: None)


PG, MOCO = {"id": "2400510", "name": "Prince George's County Public Schools"}, {"id": "2400480", "name": "Montgomery County Public Schools"}


def _ago(days):
    return (date.today() - timedelta(days=days)).isoformat()


def _month(n):
    """The last day of the month n months before this one, the way the index is dated."""
    d = date.today().replace(day=1)
    for _ in range(n):
        d = (d - timedelta(days=1)).replace(day=1)
    nxt = (d + timedelta(days=32)).replace(day=1)
    return (nxt - timedelta(days=1)).isoformat()


def _zhvi(pcts, value=400000.0):
    """An index whose last months moved by pcts (oldest first)."""
    vals = [value]
    for p in pcts:
        vals.append(vals[-1] * (1 + p / 100.0))
    hist = [{"date": _month(len(vals) - i), "value": v} for i, v in enumerate(vals)]
    out = {"zip": "20785", "value": vals[-1], "as_of": hist[-1]["date"], "history": hist, "source": "test"}
    out["change_3m_pct"] = (vals[-1] / vals[-4] - 1) * 100
    out["change_12m_pct"] = (vals[-1] / vals[-13] - 1) * 100
    out["monthly_rate_pct"] = ((vals[-1] / vals[-13]) ** (1 / 12) - 1) * 100
    return out


def _comp(addr, price, days=60, *, basis="closed", district=PG, source="reapi", **kw):
    base = dict(source=source, address=addr, sale_price=price, sale_date=_ago(days), price_basis=basis, beds=3, baths=2.0, sqft=1200, lot_sqft=5000, year_built=1955,
                property_type="single_family", lat=38.93, lon=-76.89, school_district=district)
    base.update(kw)
    return new_comp(**base)


def _doc(comps, **kw):
    d = {"mode": "arv", "geocode": {"formatted": "7828 Michele Dr, Landover, MD 20785", "lat": 38.93, "lon": -76.89, "school_district": PG},
         "subject": pipeline.clean_subject({"address": "7828 Michele Dr, Landover, MD 20785", "lat": 38.93, "lon": -76.89, "property_type": "single_family", "beds": 3, "baths": 2.5, "sqft": 1176,
                                            "lot_sqft": 5000, "year_built": 1958, "condition_current": "C4", "condition_after": "C2", "basement": "finished", "sqft_below": 600}),
         "comps": comps, "settings": {"use_reapi": False}, "market": {"zhvi": _zhvi([-0.3] * 14)}, "assumptions": {"months_held": 8}, "documents": []}
    d.update(kw)
    return d


# ------------------------------------------------------------------- baths
def test_full_and_half_baths_stay_in_step_with_the_total():
    assert facts.split_baths(2.5) == (2, 1) and facts.split_baths(3) == (3, 0) and facts.split_baths(None) == (None, None)
    s = pipeline.clean_subject({"address": "x", "baths_full": 2, "baths_half": 1})
    assert s["baths"] == 2.5
    s = pipeline.merge_subject(s, {"baths": 3.5})                       # a new total replaces the old split
    assert (s["baths_full"], s["baths_half"], s["baths"]) == (3, 1, 3.5)
    s = pipeline.merge_subject(s, {"baths_full_after": 4})              # half baths after left blank: unchanged
    assert s["baths_after"] == 4.5 and pipeline.as_repaired(s)["baths_half"] == 1
    s = pipeline.merge_subject(s, {"baths_full_after": None, "baths_half_after": None})
    assert s["baths_after"] is None and s["baths"] == 3.5


def test_an_odd_total_on_an_old_file_is_not_rounded():
    s = pipeline.clean_subject({"address": "x", "baths": 1.75, "baths_after": 2.25})
    assert s["baths"] == 1.75 and s["baths_after"] == 2.25
    assert pipeline.merge_subject(s, {})["baths"] == 1.75


def test_below_grade_after_the_work_makes_the_basement_finished():
    s = pipeline.clean_subject({"address": "x", "sqft": 1000, "basement": "unfinished", "sqft_below_after": 700})
    assert pipeline.as_repaired(s)["sqft_below"] == 700 and pipeline.as_repaired(s)["basement"] == "finished"
    assert pipeline.as_it_stands(s)["sqft_below_after"] is None and pipeline.as_it_stands(s)["basement"] == "unfinished"


def test_records_do_not_add_a_basement_the_person_ruled_out():
    s = pipeline.clean_subject({"address": "x", "basement": "none"})
    assert pipeline.merge_records(s, {"sqft_below": 900, "baths": 2.5})["sqft_below"] is None
    assert pipeline.merge_records(s, {"baths": 2.5})["baths_half"] == 1


def test_feed_rows_count_baths_and_area_the_way_each_feed_means_them():
    # RealEstateAPI: ``bathrooms`` is full baths only, and a basement total equal to the building is not a basement.
    r = feeds._rooms_below({"bathrooms": 2, "partialBathrooms": 1, "livingSquareFeet": 988, "buildingSquareFeet": 1877, "basementSquareFeet": 1877, "basementSquareFeetFinished": 889, "basementType": "FINISHED"})
    assert r == {"baths_full": 2, "baths_half": 1, "baths": 2.5, "sqft_below": 889, "sqft_below_total": None}
    # HouseCanary: the living area includes the finished basement.
    h = feeds.hc_details("x", details={"hc": {"living_area": 1940, "living_area_above_grade": 988, "living_area_below_grade": 952, "bathrooms": {"full": 1, "partial": None, "total": 2}}})
    assert h["sqft"] == 988 and h["sqft_below"] == 952 and h["sqft_total"] == 1940


# --------------------------------------------------------------- sold homes
def test_what_counts_as_a_sold_home():
    assert facts.price_kind(_comp("a", 300000)) == "sold"
    assert facts.price_kind(_comp("a", 300000, basis="listed")) == "asking"
    assert facts.price_kind(_comp("a", 300000, basis="estimated")) == "estimate"
    assert facts.price_kind(_comp("a", 3150, raw={"estimated_value": 600000})) == "rent"
    assert facts.price_kind(_comp("a", 500)) == "not_market"
    assert facts.price_kind(dict(_comp("a", 300000), arms_length=False)) == "not_market"


def test_asking_prices_are_left_out_while_a_sold_home_exists():
    doc = _doc([_comp("1 A St", 300000), _comp("2 B St", 450000, basis="listed", dom=100), _comp("3 C St", 440000, basis="estimated")])
    got = pipeline._candidates(doc, size=5, radius=1.0, months=12)
    assert got["kind"] == "sold" and [c["address"] for c in got["pool"]] == ["1 A St"]
    assert "for sale, not sold" in doc["comps"][1]["ai_reason"]
    text = analyst._file_for_model(doc)
    file = json.loads(text)
    assert [c["address"] for c in file["comps"]] == ["1 A St"]
    assert "440000" not in text                                          # a website estimate is not shown at all
    assert {h["address"] for h in file["left_out"]["homes"]} == {"3 C St"}
    (home,) = file["homes_for_sale"]["homes"]                            # the listing is there for review, with its days on market
    assert (home["address"], home["asking_price"], home["days_on_market"]) == ("2 B St", 450000, 100)
    assert "100 days on the market and not sold" in home["what_the_market_says"]


def test_asking_prices_only_when_nothing_sold():
    doc = _doc([_comp("2 B St", 450000, basis="listed"), _comp("4 D St", 430000, basis="listed")])
    assert pipeline._candidates(doc, size=5, radius=1.0, months=12)["kind"] == "asking"
    file = json.loads(analyst._file_for_model(doc))
    assert file["evidence_facts"]["only_asking_prices"] is True and len(file["comps"]) == 2


def test_a_listing_that_has_since_sold_becomes_a_sale(monkeypatch):
    c = _comp("1410 Chase St", 405000, 1, basis="listed", source="rentcast")

    def evidence(comp):
        comp["evidence"] = {"sales": [{"date": _ago(3), "price": 0, "arms_length": False}, {"date": _ago(200), "price": 315000, "arms_length": True}]}
        comp["arms_length"] = False
    monkeypatch.setattr(feeds, "reapi_evidence", evidence)
    monkeypatch.setattr(pipeline.cfg, "REALESTATEAPI_KEY", "x")
    doc = _doc([c], settings={"use_reapi": True})
    got = pipeline._candidates(doc, size=5, radius=1.0, months=12)
    assert got["turned"] == 1 and got["kind"] == "sold"
    assert (c["sale_price"], c["price_basis"], c["listing_price"]) == (315000, "closed", 405000)
    assert c["months_since_sale"] > 6                                   # its age is counted from the sale, not the listing


def test_an_old_sale_does_not_turn_a_listing_into_a_comp():
    c = _comp("x", 405000, 1, basis="listed")
    c["evidence"] = {"sales": [{"date": _ago(900), "price": 250000, "arms_length": True}]}
    assert facts.sold_instead(c, 12) is False and c["sale_price"] == 405000


def test_a_sale_the_deed_disproves_is_replaced_by_the_next_best(monkeypatch):
    comps = [_comp("%d A St" % i, 300000 + i * 1000, 30 + i) for i in range(3)]

    def evidence(comp):
        comp["evidence"] = {"sales": []}
        comp["arms_length"] = comp["address"] != "0 A St"
    monkeypatch.setattr(feeds, "reapi_evidence", evidence)
    monkeypatch.setattr(pipeline.cfg, "REALESTATEAPI_KEY", "x")
    pool = pipeline._candidates(_doc(comps, settings={"use_reapi": True}), size=2, radius=1.0, months=12)["pool"]
    assert sorted(c["address"] for c in pool) == ["1 A St", "2 A St"]


def test_the_subject_is_not_its_own_comp():
    doc = _doc([])
    assert facts.is_subject({"address": "7828 Michele Dr, Hyattsville, MD 20785", "distance_mi": 0.0}, doc)
    assert not facts.is_subject({"address": "7826 Michele Dr, Landover, MD 20785", "distance_mi": 0.01}, doc)
    assert facts.is_subject({"address": "7828 Michele Dr, Landover, MD 20785", "distance_mi": 0.27}, doc)      # one feed sets a house back from the road
    assert not facts.is_subject({"address": "7828 Michele Dr, Elsewhere, MD 20700", "distance_mi": 5.0}, doc)


# ---------------------------------------------------------- school district
def test_comps_come_from_the_same_school_district_when_there_are_enough():
    same = [_comp("%d Same St" % i, 300000, 30 + i) for i in range(5)]
    other = [_comp("%d Other St" % i, 420000, 10, district=MOCO) for i in range(3)]
    got = pipeline._candidates(_doc(other + same), size=5, radius=1.0, months=12)
    assert {c["address"] for c in got["pool"]} == {c["address"] for c in same} and got["other_district"] == 3
    assert "another school district" in other[0]["ai_reason"]


def test_other_districts_are_kept_but_marked_when_there_are_too_few():
    comps = [_comp("1 Other St", 420000, 10, district=MOCO), _comp("1 Same St", 300000), _comp("2 Unknown St", 310000, district=None, lat=None, lon=None, distance_mi=0.3)]
    doc = _doc(comps)
    got = pipeline._candidates(doc, size=5, radius=1.0, months=12)
    assert got["pool"][0]["address"] == "1 Same St" and len(got["pool"]) == 3
    flags = {c["address"]: c["same_school_district"] for c in json.loads(analyst._file_for_model(doc))["comps"]}
    assert flags == {"1 Other St": False, "1 Same St": True, "2 Unknown St": None}


# ------------------------------------------------------------------- market
def test_a_falling_market_brings_an_earlier_sale_down_by_the_index_of_its_month():
    z = _zhvi([0.0] * 11 + [-1.0, -1.0, -1.0])
    d = facts.market_direction({"zhvi": z}, months_held=6)
    assert d["direction"] == "falling" and d["further_change_while_the_work_is_done_pct"] < 0
    old, new = facts.market_change_since(z, _ago(250)), facts.market_change_since(z, _ago(5))
    assert old < -2.9 and -0.5 < new <= 0
    assert facts.market_change_since(None, _ago(30)) is None and facts.market_change_since(z, "2001-01-01") is None


def test_rising_flat_and_unknown_markets():
    assert facts.market_direction({"zhvi": _zhvi([0.5] * 14)})["direction"] == "rising"
    assert facts.market_direction({"zhvi": _zhvi([0.0] * 14)})["direction"] == "flat"
    assert facts.market_direction({})["direction"] == "unknown"
    assert "further_change_while_the_work_is_done_pct" not in facts.market_direction({"zhvi": _zhvi([-1.0] * 14)}, months_held=8, as_is=True)


# ------------------------------------------------------------ the AI's answer
def _row(c, weight, **adj):
    r = {"comp_id": c["comp_id"], "weight_pct": weight, "why": "", **{k: 0 for k in facts._GRID_KEYS}, **adj}
    r["adjusted_price"] = c["sale_price"] + sum(r[k] for k in facts._GRID_KEYS)
    return r


CHECKED = [{"item": k, "finding": "looked at and noted", "effect": "none"} for k in facts.CHECKLIST]


def _answer(rows, value, **kw):
    return {"checked": CHECKED, "grid": rows, "arv_opinion": value, "arv_low": value * 0.95, "arv_high": value * 1.05, "confidence": "high", "confidence_reason": "because", **kw}


def test_a_grid_that_adds_up_passes():
    comps = [_comp("%d A St" % i, 300000) for i in range(3)]
    out = facts.check_review(_doc(comps), _answer([_row(c, w, time_adjustment=-3000) for c, w in zip(comps, (50, 30, 20))], 297000), as_is=False)
    assert out["ok"] and out["weighted_value"] == 297000


@pytest.mark.parametrize("change,word", [
    (lambda d, a: a["grid"].append(_row(d["comps"][3], 10)), "not a sold home"),
    (lambda d, a: a["grid"][0].update(adjusted_price=350000), "but you wrote"),
    (lambda d, a: a["grid"][0].update(weight_pct=90), "not 100%"),
    (lambda d, a: a.update(arv_opinion=340000, arv_high=350000), "away from your own grid"),
    (lambda d, a: a["grid"][0].update(time_adjustment=9000, adjusted_price=309000), "cannot be adjusted upward"),
])
def test_a_grid_that_breaks_a_rule_is_caught(change, word):
    comps = [_comp("%d A St" % i, 300000) for i in range(3)] + [_comp("9 Listing St", 450000, basis="listed")]
    doc, ans = _doc(comps), _answer([_row(c, w) for c, w in zip(comps, (50, 30, 20))], 300000)
    change(doc, ans)
    assert any(word in p for p in facts.check_review(doc, ans, as_is=False)["problems"])


def test_confidence_cannot_go_above_what_the_evidence_allows():
    sold = [_comp("%d A St" % i, 300000) for i in range(3)]
    doc = _doc(sold)
    a = _answer([_row(c, 33.3) for c in sold], 300000)
    facts.apply_confidence_limit(doc, a)
    assert a["confidence"] == "good" and a["confidence_before_limit"] == "high"          # nothing proves the condition
    a = _answer([_row(c, 50) for c in sold[:2]], 300000)
    facts.apply_confidence_limit(doc, a)
    assert a["confidence"] == "low"
    doc["housecanary"] = {"subject": {"condition": "C2"}}                                  # two grades from the C4 typed
    a = _answer([_row(c, 33.3) for c in sold], 300000)
    facts.apply_confidence_limit(doc, a)
    assert a["confidence"] == "moderate"
    ask = [_comp("1 L St", 400000, basis="listed")]
    a = _answer([_row(ask[0], 100)], 400000)
    facts.apply_confidence_limit(_doc(ask), a)
    assert a["confidence"] == "very_low"


def test_facts_that_disagree_are_named():
    doc = _doc([], records={"source": "rentcast", "beds": 4, "baths": 2.5, "sqft": 1180, "year_built": 1958}, housecanary={"subject": {"condition": "C2", "baths": 3.0, "sqft_below": 620}})
    got = {r["fact"]: r for r in facts.fact_conflicts(doc)}
    assert set(got) == {"bedrooms", "condition today"} and got["condition today"]["grades_apart"] == 2


def test_the_review_is_sent_back_once_with_what_is_wrong(monkeypatch):
    comps = [_comp("%d A St" % i, 300000) for i in range(3)]
    doc = _doc(comps)
    right = _answer([_row(c, w) for c, w in zip(comps, (50, 30, 20))], 300000)
    calls = []

    def fake(**kw):
        calls.append(kw)
        return copy.deepcopy(right if len(calls) > 1 else dict(right, arv_opinion=390000, arv_high=400000))
    monkeypatch.setattr(analyst, "_structured", fake)
    out = analyst.analyze(doc)
    assert len(calls) == 2 and "away from your own grid" in calls[1]["user"]
    assert out["arv_opinion"] == 300000 and out["grid_check"]["ok"] and out["grid_check"]["sent_back"]
    system = calls[0]["system"][0]["text"]
    assert system.startswith(analyst.SYSTEM)                             # the standards it always worked to, word for word
    for fact in ("Sold homes are the evidence", "own_history", "School district", "above_grade_sqft and below_grade", "full and half baths", "comes DOWN"):
        assert fact in system


def test_a_good_review_is_not_sent_back(monkeypatch):
    comps = [_comp("%d A St" % i, 300000) for i in range(3)]
    calls = []
    monkeypatch.setattr(analyst, "_structured", lambda **kw: calls.append(kw) or _answer([_row(c, w) for c, w in zip(comps, (50, 30, 20))], 300000))
    analyst.analyze(_doc(comps))
    assert len(calls) == 1


def test_an_as_is_file_gives_the_ai_no_after_figures(monkeypatch):
    comps = [_comp("%d A St" % i, 300000) for i in range(3)]
    doc = _doc(comps, mode="as_is")
    doc["subject"]["sqft_below_after"] = 800
    doc["as_is"] = {"condition": "C4", "condition_stated": True}
    file = json.loads(analyst._file_for_model(doc))
    assert list(file["house"]) == ["today"] and "sqft_below_after" not in file["subject"]


def test_one_house_from_two_feeds_keeps_its_half_bath():
    a = _comp("100 Main St", 300000, baths=2.0, baths_full=2)
    b = _comp("100 Main St", 310000, basis="listed", source="rentcast", baths=2.5)
    out = dedupe([a, b], {"lat": 38.93, "lon": -76.89})
    assert len(out) == 1 and out[0]["baths"] == 2.5 and out[0]["sale_price"] == 300000


def test_one_house_under_two_town_names_is_one_comp():
    a = _comp("109 Wheatley Rd, Old Westbury, NY 11568", 3650000)
    b = _comp("109 Wheatley Road, Glen Head, NY 11545", 3650000, source="web", lat=None, lon=None)
    far = _comp("109 Wheatley Rd, Roslyn, NY 11576", 900000, lat=40.0, lon=-73.0)
    out = dedupe([a, b, far], {"lat": 38.93, "lon": -76.89})
    assert len(out) == 2 and out[0]["source"] == "reapi"


# ------------------------------------------- homes alike: size and age first
def _estate(**kw):
    """An 8,000 sqft house of 1932 among smaller, newer and dearer ones."""
    small = [_comp("%d New Ln" % i, 3800000, 60, sqft=5200, year_built=2004, lat=38.931, lon=-76.891) for i in range(4)]
    d = _doc(small, mode="as_is", settings=kw.pop("settings", {"use_reapi": True}))
    d["subject"].update(sqft=8000, year_built=1932, sqft_below=None, condition_current="C4")
    d["as_is"] = {"condition": "C4", "condition_stated": True}
    return d


def _old_estates(n, **kw):
    return [_comp("%d Old Rd" % i, 2700000, 400, **dict(dict(sqft=7900, year_built=1928, lat=38.95, lon=-76.91), **kw)) for i in range(n)]


def test_the_search_goes_wider_for_homes_alike_before_taking_smaller_ones(monkeypatch):
    monkeypatch.setattr(pipeline.cfg, "REALESTATEAPI_KEY", "x")
    asked = []

    def similar(lat, lon, subj, *, radius_mi, months, size_band, limit=40, count_only=False):
        asked.append((radius_mi, months, count_only))
        n = 0 if radius_mi < 3 else 6
        return n if count_only else _old_estates(n)
    monkeypatch.setattr(feeds, "reapi_similar", similar)
    doc = _estate()
    got = pipeline._candidates(doc, size=5, radius=1.0, months=12)
    assert [c["sqft"] for c in got["pool"]] == [7900] * 6 + [5200] * 4 and (got["radius_mi"], got["months"]) == (3.0, 24)
    assert asked == [(1.0, 12, True), (2.0, 18, True), (3.0, 24, True), (3.0, 24, False)]         # thin rings cost only the free count
    pipeline.recompute(doc)                                                                        # the engine's grid reaches the picks too
    assert doc["valuation"]["selection"]["radius_used"] == 3.0


def test_a_normal_house_with_enough_alike_nearby_is_not_searched_wider(monkeypatch):
    monkeypatch.setattr(pipeline.cfg, "REALESTATEAPI_KEY", "x")
    monkeypatch.setattr(feeds, "reapi_similar", lambda *a, **kw: pytest.fail("not needed"))
    doc = _doc([_comp("%d A St" % i, 300000, 30 + i) for i in range(7)], settings={"use_reapi": True})
    got = pipeline._candidates(doc, size=5, radius=1.0, months=12)
    assert got["alike"] == 7 and (got["radius_mi"], got["months"]) == (1.0, 12)


def test_old_houses_come_before_new_ones_of_the_same_size():
    s = {"sqft": 8000, "year_built": 1932, "beds": 6}
    new, old = _comp("1 New", 5e6, 60, sqft=8000, year_built=2005), _comp("1 Old", 2.7e6, 400, sqft=7600, year_built=1925)
    assert [c["address"] for c in facts.alike_pool(s, [new, old], district_id=PG["id"], limit=5)["pool"]] == ["1 Old", "1 New"]


def test_another_district_at_the_right_size_comes_before_the_wrong_size_at_home():
    s = {"sqft": 8000, "year_built": 1932}
    comps = [_comp("small", 2e6, sqft=4000), _comp("other", 2.5e6, sqft=7900, district=MOCO), _comp("same", 2.6e6, sqft=7800)]
    assert [c["address"] for c in facts.alike_pool(s, comps, district_id=PG["id"], limit=5)["pool"]] == ["same", "other", "small"]


def test_the_price_pattern_shows_what_old_large_houses_sell_for_per_foot():
    doc = _estate()
    doc["comps"] += _old_estates(6)
    p = facts.price_pattern(doc, doc["subject"])["dollars_per_above_grade_sqft_at_todays_market"]
    assert p["similar_size_and_similar_age"]["median"] < p["smaller_homes"]["median"] * 0.6




def test_the_houses_own_sale_reaches_the_ai():
    doc = _estate()
    doc["comps"] += _old_estates(4)
    doc["records"] = {"source": "rentcast", "last_sale_price": 2400000, "last_sale_date": _ago(4000)}
    doc["profile"] = {"sale_history": [{"date": _ago(70), "price": 2900000.0, "arms_length": True}, {"date": _ago(4000), "price": 2400000.0, "arms_length": True}, {"date": _ago(20), "price": 10.0, "arms_length": False}]}
    doc["avm"] = {"source": "RentCast AVM", "value": 2911111}
    doc["comps"].append(dict(_comp("7828 Michele Dr, Landover, MD 20785", 2900000.0, 70), distance_mi=0.0))
    pipeline._not_itself(doc)
    for c in doc["comps"][4:8]:
        c["in_pool"] = True
    pipeline.recompute(doc)
    file = json.loads(analyst._file_for_model(doc))
    assert [r["price"] for r in file["own_history"]["market_sales"]] == [2900000.0, 2400000.0] and file["own_history"]["sold_in_the_last_12_months"]
    own = facts.own_sale_comp(doc, as_is=True)
    doc["market"] = {"zhvi": _zhvi([0.0] * 14)}
    rows = [_row(c, 12.5) for c in doc["comps"][4:8]] + [_row(own, 50)]
    ans = {"checked": CHECKED, "grid": rows, "as_is_opinion": 2750000, "as_is_low": 2600000, "as_is_high": 2900000}
    assert facts.check_review(doc, ans, as_is=True)["problems"] == []                              # 7% from its own sale


def test_the_index_of_the_houses_own_price_range_is_used():
    mid, top = _zhvi([0.5] * 14), dict(_zhvi([-0.8] * 14), tier="top")
    assert facts.market_direction({"zhvi": mid})["direction"] == "rising"
    assert facts.market_direction({"zhvi": mid, "zhvi_tier": top})["direction"] == "falling"


def _old_file(**kw):
    """Four old houses of the right size (two cheap, two dear) and three newer dearer ones, all picked."""
    doc = _estate()
    doc["market"] = {"zhvi": _zhvi([0.0] * 14)}
    old = _old_estates(4)
    for c, p in zip(old, (1900000, 2100000, 3700000, 3800000)):
        c["sale_price"] = p
    new = [_comp("%d Newer Ct" % i, 4600000, 60, sqft=8100, year_built=1998) for i in range(3)]
    doc["comps"] = old + new
    for c in doc["comps"]:
        c["in_pool"] = c["ai_pick"] = True
    doc["profile"] = kw.get("profile") or {}
    return doc, old, new


def _asis(rows, value):
    return {"checked": CHECKED, "grid": rows, "as_is_opinion": value, "as_is_low": value * 0.9, "as_is_high": value * 1.1}






def test_the_houses_own_earlier_sale_is_a_line_of_the_grid():
    doc, old, new = _old_file(profile={"sale_history": [{"date": _ago(300), "price": 2500000.0, "arms_length": True}]})
    assert facts.check_review(doc, _asis([_row(c, 25) for c in old], 2875000), as_is=True)["problems"] == []      # the weights are the AI's to judge
    own = facts.own_sale_comp(doc, as_is=True)
    rows = [_row(c, 12.5) for c in old] + [_row(own, 50)]
    assert facts.check_review(doc, _asis(rows, 2687500), as_is=True)["problems"] == []
    assert facts.own_sale_comp(dict(doc, mode="arv"), as_is=False) is None       # an ARV is another house: after the work


# ------------------------------------------------ homes for sale: the review
def test_what_the_market_says_about_a_home_for_sale():
    def row(status, dom):
        return facts.listing_row(_comp("x", 500000, basis="listed", dom=dom, raw={"mls_status": status}), {}, district_id=PG["id"])["what_the_market_says"]
    assert "have not paid this price" in row("Active", 200) and "not answered yet" in row("Active", 10)
    assert "did not pay" in row("Taken off unsold", 150) and "the price agreed is not public yet" in row("Pending", 150)
    c = _comp("x", 500000, basis="listed", dom=120, raw={"mls_status": "Active"})
    c["evidence"] = {"mls_events": [{"date": _ago(10), "status": "Active", "price": 500000}, {"date": _ago(120), "status": "Active", "price": 600000}, {"date": _ago(900), "status": "Closed", "price": 2500}], "estimated_value": 520000}
    r = facts.listing_row(c, {}, district_id=None)
    assert r["asked_at_first"] == 600000 and len(r["price_history"]) == 2                       # the old monthly rent is not a price


def test_homes_for_sale_come_from_the_same_district_and_never_enter_the_grid(monkeypatch):
    monkeypatch.setattr(pipeline.cfg, "REALESTATEAPI_KEY", "x")
    mine = [_comp("%d Sale Ln" % i, 500000 + i, 1, basis="listed", dom=100 + i, raw={"mls_status": "Active"}) for i in range(4)]
    other = [_comp("9 Far Ln", 900000, 1, basis="listed", dom=5, district=MOCO, raw={"mls_status": "Active"})]
    monkeypatch.setattr(feeds, "reapi_listings", lambda *a, **kw: mine + other)
    doc = _doc([_comp("%d A St" % i, 300000, 30 + i) for i in range(7)], settings={"use_reapi": True})
    pipeline._candidates(doc, size=5, radius=1.0, months=12)
    file = json.loads(analyst._file_for_model(doc))
    assert {h["address"] for h in file["homes_for_sale"]["homes"]} == {c["address"] for c in mine} and file["homes_for_sale"]["summary"]["refused_by_the_market"] == 4
    assert all("Sale Ln" not in c["address"] for c in file["comps"])
    a = _answer([_row(mine[0], 100)], 500000)
    assert any("not a sold home" in p for p in facts.check_review(doc, a, as_is=False)["problems"])




def test_in_a_falling_market_an_old_price_must_come_down():
    """His example: sold at $100,000, the market has fallen since, so it counts for less than $100,000."""
    comps = [_comp("%d A St" % i, 100000, 240) for i in range(3)]
    doc = _doc(comps, market={"zhvi": _zhvi([-1.0] * 14)})
    flat = facts.check_review(doc, _answer([_row(c, 33.3) for c in comps], 100000), as_is=False)["problems"]
    assert sum("homes here lost" in p for p in flat) == 3
    down = facts.check_review(doc, _answer([_row(c, 33.3, time_adjustment=-7500) for c in comps], 92500), as_is=False)["problems"]
    assert not any("homes here lost" in p for p in down)




def test_the_houses_own_listing_is_shown():
    doc = _doc([_comp("1 A St", 300000)], profile={"estimated_value": 400000, "mls": {"status": "Active", "listing_price": 420000, "dom": 200, "history": []}})
    assert facts.own_listing(doc)["days_on_market"] == 200
    doc["profile"]["mls"]["listing_price"] = 2500                                                  # a rent
    assert facts.own_listing(doc) is None


def test_the_house_next_door_is_always_among_the_choices():
    """531 5th St: the live system's best evidence was the sale next door. A wider search must add to the nearest sales, not replace them."""
    door = _comp("7830 Michele Dr", 735000, 100, sqft=1600, lat=38.9301, lon=-76.8901)                 # 36% larger, so not "alike in size"
    alike = [_comp("%d Far St" % i, 600000, 200, sqft=1180, lat=38.945, lon=-76.91) for i in range(7)]
    pool = pipeline._candidates(_doc([door] + alike), size=5, radius=1.5, months=12)["pool"]
    assert door["address"] in {c["address"] for c in pool}


def test_a_contract_price_is_not_read_as_the_sale_price():
    c = _comp("x", 699000, basis="listed", dom=20, raw={"mls_status": "Pending"})
    says = facts.listing_row(c, {}, district_id=None, sold_pct=103)["what_the_market_says"]
    assert "not public yet" in says and "about 103% of asking" in says


def test_a_rising_market_leaves_the_pace_to_the_analyst():
    comps = [_comp("%d A St" % i, 300000, 200) for i in range(3)]
    doc = _doc(comps, market={"zhvi": _zhvi([0.8] * 14)})
    assert facts.check_review(doc, _answer([_row(c, 33.3, time_adjustment=5000) for c in comps], 305000), as_is=False)["problems"] == []


def test_a_search_that_failed_is_said_and_not_hidden(monkeypatch):
    monkeypatch.setattr(pipeline.cfg, "REALESTATEAPI_KEY", "x")

    def empty(*a, **kw):
        raise RuntimeError("RealEstateAPI 402: Insufficient wallet balance")
    monkeypatch.setattr(feeds, "reapi_similar", empty)
    monkeypatch.setattr(feeds, "reapi_listings", empty)
    got = pipeline._candidates(_doc([_comp("1 A St", 300000)], settings={"use_reapi": True}), size=5, radius=1.0, months=12)
    assert got["kind"] == "sold" and "wallet" in got["trouble"][0]


# ------------------------------------------------------ the appraiser's eye
def test_a_relisting_does_not_reset_the_days_on_market():
    """844 50th Pl NE: the feed said 18 days, the house was first listed 86 days before."""
    assert facts.days_unsold(18, _ago(86), [{"date": _ago(86), "status": "Active"}], "Active") == 86
    assert facts.days_unsold(18, _ago(18), [{"date": _ago(18), "status": "Active"}, {"date": _ago(60), "status": "Withdrawn"}, {"date": _ago(90), "status": "Active"}], "Active") == 90
    assert facts.days_unsold(18, _ago(18), [{"date": _ago(400), "status": "Active"}], "Active") == 18            # an attempt of last year is another attempt
    assert facts.days_unsold(18, _ago(18), [{"date": _ago(50), "status": "Closed"}, {"date": _ago(80), "status": "Active"}], "Active") == 18       # sold in between
    assert facts.days_unsold(27, _ago(90), [], "Pending") == 27                                                   # the count stopped at the contract
    assert facts.days_unsold(None, None, [], "Active") is None


def _with_listings(asks, days=150, **kw):
    sold = [_comp("%d A St" % i, 400000, 30) for i in range(3)]
    sale = [dict(_comp("%d Sale Ln" % i, a, 1, basis="listed", dom=days, raw={"mls_status": "Active"}), in_review=True) for i, a in enumerate(asks)]
    doc = _doc(sold + sale, mode="as_is", market={"zhvi": _zhvi([0.0] * 14)}, **kw)
    doc["as_is"] = {"condition": "C4", "condition_stated": True}
    return doc, [_row(c, 33.3) for c in sold]


def test_two_similar_homes_unsold_for_less_cap_the_value():
    doc, rows = _with_listings([370000, 350000, 180000])
    out = facts.check_review(doc, _asis(rows, 390000), as_is=True)["problems"]
    assert any("2 homes like this one stand unsold for less" in p and "180,000" not in p for p in out)            # the shell at $180,000 is another kind of house
    one, rows1 = _with_listings([370000])
    assert not any("stand unsold" in p for p in facts.check_review(one, _asis(rows1, 390000), as_is=True)["problems"])
    why = dict(_asis(rows, 390000), listing_review={"homes_reviewed": 3, "what_they_show": "x", "why_this_house_is_worth_more_than_the_unsold_ones": "The photos on file show a 2026 kitchen and baths; those two are unrenovated."})
    assert not any("stand unsold" in p for p in facts.check_review(doc, why, as_is=True)["problems"])
    fresh, rows2 = _with_listings([370000, 350000], days=10)
    assert not any("stand unsold" in p for p in facts.check_review(fresh, _asis(rows2, 390000), as_is=True)["problems"])


def test_a_house_unsold_too_long_is_worth_less_than_its_own_price():
    prof = {"estimated_value": 400000, "mls": {"status": "Active", "listing_price": 390000, "dom": 18, "listing_date": _ago(100), "history": []}}
    doc, rows = _with_listings([], profile=prof)
    assert facts.own_listing(doc)["days_on_market"] == 100
    assert any("This house itself has stood unsold" in p for p in facts.check_review(doc, _asis(rows, 388000), as_is=True)["problems"])
    assert not any("This house itself has stood" in p for p in facts.check_review(doc, _asis(rows, 370000), as_is=True)["problems"])


def test_no_point_of_the_checklist_can_be_skipped():
    doc, rows = _with_listings([])
    a = _asis(rows, 400000)
    a["checked"] = [x for x in CHECKED if x["item"] not in ("flood_taxes_hoa", "own_listing")]
    (p,) = facts.check_review(doc, a, as_is=True)["problems"]
    assert "own_listing, flood_taxes_hoa" in p


def test_a_rare_house_is_named():
    doc = _estate()
    assert facts.rarity(doc)["rare"] and "similar size" in facts.rarity(doc)["why"][0]
    assert not facts.rarity(_doc([_comp("%d A St" % i, 300000) for i in range(6)]))["rare"]


def test_an_older_sale_of_the_house_still_counts_as_a_check():
    doc, old, new = _old_file(profile={"sale_history": [{"date": _ago(3900), "price": 2400000.0, "arms_length": True}]})
    doc["market"]["zhvi"]["history_long"] = [{"date": _ago(4000 - 30 * i), "value": 1000 + i * 5} for i in range(134)]
    own = facts.own_sale_comp(doc, as_is=True)
    assert own and own["price_at_todays_market"] > 3000000


def test_the_open_loans_reach_the_ai():
    doc = _doc([_comp("1 A St", 300000)], profile={"facts": {}, "mortgages": [{"lender": "X", "amount": 2320000, "recorded": _ago(60)}], "owner": {"corporate": True}})
    assert "2320000" in analyst._file_for_model(doc)


def test_a_notice_from_the_last_owner_is_marked_as_such():
    prof = {"sale_history": [{"date": "2025-05-20", "price": 215000}], "flags": {"foreclosureInfo": [
        {"documentType": "Notice of Foreclosure Sale", "recordingDate": "2025-04-29T00:00:00.000Z", "auctionDate": "2025-05-13T00:00:00.000Z", "active": False, "lenderName": "X"},
        {"documentType": "LisPendens", "recordingDate": "2026-02-01T00:00:00.000Z", "active": True}]}}
    old, new = facts.notices(prof)
    assert old["from_before_the_present_owner"] and old["recorded"] == "2025-04-29" and not new["from_before_the_present_owner"]
    assert facts.notices({}) == []


# ------------------------------------------- kind of house, lot, one size (2026-12-18)
def test_the_kind_of_house_is_read_from_the_feeds_words():
    assert facts.kind_from("Single Family Residence") == "detached" and facts.kind_from("Townhouse") == "attached" and facts.kind_from("Row House") == "attached"
    assert facts.kind_from("semi-detached") == "attached" and facts.kind_from(None, "townhouse") == "attached" and facts.kind_from("Condominium") is None
    doc = _doc([], profile={"facts": {"property_use": "Row House"}}, records={"source": "rentcast", "property_type": "single_family"})
    assert facts.kind_of(doc) == "attached"                                                        # the county's property use comes before RentCast's type


def test_homes_of_the_other_kind_come_last_and_are_told_to_the_ai():
    town = [_comp("%d Row St" % n, 300000, house_kind="attached", sqft=1180) for n in range(1, 7)]
    det = [_comp("%d Oak St" % n, 340000, house_kind="detached", sqft=1250, distance_mi=0.8) for n in range(1, 5)]
    doc = _doc(town + det)
    doc["subject"]["house_kind"] = "detached"
    got = facts.alike_pool(doc["subject"], doc["comps"], district_id=PG["id"], limit=12)
    assert [c["house_kind"] for c in got["pool"][:4]] == ["detached"] * 4 and got["alike"] == 4       # four of its own kind first, though the row houses are nearer in size
    doc["subject"]["house_kind"] = None
    assert facts.alike_pool(doc["subject"], doc["comps"], district_id=PG["id"], limit=12)["alike"] == 10      # kind not known: as before
    doc["subject"]["house_kind"] = "detached"
    pipeline.recompute(doc)
    file = json.loads(analyst._file_for_model(doc))
    assert file["kind_of_house"] == "detached" and {r["same_kind_as_the_house"] for r in file["comps"]} == {True, False}


def test_most_of_the_weight_on_the_other_kind_is_sent_back():
    town = [_comp("%d Row St" % n, 300000, house_kind="attached") for n in range(1, 4)]
    det = [_comp("%d Oak St" % n, 300000, house_kind="detached") for n in range(1, 4)]
    doc = _doc(town + det)
    doc["subject"]["house_kind"] = "detached"
    for c in doc["comps"]:
        c["in_pool"] = True
    pipeline.recompute(doc)
    doc["market"] = {"zhvi": _zhvi([0.0] * 14)}
    ans = {"checked": CHECKED, "grid": [_row(c, 25) for c in town] + [_row(det[0], 25)], "arv_opinion": 300000, "arv_low": 280000, "arv_high": 320000}
    assert any("of its own kind" in p for p in facts.check_review(doc, ans, as_is=False)["problems"])
    ans["grid"] = [_row(c, 30) for c in det] + [_row(town[0], 10)]
    assert not any("of its own kind" in p for p in facts.check_review(doc, ans, as_is=False)["problems"])


def test_a_much_larger_lot_is_shown_with_the_assessors_land_rate():
    comps = [_comp("%d Oak St" % n, 1250000, house_kind="detached", lot_sqft=15000, raw={"assessed_land": 600000.0}) for n in range(1, 5)]
    doc = _doc(comps)
    doc["subject"].update({"house_kind": "detached", "lot_sqft": 22500})
    for c in doc["comps"]:
        c["in_pool"] = True
    pipeline.recompute(doc)
    land = facts.land(doc)
    assert land["house_lot_is_pct"].startswith("+50%") and land["assessor_land_value_per_sqft_here"] == 40.0 and land["the_difference_in_land_at_the_assessors_rate"] == 300000
    file = json.loads(analyst._file_for_model(doc))
    assert file["land"]["what_it_means"] and file["comps"][0]["lot_against_the_house_pct"] == -33
    doc["subject"]["house_kind"] = "attached"                                                      # a row house is not valued on its lot
    assert facts.land(doc) is None and "lot_against_the_house_pct" not in json.loads(analyst._file_for_model(doc))["comps"][0]


def test_one_size_above_grade_is_settled_before_the_search():
    base = dict(subject_input={"address": "x"}, records={"source": "rentcast", "sqft": 2097}, profile={"facts": {"sqft": 1478.0}})
    doc = _doc([], **copy.deepcopy(base))
    doc["subject"].update({"sqft": 2097, "sqft_below_total": 619.0})
    got = facts.settle_size(doc)
    assert doc["subject"]["sqft"] == 1478.0 and "1,478 above grade plus 619 below" in got["why"] and json.loads(analyst._file_for_model(doc))["size_settled"]["above_grade_sqft"] == 1478.0
    doc = _doc([], **copy.deepcopy(base))
    doc["subject_input"]["sqft"] = 2097                                                            # typed by the person: never changed
    doc["subject"]["sqft"] = 2097
    assert facts.settle_size(doc) is None and doc["subject"]["sqft"] == 2097
    doc = _doc([], subject_input={"address": "x"}, records={"source": "rentcast", "sqft": 1500}, profile={"facts": {"sqft": 1478.0}})
    assert facts.settle_size(doc) is None                                                          # the feeds agree


def test_a_comp_with_no_recorded_kind_is_told_apart_by_its_lot():
    assert facts.comp_kind(_comp("1 Row St", 300000, lot_sqft=1100)) == "attached" and facts.comp_kind(_comp("1 Oak St", 300000, lot_sqft=6500)) == "detached"
    assert facts.comp_kind(_comp("1 Mid St", 300000, lot_sqft=3000)) is None and facts.comp_kind(_comp("2 Oak St", 300000, lot_sqft=1100, house_kind="detached")) == "detached"


def test_a_purchase_before_the_renovation_cannot_carry_weight():
    comps = [_comp("%d Oak St" % n, 350000) for n in range(1, 5)]
    doc = _doc(comps, mode="as_is", profile={"sale_history": [{"date": _ago(380), "price": 137850.0, "arms_length": True}]})
    doc["subject"]["condition_current"] = "C2"
    for c in doc["comps"]:
        c["in_pool"] = True
    pipeline.recompute(doc)
    doc["market"] = {"zhvi": _zhvi([0.0] * 14)}
    own = facts.own_sale_comp(doc, as_is=True)
    ans = {"checked": CHECKED, "grid": [_row(c, 20) for c in comps] + [_row(own, 20)], "as_is_opinion": 320000, "as_is_low": 300000, "as_is_high": 340000}
    assert any("before the work" in p for p in facts.check_review(doc, ans, as_is=True)["problems"])
    ans["grid"] = [_row(c, 24) for c in comps] + [_row(own, 4)]
    assert not any("before the work" in p for p in facts.check_review(doc, ans, as_is=True)["problems"])               # 4% is a mention, not weight
    doc["subject"]["condition_current"] = "C4"                                                     # not renovated: its own sale is evidence, as before
    ans["grid"] = [_row(c, 20) for c in comps] + [_row(own, 20)]
    assert not any("before the work" in p for p in facts.check_review(doc, ans, as_is=True)["problems"])
