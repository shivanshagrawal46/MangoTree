"""What people write to each other inside MangoTree, filed as records the way an email is (2026-12-16).

Two things are written inside the system rather than emailed:

* Ask ROI / Ask RKB — questions and answers between RKB (Rakesh Sir, Shivansh, Manjunath Sir) and
  ROI Blocks (Wes, Kelly), each conversation tied to one property or to General (``asks.py``);
* Wes's and Kelly's answers on the weekly update, to RKB's questions and to the follow-ups (``answers.py``).

His words: "they are not giving in the email just directly into our platform but they are used just as
we get the emails from them". So each message becomes a record in ``artifacts`` with
``source_type: "message"``: the twice-daily reading reads it into the property file like an email, and
the chat, the weekly update, the follow-ups and the drafts see it in THE MAIL like an email. What Wes or
Kelly write is their account, never RKB's rule (only Rakesh Sir's words are): the prompts say so.

Nobody is emailed a reply to a message: the reading never drafts one (``Updater.is_email`` is False for
it), and it never closes a waiting draft.
"""
from __future__ import annotations

import hashlib
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Sequence

from mangotree.storage.mongo import Mongo

from . import config as bc

SOURCE = "message"

#: The people who write messages, with the address the records know them by.
PEOPLE: Dict[str, Dict[str, str]] = {
    "rakesh": {"name": "Rakesh Sir", "email": "rakesh@mtreh.com", "side": "rkb"},
    "shivansh": {"name": "Shivansh", "email": "shivansh@mtreh.com", "side": "rkb"},
    "manjunath": {"name": "Manjunath Sir", "email": "manjunath@mtreh.com", "side": "rkb"},
    "wes": {"name": "Wes", "email": "wes@roiblocks.com", "side": "roi"},
    "kelly": {"name": "Kelly", "email": "kelly@roiblocks.com", "side": "roi"},
}
#: Names for addresses the people list does not hold (Kelly and Shivansh are not in ``people``).
NAMES = {"kelly@roiblocks.com": "Kelly Stone", "shivansh@mtreh.com": "Shivansh Agrawal"}
CHANNELS = {"ask": "Ask ROI / Ask RKB", "weekly": "answer on the weekly update", "followup": "answer to an RKB follow-up",
            "todo": "answer to a to-do on their Today page"}


def now() -> datetime:
    return datetime.now(timezone.utc)


def address(user_id: str) -> str:
    return (PEOPLE.get(user_id) or {}).get("email") or f"{user_id}@mangotree.local"


def side(user_id: str) -> str:
    return (PEOPLE.get(user_id) or {}).get("side") or "rkb"


def _sha(key: str, text: str) -> str:
    return hashlib.sha256(f"mangotree-message|{key}|{text}".encode("utf-8")).hexdigest()


def file_message(mongo: Mongo, *, key: str, channel: str, by: str, to: Sequence[str], pid: Optional[str], subject: str,
                 text: str, thread_key: str, at: Optional[datetime] = None) -> Dict[str, Any]:
    """Put one message on the record. ``key`` names what it is (an Ask message id, a weekly answer's key):
    a changed answer replaces the earlier one while that one is still unread, and stands beside it after."""
    at = at or now()
    sha = _sha(key, text)
    general = not pid or pid == bc.GENERAL_ID
    doc = {
        "sha256": sha, "source_type": SOURCE, "source_types": [SOURCE], "channel": channel, "message_key": key,
        "subject": subject[:300], "date": at, "created_at": at, "updated_at": at, "placed_at": at,
        "participants": {"from": [address(by)], "to": [address(u) for u in to if u != by], "cc": []},
        "person_ids": list(dict.fromkeys([by, *to])), "author_person_id": by,
        "body_clean": text, "body_quoted": "", "thread_key": thread_key, "in_reply_to": [],
        "attachment_names": [], "attachment_count": 0,
        "property_ids": [] if general else [pid], "placement": "general" if general else "property",
        "scope": "general" if general else "property", "resolution_status": "resolved",
        "direction": "sent" if side(by) == "rkb" else "received",
        # Written here, so there is nothing to wait for: the reading may take it at once.
        "indexing": {"indexed_at": at, "model": "none (a message written in MangoTree)"},
    }
    # The earlier wording of the same answer, if nobody has read it yet, gives way.
    for old in mongo.artifacts.find({"source_type": SOURCE, "message_key": key, "sha256": {"$ne": sha}}, {"sha256": 1}):
        if not mongo.db["brain_events"].find_one({"sha": old["sha256"]}, {"_id": 1}):
            mongo.artifacts.delete_one({"sha256": old["sha256"]})
    mongo.artifacts.update_one({"sha256": sha}, {"$setOnInsert": doc}, upsert=True)
    return doc


def unfile(mongo: Mongo, key: str) -> int:
    """An answer taken back: its record goes too, unless it has already been read into the file."""
    gone = 0
    for old in mongo.artifacts.find({"source_type": SOURCE, "message_key": key}, {"sha256": 1}):
        if not mongo.db["brain_events"].find_one({"sha": old["sha256"]}, {"_id": 1}):
            gone += mongo.artifacts.delete_one({"sha256": old["sha256"]}).deleted_count
    return gone


def header_kind(a: Dict[str, Any]) -> str:
    """How a message is labelled where an email would say EMAIL RECEIVED / SENT BY RKB."""
    return f"MESSAGE IN MANGOTREE ({CHANNELS.get(a.get('channel') or '', 'written in the system')}; not an email)"


def recipients(user_ids: List[str]) -> List[str]:
    return [address(u) for u in user_ids]
