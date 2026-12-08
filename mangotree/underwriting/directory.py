"""The people RKB works with again and again: contractors, title companies, insurance agents.

Asked for on the underwriting call of 8 Dec 2026 (Rakesh Sir, Wes, Shivansh):

* Wes: "where it says contractor, maybe if we have a dropdown box that says Duwayne's doing it, David's doing
  it, Andy's doing it, and then all that data gets populated based on who we select." Rakesh Sir: "Exactly,
  including his insurance information, including a license."
* Wes on the licence lines: "this should be something hidden from us because that's something you guys do on
  the back end ... unless we're working with a new contractor, you guys should have all this stuff already."
* Rakesh Sir: "we also have to give them a reminder for license 2 months before and 1 month before ... 1 month
  mark would say that if you don't get them updated, we will have to stop payment."
* Wes on title companies: "We have a list of title companies we work with. We drop it down ... we're defaulting
  to Rikki at KVS as our preferred."

So one record per contractor / title company / insurance agent, kept by RKB. A file picks one from a list, and
the contractor's licence, insurance and W-9 lines are filled from the record instead of being asked of Wes on
every deal. The reminders are to-dos for RKB's own team; nothing is emailed to the contractor by itself.

Not built (Rakesh Sir's larger idea on the same call): a link a contractor, vendor, insurance broker or real
estate broker opens to register and upload their own papers (W-9, licence, insurance) once.
"""
from __future__ import annotations

import re
import uuid
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

CONTRACTOR, TITLE, INSURANCE = "contractor", "title", "insurance"
KINDS = {CONTRACTOR: "Contractor", TITLE: "Title company", INSURANCE: "Insurance agent"}

#: What a record holds. Dates are calendar days, YYYY-MM-DD.
FIELDS = ("kind", "company", "person", "trade_name", "email", "phone", "address", "notes", "preferred",
          # what the team calls them ("LP", "David", "Duwayne", "Endy"): the name the choice shows first
          "short",
          # a contractor
          "licence_state", "licence_number", "licence_expires", "licence_checked_on", "licence_checked_by",
          "liability_insurer", "liability_policy", "liability_expires", "workers_comp", "workers_comp_expires", "w9_on_file",
          # Wes's own contracting company (LP): its licence is "ROI Blocks' own" on a file; anyone else's is a subcontractor's
          "own_company")

#: The two reminders before a licence or an insurance runs out.
REMIND_DAYS = (60, 30)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _day(v: Any) -> Optional[date]:
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    try:
        return date.fromisoformat(str(v or "")[:10])
    except ValueError:
        return None


def clean(raw: Dict[str, Any]) -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    for k in FIELDS:
        if k not in (raw or {}):
            continue
        v = raw[k]
        if k in ("preferred", "w9_on_file", "own_company"):
            out[k] = bool(v)
        elif k == "kind":
            out[k] = v if v in KINDS else CONTRACTOR
        elif k.endswith(("_expires", "_checked_on")):
            d = _day(v)
            out[k] = d.isoformat() if d else ""
        else:
            out[k] = str(v or "").strip()[:500]
    return out


def label(rec: Dict[str, Any]) -> str:
    """How a record reads in a list: what the team calls them first ("LP"), then the company and the person."""
    company, person, short = (rec.get("company") or "").strip(), (rec.get("person") or "").strip(), (rec.get("short") or "").strip()
    full = "%s (%s)" % (company, person) if company and person else (company or person or "Unnamed")
    return "%s · %s" % (short, full) if short else full


