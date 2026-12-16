"""Ask ROI / Ask RKB, tested thoroughly (2026-12-16): every who-may-ask-whom pair, who sees what, the HTTP routes
with each login, the records the messages become and how the reading takes them, and the edge cases."""
from datetime import datetime, timedelta, timezone
from itertools import product

import mongomock
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from mangotree.api import auth
from mangotree.brain import asks as asks_mod
from mangotree.brain import messages
from mangotree.brain.asks import CAN_ASK, MAX_CHARS, Asks
from mangotree.storage.mongo import Mongo

WES_PROPS = ["durham_st", "lane_pl", "marmon"]
U = {
    "rakesh": {"user_id": "rakesh", "name": "Rakesh Sir", "role": "ceo", "side": "rkb"},
    "shivansh": {"user_id": "shivansh", "name": "Shivansh", "role": "team", "side": "rkb"},
    "manjunath": {"user_id": "manjunath", "name": "Manjunath Sir", "role": "operations", "side": "rkb"},
    "jp": {"user_id": "jp", "name": "JP Sir", "role": "accountant", "side": "rkb"},
    "wes": {"user_id": "wes", "name": "Wes", "role": "contractor", "side": "contractor", "tools": ["workspace"], "property_ids": WES_PROPS},
    "kelly": {"user_id": "kelly", "name": "Kelly", "role": "contractor", "side": "contractor", "tools": ["workspace"], "property_ids": WES_PROPS},
    "duwayne": {"user_id": "duwayne", "name": "Duwayne", "role": "contractor", "side": "contractor", "tools": [], "property_ids": ["durham_st"]},
}
#: His rules, written out independently of the code.
RULES = {
    "rakesh": {"manjunath", "wes", "kelly", "shivansh"},
    "shivansh": {"rakesh", "manjunath", "wes", "kelly"},
    "manjunath": {"wes", "kelly"},
    "wes": {"rakesh", "shivansh", "manjunath"},
    "kelly": {"rakesh", "shivansh", "manjunath"},
    "jp": set(),
}


def _mongo() -> Mongo:
    m = Mongo.__new__(Mongo)
    m.db = mongomock.MongoClient(tz_aware=True).db
    for name, coll in (("artifacts", "artifacts"), ("occurrences", "occurrences"), ("people", "people"), ("threads", "threads"), ("chunks", "chunks")):
        setattr(m, name, m.db[coll])
    return m


@pytest.fixture
def m():
    return _mongo()


# ================================================================== 1. who may ask whom — every pair
@pytest.mark.parametrize("asker,to", list(product(RULES, ["rakesh", "shivansh", "manjunath", "jp", "wes", "kelly"])))
def test_every_pair(m, asker, to):
    a = Asks(m)
    if to in RULES[asker]:
        t = a.start(U[asker], to=to, pid="durham_st", text=f"{asker} asks {to}")
        assert t["from"]["id"] == asker and t["to"]["id"] == to and t["count"] == 1
    else:
        with pytest.raises(PermissionError):
            a.start(U[asker], to=to, pid="durham_st", text=f"{asker} asks {to}")
        assert m.db["ask_threads"].count_documents({}) == 0 and m.artifacts.count_documents({}) == 0


def test_the_code_matches_his_rules():
    assert {k: set(v) for k, v in CAN_ASK.items()} == {k: v for k, v in RULES.items() if v}


# ================================================================== 2. who sees what
def test_who_sees_which_conversation(m):
    a = Asks(m)
    made = {}
    for asker, tos in RULES.items():
        for to in tos:
            made[(asker, to)] = a.start(U[asker], to=to, pid="durham_st", text=f"{asker}->{to}")["thread_id"]
    for uid in ("rakesh", "shivansh"):
        assert {t["thread_id"] for t in a.list_for(U[uid])} == set(made.values())          # everything
    for uid in ("manjunath", "wes", "kelly"):
        own = {tid for (f, t), tid in made.items() if uid in (f, t)}
        assert {t["thread_id"] for t in a.list_for(U[uid])} == own                         # only their own
        for (f, t), tid in made.items():
            if uid not in (f, t):
                with pytest.raises(KeyError):
                    a.get(tid, U[uid])
                with pytest.raises(KeyError):
                    a.reply(tid, U[uid], "not mine")


