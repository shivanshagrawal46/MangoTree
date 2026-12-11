"""The morning briefing — every user starts the day already briefed.

Assembled from the records, then written by Opus 5 in plain words: overnight
intake, health changes, tasks by urgency for this reader, deadlines in the next
two weeks, overdue commitments, the significant new cards. Ninety seconds to
read; every line carries a source. Stored per user per day; the scheduler
writes it before 6 a.m. and it can be regenerated on demand.
"""
from __future__ import annotations

import json
import os
import re
import socket
import threading
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Dict, List, Optional

from mangotree.config.registry import PROPERTY_INDEX
from mangotree.core.logging import logger
from mangotree.retrieve import config as cfg
from mangotree.storage.mongo import Mongo

_SYSTEM = """You write the morning briefing for one person at RKB Consulting Group, a
renovation lender. You get the structured FACTS gathered from the records
overnight. Write the brief in plain, direct words — ninety seconds to read.

Reader profiles:
  Rakesh (CEO)  — leads with decisions and money at risk
  JP (accountant) — leads with approvals, payoffs, wires, reconciliations
  Manjunath (operations) — leads with documents due, filings, follow-ups

Return JSON only:
{"headline": "one sentence: the single most important thing today",
 "sections": [
   {"title": "Needs you today", "items": [{"text": "…", "urgency": "critical|high|normal|info|good", "property_id": "…|null", "source_sha": "…|null"}]},
   {"title": "Money", "items": [...]},
   {"title": "Deadlines — next 14 days", "items": [...]},
   {"title": "What changed overnight", "items": [...]},
   {"title": "Handled for you", "items": [...]}
 ],
 "closing": "one calm sentence"}
Rules: only what the facts contain; keep source_sha from the facts on each item;
short sentences; no jargon; at most 5 items per section; drop empty sections.
TRUTH ORDER (2026-09-22): "current_state" — this morning's investigation of each
property, which has read every record including the newest — is the present state
of that property. Cards, tasks and events are dated OBSERVATIONS. Never present an
observation as today's fact when the current_state says it has since been resolved,
answered or superseded; say the newer thing instead, or leave it out. A card older
than a later card on the same subject is history, not news. If two facts conflict,
the one dated later wins, and the investigation wins over any single card.
Money rule: a dollar figure may appear ONLY if it is present in the facts as a
ledger figure (invested, owed, owed_as_of) or on a dated event. Where a property's
money_established is false, say "not established in documents" — never write 0,
never estimate, never round a figure that is not there. Quote owed figures with
their as-of date."""


def _json(raw: str) -> dict:
    txt = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw.strip(), flags=re.S)
    m = re.search(r"\{.*\}", txt, re.S)
    return json.loads(m.group(0) if m else txt)


SCHEDULE_TZ = os.environ.get("MT_SCHEDULE_TZ", "America/New_York")


def _zone(name: str = SCHEDULE_TZ):
    try:
        from zoneinfo import ZoneInfo
        return ZoneInfo(name)
    except Exception as exc:                        # no tz database on this machine
        logger.warning("schedule timezone %s unavailable (%s); using UTC", name, exc)
        return timezone.utc


def local_day(tz=None) -> str:
    """Today's date on the firm's clock (Eastern). Every 'once a day' record —
    locks, runs, briefings — is keyed on this, never on the UTC date. Keyed on
    UTC (2026-09-12/13) every daily job fired at 00:00 UTC = 8 p.m. Eastern,
    because the UTC date had turned while the Eastern hour check was trivially
    satisfied, and the briefs were written the evening before."""
    return datetime.now(timezone.utc).astimezone(tz or _zone()).strftime("%Y-%m-%d")


