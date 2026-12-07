"""Weekly update: one page per construction property, read top to bottom (admin, 2026-12-01).

Every Monday morning, for each property in the Construction list, one Opus 5.5 call reads the
week's records — the contractor's daily logs, the latest site reading of the photos, the bills
and approved change orders, the open to-dos, the file — and writes only what matters:

* where the job stands in two sentences, the status and the finish date;
* at most three things that need attention, and who has to do what (one line each);
* the questions for Wes and for Kelly, each as an email ready to send.

What keeps it honest:

* The counts (logs and photos this week), the photos shown and the work-done figure are worked out
  in code. The model only judges, line by line of the proposal, how far the work it can see in the
  logs and photos has gone; the percentage is those lines weighted by their price. A figure
  Manjunath Sir enters for a line on the money sheet replaces the model's for that line.
* Bills: Manjunath Sir approves, JP Sir pays once approved. Rakesh Sir is never asked to decide
  whether a bill is paid (admin, 2026-12-01).
* An email is not a draft until someone presses "Review and send": then it is put on To reply,
  and nothing goes out until Send is pressed there.

Collection: ``weekly_updates`` (one row per property per week; ``week`` is the first day covered).
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from mangotree.core import eastern
from mangotree.core.logging import logger
from mangotree.storage.mongo import Mongo

from . import prompts, snapshot
from .buildertrend import Buildertrend, PAID, usd
from .llm import BrainError, cost_of, structured
from .store import BrainStore, name_of, now

DAYS = 7
#: Who the questions go to, and who is copied. JP Sir goes in Bcc by the rule in drafts.py.
ASK_TO = {"wes": {"name": "Wes Stone", "email": "wes@roiblocks.com"}, "kelly": {"name": "Kelly Stone", "email": "kelly@roiblocks.com"}}
ASK_CC = [{"name": "Manjunath", "email": "manjunath@mtreh.com"}]
SIGNATURE = "Thank you,\n\nRakesh Bhargava\nPresident, RKB Consulting Group, Inc.\nRakesh@mtreh.com | 516-603-9776"
PHASES = ["not_started", "demolition", "framing", "rough_in", "drywall", "finishes", "punch_list", "complete"]
STATUS_ORDER = ["behind", "concerns", "at_risk", "steady", "on_track", "not_started", "no_site_work"]
PEOPLE = ["rakesh", "jp", "manjunath", "wes", "kelly", "other"]

BRIEF = """YOUR JOB NOW: THE WEEKLY UPDATE ON ONE CONSTRUCTION PROPERTY.
Rakesh Sir reads one page per property, once a week. He asked for only what is important: no
detail he does not need. Everything you write must rest on the records below; dates as "28 Nov".

WRITE
* status — behind (the work is visibly behind the finish date) / concerns (something wrong that
  needs action: workmanship, safety, a missing permit, money ahead of the work) / at_risk (the
  finish date is in doubt) / steady (work moving, nothing serious) / on_track / not_started (work
  has not begun) / no_site_work (a job with no site activity for weeks).
* where — at most two short sentences, at most 40 words: where the job stands and what happened
  this week.
* finish — the completion date on record ("31 Dec") or "No date"; finish_note at most 6 words
  (whose date it is, or why it is in doubt). When the contractor has logged the work complete,
  finish is "Done 20 Nov" (the day of that log) and finish_note what is left ("walkthrough 2 Dec").
* figures — exactly two figures that matter most for THIS property this week, each a label of at
  most 3 words and a value of at most 6 words (for example "Drawn vs done" / "43% vs 30–35%",
  "Waiting on us" / "$2,835 bill to approve", "Permit" / "Not confirmed"). Take every number from
  the records exactly. The count of logs and photos is shown already; do not repeat it.
* attention — at most three points, most serious first, each at most 14 words: a fact with its
  date, not advice.
* who — at most five lines, the most pressing, one per thing: who must do what, at most 10 words.
  Prefer the open to-dos given (copy their id into item_id). Mark "late" when a to-do's due date
  has passed, "today" when it is due today, "can_close" when a record shows the thing asked for is
  now done — for example a to-do asking for a signed change order that Buildertrend lists as
  approved — and say what shows it in the line ("Signed CO-0004: approved by Wes 30 Nov").
  BILLS: Manjunath Sir approves the bills; JP Sir pays a bill once it is approved. Rakesh Sir
  never decides whether a bill is paid — never give Rakesh Sir a bill to approve, hold or pay.
  A bill in review belongs to Manjunath Sir ("Approve or query Repair-7, $2,835").