def test_watching_is_not_unread_and_answering_joins(m):
    a = Asks(m)
    t = a.start(U["wes"], to="manjunath", pid="lane_pl", text="Is the inspection Friday?")
    assert a.unread(U["rakesh"]) == 0 and a.unread(U["shivansh"]) == 0       # they see it, they are not asked
    a.get(t["thread_id"], U["rakesh"])                                           # looking does not join
    assert "rakesh" not in [p["id"] for p in a.get(t["thread_id"], U["manjunath"])["people"]]
    a.reply(t["thread_id"], U["shivansh"], "Yes, 10 am.")                       # answering does
    full = a.get(t["thread_id"], U["wes"])
    assert [p["id"] for p in full["people"]] == ["wes", "manjunath", "shivansh"]
    assert a.unread(U["wes"]) == 0                                               # Wes has just opened it
    a.reply(t["thread_id"], U["manjunath"], "Confirmed.")
    assert a.unread(U["wes"]) == 1 and a.unread(U["shivansh"]) == 1


# ================================================================== 3. a whole conversation, sent and received
def test_a_full_back_and_forth(m):
    a = Asks(m)
    t = a.start(U["manjunath"], to="kelly", pid="marmon", subject="Rotted beam", text="Kelly, has the rotted beam been replaced?")
    tid = t["thread_id"]
    assert (a.unread(U["kelly"]), a.unread(U["manjunath"])) == (1, 0)
    assert not a.list_for(U["kelly"])[0]["answered"]
    a.get(tid, U["kelly"])
    assert a.unread(U["kelly"]) == 0
    a.reply(tid, U["kelly"], "Yes, on 12 Dec. Photos are in the log.")
    assert (a.unread(U["kelly"]), a.unread(U["manjunath"])) == (0, 1)
    row = a.list_for(U["manjunath"])[0]
    assert row["answered"] and row["last_by"]["id"] == "kelly" and row["last_text"].startswith("Yes, on 12 Dec")
    a.reply(tid, U["manjunath"], "Thanks. And the foundation leak?")
    a.reply(tid, U["kelly"], "Sealed on 14 Dec.")
    full = a.get(tid, U["manjunath"])
    assert [x["by"]["id"] for x in full["messages"]] == ["manjunath", "kelly", "manjunath", "kelly"]
    assert full["count"] == 4 and a.unread(U["manjunath"]) == 0
    # Every one of the four is a record, in one conversation, in order, with the right direction.
    recs = list(m.artifacts.find({"thread_key": f"ask:{tid}"}).sort("date", 1))
    assert len(recs) == 4
    assert [r["direction"] for r in recs] == ["sent", "received", "sent", "received"]
    assert all(r["property_ids"] == ["marmon"] and r["subject"] == "Rotted beam" and r["channel"] == "ask" for r in recs)
    assert recs[1]["participants"] == {"from": ["kelly@roiblocks.com"], "to": ["manjunath@mtreh.com"], "cc": []}


def test_two_replies_in_the_same_instant_are_both_counted(m, monkeypatch):
    fixed = datetime(2026, 12, 16, 21, 0, tzinfo=timezone.utc)
    monkeypatch.setattr(asks_mod, "now", lambda: fixed)
    a = Asks(m)
    t = a.start(U["rakesh"], to="kelly", pid="durham_st", text="Q")
    a.reply(t["thread_id"], U["kelly"], "A1")
    a.reply(t["thread_id"], U["kelly"], "A2")
    assert a.unread(U["rakesh"]) == 1 and a.get(t["thread_id"], U["rakesh"])["count"] == 3
    assert a.unread(U["rakesh"]) == 0
    assert m.artifacts.count_documents({"thread_key": f"ask:{t['thread_id']}"}) == 3      # same text twice is still two records