class Briefing:
    def __init__(self, mongo: Mongo, *, anthropic_api_key: str, model: Optional[str] = None):
        import anthropic

        self.mongo = mongo
        self.client = anthropic.Anthropic(api_key=anthropic_api_key, max_retries=4)
        self.model = model or cfg.AGENT_PLANNER_MODEL
        self.coll = mongo.db["briefings"]
        self.coll.create_index([("user_id", 1), ("day", 1)], unique=True, name="ux_brief_user_day")

    # ------------------------------------------------------------------ facts
    def facts(self, user_id: str) -> Dict[str, Any]:
        from mangotree.api import data
        from mangotree.tasks.store import TaskStore

        now = datetime.now(timezone.utc)
        since = now - timedelta(hours=36)
        owner = {"rakesh": "Rakesh", "jp": "JP", "manjunath": "Manjunath"}.get(user_id, "Rakesh")
        portfolio = data.portfolio(self.mongo)
        store = TaskStore(self.mongo)
        mine = store.list(owner=owner, statuses=("open",))[:25]
        overdue = [t for t in mine if t.get("due") and t["due"] < now]
        suggested = store.list(owner=owner, statuses=("suggested",))[:10]
        deadlines = list(self.mongo.db["timeline_events"].find(
            {"occurred_at": {"$gte": now, "$lte": now + timedelta(days=14)}},
            {"_id": 0, "property_id": 1, "occurred_at": 1, "event_type": 1, "title": 1, "source_sha": 1, "amount": 1}).sort("occurred_at", 1).limit(40))
        risk = list(self.mongo.db["timeline_events"].find(
            {"event_type": {"$in": ["default", "legal", "payoff", "extension"]}, "occurred_at": {"$gte": now - timedelta(days=14)}},
            {"_id": 0, "property_id": 1, "occurred_at": 1, "event_type": 1, "title": 1, "source_sha": 1, "amount": 1}).sort("occurred_at", -1).limit(40))
        intake = list(self.mongo.artifacts.aggregate([
            {"$match": {"created_at": {"$gte": since}, "is_inline_image": {"$ne": True}}},
            {"$unwind": {"path": "$property_ids", "preserveNullAndEmptyArrays": True}},
            {"$group": {"_id": "$property_ids", "n": {"$sum": 1}}}]))
        from mangotree.retrieve import config as cfg
        excluded = set(cfg.ANALYSIS_EXCLUDED_PROPERTIES)
        # Cards are OBSERVATIONS, and only recent ones belong in "what changed
        # overnight": the last two days, newest first. On 2026-09-22 a 10 Sept
        # card ("counsel still needs the originals") was still "new" and the
        # brief stated it as today's fact although Erin had confirmed receipt on
        # the 19th and the investigation said so.
        cards = list(self.mongo.db["cards"].find(
            {"status": "new", "significance": {"$gte": 3}, "created_at": {"$gte": now - timedelta(days=2)},
             "property_id": {"$nin": list(excluded)}},
            {"_id": 0}).sort([("created_at", -1), ("significance", -1)]).limit(20)) if cfg.CARDS_ENABLED else []
        # The present state of each property is this morning's investigation —
        # the one reader that has seen every record. The brief must lead with it.
        current_state = []
        for d in self.mongo.db["dossiers"].find({"property_id": {"$nin": list(excluded)}}, {"_id": 0, "property_id": 1, "built_at": 1, "investigation.answer": 1, "investigation.open_items": 1}):
            inv = d.get("investigation") or {}
            current_state.append({"property_id": d["property_id"], "as_of": d.get("built_at"),
                                  "state": (inv.get("answer") or "")[:3500],
                                  "open_items": list(inv.get("open_items") or [])[:6]})
        handled = data.handled_overnight(self.mongo)
        portfolio = [p for p in portfolio if p["property_id"] not in excluded]
        deadlines = [d for d in deadlines if d.get("property_id") not in excluded]
        risk = [r for r in risk if r.get("property_id") not in excluded]
        return {
            "generated_at": now, "user_id": user_id, "owner": owner,
            "portfolio": [{"property_id": p["property_id"], "address": p["address"], "health": p["health"]["level"], "reasons": p["health"]["reasons"][:2],
                           # Ledger figures or nothing. None means "not established in
                           # documents" and the brief must say so, never print 0.
                           "invested": p["money"].get("invested"), "owed": p["money"].get("owed"), "owed_as_of": p["money"].get("owed_as_of"),
                           "money_established": p["money"].get("established"), "critical_money_risks": p["money"].get("critical_risks") or [],
                           "open_tasks": p["tasks"]["open"]} for p in portfolio],
            "at_risk": [p["property_id"] for p in portfolio if p["health"]["level"] == "critical"],
            "my_open_tasks": [{"title": t["title"], "property_id": t.get("property_id"), "due": t.get("due"), "priority": t.get("priority"), "source_sha": (t.get("evidence") or [{}])[0].get("source_sha")} for t in mine],
            "overdue": [{"title": t["title"], "property_id": t.get("property_id"), "due": t.get("due")} for t in overdue],
            "suggested_for_me": [{"title": t["title"], "property_id": t.get("property_id"), "why": t.get("why")} for t in suggested],
            "deadlines": deadlines, "recent_money_and_risk": risk,
            "intake": [{"property_id": i["_id"] or "unfiled", "documents": i["n"]} for i in intake],
            "new_cards": [{"property_id": c["property_id"], "title": c["title"], "why": c["why_it_matters"], "significance": c["significance"],
                           "observed_on": c.get("source_date") or c.get("created_at"), "source_sha": c["source_sha"]} for c in cards],
            "current_state": current_state,
            "handled": handled,
        }

    # ------------------------------------------------------------------ write
    def generate(self, user_id: str, *, force: bool = False) -> Dict[str, Any]:
        day = local_day()
        if not force:
            existing = self.coll.find_one({"user_id": user_id, "day": day}, {"_id": 0})
            if existing:
                return existing
        started = time.time()
        f = self.facts(user_id)
        payload = json.dumps(f, default=str, indent=1)[:60_000]
        data_: Optional[dict] = None
        # The model occasionally emits a stray unescaped quote; one retry clears
        # almost all of them, and the deterministic fallback guarantees the reader
        # still gets a brief rather than an error at 6 a.m.
        for attempt in (1, 2):
            try:
                r = self.client.messages.create(model=self.model, max_tokens=cfg.BRIEFING_MAX_OUTPUT_TOKENS,
                                                system=[{"type": "text", "text": _SYSTEM, "cache_control": {"type": "ephemeral"}}],
                                                messages=[{"role": "user", "content": f"READER: {f['owner']} ({user_id})\n\nFACTS:\n{payload}"}],
                                                **cfg.OPUS_HIGH_KWARGS)
                data_ = _json("".join(b.text for b in r.content if b.type == "text"))
                break
            except Exception as exc:
                logger.warning("briefing attempt %d failed: %s", attempt, exc)
        if data_ is None:
            data_ = self._fallback(f)
        doc = {
            "user_id": user_id, "day": day, "generated_at": datetime.now(timezone.utc),
            "headline": str(data_.get("headline") or ""), "sections": data_.get("sections") or [],
            "closing": str(data_.get("closing") or ""), "facts_summary": {"at_risk": f["at_risk"], "overdue": len(f["overdue"]), "deadlines": len(f["deadlines"]), "cards": len(f["new_cards"])},
            "model": self.model, "elapsed_ms": int((time.time() - started) * 1000),
        }
        self.coll.update_one({"user_id": user_id, "day": day}, {"$set": doc}, upsert=True)
        return self.coll.find_one({"user_id": user_id, "day": day}, {"_id": 0})

    @staticmethod
    def _fallback(f: Dict[str, Any]) -> Dict[str, Any]:
        """A brief built straight from the facts — no model, always available."""
        def items(rows, key, urg, pid="property_id", sha="source_sha"):
            return [{"text": r.get(key) or "", "urgency": urg, "property_id": r.get(pid), "source_sha": r.get(sha)} for r in rows[:5] if r.get(key)]
        at_risk = f.get("at_risk") or []
        head = (f"{len(f.get('overdue') or [])} overdue task(s), {len(f.get('deadlines') or [])} dated items in 14 days"
                + (f", {len(at_risk)} propert{'ies' if len(at_risk) != 1 else 'y'} at risk: {', '.join(at_risk)}" if at_risk else ""))
        return {
            "headline": head,
            "sections": [
                {"title": "Needs you today", "items": items(f.get("overdue") or [], "title", "critical") + items(f.get("my_open_tasks") or [], "title", "high")},
                {"title": "Money", "items": items(f.get("recent_money_and_risk") or [], "title", "normal")},
                {"title": "Deadlines — next 14 days", "items": items(f.get("deadlines") or [], "title", "high")},
                {"title": "What changed overnight", "items": items(f.get("new_cards") or [], "title", "normal")},
                {"title": "Handled for you", "items": [{"text": f"{h['label']}: {h['count']:,}", "urgency": "good", "property_id": None, "source_sha": None} for h in (f.get("handled") or [])[:5]]},
            ],
            "closing": "Written from the records directly; the AI-written version was unavailable this morning.",
        }

    def latest(self, user_id: str) -> Optional[Dict[str, Any]]:
        return self.coll.find_one({"user_id": user_id}, {"_id": 0}, sort=[("day", -1)])


# =============================================================================
# Scheduler — in-process, standing jobs with a dead-letter record
# =============================================================================

