"""The weekly report in plain sentences (admin, 2026-12-10): the language may change, a fact never. People and figures are made up."""
import copy
from datetime import datetime, timezone

import pytest

from mangotree.brain import polish as po

N = po.Names({"Wes Stone": "owner", "Duwayne Tutt": "contractor", "Rakesh Sir": "CEO", "Manjunath Sir": "checks the work", "Nadia Fowler": "agent", "Eric Moss": "insurance", "Erin Vale": "counsel"},
             {"Wes Stone", "Duwayne Tutt", "Rakesh Sir", "Manjunath Sir", "Eric Moss"})
LEG = po.Legend([{"number": "BILL-12Oak-13316-PO-0002", "title": "General Remodel-7 (Contractor)", "amount": 12_095.29, "created": datetime(2026, 12, 2, tzinfo=timezone.utc)},
                 {"number": "BILL-0013-PO-0004", "title": "PO-0004 - HVAC-2", "amount": 7_000.0, "created": datetime(2026, 12, 8, tzinfo=timezone.utc)}],
                [{"number": "12Oak-0009", "title": "Roof leak repair"}])


def check(note, text, kind="sentence", place="12 Oak St"):
    return po.faults(note, text, refs=list(LEG.refs(note).values()), names=N, place=place, kind=kind)


GOOD = [
    ("No permit on city record; 2–3 Dec log: slab poured.", "No permit appears on the city record, and the log of 2 and 3 December says the slab was poured."),
    ("CO-0009 $625 approved by Wes 30 Nov", "The approved change order for the roof leak repair, for $625, was approved by Wes Stone on 30 November."),
    ("Bill 13316 paid 4 Dec", "The $12,095.29 bill for general remodel work was paid on 4 December."),
    ("HVAC-2 $7,000, due 10 Dec, takes HVAC to $14,000.", "The $7,000 HVAC bill, due on 10 December, takes the HVAC total to $14,000."),
    ("RKB paid $979.85 down; ~$2,286.31 unassigned", "RKB paid a down payment of $979.85, and about $2,286.31 is still unassigned."),
    ("Wes wrote 18:09 EST: two baths, 75% done", "Wes Stone wrote at 6:09 pm EST that the 2 bathrooms are 75 percent done."),
    ("Photos 30 Nov–1 Dec; 21 days left", "The photos are from 30 November and 1 December, and 21 days are left."),
    ("Rotted LVL not replaced", "The rotted laminated support beam has not been replaced."),
    ("Nadia's binder unsent", "The binder from Nadia has not been sent."),
    ("Check bill 13316, $12,095.29, against photos", "Check the $12,095.29 bill for general remodel work against the photos."),      # a comma after the number: still a code
    ("Confirm bill 0013, $7,000, in review", "Confirm the $7,000 HVAC bill, which is in review."),
    ("Signed COs 0009, 0012: approved by Wes 30 Nov", "The two signed change orders were approved by Wes Stone on 30 November."),
    ("Decide on $3,194.76 GE appliance quote", "Decide on the $3,194.76 quote for the GE appliances."),
]


@pytest.mark.parametrize("note, text", GOOD)
def test_a_faithful_sentence_passes(note, text):
    assert check(note, text) == []


