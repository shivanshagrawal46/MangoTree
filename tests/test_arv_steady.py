"""A file keeps its value until something in it changes (2026-12-22, 7911
Springway Rd: $670,000, then $610,000 after a bath and a bigger budget were
added, then $685,000 on the same inputs). No network and no model call."""
from __future__ import annotations

import copy
import json
from datetime import datetime, timedelta, timezone

import pytest

from mangotree.arv import analyst, facts, pipeline, steady
from tests.test_arv_facts import CHECKED, _answer, _comp, _doc, _no_network, _row  # noqa: F401  (the fixture keeps every test off the network)

RATES = [{"feature": f, "amount": a, "why": "from the sold homes"} for f, a in
         (("full_bath", 15000), ("half_bath", 7500), ("bedroom", 10000), ("above_grade_sqft", 140), ("below_grade_finished_sqft", 45), ("garage_space", 8000),
          ("condition_one_step_better", 40000), ("condition_one_step_worse", 35000))]


def _file(value=670000, as_is=550000):
    """A file as it stands after its first review."""
    comps = [_comp("%d A St" % i, 670000, ai_pick=True, selected=True) for i in range(3)]
    doc = _doc(comps, rehab={"mode": "tier", "scope": "cosmetic", "level": "mid"})
    doc["subject"].update({"baths_full": 2, "baths_half": 1, "condition_after": "C3"})
    pipeline.recompute(doc)
    an = _answer([_row(c, w) for c, w in zip(comps, (50, 30, 20))], value, as_is_opinion=as_is, as_is_low=as_is * 0.93, as_is_high=as_is * 1.07, as_is_basis="the sold homes brought down", rates=RATES)
    an["at"], an["inputs"] = "2026-12-21T16:17:30+00:00", steady.inputs(doc)
    doc["analysis"] = an
    return doc, comps


def _next(comps, value, **kw):
    return _answer([_row(c, w, other_adjustment=value - c["sale_price"]) for c, w in zip(comps, (50, 30, 20))], value, as_is_opinion=kw.pop("as_is", 550000), as_is_low=510000, as_is_high=590000,
                   as_is_basis="looked again", rates=RATES, **kw)


def test_a_first_review_is_given_no_previous_review_and_is_checked_against_nothing():
    comps = [_comp("%d A St" % i, 300000) for i in range(3)]
    doc = _doc(comps)
    assert steady.previous(doc) is None and steady.problems(doc, _answer([], 300000)) == []
    assert "previous_review" not in json.loads(analyst._file_for_model(doc))


def test_nothing_changed_and_the_value_moved_goes_back():
    doc, comps = _file()
    assert steady.kind(steady.changes(doc["analysis"]["inputs"], steady.inputs(doc))) == "none"
    p = steady.problems(doc, _next(comps, 610000))
    assert len(p) == 1 and "Nothing in the file changed" in p[0] and "$670,000" in p[0] and "$610,000" in p[0]
    assert steady.problems(doc, _next(comps, 672000)) == []                                            # the same value, to rounding
    named = _next(comps, 640000, change_since_previous="13 Barrow Ct, larger and newer, was withdrawn unsold at $625,000 and I had not weighed it.")
    assert steady.problems(doc, named) == []                                                           # a fact it names is its right to act on
    assert steady.problems(doc, _next(comps, 640000, change_since_previous="No change")) != []


def test_only_the_budget_changed_and_the_arv_stays():
    doc, comps = _file()
    doc["rehab"] = {"mode": "tier", "scope": "moderate", "level": "mid"}
    pipeline.recompute(doc)
    ch = steady.changes(doc["analysis"]["inputs"], steady.inputs(doc))
    assert steady.kind(ch) == "budget" and ch[0]["what"] == "rehab budget"
    p = steady.problems(doc, _next(comps, 690000, change_since_previous="The bigger budget buys a better house, so I raised it by $20,000."))
    assert len(p) == 1 and "Only the rehab budget changed" in p[0] and "keep $670,000" in p[0]
    assert steady.problems(doc, _next(comps, 670000)) == []
    told = steady.previous(doc)
    assert told["arv_opinion"] == 670000 and "Only the budget changed" in told["what_this_means"] and told["what_changed_since"][0].startswith("rehab budget: $")