#: The people on RKB's own records on 8 Dec 2026: who they are and what RKB's own papers say about their licence and insurance
#: (the licence cards and certificates in the property folders). Contact details (emails, phones, addresses) are kept in the
#: database only, entered on the list page, never in the code. A blank is a blank: RKB has no paper for it yet.
SEED: List[Dict[str, Any]] = [
    # MHIC licence card of 8 Sep 2025, on the Marmon file since 28 Oct 2026; certificate of 3 Nov 2026 (Marmon).
    {"key": "listing_prophet", "kind": CONTRACTOR, "short": "LP", "own_company": True, "company": "Listing Prophet, LLC", "trade_name": "Listing Profit LLC", "person": "Martin W. (Wes) Stone",
     "licence_state": "MD", "licence_number": "118361", "licence_expires": "2027-08-27",
     "liability_insurer": "Acuity, a Mutual Insurance Company", "liability_policy": "FG3700", "liability_expires": "2027-09-10",
     "notes": "Wes's own contracting company. Maryland Home Improvement Commission licence 118361, in Martin W Stone's name trading as Listing Prophet LLC / Listing Profit LLC, "
              "expires 27 Aug 2027 (card of 8 Sep 2025 on the Marmon file). Not yet looked up on the state register (it needs a CAPTCHA). No workers' compensation shown on its certificate."},
    # Certificate of 10 Sep 2026 (holder RKB).
    {"key": "kvc", "kind": CONTRACTOR, "short": "David", "company": "KVC Home Solutions LLC", "trade_name": "KVC", "person": "David Gonzalez",
     "liability_policy": "CP00208220", "liability_expires": "2027-09-10",
     "notes": "Does the work on Lane Pl, Tahona, Ridge Road and Michele Dr under LP's licence. No Maryland MHIC licence number on RKB's records: ask Wes whether KVC holds one."},
    {"key": "g_and_n", "kind": CONTRACTOR, "short": "Nestor", "company": "G & N Remodeling LLC", "person": "Nestor Danilo Barrios Gomez", "w9_on_file": True,
     "notes": "Marmon. Form W-9 received 11 Nov 2026. No Maryland MHIC licence number on RKB's records."},
    {"key": "cornerstone", "kind": CONTRACTOR, "short": "Endy", "company": "Cornerstone Remodeling", "person": "Andy (Endy) Diaz",
     "notes": "Lodestone (under LP's licence), Tower Road. No licence or insurance paper on RKB's records."},
    # Certificate of 12 Nov 2026 (Third Coast), on the 21st St and Durham files.
    {"key": "tutt", "kind": CONTRACTOR, "short": "Duwayne", "company": "Tutt Painting and Remodeling", "person": "Duwayne Peirce Tutt", "licence_state": "MD", "licence_number": "111574",
     "licence_expires": "2027-06-04", "liability_insurer": "Third Coast Insurance Company", "liability_policy": "GLSISTC013613226", "liability_expires": "2027-11-12",
     "notes": "Durham St, 308 E 21st St (the work is done under his own MHIC licence). The licence is in his own name, trading as Tutt Painting and Remodeling."},
    {"key": "kvs", "kind": TITLE, "short": "KVS", "company": "KVS Title, LLC", "person": "Rikki J. Woodall", "preferred": True,
     "notes": "RKB's preferred title company (call of 8 Dec 2026). Licensed in DC, MD and VA."},
    {"key": "mid_atlantic", "kind": TITLE, "short": "Mid-Atlantic", "company": "Mid-Atlantic Title", "person": "Jackie Thomas", "notes": "Baltimore. Marmon."},
    {"key": "potomac", "kind": TITLE, "short": "Potomac", "company": "Potomac Title Group Services", "notes": "Trustee on RKB's recorded Virginia deeds of trust (Tower Road, Narrow Gauge)."},
    {"key": "goosehead", "kind": INSURANCE, "short": "Eric", "company": "Goosehead Insurance", "person": "Eric Smalls", "preferred": True,
     "notes": "Quotes builder's risk and premises liability on vacant houses under renovation (Michele Dr, 30 Nov 2026)."},
]