# ================================================================== 4. properties and input
def test_property_choice(m):
    a = Asks(m)
    props = {p["id"] for p in Asks.properties(U["kelly"])}
    assert props == set(WES_PROPS) | {"_general"}
    assert "varnum" in {p["id"] for p in Asks.properties(U["rakesh"])}
    for bad in ("varnum", "no_such_place", ""):
        with pytest.raises(LookupError):
            a.start(U["kelly"], to="rakesh", pid=bad, text="q")
    with pytest.raises(LookupError):
        a.start(U["rakesh"], to="kelly", pid="no_such_place", text="q")


def test_text_edges(m):
    a = Asks(m)
    for blank in ("", "   ", "\n\t "):
        with pytest.raises(ValueError):
            a.start(U["rakesh"], to="kelly", pid="durham_st", text=blank)
    t = a.start(U["rakesh"], to="kelly", pid="durham_st", text="x" * (MAX_CHARS + 500))
    assert len(a.get(t["thread_id"], U["kelly"])["messages"][0]["text"]) == MAX_CHARS
    with pytest.raises(ValueError):
        a.reply(t["thread_id"], U["kelly"], "  ")
    odd = "Kelly — the 2ⁿᵈ floor 🚿 costs $4,054.73?\n<script>alert(1)</script>\n\n“quoted” & done"
    t2 = a.start(U["rakesh"], to="kelly", pid="durham_st", text=odd)
    assert a.get(t2["thread_id"], U["kelly"])["messages"][0]["text"] == odd          # kept exactly; the page shows it as text
    assert m.artifacts.find_one({"thread_key": f"ask:{t2['thread_id']}"})["body_clean"] == odd


def test_subject(m):
    a = Asks(m)
    long_q = "Kelly, please send the permit number for the electrical work at Durham and the date of the rough-in inspection."
    s = a.start(U["rakesh"], to="kelly", pid="durham_st", text=long_q)["subject"]
    assert s.endswith("…") and len(s) <= 71 and long_q.startswith(s[:-1]) and not s[:-1].endswith(" ")
    assert a.start(U["rakesh"], to="kelly", pid="durham_st", text="Short one?\nmore lines")["subject"] == "Short one?"
    assert a.start(U["rakesh"], to="kelly", pid="durham_st", text="q", subject="  Drywall   start  ")["subject"] == "Drywall start"


# ================================================================== 5. the routes, as each login
@pytest.fixture
def client(m, monkeypatch):
    app = FastAPI()
    asks_mod.install(app, m)
    who = {"u": U["rakesh"]}
    monkeypatch.setattr(auth, "current_session", lambda request: dict(who["u"]))
    c = TestClient(app)
    c.who = who
    return c


def _as(c, uid):
    c.who["u"] = U[uid]
    return c


def test_routes_end_to_end(client):
    c = _as(client, "manjunath")
    r = c.get("/brain/ask")
    assert r.status_code == 200 and r.json()["label"] == "Ask ROI" and [p["id"] for p in r.json()["can_ask"]] == ["kelly", "wes"]
    r = c.post("/brain/ask", json={"to": "kelly", "property_id": "lane_pl", "text": "When does drywall start?"})
    assert r.status_code == 200
    tid = r.json()["thread_id"]
    c = _as(client, "kelly")
    assert c.get("/brain/ask/unread").json() == {"unread": 1}
    lst = c.get("/brain/ask").json()
    assert lst["label"] == "Ask RKB" and lst["unread"] == 1 and lst["threads"][0]["unread"] is True
    assert c.get(f"/brain/ask/{tid}").json()["messages"][0]["text"] == "When does drywall start?"
    assert c.get("/brain/ask/unread").json() == {"unread": 0}
    r = c.post(f"/brain/ask/{tid}/reply", json={"text": "Monday 22 Dec."})
    assert r.status_code == 200 and r.json()["count"] == 2
    c = _as(client, "manjunath")
    assert c.get("/brain/ask/unread").json() == {"unread": 1}
    assert [x["text"] for x in c.get(f"/brain/ask/{tid}").json()["messages"]] == ["When does drywall start?", "Monday 22 Dec."]
    c = _as(client, "rakesh")
    assert [t["thread_id"] for t in c.get("/brain/ask").json()["threads"]] == [tid] and c.get("/brain/ask").json()["sees_all"] is True
    c = _as(client, "wes")
    assert c.get("/brain/ask").json()["threads"] == []
    assert c.get(f"/brain/ask/{tid}").status_code == 404
    assert c.post(f"/brain/ask/{tid}/reply", json={"text": "hi"}).status_code == 404