def test_the_house_gained_a_bath_and_the_value_cannot_fall():
    doc, comps = _file()
    doc["subject"] = pipeline.merge_subject(doc["subject"], {"baths_full_after": 3})
    pipeline.recompute(doc)
    ch = steady.changes(doc["analysis"]["inputs"], steady.inputs(doc))
    assert steady.kind(ch) == "plan" and [c["gain"] for c in ch] == [1] and steady._line(ch[0]) == "full baths after the work: 2 -> 3"
    p = steady.problems(doc, _next(comps, 610000, change_since_previous="A withdrawn listing caps the value."))
    assert len(p) == 1 and "gained" in p[0] and "cannot be lower" in p[0]
    assert steady.problems(doc, _next(comps, 685000)) == [] and steady.problems(doc, _next(comps, 670000)) == []
    # a house that lost a bath cannot rise
    doc["subject"] = pipeline.merge_subject(doc["subject"], {"baths_full_after": 1})
    assert "cannot be higher" in steady.problems(doc, _next(comps, 700000))[0]


def test_new_facts_leave_the_ai_free():
    doc, comps = _file()
    doc["subject"]["condition_current"] = "C5"                             # the house as it stands changed
    assert steady.kind(steady.changes(doc["analysis"]["inputs"], steady.inputs(doc))) == "new_facts"
    assert steady.problems(doc, _next(comps, 600000)) == []
    doc, comps = _file()
    doc["comps"].append(_comp("9 B St", 640000, ai_pick=True, selected=True))   # another sold home came in
    assert steady.kind(steady.changes(doc["analysis"]["inputs"], steady.inputs(doc))) == "new_facts"
    doc, comps = _file()
    doc["answers"] = [{"question": "Roof?", "answer": "Leaking"}]         # the person told it something
    assert steady.kind(steady.changes(doc["analysis"]["inputs"], steady.inputs(doc))) == "new_facts"


def test_the_as_is_value_of_an_arv_file_stays_while_the_house_is_the_same():
    doc, comps = _file()
    doc["subject"] = pipeline.merge_subject(doc["subject"], {"baths_full_after": 3})
    out = _next(comps, 685000, as_is=520000)
    assert steady.hold_as_is(doc, out) and out["as_is_opinion"] == 550000 and out["as_is_given_this_time"] == 520000 and "stays" in out["as_is_held"]
    doc["subject"]["condition_current"] = "C5"
    free = _next(comps, 685000, as_is=480000)
    assert not steady.hold_as_is(doc, free) and free["as_is_opinion"] == 480000


def test_a_review_that_breaks_the_rule_is_sent_back_and_the_result_is_remembered(monkeypatch):
    doc, comps = _file()
    doc["subject"] = pipeline.merge_subject(doc["subject"], {"baths_full_after": 3})
    pipeline.recompute(doc)
    calls = []

    def fake(**kw):
        calls.append(kw)
        return copy.deepcopy(_next(comps, 610000 if len(calls) == 1 else 685000, as_is=530000, change_since_previous="One more full bath, $15,000."))
    monkeypatch.setattr(analyst, "_structured", fake)
    out = analyst.analyze(doc)
    assert len(calls) == 2 and "cannot be lower than before" in calls[1]["user"]
    sent = json.loads(calls[0]["user"].split("FILE:\n", 1)[1].split("\n\nNotes:")[0])
    assert sent["previous_review"]["arv_opinion"] == 670000 and sent["previous_review"]["what_changed_since"] == ["full baths after the work: 2 -> 3"]
    assert out["arv_opinion"] == 685000 and out["as_is_opinion"] == 550000 and out["grid_check"]["sent_back"]
    assert out["inputs"]["finished"]["baths_full"] == 3
    out["at"] = "2026-12-21T16:47:03+00:00"
    doc["analysis"] = out
    steady.remember(doc, stages=["analyst"])
    assert [r["arv_opinion"] for r in doc["runs"]] == [685000] and doc["runs"][0]["sent_back"] and doc["runs"][0]["as_is_held"]