* phase — where the job visibly stands.
* line_work — EVERY proposal line given (by key), each with how far its work has gone over the
  WHOLE job to date (not this week only), in steps of 10 (0 to 100), read from all the
  contractor's logs, the photo reading and the records. A log saying the work is complete ("All
  exterior and interior work completed", "change order items completed") makes the lines it
  covers 100, unless a later record shows that line unfinished — then say so in work_basis. A
  line no record speaks to (disposal, labour) follows the job: 100 when all work is logged
  complete, otherwise the share of the job that is done. Do not credit a line for being billed:
  credit only work a log, photo or record shows. work_basis: at most 20 words on what the figure
  rests on.
* asks — what RKB needs to ask this week, split by who answers:
  - Wes (ROI Blocks, runs the job): the site, the schedule, scope, permits and inspections, the
    contractor, insurance.
  - Kelly (ROI Blocks, the books): draws, bills, change-order papers, sheets and documents.
  For each: questions — at most 6, each at most 12 words (what he reads on the page); subject;
  body — the email: "Hello Wes," then one line saying it is the weekly read of the property,
  then the questions numbered, each one or two sentences with the fact and date behind it. Put
  a blank line after the greeting, after that line, and between the questions. End with the last
  question; the sign-off is added. Leave a person's questions empty when
  there is nothing to ask them. Do not ask what RKB already asked this week and is waiting on,
  unless it is overdue — then say it is a reminder. Do not ask Wes or Kelly about RKB's own
  payments.