def test_routes_refuse(client):
    c = _as(client, "jp")
    assert c.get("/brain/ask").status_code == 403
    assert c.get("/brain/ask/unread").json() == {"unread": 0}
    assert c.post("/brain/ask", json={"to": "kelly", "property_id": "durham_st", "text": "q"}).status_code == 403
    c = _as(client, "duwayne")                                               # a site-only contractor is refused at the door
    assert c.get("/brain/ask").status_code == 403
    assert c.get("/brain/ask/unread").status_code == 403
    c = _as(client, "wes")
    assert c.post("/brain/ask", json={"to": "kelly", "property_id": "durham_st", "text": "q"}).status_code == 403
    assert c.post("/brain/ask", json={"to": "rakesh", "property_id": "varnum", "text": "q"}).status_code == 404
    assert c.post("/brain/ask", json={"to": "rakesh", "property_id": "durham_st", "text": " "}).status_code == 400
    assert c.post("/brain/ask", json={"to": "rakesh"}).status_code == 422
    assert c.get("/brain/ask/ask-nope").status_code == 404
    assert c.post("/brain/ask/ask-nope/reply", json={"text": "x"}).status_code == 404


# ================================================================== 6. read like email
def _thread(m):
    a = Asks(m)
    t = a.start(U["rakesh"], to="kelly", pid="durham_st", subject="Electrical permit", text="Kelly, what is the electrical permit number?")
    a.reply(t["thread_id"], U["kelly"], "E2026-11873. Rough-in inspection Monday 22 Dec.")
    a.reply(t["thread_id"], U["rakesh"], "Thank you. Send the result the same day.")
    return t, list(m.artifacts.find({"thread_key": f"ask:{t['thread_id']}"}).sort("date", 1))


def test_the_mail_shows_the_conversation_as_one_chain(m):
    from mangotree.brain.context import Records
    t, recs = _thread(m)
    Asks(m).start(U["manjunath"], to="wes", pid="durham_st", subject="Dumpster", text="Wes, when is the dumpster collected?")
    r = Records(m)
    view = r.mail_view("durham_st", new=recs[-1])
    body = view["stable"] + view["live"]
    # Another conversation of the file is in THE MAIL; the new message's own is given with it instead (as for email).
    assert "dumpster collected" in body and "MESSAGE IN MANGOTREE" in body and "E2026-11873" not in body
    assert view["conversations"] == 1
    rec = r.render_record(recs[-1])
    assert "THIS CONVERSATION SO FAR (2 message(s)" in rec and "THE NEW MESSAGE:" in rec
    assert rec.index("what is the electrical permit number") < rec.index("E2026-11873") < rec.index("Send the result the same day")
    assert "from: Kelly Stone <kelly@roiblocks.com>" in rec
    block = r.record_block("durham_st")
    assert block.count("MESSAGE IN MANGOTREE (Ask ROI / Ask RKB; not an email)") == 4
    assert r.directions([x["sha256"] for x in recs]) == {recs[0]["sha256"]: "sent", recs[1]["sha256"]: "received", recs[2]["sha256"]: "sent"}


