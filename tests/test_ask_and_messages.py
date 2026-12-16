"""Ask ROI / Ask RKB, and messages written in MangoTree read like email (2026-12-16)."""
from datetime import datetime, timedelta, timezone

import pytest

from mangotree.brain import asks as asks_mod
from mangotree.brain import messages
from mangotree.brain.asks import Asks

RAKESH = {"user_id": "rakesh", "name": "Rakesh Sir", "role": "ceo", "side": "rkb"}
SHIVANSH = {"user_id": "shivansh", "name": "Shivansh", "role": "team", "side": "rkb"}
MANJU = {"user_id": "manjunath", "name": "Manjunath Sir", "role": "operations", "side": "rkb"}
JP = {"user_id": "jp", "name": "JP Sir", "role": "accountant", "side": "rkb"}
WES = {"user_id": "wes", "name": "Wes", "role": "contractor", "side": "contractor", "tools": ["workspace"], "property_ids": ["durham_st", "lane_pl"]}
KELLY = {"user_id": "kelly", "name": "Kelly", "role": "contractor", "side": "contractor", "tools": ["workspace"], "property_ids": ["durham_st"]}


def _mongo():
    import mongomock

    class _M:
        db = mongomock.MongoClient(tz_aware=True).db
        artifacts = db["artifacts"]
        people = db["people"]
        occurrences = db["occurrences"]
    return _M()


@pytest.fixture
def m():
    return _mongo()


# ------------------------------------------------------------------ who may ask whom
def test_who_may_ask_whom(m):
    a = Asks(m)
    with pytest.raises(PermissionError):
        a.start(MANJU, to="rakesh", pid="durham_st", text="q")          # Manjunath Sir asks Wes and Kelly only
    with pytest.raises(PermissionError):
        a.start(WES, to="kelly", pid="durham_st", text="q")             # Wes and Kelly do not ask each other
    with pytest.raises(PermissionError):
        a.start(JP, to="wes", pid="durham_st", text="q")                # JP Sir has no Ask ROI
    for u, to in ((RAKESH, "shivansh"), (SHIVANSH, "kelly"), (MANJU, "wes"), (WES, "rakesh"), (KELLY, "manjunath")):
        assert a.start(u, to=to, pid="durham_st", text="a question")["thread_id"]


def test_a_partner_ties_a_question_to_their_own_property_or_general(m):
    a = Asks(m)
    with pytest.raises(LookupError):
        a.start(KELLY, to="rakesh", pid="lane_pl", text="q")            # not Kelly's
    assert a.start(KELLY, to="rakesh", pid="_general", text="q")["property"] == "General & portfolio"
    with pytest.raises(ValueError):
        a.start(RAKESH, to="wes", pid="durham_st", text="   ")


def test_rakesh_and_shivansh_see_everything_others_their_own(m):
    a = Asks(m)
    t = a.start(MANJU, to="kelly", pid="durham_st", text="When is drywall done?")
    assert [x["thread_id"] for x in a.list_for(RAKESH)] == [t["thread_id"]]
    assert [x["thread_id"] for x in a.list_for(SHIVANSH)] == [t["thread_id"]]
    assert a.list_for(WES) == []
    with pytest.raises(KeyError):
        a.get(t["thread_id"], WES)
    assert a.get(t["thread_id"], KELLY)["can_write"]


def test_unread_and_answered(m):
    a = Asks(m)
    t = a.start(MANJU, to="kelly", pid="durham_st", text="When is drywall done?")
    assert a.unread(KELLY) == 1 and a.unread(MANJU) == 0 and a.unread(RAKESH) == 0   # Rakesh Sir sees it, is not in it
    assert a.list_for(KELLY)[0]["unread"] and not a.list_for(KELLY)[0]["answered"]
    a.get(t["thread_id"], KELLY)                                        # opened
    assert a.unread(KELLY) == 0
    a.reply(t["thread_id"], KELLY, "Friday 19 Dec.")
    assert a.unread(MANJU) == 1 and a.list_for(MANJU)[0]["answered"]
    # Rakesh Sir may answer in any conversation, and is then in it.
    full = a.reply(t["thread_id"], RAKESH, "Please send photos when done.")
    assert "rakesh" in [p["id"] for p in full["people"]] and len(full["messages"]) == 3
    with pytest.raises(KeyError):
        a.reply(t["thread_id"], WES, "not mine")


# ------------------------------------------------------------------ read like email
def test_each_message_is_filed_as_a_record(m):
    a = Asks(m)
    t = a.start(MANJU, to="kelly", pid="durham_st", text="When is drywall done?", subject="Drywall")
    a.reply(t["thread_id"], KELLY, "Friday 19 Dec.")
    rows = list(m.artifacts.find({"source_type": "message"}).sort("date", 1))
    assert len(rows) == 2
    q, ans = rows
    assert q["property_ids"] == ["durham_st"] and q["thread_key"] == ans["thread_key"] == f"ask:{t['thread_id']}"
    assert q["participants"]["from"] == ["manjunath@mtreh.com"] and q["participants"]["to"] == ["kelly@roiblocks.com"]
    assert q["direction"] == "sent" and ans["direction"] == "received"           # RKB wrote / ROI wrote
    assert ans["body_clean"] == "Friday 19 Dec." and ans["subject"] == "Drywall"
    assert ans["indexing"]["indexed_at"] and ans["placement"] == "property"