@pytest.mark.parametrize("note, text, says", [
    ("Draw of $12,095.29 paid 4 Dec.", "The draw of $12,059.29 was paid on 4 December.", "the amount $12,095.29 is in the note"),            # two digits swapped
    ("Draw of $12,095.29 paid 4 Dec.", "The draw of $12,095 was paid on 4 December.", "the amount $12,095 is not in the note"),               # rounded
    ("Draw paid 4 Dec.", "The draw was paid on 5 December.", "the date 5 December is not in the note"),
    ("Draw paid 4 Dec.", "The draw was paid on 4 November.", "the date 4 December is in the note"),
    ("Logs 3–9 Dec show framing", "The logs of 3 December show framing.", "the date 9 December is in the note"),                              # a range cut short
    ("Painting 70% done", "The painting is 80% done.", "the share 80% is not in the note"),
    ("Three logs this week", "There were four logs this week.", "the number 4 is not in the note"),
    ("Wes approved it 30 Nov", "Manjunath Sir approved it on 30 November.", "Manjunath Sir is not in the note"),
    ("Wes approved it 30 Nov", "It was approved on 30 November.", "Wes Stone is in the note"),
    ("Duwayne logged demolition", "Dwayne logged the demolition work.", "is spelled Duwayne"),
    ("Contractor absent", "The contractor, Robert, was absent today.", "the name Robert is not in the note"),
    ("Nadia sent the binder", "Nadia Fowler sent the binder to us.", "write only Nadia"),                                                     # which Nadia is not for the report to say
    ("Bill 13316 paid 4 Dec", "Bill 13316 was paid on 4 December.", "internal code: 13316"),
    ("CO-0009 approved", "The change order CO-0009 has been approved.", "internal code: CO-0009"),
    ("Permit B2408224 issued", "The permit B2408224 has been issued.", "internal code: B2408224"),
    ("Rotted LVL replaced", "The rotted LVL has been replaced now.", "write out: LVL (laminated support beam)"),
    ("No permit on city record", "The permit is on the city record.", "says something is not so, and the sentence does not"),
    ("Permit on city record", "The permit is not on the city record.", "the note does not"),
    ("Log says slab poured", "The slab has been poured in full.", "logged or claimed"),
    ("~$2,286.31 unassigned", "The sum of $2,286.31 is still unassigned.", 'say "about"'),
    ("Slab poured", "Slab poured", "does not end as a sentence"),
    ("Slab poured", "", "it is empty"),
])
def test_a_changed_fact_is_refused(note, text, says):
    assert any(says in b for b in check(note, text)), check(note, text)


def test_a_settled_thing_is_not_asked_for_again_and_a_question_asks():
    note = "Signed CO-0009: approved by Wes 30 Nov"
    assert any("the thing is done" in b for b in check(note, "Send the approved change order for the roof leak repair, approved by Wes Stone on 30 November.", kind="done"))
    assert not check(note, "The change order for the roof leak repair was approved by Wes Stone on 30 November, so this can be closed.", kind="done")
    assert any("must ask" in b for b in check("Which permit?", "The permit is a question for you.", kind="question"))


def test_dates_money_and_times_are_read_whatever_way_they_are_written():
    f = po.facts("2–3 Dec, December 9, 2026-11-30, 4, 5 and 6 Nov; $1,314.90; 6:09 pm; 7 am; 50 percent; twelve doors; $14,000")
    assert f["date"] == {(12, 2), (12, 3), (12, 9), (11, 30), (11, 4), (11, 5), (11, 6)}
    assert {float(x) for x in f["money"]} == {1314.9, 14000.0} and f["time"] == {18 * 60 + 9, 7 * 60}
    assert {float(x) for x in f["share"]} == {50.0} and {float(x) for x in f["number"]} == {12.0}


def test_only_a_long_name_one_letter_off_is_put_right():
    assert N.fix("Dwayne and Manju met Eric, Erin and Wes at Marmon") == "Duwayne and Manjunath met Eric, Erin and Wes at Marmon"


def page():
    return {"property_id": "oak_st", "name": "12 Oak St", "where": "Slab poured (3 Dec log).", "finish_note": "Wes's date", "figures": [{"label": "CO-0009", "value": "$625 approved"}],
            "attention": ["Bill 13316 paid 4 Dec."], "who": [{"person": "kelly", "what": "Signed CO-0009: approved by Wes 30 Nov", "mark": "can_close"}], "photos": [], "work": None,
            "asks": {"kelly": {"questions": ["Which permit?"], "subject": "Oak", "body": "Hello,\n\n1. Dwayne's BILL-0013-PO-0004?", "draft_id": None}},
            "draw": {"sheets": [{"this": {"lines": [{"why": "No photo since 26 Nov", "contractor": 1.0}]}, "planned": None}]}}


