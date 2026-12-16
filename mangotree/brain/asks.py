"""Ask ROI / Ask RKB (2026-12-16): questions between RKB and ROI Blocks, written inside MangoTree.

His rules, word for word in substance:

* RKB's logins see it in the menu as "Ask ROI"; Wes's and Kelly's as "Ask RKB".
* Who may ask whom: Rakesh Sir — Manjunath Sir, Wes, Kelly, Shivansh; Manjunath Sir — Wes and Kelly;
  Wes and Kelly — Rakesh Sir, Shivansh and Manjunath Sir. Shivansh, like Rakesh Sir, may ask anyone
  ("shivansh can see everything as well").
* Rakesh Sir and Shivansh see every conversation; everyone else sees the ones they are in.
* Every question is tied to one property, or to General.
* "all that conversations should also be seen by our system they are like the email conversations": each
  message is filed as a record (``messages.py``) and read into the property file like an email.

Wes and Kelly do not ask each other. Someone in a conversation answers in it; Rakesh Sir and Shivansh may
answer in any conversation, and then are in it. No email notice is sent: the menu shows the count unread.

Collections: ``ask_threads`` (one per conversation), ``ask_messages`` (one per message).
"""
from __future__ import annotations

import re
import secrets
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

from mangotree.api import data
from mangotree.api.auth import CurrentViewer, is_contractor, is_partner, may_see
from mangotree.core.logging import logger
from mangotree.storage.mongo import Mongo

from . import config as bc
from . import messages
from .store import active_property_ids, name_of

CAN_ASK: Dict[str, List[str]] = {
    "rakesh": ["kelly", "wes", "manjunath", "shivansh"],      # Kelly first: construction questions are his
    "shivansh": ["kelly", "wes", "rakesh", "manjunath"],
    "manjunath": ["kelly", "wes"],
    "wes": ["rakesh", "manjunath", "shivansh"],
    "kelly": ["rakesh", "manjunath", "shivansh"],
}
SEES_ALL = {"rakesh", "shivansh"}
MAX_CHARS = 6000


def now() -> datetime:
    return datetime.now(timezone.utc)


def _id(prefix: str) -> str:
    return f"{prefix}-{secrets.token_hex(5)}"


def _headline(text: str, limit: int = 70) -> str:
    """A subject from the question itself: its first line, cut at a word."""
    first = " ".join(text.strip().splitlines()[0].split()) if text.strip() else ""
    if len(first) <= limit:
        return first
    return first[:limit].rsplit(" ", 1)[0].rstrip(",;:") + "…"


def _street(address: str) -> str:
    """The house number and the street's name, without a direction: "1908 Walbrook Ave, Baltimore" → "1908 walbrook"."""
    words = [w for w in re.findall(r"[a-z0-9]+", str(address or "").lower())
             if w not in ("n", "s", "e", "w", "ne", "nw", "se", "sw", "north", "south", "east", "west")]
    return " ".join(words[:2])                     # "308 East 21st Street" and "308 E 21st St" → "308 21st"


def person(uid: str) -> Dict[str, str]:
    return {"id": uid, "name": (messages.PEOPLE.get(uid) or {}).get("name") or uid, "side": messages.side(uid)}