def test_a_what_if_is_worked_out_from_the_ais_own_rates():
    doc, _ = _file()
    w = steady.what_if(doc, {"baths_full": 3})
    assert w["ok"] and w["value"] == 685000 and w["change"] == 15000 and not w["needs_review"] and w["lines"][0]["feature"] == "full_bath"
    assert steady.what_if(doc, {"baths_full": 3})["value"] == w["value"]                      # the same answer every time
    assert steady.what_if(doc, {"baths_full": 1})["value"] == 655000
    both = steady.what_if(doc, {"baths_full": 3, "beds": 4, "condition": "C2"})
    assert both["change"] == 15000 + 10000 + 40000 and not both["needs_review"]
    assert steady.what_if(doc, {"condition": "C4"})["change"] == -35000
    assert steady.what_if(doc, {"sqft": 1176 + 800})["needs_review"]                          # a large addition goes to the AI
    assert steady.what_if(doc, {"condition": "C1"})["needs_review"]
    assert steady.what_if(doc, {})["change"] == 0
    bare, _ = _file()
    bare["analysis"].pop("rates")
    assert steady.what_if(bare, {"baths_full": 3})["needs_review"]
    assert not steady.what_if({"subject": {}}, {"baths_full": 3})["ok"]


def test_new_comps_are_collected_only_when_the_house_changed_they_are_old_or_asked_for():
    doc, _ = _file()
    now = datetime(2026, 12, 22, tzinfo=timezone.utc)
    doc["comps_for"] = {"at": (now - timedelta(days=1)).isoformat(), "house": {k: doc["subject"].get(k) for k in steady.HOUSE}}
    kept = steady.stages_for(doc, ["comps", "analyst"], today=now)
    assert kept["stages"] == ["analyst"] and kept["kept_comps"]
    doc["subject"] = pipeline.merge_subject(doc["subject"], {"baths_full_after": 3})              # a change to the plan keeps them too
    assert steady.stages_for(doc, ["comps", "analyst"], today=now)["kept_comps"]
    assert steady.stages_for(doc, ["comps", "analyst"], refresh=True, today=now)["stages"] == ["comps", "analyst"]
    assert steady.stages_for(doc, ["analyst"], today=now)["stages"] == ["analyst"]
    old = copy.deepcopy(doc)
    old["comps_for"]["at"] = (now - timedelta(days=45)).isoformat()
    assert "45 days old" in steady.stages_for(old, ["comps", "analyst"], today=now)["why"]
    moved = copy.deepcopy(doc)
    moved["subject"]["sqft"] = 1500
    assert steady.stages_for(moved, ["comps", "analyst"], today=now)["why"] == "the house as it stands changed"
    first = copy.deepcopy(doc)
    first.pop("analysis")
    assert steady.stages_for(first, ["comps", "analyst"], today=now)["stages"] == ["comps", "analyst"]


def test_the_ai_is_told_the_engine_is_a_reference_and_is_not_asked_whether_it_agrees():
    for text in (analyst.SYSTEM, analyst.SYSTEM_AS_IS):
        assert "plain calculator, kept for reference" in text and "You are the appraiser" in text and "correct by construction" not in text
    assert "agrees_with_engine" not in json.dumps(analyst._ANALYSIS_SCHEMA) + json.dumps(analyst._AS_IS_SCHEMA)
    assert "TWO OR MORE homes like it stand unsold for LESS than your number" in analyst.RULES and "unless the file shows those homes are in worse condition than this house" in analyst.RULES
    assert "in the same condition as the one given" not in analyst.RULES
    assert "ARV minus the rehab budget" not in analyst.SYSTEM and "does not depend on the plan or on the budget" in analyst.SYSTEM
    assert "A bigger rehab budget does not raise the ARV by itself" in analyst.SYSTEM
    assert set(analyst._RATES_SCHEMA["items"]["properties"]["feature"]["enum"]) == set(steady.RATE_FEATURES) and "rates" in analyst._ANALYSIS_SCHEMA["required"]
    assert "rates" not in analyst._AS_IS_SCHEMA["properties"]


