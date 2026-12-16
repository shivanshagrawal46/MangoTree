"""Per-user login — three people, three home screens.

Users live in the ``users`` collection, seeded from ``MT_USERS`` in .env as
``id:name:role:password,...`` or from the defaults below on first start (the
default passwords are printed once so they can be changed). Passwords are
PBKDF2-SHA256; sessions are HMAC-signed tokens in an HttpOnly cookie. No
third-party auth dependency, nothing stored in plain text.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
import time
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from fastapi import Depends, HTTPException, Request, Response

from mangotree.core.logging import logger
from mangotree.storage.mongo import Mongo, get_mongo

COOKIE = "mt_session"
SESSION_DAYS = 14

DEFAULT_USERS = [
    # ``user_id`` is the internal key (task owners, briefings, audit rows all use
    # it and must not change); ``login`` is what the person types on the login
    # page. Admin directive 2026-09-05: rakeshsir / jpsir / manjunathsir.
    {"user_id": "rakesh", "login": "rakeshsir", "name": "Rakesh Sir", "role": "ceo", "full_name": "Rakesh Bhargava"},
    {"user_id": "jp", "login": "jpsir", "name": "JP Sir", "role": "accountant", "full_name": "Jaspreet Pahwa"},
    {"user_id": "manjunath", "login": "manjunathsir", "name": "Manjunath Sir", "role": "operations", "full_name": "Manjunath"},
    # Added 2026-11-18 at his request: his own to-dos, and tasks Rakesh Sir gives him.
    {"user_id": "shivansh", "login": "shivansh", "name": "Shivansh", "role": "team", "full_name": "Shivansh Agrawal"},
]
ROLE_HOME = {"ceo": "decisions", "accountant": "review", "operations": "verification"}


def _secret() -> bytes:
    s = os.environ.get("MT_SESSION_SECRET", "").strip()
    if not s:
        # Stable per install: derived from the Mongo URI so restarts keep sessions,
        # without writing a secret to disk. Set MT_SESSION_SECRET in .env to rotate.
        from mangotree.config.settings import SETTINGS
        s = hashlib.sha256(("mt-session|" + SETTINGS.mongo_uri).encode()).hexdigest()
    return s.encode()


def hash_password(password: str, salt: Optional[bytes] = None) -> str:
    salt = salt or secrets.token_bytes(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, 200_000)
    return base64.b64encode(salt).decode() + "$" + base64.b64encode(dk).decode()


def verify_password(password: str, stored: str) -> bool:
    try:
        salt_b64, dk_b64 = stored.split("$", 1)
        salt = base64.b64decode(salt_b64)
        return hmac.compare_digest(hash_password(password, salt), stored)
    except Exception:
        return False


def ensure_users(mongo: Mongo) -> None:
    users = mongo.db["users"]
    users.create_index("user_id", unique=True, name="ux_user_id")
    users.create_index("login", unique=True, sparse=True, name="ux_user_login")
    if users.count_documents({}) > 0:
        # Existing installs: make sure every default user carries its login name.
        for d in DEFAULT_USERS:
            users.update_one({"user_id": d["user_id"], "login": {"$exists": False}}, {"$set": {"login": d["login"]}})
        return
    spec = os.environ.get("MT_USERS", "").strip()
    seeded: List[Dict[str, Any]] = []
    if spec:
        for item in spec.split(","):
            parts = item.strip().split(":")
            if len(parts) >= 4:
                seeded.append({"user_id": parts[0], "name": parts[1], "role": parts[2], "password": ":".join(parts[3:])})
    if not seeded:
        for u in DEFAULT_USERS:
            seeded.append({**u, "password": f"{u['user_id']}-mangotree"})
        logger.warning("Seeding default users — change these passwords: %s",
                       ", ".join(f"{u['user_id']} / {u['password']}" for u in seeded))
    now = datetime.now(timezone.utc)
    for u in seeded:
        pw = u.pop("password")
        base = next((d for d in DEFAULT_USERS if d["user_id"] == u["user_id"]), {})
        users.insert_one({**base, **u, "password_hash": hash_password(pw), "created_at": now, "active": True})


def issue_token(user_id: str) -> str:
    payload = {"u": user_id, "exp": int(time.time()) + SESSION_DAYS * 86400, "n": secrets.token_hex(6)}
    body = base64.urlsafe_b64encode(json.dumps(payload).encode()).decode().rstrip("=")
    sig = hmac.new(_secret(), body.encode(), hashlib.sha256).hexdigest()
    return f"{body}.{sig}"


def read_token(token: str) -> Optional[str]:
    try:
        body, sig = token.split(".", 1)
        if not hmac.compare_digest(hmac.new(_secret(), body.encode(), hashlib.sha256).hexdigest(), sig):
            return None
        payload = json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))
        if payload.get("exp", 0) < time.time():
            return None
        return payload.get("u")
    except Exception:
        return None


def public_user(doc: Dict[str, Any]) -> Dict[str, Any]:
    side = doc.get("side") or "rkb"
    out = {"user_id": doc["user_id"], "login": doc.get("login") or doc["user_id"], "name": doc.get("name"), "full_name": doc.get("full_name"),
           "role": doc.get("role"), "side": side,
           "home": ("today" if "workspace" in (doc.get("tools") or []) else "portal") if side == "contractor" else ROLE_HOME.get(doc.get("role"), "decisions")}
    if side == "contractor":
        # The contractor portal needs the organisation and the person behind the
        # login, and the properties the organisation may see — nothing else.
        # ``tools`` is the explicit list of RKB systems opened to this account
        # (admin directive 2026-10-27: "arv" for Wes); empty means portal only.
        out.update({"org": doc.get("org"), "org_name": doc.get("org_name"), "person_id": doc.get("person_id"),
                    "property_ids": list(doc.get("property_ids") or []),
                    "tools": [t for t in (doc.get("tools") or []) if t in CONTRACTOR_TOOLS],
                    "can": portal_parts(doc)})
    return out


#: Systems a contractor account may be granted, one by one. Nothing else is
#: ever reachable from a contractor session, whatever the browser asks for.
CONTRACTOR_TOOLS = ("arv", "underwriting", "workspace")
# "workspace" (2026-12-16, for Wes and Kelly): the RKB screens, limited — the chat on their own properties
# and General (their own chats only, nothing remembered from what they say), the money sheets read-only,
# the weekly update with their questions to answer. Each route that admits it takes CurrentViewer and
# narrows what it returns; every other RKB route still refuses a contractor session.

#: The parts of the portal. An account with no list of its own has all of them — the
#: builder's own office (Wes, Kelly). An account made for a person on site is given
#: only "logs": it sees no next steps, no proposal, no bill and no change order
#: (2026-11-22: Duwayne Tutt, David Gonzalez).
PORTAL_PARTS = ("steps", "bills", "logs", "change_orders")


def portal_parts(doc: Dict[str, Any]) -> List[str]:
    can = doc.get("can")
    return [p for p in PORTAL_PARTS if p in can] if isinstance(can, list) else list(PORTAL_PARTS)


def ensure_contractor(mongo: Mongo, *, user_id: str, login_name: str, name: str, full_name: str, org: str, org_name: str,
                      person_id: str, property_ids: List[str], password: Optional[str] = None,
                      tools: Optional[List[str]] = None, can: Optional[List[str]] = None) -> Dict[str, Any]:
    """Create or update a contractor account (side=contractor). The password is
    set only when given (first creation, or a reset by RKB); returns the public
    user. Contractor accounts are refused by every RKB route by construction —
    see current_user(). ``tools`` replaces the account's tool grants when given
    (None leaves them as they are). ``can`` limits the account to the named parts of
    the portal (None leaves it as it is; an account never given a list has all parts)."""
    users = mongo.db["users"]
    now = datetime.now(timezone.utc)
    doc = {"user_id": user_id, "login": login_name.strip().lower(), "name": name, "full_name": full_name, "role": "contractor",
           "side": "contractor", "org": org, "org_name": org_name, "person_id": person_id, "property_ids": list(property_ids),
           "updated_at": now}
    if tools is not None:
        bad = [t for t in tools if t not in CONTRACTOR_TOOLS]
        if bad:
            raise ValueError(f"unknown tools {bad}; allowed: {list(CONTRACTOR_TOOLS)}")
        doc["tools"] = list(dict.fromkeys(tools))
    if can is not None:
        bad = [p for p in can if p not in PORTAL_PARTS]
        if bad or not can:
            raise ValueError(f"unknown portal parts {bad}; allowed: {list(PORTAL_PARTS)}")
        doc["can"] = [p for p in PORTAL_PARTS if p in can]
    upd: Dict[str, Any] = {"$set": doc, "$setOnInsert": {"created_at": now, "active": True}}
    if password:
        if len(password) < 10:
            raise ValueError("contractor password must be at least 10 characters")
        upd["$set"]["password_hash"] = hash_password(password)
    users.update_one({"user_id": user_id}, upd, upsert=True)
    return public_user(users.find_one({"user_id": user_id}))


def login(mongo: Mongo, user_id: str, password: str, response: Response) -> Dict[str, Any]:
    typed = user_id.strip().lower()
    # The login name is what people type; the internal id is accepted too so
    # nothing already scripted against it breaks.
    doc = mongo.db["users"].find_one({"$or": [{"login": typed}, {"user_id": typed}], "active": {"$ne": False}})
    if not doc or not verify_password(password, doc.get("password_hash", "")):
        raise HTTPException(401, "wrong user id or password")
    token = issue_token(doc["user_id"])
    response.set_cookie(COOKIE, token, httponly=True, samesite="lax", max_age=SESSION_DAYS * 86400, path="/")
    mongo.db["users"].update_one({"user_id": doc["user_id"]}, {"$set": {"last_login": datetime.now(timezone.utc)}})
    return public_user(doc)


def logout(response: Response) -> None:
    response.delete_cookie(COOKIE, path="/")


_SESSIONS: Dict[str, Any] = {}


def current_session(request: Request) -> Dict[str, Any]:
    """Whoever is signed in — RKB or contractor. Only /auth/me, /auth/logout and
    /auth/password use this; every other route takes one of the two below."""
    token = request.cookies.get(COOKIE) or (request.headers.get("authorization") or "").replace("Bearer ", "")
    uid = read_token(token) if token else None
    if not uid:
        raise HTTPException(401, "not signed in")
    # The signed token proves who this is. Whether the account is still active is
    # asked of the database at most once every 30 seconds per user, not on every
    # request — a page makes a dozen requests, and each lookup is a round trip.
    hit = _SESSIONS.get(uid)
    if hit and time.time() - hit[0] < 30:
        return dict(hit[1])
    doc = get_mongo().db["users"].find_one({"user_id": uid, "active": {"$ne": False}})
    if not doc:
        _SESSIONS.pop(uid, None)
        raise HTTPException(401, "user disabled")
    user = public_user(doc)
    _SESSIONS[uid] = (time.time(), user)
    return dict(user)


def current_user(request: Request) -> Dict[str, Any]:
    """An RKB user. Default-deny for contractors: a contractor session holding
    the URL of a document, a chat, a ledger or a task gets 403 here, whatever
    the browser shows. The portal has its own dependency (current_contractor)
    and its own routes; nothing existing is opened to contractors."""
    user = current_session(request)
    if user.get("side") == "contractor":
        raise HTTPException(403, "this area is for RKB staff; contractor accounts use the portal")
    return user


def current_contractor(request: Request) -> Dict[str, Any]:
    user = current_session(request)
    if user.get("side") != "contractor":
        raise HTTPException(403, "the portal is for contractor accounts")
    return user


def is_contractor(user: Dict[str, Any]) -> bool:
    return user.get("side") == "contractor"


def current_arv_user(request: Request) -> Dict[str, Any]:
    """An RKB user, or a contractor account that has been granted the ARV tool.
    This is the one place a contractor session crosses into an RKB system; the
    ARV routes then scope everything to that account's own files."""
    user = current_session(request)
    if is_contractor(user) and "arv" not in (user.get("tools") or []):
        raise HTTPException(403, "the ARV system has not been opened to this account")
    return user


