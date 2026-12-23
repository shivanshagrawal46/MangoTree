"""A land file (2026-12-23): a vacant lot is valued from sold lots, on its own path; no house rule touches it."""
from mangotree.arv import land, pipeline


def _doc():
    doc = pipeline.new_document(subject={"address": "2407 Burch St, Nashville, TN 37208", "property_type": "land", "lot_sqft": 15000, "zoning": "RS5"},
                                assumptions={}, rehab={}, settings={}, user={"user_id": "u1", "name": "Test"}, mode="as_is")
    doc["land"] = {"homes_allowed": 2, "purchase_price": 135000, "purchase_date": "2019-05-07"}
    doc["comps"] = [dict(comp_id="a", address="1 Lot St", price_basis="closed", sale_price=150000, sale_date="2026-05-01", lot_sqft=7500, included=None),
                    dict(comp_id="b", address="2 Lot St", price_basis="listed", sale_price=140000, listing_price=140000, sale_date="2026-06-01", lot_sqft=7000, dom=200, included=None)]
    return doc


def test_a_vacant_lot_keeps_its_type_and_a_house_stays_a_house():
    assert pipeline.clean_subject({"property_type": "land"})["property_type"] == "land"
    assert pipeline.clean_subject({"property_type": "castle"})["property_type"] == "single_family"
    doc = _doc()
    assert land.is_land(doc)
    assert not land.is_land(dict(doc, mode="arv"))                      # land is an as-is file only
    assert not land.is_land({"mode": "as_is", "subject": {"property_type": "single_family"}})


def test_a_land_file_has_no_value_until_the_review_and_then_stands_on_it():
    doc = pipeline.recompute(_doc())
    assert doc["as_is"]["value"] is None and doc["valuation"]["arv"] is None and doc["underwriting"] is None
    assert doc["valuation"]["land"]["sold_lots"] == 1 and doc["valuation"]["land"]["median_price_per_sqft"] == 20.0
    assert doc["for_sale"]["homes"][0]["asking_price"] == 140000         # the lot for sale shows as asking, not as a sale
    doc["analysis"] = {"as_is_opinion": 270000, "as_is_low": 225000, "as_is_high": 315000}
    pipeline.recompute(doc)
    assert (doc["as_is"]["value"], doc["as_is"]["low"], doc["as_is"]["high"], doc["as_is"]["basis"]) == (270000, 225000, 315000, "analyst")


def test_the_land_grid_is_held_to_its_own_arithmetic():
    doc = _doc()
    line = {"comp_id": "a", "time_adjustment": -2000, "size_adjustment": 0, "zoning_adjustment": 140000, "location_adjustment": 0, "site_adjustment": -12000, "other_adjustment": 0, "adjusted_price": 276000, "weight_pct": 100}
    assert land.check(doc, {"grid": [line], "as_is_opinion": 270000, "as_is_low": 225000, "as_is_high": 315000})["ok"]
    wrong = land.check(doc, {"grid": [dict(line, adjusted_price=300000, weight_pct=60), dict(line, comp_id="b"), dict(line, comp_id="zz")], "as_is_opinion": 400000, "as_is_low": 225000, "as_is_high": 315000})
    said = " | ".join(wrong["problems"])
    assert not wrong["ok"] and "not the adjusted price" in said and "for sale, not a sold lot" in said and "not a lot in the file" in said and "outside its own range" in said