def test_each_upgrade_is_priced_one_by_one_and_may_add_nothing():
    doc, comps = _file()
    assert steady.what_if_table(doc) is None                                   # a review that priced no upgrades shows no table
    doc["geocode"]["state"] = "MD"
    doc["analysis"]["upgrades"] = [{"upgrade": "one_more_full_bath", "adds_low": 0, "adds_high": 0, "why": "No sold home like this one has four full baths."},
                                   {"upgrade": "finish_the_basement", "adds_low": 24000, "adds_high": 24000, "why": "$40 a foot below grade."},
                                   {"upgrade": "one_step_better_finish", "adds_low": 25000, "adds_high": 35000, "why": "A full flip reached only $590,000."},
                                   {"upgrade": "one_more_garage_space", "adds_low": 10000, "adds_high": 0, "why": "A guess."}]
    pipeline.recompute(doc)
    t = doc["what_if"]
    by = {u["key"]: u for u in t["upgrades"]}
    assert t["value"] == 670000 and t["ceiling"] == 670000 and t["room"] == 0     # the highest sold home in its grid, adjusted
    assert by["one_more_full_bath"]["adds_high"] == 0 and by["one_more_full_bath"]["back_pct"] == 0 and by["one_more_full_bath"]["cost"] > 20000
    assert by["finish_the_basement"]["label"] == "Finish 600 sq ft of basement" and by["finish_the_basement"]["cost"] >= 24000
    assert by["one_step_better_finish"]["label"] == "A better finish (C2 instead of C3)" and by["one_step_better_finish"]["cost"] > 0
    assert (by["one_more_garage_space"]["adds_low"], by["one_more_garage_space"]["adds_high"]) == (0, 10000)   # low and high put in order
    assert [u["key"] for u in t["upgrades"]] == [k for k in steady.UPGRADES if k in by]                       # the screen's order
    doc["subject"]["sqft_below_total"], doc["subject"]["sqft_below"] = 1100, 200
    assert steady.what_if_table(doc)["upgrades"][0]["label"] == "Finish 900 sq ft of basement"
    doc["mode"] = "as_is"
    assert steady.what_if_table(doc) is None
    # the upgrades are a question of their own, after the review: the review's instructions and reply shape do not carry them
    assert "upgrades" not in analyst._ANALYSIS_SCHEMA["properties"] and "upgrades" not in analyst.SYSTEM and "A rate times a count is wrong here" in analyst.UPGRADES_SYSTEM


def test_an_as_is_file_is_asked_what_it_is_worth_in_another_condition(monkeypatch):
    comps = [_comp("%d A St" % i, 300000) for i in range(3)]
    doc = _doc(comps, mode="as_is")                                          # the house is C4 today
    assert steady.conditions_to_price(doc) == ["C2", "C3", "C5", "C6"] and steady.conditions_to_price(_doc(comps)) == []
    assert analyst.price_conditions(doc) is None                             # no review yet
    doc["analysis"] = {"as_is_opinion": 300000, "as_is_low": 285000, "as_is_high": 315000, "grid": [_row(c, w) for c, w in zip(comps, (50, 30, 20))]}
    calls = []
    monkeypatch.setattr(analyst, "_structured", lambda **kw: calls.append(kw) or {"conditions": [{"condition": "C5", "value_low": 230000, "value_high": 255000, "why": "Sells to an investor."},
                                                                                                 {"condition": "C3", "value_low": 320000, "value_high": 335000, "why": "A St sold at $330,000 updated."},
                                                                                                 {"condition": "C9", "value_low": 1, "value_high": 2, "why": "not asked"}]})
    out = analyst.price_conditions(doc)
    sent = json.loads(calls[0]["user"].split("FILE:\n", 1)[1])
    assert [r["condition"] for r in out["conditions"]] == ["C3", "C5"] and calls[0]["system"][0]["text"] == analyst.CONDITIONS_SYSTEM      # in order; one not asked for is dropped
    assert sent["condition_you_valued_it_at"] == "C4" and sent["your_as_is_value"] == 300000 and sent["conditions_to_price"] == ["C2", "C3", "C5", "C6"]
    assert "conditions" not in analyst.SYSTEM_AS_IS.lower().split("standards you hold")[0] and "if_condition" not in analyst._AS_IS_SCHEMA["properties"]


def test_the_upgrades_are_priced_in_a_question_after_the_review(monkeypatch):
    doc, comps = _file()
    calls = []
    monkeypatch.setattr(analyst, "_structured", lambda **kw: calls.append(kw) or {"upgrades": [{"upgrade": "one_more_full_bath", "adds_low": 0, "adds_high": 0, "why": "None has four."}]})
    out = analyst.price_upgrades(doc)
    sent = json.loads(calls[0]["user"].split("FILE:\n", 1)[1])
    assert out["upgrades"][0]["adds_high"] == 0 and calls[0]["tool_name"] == "upgrades" and calls[0]["system"][0]["text"] == analyst.UPGRADES_SYSTEM
    assert sent["your_after_repair_value"] == 670000 and len(sent["your_grid"]) == 3 and sent["highest_sold_home_as_this_house"] == 670000 and "finish_the_basement" in sent["upgrades_to_price"]
    assert analyst.price_upgrades(_doc(comps, mode="as_is")) is None and analyst.price_upgrades(_doc(comps)) is None       # no ARV file, or no review yet
