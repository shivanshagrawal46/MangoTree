"""Wes's and Kelly's answers on the weekly update (2026-12-16).

Their login on the RKB screens shows the weekly update with the questions written for them and ROI's
follow-ups; they answer each one there, in a box under it. The answers are shown to RKB on the same
page, under the question, with who wrote them and when.

What they write is their account, not RKB's word: an answer is kept here and shown, and nothing else
reads it. It is not a standing instruction, not a note on the property file, not a fact the chat or the
weekly writer builds on (his words: "the sayings of wes and kelly should not be used in remember or
something in chat as we are using the Rakesh sir words").
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from mangotree.storage.mongo import Mongo

#: Who may answer which questions: a person answers the questions written to them.
#: ROI's follow-ups are kept under "wes" (followlist.OWNERS) and either of them may answer.
FOLLOWUP_OWNER = "wes"
MAX_CHARS = 4000


def now() -> datetime:
    return datetime.now(timezone.utc)


class Answers:
    def __init__(self, mongo: Mongo):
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

    def answer_weekly(self, week: datetime, pid: str, to: str, index: int, question: str, text: str, user: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        """Save (or, with empty text, take back) one answer to one weekly question."""
        return self._save("weekly", self.weekly_key(week, pid, to, index), text, user,
                          {"week": week, "property_id": pid, "to": to, "index": index, "question": question})

    def answer_followup(self, key: str, title: str, pid: Optional[str], text: str, user: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        return self._save("followup", key, text, user, {"property_id": pid, "title": title})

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