def test_the_reading_files_it_and_never_drafts_an_email(m, monkeypatch):
    from mangotree.brain.updater import Updater
    from mangotree.brain.drafts import DraftWriter
    built = datetime.now(timezone.utc) - timedelta(days=1)
    m.db["property_files"].insert_one({"property_id": "durham_st", "built_at": built, "open_items": [], "version": 1})
    t, recs = _thread(m)
    u = Updater(m)
    pend = [p["sha256"] for p in u.pending()]
    assert set(pend) == {x["sha256"] for x in recs}                          # waits for nothing: taken at the next reading
    seen = []

    def fake_read(pid, art, direction):
        seen.append((pid, art["sha256"], direction))
        return {"data": {"title": "Kelly gave the permit number", "summary": "E2026-11873; rough-in 22 Dec.", "relevance": "material",
                         "reply": {"needed": True, "points": ["thank him"], "sender": "rakesh", "urgency": "today"}}, "usage": {}}
    monkeypatch.setattr(u, "_read", fake_read)
    monkeypatch.setattr(DraftWriter, "write", lambda *a, **k: pytest.fail("no email draft may be written for a message"))
    monkeypatch.setattr(DraftWriter, "on_rkb_email", lambda *a, **k: pytest.fail("a message never answers a draft"))
    full = m.artifacts.find_one({"sha256": recs[1]["sha256"]})
    out = u.process(full)
    assert out["properties"]["durham_st"]["title"] == "Kelly gave the permit number" and "draft" not in out
    assert seen == [("durham_st", recs[1]["sha256"], "received")]
    act = m.db["property_activity"].find_one({"sha": recs[1]["sha256"]})
    assert act["kind"] == "message" and act["who"] == "Kelly Stone"
    assert m.db["brain_events"].find_one({"sha": recs[1]["sha256"]})["status"] == "done"
    assert recs[1]["sha256"] not in [p["sha256"] for p in u.pending()]          # read once
    assert m.db["reply_drafts"].count_documents({}) == 0


def test_a_general_question_is_read_into_general(m):
    from mangotree.brain.updater import Updater
    Asks(m).start(U["wes"], to="rakesh", pid="_general", text="Can we meet Friday?")
    rec = m.artifacts.find_one({"source_type": "message"})
    assert Updater(m).targets(rec) == ["_general"]


def test_owed_replies_never_count_messages(m):
    from mangotree.brain.context import Records
    _thread(m)
    assert Records(m).recent_mail("durham_st", days=3, direction="received", emails_only=True) == []


# ================================================================== 7. weekly and follow-up answers
def test_follow_up_answer_is_filed(m):
    from mangotree.brain.answers import Answers
    Answers(m).answer_followup("fu-1", "Send the signed CO-0004", "lane_pl", "Signed and uploaded 15 Dec.", U["wes"])
    r = m.artifacts.find_one({"source_type": "message"})
    assert r["channel"] == "followup" and r["property_ids"] == ["lane_pl"] and r["direction"] == "received"
    assert r["body_clean"] == "RKB's follow-up: Send the signed CO-0004\n\nWes's answer: Signed and uploaded 15 Dec."
    assert r["participants"]["from"] == ["wes@roiblocks.com"] and r["subject"] == "Follow-up: Send the signed CO-0004"


def test_weekly_answers_of_one_property_are_one_conversation(m):
    from mangotree.brain.answers import Answers
    ans = Answers(m)
    week = datetime(2026, 12, 10, tzinfo=timezone.utc)
    ans.answer_weekly(week, "durham_st", "kelly", 0, "Q one?", "A one", U["kelly"])
    ans.answer_weekly(week, "durham_st", "kelly", 1, "Q two?", "A two", U["kelly"])
    ans.answer_weekly(week, "lane_pl", "kelly", 0, "Q lane?", "A lane", U["kelly"])
    keys = {r["thread_key"] for r in m.artifacts.find({"property_ids": "durham_st"})}
    assert keys == {"weekly:2026-12-10:durham_st"}
    assert m.artifacts.count_documents({"property_ids": "lane_pl"}) == 1