class Scheduler:
    """The standing jobs, in one thread, with every run recorded.

    * mail intake every ``MT_POLL_MINUTES`` (default 5), then the arrival
      chain for anything new; tasks and cards flushed once a property has been
      quiet for the debounce window
    * nightly at NIGHTLY_HOUR (20:00 Eastern): a 72-hour intake sweep, then the
      correctness pass (graph rebuild, anything any stage still owes)
    * the morning pass from two hours before the briefing hour — investigation of
      changed properties, resolution, tasks, cards, ledger, Wes issues — then the
      briefing at 02:00 Eastern. Nothing is analysed during the day (2026-09-12);
      mail is ingested and made searchable as it arrives, and read at night.

    The clock is the firm's — America/New_York — not the server's (UTC), so the
    brief stays at 2 a.m. Eastern across the daylight-saving change instead of
    drifting an hour. Override with MT_SCHEDULE_TZ / MT_BRIEFING_HOUR.

    In-process on purpose for now: one server, one thread, state in Mongo
    (``scheduled_runs``) so a missed run is visible and a failed one is
    dead-lettered rather than silent.
    """

    NIGHTLY_HOUR = int(os.environ.get("MT_NIGHTLY_HOUR", "20"))

    def __init__(self, mongo: Mongo, *, anthropic_api_key: str, briefing_hour: Optional[int] = None,
                 users=("rakesh", "jp", "manjunath"), intake: bool = True, tz: Optional[str] = None,
                 busy: Optional[Callable[[], bool]] = None):
        self.mongo = mongo
        self.key = anthropic_api_key
        #: "Is a person waiting for an answer right now?" The heavy background
        #: work (after-mail refresh, cards, the daily pass) yields while this is
        #: true and picks up on a later tick. On 2026-09-10 five investigations
        #: and five resolution passes ran alongside a chat question in the same
        #: process and the same rate limit; its opening search took 20 minutes.
        #: Mail polling itself never yields — arriving mail is always taken in.
        self._busy = busy or (lambda: False)
        self._yield_logged = False
        self.hour = briefing_hour if briefing_hour is not None else int(os.environ.get("MT_BRIEFING_HOUR", "2"))
        self.tz = self._zone(tz or os.environ.get("MT_SCHEDULE_TZ", "America/New_York"))
        self.users = users
        self.runs = mongo.db["scheduled_runs"]
        self._stop = threading.Event()
        self._outbox_lock = threading.Lock()
        self.intake_enabled = intake
        self._watcher = None
        self._chain = None
        self._last_poll: Optional[datetime] = None
        self._last_followup: Optional[datetime] = None
        self._followups = None
        self._outbox = None

    def run_followups(self) -> Dict[str, Any]:
        """The follow-up batch (admin directive 2026-09-16): once, inside the
        morning cycle — new mail read for asks property by property, replies to
        system mail, reminders composed and held for 9 a.m. Eastern."""
        from mangotree.followup.tracker import FollowupTracker
        from mangotree.mail.outbox import Outbox
        if self._followups is None:
            self._followups = FollowupTracker(self.mongo, anthropic_api_key=self.key)
            self._outbox = Outbox(self.mongo)
        out = self._followups.morning(self._outbox)
        self._last_followup = datetime.now(timezone.utc)
        return out

    #: The outbox is flushed on a light cadence — a database query, no model —
    #: so a reminder held for 9 a.m. leaves at 9 a.m. and a send that waited on
    #: the Mail.Send consent goes the moment consent exists.
    OUTBOX_MINUTES = int(os.environ.get("MT_OUTBOX_MINUTES", "10"))

    def flush_outbox(self) -> Dict[str, Any]:
        from mangotree.mail.outbox import Outbox
        if self._outbox is None:
            self._outbox = Outbox(self.mongo)
        if not self._outbox.coll.count_documents({"status": {"$in": ["queued", "needs_consent"]}}, limit=1):
            return {}
        return self._outbox.flush()

    def outbox_pass(self) -> Dict[str, Any]:
        """Send whatever on the outbox is due. Runs on its own thread every 20 seconds, so a
        held email leaves at its minute whatever else the scheduler is busy with. A database
        query and, when something is due, the send — no model. One pass at a time."""
        if not self.intake_enabled or not self._outbox_lock.acquire(blocking=False):
            return {}
        try:
            if not self._due_outbox():
                return {}
            flushed: Dict[str, Any] = {}
            try:
                flushed = self.flush_outbox() or {}
                if flushed.get("sent"):
                    self._record("outbox", True, flushed)
            except Exception:
                logger.exception("outbox flush failed")
            self._last_outbox = datetime.now(timezone.utc)
            return flushed
        finally:
            self._outbox_lock.release()

    def _due_outbox(self) -> bool:
        last = getattr(self, "_last_outbox", None)
        if last is None or (datetime.now(timezone.utc) - last) >= timedelta(minutes=self.OUTBOX_MINUTES):
            return True
        # A held email whose hour has arrived since the last flush leaves on this
        # tick, not up to ten minutes later (the 6:05 recurring send is at 6:05).
        from mangotree.mail.outbox import Outbox
        if self._outbox is None:
            self._outbox = Outbox(self.mongo)
        now = datetime.now(timezone.utc)
        if self._outbox.coll.count_documents({"status": "queued", "$or": [
            {"send_after": {"$gt": last, "$lte": now}},            # its hour arrived since the last flush
            {"send_after": {"$lte": now}, "queued_at": {"$gt": last}},   # queued since the last flush, already due
        ]}, limit=1):
            return True
        # A send that failed (the mail service timed out) is tried again after 1, 2, 4, 8 minutes,
        # not left for the ten-minute round.
        for d in self._outbox.coll.find({"status": "queued", "attempts": {"$gte": 1}}, {"attempts": 1, "last_attempt_at": 1, "send_after": 1}).limit(20):
            after = d.get("send_after")
            if after is not None and after.replace(tzinfo=after.tzinfo or timezone.utc) > now:
                continue
            tried = d.get("last_attempt_at")
            wait = timedelta(minutes=min(2 ** (int(d.get("attempts") or 1) - 1), 8))
            if tried is None or now - tried.replace(tzinfo=tried.tzinfo or timezone.utc) >= wait:
                return True
        return False

    def run_recurring(self) -> Dict[str, Any]:
        """Queue today's copy of every active recurring email once its send time
        is within the hour; the outbox holds it until the minute (2026-10-31)."""
        from mangotree.mail.outbox import Outbox
        from mangotree.mail.recurring import RecurringSends
        if self._outbox is None:
            self._outbox = Outbox(self.mongo)
        if getattr(self, "_recurring", None) is None:
            self._recurring = RecurringSends(self.mongo)
        if not self._recurring.coll.count_documents({"active": True}, limit=1):
            return {}
        return self._recurring.tick(self._outbox)

    @staticmethod
    def _zone(name: str):
        return _zone(name)

    def _now_local(self) -> datetime:
        """Now, on the firm's clock — what every 'hour' in this scheduler means."""
        return datetime.now(timezone.utc).astimezone(self.tz)

    def _day(self) -> str:
        """Today on the firm's clock — what every 'once a day' means."""
        return self._now_local().strftime("%Y-%m-%d")

    @property
    def watcher(self):
        if self._watcher is None:
            from mangotree.ingest.watch import MailWatcher
            self._watcher = MailWatcher(self.mongo)
        return self._watcher

    @property
    def chain(self):
        if self._chain is None:
            from mangotree.pipeline.arrival import ArrivalChain
            self._chain = ArrivalChain(self.mongo)
        return self._chain

    @property
    def wes(self):
        if getattr(self, "_wes", None) is None:
            from mangotree.briefing.wes_agenda import WesAgenda
            self._wes = WesAgenda(self.mongo, anthropic_api_key=self.key)
        return self._wes

    # ------------------------------------------------------------ daily lock
    # One claim per (job, day) across every process that shares the database.
    # A unique index makes the claim atomic; a failed run may be retried once;
    # a claim left "running" for six hours (crashed process) may be taken over.
    # Before this, two processes each saw "not recorded today" and both ran the
    # morning pass — fifteen full investigations, twice, on 2026-09-06.
    MAX_ATTEMPTS = 2
    STALE_AFTER = timedelta(hours=6)

    @property
    def locks(self):
        if getattr(self, "_locks", None) is None:
            self._locks = self.mongo.db["daily_locks"]
            self._locks.create_index([("job", 1), ("day", 1)], unique=True, name="ux_daily_lock")
        return self._locks

    def _claim_daily(self, job: str) -> bool:
        from pymongo.errors import DuplicateKeyError
        day = self._day()
        now = datetime.now(timezone.utc)
        who = {"host": socket.gethostname(), "pid": os.getpid()}
        try:
            self.locks.insert_one({"job": job, "day": day, "status": "running", "attempts": 1, "started_at": now, **who})
            return True
        except DuplicateKeyError:
            pass
        taken = self.locks.find_one_and_update(
            {"job": job, "day": day, "$or": [
                {"status": "failed", "attempts": {"$lt": self.MAX_ATTEMPTS}},
                {"status": "running", "started_at": {"$lt": now - self.STALE_AFTER}},
            ]},
            {"$set": {"status": "running", "started_at": now, **who}, "$inc": {"attempts": 1}})
        return taken is not None

    def _release_daily(self, job: str, ok: bool) -> None:
        day = self._day()
        self.locks.update_one({"job": job, "day": day}, {"$set": {"status": "ok" if ok else "failed", "finished_at": datetime.now(timezone.utc)}})

    def _due_daily(self, job: str) -> bool:
        """Once a day, from two hours before the briefing hour, if not yet done today.

        Two hours because the pass starts with an agent investigation of every
        property that has changed before the ledger and the agenda, and the
        6 a.m. brief must read the finished result. Cheap pre-check; the claim
        below is what actually guarantees a single run."""
        if self._now_local().hour < max(0, self.hour - 2):
            return False
        day = self._day()
        lock = self.locks.find_one({"job": job, "day": day})
        return lock is None or lock.get("status") == "failed"

    def run_money_and_wes(self) -> Dict[str, Any]:
        """The morning cycle, in order: investigate the properties that changed;
        rule every open item against the new records; extract tasks for the
        changed properties; write the "what's new" cards; rebuild the ledger;
        write the Wes issues. The brief that follows reads all of it."""
        from concurrent.futures import ThreadPoolExecutor
        from mangotree.briefing.dossier import PropertyDossier
        from mangotree.config.registry import PROPERTY_INDEX
        from mangotree.config.settings import SETTINGS
        from mangotree.ledger.builder import LedgerBuilder
        from mangotree.retrieve import config as cfg
        out: Dict[str, Any] = {}
        # Every daily pass runs over the analysed properties only (9th St is out
        # by decision, 2026-09-17); its records stay searchable.
        PROPERTIES = [PROPERTY_INDEX[pid] for pid in cfg.analysis_property_ids()]
        dossier = PropertyDossier(self.mongo, anthropic_api_key=self.key, voyage_api_key=SETTINGS.voyage_api_key,
                                  openai_api_key=SETTINGS.openai_api_key_critic or "")
        # Re-investigate only what changed since the last dossier (new documents,
        # chat, notes, human corrections), plus anything older than a week.
        def refresh(p):
            try:
                d = dossier.refresh_if_changed(p.property_id)
                return d.get("rebuild_reason") or "kept"
            except Exception as exc:
                logger.exception("dossier refresh failed for %s", p.property_id)
                return f"error: {type(exc).__name__}"
        with ThreadPoolExecutor(max_workers=3) as pool:
            results = list(pool.map(refresh, PROPERTIES))
        rebuilt = sum(1 for r in results if r not in ("kept",) and not r.startswith("error"))
        changed = [p.property_id for p, r in zip(PROPERTIES, results) if r not in ("kept",) and not r.startswith("error")]
        out["dossiers"] = f"{rebuilt}/{len(results)} rebuilt, {sum(1 for r in results if r == 'kept')} unchanged, {sum(1 for r in results if r.startswith('error'))} failed"
        # Follow-ups right after the investigation and before everything that
        # reads them (the next-steps writer lists open follow-ups as live state).
        try:
            out["followups"] = self.run_followups()
        except Exception as exc:
            logger.exception("morning follow-up batch failed")
            out["followups"] = f"error: {type(exc).__name__}"
        # Resolution before generation: yesterday's items are checked against
        # overnight records, so today's agenda cannot re-raise what is done.
        from mangotree.briefing.resolution import ResolutionPass
        rp = ResolutionPass(self.mongo, anthropic_api_key=self.key)
        with ThreadPoolExecutor(max_workers=4) as pool:
            res = list(pool.map(lambda p: rp.run_for(p.property_id), PROPERTIES))
        out["resolution"] = {k: sum(r.get(k, 0) for r in res if isinstance(r, dict)) for k in ("items", "resolved", "superseded", "reported")}
        # Tasks and "what's new" cards moved here from the after-mail refresh
        # (admin directive 2026-09-12: analysis once a day). Tasks for the
        # properties that changed; cards for all — the detector itself costs
        # nothing on a property with no new documents.
        if changed:
            try:
                from mangotree.tasks.extractor import TaskExtractor
                te = TaskExtractor(self.mongo, anthropic_api_key=self.key).run(changed, concurrency=3)
                out["tasks"] = {k: v for k, v in te.as_dict().items() if k in ("properties", "tasks_written", "tasks_done", "wes_items", "errors")}
            except Exception as exc:
                logger.exception("morning task extraction failed")
                out["tasks"] = f"error: {type(exc).__name__}"
        else:
            out["tasks"] = "no property changed"
        # A card is news for a week; after that it is history and must not be
        # served as "new" to the brief or the feeds (2026-09-22: 25 cards on one
        # property were still "new" back to 3 September).
        aged = self.mongo.db["cards"].update_many({"status": "new", "created_at": {"$lt": datetime.now(timezone.utc) - timedelta(days=7)}},
                                                  {"$set": {"status": "aged", "aged_at": datetime.now(timezone.utc)}})
        out["cards_aged"] = aged.modified_count
        if cfg.CARDS_ENABLED:
            try:
                from .cards import CardDetector
                out["cards"] = CardDetector(self.mongo, anthropic_api_key=self.key).run([p.property_id for p in PROPERTIES])
            except Exception as exc:
                logger.exception("morning card detection failed")
                out["cards"] = f"error: {type(exc).__name__}"
        else:
            out["cards"] = "paused"
        out["ledger"] = LedgerBuilder(self.mongo, anthropic_api_key=self.key).run([p.property_id for p in PROPERTIES], concurrency=4).as_dict()
        # Permit register (2026-10-08): deterministic, no model cost; before the
        # sheets so the writer sees expiries and failed inspections as live state.
        try:
            from mangotree.permits.register import PermitRegister
            out["permits"] = PermitRegister(self.mongo).build([p.property_id for p in PROPERTIES])
        except Exception as exc:
            logger.exception("permit register failed")
            out["permits"] = f"error: {type(exc).__name__}"
        # Wes issues removed from the cycle (admin directive 2026-09-17).
        out["wes"] = self.wes.run([p.property_id for p in PROPERTIES], force=True, concurrency=4) if cfg.WES_ISSUES_ENABLED else "removed"
        # The four next-steps sheets (admin directive 2026-09-16): generated
        # every morning so they are ready to read; sent to JP and Manjunath only
        # when Rakesh presses the button and confirms.
        try:
            from mangotree.nextsteps.generator import NextSteps
            ns = NextSteps(self.mongo, anthropic_api_key=self.key, voyage_api_key=SETTINGS.voyage_api_key,
                           openai_api_key=SETTINGS.openai_api_key_critic or "")
            r = ns.generate(by="morning")
            out["next_steps"] = {"run_id": r.get("run_id"), "status": r.get("status"), "counts": r.get("counts"), "errors": r.get("errors")}
            # JP Sir's and Manjunath Sir's sheets go now — it is early afternoon
            # in India when the cycle ends (admin directive 2026-09-16). Guarded;
            # Rakesh's switch on the dashboard turns it off.
            from mangotree.nextsteps.dispatch import auto_send_after_run
            from mangotree.mail.outbox import Outbox
            if self._outbox is None:
                self._outbox = Outbox(self.mongo)
            sent = auto_send_after_run(self.mongo, r, self._outbox)
            out["next_steps_sent"] = {k: (v if isinstance(v, (str, dict)) else str(v)) for k, v in (sent or {}).items()}
        except Exception as exc:
            logger.exception("morning next-steps generation failed")
            out["next_steps"] = f"error: {type(exc).__name__}"
        # Reminders last, after the sheets: whoever got a sheet needs no digest.
        try:
            from mangotree.followup.tracker import FollowupTracker
            if self._followups is None:
                self._followups = FollowupTracker(self.mongo, anthropic_api_key=self.key)
            out["reminders"] = self._followups.reminders(self._outbox)
        except Exception as exc:
            logger.exception("morning reminders failed")
            out["reminders"] = f"error: {type(exc).__name__}"
        # Every model call failed (invalid key, outage): say so, so the day is not
        # recorded as done with nothing built.
        ns_out = out.get("next_steps")
        out["all_failed"] = bool(
            (out["ledger"].get("calls", 0) == 0 and out["ledger"].get("errors"))
            and (not isinstance(ns_out, dict) or ns_out.get("status") != "complete")
        )
        return out

    def cycle_enabled(self) -> bool:
        """The daily analysis runs unless settings.morning_cycle_enabled is false."""
        try:
            doc = self.mongo.db["settings"].find_one({"_id": "morning_cycle_enabled"})
            return True if doc is None else bool(doc.get("value", True))
        except Exception:
            return True

    def set_cycle_enabled(self, value: bool, by: str) -> None:
        self.mongo.db["settings"].update_one({"_id": "morning_cycle_enabled"},
                                             {"$set": {"value": bool(value), "by": by, "at": datetime.now(timezone.utc)}}, upsert=True)

    def _due_poll(self) -> bool:
        from mangotree.ingest.watch import POLL_MINUTES
        return self._last_poll is None or (datetime.now(timezone.utc) - self._last_poll) >= timedelta(minutes=POLL_MINUTES)

    def _due_nightly(self) -> bool:
        if self._now_local().hour != self.NIGHTLY_HOUR:
            return False
        day = self._day()
        return self.runs.count_documents({"job": "nightly", "day": day}) == 0

    def run_intake(self, *, kind: str = "poll", hours: Optional[float] = None) -> Dict[str, Any]:
        """One intake pass followed by the arrival chain. Also used by the API's 'Check mail now'."""
        report = self.watcher.run(kind=kind, hours=hours)
        out: Dict[str, Any] = {"intake": report.as_dict()}
        if report.new_email_shas:
            out["arrival"] = self.chain.process(report.new_email_shas)
        self._last_poll = datetime.now(timezone.utc)
        return out

    def _brain_slot(self) -> Optional[str]:
        """The run that is due now, if any: "brain_06" from 6 am, "brain_11" from 11 am (the firm's
        clock). A run missed at its hour is made up within RUN_LATE_HOURS, then let go."""
        from mangotree.brain import config as bc
        hour = self._now_local().hour
        due = [h for h in bc.RUN_HOURS if h <= hour < h + bc.RUN_LATE_HOURS]
        return f"brain_{max(due):02d}" if due else None

    def run_replied(self, *, full: bool = False) -> Dict[str, Any]:
        """Replies that have gone out: the waiting reply and its to-do leave the list by themselves.
        With every mail intake, only when RKB has written in the very conversation to the person who
        wrote (one small reading confirms it is the reply). ``full``, at the two daily runs: every
        email RKB sent that person since is weighed. Same switch as the reading of new mail."""
        from mangotree.brain import config as bc
        from mangotree.brain.replied import Replied
        from mangotree.brain.store import BrainStore
        store = BrainStore(self.mongo)
        if not store.setting(bc.SETTING_ENABLED, True):
            return {"skipped": "switched off"}
        out = Replied(self.mongo, store).run(full=full)
        if out["checked"]:
            if out["drafts"] or out["items"] or out["partly"]:
                from mangotree.api import swr
                swr.clear()
            self._record("replied", True, {"checked": out["checked"], "drafts": len(out["drafts"]), "items": len(out["items"]), "partly": len(out["partly"]),
                                           "closed": [d.get("subject") for d in out["drafts"]][:10] + [i.get("title") for i in out["items"]][:10]})
        return out

    #: A run reads until nothing is waiting, in rounds of 25, and stops after this many rounds.
    BRAIN_ROUNDS = 8

    def run_brain(self) -> Dict[str, Any]:
        """Read newly arrived records into the property files, draft the replies owed, and write
        again the waiting replies that a call or a later email has overtaken. Twice a day
        (``brain.config.RUN_HOURS``), and not in between."""
        from mangotree.brain import config as bc
        from mangotree.brain.store import BrainStore
        store = BrainStore(self.mongo)
        if not store.setting(bc.SETTING_ENABLED, True):
            return {"skipped": "switched off"}
        slot = self._brain_slot()
        if not slot:
            return {"skipped": "not a run hour"}
        if not self._claim_daily(slot):
            return {"skipped": "already run"}
        from mangotree.brain.sweep import Sweep, run_result
        from mangotree.brain.updater import Updater
        total: Dict[str, Any] = {"slot": slot, "read": 0, "drafts": 0, "errors": 0, "remaining": 0}
        # What this run reports as settled counts from the end of the run before it, so a to-do that
        # a call closed in between is in it too.
        started = datetime.now(timezone.utc)
        prev = (self.runs.find_one({"job": "brain"}, sort=[("at", -1)]) or {}).get("at")
        prev = prev.replace(tzinfo=prev.tzinfo or timezone.utc) if isinstance(prev, datetime) else None
        since = prev if prev and started - prev < timedelta(hours=26) else started
        try:
            updater = Updater(self.mongo, store)
            for _ in range(self.BRAIN_ROUNDS):
                out = updater.run_pending(max_items=25)
                if out.get("skipped"):
                    total["skipped"] = out["skipped"]      # a person started a reading by hand: it is doing this work
                    break
                for k in ("read", "drafts", "errors"):
                    total[k] += int(out.get(k) or 0)
                total["remaining"] = int(out.get("remaining") or 0)
                if not out.get("read") or not total["remaining"]:
                    break
            # Then everything RKB has sent is weighed against what is still waiting, so nothing already
            # answered is left on a list, or written again below.
            try:
                done = self.run_replied(full=True)
                total.update({"sent_checked": done.get("checked", 0), "sent_closed": len(done.get("drafts") or []) + len(done.get("items") or [])})
            except Exception:
                logger.exception("weighing the sent mail failed")
            # Then every person's open to-dos are read over against the record (2026-11-21: at both
            # runs, not once a day): what is done is closed and what is said twice is merged. Monday's
            # first reading is the thorough one, against the emails word for word.
            sweeper = Sweep(self.mongo, store)
            try:
                deep = slot == "brain_06" and self._now_local().weekday() == 0
                sw = sweeper.run(deep=deep, aside=False)
                total["todos"] = {"deep": deep, "files": len(sw["files"]), "closed": sum(f.get("done", 0) + f.get("duplicate", 0) for f in sw["files"].values()),
                                  "cost_usd": sw["cost_usd"], "failed": len(sw["failed"])}
            except Exception:
                logger.exception("reading the to-dos over failed")
            # A daily log the contractor entered in the portal since the last run: the site reading of that
            # property is made again, as it is after a Buildertrend pull (2026-11-22).
            try:
                if self.mongo.db["bt_pulls"].count_documents({"analysed": False, "new_logs": {"$exists": True}}, limit=1):
                    from mangotree.brain.sitework import after_pull
                    site = after_pull(self.mongo)
                    total["site"] = {"read_again": len(site.get("read_again") or []), "failed": len(site.get("failed") or []), "cost_usd": site.get("cost_usd")}
            except Exception:
                logger.exception("reading the sites again failed")
            # A reply owed with nothing written (promised on a call, or its draft set aside) is written now,
            # or — when it cannot be written yet — becomes the next step. The list of replies holds only
            # what is written and ready (2026-11-21).
            try:
                from mangotree.brain.owed import Owed
                ow = Owed(self.mongo, store).run(limit=6)
                total["owed"] = {"waiting": ow["waiting"], "drafted": len(ow["drafted"]), "moved": len(ow["moved"]), "left": len(ow["left"]),
                                 "failed": len(ow["failed"]), "cost_usd": ow["cost_usd"]}
                total["drafts"] += len(ow["drafted"])
            except Exception:
                logger.exception("settling the replies owed failed")
            redone = sweeper.rewrite_outdated(limit=5)
            total.update({"replies_rewritten": len(redone["rewritten"]), "replies_closed": len(redone["closed"]), "rewrite_failed": len(redone["failed"])})
            try:
                total["result"] = run_result(self.mongo, store, since, answered=total.get("sent_closed", 0))
            except Exception:
                logger.exception("the run's result could not be counted")
            from mangotree.api import swr
            swr.clear()
            self._record("brain", not total["errors"] and not total["rewrite_failed"], total)
            # Records that failed are tried again at the next run, not by repeating this one.
            self._release_daily(slot, True)
        except Exception:
            self._release_daily(slot, False)
            raise
        return total

    CALLS_MINUTES = 15

    def _due_calls(self) -> bool:
        last = getattr(self, "_last_calls", None)
        return last is None or (datetime.now(timezone.utc) - last) >= timedelta(minutes=self.CALLS_MINUTES)

    def run_calls(self) -> Dict[str, Any]:
        """New calls in the Granola folder: taken, read, and put into the property files."""
        from mangotree.brain import config as bc
        from mangotree.brain.calls import Calls
        from mangotree.brain.store import BrainStore
        store = BrainStore(self.mongo)
        calls = Calls(self.mongo, store)
        if not calls.client.ready or not store.setting(bc.SETTING_ENABLED, True):
            return {"skipped": "no Granola key" if not calls.client.ready else "switched off"}
        # Straight from Granola, not from a folder (admin, 2026-11-21): every new call is looked at,
        # and taken when an ROI Blocks person is a named speaker or its content is our work.
        pulled = calls.pull_new()
        out = calls.run() if (pulled.get("taken") or calls.waiting("read") or calls.waiting("apply")) else {"read": [], "applied": [], "failed": []}
        # A waiting reply that a call has overtaken is written again at the next of the two daily
        # runs (run_brain), not here: writing a reply is step 3.
        if out.get("applied"):
            from mangotree.api import swr
            swr.clear()
        return {"taken": len(pulled.get("taken") or []), "seen": pulled.get("seen", 0), "read": len(out["read"]), "applied": len(out["applied"]),
                "failed": out["failed"], "pick_cost_usd": pulled.get("pick_cost_usd", 0.0)}

    def _due_my_day(self) -> bool:
        from mangotree.brain.myday import due_morning
        return due_morning()

    def run_my_day(self) -> Dict[str, Any]:
        """The lists are read over (what is done is closed), put in order, and each person's morning email is queued."""
        from mangotree.brain.myday import MyDay
        from mangotree.brain.store import BrainStore
        from mangotree.brain.sweep import Sweep
        store = BrainStore(self.mongo)
        out: Dict[str, Any] = {}
        try:
            # The 6 am run reads the lists over (2026-11-21). Only when it has not — the switch is off,
            # or it failed — is that done here, so the email never goes out on lists nobody checked.
            did = self.runs.find_one({"job": "brain", "detail.todos.files": {"$exists": True}, "at": {"$gte": datetime.now(timezone.utc) - timedelta(hours=4)}})
            if did:
                out["sweep"] = {"by": "the 6 am run", **(did["detail"].get("todos") or {})}
            else:
                # Monday's reading is the thorough one (against the emails word for word); the other days' is the short one.
                deep = self._now_local().weekday() == 0
                sw = Sweep(self.mongo, store).run(deep=deep, aside=False)      # the daily reading closes what is done; it puts nothing aside for being old
                out["sweep"] = {"deep": deep, "files": len(sw["files"]), "closed": sum(f.get("done", 0) + f.get("duplicate", 0) + f.get("put_aside", 0) for f in sw["files"].values()),
                                "cost_usd": sw["cost_usd"], "failed": len(sw["failed"])}
        except Exception as exc:   # the email still goes if the reading-over fails
            logger.exception("morning sweep failed")
            out["sweep"] = {"error": str(exc)[:300]}
        sent = MyDay(self.mongo, store).send_morning()
        from mangotree.api import swr
        swr.clear()
        return {**out, "sent": [s["person"] for s in sent["sent"]], "failed": sent["failed"], "plan_cost_usd": sent["cost_usd"]}

    def _record(self, job: str, ok: bool, detail: Any) -> None:
        self.runs.insert_one({"job": job, "ok": ok, "detail": detail if isinstance(detail, (dict, list, str, int)) else str(detail),
                              "at": datetime.now(timezone.utc)})

    def _due_briefing(self) -> bool:
        if self._now_local().hour < self.hour:
            return False
        day = self._day()
        return self.mongo.db["briefings"].count_documents({"day": day}) < len(self.users)

    def _due_cards(self) -> bool:
        last = self.runs.find_one({"job": "cards", "ok": True}, sort=[("at", -1)])
        return not last or (datetime.now(timezone.utc) - last["at"]) > timedelta(hours=1)

    def tick(self) -> None:
        polled = False
        if self.intake_enabled and self._due_poll():
            polled = True
            try:
                out = self.run_intake()
                self._record("intake", not out["intake"].get("source_errors"), out["intake"])
            except Exception as exc:
                logger.exception("mail intake failed")
                self._record("intake", False, str(exc)[:400])
                self._last_poll = datetime.now(timezone.utc)
        # Replies that have gone out (2026-11-21): after every mail intake, a waiting reply (and its
        # to-do) that RKB has since answered leaves the list, without waiting for the daily readings.
        if polled:
            try:
                self.run_replied()
            except Exception:
                logger.exception("matching sent replies failed")
        # The property files (2026-11-12): whatever the arrival chain has finished
        # with is read into its property's file — status, open items, the activity
        # log, and a reply draft where one is owed. One Opus 5.5 call per record.
        # Twice a day, at 6 am and 11 am Eastern (2026-11-21), not as mail arrives.
        # Switch: settings.brain_enabled.
        if self.intake_enabled:
            try:
                self.run_brain()
            except Exception:
                logger.exception("property-file update failed")
        # Calls (2026-11-18): every fifteen minutes, whatever Rakesh Sir has put in his
        # Granola folder "RKB-ROI" is read and put into the property files it touches.
        if self.intake_enabled and self._due_calls():
            try:
                out = self.run_calls()
                if out.get("taken") or out.get("read") or out.get("applied") or out.get("failed"):
                    self._record("calls", not out.get("failed"), out)
            except Exception as exc:
                logger.exception("reading calls failed")
                self._record("calls", False, str(exc)[:400])
            self._last_calls = datetime.now(timezone.utc)
        # Contractors' licences and liability insurance (call of 8 Dec 2026, Rakesh Sir): a to-do for RKB's team two months and one
        # month before one runs out, and when it has run out. From 6 am US Eastern, once a day, so it is on the morning's list.
        if self.intake_enabled and self._now_local().hour >= 6 and self._claim_daily("uw_reminders"):
            try:
                from mangotree.brain.store import BrainStore
                from mangotree.underwriting.directory import Directory
                made = Directory(self.mongo).reminders(BrainStore(self.mongo))
                self._record("uw_reminders", True, {"made": made})
                self._release_daily("uw_reminders", True)
            except Exception as exc:
                logger.exception("the contractor licence reminders failed")
                self._record("uw_reminders", False, str(exc)[:400])
                self._release_daily("uw_reminders", False)
        # My day: at 6:30 am US Eastern (2026-11-21; 4:30 before), after the 6 am reading above,
        # each person's list is read over and their morning email goes out. Once a day.
        if self.intake_enabled and self._due_my_day() and self._claim_daily("my_day"):
            try:
                out = self.run_my_day()
                self._record("my_day", not out.get("failed"), out)
                self._release_daily("my_day", not out.get("failed"))
            except Exception as exc:
                logger.exception("the morning emails failed")
                self._record("my_day", False, str(exc)[:400])
                self._release_daily("my_day", False)
        # Weekly update (2026-12-01): from 7 am US Eastern, after the 6 am reading, one page per
        # construction property for the seven days to yesterday. Once a week, on Thursday since
        # 2026-12-10: Kelly's draw sheets are due on Wednesday and the team meets on Monday.
        from mangotree.brain.weekly import WRITE_DAY
        local = self._now_local()
        if self.intake_enabled and local.weekday() == WRITE_DAY and 7 <= local.hour < 12 and self._claim_daily("weekly_update"):
            try:
                from mangotree.brain.weekly import Weekly
                out = Weekly(self.mongo).write_all()
                # A property that failed is left (its page says it was not written); the run is not repeated for it.
                self._record("weekly_update", bool(out.get("written")), out)
                self._release_daily("weekly_update", bool(out.get("written")))
                from mangotree.api import swr
                swr.clear()
            except Exception as exc:
                logger.exception("the weekly update failed")
                self._record("weekly_update", False, str(exc)[:400])
                self._release_daily("weekly_update", False)
        # A draw sheet Kelly sends after the update was written: that property's page is written again,
        # once per file. Looked for once an hour in the working day.
        if self.intake_enabled and 8 <= local.hour < 21 and self._claim_daily(f"weekly_sheets_{local.hour:02d}"):
            try:
                from mangotree.brain.weekly import Weekly
                out = Weekly(self.mongo).rewrite_for_new_sheets()
                if out["rewritten"] or out["failed"]:
                    self._record("weekly_sheets", not out["failed"], out)
                    from mangotree.api import swr
                    swr.clear()
                self._release_daily(f"weekly_sheets_{local.hour:02d}", True)
            except Exception as exc:
                logger.exception("looking for new draw sheets failed")
                self._record("weekly_sheets", False, str(exc)[:400])
                self._release_daily(f"weekly_sheets_{local.hour:02d}", True)
        # The weekly update as a PDF (2026-12-07, admin: "make it automatic"): once the pages above are
        # written, the same pages are printed and emailed to Rakesh Sir, Manjunath Sir, JP Sir and Shivansh.
        # Once a week; a failure is tried again on the next ticks (the lock's attempts), until noon.
        if (self.intake_enabled and local.weekday() == WRITE_DAY and 7 <= local.hour < 12
                and (self.locks.find_one({"job": "weekly_update", "day": self._day()}) or {}).get("status") == "ok"
                and self._claim_daily("weekly_pdf")):
            try:
                from mangotree.brain.weeklypdf import WeeklyPdf
                out = WeeklyPdf(self.mongo).send()
                ok = out.get("status") in ("queued", "sent")
                self._record("weekly_pdf", ok, out)
                self._release_daily("weekly_pdf", ok)
            except Exception as exc:
                logger.exception("the weekly update PDF failed")
                self._record("weekly_pdf", False, str(exc)[:400])
                self._release_daily("weekly_pdf", False)
        # A person's question outranks everything below. Heavy passes wait for
        # the next tick (60s) until no answer is in flight.
        try:
            busy = bool(self._busy())
        except Exception:
            busy = False
        if busy:
            if not self._yield_logged:
                logger.info("scheduler: an answer is in progress — background refresh, cards and daily pass are waiting")
                self._yield_logged = True
            return
        self._yield_logged = False
        # Recurring emails: today's copy is queued ahead and held for its minute.
        if self.intake_enabled:
            try:
                rec = self.run_recurring()
                if rec and rec.get("queued"):
                    self._record("recurring", True, rec)
            except Exception as exc:
                logger.exception("recurring sends failed")
        # Held emails are NOT sent from here any more (2026-11-12): this round can spend many
        # minutes on mail intake and on reading new records with the model, and a bill notice
        # that was due at 18:20 was still waiting behind it. See outbox_pass / start().
        if self.intake_enabled:
            try:
                flushed = self.chain.flush_debounced()
                if flushed:
                    self._record("tasks_cards", "error" not in flushed, flushed)
            except Exception as exc:
                logger.exception("debounced tasks/cards failed")
        if self.intake_enabled and self._due_nightly() and self._claim_daily("nightly"):
            day = self._day()
            try:
                sweep = self.run_intake(kind="sweep", hours=72)
                nightly = self.chain.nightly()
                self.runs.insert_one({"job": "nightly", "day": day, "ok": True, "detail": {"sweep": sweep.get("intake"), "nightly": {k: str(v)[:200] for k, v in nightly.items()}},
                                      "at": datetime.now(timezone.utc)})
                self._release_daily("nightly", True)
            except Exception as exc:
                logger.exception("nightly sweep failed")
                self.runs.insert_one({"job": "nightly", "day": day, "ok": False, "detail": str(exc)[:400], "at": datetime.now(timezone.utc)})
                self._release_daily("nightly", False)
        # Hourly "what's new" cards were retired 2026-09-12 (admin directive):
        # cards are written once a day inside the morning cycle, with the tasks.
        # Money and the Wes agenda run BEFORE the briefing so the brief reads the
        # morning's ledger, not yesterday's. Recorded per day; a failure retries on
        # the next tick rather than waiting for tomorrow.
        # Admin switch (2026-09-24): the daily analysis — investigation,
        # follow-ups, resolution, tasks, cards, ledger, sheets, brief — is paused
        # until Rakesh says resume. Read from the database on every tick so it
        # takes effect on the server at once. Mail intake and the outbox go on.
        if not self.cycle_enabled():
            if not getattr(self, "_paused_logged", False):
                logger.info("scheduler: the daily analysis is PAUSED by admin (settings.morning_cycle_enabled=false); mail intake continues")
                self._paused_logged = True
            return
        self._paused_logged = False
        if self._due_daily("money_wes") and self._claim_daily("money_wes"):
            day = self._day()
            try:
                out = self.run_money_and_wes()
                # A pass whose model calls all failed (bad key, outage) is a failure,
                # not a success to record — otherwise the day is marked done with
                # nothing built.
                ok = not out.get("all_failed")
                self.runs.insert_one({"job": "money_wes", "day": day, "ok": ok, "detail": {k: str(v)[:400] for k, v in out.items()}, "at": datetime.now(timezone.utc)})
                self._release_daily("money_wes", ok)
            except Exception as exc:
                logger.exception("money/wes daily run failed")
                self.runs.insert_one({"job": "money_wes", "day": day, "ok": False, "detail": str(exc)[:400], "at": datetime.now(timezone.utc)})
                self._release_daily("money_wes", False)
        if self._due_briefing() and self._claim_daily("briefing"):
            b = Briefing(self.mongo, anthropic_api_key=self.key)
            all_ok = True
            for u in self.users:
                try:
                    b.generate(u)
                    self._record(f"briefing:{u}", True, "written")
                except Exception as exc:
                    all_ok = False
                    logger.exception("briefing failed for %s", u)
                    self._record(f"briefing:{u}", False, str(exc)[:400])
            self._release_daily("briefing", all_ok)

    def start(self) -> None:
        def loop():
            time.sleep(20)   # let the API finish booting
            while not self._stop.is_set():
                try:
                    self.tick()
                except Exception:
                    logger.exception("scheduler tick failed")
                self._stop.wait(60)
        threading.Thread(target=loop, name="scheduler", daemon=True).start()

        def mail_loop():
            time.sleep(25)
            while not self._stop.is_set():
                try:
                    self.outbox_pass()
                except Exception:
                    logger.exception("outbox pass failed")
                self._stop.wait(20)
        threading.Thread(target=mail_loop, name="outbox", daemon=True).start()

    def stop(self) -> None:
        self._stop.set()
