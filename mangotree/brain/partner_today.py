"""Wes's and Kelly's Today page (2026-12-16): their own to-dos, and an answer box under each.

His words: "they have to have their to dos update, no old to dos only new from now". So the page holds only
to-dos added to the files from ``FROM`` on (the 52 of Wes's and 18 of Kelly's open before then are not shown),
owned by the person signed in, on their own properties and General.

They do not tick a to-do done: their word is their account. They answer it; the answer is filed like their
email (``Answers.answer_todo``) and the next reading (6 and 11 am ET) closes the to-do when the answer settles it
or the records show it done, or says in it what is still to be shown. A to-do closed in the last 14 days stays
on the page under Done, with the reason. They are not on RKB's Team page (his word, 2026-12-16).
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

from mangotree.api import data
from mangotree.api.auth import CurrentViewer, is_partner, may_see
from mangotree.core import eastern
from mangotree.storage.mongo import Mongo

from . import config as bc
from .answers import Answers
from .store import BrainStore, name_of

#: 16 Dec 2026, 5:00 pm ET: "only new from now".
FROM = datetime(2026, 12, 16, 22, 0, tzinfo=timezone.utc)
DONE_DAYS = 14


def _aware(d: Any) -> Optional[datetime]:
    if not isinstance(d, datetime):
        return None
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def todos(store: BrainStore, answers: Answers, user: Dict[str, Any], *, at: Optional[datetime] = None) -> Dict[str, Any]:
    uid = user["user_id"]
    at = at or datetime.now(timezone.utc)
    today = eastern.to_et(at).date()
    pids = [p for p in (user.get("property_ids") or []) if may_see(user, p)] + [bc.GENERAL_ID]
    open_, done = [], []
    for f in store.files.find({"property_id": {"$in": pids}}, {"property_id": 1, "open_items": 1}):
        for i in f.get("open_items") or []:
            added = _aware(i.get("added_at")) or _aware(i.get("opened_at"))
            if i.get("owner") != uid or not added or added < FROM:
                continue
            due = _aware(i.get("due"))
            row = {"property_id": f["property_id"], "property": name_of(f["property_id"]), "id": i["id"], "title": i.get("title"),
                   "detail": i.get("detail") or "", "kind": i.get("kind"), "due": due, "added_at": added,
                   "late": bool(due and due.date() < today and i.get("status") == "open"), "status": i.get("status"),
                   "closed_at": _aware(i.get("closed_at")), "closed_note": i.get("closed_note") or ""}
            if i.get("status") == "open":
                open_.append(row)
            elif row["closed_at"] and row["closed_at"] >= at - timedelta(days=DONE_DAYS):
                done.append(row)
    got = answers.todos_for([f"{r['property_id']}|{r['id']}" for r in open_ + done])
    for r in open_ + done:
        r["answer"] = got.get(f"{r['property_id']}|{r['id']}")
    far = datetime(9999, 1, 1, tzinfo=timezone.utc)
    open_.sort(key=lambda r: (not r["late"], r["due"] or far, -r["added_at"].timestamp()))
    done.sort(key=lambda r: r["closed_at"], reverse=True)
    return {"open": open_, "done": done, "since": FROM}


class TodoAnswer(BaseModel):
    property_id: str
    item_id: str
    text: str = ""


def install(app: FastAPI, mongo: Mongo) -> None:
    store, answers = BrainStore(mongo), Answers(mongo)

    def _partner(user: Dict[str, Any]) -> Dict[str, Any]:
        if not is_partner(user):
            raise HTTPException(403, "this page is for Wes's and Kelly's logins")
        return user

    @app.get("/brain/partner/today")
    def partner_today(user=CurrentViewer):
        return data.clean(todos(store, answers, _partner(user)))

    @app.post("/brain/partner/today/answer")
    def partner_today_answer(body: TodoAnswer, user=CurrentViewer):
        """Their answer to one of their own open to-dos (empty text takes it back while it is unread)."""
        user = _partner(user)
        if not may_see(user, body.property_id):
            raise HTTPException(404, "no such to-do")
        f = store.files.find_one({"property_id": body.property_id}, {"open_items": 1}) or {}
        item = next((i for i in f.get("open_items") or [] if i.get("id") == body.item_id), None)
        added = _aware((item or {}).get("added_at"))
        if not item or item.get("owner") != user["user_id"] or not added or added < FROM:
            raise HTTPException(404, "no such to-do")
        if item.get("status") != "open":
            raise HTTPException(409, "this to-do is already closed")
        return data.clean({"answer": answers.answer_todo(body.property_id, item, body.text, user)})