def test_a_general_question_is_filed_to_general(m):
    t = Asks(m).start(WES, to="rakesh", pid="_general", text="Can we meet Friday?")
    row = m.artifacts.find_one({"source_type": "message"})
    assert row["property_ids"] == [] and row["placement"] == "general" and t["property_id"] == "_general"


def test_the_records_show_messages_in_the_mail(m):
    from mangotree.brain.context import Records
    Asks(m).start(MANJU, to="kelly", pid="durham_st", text="When is drywall done?")
    m.artifacts.insert_one({"sha256": "e" * 64, "source_type": "email", "property_ids": ["durham_st"], "date": datetime.now(timezone.utc),
                            "participants": {"from": ["wes@roiblocks.com"]}, "subject": "an email", "body_clean": "hi"})
    r = Records(m)
    got = r.recent_mail("durham_st", days=3)
    assert {x["source_type"] for x in got} == {"email", "message"}
    assert [x["source_type"] for x in r.recent_mail("durham_st", days=3, emails_only=True)] == ["email"]
    msg = next(x for x in got if x["source_type"] == "message")
    assert r.direction(msg["sha256"]) == "sent"
    head = r.email_header(msg, "sent")
    assert "MESSAGE IN MANGOTREE" in head and "not an email" in head and "Kelly Stone <kelly@roiblocks.com>" in head


def test_the_reading_takes_messages_but_never_drafts_an_email_for_them(m):
    from mangotree.brain.updater import Updater
    msg = {"source_type": "message", "channel": "ask"}
    assert Updater.is_mail(msg) and not Updater.is_email(msg)
    u = Updater.__new__(Updater)
    assert u.kind_of(msg, "received") == "message"


# ------------------------------------------------------------------ weekly answers
def test_a_weekly_answer_is_filed_and_a_changed_one_replaces_it_while_unread(m):
    from mangotree.brain.answers import Answers
    ans = Answers(m)
    week = datetime(2026, 12, 10, tzinfo=timezone.utc)
    ans.answer_weekly(week, "durham_st", "kelly", 0, "When will drywall start?", "Monday", KELLY)
    rows = list(m.artifacts.find({"source_type": "message"}))
    assert len(rows) == 1 and rows[0]["channel"] == "weekly" and rows[0]["direction"] == "received"
    assert "When will drywall start?" in rows[0]["body_clean"] and "Kelly's answer: Monday" in rows[0]["body_clean"]
    ans.answer_weekly(week, "durham_st", "kelly", 0, "When will drywall start?", "Tuesday", KELLY)
    rows = list(m.artifacts.find({"source_type": "message"}))
    assert len(rows) == 1 and "Tuesday" in rows[0]["body_clean"]
    # Once read into the file, it stays: a later change stands beside it.
    m.db["brain_events"].insert_one({"sha": rows[0]["sha256"], "property_id": "durham_st", "status": "done"})
    ans.answer_weekly(week, "durham_st", "kelly", 0, "When will drywall start?", "Wednesday", KELLY)
    assert m.artifacts.count_documents({"source_type": "message"}) == 2
    ans.answer_weekly(week, "durham_st", "kelly", 0, "When will drywall start?", "", KELLY)       # taken back
    assert m.artifacts.count_documents({"source_type": "message"}) == 1                         # the read one stays


def test_the_weekly_writer_is_given_last_weeks_answers(m):
    from mangotree.brain.answers import Answers
    from mangotree.brain.weekly import Weekly
    w = Weekly.__new__(Weekly)
    w.mongo, w.coll = m, m.db["weekly_updates"]
    last = datetime(2026, 12, 3, tzinfo=timezone.utc)
    w.coll.insert_one({"week": last, "property_id": "durham_st", "asks": {"kelly": {"questions": ["Drywall start?", "Permit number?"]}, "wes": {"questions": []}}})
    Answers(m).answer_weekly(last, "durham_st", "kelly", 0, "Drywall start?", "Monday 8 Dec", KELLY)
    out = w._answers("durham_st", datetime(2026, 12, 10, tzinfo=timezone.utc))
    assert any("Drywall start?" in l and "Monday 8 Dec" in l for l in out)
    assert any("Permit number?" in l and "no answer on the page" in l for l in out)


def test_weekly_construction_questions_go_to_kelly():
    from mangotree.brain.weekly import BRIEF
    assert "Construction questions go to Kelly, never to Wes" in BRIEF
    assert "Wes (ROI Blocks, runs the job)" not in BRIEF