"""

_WHO = {"type": "object", "additionalProperties": False, "required": ["person", "other_name", "what", "mark", "item_id"],
        "properties": {"person": {"type": "string", "enum": PEOPLE}, "other_name": {"type": "string"}, "what": {"type": "string"},
                       "mark": {"type": "string", "enum": ["none", "late", "today", "can_close"]}, "item_id": {"type": "string"}}}
_ASK = {"type": "object", "additionalProperties": False, "required": ["questions", "subject", "body"],
        "properties": {"questions": {"type": "array", "items": {"type": "string"}}, "subject": {"type": "string"}, "body": {"type": "string"}}}
SCHEMA = {
    "type": "object", "additionalProperties": False,
    "required": ["status", "where", "finish", "finish_note", "figures", "attention", "who", "phase", "line_work", "work_basis", "asks"],
    "properties": {
        "status": {"type": "string", "enum": STATUS_ORDER},
        "where": {"type": "string"}, "finish": {"type": "string"}, "finish_note": {"type": "string"},
        "figures": {"type": "array", "items": {"type": "object", "additionalProperties": False, "required": ["label", "value"],
                                               "properties": {"label": {"type": "string"}, "value": {"type": "string"}}}},
        "attention": {"type": "array", "items": {"type": "string"}},
        "who": {"type": "array", "items": _WHO},
        "phase": {"type": "string", "enum": PHASES},
        "line_work": {"type": "array", "items": {"type": "object", "additionalProperties": False, "required": ["key", "percent"],
                                                 "properties": {"key": {"type": "string"}, "percent": {"type": "integer"}}}},
        "work_basis": {"type": "string"},
        "asks": {"type": "object", "additionalProperties": False, "required": ["wes", "kelly"], "properties": {"wes": _ASK, "kelly": _ASK}},
    },
}


def week_start(today: Optional[datetime] = None) -> datetime:
    """The first day the update covers: the seven days that end yesterday (US Eastern). Written on a
    Monday, that is Monday to Sunday of the week before. A calendar day, stored at midnight UTC."""
    d = eastern.to_et(today or now()).date() - timedelta(days=DAYS)
    return datetime(d.year, d.month, d.day, tzinfo=timezone.utc)


def _d(v: Any) -> str:
    return f"{v:%d %b}".lstrip("0") if isinstance(v, datetime) else ""


#: Construction properties the weekly update leaves out, though they stay in the Construction list
#: (admin, 2026-12-07: "remove the 904 bayshore property from weekly report" — no site work logged since
#: September 2025, so its page only ever said so).
LEFT_OUT = frozenset({"bayshore_904"})


def construction_ids(store: BrainStore) -> List[str]:
    """The properties the weekly update covers: the Construction list, as the side panel shows it,
    less ``LEFT_OUT``."""
    return [f["property_id"] for f in store.files.find({"stage": {"$exists": True}}, {"property_id": 1, "stage": 1})
            if f.get("stage") and snapshot.group_of(f["stage"]) == "construction" and f["property_id"] not in LEFT_OUT]


class Weekly:
    def __init__(self, mongo: Mongo, store: Optional[BrainStore] = None):
        self.mongo = mongo
        self.store = store or BrainStore(mongo)
        self.bt = Buildertrend(mongo)
        self.coll = mongo.db["weekly_updates"]

    def ensure_indexes(self) -> None:
        self.coll.create_index([("week", -1), ("property_id", 1)], unique=True)

    # ------------------------------------------------------------ what is read
    def _lines(self, pid: str) -> List[Dict[str, Any]]:
        """The proposal lines and approved change orders, with their price and any work-done figure a person entered."""
        try:
            from .moneysheet import MoneySheet
            rows = MoneySheet(self.mongo, self.store).build(pid)["rows"]
        except Exception:
            logger.exception("weekly: the money sheet of %s could not be read", pid)
            return []
        return [{"key": r["key"], "title": r.get("title") or "", "cost_code": r.get("cost_code") or "", "price": r.get("revised") or 0.0,
                 "work_done": r.get("work_done"), "by": r.get("input_by")} for r in rows if r.get("kind") != "other" and (r.get("revised") or 0) > 0]

    def _photos(self, pid: str, logs: List[Dict[str, Any]], reading: Optional[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """Three photos: the site reading's best ones from this week first, newest first; then this week's newest."""
        when: Dict[int, datetime] = {}
        title: Dict[int, str] = {}
        for l in logs:
            for p in l.get("photos") or []:
                when[p["file_id"]], title[p["file_id"]] = l.get("date"), l.get("title") or ""
        have = {p["file_id"] for p in self.bt.photos.find({"file_id": {"$in": list(when)}}, {"file_id": 1})} if when else set()
        out: List[Dict[str, Any]] = []
        best = [b for b in (reading or {}).get("best_photos") or [] if b.get("photo_id") in have]
        for b in sorted(best, key=lambda b: when[b["photo_id"]], reverse=True):
            out.append({"photo_id": b["photo_id"], "caption": b.get("caption") or "", "date": when[b["photo_id"]]})
        for fid in sorted(have, key=lambda f: when[f], reverse=True):
            if len(out) >= 3:
                break
            if fid not in {o["photo_id"] for o in out} and not any(when[o["photo_id"]] == when[fid] for o in out):
                out.append({"photo_id": fid, "caption": title[fid], "date": when[fid]})
        if not out:      # no photo this week: the newest we hold, so the page still shows the site
            out = [{"photo_id": p["photo_id"], "caption": p.get("title") or "", "date": p.get("date")} for p in self.bt.latest_photos(pid, limit=3)]
        return out[:3]

    def _record(self, pid: str, start: datetime, logs, reading, lines) -> str:
        f = self.store.get_file(pid) or {}
        st = f.get("stage") or {}
        today = eastern.to_et(now())
        out = [f"TODAY: {today:%A %d %b %Y}", f"PROPERTY: {name_of(pid)}",
               f"THE WEEK: {_d(start)} to {_d(start + timedelta(days=DAYS - 1))} (the seven days to yesterday)", ""]
        out += ["WHERE THE DEAL STANDS (the property file)", f"Stage: {st.get('stage')}. {st.get('one_line') or ''}",
                f"On site now: {st.get('site_now') or 'nothing recorded'}",
                f"Completion date on record: {_d(st.get('construction_expected')) or 'none'}. {st.get('construction_basis') or ''}",
                f"Headline: {f.get('headline') or ''}", "", (f.get("status") or "")[:5000], "", "TO WATCH:"]
        out += [f"- {w}" for w in (f.get("watch") or [])[:15]]
        out += ["", f"OPEN TO-DOS (today is {today:%Y-%m-%d}):"]
        for i in f.get("open_items") or []:
            if i.get("status") == "open":
                due = i["due"].strftime("%Y-%m-%d") if isinstance(i.get("due"), datetime) else "no date"
                out.append(f"- [{i.get('id')}] {i.get('owner')} · {i.get('kind')} · due {due} · {i.get('title')}")
        out += ["", f"THE CONTRACTOR'S DAILY LOGS THIS WEEK ({len(logs)}):"]
        for l in sorted(logs, key=lambda l: l.get("date") or now()):
            out.append(f"- {l['date']:%a %d %b} · {l.get('by') or ''} · “{l.get('title') or ''}” · {len(l.get('photos') or [])} photos\n  {(l.get('notes') or '(photos only)')[:1200]}")
        if not logs:
            last = self.bt.logs.find_one({"property_id": pid}, {"date": 1, "title": 1}, sort=[("date", -1)])
            out.append(f"(none; the last log was {_d(last.get('date')) if last else 'never'})")
        # Work done is the whole job to date, so the earlier logs are given too (a job's logs are short).
        earlier = list(self.bt.logs.find({"property_id": pid, "date": {"$lt": start}}, {"date": 1, "title": 1, "notes": 1, "by": 1})
                       .sort("date", -1).limit(60))
        out += ["", f"THE CONTRACTOR'S EARLIER LOGS, THE WHOLE JOB BEFORE THIS WEEK ({len(earlier)}, newest first):"]
        out += [f"- {l['date']:%d %b %Y} · “{l.get('title') or ''}” · {(l.get('notes') or '(photos only)')[:400]}" for l in earlier] or ["(none)"]
        if reading:
            out += ["", f"THE LATEST READING OF THE SITE PHOTOS ({_d(reading.get('at'))}; a reading of the contractor's photos, not an inspection):",
                    f"Phase: {reading.get('phase')}", f"Overall: {reading.get('overall')}; pace: {reading.get('pace')} ({reading.get('pace_reason') or ''}); "
                    f"workmanship: {reading.get('workmanship')}", f"Summary: {reading.get('summary') or reading.get('one_line') or ''}"]
            out += [f"- {o.get('kind')} ({o.get('log_date')}, {o.get('where')}): {o.get('what')}" for o in reading.get("observations") or []]
            out += ["Work it lists:"] + [f"- {w.get('work')} · {w.get('area')} · {w.get('status')} · {w.get('dates')}" for w in reading.get("work") or []]
            out += ["Not shown:"] + [f"- {n}" for n in reading.get("not_shown") or []]
            out += ["Its questions:"] + [f"- {q}" for q in reading.get("questions") or []]
        bills = list(self.bt.bills.find({"property_id": pid, "status": {"$ne": PAID}}, {"_id": 0, "raw": 0, "line_items": 0}).sort("invoice_date", -1))
        out += ["", "BILLS NOT PAID (Buildertrend):"]
        out += [f"- {b.get('number')} · {b.get('title')} · {usd(b.get('amount'))} · {b.get('status')}{' · hold-back, payable at completion' if b.get('holdback') else ''}"
                f" · invoice {_d(b.get('invoice_date'))}" for b in bills[:25]] or ["(none)"]
        cos = self.bt.change_orders_of(pid)
        out += ["", "CHANGE ORDERS, APPROVED (only approved ones count):"]
        out += [f"- {c.get('number')} · {c.get('title')} · {usd(c.get('owner_price'))} · {c.get('status_text') or ''}" for c in cos[:12]] or ["(none)"]
        try:
            from mangotree.permits.register import PermitRegister
            permits = PermitRegister(self.mongo).for_property(pid)
        except Exception:
            permits = []
        out += ["", "PERMITS ON THE CITY'S RECORD:"]
        out += [f"- {p.get('permit_no')} · {p.get('kind')} · {(p.get('official') or {}).get('status')} · {(p.get('official') or {}).get('description') or ''}"
                f" · inspections: {', '.join(str(i.get('result') or i.get('status') or '') + ' ' + str(i.get('type') or '') for i in (p.get('inspections') or [])[-3:]) or 'none'}"
                for p in permits[:8]] or ["(none on record)"]
        acts = self.store.recent_activity(pid, days=DAYS + 1, limit=40)
        out += ["", "WHAT HAPPENED IN EMAIL, CALLS AND CHAT THIS WEEK (newest first):"]
        out += [f"- {_d(a.get('at'))} · {a.get('kind')} · {a.get('who') or ''} · {a.get('title')}: {(a.get('summary') or '')[:300]}" for a in acts] or ["(nothing)"]
        out += ["", "THE PROPOSAL LINES (key · title · price · work done entered by Manjunath Sir, if any):"]
        def line(l: Dict[str, Any]) -> str:
            code = f" ({l['cost_code']})" if l["cost_code"] else ""
            entered = "" if l.get("work_done") is None else f" · ENTERED {l['work_done']}%"
            return f"- {l['key']} · {l['title']}{code} · {usd(l['price'])}{entered}"
        out += [line(l) for l in lines] or ["(no proposal on file)"]
        return "\n".join(out)

    # ------------------------------------------------------------ writing
    @staticmethod
    def work_figure(lines: List[Dict[str, Any]], model: Dict[str, int]) -> Optional[Dict[str, Any]]:
        """Work done, as the proposal lines weighted by their price. A person's figure wins over the model's."""
        total = sum(l["price"] for l in lines)
        if not total:
            return None
        done, entered = 0.0, 0
        for l in lines:
            if l.get("work_done") is not None:
                pct, entered = float(l["work_done"]), entered + 1
            else:
                pct = float(max(0, min(100, model.get(l["key"], 0))))
            done += l["price"] * pct / 100
        return {"percent": int(round(100 * done / total)), "lines": len(lines), "entered": entered, "budget": round(total, 2)}

    def write(self, pid: str, *, start: Optional[datetime] = None) -> Optional[Dict[str, Any]]:
        start = start or week_start()
        end = start + timedelta(days=DAYS)
        logs = list(self.bt.logs.find({"property_id": pid, "date": {"$gte": start, "$lt": end}}, {"_id": 0, "raw": 0}).sort("date", -1))
        from .sitework import SiteWork
        reading = SiteWork(self.mongo, self.store).latest(pid)
        lines = self._lines(pid)
        text = self._record(pid, start, logs, reading, lines)
        try:
            r = structured(system=prompts.CORE + "\n" + BRIEF, user=text, schema=SCHEMA, effort="high", max_tokens=16_000, label=f"weekly {pid}")
        except BrainError as exc:
            logger.warning("weekly update for %s could not be written: %s", pid, exc)
            return None
        d = r["data"]
        keys = {l["key"] for l in lines}
        judged = {w["key"]: int(w["percent"]) for w in d.get("line_work") or [] if w.get("key") in keys}
        work = self.work_figure(lines, judged)
        if work:       # line by line, so the figure can be checked: a person's entry, else the model's, else none given
            work["by_line"] = [{"title": l.get("title") or "","price": round(l["price"], 2),
                                "percent": l["work_done"] if l.get("work_done") is not None else judged.get(l["key"]),
                                "by": "entered" if l.get("work_done") is not None else ("model" if l["key"] in judged else "none")} for l in lines]
        items = {i.get("id"): i for i in (self.store.get_file(pid) or {}).get("open_items") or []}
        who = []
        for w in (d.get("who") or [])[:5]:
            # Bills are Manjunath Sir's to approve: a line that puts a bill on Rakesh Sir is moved to him.
            if w["person"] == "rakesh" and any(k in w["what"].lower() for k in ("bill", "pay ", "payment", "approve")):
                w = {**w, "person": "manjunath"}
            w["item_id"] = w["item_id"] if w.get("item_id") in items else ""
            who.append(w)
        asks = {}
        for k, a in (d.get("asks") or {}).items():
            qs = [q for q in a.get("questions") or [] if q.strip()][:6]
            if qs and (a.get("body") or "").strip():
                asks[k] = {"questions": qs, "subject": a.get("subject") or f"{name_of(pid)}: weekly questions",
                           "body": a["body"].rstrip() + "\n\n" + SIGNATURE, "draft_id": None}
        nphotos = sum(len(l.get("photos") or []) for l in logs)
        doc = {
            "week": start, "property_id": pid, "name": name_of(pid), "at": now(), "model": self_model(), "cost_usd": cost_of(r["usage"]),
            "status": d["status"], "where": d["where"], "finish": d["finish"], "finish_note": d["finish_note"],
            "site": {"logs": len(logs), "photos": nphotos, "last_log": self.bt._day(logs[0]["date"] if logs else (self.bt.logs.find_one({"property_id": pid}, {"date": 1}, sort=[("date", -1)]) or {}).get("date"))},
            "figures": (d.get("figures") or [])[:2], "attention": (d.get("attention") or [])[:3], "who": who,
            "phase": d["phase"], "work": {**work, "basis": d.get("work_basis") or ""} if work else None,
            "photos": [{**p, "date": self.bt._day(p.get("date"))} for p in self._photos(pid, logs, reading)], "asks": asks,
        }
        old = self.coll.find_one({"week": start, "property_id": pid}, {"asks": 1}) or {}
        for k, a in (old.get("asks") or {}).items():          # a draft already made from last writing is kept
            if a.get("draft_id") and k in doc["asks"]:
                doc["asks"][k]["draft_id"] = a["draft_id"]
        self.coll.replace_one({"week": start, "property_id": pid}, doc, upsert=True)
        return doc

    def write_all(self, *, start: Optional[datetime] = None, workers: int = 3, emit=None) -> Dict[str, Any]:
        from concurrent.futures import ThreadPoolExecutor
        start = start or week_start()
        pids = construction_ids(self.store)
        out: Dict[str, Any] = {"week": start, "written": [], "failed": [], "cost_usd": 0.0}

        def one(pid: str):
            try:
                return pid, self.write(pid, start=start)
            except Exception:
                logger.exception("weekly update for %s failed", pid)
                return pid, None
        with ThreadPoolExecutor(max_workers=max(1, min(workers, 3))) as pool:
            for pid, doc in pool.map(one, pids):
                (out["written"] if doc else out["failed"]).append(pid)
                out["cost_usd"] += float((doc or {}).get("cost_usd") or 0)
                if emit:
                    emit("status", {"text": f"{len(out['written']) + len(out['failed'])} of {len(pids)} written"})
        out["cost_usd"] = round(out["cost_usd"], 2)
        return out

    # ------------------------------------------------------------ reading back
    def weeks(self) -> List[datetime]:
        return sorted(self.coll.distinct("week"), reverse=True)[:12]

    def page(self, week: Optional[datetime] = None) -> Dict[str, Any]:
        weeks = self.weeks()
        week = week or (weeks[0] if weeks else None)
        rows = list(self.coll.find({"week": week}, {"_id": 0})) if week else []
        current = set(construction_ids(self.store))
        rows = [r for r in rows if r["property_id"] in current] or rows
        rows.sort(key=lambda r: (STATUS_ORDER.index(r["status"]) if r.get("status") in STATUS_ORDER else 99, r.get("name") or ""))
        return {"week": week, "week_end": week + timedelta(days=DAYS - 1) if week else None, "weeks": weeks,
                "written_at": max((r["at"] for r in rows), default=None), "properties": rows}

    def ask_draft(self, week: datetime, pid: str, to: str, user: Dict[str, Any]) -> str:
        """The email to Wes or Kelly as a reply ready on To reply (made once; pressed again, the same one)."""
        row = self.coll.find_one({"week": week, "property_id": pid})
        a = ((row or {}).get("asks") or {}).get(to)
        if not a or to not in ASK_TO:
            raise KeyError("no such email")
        if a.get("draft_id") and self.store.get_draft(a["draft_id"]):
            return a["draft_id"]
        d = self.store.create_draft({
            "to": [ASK_TO[to]], "cc": list(ASK_CC), "subject": a["subject"], "body": a["body"],
            "note": f"From the weekly update of the week {_d(week)} – {_d(week + timedelta(days=DAYS - 1))}: the questions for {ASK_TO[to]['name'].split()[0]}.",
            "property_ids": [pid], "reply_to_sha": None, "sender": "rakesh", "origin": "weekly", "created_by": user.get("user_id"),
            "why": "weekly update"})
        self.coll.update_one({"week": week, "property_id": pid}, {"$set": {f"asks.{to}.draft_id": d["draft_id"]}})
        return d["draft_id"]


def self_model() -> str:
    from . import config as bc
    return bc.MODEL
