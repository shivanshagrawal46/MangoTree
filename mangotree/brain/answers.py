"""Wes's and Kelly's answers on the weekly update (2026-12-16).

Their login on the RKB screens shows the weekly update with the questions written for them and ROI's
follow-ups; they answer each one there, in a box under it. The answers are shown to RKB on the same
page, under the question, with who wrote them and when.

Each answer is also filed as a record, the way their email is (``messages.py``; his words, 2026-12-16:
"they are not giving in the email just directly into our platform but they are used just as we get the
emails from them"): the reading takes it into the property file, and the chat, the next weekly update
and the follow-ups see it. It stays their account, never RKB's rule: nothing they write becomes a
standing instruction or is remembered as one ("we are using the Rakesh sir words").
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from mangotree.core.logging import logger
from mangotree.storage.mongo import Mongo

from . import messages
from .store import name_of

#: Who may answer which questions: a person answers the questions written to them.
#: ROI's follow-ups are kept under "wes" (followlist.OWNERS) and either of them may answer.
FOLLOWUP_OWNER = "wes"
MAX_CHARS = 4000


def now() -> datetime:
    return datetime.now(timezone.utc)


class Answers:
    def __init__(self, mongo: Mongo):
        self.mongo = mongo
        self.coll = mongo.db["partner_answers"]

    def ensure_indexes(self) -> None:
        self.coll.create_index([("kind", 1), ("key", 1)], unique=True, name="ux_kind_key")

    @staticmethod
    def weekly_key(week: datetime, pid: str, to: str, index: int) -> str:
        return f"{week:%Y-%m-%d}|{pid}|{to}|{index}"

    def _save(self, kind: str, key: str, text: str, user: Dict[str, Any], extra: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        text = (text or "").strip()[:MAX_CHARS]
        if not text:
            self.coll.delete_one({"kind": kind, "key": key})
            return None
        doc = {"kind": kind, "key": key, "text": text, "by": user.get("user_id"), "by_name": user.get("name") or user.get("user_id"), "at": now(), **extra}
        self.coll.update_one({"kind": kind, "key": key}, {"$set": doc}, upsert=True)
        return doc

    def _file(self, kind: str, key: str, doc: Optional[Dict[str, Any]], *, pid: Optional[str], subject: str, said: str, thread_key: str) -> None:
        """The answer as a record the reading takes in like an email; taken back, the unread record goes."""
        mkey = f"answer|{kind}|{key}"
        try:
            if not doc:
                messages.unfile(self.mongo, mkey)
                return
            who = doc.get("by") or ""
            name = messages.PEOPLE.get(who, {}).get("name") or doc.get("by_name") or who
            messages.file_message(self.mongo, key=mkey, channel=kind, by=who, to=["rakesh", "manjunath"], pid=pid,
                                  subject=subject, text=f"{said}\n\n{name}'s answer: {doc['text']}", thread_key=thread_key, at=doc.get("at"))
        except Exception:
            # The answer itself is saved and shown; only its reading is missed. Logged to be put right.
            logger.exception("answer %s not filed as a record", key)

    def answer_weekly(self, week: datetime, pid: str, to: str, index: int, question: str, text: str, user: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        """Save (or, with empty text, take back) one answer to one weekly question."""
        key = self.weekly_key(week, pid, to, index)
        doc = self._save("weekly", key, text, user, {"week": week, "property_id": pid, "to": to, "index": index, "question": question})
        asked = messages.PEOPLE.get(to, {}).get("name") or to
        self._file("weekly", key, doc, pid=pid, thread_key=f"weekly:{week:%Y-%m-%d}:{pid}",
                   subject=f"{name_of(pid)} — weekly update of the week of {week:%d %b %Y}: answers",
                   said=f"RKB's question {index + 1} to {asked} on the weekly update of the week of {week:%d %b %Y}: {question}")
        return doc

    def answer_followup(self, key: str, title: str, pid: Optional[str], text: str, user: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        doc = self._save("followup", key, text, user, {"property_id": pid, "title": title})
        self._file("followup", key, doc, pid=pid, thread_key=f"followup:{key}", subject=f"Follow-up: {title}"[:200],
                   said=f"RKB's follow-up: {title}")
        return doc

    def answer_todo(self, pid: str, item: Dict[str, Any], text: str, user: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        """Wes or Kelly answers one of their to-dos on their Today page (2026-12-16). Read like their email: the next
        reading closes the to-do when the answer settles it, or says in it what is still to be shown."""
        key = f"{pid}|{item['id']}"
        doc = self._save("todo", key, text, user, {"property_id": pid, "item_id": item["id"], "title": item.get("title")})
        name = messages.PEOPLE.get(user.get("user_id") or "", {}).get("name") or user.get("name") or ""
        said = f"RKB's to-do for {name} [{item['id']}]: {item.get('title')}" + (f" — {item['detail']}" if item.get("detail") else "")
        self._file("todo", key, doc, pid=pid, thread_key=f"todo:{pid}:{item['id']}", subject=f"To-do: {item.get('title')}"[:200], said=said)
        return doc

    def todos_for(self, keys: List[str]) -> Dict[str, Dict[str, Any]]:
        return {d["key"]: self._view(d) for d in self.coll.find({"kind": "todo", "key": {"$in": list(keys)}}, {"_id": 0})}

    @staticmethod
    def _view(d: Dict[str, Any]) -> Dict[str, Any]:
        return {k: d.get(k) for k in ("text", "by", "by_name", "at")}

    def weekly_for(self, week: datetime) -> Dict[str, Dict[str, Dict[str, Any]]]:
        """{property_id: {"<to>|<index>": answer}} for one week."""
        out: Dict[str, Dict[str, Dict[str, Any]]] = {}
        for d in self.coll.find({"kind": "weekly", "week": week}, {"_id": 0}):
            out.setdefault(d["property_id"], {})[f"{d['to']}|{d['index']}"] = self._view(d)
        return out

    def followups_for(self, keys: List[str]) -> Dict[str, Dict[str, Any]]:
        return {d["key"]: self._view(d) for d in self.coll.find({"kind": "followup", "key": {"$in": list(keys)}}, {"_id": 0})}


def attach_weekly(rows: List[Dict[str, Any]], answers: Dict[str, Dict[str, Dict[str, Any]]]) -> None:
    """Put each answer under its question: asks[to]["answers"] = {index: answer}."""
    for r in rows:
        got = answers.get(r.get("property_id")) or {}
        for to, a in (r.get("asks") or {}).items():
            a["answers"] = {str(i): got[f"{to}|{i}"] for i in range(len(a.get("questions") or [])) if f"{to}|{i}" in got}


def for_partner(rows: List[Dict[str, Any]], user: Dict[str, Any]) -> List[Dict[str, Any]]:
    """The weekly update as Wes's or Kelly's login sees it: their properties; the questions RKB wrote for
    them, and for the other one (both ROI), without the email drafts behind them."""
    seen = set(user.get("property_ids") or [])
    out = []
    for r in rows:
        if r.get("property_id") not in seen:
            continue
        r = dict(r)
        r["asks"] = {to: {k: v for k, v in a.items() if k in ("questions", "answers")} for to, a in (r.get("asks") or {}).items()}
        out.append(r)
    return out