def current_uw_user(request: Request) -> Dict[str, Any]:
    """An RKB user, or a contractor account that has been granted the underwriting
    tool (2026-11-20). The underwriting routes scope a contractor to the files it
    started, and never let it mark an item done, waive one or sign."""
    user = current_session(request)
    if is_contractor(user) and "underwriting" not in (user.get("tools") or []):
        raise HTTPException(403, "underwriting has not been opened to this account")
    return user


def is_partner(user: Dict[str, Any]) -> bool:
    """Wes's or Kelly's login on the RKB screens ("workspace" tool, 2026-12-16)."""
    return is_contractor(user) and "workspace" in (user.get("tools") or [])


def current_viewer(request: Request) -> Dict[str, Any]:
    """An RKB user, or a contractor account with the workspace tool. A route that
    takes this must narrow what it gives a partner (see ``may_see``)."""
    user = current_session(request)
    if is_contractor(user) and not is_partner(user):
        raise HTTPException(403, "this area is for RKB staff; contractor accounts use the portal")
    return user


def may_see(user: Dict[str, Any], pid: Any) -> bool:
    """Whether this session may see a property: RKB sees all; a partner sees its own
    properties and General & portfolio ("_general")."""
    if not is_contractor(user):
        return True
    return pid == "_general" or pid in (user.get("property_ids") or [])


