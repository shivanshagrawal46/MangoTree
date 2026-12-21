"""Weekly update: one page per construction property, read top to bottom (admin, 2026-12-01).

Every Thursday morning, for each property in the Construction list, one Opus 5.5 call reads the
week's records — the contractor's daily logs, the latest site reading of the photos, Kelly's draw
report, the bills and approved change orders, the open to-dos, the file — and writes only what matters.
(Thursday since 2026-12-10: Rakesh Sir's schedule of 7 December has Kelly send the draw sheet and next
week's projections on Wednesday, the system write the update on Thursday, and the team meet on Monday.)

* where the job stands in two sentences, the status and the finish date;
* at most three things that need attention, and who has to do what (one line each);
* the questions for Wes and for Kelly, each as an email ready to send.

What keeps it honest:

* The counts (logs and photos this week), the photos shown and the work-done figure are worked out
  in code. The model only judges, line by line of the proposal, how far the work it can see in the
  logs and photos has gone; the percentage is those lines weighted by their price. A figure
  Manjunath Sir enters for a line on the money sheet replaces the model's for that line.
* Kelly's draw report (``drawsheet.py``) is read and checked in code, cell by cell; the model only says
  whether the logs and photos show each line of it, and what it says is dropped if it names a sum or a
  date that is not in the records.
* What it writes are notes; ``polish.py`` turns them into plain, full sentences without codes, and code checks
  that every amount, date and name is the note's. A line that fails is shown as it was noted (2026-12-10).
* Bills: Manjunath Sir approves, JP Sir pays once approved. Rakesh Sir is never asked to decide
  whether a bill is paid (admin, 2026-12-01).
* Between two Thursdays a Buildertrend pull brings the page up to date for the properties with new logs or
  photos (``refresh``, 2026-12-21); next week's progress is still counted from Thursday's figures.
* An email is not a draft until someone presses "Review and send": then it is put on To reply,
  and nothing goes out until Send is pressed there.

Collection: ``weekly_updates`` (one row per property per week; ``week`` is the first day covered).
"""
from __future__ import annotations

import copy
import json
import re
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

from mangotree.core import eastern
from mangotree.core.logging import logger
from mangotree.storage.mongo import Mongo

from . import drawsheet, polish, prompts, snapshot
from .buildertrend import Buildertrend, PAID, usd
from .llm import BrainError, cost_of, structured
from .store import BrainStore, name_of, now

DAYS = 7
#: Thursday, the day after Kelly's draw sheet is due (Rakesh Sir, 2026-12-07). Monday is 0.
WRITE_DAY = 3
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
  most 3 words and a value of at most 6 words (for example "Waiting on us" / "$2,835 bill to approve", "Permit" / "Not confirmed"). Take every number from
  the records exactly. The page already shows the count of logs and photos, how much of the work is
  done, and how much Kelly's sheet has drawn: never use those as a figure, and never write a share of
  work done anywhere on the page (an older one in the records is out of date).
* attention — at most three points, most serious first, each at most 14 words: a fact with its
  date, not advice.
* who — at most five lines, the most pressing, one per thing: who must do what, at most 10 words.
  Prefer the open to-dos given (copy their id into item_id). Mark "late" when a to-do's due date
  has passed, "today" when it is due today, "can_close" when a record shows the thing asked for is
  now done — for example a to-do asking for a signed change order that Buildertrend lists as
  approved — and say what shows it in the line ("Signed CO-0004: approved by Wes 30 Nov").
  BILLS: Manjunath Sir approves the bills; JP Sir pays a bill once it is approved. Rakesh Sir
  never decides whether a bill is paid — never give Rakesh Sir a bill to approve, hold or pay.
  A bill marked "AT RKB: approved by Manjunath Sir" needs no approval: it is with JP Sir to pay. One marked "AT RKB: ... marked
  paid by JP Sir" is settled, whatever Buildertrend says: leave it out. When an
  email shows RKB has already asked Kelly or Wes about a bill, do not write "approve or query": the line is
  theirs, to answer it ("Answer Manjunath Sir's questions on the $9,491.11 bill").
  Something ROI Blocks must do on the construction is Kelly's line, not Wes's.
  Never cite a section number (§) or write "listed in": name the things themselves.
  A bill in review belongs to Manjunath Sir ("Approve or query Repair-7, $2,835").
