"""Brain API — the property files, the drafts, the chat.

    GET  /brain/home                          today: drafts waiting, your to-dos, what changed, every property in a line
    GET  /brain/properties/{pid}              one property file with its week, drafts and money
    POST /brain/properties/{pid}/items        add a to-do          PATCH …/items/{id}   edit / close / reopen
    GET  /brain/drafts                        replies waiting      GET/PATCH /brain/drafts/{id}
    POST /brain/drafts/{id}/redo              rewrite with an instruction (job)
    POST /brain/drafts/{id}/outlook           put it in the Outlook Drafts folder
    POST /brain/drafts/{id}/send              send it now from Rakesh Sir's mailbox (Rakesh Sir only)
    POST /brain/drafts/{id}/team              hand it to people on the team: on their list, and an email to them
    GET  /brain/chat/threads                  chat threads for a property (or the portfolio)
    POST /brain/chat/threads                  start one            GET /brain/chat/threads/{id}
    POST /brain/chat/threads/{id}/files       attach files
    POST /brain/chat/threads/{id}/ask         ask (job; text streams on /jobs/{job_id}/stream)
    POST /brain/run                           read whatever has arrived, now (job)
    GET/POST /brain/settings                  automatic reading on/off; Outlook drafts on/off
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from fastapi import Body, FastAPI, File, HTTPException, Response, UploadFile
from pydantic import BaseModel

from mangotree.api import data, swr
from mangotree.api.auth import CurrentUser, CurrentViewer, PropertyViewer, is_partner, may_see
from mangotree.config.registry import PROPERTY_INDEX
from mangotree.core.logging import logger
from mangotree.storage.mongo import Mongo

from . import attach
from . import config as bc
from .answers import FOLLOWUP_OWNER, Answers, attach_weekly, for_partner
from .chat import ChatEngine
from .context import Records, money_lines
from .drafts import DraftWriter
from .lessons import Lessons, changed_enough
from . import snapshot
from .buildertrend import Buildertrend
from .sitework import SiteWork
from .billtrack import STEPS, BillTracker
from .billmail import BillMail
from .store import BrainStore, active_property_ids, all_file_ids, name_of, now
from .updater import Updater


class ItemBody(BaseModel):
    title: str
    owner: str = "rakesh"
    due: Optional[str] = None
    detail: str = ""
    kind: str = "action"


class ItemPatch(BaseModel):
    status: Optional[str] = None           # open | done | dropped
    title: Optional[str] = None
    detail: Optional[str] = None
    owner: Optional[str] = None
    due: Optional[str] = None
    note: Optional[str] = None


class AttachBody(BaseModel):
    sha256: str


class DraftPatch(BaseModel):
    subject: Optional[str] = None
    body: Optional[str] = None
    status: Optional[str] = None           # ready | sent | dismissed
    to: Optional[List[Dict[str, str]]] = None
    cc: Optional[List[Dict[str, str]]] = None


class SheetLineBody(BaseModel):
    key: str
    work_done: Optional[str] = None
    note: Optional[str] = None
    approved: Optional[str] = None       # an amount; "" goes back to what Buildertrend shows
    paid: Optional[str] = None
    category: Optional[str] = None
    assign: Optional[str] = None         # the key of the proposal line a bill belongs to; "" takes it off again


class SheetEntryBody(BaseModel):
    id: Optional[str] = None
    category: str = ""
    title: str = ""
    amount: Optional[str] = None
    date: Optional[str] = None
    approved: bool = False
    paid: bool = False
    note: str = ""


class SheetFigureBody(BaseModel):
    key: str
    value: Optional[str] = None


class FollowMarkBody(BaseModel):
    key: str
    state: str = "done"          # done | later | open
    note: str = ""


class StepBody(BaseModel):
    step: str
    done: bool = True
    quiet: bool = False        # "Manju Sir approved" ticked as part of "mark ready to pay": no approval email, the ready-to-pay one follows


class BillCommentBody(BaseModel):
    text: str = ""


class BillLineBody(BaseModel):
    key: str
    decision: Optional[str] = None       # "ok" | "hold" | "" (clear the mark); None leaves it as it is
    note: Optional[str] = None


class RemindBody(BaseModel):
    to: str
    key: str


class TaskBody(BaseModel):
    to: str
    title: str
    detail: str = ""
    due: Optional[str] = None
    property_id: Optional[str] = None


class RedoBody(BaseModel):
    instruction: str = ""


class TeamBody(BaseModel):
    to: List[str]
    note: str = ""


class ThreadBody(BaseModel):
    property_id: Optional[str] = None


class AnswerBody(BaseModel):
    text: str = ""
    index: Optional[int] = None      # a weekly question, by its place in the list
    key: Optional[str] = None        # a follow-up, by its key


class AskBody(BaseModel):
    text: str
    file_ids: List[str] = []


def install(app: FastAPI, mongo: Mongo, jobs) -> None:
    store = BrainStore(mongo)
    engine = ChatEngine(mongo, store)
    writer = DraftWriter(mongo, store)
    updater = Updater(mongo, store)
    records = Records(mongo)
    lessons = Lessons(mongo, store)

    def _file_id(pid: str) -> str:
        if pid != bc.GENERAL_ID and pid not in PROPERTY_INDEX:
            raise HTTPException(404, f"unknown property {pid}")
        return pid

    def _seen_by(user: Dict[str, Any], pid: str) -> str:
        """A property this session may see (Wes's and Kelly's login: their own and General only)."""
        pid = _file_id(pid)
        if not may_see(user, pid):
            raise HTTPException(404, f"unknown property {pid}")
        return pid

    def _draft_view(d: Dict[str, Any], named: Optional[Dict[str, str]] = None) -> Dict[str, Any]:
        from .myday import for_names, holders
        d = dict(d)
        d["properties"] = [{"property_id": p, "name": name_of(p)} for p in d.get("property_ids") or []]
        # Whom the reply is for: the page says "For Manjunath Sir" / "For Rakesh Sir" (2026-11-30).
        d["for"] = holders(d, named)
        d["for_names"] = for_names(d["for"])
        # JP Sir is never on To (unless the reply is written to him) or Copy; he goes in Bcc on every reply (2026-12-01).
        # (A reply already sent or set aside is shown as it was.)
        if d.get("status") == "ready":
            lines = writer.lines_of(d)
            d["cc"], d["bcc"] = lines["cc"], lines["bcc"]
        # Send pressed and Outlook still at work (a few seconds): the reply is on its way, not waiting.
        at = d.get("sending_at")
        d["sending"] = bool(d.get("status") == "ready" and isinstance(at, datetime) and at.replace(tzinfo=at.tzinfo or timezone.utc) > now() - writer.SENDING_FOR)
        d.pop("usage", None)
        d.pop("retrieval", None)         # the search passages behind a draft are not shown on any screen
        # Its words say a file is attached and nothing is (2026-12-01): the page and the Send dialog say so.
        d["files_missing"] = attach.missing_file(d)
        return d

    def _item_view(i: Dict[str, Any], pid: str) -> Dict[str, Any]:
        overdue = bool(i.get("due") and i["due"].replace(tzinfo=i["due"].tzinfo or timezone.utc) < now() and i.get("status") == "open")
        return {**i, "property_id": pid, "property": name_of(pid), "overdue": overdue}

    def _summary(f: Dict[str, Any], drafts_by: Dict[str, int]) -> Dict[str, Any]:
        items = BrainStore.open_items(f)
        return {"property_id": f["property_id"], "name": f.get("name") or name_of(f["property_id"]), "headline": f.get("headline") or "",
                "updated_at": f.get("updated_at"), "last_event_at": f.get("last_event_at"), "open": len(items),
                "open_mine": {o: sum(1 for i in items if i.get("owner") == o) for o in ("rakesh", "jp", "manjunath", "shivansh")},
                "waiting": sum(1 for i in items if i.get("kind") == "waiting"), "drafts": drafts_by.get(f["property_id"], 0),
                "watch": len(f.get("watch") or []), "is_general": f["property_id"] == bc.GENERAL_ID}

    # ---------------------------------------------------------------- home
    warming = {"on": False}      # true only while pages are being pre-read at start-up: that must not start jobs

    @app.get("/brain/home")
    @swr.cached("home", fresh=20, keep=120)
    def brain_home(days: int = 3, user=CurrentUser):
        me = user.get("user_id")
        # Independent reads, side by side: the page waits for the slowest one, not for the sum.
        g = swr.gather(
            files=store.list_files,
            drafts=lambda: store.list_drafts(),
            activity=lambda: store.recent_activity(None, days=max(1, min(days, 14)), limit=120),
            pending=lambda: swr.memo("pending-records", 60, lambda: len(updater.pending(limit=200))),
            sent=lambda: list(store.drafts.find({"status": "sent", "kept_ratio": {"$exists": True}}, {"_id": 0, "kept_ratio": 1, "sent_as_written": 1}).limit(500)),
            enabled=lambda: bool(store.setting(bc.SETTING_ENABLED, True)),
            outlook=lambda: bool(store.setting(bc.SETTING_OUTLOOK_DRAFTS, False)),
            on_open=lambda: bool(store.setting(bc.SETTING_READ_ON_OPEN, True)),
        )
        files, activity, pending, sent = g["files"], g["activity"], g["pending"], g["sent"]
        drafts = [d for d in g["drafts"] if d.get("status") == "ready"]
        # Has any waiting draft been answered since it was written? Checked without holding
        # the page; if the check closes or flags one, the remembered answer is dropped.
        writer.refresh_soon(drafts, on_change=swr.clear)
        drafts_by: Dict[str, int] = {}
        for d in drafts:
            for p in d.get("property_ids") or []:
                drafts_by[p] = drafts_by.get(p, 0) + 1
        todos, waiting = [], []
        for f in files:
            for i in BrainStore.open_items(f):
                row = _item_view(i, f["property_id"])
                (waiting if i.get("kind") == "waiting" else todos).append(row)
        far = datetime(2999, 1, 1, tzinfo=timezone.utc)
        todos.sort(key=lambda i: (0 if i.get("owner") == me else 1, i.get("due") or far, i.get("opened_at") or far))
        for a in activity:
            a["property"] = name_of(a["property_id"])
        built = [f for f in files if f.get("built_at")]
        # Records that arrived and have not been read into the files yet are read now,
        # without anyone pressing anything: the page must not show a to-do an email settled.
        reading = any(j.kind == "brain_run" and j.status in ("queued", "running") for j in list(jobs.jobs.values()))
        if pending and not reading and g["enabled"] and g["on_open"] and not warming["on"]:
            jobs.start("brain_run", {"by": "auto", "why": "unread records when Today was opened"},
                       lambda job: data.clean(updater.run_pending(emit=job.emit)))
            reading = True
        return data.clean({
            "me": me, "properties": [_summary(f, drafts_by) for f in files],
            "missing": [{"property_id": p, "name": name_of(p)} for p in all_file_ids() if p not in {f["property_id"] for f in built}],
            "drafts": [_draft_view(d) for d in drafts], "todos": todos, "waiting": waiting, "activity": activity,
            "pending_records": pending, "reading": reading,
            "stats": {"drafts_sent": len(sent), "sent_as_written": sum(1 for s in sent if s.get("sent_as_written")),
                      "avg_kept": round(sum(s.get("kept_ratio") or 0 for s in sent) / len(sent), 2) if sent else None},
            "settings": {"enabled": g["enabled"], "outlook_drafts": g["outlook"], "read_on_open": g["on_open"], "run_hours": list(bc.RUN_HOURS)},
        })

    @app.get("/brain/counts")
    @swr.cached("counts", fresh=30, keep=300)
    def brain_counts(user=CurrentViewer):
        """For the sidebar: how many replies are waiting, and which files exist."""
        rows = list(store.files.find({}, {"_id": 0, "property_id": 1, "open_items.status": 1, "open_items.owner": 1,
                                          "stage.stage": 1, "stage.recovery": 1, "stage.listed_date": 1}))
        staged = [r for r in rows if r.get("stage")]
        if is_partner(user):
            # Wes's and Kelly's login: only which list each of their properties is in.
            return {"drafts": 0, "bills": 0, "followups": None, "followups_high": None, "open": {},
                    "groups": {r["property_id"]: snapshot.group_of(r["stage"]) for r in staged if may_see(user, r["property_id"])}}
        mine = ROLE_OWNER.get(user.get("role") or "")
        try:
            known = _follow_items(wait=False)
            follow = followups.counts([i for i in known if not i.get("mark")]) if known is not None else {}
        except Exception:
            logger.exception("follow-up counts failed")
            follow = {}
        if _own_replies_only(user):           # Manjunath Sir's "To reply" counts his own replies only (2026-11-30)
            from .myday import holders, named_drafts
            named = named_drafts(store.list_files())
            n_drafts = sum(1 for d in store.list_drafts(status=["ready"], limit=500) if user["user_id"] in holders(d, named))
        else:
            n_drafts = store.drafts.count_documents({"status": "ready"})
        return {"drafts": n_drafts, "bills": billtrack.open_count(),
                "followups": (follow.get(mine) or {}).get("open") if mine else None, "followups_high": (follow.get(mine) or {}).get("high") if mine else None,
                "groups": {r["property_id"]: snapshot.group_of(r["stage"]) for r in staged},
                "market_days": {r["property_id"]: snapshot.days_on_market(r["stage"]) for r in staged if snapshot.group_of(r["stage"]) == "market"},
                "open": {r["property_id"]: sum(1 for i in r.get("open_items") or [] if i.get("status") == "open" and i.get("owner") == user.get("user_id")) for r in rows}}

    # ---------------------------------------------------------- what is new in the side panel
    RECENT_DAYS = 2
    #: A reading-over of the lists and a correction are the system's own housekeeping, not something that happened on the deal.
    NOT_NEWS = ("sweep", "correction")

    def _latest_by_property(since: datetime) -> Dict[str, datetime]:
        """The newest thing that happened on each property since ``since``: an email in or out, a call,
        a reply sent, a to-do done, a daily log from the site, a bill entered."""
        latest: Dict[str, datetime] = {}

        def take(pid: Any, at: Any) -> None:
            if pid and isinstance(at, datetime):
                at = at.replace(tzinfo=at.tzinfo or timezone.utc)
                if at >= since and at <= now() and (pid not in latest or at > latest[pid]):
                    latest[pid] = at
        for a in store.activity.find({"at": {"$gte": since}, "kind": {"$nin": list(NOT_NEWS)}}, {"_id": 0, "property_id": 1, "at": 1}):
            take(a.get("property_id"), a.get("at"))
        for l in mongo.db["bt_daily_logs"].find({"date": {"$gte": since}}, {"_id": 0, "property_id": 1, "date": 1}):
            take(l.get("property_id"), l.get("date"))
        for b in mongo.db["bt_bills"].find({"created": {"$gte": since}}, {"_id": 0, "property_id": 1, "created": 1}):
            take(b.get("property_id"), b.get("created"))
        return latest

    @app.get("/brain/recent")
    def brain_recent(user=CurrentViewer):
        """For the side panel: the properties something happened on in the last two days (newest first),
        and which of them this person has not opened since."""
        latest = {p: at for p, at in _latest_by_property(now() - timedelta(days=RECENT_DAYS)).items() if may_see(user, p)}
        seen = {s["property_id"]: s["at"].replace(tzinfo=s["at"].tzinfo or timezone.utc)
                for s in mongo.db["property_seen"].find({"user_id": user["user_id"], "property_id": {"$in": list(latest)}}, {"_id": 0, "property_id": 1, "at": 1})}
        # This person's own questions in a property's chat (2026-12-01): a property with a question still being answered
        # shows a spinner; one whose answer came after they last had the property open is in bold until they open it.
        asking = sorted({(j.meta or {}).get("property_id") or bc.GENERAL_ID for j in list(jobs.jobs.values())
                         if j.kind == "brain_chat" and j.status in ("queued", "running") and (j.meta or {}).get("by") == user["user_id"]})
        done_at: Dict[str, datetime] = {}
        for j in mongo.db["jobs"].find({"kind": "brain_chat", "meta.by": user["user_id"], "status": "done", "finished_at": {"$gte": now() - timedelta(days=RECENT_DAYS)}},
                                       {"_id": 0, "meta.property_id": 1, "finished_at": 1}):
            pid, at = (j.get("meta") or {}).get("property_id") or bc.GENERAL_ID, j["finished_at"].replace(tzinfo=j["finished_at"].tzinfo or timezone.utc)
            done_at[pid] = max(at, done_at.get(pid, at))
        seen_done = {s["property_id"]: s["at"].replace(tzinfo=s["at"].tzinfo or timezone.utc)
                     for s in mongo.db["property_seen"].find({"user_id": user["user_id"], "property_id": {"$in": list(done_at)}}, {"_id": 0, "property_id": 1, "at": 1})}
        answered = [pid for pid, at in done_at.items() if pid not in asking and (pid not in seen_done or seen_done[pid] < at)]
        return data.clean({"days": RECENT_DAYS, "recent": dict(sorted(latest.items(), key=lambda kv: kv[1], reverse=True)),
                           "unseen": [pid for pid, at in latest.items() if pid not in seen or seen[pid] < at],
                           "asking": asking, "answered": answered})

    @app.post("/brain/properties/{pid}/seen")
    def brain_property_seen(pid: str, user=CurrentViewer):
        """This person has the property open now: its green mark in the side panel goes."""
        pid = _seen_by(user, pid)
        mongo.db["property_seen"].update_one({"user_id": user["user_id"], "property_id": pid}, {"$set": {"at": now()}}, upsert=True)
        return {"ok": True}

    # ---------------------------------------------------------- properties
    bt = Buildertrend(mongo)
    sitework = SiteWork(mongo, store)
    billtrack = BillTracker(mongo)
    billmail = BillMail(mongo, store)
    from .billcheck import BillCheck
    billcheck = BillCheck(mongo, store)

    @app.get("/brain/bills")
    @swr.cached("bills", fresh=15, keep=120, per_user=False)
    def brain_bills(view: str = "open", user=CurrentUser):
        """The contractor's bills RKB is handling, with RKB's own four steps and when each was done."""
        g = swr.gather(rows=lambda: billtrack.rows("paid" if view == "paid" else "open"), pulled=bt.last_pull, held=billtrack.held_back)
        mails = billmail.states([r["bill_id"] for r in g["rows"]])
        checked = billcheck.summaries([r["bill_id"] for r in g["rows"]])
        for r in g["rows"]:
            r["mail"] = mails.get(r["bill_id"], {})
            r["check"] = checked.get(r["bill_id"])
        return data.clean({"view": "paid" if view == "paid" else "open", "steps": [{"key": k, "label": l} for k, l in STEPS], "rows": g["rows"], "pulled_at": g["pulled"],
                           "mail_to": billmail.recipients(),
                           "held_back": g["held"]})

    @app.get("/brain/bills/{bill_id}/mail-preview")
    def brain_bill_mail_preview(bill_id: int, step: str = "paid", user=CurrentUser):
        """What the automatic email for this bill and step would say. Nothing is sent or queued."""
        row = next((r for v in ("open", "paid") for r in billtrack.rows(v) if r["bill_id"] == bill_id), None)
        if not row:
            raise HTTPException(404, "That bill is not on the Bills page.")
        try:
            m = billmail.compose(row, step, user.get("name") or "you")
        except ValueError as exc:
            raise HTTPException(400, str(exc))
        return data.clean({"to": m["to"], "cc": m["cc"], "subject": m["subject"], "text": m["text"], "html": m["html"]})

    @app.post("/brain/bills/{bill_id}/steps")
    def brain_bill_step(bill_id: int, body: StepBody, user=CurrentUser):
        try:
            row = billtrack.set_step(bill_id, body.step, body.done, user)
            # "Manju Sir approved", "Ready to pay" and "Paid" send their email by themselves (see
            # brain/billmail.py); unticking before it has gone cancels it. A mail problem never undoes the tick.
            row["mail_result"] = None if (body.quiet and body.done and body.step == "manju_approved") else billmail.on_step(row, body.step, body.done, user)
            row["mail"] = billmail.state(row["bill_id"])
            return data.clean(row)
        except ValueError as exc:
            raise HTTPException(400, str(exc))
        except KeyError:
            raise HTTPException(404, "That bill is not on file.")

    # ---------------------------------------------------------- brokers and agents, by area
    from .brokers import Brokers
    brokers = Brokers(mongo)

    @app.get("/brain/brokers")
    @swr.cached("brokers", fresh=60, keep=900, per_user=False)
    def brain_brokers(user=CurrentUser):
        """The agents and brokers RKB knows, by the area of its properties (see brain/brokers.py)."""
        return data.clean(brokers.page())

    @app.post("/brain/bills/{bill_id}/comment")
    def brain_bill_comment(bill_id: int, body: BillCommentBody, user=CurrentUser):
        """RKB's own comment on a bill (the Comment column). An empty text removes it. Nothing is sent."""
        try:
            return data.clean({"bill_id": bill_id, "comment": billtrack.set_comment(bill_id, body.text, user)["comment"]})
        except KeyError:
            raise HTTPException(404, "That bill is not on file.")

    # ---------------------------------------------------------- one bill, checked line by line
    def _bill_check_page(d: Dict[str, Any], user: Dict[str, Any]) -> Dict[str, Any]:
        """The check, with who the page's "ready to pay" email goes to and whether it has gone."""
        return data.clean({**d, "can": {"lines": user.get("role") in ("ceo", "accountant", "operations", "team")},
                           "mail_to": billmail.recipients(), "mail": billmail.state(d["bill_id"])})

    @app.get("/brain/bills/{bill_id}/check")
    @swr.cached("bill-check", fresh=10, keep=120)
    def brain_bill_check(bill_id: int, user=CurrentUser):
        """One bill against the proposal and the site record: which line, how much, and what supports it."""
        try:
            return _bill_check_page(billcheck.draw(bill_id), user)
        except KeyError:
            raise HTTPException(404, "That bill is not on file.")

    @app.post("/brain/bills/{bill_id}/check/read")
    def brain_bill_check_read(bill_id: int, user=CurrentUser):
        """Read the contractor's logs and photos against this bill's lines (one Opus reading, in the background)."""
        if user.get("role") not in ("ceo", "accountant", "operations", "team"):
            raise HTTPException(403, "Only RKB's team can start a reading.")
        if not mongo.db["bt_bills"].count_documents({"bill_id": int(bill_id)}, limit=1):
            raise HTTPException(404, "That bill is not on file.")
        job = jobs.start("bill_check", {"bill_id": bill_id, "by": user["user_id"]}, lambda job: data.clean(billcheck.read(bill_id) or {"none": True}))
        return {"job_id": job.job_id}

    @app.post("/brain/bills/{bill_id}/check/line")
    def brain_bill_check_line(bill_id: int, body: BillLineBody, user=CurrentUser):
        try:
            return _bill_check_page(billcheck.decide(bill_id, body.key, user, decision=body.decision, note=body.note), user)
        except PermissionError as exc:
            raise HTTPException(403, str(exc))
        except ValueError as exc:
            raise HTTPException(400, str(exc))
        except KeyError:
            raise HTTPException(404, "That bill is not on file.")

    def _reading_head(pid: str) -> Optional[Dict[str, Any]]:
        """The site-work reading in brief, for the top of the page."""
        a = sitework.latest(pid)
        if not a:
            return None
        return {k: a.get(k) for k in ("at", "overall", "one_line", "headline", "phase", "workmanship", "pace", "documentation", "stats", "photos_shown", "photos_posted")} | {
            "best_photos": (a.get("best_photos") or [])[:6], "flagged": sum(1 for o in a.get("observations") or [] if o.get("kind") != "good")}

    @app.get("/brain/properties/{pid}/site/analysis")
    @swr.cached("site-analysis", fresh=60, keep=900)
    def brain_site_analysis(pid: str, user=PropertyViewer):
        pid = _file_id(pid)
        g = swr.gather(a=lambda: sitework.latest(pid), photos=lambda: bt.latest_photos(pid, limit=12), s=lambda: bt.summary(pid))
        return data.clean({"analysis": g["a"], "latest_photos": g["photos"], "in_buildertrend": g["s"]["in_buildertrend"],
                           "last_log": bt._day(g["s"]["last_log"]), "logs_total": g["s"]["logs_total"], "pulled_at": g["s"]["pulled_at"]})

    @app.post("/brain/properties/{pid}/site/analysis")
    def brain_site_analyse(pid: str, user=CurrentUser):
        pid = _file_id(pid)
        if user.get("role") != "ceo":
            raise HTTPException(403, "only Rakesh Sir can start a new reading")
        job = jobs.start("site_work", {"property_id": pid, "by": user["user_id"]}, lambda job: data.clean(sitework.analyse(pid) or {"none": True}))
        return {"job_id": job.job_id}

    # ------------------------------------------------ the weekly update (2026-12-01)
    from .weekly import Weekly
    weekly = Weekly(mongo, store)
    answers = Answers(mongo)
    try:
        answers.ensure_indexes()
    except Exception:
        logger.exception("partner_answers index not made")
    try:
        weekly.ensure_indexes()
    except Exception:
        logger.exception("weekly_updates indexes")

    def _week(s: Optional[str]) -> Optional[datetime]:
        if not s:
            return None
        try:
            return datetime.strptime(s[:10], "%Y-%m-%d").replace(tzinfo=timezone.utc)
        except ValueError:
            raise HTTPException(400, "week must be YYYY-MM-DD")

    @app.get("/brain/weekly")
    def brain_weekly(week: Optional[str] = None, user=CurrentViewer):
        out = weekly.page(_week(week))
        if out.get("week"):
            attach_weekly(out["properties"], answers.weekly_for(out["week"]))
        partner = is_partner(user)
        if partner:
            out["properties"] = for_partner(out["properties"], user)
        out["can_write"] = user.get("role") == "ceo"
        out["writing"] = bool(jobs.active_of_kind("weekly"))
        # Who answers here: Wes's or Kelly's login answers the questions written to them (and ROI's follow-ups).
        out["answers_as"] = user["user_id"] if partner else None
        out["followups"] = _roi_followups(user)
        return data.clean(out)

    def _roi_followups(user: Dict[str, Any]) -> List[Dict[str, Any]]:
        """ROI's open follow-ups (worked out from the records), with what Wes or Kelly answered.
        Their login sees all of theirs; RKB sees the ones that have been answered."""
        try:
            items = _follow_items(wait=is_partner(user)) or []
        except Exception:
            logger.exception("follow-ups for the weekly update failed")
            return []
        mine = [i for i in items if i.get("owner") == FOLLOWUP_OWNER and not i.get("mark") and may_see(user, i.get("property_id"))]
        got = answers.followups_for([i["key"] for i in mine])
        rows = [{**{k: i.get(k) for k in ("key", "property_id", "property", "title", "detail", "days", "level")}, "answer": got.get(i["key"])} for i in mine]
        return rows if is_partner(user) else [r for r in rows if r["answer"]]

    @app.post("/brain/weekly/{week}/{pid}/answer/{to}")
    def brain_weekly_answer(week: str, pid: str, to: str, body: AnswerBody, user=CurrentViewer):
        """Wes or Kelly answers one of the questions written to them (empty text takes the answer back)."""
        if not is_partner(user) or to != user["user_id"]:
            raise HTTPException(403, "only the person the questions are written to answers them here")
        w, pid = _week(week), _seen_by(user, pid)
        row = weekly.coll.find_one({"week": w, "property_id": pid}, {"_id": 0, "asks": 1})
        qs = (((row or {}).get("asks") or {}).get(to) or {}).get("questions") or []
        if body.index is None or not 0 <= body.index < len(qs):
            raise HTTPException(404, "no such question in that week's update")
        return data.clean({"answer": answers.answer_weekly(w, pid, to, body.index, qs[body.index], body.text, user)})

    @app.post("/brain/followups/answer")
    def brain_followup_answer(body: AnswerBody, user=CurrentViewer):
        """Wes or Kelly answers one of ROI's follow-ups."""
        if not is_partner(user):
            raise HTTPException(403, "follow-ups are answered here by ROI's logins")
        item = next((i for i in _follow_items() or [] if i.get("key") == body.key and i.get("owner") == FOLLOWUP_OWNER), None)
        if not item or not may_see(user, item.get("property_id")):
            raise HTTPException(404, "no such follow-up")
        return data.clean({"answer": answers.answer_followup(item["key"], item.get("title") or "", item.get("property_id"), body.text, user)})

    @app.post("/brain/weekly/write")
    def brain_weekly_write(user=CurrentUser):
        if user.get("role") != "ceo":
            raise HTTPException(403, "only Rakesh Sir can write the weekly update")
        if jobs.active_of_kind("weekly"):
            raise HTTPException(409, "the weekly update is already being written")
        job = jobs.start("weekly", {"by": user["user_id"]}, lambda job: data.clean(weekly.write_all(emit=job.emit)))
        return {"job_id": job.job_id}

    @app.post("/brain/weekly/{week}/{pid}/ask/{to}")
    def brain_weekly_ask(week: str, pid: str, to: str, user=CurrentUser):
        try:
            draft_id = weekly.ask_draft(_week(week), _file_id(pid), to, user)
        except KeyError:
            raise HTTPException(404, "no such email in that week's update")
        swr.clear()
        return {"draft_id": draft_id}

    @app.get("/brain/site/photo/{file_id}")
    def brain_site_photo(file_id: int, user=CurrentViewer):
        if is_partner(user):
            # Wes's and Kelly's login (the photos on the weekly update): a site photo of one of their properties only.
            p = bt.photos.find_one({"file_id": int(file_id)}, {"_id": 0, "job_id": 1})
            job = bt.jobs.find_one({"job_id": p.get("job_id")}, {"_id": 0, "property_id": 1}) if p and p.get("job_id") is not None else None
            if not job or not may_see(user, job.get("property_id")):
                raise HTTPException(404, "That photo has not been brought over from Buildertrend.")
        url = bt.photo_url(file_id)
        if url:
            # On the server's storage: send the browser there. The image does not pass through, or rest on, this machine.
            from fastapi.responses import RedirectResponse
            return RedirectResponse(url, status_code=302, headers={"Cache-Control": "private, max-age=600"})
        blob = bt.photo(file_id)
        if not blob:
            raise HTTPException(404, "That photo has not been brought over from Buildertrend.")
        return Response(content=blob, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=604800"})

    @app.get("/brain/bill-files/{file_id}")
    def brain_bill_file(file_id: int, user=CurrentUser):
        """A paper attached to a bill in Buildertrend (receipt, invoice, photo), opened in the browser. RKB's team only:
        an invoice can carry the vendor's bank details."""
        if user.get("role") not in ("ceo", "accountant", "operations", "team"):
            raise HTTPException(403, "Only RKB's team can open a bill's attached files.")
        f = bt.bill_files.find_one({"file_id": int(file_id)}, {"_id": 0, "title": 1, "ext": 1})
        blob = bt.bill_file(file_id) if f else None
        if not blob:
            raise HTTPException(404, "That file has not been brought over from Buildertrend.")
        media = {"pdf": "application/pdf", "jpg": "image/jpeg", "jpeg": "image/jpeg", "png": "image/png", "webp": "image/webp", "gif": "image/gif"}.get(f.get("ext") or "", "application/octet-stream")
        name = "".join(c if c.isalnum() or c in " ._-" else "_" for c in (f.get("title") or f"file {file_id}"))[:120]
        return Response(content=blob, media_type=media, headers={"Content-Disposition": f'inline; filename="{name}"', "Cache-Control": "private, max-age=3600"})

    @app.get("/brain/properties/{pid}/site/logs")
    @swr.cached("site-logs", fresh=60, keep=900)
    def brain_site_logs(pid: str, skip: int = 0, limit: int = 30, user=PropertyViewer):
        return data.clean(bt.logs_page(_file_id(pid), skip=skip, limit=limit))

    @app.get("/brain/properties/{pid}/site/bills")
    @swr.cached("site-bills", fresh=60, keep=900)
    def brain_site_bills(pid: str, user=PropertyViewer):
        return data.clean(bt.bills_page(_file_id(pid)))

    # ---------------------------------------------------------- the money sheet
    from .moneysheet import MoneySheet
    sheet = MoneySheet(mongo, store)

    @app.get("/brain/properties/{pid}/sheet")
    def brain_sheet(pid: str, user=CurrentViewer):
        """The proposal line by line with what is billed, paid and held back, and the deal's figures.
        Wes's and Kelly's login reads it and changes nothing (role "contractor": both are false)."""
        return data.clean({**sheet.build(_seen_by(user, pid)), "can": {"figures": user.get("role") in ("ceo", "accountant"),
                                                                    "lines": user.get("role") in ("ceo", "accountant", "operations", "team")}})

    @app.get("/brain/properties/{pid}/sheet.xlsx")
    def brain_sheet_xlsx(pid: str, user=CurrentViewer):
        pid = _seen_by(user, pid)
        return Response(sheet.xlsx(pid), media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                        headers={"Content-Disposition": f'attachment; filename="money-sheet-{pid}.xlsx"'})

    @app.post("/brain/properties/{pid}/sheet/line")
    def brain_sheet_line(pid: str, body: SheetLineBody, user=CurrentUser):
        try:
            return data.clean(sheet.set_line(_file_id(pid), body.key, user, work_done=body.work_done, note=body.note,
                                             approved=body.approved, paid=body.paid, category=body.category, assign=body.assign))
        except PermissionError as exc:
            raise HTTPException(403, str(exc))
        except ValueError as exc:
            raise HTTPException(400, str(exc))

    @app.post("/brain/properties/{pid}/sheet/accept-suggestions")
    def brain_sheet_accept(pid: str, user=CurrentUser):
        try:
            return sheet.accept_suggestions(_file_id(pid), user)
        except PermissionError as exc:
            raise HTTPException(403, str(exc))

    @app.post("/brain/properties/{pid}/sheet/entry")
    def brain_sheet_entry(pid: str, body: SheetEntryBody, user=CurrentUser):
        """Add or change a payment that is not a line of the proposal (contingency, paid to the homeowner, ...)."""
        try:
            return data.clean(sheet.save_entry(_file_id(pid), user, entry_id=body.id, category=body.category, title=body.title, amount=body.amount,
                                               date=body.date, approved=body.approved, paid=body.paid, note=body.note))
        except PermissionError as exc:
            raise HTTPException(403, str(exc))
        except ValueError as exc:
            raise HTTPException(400, str(exc))

    @app.delete("/brain/properties/{pid}/sheet/entry/{entry_id}")
    def brain_sheet_entry_delete(pid: str, entry_id: str, user=CurrentUser):
        try:
            return data.clean(sheet.delete_entry(_file_id(pid), entry_id, user))
        except PermissionError as exc:
            raise HTTPException(403, str(exc))
        except ValueError as exc:
            raise HTTPException(400, str(exc))

    @app.post("/brain/properties/{pid}/sheet/figure")
    def brain_sheet_figure(pid: str, body: SheetFigureBody, user=CurrentUser):
        try:
            return data.clean(sheet.set_figure(_file_id(pid), body.key, body.value, user))
        except PermissionError as exc:
            raise HTTPException(403, str(exc))
        except ValueError as exc:
            raise HTTPException(400, str(exc))

    # ---------------------------------------------------------- follow-ups and the alert on Today
    from .followlist import OWNERS, ROLE_OWNER, FollowUps
    followups = FollowUps(mongo, store)

    # The list is worked out from the records (a few reads per property). It is kept for a minute and
    # shared by the page, the alert on Today and the count in the side panel. The side panel never
    # waits for it: it shows the last count and has the list worked out again behind the scenes.
    import threading
    import time as _time
    _follow: Dict[str, Any] = {"at": 0.0, "items": None, "busy": False}
    _follow_lock = threading.Lock()

    def _follow_build() -> List[Dict[str, Any]]:
        try:
            items = followups.build(include_put_aside=True)
            _follow.update(at=_time.time(), items=items)
            return items
        finally:
            _follow["busy"] = False

    def _follow_items(wait: bool = True) -> Optional[List[Dict[str, Any]]]:
        if _follow["items"] is not None and _time.time() - _follow["at"] < 60:
            return _follow["items"]
        with _follow_lock:
            start = not _follow["busy"]
            if start:
                _follow["busy"] = True
        if wait:
            return _follow_build() if start else (_follow["items"] if _follow["items"] is not None else followups.build(include_put_aside=True))
        if start:
            threading.Thread(target=_follow_build, name="followups", daemon=True).start()
        return _follow["items"]

    @app.get("/brain/followups")
    def brain_followups(user=CurrentUser):
        """Who has to do what on the construction properties — worked out from the records each time."""
        items = _follow_items()
        open_items = [i for i in items if not i.get("mark")]
        return data.clean({"items": items, "counts": followups.counts(open_items), "owners": OWNERS, "me": ROLE_OWNER.get(user.get("role") or ""),
                           "message_for_wes": followups.message_for_wes(open_items), "properties": len(followups.construction())})

    @app.post("/brain/followups/mark")
    def brain_followup_mark(body: FollowMarkBody, user=CurrentUser):
        try:
            out = followups.mark(body.key, body.state, user, body.note)
        except ValueError as exc:
            raise HTTPException(400, str(exc))
        _follow["at"] = 0.0                      # the next look works the list out again
        return data.clean(out)

    @app.get("/brain/alerts")
    @swr.cached("alerts", fresh=60, keep=600)
    def brain_alerts(user=CurrentUser):
        """New on the construction jobs since Buildertrend was last read, and what waits for this person."""
        return data.clean(followups.alerts(user, items=[i for i in _follow_items() or [] if not i.get("mark")]))

    # ---------------------------------------------------------- my day, the team, a task given, the calls
    from .myday import TEAM, MyDay
    from .calls import Calls
    myday = MyDay(mongo, store, follow=lambda: _follow_items(wait=True))
    calls = Calls(mongo, store)

    @app.get("/brain/myday")
    @swr.cached("myday", fresh=15, keep=60)
    def brain_myday(user=CurrentUser):
        """The few things this person does first today, the rest for later — and, for Rakesh Sir, the team."""
        me = user.get("user_id")
        out = myday.board(me)
        out["people"] = [{"person": p, "name": t["name"]} for p, t in TEAM.items() if p != me]
        out["can_give"] = user.get("role") == "ceo"
        out["team"] = myday.team(me) if user.get("role") == "ceo" else None
        # What the last of the two daily runs settled for this person (2026-11-21).
        last = mongo.db["scheduled_runs"].find_one({"job": "brain", "detail.result.people": {"$exists": True}}, sort=[("at", -1)])
        if last:
            res = last["detail"]["result"]
            out["check"] = {"at": last["at"], "emails": res.get("emails"), **(res["people"].get(me) or {"left": 0, "replies_left": 0, "closed": [], "n_closed": 0})}
            # "Left" is what is on the To do list now, the same number the page shows above it — not the count
            # at the time of the run, which a to-do done or put aside since then has already made wrong.
            out["check"]["left"] = sum(1 for c in out["now"] + out["later"] if c["type"] != "reply")
        # A short update written for this person for today (2027-01-02), shown at the top of Today.
        # Kept in `today_notes` as {person, day: "YYYY-MM-DD" on the Eastern clock, title, body, by_name, at};
        # only today's shows, so yesterday's note leaves the page by itself.
        from mangotree.core.eastern import to_et
        today = to_et(datetime.now(timezone.utc)).strftime("%Y-%m-%d")
        n = mongo.db["today_notes"].find_one({"person": me, "day": today}, sort=[("at", -1)])
        out["note"] = {"title": n.get("title") or "", "body": n.get("body") or "", "by_name": n.get("by_name") or "", "at": n.get("at")} if n else None
        return data.clean(out)

    @app.post("/brain/tasks")
    def brain_give_task(body: TaskBody, user=CurrentUser):
        """Rakesh Sir gives someone a task: it is on their list at once and an email goes to them."""
        if user.get("role") != "ceo":
            raise HTTPException(403, "only Rakesh Sir gives tasks")
        pid = _file_id(body.property_id) if body.property_id else None
        try:
            out = myday.assign(user, to=body.to, title=body.title, detail=body.detail, due=body.due, pid=pid)
        except ValueError as exc:
            raise HTTPException(400, str(exc))
        swr.clear()
        return data.clean(out)

    @app.post("/brain/tasks/remind")
    def brain_remind(body: RemindBody, user=CurrentUser):
        """Rakesh Sir reminds someone of one thing on their list: an email, at most one a day per thing."""
        if user.get("role") != "ceo":
            raise HTTPException(403, "only Rakesh Sir sends reminders")
        try:
            return data.clean(myday.remind(user, to=body.to, key=body.key))
        except ValueError as exc:
            raise HTTPException(400, str(exc))

    @app.get("/brain/calls")
    def brain_calls(property_id: Optional[str] = None, user=CurrentViewer):
        """The calls that were read, newest first — for one property, or all of them (Wes's and Kelly's login: one of theirs)."""
        if is_partner(user) and not (property_id and may_see(user, property_id)):
            raise HTTPException(403, "the calls of one of your properties only")
        pid = _file_id(property_id) if property_id else None
        return data.clean({"calls": calls.list(pid)})

    @app.get("/brain/properties/{pid}/arv")
    @swr.cached("property-arv", fresh=60, keep=900)
    def brain_property_arv(pid: str, user=PropertyViewer):
        return data.clean(snapshot.arv_detail(mongo, _file_id(pid)))

    @app.get("/brain/properties/{pid}")
    @swr.cached("property", fresh=30, keep=120, per_user=False)
    def brain_property(pid: str, days: int = 7, user=PropertyViewer):
        pid = _file_id(pid)
        p = PROPERTY_INDEX.get(pid)
        base = {"property_id": pid, "name": name_of(pid), "is_general": pid == bc.GENERAL_ID,
                "address": (", ".join(x for x in (p.canonical_address, p.city, f"{p.state or ''} {p.postal or ''}".strip()) if x) if p else name_of(pid))}
        general = pid == bc.GENERAL_ID
        # Independent reads, side by side.
        g = swr.gather(
            file=lambda: store.get_file(pid),
            drafts=lambda: store.list_drafts(pid=pid),
            activity=lambda: store.recent_activity(pid, days=max(1, min(days, 90)), limit=150),
            terms=lambda: store.loan_terms.find_one({"property_id": pid}, {"_id": 0}) or {},
            site=lambda: {"in_buildertrend": False} if general else bt.view(pid),
            arv=lambda: None if general else snapshot.arv_of(mongo, pid),
            reading=lambda: None if general else _reading_head(pid),
            photos=lambda: [] if general else bt.latest_photos(pid, limit=6),
            registry=lambda: snapshot._registry(mongo),
        )
        f = g["file"]
        if not f:
            return data.clean({**base, "exists": False})
        drafts = [d for d in g["drafts"] if d.get("status") == "ready"]
        writer.refresh_soon(drafts, on_change=swr.clear)
        items = [_item_view(i, pid) for i in (f.get("open_items") or [])]
        closed = sorted([i for i in items if i.get("status") != "open"], key=lambda i: i.get("closed_at") or now(), reverse=True)[:15]
        doc = g["terms"]
        rows = [{**r, "kind": src.get("kind"), "file": src.get("file"), "as_of": src.get("as_of")} for src in doc.get("sources") or [] for r in src.get("rows") or []]
        return data.clean({
            **base, "exists": True, "headline": f.get("headline"), "status": f.get("status"), "facts": f.get("facts") or [],
            "watch": f.get("watch") or [], "open_items": [i for i in items if i.get("status") == "open"], "closed_items": closed,
            "updated_at": f.get("updated_at"), "built_at": f.get("built_at"), "last_event_at": f.get("last_event_at"),
            "activity": g["activity"], "drafts": [_draft_view(d) for d in drafts], "money": doc.get("sources") or [],
            # The four numbers and the people (read straight from the workbooks and the file,
            # no model), how far along the deal is, the ARV on file, and the contractor's
            # site diary and bills.
            "numbers": snapshot.numbers(store, pid, f, rows=rows), "people": snapshot.people(mongo, store, pid, f, rows=rows),
            "stage": snapshot.stage_view(f), "arv": g["arv"], "site": g["site"],
            # How the work is going (an AI reading of the last month of logs and photos), and the newest photos held.
            "sitework": g["reading"], "latest_photos": g["photos"],
        })

    def _warm_all() -> None:
        """At start-up: read every property page once, so the first click on any of them is answered from memory."""
        import time
        time.sleep(3)
        for p in all_file_ids():
            try:
                brain_property(pid=p, days=7, user={})
            except Exception:
                logger.exception("warming %s failed", p)
        # Today, the reply list and the menu counts, for each RKB user.
        from mangotree.api.auth import public_user
        warming["on"] = True
        try:
            for u in mongo.db["users"].find({"active": {"$ne": False}, "side": {"$ne": "contractor"}}):
                usr = public_user(u)
                for call in (lambda: brain_home(days=3, user=usr), lambda: brain_counts(user=usr), lambda: brain_drafts(status="ready", property_id=None, user=usr)):
                    try:
                        call()
                    except Exception:
                        logger.exception("warming a page for %s failed", usr.get("user_id"))
        finally:
            warming["on"] = False

    import os as _os
    import threading as _threading
    if _os.environ.get("MT_NO_WARM") != "1":
        _threading.Thread(target=_warm_all, daemon=True, name="warm-properties").start()

    @app.post("/brain/properties/{pid}/items")
    def brain_add_item(pid: str, body: ItemBody, user=CurrentUser):
        pid = _file_id(pid)
        if not store.get_file(pid):
            store.save_file(pid, {"open_items": []})
        return data.clean(store.add_item(pid, title=body.title, detail=body.detail, owner=body.owner, kind=body.kind, due=body.due, by=user["user_id"]))

    @app.patch("/brain/properties/{pid}/items/{item_id}")
    def brain_patch_item(pid: str, item_id: str, body: ItemPatch, user=CurrentUser):
        pid = _file_id(pid)
        ok = False
        # A to-do is marked done (or not needed) by the person it belongs to, not by anyone else, Rakesh Sir
        # included (admin directive 2026-11-18). What is waiting on someone outside RKB (Wes, Kelly, others) has
        # no owner who can sign in, so anyone at RKB may close it. Only Rakesh Sir, or the owner, moves a to-do
        # to another person.
        item0 = next((i for i in (store.get_file(pid) or {}).get("open_items") or [] if i.get("id") == item_id), None)
        if item0:
            from .myday import cannot_mark, cannot_move
            no = (cannot_mark(item0.get("owner"), user) if body.status in ("done", "dropped", "open") else None) or cannot_move(item0.get("owner"), body.owner, user)
            if no:
                raise HTTPException(403, no)
        if body.status in ("done", "dropped"):
            ok = store.close_item(pid, item_id, note=body.note or "", by=user["user_id"], status=body.status)
            if ok:
                f = store.get_file(pid) or {}
                item = next((i for i in f.get("open_items") or [] if i["id"] == item_id), {})
                store.add_activity(pid, at=now(), kind="todo_closed", who=user.get("name") or user["user_id"],
                                   title=f"{'Done' if body.status == 'done' else 'Dropped'}: {item.get('title')}", summary=body.note or "", relevance="minor")
        elif body.status == "open":
            ok = store.reopen_item(pid, item_id)
        fields = {k: v for k, v in body.model_dump().items() if k in ("title", "detail", "owner") and v is not None}
        if "due" in body.model_fields_set:
            fields["due"] = body.due
        if fields:
            ok = store.update_item(pid, item_id, fields) or ok
        if not ok:
            raise HTTPException(404, "item not found or nothing to change")
        return {"ok": True}

    @app.post("/brain/properties/{pid}/rebuild")
    def brain_rebuild(pid: str, user=CurrentUser):
        """Re-open the file from the records (admin). Open items and drafts are rebuilt."""
        pid = _file_id(pid)
        if user.get("role") != "ceo":
            raise HTTPException(403, "only Rakesh Sir can rebuild a file")
        job = jobs.start("brain_build", {"property_id": pid, "by": user["user_id"]}, lambda job: data.clean(updater.bootstrap(pid, emit=job.emit)))
        return {"job_id": job.job_id}

    # --------------------------------------------------------------- drafts
    @app.get("/brain/drafts")
    @swr.cached("drafts", fresh=20, keep=120)
    def brain_drafts(status: str = "ready", property_id: Optional[str] = None, user=CurrentUser):
        from .myday import holders, named_drafts
        statuses = [s for s in status.split(",") if s in ("ready", "sent", "dismissed", "superseded")] or ["ready"]
        rows = store.list_drafts(status=statuses, pid=property_id, limit=200)
        if "ready" in statuses:
            writer.refresh_soon(rows, on_change=swr.clear)
        named = named_drafts(store.list_files())
        if _own_replies_only(user):
            rows = [d for d in rows if user["user_id"] in holders(d, named)]
        views = [_draft_view(d, named) for d in rows]
        # A reply on its way out is not waiting any more (it comes back, with the reason, if Outlook refuses it).
        return data.clean([v for v in views if not (v.get("sending") and statuses == ["ready"])])

    def _own_replies_only(user: Dict[str, Any]) -> bool:
        """Manjunath Sir sees only the replies on his own list, and cannot send, hand on or put one in
        Outlook: he copies it and sends it from his own mailbox (admin, 2026-11-30)."""
        return user.get("role") == "operations"

    @app.get("/brain/drafts/{draft_id}")
    def brain_draft(draft_id: str, user=CurrentUser):
        from .myday import holders, named_drafts
        d = store.get_draft(draft_id)
        if not d:
            raise HTTPException(404, "draft not found")
        named = named_drafts(store.list_files())
        if _own_replies_only(user) and user["user_id"] not in holders(d, named):
            raise HTTPException(403, "This reply is not on your list.")
        out = _draft_view(d, named)
        if d.get("reply_to_sha"):
            art = mongo.artifacts.find_one({"sha256": d["reply_to_sha"]}, {"_id": 0, "sha256": 1, "subject": 1, "date": 1, "participants": 1,
                                                                             "body_clean": 1, "attachment_names": 1, "thread_key": 1})
            if art:
                frm = ((art.get("participants") or {}).get("from") or [""])[0]
                out["original"] = {"sha256": art["sha256"], "subject": art.get("subject"), "date": art.get("date"), "from": records.who(frm),
                                   "body": (art.get("body_clean") or "")[:20_000], "attachments": art.get("attachment_names") or [],
                                   "thread_key": art.get("thread_key")}
        return data.clean(out)

    @app.patch("/brain/drafts/{draft_id}")
    def brain_patch_draft(draft_id: str, body: DraftPatch, user=CurrentUser):
        d = store.get_draft(draft_id)
        if not d:
            raise HTTPException(404, "draft not found")
        fields: Dict[str, Any] = {}
        if body.subject is not None:
            fields["subject"] = body.subject.strip()[:300]
        if body.body is not None and body.body.strip() != (d.get("body") or "").strip():
            fields["body"] = body.body.strip()
            fields["edited"] = True
            fields["edited_by"] = user["user_id"]
        if body.to is not None:
            fields["to"] = [{"name": t.get("name") or t.get("email") or "", "email": (t.get("email") or "").strip().lower()} for t in body.to]
        if body.cc is not None:
            fields["cc"] = [{"name": t.get("name") or t.get("email") or "", "email": (t.get("email") or "").strip().lower()} for t in body.cc]
        if body.status in ("ready", "sent", "dismissed"):
            fields["status"] = body.status
            fields["status_by"] = user["user_id"]
            if body.status == "sent":
                fields["sent_at"] = now()
                fields["marked_sent_by_hand"] = True
        if not fields:
            return data.clean(_draft_view(d))
        out = store.update_draft(draft_id, fields)
        # A reply marked sent, or set aside as not needed, takes its "reply to this" to-do off the list with it.
        if body.status in ("sent", "dismissed") and d.get("status") == "ready":
            who = user.get("name") or user["user_id"]
            store.close_reply_items(d.get("reply_to_sha"), by=user["user_id"], status="done" if body.status == "sent" else "dropped",
                                    note=f"{who} marked the reply sent." if body.status == "sent" else f"{who} set the reply aside: no reply needed.")
        final = (out.get("body") or "").strip()
        if body.status == "sent" and not d.get("learned") and changed_enough(d.get("original_body") or d.get("body") or "", final):
            store.update_draft(draft_id, {"learned": True})
            lessons.learn_async(draft=d, final_text=final, source="edited")
        return data.clean(_draft_view(out))

    @app.post("/brain/drafts/{draft_id}/redo")
    def brain_redo_draft(draft_id: str, body: RedoBody, user=CurrentUser):
        d = store.get_draft(draft_id)
        if not d:
            raise HTTPException(404, "draft not found")
        if not d.get("reply_to_sha"):
            raise HTTPException(400, "this draft was written in chat; ask the chat to change it")

        def run(job):
            job.emit("status", {"text": "Rewriting the draft…"})
            instruction = body.instruction.strip()
            if d.get("body"):
                instruction = (instruction + "\n\n" if instruction else "") + "THE PREVIOUS DRAFT (rewrite it; keep what still fits):\n" + d["body"]
            out = writer.write(d["reply_to_sha"], pids=d.get("property_ids") or [], points=d.get("points") or [], sender=d.get("sender") or bc.DEFAULT_SENDER,
                               why=d.get("why") or "", urgency=d.get("urgency") or "", instruction=instruction, replaces=draft_id)
            if body.instruction.strip() and out and out.get("draft_id") and d.get("body"):
                lessons.learn_async(draft=d, final_text=out.get("body") or "", before=d["body"], source="rewrite_instruction", instruction=body.instruction.strip())
            return data.clean(_draft_view(out) if out and out.get("draft_id") else {"needed": False, "note": (out or {}).get("note")})
        return {"job_id": jobs.start("brain_draft", {"draft_id": draft_id, "by": user["user_id"]}, run).job_id}

    # ------------------------------------------------- files on a reply (2026-12-01)
    def _editable_draft(draft_id: str, user: Dict[str, Any]) -> Dict[str, Any]:
        from .myday import holders, named_drafts
        d = store.get_draft(draft_id)
        if not d:
            raise HTTPException(404, "draft not found")
        if _own_replies_only(user) and user["user_id"] not in holders(d, named_drafts(store.list_files())):
            raise HTTPException(403, "This reply is not on your list.")
        return d

    def _ready(d: Dict[str, Any]) -> None:
        if d.get("status") != "ready" or d.get("sending_at"):
            raise HTTPException(409, "This reply is no longer waiting, so its files cannot be changed.")

    def _with_files(draft_id: str, files: List[Dict[str, Any]]) -> Dict[str, Any]:
        out = store.update_draft(draft_id, {"attachments": files})
        swr.clear()
        return data.clean(_draft_view(out))

    @app.get("/brain/drafts/{draft_id}/files")
    def brain_draft_files(draft_id: str, q: str = "", user=CurrentUser):
        """Files on record for the reply's properties, newest first, to attach. A search by file name."""
        import re as _re
        d = _editable_draft(draft_id, user)
        pids = [p for p in d.get("property_ids") or [] if p and p != bc.GENERAL_ID]
        if not pids:
            return []
        query: Dict[str, Any] = {"property_ids": {"$in": pids}, "is_inline_image": {"$ne": True}, "source_type": {"$nin": list(attach.NOT_A_FILE)},
                                 "filename": {"$regex": _re.escape(q.strip()), "$options": "i"} if q.strip() else {"$exists": True, "$ne": None}}
        rows = mongo.artifacts.find(query, {"_id": 0, "sha256": 1, "filename": 1, "date": 1, "raw_size": 1, "source_type": 1}).sort("date", -1).limit(40)
        return data.clean([{"sha256": r["sha256"], "name": r.get("filename"), "date": r.get("date"), "size": r.get("raw_size"),
                            "from_email": r.get("source_type") == "attachment"} for r in rows])

    @app.post("/brain/drafts/{draft_id}/attachments")
    def brain_draft_attach(draft_id: str, body: AttachBody, user=CurrentUser):
        """Attach a file on record to the reply."""
        d = _editable_draft(draft_id, user)
        _ready(d)
        e = attach.entry(mongo, body.sha256, user["user_id"])
        if not e:
            raise HTTPException(404, "That is not a file on record.")
        return _with_files(draft_id, attach.merged(d.get("attachments") or [], [e]))

    @app.post("/brain/drafts/{draft_id}/attachments/upload")
    async def brain_draft_upload(draft_id: str, files: List[UploadFile] = File(...), user=CurrentUser):
        """Attach a file from the computer. It is kept with the reply, and filed under the property as an upload."""
        from .files import describe
        d = _editable_draft(draft_id, user)
        _ready(d)
        added, to_file = [], []
        for f in files:
            raw = await f.read()
            try:
                info = describe(raw, f.filename or "file", f.content_type or "")
            except ValueError as exc:
                raise HTTPException(413, str(exc))
            mongo.put_original(info["sha256"], raw, info["name"], {"source": "reply_attachment", "draft_id": draft_id, "by": user["user_id"]})
            added.append({"sha256": info["sha256"], "name": info["name"], "size": len(raw),
                          "content_type": info["content_type"], "by": user["user_id"]})
            to_file.append((raw, info["name"], f.content_type))
        pid = next((p for p in d.get("property_ids") or [] if p in PROPERTY_INDEX), None)
        if pid and to_file:
            def keep(job):
                from mangotree.ingest.upload import UploadIngestor
                from mangotree.pipeline.arrival import ArrivalChain
                ing, shas = UploadIngestor(mongo), []
                for raw, name, ctype in to_file:
                    try:
                        r = ing.ingest(raw, filename=name, property_id=pid, uploaded_by=user["user_id"], note="attached to a reply", content_type=ctype)
                        if r.needs_processing:
                            shas.append(r.sha256)
                    except Exception as exc:
                        logger.warning("reply attachment %s not filed: %s", name, exc)
                return data.clean(ArrivalChain(mongo).process_documents(shas, pid, emit=job.emit)) if shas else {"filed": 0}
            jobs.start("upload", {"property_id": pid, "by": user["user_id"], "files": len(to_file), "from": "reply"}, keep)
        return _with_files(draft_id, attach.merged(d.get("attachments") or [], added))

    @app.delete("/brain/drafts/{draft_id}/attachments/{sha}")
    def brain_draft_unattach(draft_id: str, sha: str, user=CurrentUser):
        d = _editable_draft(draft_id, user)
        _ready(d)
        return _with_files(draft_id, [a for a in d.get("attachments") or [] if a["sha256"] != sha])

    @app.get("/brain/drafts/{draft_id}/attachments/{sha}")
    def brain_draft_file(draft_id: str, sha: str, user=CurrentUser):
        """The exact file that goes with the reply, opened in the browser."""
        import io
        import urllib.parse
        from fastapi.responses import StreamingResponse
        d = _editable_draft(draft_id, user)
        a = next((x for x in d.get("attachments") or [] if x["sha256"] == sha), None)
        raw = mongo.get_original(sha) if a else None
        if raw is None:
            raise HTTPException(404, "file not found")
        name = a.get("name") or sha[:12]
        return StreamingResponse(io.BytesIO(raw), media_type=a.get("content_type") or "application/octet-stream",
                                 headers={"Content-Disposition": f"inline; filename*=UTF-8''{urllib.parse.quote(name)}"})

    @app.post("/brain/drafts/{draft_id}/outlook")
    def brain_draft_outlook(draft_id: str, user=CurrentUser):
        if _own_replies_only(user):
            raise HTTPException(403, "Copy the reply and send it from your own mailbox, then press I sent it.")
        if not store.get_draft(draft_id):
            raise HTTPException(404, "draft not found")
        try:
            return data.clean(writer.to_outlook(draft_id))
        except Exception as exc:
            logger.warning("outlook draft failed: %s", exc)
            raise HTTPException(502, f"Could not reach the Outlook mailbox: {str(exc)[:200]}")

    @app.post("/brain/drafts/{draft_id}/send")
    def brain_draft_send(draft_id: str, user=CurrentUser):
        """"Send": the reply goes out now, from Rakesh Sir's mailbox, to the people it is addressed to.
        The mailbox is his, so the press is his: anyone else hands the reply over with "Send to team"."""
        from .myday import weekly_sendable
        if user.get("role") != "ceo":
            # Manjunath Sir may send the weekly update's questions to Wes and Kelly himself (admin, 2026-12-01); nothing else.
            d0 = store.get_draft(draft_id)
            if not (user.get("role") == "operations" and d0 and weekly_sendable(d0)):
                raise HTTPException(403, "Only Rakesh Sir can send from his mailbox. Use Send to team, or put it in Outlook Drafts.")
        # Answered at once (2026-12-01: "it should be a second, like Gmail"): the reply is checked and marked on its way,
        # and Outlook sends it behind. The page asks again a few seconds later to say "Sent", or why it did not go.
        try:
            out = writer.send_soon(draft_id, user, on_done=swr.clear)
        except KeyError:
            raise HTTPException(404, "draft not found")
        except ValueError as exc:
            raise HTTPException(400, str(exc))
        swr.clear()
        return data.clean(_draft_view(out))

    @app.post("/brain/drafts/{draft_id}/team")
    def brain_draft_team(draft_id: str, body: TeamBody, user=CurrentUser):
        """"Send to team": the reply is handed to one or more of Manjunath Sir, JP Sir, Shivansh and Payeal Ma'am.
        It moves to their list of replies, an email with the whole reply goes to them, and it stays there until it has gone out."""
        if _own_replies_only(user):
            raise HTTPException(403, "Copy the reply and send it from your own mailbox, then press I sent it.")
        try:
            out = myday.hand_reply(user, draft_id=draft_id, to=body.to, note=body.note)
        except KeyError:
            raise HTTPException(404, "draft not found")
        except ValueError as exc:
            raise HTTPException(400, str(exc))
        swr.clear()
        return data.clean({**_draft_view(store.get_draft(draft_id) or {}), "team_email": out["email"]})

    @app.get("/brain/team-for-replies")
    def brain_team_for_replies(user=CurrentUser):
        """The people a reply can be sent to with "Send to team"."""
        from .myday import HAND_TO
        return [{"person": p, "name": t["name"]} for p, t in HAND_TO.items()]

    # -------------------------------------------------------------- lessons
    @app.get("/brain/lessons")
    def brain_lessons(user=CurrentUser):
        """What the system has learned from his corrections, with the edit each rule came from."""
        rows = lessons.list()
        pair_ids = [r["pair_ids"][-1] for r in rows if r.get("pair_ids")]
        pairs = {p["pair_id"]: p for p in lessons.pairs.find({"pair_id": {"$in": pair_ids}}, {"_id": 0})}
        for r in rows:
            p = pairs.get((r.get("pair_ids") or [None])[-1]) or {}
            r["from"] = {"subject": p.get("subject"), "what_he_changed": p.get("what_he_changed"), "at": p.get("at"),
                         "before": (p.get("before") or "")[:3000], "after": (p.get("after") or "")[:3000], "instruction": p.get("instruction")}
            r["applies_now"] = ("everyone" if r["applies_to"] == "everyone" and (r.get("times_seen") or 1) >= 2
                                else "this person, until seen again" if r["applies_to"] == "everyone" else r["applies_to"].replace("this_", "this "))
            r["properties"] = [name_of(p_) for p_ in r.get("property_ids") or []]
        return data.clean(rows)

    @app.delete("/brain/lessons/{lesson_id}")
    def brain_remove_lesson(lesson_id: str, user=CurrentUser):
        if not lessons.remove(lesson_id, user["user_id"]):
            raise HTTPException(404, "lesson not found")
        return {"ok": True}

    # ----------------------------------------------------------------- chat
    def _thread_pid(pid: Optional[str], user: Optional[Dict[str, Any]] = None) -> Optional[str]:
        if pid in (None, "", "portfolio"):
            return None
        if user is not None and is_partner(user):
            # Wes's and Kelly's login: their own properties and General & portfolio; never an underwriting file's chat.
            if pid.startswith("uw:") or not may_see(user, pid):
                raise HTTPException(404, "no such chat")
            return _file_id(pid)
        if pid.startswith("uw:"):
            # The chat of an underwriting file ("uw:<file id>"): the file must exist. These routes are RKB's own,
            # so a contractor login never reaches this chat and the internal emails it reads.
            if not mongo.db["uw_files"].find_one({"file_id": pid[3:], "deleted": {"$exists": False}}, {"_id": 1}):
                raise HTTPException(404, "no such underwriting file")
            return pid
        return _file_id(pid)

    def _thread_view(t: Dict[str, Any], *, with_messages: bool) -> Dict[str, Any]:
        out = {k: t.get(k) for k in ("thread_id", "property_id", "title", "created_at", "updated_at", "n_messages")}
        out["property"] = name_of(t["property_id"]) if t.get("property_id") else "All properties"
        if with_messages:
            msgs = store.thread_messages(t["thread_id"])
            for m in msgs:
                m.pop("model_text", None)
                m.pop("usage", None)
                for f in m.get("files") or []:
                    f.pop("text", None)
                # A draft card always shows the draft as it is now.
                for d in m.get("drafts") or []:
                    cur = store.get_draft(d["draft_id"])
                    if cur:
                        d.update({k: cur.get(k) for k in ("to", "cc", "subject", "body", "note", "status", "sender", "stale", "team", "sent_by", "sent_at", "closed_note")})
            out["messages"] = msgs
            out["active"] = [{"job_id": j.job_id, "text": (j.meta or {}).get("text")} for j in list(jobs.jobs.values())
                             if j.kind == "brain_chat" and j.status in ("queued", "running") and (j.meta or {}).get("thread_id") == t["thread_id"]]
        return out

    def _partner_by(user: Dict[str, Any]) -> Optional[str]:
        return user["user_id"] if is_partner(user) else None

    def _thread_for(user: Dict[str, Any], thread_id: str) -> Dict[str, Any]:
        """A thread this session may open. Wes's and Kelly's login: only a chat they started themselves."""
        t = store.get_thread(thread_id)
        if not t or (is_partner(user) and not (t.get("partner") and t.get("created_by") == user["user_id"])):
            raise HTTPException(404, "thread not found")
        return t

    @app.get("/brain/chat/threads")
    def brain_threads(property_id: Optional[str] = None, user=CurrentViewer):
        return data.clean([_thread_view(t, with_messages=False)
                           for t in store.list_threads(_thread_pid(property_id, user), partner_by=_partner_by(user))])

    @app.post("/brain/chat/threads")
    def brain_new_thread(body: ThreadBody, user=CurrentViewer):
        return data.clean(_thread_view(store.create_thread(pid=_thread_pid(body.property_id, user), by=user["user_id"], partner=is_partner(user)),
                                       with_messages=True))

    @app.get("/brain/chat/current")
    def brain_current_thread(property_id: Optional[str] = None, user=CurrentViewer):
        """The thread to show when a chat opens: the latest one for this scope, or a new one."""
        return data.clean(_thread_view(store.latest_thread(_thread_pid(property_id, user), user["user_id"], partner=is_partner(user)),
                                       with_messages=True))

    @app.get("/brain/chat/threads/{thread_id}")
    def brain_thread(thread_id: str, user=CurrentViewer):
        return data.clean(_thread_view(_thread_for(user, thread_id), with_messages=True))

    @app.delete("/brain/chat/threads/{thread_id}")
    def brain_archive_thread(thread_id: str, user=CurrentViewer):
        _thread_for(user, thread_id)
        store.threads.update_one({"thread_id": thread_id}, {"$set": {"archived": True, "archived_by": user["user_id"], "archived_at": now()}})
        return {"ok": True}

    @app.post("/brain/chat/threads/{thread_id}/files")
    async def brain_attach(thread_id: str, files: List[UploadFile] = File(...), user=CurrentViewer):
        from .files import describe
        from .store import _id
        t = _thread_for(user, thread_id)
        out, to_file = [], []
        for f in files:
            raw = await f.read()
            try:
                info = describe(raw, f.filename or "file", f.content_type or "")
            except ValueError as exc:
                raise HTTPException(413, str(exc))
            mongo.put_original(info["sha256"], raw, info["name"], {"source": "chat_attachment", "thread_id": thread_id, "by": user["user_id"]})
            doc = {"file_id": _id("f"), "thread_id": thread_id, "by": user["user_id"], "at": now(), **info}
            store.chat_files.insert_one(dict(doc))
            out.append({k: doc[k] for k in ("file_id", "name", "kind", "size")} | {"readable": bool(info["text"]) or info["kind"] in ("pdf", "image")})
            pid = t.get("property_id")
            # A file Wes or Kelly adds in their chat stays in that chat; it is not filed into the property's record.
            if pid and pid in PROPERTY_INDEX and not is_partner(user):
                to_file.append((raw, info["name"], f.content_type, pid))
        # Also file it under the property, so it is part of the record from now on.
        if to_file:
            def keep(job):
                from mangotree.ingest.upload import UploadIngestor
                from mangotree.pipeline.arrival import ArrivalChain
                ing, shas, pid = UploadIngestor(mongo), [], to_file[0][3]
                for raw, name, ctype, pid in to_file:
                    try:
                        r = ing.ingest(raw, filename=name, property_id=pid, uploaded_by=user["user_id"], note="added in chat", content_type=ctype)
                        if r.needs_processing:
                            shas.append(r.sha256)
                    except Exception as exc:
                        logger.warning("chat attachment %s not filed: %s", name, exc)
                return data.clean(ArrivalChain(mongo).process_documents(shas, pid, emit=job.emit)) if shas else {"filed": 0}
            jobs.start("upload", {"property_id": to_file[0][3], "by": user["user_id"], "files": len(to_file), "from": "chat"}, keep)
        return data.clean(out)

    @app.post("/brain/chat/threads/{thread_id}/ask")
    def brain_ask(thread_id: str, body: AskBody, user=CurrentViewer):
        t = _thread_for(user, thread_id)
        text = body.text.strip()
        if not text:
            raise HTTPException(400, "empty message")
        files = list(store.chat_files.find({"file_id": {"$in": body.file_ids}, "thread_id": thread_id}, {"_id": 0})) if body.file_ids else []

        def run(job):
            msg = engine.ask(thread_id, user=user, text=text, files=files, emit=job.emit, should_stop=lambda: job.cancelled)
            msg.pop("usage", None)
            msg.pop("model_text", None)
            return data.clean(msg)
        job = jobs.start("brain_chat", {"thread_id": thread_id, "text": text, "by": user["user_id"], "property_id": t.get("property_id")}, run)
        return {"job_id": job.job_id, "thread_id": thread_id}

    @app.post("/brain/chat/jobs/{job_id}/stop")
    def brain_stop(job_id: str, user=CurrentViewer):
        if is_partner(user):
            j = jobs.get(job_id)
            if not j or j.kind != "brain_chat" or (j.meta or {}).get("by") != user["user_id"]:
                raise HTTPException(404, "job not found")
        return {"stopped": jobs.cancel(job_id)}

    # ------------------------------------------------------------- upkeep
    @app.post("/brain/run")
    def brain_run(user=CurrentUser):
        """Read whatever has arrived since the last pass, now."""
        job = jobs.start("brain_run", {"by": user["user_id"]}, lambda job: data.clean(updater.run_pending(emit=job.emit)))
        return {"job_id": job.job_id}

    @app.get("/brain/settings")
    def brain_settings(user=CurrentUser):
        from mangotree.mail.outbox import Outbox
        can_draft = False
        try:
            can_draft = Outbox(mongo).can_draft()
        except Exception:
            pass
        return {"enabled": bool(store.setting(bc.SETTING_ENABLED, True)), "outlook_drafts": bool(store.setting(bc.SETTING_OUTLOOK_DRAFTS, False)),
                "read_on_open": bool(store.setting(bc.SETTING_READ_ON_OPEN, True)), "run_hours": list(bc.RUN_HOURS),
                "outlook_ready": can_draft, "model": bc.MODEL}

    @app.post("/brain/settings")
    def brain_set_settings(body: Dict[str, Any] = Body(...), user=CurrentUser):
        if user.get("role") != "ceo":
            raise HTTPException(403, "only Rakesh Sir can change these")
        if "enabled" in body:
            store.set_setting(bc.SETTING_ENABLED, bool(body["enabled"]), user["user_id"])
        if "outlook_drafts" in body:
            store.set_setting(bc.SETTING_OUTLOOK_DRAFTS, bool(body["outlook_drafts"]), user["user_id"])
        if "read_on_open" in body:
            store.set_setting(bc.SETTING_READ_ON_OPEN, bool(body["read_on_open"]), user["user_id"])
        return brain_settings(user)