def property_viewer(request: Request, pid: str) -> Dict[str, Any]:
    """An RKB user, or Wes's / Kelly's login on one of their own properties (2026-12-16: "the property page should
    look exactly same as RKB team ones ... just do not let them edit the moneysheet"). A read route of one property
    takes this; it is checked before any cached answer is served."""
    user = current_viewer(request)
    if not may_see(user, pid):
        raise HTTPException(404, f"unknown property {pid}")
    return user


def partner_may_open(mongo: Mongo, user: Dict[str, Any], *, shas: Optional[List[str]] = None, thread_key: Optional[str] = None) -> bool:
    """Whether a partner may open an email, a document or a conversation: it must belong to one of their properties
    (an attachment through the email it came with). RKB may open everything."""
    if not is_contractor(user):
        return True
    mine = list(user.get("property_ids") or [])
    if thread_key is not None:
        return bool(mongo.artifacts.find_one({"thread_key": thread_key, "property_ids": {"$in": mine}}, {"_id": 1}))
    for a in mongo.artifacts.find({"sha256": {"$in": list(shas or [])}}, {"property_ids": 1, "parent_email_shas": 1}):
        if set(a.get("property_ids") or []) & set(mine):
            return True
        if a.get("parent_email_shas") and mongo.artifacts.find_one({"sha256": {"$in": a["parent_email_shas"]}, "property_ids": {"$in": mine}}, {"_id": 1}):
            return True
    return False


def change_password(mongo: Mongo, user_id: str, old: str, new: str) -> None:
    doc = mongo.db["users"].find_one({"user_id": user_id})
    if not doc or not verify_password(old, doc.get("password_hash", "")):
        raise HTTPException(400, "current password is wrong")
    if len(new) < 8:
        raise HTTPException(400, "new password must be at least 8 characters")
    mongo.db["users"].update_one({"user_id": user_id}, {"$set": {"password_hash": hash_password(new)}})
    _SESSIONS.pop(user_id, None)


CurrentUser = Depends(current_user)
AnySession = Depends(current_session)
CurrentContractor = Depends(current_contractor)
CurrentArvUser = Depends(current_arv_user)
CurrentUwUser = Depends(current_uw_user)
CurrentViewer = Depends(current_viewer)
PropertyViewer = Depends(property_viewer)