* phase — where the job visibly stands.
* line_work — EVERY proposal line given (by key), each with how far its work has gone over the
  WHOLE job to date (not this week only), in steps of 10 (0 to 100), read from all the
  contractor's logs, the photo reading and the records. A line that shows "last week N%" STARTS
  from N: keep N unless a log, photo or record since then shows more work done (then raise it), or
  shows the work undone or wrongly credited (then lower it and say why in reason, at most 14 words).
  reason is empty when the figure is not lowered. A figure is never lowered for lack of a new photo. A log saying the work is complete ("All
  exterior and interior work completed", "change order items completed") makes the lines it
  covers 100, unless a later record shows that line unfinished — then say so in work_basis. A
  line no record speaks to (disposal, labour) follows the job: 100 when all work is logged
  complete, otherwise the share of the job that is done. Do not credit a line for being billed:
  credit only work a log, photo or record shows. work_basis: at most 20 words on what the figure
  rests on.
* asks — what RKB needs to ask this week, split by who answers:
  - Kelly (ROI Blocks): EVERY question about the construction — the site, the work, the schedule,
    scope, permits and inspections, the contractor, the daily logs and videos, draws, bills,
    change orders, the draw sheet and documents. Construction questions go to Kelly, never to Wes
    (Shivansh for Rakesh Sir, 2026-12-16).
  - Wes (ROI Blocks): only what comes before a purchase closes (contract, title, closing, insurance
    for the purchase) and after the construction is complete (certificate of completion, listing,
    the sale). In most weeks Wes has nothing to answer: leave his questions empty.
  For each: questions — at most 6, each at most 12 words (what he reads on the page); subject;
  body — the email: "Hello Kelly," (or "Hello Wes,") then one line saying it is the weekly read of the property,
  then the questions numbered, each one or two sentences with the fact and date behind it. Put
  a blank line after the greeting, after that line, and between the questions. End with the last
  question; the sign-off is added. Leave a person's questions empty when
  there is nothing to ask them. Do not ask what RKB already asked this week and is waiting on,
  unless it is overdue — then say it is a reminder. Do not ask who someone is when the record says it.
  ROI'S ANSWERS TO THE EARLIER WEEKLY QUESTIONS are read like their email: do not ask again what
  they have answered; when an answer leaves part open, or the records contradict it, ask that part
  and quote their answer with its date. A question with no answer on the page and still open is
  asked again as a reminder.
  You cannot see a log's videos. Such a log is never empty or without detail: say its videos were not
  viewed, and ask for what is missing beside them (a written list, by trade). Do not ask Wes or Kelly about RKB's own
  payments.
* draw — KELLY'S DRAW REPORT at the end of the record, when there is one. One entry for EVERY line of it
  that has a key ([s0d1], [s0p1] ...), and nothing else; an empty list when there are no keys.
  - seen: what the photos and logs show of that line's own work, taken to the "after" share.
    "shown": the site photos (or the reading of them) show it done to about that share.
    "logged": a contractor's log says it is done, and no photo shows it. His word is not a sighting.
    "partly": photos or logs show some of that line's own work, and the note names it.
    "not_shown": nothing shows it. A room or item never photographed or logged is not_shown, never partly.
    A line for materials is judged by the materials being on site or in use. For a projected line, work
    since the sheet was sent counts.
  - note: at most 14 words, the log or photo it rests on with its date ("8 Dec log and photos: oak sanded
    upstairs"), or what is missing ("No bathroom photo since 26 Nov"). Never repeat the line's amount.
  - KELLY'S PLAN ON THE SHEET BEFORE ([s0q1] ...): judge each line by what the site shows of it done to the
    "->" share, by the end of the records you have. A line NOT IN THE PLAN was drawn without being planned:
    judge it the same way.
    Being billed, drawn or projected is never evidence that the work is done.
  The sheet's figures are exact: take any sum or share from it as written, never work one out. Its shares
  are of money drawn, not of work done, so they never count for line_work.
  Use the report in the rest of the page: what Kelly plans for the coming week belongs in "where" or in
  an attention point when it matters; a line drawn to 100% that the site does not show, a check the
  system made on the sheet, or a projection that was not carried out, is a question for Kelly. When this
  week's sheet has NOT arrived, ask Kelly for it. When Kelly has sent none for this job, do not mention it.
"""

_WHO = {"type": "object", "additionalProperties": False, "required": ["person", "other_name", "what", "mark", "item_id"],
        "properties": {"person": {"type": "string", "enum": PEOPLE}, "other_name": {"type": "string"}, "what": {"type": "string"},
                       "mark": {"type": "string", "enum": ["none", "late", "today", "can_close"]}, "item_id": {"type": "string"}}}
_ASK = {"type": "object", "additionalProperties": False, "required": ["questions", "subject", "body"],
        "properties": {"questions": {"type": "array", "items": {"type": "string"}}, "subject": {"type": "string"}, "body": {"type": "string"}}}
SCHEMA = {
    "type": "object", "additionalProperties": False,
    "required": ["status", "where", "finish", "finish_note", "figures", "attention", "who", "phase", "line_work", "work_basis", "asks", "draw"],
    "properties": {
        "status": {"type": "string", "enum": STATUS_ORDER},
        "where": {"type": "string"}, "finish": {"type": "string"}, "finish_note": {"type": "string"},
        "figures": {"type": "array", "items": {"type": "object", "additionalProperties": False, "required": ["label", "value"],
                                               "properties": {"label": {"type": "string"}, "value": {"type": "string"}}}},
        "attention": {"type": "array", "items": {"type": "string"}},
        "who": {"type": "array", "items": _WHO},
        "phase": {"type": "string", "enum": PHASES},
        "line_work": {"type": "array", "items": {"type": "object", "additionalProperties": False, "required": ["key", "percent", "reason"],
                                                 "properties": {"key": {"type": "string"}, "percent": {"type": "integer"}, "reason": {"type": "string"}}}},
        "work_basis": {"type": "string"},
        "asks": {"type": "object", "additionalProperties": False, "required": ["wes", "kelly"], "properties": {"wes": _ASK, "kelly": _ASK}},
        "draw": {"type": "array", "items": {"type": "object", "additionalProperties": False, "required": ["key", "seen", "note"],
                                            "properties": {"key": {"type": "string"}, "seen": {"type": "string", "enum": drawsheet.SEEN}, "note": {"type": "string"}}}},
    },
}


def week_start(today: Optional[datetime] = None) -> datetime:
    """The first day the update covers: the seven days that end yesterday (US Eastern). Written on a
    Monday, that is Monday to Sunday of the week before. A calendar day, stored at midnight UTC."""
    d = eastern.to_et(today or now()).date() - timedelta(days=DAYS)
    return datetime(d.year, d.month, d.day, tzinfo=timezone.utc)


def _utc(v: Optional[datetime]) -> Optional[datetime]:
    return v.replace(tzinfo=timezone.utc) if v is not None and v.tzinfo is None else v


def last_day(row: Dict[str, Any]) -> datetime:
    """The last day an update covers: seven days from its first, or later once a pull has brought it up to date."""
    return _utc(row.get("through")) or _utc(row["week"]) + timedelta(days=DAYS - 1)


def _d(v: Any) -> str:
    return f"{v:%d %b}".lstrip("0") if isinstance(v, datetime) else ""


#: Construction properties the weekly update leaves out, though they stay in the Construction list
#: (admin, 2026-12-07: "remove the 904 bayshore property from weekly report" — no site work logged since
#: September 2025, so its page only ever said so). Lodestone since 2026-12-11 ("remove the lodestone from the
#: weekly update"): the contractor logged all work complete on 20 November.
LEFT_OUT = frozenset({"bayshore_904", "lodestone"})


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
        self.draws = drawsheet.DrawSheets(mongo)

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

    def _before(self, pid: str, start: datetime) -> Optional[Dict[str, Any]]:
        """The update of the week before this one, if there is one: of the earlier updates, the one nearest to seven days
        back (an extra update written between two Thursdays is not "last week"). Its figures are the ones it was first
        written with: a pull that brought it up to date does not eat into this week's progress."""
        rows = list(self.coll.find({"property_id": pid, "week": {"$lt": start}}, {"_id": 0, "week": 1, "work": 1, "base_work": 1}).sort("week", -1).limit(6))
        if not rows:
            return None
        aim = _utc(start) - timedelta(days=DAYS)
        r = min(rows, key=lambda x: abs(_utc(x["week"]) - aim))           # a tie goes to the later one
        return {"week": r["week"], "work": r.get("base_work") or r.get("work")}

    @staticmethod
    def last_week(lines: List[Dict[str, Any]], before: Optional[Dict[str, Any]]) -> Dict[str, int]:
        """Each line's work-done figure of the week before, by key; an older update kept no keys, so it is matched
        by title and price."""
        old = ((before or {}).get("work") or {}).get("by_line") or []
        by_key = {x["key"]: x["percent"] for x in old if x.get("key") and x.get("percent") is not None}
        by_name = {(x.get("title") or "", round(float(x.get("price") or 0), 2)): x["percent"] for x in old if x.get("percent") is not None}
        out = {}
        for l in lines:
            v = by_key.get(l["key"], by_name.get((l.get("title") or "", round(float(l.get("price") or 0), 2))))
            if v is not None:
                out[l["key"]] = int(v)
        return out

    def _money(self, pid: str) -> Optional[Dict[str, Any]]:
        """Paid against the proposal and the approved change orders, from the money sheet (admin, 2026-12-14: "work
        done against paid"). Held-back money and bills waiting are apart. Where the bills not tied to a proposal line
        outweigh those tied (Varnum, Decatur: most were never entered against the proposal), paid is not comparable."""
        try:
            from .moneysheet import MoneySheet
            rows = MoneySheet(self.mongo, self.store).build(pid)["rows"]
        except Exception:
            logger.exception("weekly: the money of %s could not be read", pid)
            return None
        con = [r for r in rows if r.get("kind") != "other"]
        other = [r for r in rows if r.get("kind") == "other"]
        s = lambda rs, k: round(sum(float(r.get(k) or 0) for r in rs), 2)
        budget, paid = s(con, "revised"), s(con, "paid")
        if budget <= 0:
            return None
        out = {"budget": budget, "paid": paid, "held": s(con, "held_back"), "waiting": s(con, "in_review"), "other_paid": s(other, "paid"), "other_bills": len(other)}
        out["comparable"] = out["other_paid"] <= paid
        out["percent"] = int(round(100 * paid / budget))
        return out

    def _photos(self, pid: str, logs: List[Dict[str, Any]], reading: Optional[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """The three newest photos of the days covered (admin, 2026-12-21: "why we see old photos"): the newest day
        first, and within a day the site reading's best ones, then one from each of its logs in turn, never the same picture twice. None from before the
        days covered: the page then says since when there has been no new photo."""
        ids = [p["file_id"] for l in logs for p in l.get("photos") or []]
        have = {p["file_id"]: p.get("sha256") or p["file_id"] for p in self.bt.photos.find({"file_id": {"$in": ids}}, {"file_id": 1, "sha256": 1})} if ids else {}
        best = {b["photo_id"]: b.get("caption") or "" for b in (reading or {}).get("best_photos") or [] if b.get("photo_id") in have}
        days: Dict[Any, List[List[Dict[str, Any]]]] = {}
        for l in logs:
            mine = [p["file_id"] for p in l.get("photos") or [] if p["file_id"] in have]
            if mine:
                title = " ".join((l.get("title") or "").split())
                days.setdefault(l["date"].date(), []).append([{"photo_id": f, "date": l["date"], "caption": best.get(f) or (f"From the log “{title}”" if title else "From the contractor’s log"),
                                                        "from_log": f not in best} for f in mine])
        out: List[Dict[str, Any]] = []
        shown = set()                                         # by the picture itself: the contractor posts the same one twice
        for d in sorted(days, reverse=True):
            turn = [g[k] for k in range(max(map(len, days[d]))) for g in days[d] if k < len(g)]
            for ph in sorted(turn, key=lambda x: x["from_log"]):
                if have[ph["photo_id"]] not in shown:
                    shown.add(have[ph["photo_id"]])
                    out.append(ph)
        return out[:3]

    def _papers(self, b: Dict[str, Any]) -> str:
        """What is attached to a bill, as the bill check read it, so that nobody is asked for a receipt RKB already has."""
        names = [n for n in b.get("file_names") or [] if n][:3]
        if not names or b.get("holdback"):
            return ""
        read = self.mongo.db["bill_checks"].find_one({"bill_id": b.get("bill_id")}, {"_id": 0, "reading.papers.title": 1, "reading.papers.says": 1}) or {}
        says = [str(p.get("says") or "")[:260] for p in (read.get("reading") or {}).get("papers") or [] if p.get("says")][:2]
        return f"\n  attached: {', '.join(names)}" + (f". The papers say: {' '.join(says)}" if says else "")

    @staticmethod
    def _videos(l: Dict[str, Any]) -> str:
        n = sum(1 for f in l.get("files") or [] if str(f.get("ext") or "").lower().lstrip(".") in ("mp4", "mov", "m4v", "avi"))
        return f" · {n} VIDEO{'S' if n > 1 else ''} POSTED, not viewed by you" if n else ""

    def _our_step(self, b: Dict[str, Any]) -> str:
        """What RKB itself has done with a bill: Buildertrend goes on saying "In review" after Manjunath Sir has approved it here."""
        steps = (self.mongo.db["bill_tracking"].find_one({"bill_id": b.get("bill_id")}, {"_id": 0, "steps": 1}) or {}).get("steps") or {}
        said = [f"{word} {_d(eastern.to_et(steps[k]['at']))}" for k, word in (("manju_approved", "approved by Manjunath Sir"), ("paid", "marked paid by JP Sir")) if (steps.get(k) or {}).get("at")]
        return f" · AT RKB: {', '.join(said)}" if said else ""

    def _last_emails(self, pid: str) -> List[str]:
        """Emails that came or went after the property file was last read (it is read at 6 and 11 am): what RKB asked this morning is not asked again."""
        read = {a.get("sha") for a in self.store.activity.find({"property_id": pid, "at": {"$gte": now() - timedelta(days=3)}}, {"sha": 1})}
        out = []
        for a in self.mongo.db["artifacts"].find({"source_type": "email", "property_ids": pid, "date": {"$gte": now() - timedelta(days=1)}},
                                                 {"sha256": 1, "date": 1, "subject": 1, "body_clean": 1, "author_person_id": 1}).sort("date", -1).limit(12):
            body = " ".join(str(a.get("body_clean") or "").split())
            if a.get("sha256") in read or not body:
                continue
            body = re.sub(r"\d{9,}", "[number]", body)
            out.append(f"- {eastern.to_et(a['date']):%d %b, %H:%M} ET · from {a.get('author_person_id') or 'someone else'} · “{a.get('subject') or ''}”: {body[:900]}")
        return out[:8]

    def _answers(self, pid: str, start: datetime) -> List[str]:
        """The questions of the last three updates before this one, each with what Wes or Kelly answered on the page."""
        rows = list(self.coll.find({"property_id": pid, "week": {"$lt": start}}, {"_id": 0, "week": 1, "asks": 1}).sort("week", -1).limit(3))
        if not rows:
            return []
        got: Dict[str, Dict[str, Any]] = {}
        for a in self.mongo.db["partner_answers"].find({"kind": "weekly", "property_id": pid, "week": {"$in": [r["week"] for r in rows]}}, {"_id": 0}):
            got[f"{a['week']:%Y-%m-%d}|{a['to']}|{a['index']}"] = a
        out: List[str] = []
        for r in rows:
            for to, a in (r.get("asks") or {}).items():
                for i, q in enumerate(a.get("questions") or []):
                    ans = got.get(f"{r['week']:%Y-%m-%d}|{to}|{i}")
                    said = (f"{ans.get('by_name') or ans.get('by')} answered {eastern.to_et(ans['at']):%d %b}: “{' '.join(str(ans.get('text') or '').split())[:700]}”"
                            if ans else "no answer on the page")
                    out.append(f"- week of {_d(r['week'])} · to {to.title()} · {q} → {said}")
        return out

    def _record(self, pid: str, start: datetime, logs, reading, lines, end: Optional[datetime] = None) -> str:
        f = self.store.get_file(pid) or {}
        st = f.get("stage") or {}
        today = eastern.to_et(now())
        out = [f"TODAY: {today:%A %d %b %Y}", f"PROPERTY: {name_of(pid)}",
               (f"THE WEEK: {_d(start)} to {_d(start + timedelta(days=DAYS - 1))} (the seven days to yesterday)" if not end or end <= start + timedelta(days=DAYS)
                else f"THE WEEK: {_d(start)} to {_d(end - timedelta(days=1))} (this week's update, brought up to date with the logs that came in after it was written)"), ""]
        out += ["WHERE THE DEAL STANDS (the property file)", f"Stage: {st.get('stage')}. {st.get('one_line') or ''}",
                f"On site now: {st.get('site_now') or 'nothing recorded'}",
                f"Completion date on record: {_d(st.get('construction_expected')) or 'none'}. {st.get('construction_basis') or ''}",
                f"Headline: {f.get('headline') or ''}"]
        out += [f"Contractor: {str(x.get('value') or '')[:400]}" for x in f.get("facts") or [] if x.get("key") == "Contractor"][:1]
        out += ["", (f.get("status") or "")[:5000], "", "TO WATCH:"]
        out += [f"- {w}" for w in (f.get("watch") or [])[:15]]
        out += ["", f"OPEN TO-DOS (today is {today:%Y-%m-%d}):"]
        for i in f.get("open_items") or []:
            if i.get("status") == "open":
                due = i["due"].strftime("%Y-%m-%d") if isinstance(i.get("due"), datetime) else "no date"
                out.append(f"- [{i.get('id')}] {i.get('owner')} · {i.get('kind')} · due {due} · {i.get('title')}")
        out += ["", f"THE CONTRACTOR'S DAILY LOGS THIS WEEK ({len(logs)}):"]
        for l in sorted(logs, key=lambda l: l.get("date") or now()):
            out.append(f"- {l['date']:%a %d %b} · {l.get('by') or ''} · “{l.get('title') or ''}” · {len(l.get('photos') or [])} photos{self._videos(l)}\n  {(l.get('notes') or '(no text)')[:1200]}")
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
                f" · invoice {_d(b.get('invoice_date'))}{self._our_step(b)}{self._papers(b)}" for b in bills[:25]] or ["(none)"]
        cos = self.bt.change_orders_of(pid)
        out += ["", "CHANGE ORDERS, APPROVED (only approved ones count):"]
        out += [f"- {c.get('number')} · {c.get('title')} · builder's cost {usd(c.get('builder_cost'))}, price to the owner {usd(c.get('owner_price'))} · {c.get('status_text') or ''}" for c in cos[:12]] or ["(none)"]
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
        out += ["", "ROI'S ANSWERS TO THE EARLIER WEEKLY QUESTIONS (typed by Wes or Kelly on the weekly update; their account, read like their email):"]
        out += self._answers(pid, start) or ["(no questions in the last three weekly updates)"]
        mails = self._last_emails(pid)
        if mails:
            out += ["", "EMAILS SINCE THE FILE WAS LAST READ (newest first; what they ask or settle is already asked or settled):"] + mails
        out += ["", "THE PROPOSAL LINES (key · title · price · work done last week · work done entered by Manjunath Sir, if any):"]
        def line(l: Dict[str, Any]) -> str:
            code = f" ({l['cost_code']})" if l.get("cost_code") else ""
            last = "" if l.get("last") is None else f" · last week {l['last']}%"
            entered = "" if l.get("work_done") is None else f" · ENTERED {l['work_done']}%"
            return f"- {l['key']} · {l.get('title') or ''}{code} · {usd(l['price'])}{last}{entered}"
        out += [line(l) for l in lines] or ["(no proposal on file)"]
        return "\n".join(out)

    def _draw(self, pid: str) -> Optional[Dict[str, Any]]:
        """Kelly's draw report, read and checked. None when it could not be worked out: the page then says so."""
        draws = getattr(self, "draws", None)
        if draws is None:
            return None
        try:
            return draws.report(pid, name_of(pid), bt=self.bt)
        except Exception:
            logger.exception("weekly: the draw report of %s could not be read", pid)
            return None

    def _plain(self, pid: str, doc: Dict[str, Any]) -> None:
        """The notes in plain, full sentences (``polish.py``). Whatever goes wrong, the notes themselves stay."""
        try:
            names = polish.people_of(self.mongo, pid, self.bt)
            bills = list(self.bt.bills.find({"property_id": pid}, {"_id": 0, "raw": 0, "line_items": 0}))
            out = polish.polish(copy.deepcopy(doc), names=names, legend=polish.Legend(bills, self.bt.change_orders_of(pid)), ask=structured, cost=cost_of)
            out["cost_usd"] = round(float(doc.get("cost_usd") or 0) + out["polish"]["cost_usd"], 4)
            doc.update(out)                       # all of it or none of it
        except Exception:
            logger.exception("weekly: the wording of %s could not be improved; its notes are shown", pid)

    # ------------------------------------------------------------ writing
    @staticmethod
    def carried(lines: List[Dict[str, Any]], said: Dict[str, Dict[str, Any]]) -> Tuple[Dict[str, int], Dict[str, str]]:
        """Each line's figure this week: the model's, starting from last week's. A line it did not answer keeps last
        week's; a lower figure stands only with a reason, otherwise last week's is kept (admin, 2026-12-14: the
        figure must not move with no new record, so that the week's change means something)."""
        out: Dict[str, int] = {}
        why: Dict[str, str] = {}
        for l in lines:
            k, last, w = l["key"], l.get("last"), said.get(l["key"])
            if w is None:
                if last is not None:
                    out[k] = last
                continue
            v, reason = max(0, min(100, int(w["percent"]))), str(w.get("reason") or "").strip()
            if last is not None and v < last and not reason:
                v = last
            out[k] = v
            if last is not None and v < last:
                why[k] = reason[:160]
        return out, why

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

    def write(self, pid: str, *, start: Optional[datetime] = None, end: Optional[datetime] = None) -> Optional[Dict[str, Any]]:
        """One property's page for the seven days from ``start``; ``end`` (the day after the last one covered) is later
        when a pull brings the current update up to date (``refresh``)."""
        start = start or week_start()
        full = start + timedelta(days=DAYS)
        old = self.coll.find_one({"week": start, "property_id": pid}, {"_id": 0, "week": 1, "through": 1, "asks": 1, "work": 1, "base_work": 1}) or {}
        end = max([full] + ([end] if end else []) + ([last_day(old) + timedelta(days=1)] if old else []))
        logs = list(self.bt.logs.find({"property_id": pid, "date": {"$gte": start, "$lt": end}}, {"_id": 0, "raw": 0}).sort("date", -1))
        from .sitework import SiteWork
        reading = SiteWork(self.mongo, self.store).latest(pid)
        lines = self._lines(pid)
        before = self._before(pid, start)
        last = self.last_week(lines, before)
        for l in lines:
            l["last"] = last.get(l["key"])
        draw = self._draw(pid)
        text = self._record(pid, start, logs, reading, lines, end) + "\n\n" + drawsheet.render(draw)
        try:
            r = structured(system=prompts.CORE + "\n" + BRIEF, user=text, schema=SCHEMA, effort="high", max_tokens=16_000, label=f"weekly {pid}")
        except BrainError as exc:
            logger.warning("weekly update for %s could not be written: %s", pid, exc)
            return None
        d = r["data"]
        keys = {l["key"] for l in lines}
        said = {w["key"]: w for w in d.get("line_work") or [] if w.get("key") in keys}
        judged, why = self.carried(lines, said)
        work = self.work_figure(lines, judged)
        if work:       # line by line, so the figure can be checked: a person's entry, else the model's, else none given
            work["by_line"] = [{"key": l["key"], "title": l.get("title") or "", "price": round(l["price"], 2),
                                "percent": l["work_done"] if l.get("work_done") is not None else judged.get(l["key"]), "last": l.get("last"), "reason": why.get(l["key"], ""),
                                "by": "entered" if l.get("work_done") is not None else ("model" if l["key"] in said else "last week" if l["key"] in judged else "none")} for l in lines]
            work["last_percent"] = ((before or {}).get("work") or {}).get("percent")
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
            "week": start, "through": end - timedelta(days=1), "property_id": pid, "name": name_of(pid), "at": now(), "model": self_model(), "cost_usd": cost_of(r["usage"]),
            "status": d["status"], "where": d["where"], "finish": d["finish"], "finish_note": d["finish_note"],
            "site": {"logs": len(logs), "photos": nphotos, "last_log": self.bt._day(logs[0]["date"] if logs else (self.bt.logs.find_one({"property_id": pid}, {"date": 1}, sort=[("date", -1)]) or {}).get("date")),
                     "last_photo": next((p.get("date") for p in self.bt.latest_photos(pid, limit=1)), None)},
            "figures": (d.get("figures") or [])[:2], "attention": (d.get("attention") or [])[:3], "who": who,
            "phase": d["phase"], "work": {**work, "basis": d.get("work_basis") or ""} if work else None,
            "photos": [{**p, "date": self.bt._day(p.get("date"))} for p in self._photos(pid, logs, reading)], "asks": asks,
            "draw": drawsheet.judged(draw, d.get("draw") or [], text),
            "money": self._money(pid),
        }
        doc["plan"] = drawsheet.plan_check(doc["draw"], eastern.to_et(now()).date())
        self._plain(pid, doc)
        if end > full and (old.get("base_work") or old.get("work")):      # the figures of the first writing: what next week starts from
            doc["base_work"] = old.get("base_work") or old["work"]
        # Questions already answered on the page, or already put in an email, stay word for word: an answer is kept by
        # its question's place in the list, and the page must ask what the email asked.
        answered = {x["to"] for x in self.mongo.db["partner_answers"].find({"kind": "weekly", "week": start, "property_id": pid}, {"to": 1})}
        for k, a in (old.get("asks") or {}).items():
            if a.get("draft_id") or k in answered:
                doc["asks"][k] = a
                doc["notes"] = [n for n in doc.get("notes") or [] if not str(n.get("where") or "").startswith(f"asks.{k}.")]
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

    def refresh(self, *, workers: int = 3) -> Dict[str, Any]:
        """After a Buildertrend pull (admin, 2026-12-21): the current update is brought up to date, up to today, for the
        properties that have logs or photos it has not seen. The others are left as written. Nothing is written when
        there is no current update, or on Thursday morning before the week's own run, which reads the same logs."""
        from concurrent.futures import ThreadPoolExecutor
        weeks = self.weeks()
        out: Dict[str, Any] = {"rewritten": [], "failed": [], "cost_usd": 0.0}
        today = eastern.to_et(now())
        if not weeks or now() - _utc(weeks[0]) >= timedelta(days=2 * DAYS - 1):
            return {**out, "skipped": "no current update"}
        start = _utc(weeks[0])
        if today.weekday() == WRITE_DAY and today.hour < 12 and week_start() > start:
            return {**out, "skipped": "this week's own run is due"}
        d = today.date() + timedelta(days=1)
        end = datetime(d.year, d.month, d.day, tzinfo=timezone.utc)
        current = set(construction_ids(self.store))
        todo = []
        for row in self.coll.find({"week": weeks[0]}, {"_id": 0, "property_id": 1, "site": 1}):
            pid, had = row["property_id"], row.get("site") or {}
            logs = list(self.bt.logs.find({"property_id": pid, "date": {"$gte": start, "$lt": end}}, {"photos.file_id": 1}))
            if pid in current and (len(logs) > (had.get("logs") or 0) or sum(len(l.get("photos") or []) for l in logs) > (had.get("photos") or 0)):
                todo.append(pid)

        def one(pid: str):
            try:
                return pid, self.write(pid, start=start, end=end)
            except Exception:
                logger.exception("weekly: %s could not be brought up to date", pid)
                return pid, None
        with ThreadPoolExecutor(max_workers=max(1, min(workers, 3))) as pool:
            for pid, doc in pool.map(one, todo):
                (out["rewritten"] if doc else out["failed"]).append(pid)
                out["cost_usd"] += float((doc or {}).get("cost_usd") or 0)
        out["cost_usd"] = round(out["cost_usd"], 2)
        return out

    def rewrite_for_new_sheets(self) -> Dict[str, Any]:
        """Kelly's sheet came after the update was written: that property is written again, once per file.

        Only the newest week, and only while it is the current one (until the next Thursday's run)."""
        weeks = self.weeks()
        out: Dict[str, Any] = {"rewritten": [], "failed": []}
        if not weeks or now() - weeks[0] >= timedelta(days=2 * DAYS - 1):
            return out
        current = set(construction_ids(self.store))
        for row in self.coll.find({"week": weeks[0]}, {"_id": 0, "property_id": 1, "at": 1, "draw": 1, "draw_tried": 1}):
            pid = row["property_id"]
            if pid not in current:
                continue
            a = self.mongo.db["artifacts"].find_one({"source_type": "attachment", "property_ids": pid, "filename": drawsheet.FILE, "date": {"$gte": drawsheet.SINCE}},
                                                    {"sha256": 1, "created_at": 1}, sort=[("date", -1)])
            seen = {s.get("sha256") for s in (row.get("draw") or {}).get("sheets") or []} | {((row.get("draw") or {}).get("unread") or {}).get("sha256")} | set(row.get("draw_tried") or [])
            came = (a or {}).get("created_at")
            if not a or a["sha256"] in seen or not came or came <= row["at"]:
                continue
            self.coll.update_one({"week": weeks[0], "property_id": pid}, {"$addToSet": {"draw_tried": a["sha256"]}})      # whatever happens, once per file
            try:
                doc = self.write(pid, start=weeks[0])
            except Exception:
                logger.exception("weekly: %s could not be written again for a new draw sheet", pid)
                doc = None
            (out["rewritten"] if doc else out["failed"]).append(pid)
            if doc:
                self.coll.update_one({"week": weeks[0], "property_id": pid}, {"$addToSet": {"draw_tried": a["sha256"]}})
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
        ends: Dict[datetime, datetime] = {}
        for r in self.coll.find({"week": {"$in": weeks}}, {"_id": 0, "week": 1, "through": 1}):
            ends[r["week"]] = max(last_day(r), ends.get(r["week"]) or last_day(r))
        return {"week": week, "week_end": max((last_day(r) for r in rows), default=None), "weeks": weeks, "week_ends": [ends[w] for w in weeks],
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
            "note": f"From the weekly update of the week {_d(week)} – {_d(last_day(row))}: the questions for {ASK_TO[to]['name'].split()[0]}.",
            "property_ids": [pid], "reply_to_sha": None, "sender": "rakesh", "origin": "weekly", "created_by": user.get("user_id"),
            "why": "weekly update"})
        self.coll.update_one({"week": week, "property_id": pid}, {"$set": {f"asks.{to}.draft_id": d["draft_id"]}})
        return d["draft_id"]


def self_model() -> str:
    from . import config as bc
    return bc.MODEL
