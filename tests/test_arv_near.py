"""A row house is searched nearer first, and an address with a quadrant keeps to its own side of the line (2026-12-24)."""
from mangotree.arv import analyst, facts, feeds, pipeline

from test_arv_facts import PG, _comp, _doc, _no_network      # noqa: F401  (the fixture keeps every test off the network)

DC = {"id": "1100030", "name": "District of Columbia Public Schools"}


def _row_doc(comps, address="2617 3rd St NE, Washington, DC 20002", **kw):
    doc = _doc(comps, **kw)
    doc["geocode"].update(formatted=address, school_district=DC)
    doc["subject"].update(address=address, house_kind="attached", lot_sqft=1300)
    return doc


def _row(addr, miles, **kw):
    return _comp(addr, 600000, district=DC, distance_mi=miles, house_kind="attached", lot_sqft=1200, **kw)


def test_what_a_row_house_is():
    assert facts.row_house({"house_kind": "attached", "lot_sqft": 4500})                 # its record says so, whatever the lot
    assert facts.row_house({"house_kind": None, "lot_sqft": 1768})                       # the record is silent: a lot as small as a row house's
    assert not facts.row_house({"house_kind": "detached", "lot_sqft": 1500})
    assert not facts.row_house({"house_kind": None, "lot_sqft": 6000}) and not facts.row_house({"house_kind": None})
    assert not facts.row_house({"property_type": "condo", "lot_sqft": 900})


def test_the_quadrant_is_read_from_the_address():
    assert facts.quadrant("2617 3Rd St NE, Washington, DC 20002") == "NE" and facts.quadrant("36 Randolph Pl Nw, Washington, DC 20001") == "NW"
    assert facts.quadrant("500 SW 5th Ave, Portland, OR") == "SW"
    assert facts.quadrant("131 S East Ave, Baltimore, MD 21224") is None and facts.quadrant("7828 Michele Dr, Landover, MD 20785") is None
    assert facts.quadrant("12 Ne Rd, Somewhere, SE 12345") == "NE"                       # only the street line is read
    assert facts.quadrant(None) is None


def test_a_row_house_stops_at_half_a_mile_when_enough_sold_there():
    inside = [_row("%d Girard St NE" % n, 0.4) for n in range(1, 8)]
    outside = [_row("%d Far St NE" % n, 0.85) for n in range(1, 8)]
    doc = _row_doc(inside + outside)
    got = pipeline._candidates(doc, size=5, radius=1.0, months=12)
    assert doc["search_used"] == {"radius_mi": 0.5, "months": 12} and got["nearer_first"]
    assert {c["address"] for c in got["pool"]} == {c["address"] for c in inside}
    far = next(c for c in doc["comps"] if c["address"] == "1 Far St NE")
    assert "0.85 miles away" in far["ai_reason"] and far["ai_pick"] is False


def test_a_third_of_a_mile_is_enough_only_when_it_nearly_fills_the_list():
    doc = _row_doc([_row("%d Near St NE" % n, 0.2) for n in range(1, 11)] + [_row("%d Mid St NE" % n, 0.45) for n in range(1, 4)])
    pipeline._candidates(doc, size=5, radius=1.0, months=12)
    assert doc["search_used"]["radius_mi"] == 0.33
    doc = _row_doc([_row("%d Near St NE" % n, 0.2) for n in range(1, 8)] + [_row("%d Mid St NE" % n, 0.45) for n in range(1, 4)])
    pipeline._candidates(doc, size=5, radius=1.0, months=12)
    assert doc["search_used"]["radius_mi"] == 0.5                                        # seven within a third of a mile: half a mile is looked at as well


def test_too_few_nearby_and_the_search_is_the_usual_mile():
    doc = _row_doc([_row("%d Near St NE" % n, 0.4) for n in range(1, 4)] + [_row("%d Far St NE" % n, 0.9) for n in range(1, 6)])
    got = pipeline._candidates(doc, size=5, radius=1.0, months=12)
    assert doc["search_used"] == {"radius_mi": 1.0, "months": 12} and len(got["pool"]) == 8


def test_a_detached_house_is_searched_as_before():
    doc = _doc([_comp("%d Oak St" % n, 400000, distance_mi=0.4) for n in range(1, 8)] + [_comp("%d Elm St" % n, 400000, distance_mi=0.9) for n in range(1, 4)])
    doc["subject"]["house_kind"] = "detached"
    got = pipeline._candidates(doc, size=5, radius=1.0, months=12)
    assert doc["search_used"] == {"radius_mi": 1.0, "months": 12} and len(got["pool"]) == 10 and not got["nearer_first"] and got["quadrant"] is None


