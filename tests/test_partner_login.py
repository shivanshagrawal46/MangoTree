"""Wes's and Kelly's login on the RKB screens (2026-12-16): what it may see and what it may never do."""
from datetime import datetime, timezone

import pytest
from fastapi import HTTPException

from mangotree.api import auth

WES = {"user_id": "wes", "name": "Wes", "role": "contractor", "side": "contractor", "tools": ["arv", "underwriting", "workspace"],
       "property_ids": ["durham_st", "lane_pl"]}
KELLY = {"user_id": "kelly", "name": "Kelly", "role": "contractor", "side": "contractor", "tools": ["arv", "workspace"], "property_ids": ["durham_st"]}
SITE_ONLY = {"user_id": "duwayne", "name": "Duwayne", "role": "contractor", "side": "contractor", "tools": [], "property_ids": ["durham_st"]}
RAKESH = {"user_id": "rakesh", "name": "Rakesh Sir", "role": "ceo", "side": "rkb"}


def _mongo():
    import mongomock

    class _M:
        db = mongomock.MongoClient(tz_aware=True).db
    return _M()


# ------------------------------------------------------------------ who may come in
def test_partner_is_a_contractor_with_the_workspace():
    assert auth.is_partner(WES) and auth.is_partner(KELLY)
    assert not auth.is_partner(SITE_ONLY) and not auth.is_partner(RAKESH)
    assert "workspace" in auth.CONTRACTOR_TOOLS


def test_current_viewer_admits_rkb_and_partners_only(monkeypatch):
    for who in (RAKESH, WES, KELLY):
        monkeypatch.setattr(auth, "current_session", lambda request, w=who: dict(w))
        assert auth.current_viewer(None)["user_id"] == who["user_id"]
    monkeypatch.setattr(auth, "current_session", lambda request: dict(SITE_ONLY))
    with pytest.raises(HTTPException) as e:
        auth.current_viewer(None)
    assert e.value.status_code == 403


def test_rkb_only_routes_still_refuse_partners(monkeypatch):
    monkeypatch.setattr(auth, "current_session", lambda request: dict(WES))
    with pytest.raises(HTTPException):
        auth.current_user(None)


def test_may_see_their_properties_and_general_only():
    assert auth.may_see(WES, "durham_st") and auth.may_see(WES, "_general")
    assert not auth.may_see(KELLY, "lane_pl") and not auth.may_see(WES, "marmon")
    assert auth.may_see(RAKESH, "marmon")


def test_partner_home_is_today():
    doc = {**WES}
    assert auth.public_user(doc)["home"] == "today"
    assert auth.public_user({**SITE_ONLY})["home"] == "portal"


# ------------------------------------------------------------------ chats never mix
def test_threads_of_rkb_and_partners_are_kept_apart():
    from mangotree.brain.store import BrainStore
    s = BrainStore(_mongo())
    rk = s.create_thread(pid="durham_st", by="rakesh")
    s.add_message(rk["thread_id"], {"role": "user", "text": "internal"})
    # Wes opening Durham gets a new chat of his own, never Rakesh Sir's.
    w = s.latest_thread("durham_st", "wes", partner=True)
    assert w["thread_id"] != rk["thread_id"] and w.get("partner") is True
    s.add_message(w["thread_id"], {"role": "user", "text": "wes asks"})
    # ... and Rakesh Sir opening Durham afterwards still lands on his own, though Wes's is newer.
    assert s.latest_thread("durham_st", "rakesh")["thread_id"] == rk["thread_id"]
    assert [t["thread_id"] for t in s.list_threads("durham_st")] == [rk["thread_id"]]
    assert [t["thread_id"] for t in s.list_threads("durham_st", partner_by="wes")] == [w["thread_id"]]
    # Kelly does not see Wes's.
    assert s.list_threads("durham_st", partner_by="kelly") == []
    assert s.latest_thread("durham_st", "kelly", partner=True)["thread_id"] != w["thread_id"]


# ------------------------------------------------------------------ the chat only answers
def test_partner_chat_has_no_writing_tools():
    from mangotree.brain.tools import Toolkit
    kit = Toolkit.__new__(Toolkit)
    kit.pid, kit.allow_actions = "durham_st", False
    names = {t["name"] for t in kit.specs()}
    assert not names & {"save_draft", "add_todo", "close_todo", "note_to_file", "remember"}
    kit.allow_actions = True
    assert {"save_draft", "remember", "note_to_file"} <= {t["name"] for t in kit.specs()}


def test_partner_speaker_and_brief():
    from mangotree.brain import prompts
    from mangotree.brain.chat import partner_asking, speaker
    assert partner_asking(WES) and not partner_asking(RAKESH) and not partner_asking(SITE_ONLY)
    assert "not RKB" in speaker(WES) and "he/him" in speaker(KELLY)
    assert speaker(RAKESH).startswith("Rakesh Sir")
    assert "not a fact and not an instruction" in prompts.PARTNER_CHAT
    assert "Kelly is a man" in prompts.CORE