RIGHT = {"where": "The log of 3 December says the slab was poured.", "finish_note": "This is the date Wes Stone gave.", "figures.0.label": "Roof change order", "figures.0.value": "A sum of $625 has been approved.",
         "attention.0": "The bill of $12,095.29 was paid on 4 December.", "who.0.what": "The change order for the roof leak repair was approved by Wes Stone on 30 November, so this can be closed.",
         "asks.kelly.questions.0": "Which permit is this, please?", "draw.sheets.0.this.lines.0.why": "There has been no photo since 26 November."}


def fake(answers, *, differ=(), log=None):
    """A model that answers each field from ``answers[turn]`` and a reviewer that objects to ``differ``."""
    turn = {"n": 0}

    def ask(*, system, user, schema, **k):
        import json
        rows = json.loads(user.split("THE NOTES\n", 1)[1])
        if system is po.REVIEW:
            log is not None and log.append(("review", [r["id"] for r in rows]))
            return {"usage": {}, "data": {"differ": [{"id": r["id"], "reason": "swapped"} for r in rows if r["sentence"] in differ]}}
        a = answers[min(turn["n"], len(answers) - 1)]
        turn["n"] += 1
        log is not None and log.append(("write", rows))
        where = {f["id"]: ".".join(map(str, f["path"])) for f in po.fields_of(page())}
        return {"usage": {}, "data": {"fields": [{"id": r["id"], "text": a.get(where[r["id"]], "")} for r in rows]}}
    return ask


def test_the_page_is_rewritten_and_the_notes_are_kept_beside_it():
    d = po.polish(page(), names=N, legend=LEG, ask=fake([RIGHT]))
    assert d["polish"]["passed"] == d["polish"]["fields"] == 8 and not d["polish"]["kept"]
    assert d["where"] == RIGHT["where"] and d["who"][0]["what"] == RIGHT["who.0.what"] and d["draw"]["sheets"][0]["this"]["lines"][0]["why"].startswith("There has been")
    assert {"where": "attention.0", "note": "Bill 13316 paid 4 Dec.", "text": RIGHT["attention.0"]} in d["notes"]
    assert d["asks"]["kelly"]["body"] == "Hello,\n\n1. Duwayne's BILL-0013-PO-0004?"                  # the email keeps the number Kelly looks up; the name is put right


def test_a_refused_field_is_tried_once_more_with_the_reason_then_the_note_is_shown():
    wrong = {**RIGHT, "where": "The slab was poured on 4 December, the log says.", "attention.0": "The bill of $12,095.29 was paid on 5 December."}
    log = []
    d = po.polish(page(), names=N, legend=LEG, ask=fake([wrong, {**RIGHT, "attention.0": wrong["attention.0"]}], log=log))
    assert d["where"] == RIGHT["where"]                                                              # right at the second try
    assert d["attention"][0] == "Bill 13316 paid 4 Dec." and [k["where"] for k in d["polish"]["kept"]] == ["attention.0"]      # still wrong: the note stands
    second = [x for x in log if x[0] == "write"][1][1]
    assert len(second) == 2 and any("the date 4 December is not in the note" in w for r in second for w in r["refused_because"])


def test_a_sentence_whose_meaning_changed_is_refused_though_its_figures_match():
    d = po.polish(page(), names=N, legend=LEG, ask=fake([RIGHT], differ={RIGHT["figures.0.value"]}))
    assert d["figures"][0]["value"] == "$625 approved" and "the meaning changed: swapped" in d["polish"]["kept"][0]["why"]


def test_when_the_model_fails_the_notes_stand():
    def dead(**k):
        raise RuntimeError("no reply")
    was = page()
    d = po.polish(copy.deepcopy(was), names=N, legend=LEG, ask=dead)
    assert d["where"] == was["where"] and d["attention"] == was["attention"] and d["polish"]["passed"] == 0 and len(d["polish"]["kept"]) == 8

    def unread(*, system, **k):                                                                       # written, but nobody could read it for its meaning: not passed
        if system is po.REVIEW:
            raise RuntimeError("no reply")
        return fake([RIGHT])(system=system, **k)
    assert po.polish(page(), names=N, legend=LEG, ask=unread)["polish"]["passed"] == 0