class Directory:
    def __init__(self, mongo):
        self.coll = mongo.db["uw_directory"]
        self.coll.create_index("entry_id", unique=True, name="ux_dir_id")

    def seed(self) -> int:
        """Put the people on RKB's records in, once. A record already there (by its seed key) is left alone."""
        n = 0
        for s in SEED:
            old = self.coll.find_one({"seed": s["key"]})
            if old:
                # A record nobody has edited follows the seed (what RKB's papers say, corrected as they are read);
                # one a person has saved is theirs and is never overwritten.
                if not old.get("updated_by"):
                    self.coll.update_one({"_id": old["_id"]}, {"$set": clean(s)})
                continue
            rec = clean(s)
            rec.update({"entry_id": "dir_" + uuid.uuid4().hex[:10], "seed": s["key"], "created_at": _now(), "created_by": "system", "deleted": False})
            self.coll.insert_one(rec)
            n += 1
        return n

    def list(self, kind: Optional[str] = None) -> List[Dict[str, Any]]:
        q: Dict[str, Any] = {"deleted": {"$ne": True}}
        if kind:
            q["kind"] = kind
        rows = list(self.coll.find(q, {"_id": 0}))
        for r in rows:
            r["label"] = label(r)
            r["status"] = status(r)
        return sorted(rows, key=lambda r: (r.get("kind") or "", not r.get("preferred"), r["label"].lower()))

    def get(self, entry_id: Optional[str]) -> Optional[Dict[str, Any]]:
        if not entry_id:
            return None
        r = self.coll.find_one({"entry_id": entry_id, "deleted": {"$ne": True}}, {"_id": 0})
        if r:
            r["label"] = label(r)
            r["status"] = status(r)
        return r

    def save(self, entry_id: Optional[str], raw: Dict[str, Any], user: Dict[str, Any]) -> Dict[str, Any]:
        rec = clean(raw)
        if not (rec.get("company") or rec.get("person")):
            raise ValueError("A company or a person's name is needed.")
        if entry_id:
            old = self.coll.find_one({"entry_id": entry_id}) or {}
            if not old:
                raise ValueError("No such entry.")
            # A new expiry date starts the reminders again.
            unset = {k: "" for k in ("reminded_licence", "reminded_liability") if rec.get(k.replace("reminded_", "") + "_expires", old.get(k.replace("reminded_", "") + "_expires")) != old.get(k.replace("reminded_", "") + "_expires")}
            self.coll.update_one({"entry_id": entry_id}, {"$set": {**rec, "updated_at": _now(), "updated_by": user.get("user_id")}, **({"$unset": unset} if unset else {})})
        else:
            entry_id = "dir_" + uuid.uuid4().hex[:10]
            self.coll.insert_one({**rec, "entry_id": entry_id, "created_at": _now(), "created_by": user.get("user_id"), "deleted": False})
        if rec.get("preferred") and rec.get("kind"):
            # One preferred per kind.
            self.coll.update_many({"kind": rec["kind"], "entry_id": {"$ne": entry_id}}, {"$set": {"preferred": False}})
        return self.get(entry_id)

    def remove(self, entry_id: str, user: Dict[str, Any]) -> None:
        self.coll.update_one({"entry_id": entry_id}, {"$set": {"deleted": True, "deleted_at": _now(), "deleted_by": user.get("user_id")}})

    def reminders(self, brain_store, today: Optional[date] = None) -> List[Dict[str, Any]]:
        """A to-do for RKB's team 60 and 30 days before a contractor's licence or liability insurance runs out
        (and once it has run out). Each reminder is made once per expiry date."""
        from mangotree.brain import config as bc
        today = today or datetime.now(timezone.utc).date()
        if not brain_store.get_file(bc.GENERAL_ID):
            brain_store.save_file(bc.GENERAL_ID, {"open_items": []})
        made = []
        for r in self.list(CONTRACTOR):
            for what, field, words in (("licence", "licence_expires", "licence"), ("liability", "liability_expires", "liability insurance")):
                end = _day(r.get(field))
                if not end:
                    continue
                left = (end - today).days
                # 60 days before, 30 days before, and once it has run out (step 0).
                step = 0 if left < 0 else next((d for d in sorted(REMIND_DAYS) if left <= d), None)
                if step is None:
                    continue
                key = "reminded_" + what
                done = r.get(key) or {}
                if done.get("expires") == end.isoformat() and done.get("step") is not None and int(done["step"]) <= step:
                    continue
                who, on = label(r), "%d %s" % (end.day, end.strftime("%b %Y"))
                if step == 0:
                    title = "%s: %s ran out on %s. No payment to them until RKB has the renewal" % (who, words, on)
                elif step == 30:
                    title = "%s: %s runs out %s. Tell them: not renewed by then, payments stop" % (who, words, on)
                else:
                    title = "%s: %s runs out %s (two months). Ask for the renewal" % (who, words, on)
                detail = ("From the contractor list in Underwriting. Rakesh Sir, 8 Dec 2026: a reminder two months and one month before a licence runs out; "
                          "at one month, the contractor is told that payments stop if it is not renewed.")
                item = brain_store.add_item(bc.GENERAL_ID, title=title, detail=detail, owner="shivansh", kind="action",
                                            due=(end if step else today).isoformat(), by="system")
                self.coll.update_one({"entry_id": r["entry_id"]}, {"$set": {key: {"expires": end.isoformat(), "step": step, "at": _now(), "todo": item.get("id")}}})
                made.append({"entry": r["entry_id"], "what": what, "days": left, "todo": item.get("id")})
        return made