class Asks:
    def __init__(self, mongo: Mongo):
        self.mongo = mongo
        self.threads = mongo.db["ask_threads"]
        self.msgs = mongo.db["ask_messages"]

    def ensure_indexes(self) -> None:
        self.threads.create_index("thread_id", unique=True, name="ux_thread")
        self.threads.create_index([("people", 1), ("updated_at", -1)], name="ix_people_updated")
        self.msgs.create_index([("thread_id", 1), ("at", 1)], name="ix_thread_at")

    # ------------------------------------------------------------ who
    @staticmethod
    def uses(user: Dict[str, Any]) -> bool:
        return user.get("user_id") in CAN_ASK

    @staticmethod
    def sees(user: Dict[str, Any], t: Dict[str, Any]) -> bool:
        uid = user.get("user_id")
        return uid in SEES_ALL or uid in (t.get("people") or [])

    @staticmethod
    def may_write(user: Dict[str, Any], t: Dict[str, Any]) -> bool:
        uid = user.get("user_id")
        return uid in (t.get("people") or []) or uid in SEES_ALL

    @staticmethod
    def properties(user: Dict[str, Any]) -> List[Dict[str, str]]:
        """The properties a question may be tied to: a partner's own, RKB's every active one; then General."""
        ids = [p for p in active_property_ids() if p != bc.GENERAL_ID and may_see(user, p)]
        rows = sorted(({"id": p, "name": name_of(p), "group": "Properties"} for p in ids), key=lambda r: r["name"])
        return rows + [{"id": bc.GENERAL_ID, "name": bc.GENERAL_NAME, "group": "General"}]

    def new_deals(self, user: Dict[str, Any]) -> List[Dict[str, str]]:
        """New deals not yet properties (2026-12-16, "what if the question is for new property"): the underwriting
        files this login may open (RKB: all; Wes: his own), without test files and those already a property;
        then "another new address", typed in."""
        q: Dict[str, Any] = {"created_by": user["user_id"]} if is_contractor(user) else {}
        known = {_street(name_of(p)) for p in active_property_ids()}
        out: List[Dict[str, str]] = []
        for f in self.mongo.db["uw_files"].find(q, {"file_id": 1, "facts.address": 1}).sort("created_at", -1).limit(60):
            addr = str(((f.get("facts") or {}).get("address")) or "").strip()
            if not addr or addr.upper().startswith("TEST") or _street(addr) in known:
                continue
            out.append({"id": f"uw:{f['file_id']}", "name": addr.split(",")[0].strip(), "full": addr, "group": "New deals"})
        return out + [{"id": "new", "name": "Another new address…", "group": "New deals"}]

    def choices(self, user: Dict[str, Any]) -> List[Dict[str, str]]:
        props = self.properties(user)
        return props[:-1] + self.new_deals(user) + props[-1:]

    # ------------------------------------------------------------ views
    def _view(self, t: Dict[str, Any], uid: str) -> Dict[str, Any]:
        unread = uid in (t.get("people") or []) and t.get("last_by") != uid and self._seen(t, uid) < (t.get("count") or 0)
        deal = t.get("deal") or None
        key = (f"uw:{deal['uw_file_id']}" if deal.get("uw_file_id") else f"new:{deal['address']}") if deal else t.get("property_id")
        label = f"New deal · {deal['address']}" if deal else name_of(t.get("property_id") or bc.GENERAL_ID)
        return {"thread_id": t["thread_id"], "property_id": t.get("property_id"), "property": label, "property_key": key, "deal": deal,
                "subject": t.get("subject"), "from": person(t["from"]), "to": person(t["to"]),
                "people": [person(p) for p in t.get("people") or []], "count": t.get("count") or 0,
                "last_by": person(t["last_by"]) if t.get("last_by") else None, "last_text": t.get("last_text") or "",
                "created_at": t.get("created_at"), "updated_at": t.get("updated_at"), "unread": bool(unread),
                "answered": bool(t.get("answered"))}

    def list_for(self, user: Dict[str, Any], *, deal: str = "") -> List[Dict[str, Any]]:
        uid = user["user_id"]
        q: Dict[str, Any] = {} if uid in SEES_ALL else {"people": uid}
        if deal:
            q["deal.uw_file_id"] = deal
        return [self._view(t, uid) for t in self.threads.find(q, {"_id": 0}).sort("updated_at", -1).limit(400)]

    @staticmethod
    def _seen(t: Dict[str, Any], uid: str) -> int:
        """How many of the conversation's messages this person has seen (``read`` holds a count, not a time:
        two messages can share a clock tick)."""
        v = (t.get("read") or {}).get(uid)
        return int(v) if isinstance(v, (int, float)) else 0

    def unread(self, user: Dict[str, Any]) -> int:
        uid = user["user_id"]
        return sum(1 for t in self.threads.find({"people": uid, "last_by": {"$ne": uid}}, {"count": 1, "read": 1})
                   if self._seen(t, uid) < (t.get("count") or 0))

    def get(self, thread_id: str, user: Dict[str, Any]) -> Dict[str, Any]:
        t = self.threads.find_one({"thread_id": thread_id}, {"_id": 0})
        if not t or not self.sees(user, t):
            raise KeyError(thread_id)
        uid = user["user_id"]
        if uid in (t.get("people") or []):
            self.threads.update_one({"thread_id": thread_id}, {"$set": {f"read.{uid}": t.get("count") or 0}})
        msgs = [{"id": m["msg_id"], "by": person(m["by"]), "at": m["at"], "text": m["text"]}
                for m in self.msgs.find({"thread_id": thread_id}, {"_id": 0}).sort("at", 1)]
        return {**self._view(t, uid), "unread": False, "messages": msgs, "can_write": self.may_write(user, t)}

    # ------------------------------------------------------------ writing
    def _file(self, t: Dict[str, Any], msg: Dict[str, Any]) -> None:
        """The message as a record, read into the property file like an email."""
        try:
            to = [p for p in t["people"] if p != msg["by"]]
            deal = t.get("deal") or {}
            subject = t.get("subject") or "Question"
            if deal:      # a new deal has no file of its own yet: it is read into General, named in the subject
                subject = f"[New deal: {deal.get('address')}] {subject}"
            messages.file_message(self.mongo, key=f"ask|{msg['msg_id']}", channel="ask", by=msg["by"], to=to,
                                  pid=t.get("property_id"), subject=subject, text=msg["text"],
                                  thread_key=f"ask:{t['thread_id']}", at=msg["at"])
        except Exception:
            logger.exception("ask message %s not filed as a record", msg.get("msg_id"))

    def start(self, user: Dict[str, Any], *, to: str, pid: str, text: str, subject: str = "", address: str = "") -> Dict[str, Any]:
        uid = user["user_id"]
        if to not in CAN_ASK.get(uid, []):
            raise PermissionError(f"{person(uid)['name']} cannot ask {person(to)['name']} here")
        allowed = {p["id"]: p for p in self.choices(user)}
        if pid not in allowed:
            raise LookupError(pid)
        deal = None
        if pid.startswith("uw:"):
            deal = {"uw_file_id": pid[3:], "address": allowed[pid]["name"]}
        elif pid == "new":
            address = " ".join((address or "").split())[:160]
            if len(address) < 5 or not re.search(r"\d", address):
                raise ValueError("write the new property's address (house number and street)")
            deal = {"uw_file_id": None, "address": address}
        if deal:
            pid = bc.GENERAL_ID
        text = (text or "").strip()[:MAX_CHARS]
        if not text:
            raise ValueError("write the question")
        subject = " ".join((subject or "").split())[:140] or _headline(text)
        at = now()
        t = {"thread_id": _id("ask"), "property_id": pid, "deal": deal, "subject": subject, "from": uid, "to": to, "people": [uid, to],
             "created_at": at, "updated_at": at, "last_by": uid, "last_text": text[:300], "count": 1, "read": {uid: 1}, "answered": False}
        msg = {"msg_id": _id("m"), "thread_id": t["thread_id"], "by": uid, "at": at, "text": text}
        self.threads.insert_one(dict(t))
        self.msgs.insert_one(dict(msg))
        self._file(t, msg)
        return self.get(t["thread_id"], user)

    def reply(self, thread_id: str, user: Dict[str, Any], text: str) -> Dict[str, Any]:
        t = self.threads.find_one({"thread_id": thread_id}, {"_id": 0})
        if not t or not self.sees(user, t):
            raise KeyError(thread_id)
        if not self.may_write(user, t):
            raise PermissionError("only the people in this conversation answer in it")
        text = (text or "").strip()[:MAX_CHARS]
        if not text:
            raise ValueError("write the answer")
        uid, at = user["user_id"], now()
        last = t.get("updated_at")
        if last and last.tzinfo and at < last + timedelta(milliseconds=1):
            # The database keeps milliseconds: a message is always after the one before, so the conversation reads in order.
            at = last + timedelta(milliseconds=1)
        msg = {"msg_id": _id("m"), "thread_id": thread_id, "by": uid, "at": at, "text": text}
        self.msgs.insert_one(dict(msg))
        people = t["people"] if uid in t["people"] else [*t["people"], uid]
        sets = {"updated_at": at, "last_by": uid, "last_text": text[:300], "people": people, f"read.{uid}": (t.get("count") or 0) + 1}
        if uid != t["from"]:
            sets["answered"] = True
        self.threads.update_one({"thread_id": thread_id}, {"$set": sets, "$inc": {"count": 1}})
        self._file({**t, "people": people}, msg)
        return self.get(thread_id, user)