def test_the_near_ring_asks_the_feed_for_the_homes_alike(monkeypatch):
    asked = []

    def similar(lat, lon, subj, *, radius_mi, months, size_band=0.2, limit=40, count_only=False):
        asked.append((radius_mi, count_only))
        if count_only:
            return {0.33: 4, 0.5: 9}[radius_mi]
        return [_row("%d Found St NE" % n, 0.42) for n in range(1, 10)]
    monkeypatch.setattr(feeds, "reapi_similar", similar)
    monkeypatch.setattr(pipeline.cfg, "REALESTATEAPI_KEY", "k")
    doc = _row_doc([_row("1 Near St NE", 0.2)], settings={"use_reapi": True})
    got = pipeline._candidates(doc, size=5, radius=1.0, months=12)
    assert asked == [(0.33, True), (0.5, True), (0.5, False)]                             # a thin count is free and nothing is bought for it
    assert doc["search_used"]["radius_mi"] == 0.5 and got["searched"] == 9 and len(got["pool"]) == 10


def test_the_houses_own_side_of_the_line_comes_first():
    mine = [_row("%d Girard St NE" % n, 0.3) for n in range(1, 7)]
    across = [_row("%d Randolph Pl NW" % n, 0.1) for n in range(1, 7)]                   # nearer, and across North Capitol St
    doc = _row_doc(across + mine)
    got = pipeline._candidates(doc, size=5, radius=1.0, months=12)
    assert doc["search_used"]["radius_mi"] == 0.5 and got["quadrant"] == "NE" and got["alike_on_its_side"] == 6
    assert {facts.quadrant(c["address"]) for c in got["pool"]} == {"NE"}
    out = next(c for c in doc["comps"] if c["address"] == "1 Randolph Pl NW")
    assert out["ai_reason"].startswith("in NW, across the line from the house in NE")


def test_a_home_across_the_line_is_taken_when_its_own_side_has_too_few():
    mine = [_row("%d Constitution Ave NE" % n, 0.3) for n in range(1, 3)]
    across = [_row("%d Independence Ave SE" % n, 0.4) for n in range(1, 7)]              # Capitol Hill: the same streets on both sides
    doc = _row_doc(mine + across, address="154 11th St NE, Washington, DC 20002")
    got = pipeline._candidates(doc, size=5, radius=1.0, months=12)
    assert doc["search_used"]["radius_mi"] == 1.0                                        # the near rings ask for homes on its own side
    assert [facts.quadrant(c["address"]) for c in got["pool"]] == ["NE"] * 2 + ["SE"] * 6


def test_an_address_without_a_quadrant_is_ordered_as_before():
    comps = [_comp("%d Oak St" % n, 400000, distance_mi=0.1 * n) for n in range(1, 9)]
    s = _doc(comps)["subject"]
    a = facts.alike_pool(s, comps, district_id=PG["id"], limit=12)
    assert a["alike"] == a["alike_near"] == 8 and a["enough"] == a["enough_near"]
    assert facts.unlikeness(s, comps[0]) == facts.unlikeness(dict(s, quadrant=None), comps[0])


def test_the_ai_is_told_the_side_only_where_there_is_a_line():
    c = _row("1 Randolph Pl NW", 0.5)
    told = analyst._comp_facts(c, district_id=DC["id"], zhvi=None, quadrant="NE")
    assert told["quadrant_of_the_city"] == "NW" and told["same_quadrant_as_the_house"] is False
    assert "same_quadrant_as_the_house" not in analyst._comp_facts(c, district_id=DC["id"], zhvi=None)
    assert "same_quadrant_as_the_house" not in analyst._comp_facts(_comp("1 Oak St", 400000), district_id=PG["id"], zhvi=None, quadrant="NE")


def test_the_feeds_neighbourhood_name_is_kept_on_the_comp(monkeypatch):
    monkeypatch.undo()
    monkeypatch.setattr(feeds, "_reapi", lambda path, body: {"data": {"propertyInfo": {}, "neighborhood": {"name": "Eckington", "type": "neighborhood"}, "saleHistory": [], "mlsHistory": []}})
    c = _row("1 Girard St NE", 0.3)
    feeds.reapi_evidence(c)
    assert c["neighborhood"] == "Eckington"