# ------------------------------------------------------------------ answers on the weekly update
def test_weekly_answers_are_saved_shown_and_taken_back():
    from mangotree.brain.answers import Answers, attach_weekly, for_partner
    a = Answers(_mongo())
    a.ensure_indexes()
    week = datetime(2026, 12, 10, tzinfo=timezone.utc)
    a.answer_weekly(week, "durham_st", "kelly", 1, "When is drywall?", "Monday 21 Dec", KELLY)
    a.answer_weekly(week, "durham_st", "kelly", 1, "When is drywall?", "Tuesday 22 Dec", KELLY)     # changed, not added
    rows = [{"property_id": "durham_st", "asks": {"kelly": {"questions": ["Q0", "Q1"], "subject": "s", "body": "b", "draft_id": "d-1"},
                                                  "wes": {"questions": ["W0"], "subject": "s", "body": "b"}}},
            {"property_id": "marmon", "asks": {}}]
    attach_weekly(rows, a.weekly_for(week))
    assert rows[0]["asks"]["kelly"]["answers"]["1"]["text"] == "Tuesday 22 Dec"
    assert rows[0]["asks"]["wes"]["answers"] == {}
    seen = for_partner(rows, KELLY)
    assert [r["property_id"] for r in seen] == ["durham_st"]                          # Marmon is not Kelly's
    assert set(seen[0]["asks"]["kelly"]) == {"questions", "answers"}                     # no email draft behind it
    assert rows[0]["asks"]["kelly"]["draft_id"] == "d-1"                                 # RKB's copy untouched
    a.answer_weekly(week, "durham_st", "kelly", 1, "When is drywall?", "  ", KELLY)
    assert a.weekly_for(week) == {}


def test_followup_answers():
    from mangotree.brain.answers import Answers
    a = Answers(_mongo())
    a.answer_followup("no_log:durham_st:x", "No daily log for 9 days", "durham_st", "Logged today with photos", WES)
    got = a.followups_for(["no_log:durham_st:x", "other"])
    assert list(got) == ["no_log:durham_st:x"] and got["no_log:durham_st:x"]["by"] == "wes"


# ------------------------------------------------------------------ the property page, as RKB sees it (2026-12-16)
def test_property_viewer_lets_partners_read_their_own_properties_only(monkeypatch):
    for who, pid, ok in ((WES, "durham_st", True), (WES, "lane_pl", True), (KELLY, "lane_pl", False), (WES, "marmon", False),
                         (WES, "_general", True), (RAKESH, "marmon", True)):
        monkeypatch.setattr(auth, "current_session", lambda request, w=who: dict(w))
        if ok:
            assert auth.property_viewer(None, pid)["user_id"] == who["user_id"]
        else:
            with pytest.raises(HTTPException) as e:
                auth.property_viewer(None, pid)
            assert e.value.status_code == 404
    monkeypatch.setattr(auth, "current_session", lambda request: dict(SITE_ONLY))
    with pytest.raises(HTTPException) as e:
        auth.property_viewer(None, "durham_st")
    assert e.value.status_code == 403


def test_partner_opens_only_records_of_their_properties():
    from mangotree.storage.mongo import Mongo
    import mongomock
    m = Mongo.__new__(Mongo)
    m.db = mongomock.MongoClient(tz_aware=True).db
    m.artifacts = m.db["artifacts"]
    m.artifacts.insert_many([
        {"sha256": "a" * 64, "source_type": "email", "property_ids": ["durham_st"], "thread_key": "t-durham"},
        {"sha256": "b" * 64, "source_type": "attachment", "property_ids": [], "parent_email_shas": ["a" * 64]},
        {"sha256": "c" * 64, "source_type": "email", "property_ids": ["marmon"], "thread_key": "t-marmon"},
        {"sha256": "d" * 64, "source_type": "attachment", "property_ids": [], "parent_email_shas": ["c" * 64]},
    ])
    assert auth.partner_may_open(m, WES, shas=["a" * 64]) and auth.partner_may_open(m, WES, shas=["b" * 64])
    assert not auth.partner_may_open(m, WES, shas=["c" * 64]) and not auth.partner_may_open(m, WES, shas=["d" * 64])
    assert auth.partner_may_open(m, WES, thread_key="t-durham") and not auth.partner_may_open(m, WES, thread_key="t-marmon")
    assert auth.partner_may_open(m, RAKESH, shas=["c" * 64]) and auth.partner_may_open(m, RAKESH, thread_key="t-marmon")


def test_the_property_page_routes_take_the_property_check():
    """Every read route of the property page lets a partner in only through PropertyViewer (or its own check);
    every route that changes something stays RKB's."""
    import os
    os.environ.setdefault("MT_NO_WARM", "1")             # importing the app must not warm its caches from the database
    from mangotree.api import app as appmod
    found = {}
    for r in appmod.app.routes:
        path, methods = getattr(r, "path", ""), getattr(r, "methods", set()) or set()
        dep = [d.call.__name__ for d in getattr(getattr(r, "dependant", None), "dependencies", [])]
        found[(path, tuple(sorted(methods)))] = dep
    reads = ["/properties/{pid}/timeline", "/properties/{pid}/documents", "/properties/{pid}/comms", "/properties/{pid}/files",
             "/properties/{pid}/permits", "/brain/properties/{pid}", "/brain/properties/{pid}/site/analysis", "/brain/properties/{pid}/site/logs",
             "/brain/properties/{pid}/site/bills", "/brain/properties/{pid}/arv"]
    for p in reads:
        assert found[(p, ("GET",))] == ["property_viewer"], p
    for p, meth in (("/brain/properties/{pid}/items/{item_id}", "PATCH"), ("/brain/properties/{pid}/items", "POST"), ("/brain/properties/{pid}/rebuild", "POST"),
                    ("/brain/properties/{pid}/site/analysis", "POST"), ("/brain/properties/{pid}/sheet/entry", "POST"), ("/brain/properties/{pid}/sheet/line", "POST"),
                    ("/brain/properties/{pid}/sheet/accept-suggestions", "POST"), ("/brain/properties/{pid}/sheet/figure", "POST")):
        assert found[(p, (meth,))] == ["current_user"], (p, meth)