def test_a_failure_to_file_never_loses_the_message(m, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("database hiccup")
    monkeypatch.setattr(messages, "file_message", boom)
    a = Asks(m)
    t = a.start(U["rakesh"], to="kelly", pid="durham_st", text="Still saved?")
    assert a.get(t["thread_id"], U["kelly"])["messages"][0]["text"] == "Still saved?"


# ================================================================== 8. found in a real reading (16 Dec): a message is mail, not a document
def test_a_message_is_not_listed_as_a_document(m):
    from mangotree.brain.context import Records
    _thread(m)
    assert "Electrical permit" not in Records(m).documents_block("durham_st")


def test_the_reading_can_open_a_message_by_its_tag(m):
    from mangotree.brain.tools import Toolkit
    t, recs = _thread(m)
    kit = Toolkit(m, None, pid="durham_st", user={"user_id": "brain", "name": "brain"}, allow_actions=False)
    for tool in (kit.open_document, kit.email_thread):
        text, label = tool(ref=recs[1]["sha256"][:12])
        assert "E2026-11873" in text and "THIS CONVERSATION SO FAR (1 message(s)" in text and "MangoTree" in label
    other = Toolkit(m, None, pid="lane_pl", user={"user_id": "brain", "name": "brain"}, allow_actions=False)
    assert other._message(recs[1]["sha256"][:12]) is None                     # another property's message is not opened from here


# ================================================================== 9. new deals (2026-12-16: "what if the question is for new property")
def _uw(m):
    m.db["uw_files"].insert_many([
        {"file_id": "uw_walbrook", "created_by": "wes", "created_at": datetime(2026, 12, 1, tzinfo=timezone.utc), "facts": {"address": "1908 Walbrook Ave, Baltimore, MD 21217"}},
        {"file_id": "uw_evesham", "created_by": "rakesh", "created_at": datetime(2026, 12, 2, tzinfo=timezone.utc), "facts": {"address": "1223 Evesham Ave, Baltimore, MD 21239"}},
        {"file_id": "uw_test", "created_by": "wes", "created_at": datetime(2026, 12, 3, tzinfo=timezone.utc), "facts": {"address": "TEST FILE - 1 Example St, Richmond, VA"}},
        {"file_id": "uw_21st", "created_by": "rakesh", "created_at": datetime(2026, 12, 4, tzinfo=timezone.utc), "facts": {"address": "308 East 21st Street, Baltimore, Maryland 21218"}},
    ])


def test_new_deals_are_offered(m):
    _uw(m)
    a = Asks(m)
    rk = [c["id"] for c in a.choices(U["rakesh"]) if c["group"] == "New deals"]
    assert rk == ["uw:uw_evesham", "uw:uw_walbrook", "new"]                    # no test file; 308 E 21st St is already a property
    assert [c["id"] for c in a.choices(U["wes"]) if c["group"] == "New deals"] == ["uw:uw_walbrook", "new"]   # Wes: his own
    assert [c["id"] for c in a.choices(U["kelly"]) if c["group"] == "New deals"] == ["new"]
    assert a.choices(U["rakesh"])[-1]["id"] == "_general"


def test_a_question_on_a_new_deal(m):
    _uw(m)
    a = Asks(m)
    t = a.start(U["rakesh"], to="wes", pid="uw:uw_walbrook", text="Wes, has the seller signed the Walbrook contract?")
    assert t["property"] == "New deal · 1908 Walbrook Ave" and t["property_id"] == "_general" and t["property_key"] == "uw:uw_walbrook"
    rec = m.artifacts.find_one({"source_type": "message"})
    assert rec["property_ids"] == [] and rec["subject"].startswith("[New deal: 1908 Walbrook Ave]")     # read into General, named
    assert [x["thread_id"] for x in a.list_for(U["rakesh"], deal="uw_walbrook")] == [t["thread_id"]]
    assert a.list_for(U["rakesh"], deal="uw_evesham") == []
    with pytest.raises(LookupError):
        a.start(U["kelly"], to="rakesh", pid="uw:uw_evesham", text="q")                # not one Kelly may open


def test_another_new_address(m):
    a = Asks(m)
    with pytest.raises(ValueError):
        a.start(U["kelly"], to="rakesh", pid="new", text="q", address="Elm")           # needs a house number and street
    t = a.start(U["kelly"], to="rakesh", pid="new", text="Is this one worth a look?", address="  4410  Park Heights Ave, Baltimore ")
    assert t["property"] == "New deal · 4410 Park Heights Ave, Baltimore" and t["property_key"] == "new:4410 Park Heights Ave, Baltimore"


# ================================================================== 10. Wes's and Kelly's Today page
def _file_with_items(m):
    from mangotree.brain import partner_today
    old = partner_today.FROM - timedelta(days=3)
    new = partner_today.FROM + timedelta(hours=1)
    m.db["property_files"].insert_one({"property_id": "durham_st", "open_items": [
        {"id": "i-old", "title": "Old one", "owner": "kelly", "kind": "waiting", "status": "open", "added_at": old, "opened_at": old},
        {"id": "i-new", "title": "Send the electrical permit copy", "owner": "kelly", "kind": "waiting", "status": "open", "added_at": new, "opened_at": new,
         "due": datetime(2026, 12, 15, tzinfo=timezone.utc)},
        {"id": "i-new2", "title": "Confirm the drywall start", "owner": "kelly", "kind": "waiting", "status": "open", "added_at": new + timedelta(hours=1), "opened_at": new},
        {"id": "i-wes", "title": "Send the listing agreement", "owner": "wes", "kind": "waiting", "status": "open", "added_at": new, "opened_at": new},
        {"id": "i-rkb", "title": "Approve the bill", "owner": "manjunath", "kind": "action", "status": "open", "added_at": new, "opened_at": new},
        {"id": "i-done", "title": "Book the inspection", "owner": "kelly", "kind": "waiting", "status": "done", "added_at": new, "opened_at": new,
         "closed_at": new + timedelta(hours=2), "closed_note": "Kelly said it is booked for 21 Dec"},
    ]})
    m.db["property_files"].insert_one({"property_id": "varnum", "open_items": [
        {"id": "i-other", "title": "Not his property", "owner": "kelly", "kind": "waiting", "status": "open", "added_at": new, "opened_at": new}]})


def test_today_shows_only_their_own_new_to_dos(m):
    from mangotree.brain import partner_today
    from mangotree.brain.answers import Answers
    from mangotree.brain.store import BrainStore
    _file_with_items(m)
    at = partner_today.FROM + timedelta(days=1)
    out = partner_today.todos(BrainStore(m), Answers(m), U["kelly"], at=at)
    assert [r["id"] for r in out["open"]] == ["i-new", "i-new2"]               # not the old one, not Wes's, not RKB's, not another property; late first
    assert out["open"][0]["late"] is True and out["open"][1]["late"] is False
    assert [r["id"] for r in out["done"]] == ["i-done"] and out["done"][0]["closed_note"].startswith("Kelly said")
    assert [r["id"] for r in partner_today.todos(BrainStore(m), Answers(m), U["wes"], at=at)["open"]] == ["i-wes"]


def test_today_answers_are_read_like_email(m, monkeypatch):
    from mangotree.brain import partner_today
    _file_with_items(m)
    app = FastAPI()
    partner_today.install(app, m)
    who = {"u": U["kelly"]}
    monkeypatch.setattr(auth, "current_session", lambda request: dict(who["u"]))
    c = TestClient(app)
    r = c.post("/brain/partner/today/answer", json={"property_id": "durham_st", "item_id": "i-new", "text": "Attached in Buildertrend: permit E2026-11873."})
    assert r.status_code == 200
    rec = m.artifacts.find_one({"source_type": "message"})
    assert rec["channel"] == "todo" and rec["property_ids"] == ["durham_st"] and rec["direction"] == "received"
    assert rec["body_clean"].startswith("RKB's to-do for Kelly [i-new]: Send the electrical permit copy")
    assert "Kelly's answer: Attached in Buildertrend" in rec["body_clean"]
    got = c.get("/brain/partner/today").json()
    assert got["open"][0]["answer"]["text"].startswith("Attached in Buildertrend")
    for body, code in (({"property_id": "durham_st", "item_id": "i-old", "text": "x"}, 404),       # an old to-do
                       ({"property_id": "durham_st", "item_id": "i-wes", "text": "x"}, 404),       # Wes's
                       ({"property_id": "durham_st", "item_id": "i-rkb", "text": "x"}, 404),       # RKB's
                       ({"property_id": "durham_st", "item_id": "i-done", "text": "x"}, 409),      # closed
                       ({"property_id": "varnum", "item_id": "i-other", "text": "x"}, 404)):       # not his property
        assert c.post("/brain/partner/today/answer", json=body).status_code == code, body
    who["u"] = U["rakesh"]
    assert c.get("/brain/partner/today").status_code == 403
    who["u"] = U["duwayne"]
    assert c.get("/brain/partner/today").status_code == 403


def test_the_reading_is_told_who_owns_roi_to_dos():
    from mangotree.brain import prompts
    assert "Kelly owns everything on the construction" in prompts.EVENT_LEAN and "Kelly owns everything on the construction" in prompts.EVENT