class StartBody(BaseModel):
    to: str
    property_id: str
    text: str
    subject: Optional[str] = ""
    address: Optional[str] = ""


class ReplyBody(BaseModel):
    text: str


def install(app: FastAPI, mongo: Mongo) -> None:
    asks = Asks(mongo)
    try:
        asks.ensure_indexes()
    except Exception:
        logger.exception("ask indexes not made")

    def _user(user: Dict[str, Any]) -> Dict[str, Any]:
        if not Asks.uses(user):
            raise HTTPException(403, "Ask ROI / Ask RKB is not open to this login")
        return user

    @app.get("/brain/ask")
    def ask_list(deal: str = "", user=CurrentViewer):
        user = _user(user)
        uid = user["user_id"]
        return data.clean({"me": person(uid), "label": "Ask RKB" if is_partner(user) else "Ask ROI", "sees_all": uid in SEES_ALL,
                           "can_ask": [person(p) for p in CAN_ASK[uid]], "properties": asks.choices(user),
                           "threads": asks.list_for(user, deal=deal), "unread": asks.unread(user)})

    @app.get("/brain/ask/unread")
    def ask_unread(user=CurrentViewer):
        return {"unread": asks.unread(user) if Asks.uses(user) else 0}

    @app.get("/brain/ask/{thread_id}")
    def ask_get(thread_id: str, user=CurrentViewer):
        try:
            return data.clean(asks.get(thread_id, _user(user)))
        except KeyError:
            raise HTTPException(404, "no such conversation")

    @app.post("/brain/ask")
    def ask_start(body: StartBody, user=CurrentViewer):
        try:
            return data.clean(asks.start(_user(user), to=body.to, pid=body.property_id, text=body.text, subject=body.subject or "",
                                         address=body.address or ""))
        except PermissionError as exc:
            raise HTTPException(403, str(exc))
        except LookupError:
            raise HTTPException(404, "choose one of your properties, or General")
        except ValueError as exc:
            raise HTTPException(400, str(exc))

    @app.post("/brain/ask/{thread_id}/reply")
    def ask_reply(thread_id: str, body: ReplyBody, user=CurrentViewer):
        try:
            return data.clean(asks.reply(thread_id, _user(user), body.text))
        except KeyError:
            raise HTTPException(404, "no such conversation")
        except PermissionError as exc:
            raise HTTPException(403, str(exc))
        except ValueError as exc:
            raise HTTPException(400, str(exc))