def papers(rec: Dict[str, Any], until: Optional[date] = None) -> Dict[str, Optional[str]]:
    """What RKB's list holds for a contractor, line by line: a sentence when the paper is on the list and current through
    `until` (the completion date, or today), None when it is not. A file never asks again for what is here."""
    until = until or datetime.now(timezone.utc).date()
    out: Dict[str, Optional[str]] = {"licence": None, "liability": None, "workers_comp": None, "w9": None}
    end = _day(rec.get("licence_expires"))
    if rec.get("licence_number") and end and end >= until:
        out["licence"] = "%s licence %s, to %d %s" % (rec.get("licence_state") or "", rec["licence_number"], end.day, end.strftime("%b %Y"))
    end = _day(rec.get("liability_expires"))
    if end and end >= until:
        out["liability"] = "liability insurance%s to %d %s" % ((" (%s)" % rec["liability_insurer"]) if rec.get("liability_insurer") else "", end.day, end.strftime("%b %Y"))
    end = _day(rec.get("workers_comp_expires"))
    if rec.get("workers_comp") and (not end or end >= until):
        out["workers_comp"] = rec["workers_comp"]
    if rec.get("w9_on_file"):
        out["w9"] = "Form W-9 on file"
    return out


def status(rec: Dict[str, Any], on: Optional[date] = None) -> Dict[str, Any]:
    """Whether a contractor's papers are current: the licence and the liability insurance, with days left."""
    on = on or datetime.now(timezone.utc).date()
    out: Dict[str, Any] = {}
    for what, field in (("licence", "licence_expires"), ("liability", "liability_expires")):
        end = _day(rec.get(field))
        out[what] = {"expires": end.isoformat() if end else None, "days_left": (end - on).days if end else None,
                     "state": "missing" if not end else ("expired" if end < on else ("soon" if (end - on).days <= REMIND_DAYS[0] else "ok"))}
    return out


def apply_to_facts(facts: Dict[str, Any], d: Directory) -> Dict[str, Any]:
    """What choosing a contractor or a title company on a file fills in. Only fills; never empties a fact."""
    out: Dict[str, Any] = {}
    c = d.get(facts.get("contractor_id"))
    if c:
        # Whose licence the work is done under follows the pick: Wes's own company (LP) is "ROI Blocks' own", anyone else a subcontractor's.
        out["licence_holder"] = "roi" if c.get("own_company") else "sub"
        # A licence held by a person in his own name, under a trade name (Duwayne Tutt), is written the way the
        # 21st St papers wrote it: "<person>, trading as <trade name>". Otherwise the company.
        if c.get("licence_number") and c.get("person") and not re.search(r"\b(LLC|Inc|Corp|Company)\b", c.get("company") or "", re.I) and c.get("company"):
            out["contractor_name"] = "%s, trading as %s" % (c["person"], c["company"])
        else:
            out["contractor_name"] = c.get("company") or c.get("person")
        if c.get("licence_number"):
            out["contractor_licence"] = c["licence_number"]
    # Who does the work when it is not the licensed contractor (Michele Dr: LP holds the licence, David does the work).
    p = d.get(facts.get("performer_id"))
    if p:
        out["performer_name"] = p.get("company") or p.get("person")
    t = d.get(facts.get("title_id"))
    if t:
        out["title_company"] = t.get("company") or t.get("person")
    return out
