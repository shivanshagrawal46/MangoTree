"""Everything on record about the house of an underwriting file.

A house RKB is still deciding on is not one of the registered properties, so its
emails and papers carry no property tag. They are found by the street: every
email and paper that names it. That record is what the file's chat answers from
(asked for on 4 Dec 2026: "an ai chat ... where it has all the documents related
to that property and emails"), and where the photo reading finds the builder's
proposal.

The chat is for RKB's own people. The record holds RKB's internal emails, so a
contractor login never gets it (see ``routes``).
"""
from __future__ import annotations

import re
import time
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

from . import checklist as C
from . import engine as E

SUFFIX = r"(?:st|street|ave|avenue|av|rd|road|dr|drive|ln|lane|ct|court|pl|place|blvd|boulevard|way|ter|terrace|cir|circle|pkwy|parkway|hwy|highway)"
_DIRECTION = {"n", "s", "e", "w", "ne", "nw", "se", "sw", "north", "south", "east", "west"}
_SUF = re.compile(r"^%s\.?$" % SUFFIX, re.I)
EMAIL_CHARS, PAPER_CHARS, TOTAL_CHARS = 6000, 24000, 380000
_CACHE: Dict[str, Tuple[float, Dict[str, Any]]] = {}


def street(address: str) -> Optional[Dict[str, str]]:
    """'1223 Evesham Ave, Baltimore, MD 21239' -> number '1223', name 'Evesham'. None when there is no usable street name."""
    first = (address or "").split(",")[0].strip()
    m = re.match(r"(\d+[A-Za-z]?)\s+(.+)", first)
    number, rest = (m.group(1), m.group(2)) if m else ("", first)
    words = [w.strip(".") for w in rest.split() if w.strip(".")]
    while words and words[0].lower() in _DIRECTION:
        words = words[1:]
    while len(words) > 1 and (_SUF.match(words[-1]) or words[-1].lower() in _DIRECTION):
        words = words[:-1]
    name = " ".join(words)
    return {"number": number, "name": name} if len(name) >= 3 else None


def patterns(address: str) -> Optional[Dict[str, str]]:
    """Two patterns. ``strict`` is for the words of an email or a paper: the street name with its
    suffix, or with the house number before it (a name alone, like Michele, is also a person's).
    ``loose`` is for a subject line or a file name, where the name alone is enough."""
    s = street(address)
    if not s:
        return None
    name = r"\s+".join(re.escape(w) for w in s["name"].split())
    strict = r"\b%s\s+%s\b" % (name, SUFFIX)
    if s["number"]:
        strict += r"|\b%s\s+(?:[A-Za-z]+\.?\s+)?%s\b" % (re.escape(s["number"]), name)
    # A numbered street ("21st") is also a day of the month: its name alone is never enough.
    return {"strict": strict, "loose": strict if s["name"][:1].isdigit() else r"\b%s\b" % name}


def related(mongo, facts: Dict[str, Any], *, fresh: bool = False) -> Dict[str, Any]:
    """The emails and the papers that name this house, oldest first. Kept for ten minutes."""
    address = facts.get("address") or ""
    hit = _CACHE.get(address)
    if hit and not fresh and time.time() - hit[0] < 600:
        return hit[1]
    p = patterns(address)
    out: Dict[str, Any] = {"emails": [], "papers": []}
    if p:
        ors: List[Dict[str, Any]] = [{"subject": {"$regex": p["loose"], "$options": "i"}}, {"filename": {"$regex": p["loose"], "$options": "i"}},
                                     {"body_clean": {"$regex": p["strict"], "$options": "i"}}, {"text": {"$regex": p["strict"], "$options": "i"}}]
        if facts.get("property_id"):
            ors.append({"property_ids": facts["property_id"]})
        keep = {"_id": 0, "sha256": 1, "source_type": 1, "date": 1, "created_at": 1, "subject": 1, "filename": 1, "participants": 1, "attachment_names": 1, "body_clean": 1, "text": 1}
        seen = set()
        for a in mongo.artifacts.find({"$or": ors}, keep):
            when = a.get("date") or a.get("created_at")
            a["when"] = (when if when.tzinfo else when.replace(tzinfo=timezone.utc)) if isinstance(when, datetime) else datetime(1970, 1, 1, tzinfo=timezone.utc)
            if a.get("source_type") == "email":
                out["emails"].append(a)
            else:
                key = (a.get("filename"), len(a.get("text") or ""))        # the same paper attached to several emails is one paper
                if key not in seen and (a.get("text") or "").strip():
                    seen.add(key)
                    out["papers"].append(a)
        out["emails"].sort(key=lambda a: a["when"])
        out["papers"].sort(key=lambda a: a["when"])
    _CACHE[address] = (time.time(), out)
    return out


_PROPOSAL = re.compile(r"proposal|estimate|\bbid\b|scope of work", re.I)


def proposal(mongo, facts: Dict[str, Any]) -> Optional[Dict[str, str]]:
    """The builder's proposal for this house: the newest paper on record whose name says so."""
    rows = [a for a in related(mongo, facts)["papers"] if _PROPOSAL.search(a.get("filename") or "")]
    if not rows:
        return None
    a = rows[-1]
    return {"name": "%s, %s" % (a.get("filename"), a["when"].strftime("%d %b %Y")), "text": a.get("text") or "", "sha256": a["sha256"]}


def _et(d: datetime) -> str:
    try:
        from zoneinfo import ZoneInfo
        return d.astimezone(ZoneInfo("America/New_York")).strftime("%a %d %b %Y, %I:%M %p ET")
    except Exception:
        return d.strftime("%d %b %Y %H:%M UTC")


def _money(v: Any) -> str:
    return "${:,.2f}".format(E._n(v))


def file_block(doc: Dict[str, Any]) -> str:
    """The underwriting file as the chat reads it: what was entered, what the rules answered, every line, the photo reading."""
    f, a, g = doc.get("facts") or {}, doc.get("assessment") or {}, doc.get("gates") or {}
    m, r, fc = a.get("money") or {}, a.get("rule_65") or {}, (a.get("foreclosure") or {}).get("finished") or {}
    out = ["=== UNDERWRITING FILE: %s (file %s) ===" % (f.get("address") or "no address", doc.get("file_id")),
           "This is a house RKB has NOT funded. The file is RKB's own check of whether it can lend. It stands at step %s of 7 (%s)."
           % (g.get("step"), C.STEPS[(g.get("step") or 1) - 1]),
           "", "WHAT WAS ENTERED",
           "Kind of deal: %s" % E.DEALS.get(f.get("deal") or E.RENOVATION)]
    for k, label in (("arv", "Value after repair (ARV)"), ("as_is_value", "Value as it stands today"), ("purchase_price", "Purchase price"), ("builder_cost", "Builder's cost"),
                     ("contingency", "Contingency"), ("contract_price", "Price to the owner (the note)"), ("closing_costs", "Closing costs")):
        if f.get(k) not in (None, ""):
            out.append("%s: %s" % (label, _money(f[k])))
    for k, label in (("state", "State"), ("county", "County"), ("sqft_above", "Square feet above grade"), ("sqft_below", "Square feet below grade"), ("beds", "Bedrooms"), ("baths", "Bathrooms"),
                     ("scope", "Scope"), ("owner_kind", "Owner is"), ("owner_name", "Owner"), ("owner_lives_there", "Owner lives in the house"), ("interest", "Interest"),
                     ("contractor_name", "Contractor"), ("title_company", "Title company"), ("closing_date", "Closing date")):
        if f.get(k) not in (None, ""):
            out.append("%s: %s" % (label, E.INTEREST_PLANS[f[k]][1] if k == "interest" and f[k] in E.INTEREST_PLANS else f[k]))
    for l in m.get("liens") or []:
        out.append("Mortgage on the house: %s, balance %s, %s, %s" % (l.get("holder"), _money(l.get("balance")), E.LIEN_STATUS_LABEL.get(l.get("status"), l.get("status")),
                                                                    "to be paid off at closing" if l.get("payoff_at_closing") else "stays ahead of RKB"))
    out += ["", "WHAT RKB'S RULES ANSWER (worked out by the system, not by a person)", "Answer: %s" % a.get("headline")]
    out += ["Why: %s" % x for x in a.get("reasons") or []]
    if r:
        out.append("65%% rule: %s stands against the house, %.1f%% of ARV; limit %s; %s. Parts: %s"
                   % (_money(r.get("exposure")), 100 * (r.get("ratio") or 0), _money(r.get("limit_amount")), "passes" if r.get("passed") else "FAILS",
                      "; ".join("%s %s" % (p["label"], _money(p["amount"])) for p in r.get("parts") or [] if p.get("amount"))))
        if r.get("max_purchase") is not None:
            out.append("Most that can be paid for the house inside the limit: %s" % _money(r["max_purchase"]))
    if fc:
        out.append("Foreclosure test: %s left for RKB against %s of RKB's money; %s." % (_money(fc.get("left_for_rkb")), _money(fc.get("rkb_out")), "passes" if fc.get("passed") else "FAILS"))
    out += ["Note: %s" % x for x in a.get("notices") or []]
    out += ["", "THE LINES OF THE FILE (what each person owes, and when it is due)"]
    due = {C.FILE: "due now, before the documents", C.CLOSING: "due at closing", C.AFTER: "due after closing"}
    for i in doc.get("items") or []:
        state = {C.OK: "done", C.RECEIVED: "received, being checked", C.REJECTED: "sent back", C.OPEN: "not received"}.get(i.get("status"), i.get("status"))
        out.append("- %s (%s, %s, %s): %s%s%s" % (i.get("name") or i["label"], C.PARTY_LABEL.get(i["party"], i["party"]), "needed" if i.get("required", True) else "optional",
                                                 due.get(i.get("when"), "due now, before the documents"), state,
                                             (". Sent back because: " + i["reason"]) if i.get("status") == C.REJECTED and i.get("reason") else "",
                                             ". Allowed after closing" if i.get("deferred") else ""))
    pr = doc.get("photo_review")
    out += ["", "THE PHOTOS OF THE HOUSE: %d on the file" % len(doc.get("photos") or [])]
    if pr:
        out.append("Read by the system on %s (%d photos%s). Its word: %s. %s" % (_et(pr["at"]) if isinstance(pr.get("at"), datetime) else pr.get("at"), pr.get("photos_read") or 0,
                                                                              ", with the proposal " + pr["proposal"] if pr.get("proposal") else ", no proposal on file", pr.get("word"), pr.get("matches_why") or ""))
        out.append("Summary: %s" % pr.get("summary"))
        out.append("Anyone living there: %s. %s" % (pr.get("occupied"), pr.get("occupied_why") or ""))
        out += ["Red flag (photos %s): %s. %s In the proposal: %s." % (x.get("photos"), x.get("flag"), x.get("why_it_matters"), x.get("in_the_proposal")) for x in pr.get("red_flags") or []]
        out += ["Area %s (photos %s): %s. %s %s" % (x.get("area"), x.get("photos"), x.get("condition"), x.get("what_it_shows"), x.get("work_needed") or "") for x in pr.get("areas") or []]
        out += ["Proposal line %s %s: %s. %s" % (x.get("line"), x.get("amount") or "", x.get("verdict"), x.get("why")) for x in pr.get("proposal_lines") or []]
        out += ["Missing from the proposal: %s. %s" % (x.get("work"), x.get("why")) for x in pr.get("missing_from_proposal") or []]
        if pr.get("not_photographed"):
            out.append("Not photographed: %s" % "; ".join(pr["not_photographed"]))
    else:
        out.append("The photos have not been read yet.")
    return "\n".join(str(x) for x in out)


def chat_block(mongo, file_id: str) -> str:
    """What the file's chat has in view: the file, then every email and paper that names the house, word for word."""
    from .store import UwStore, refresh
    doc = UwStore(mongo).get(file_id)
    if not doc:
        return "=== UNDERWRITING FILE %s: not found ===" % file_id
    refresh(doc)
    rec = related(mongo, doc.get("facts") or {})
    parts = [file_block(doc), "",
             "=== THE RECORD: every email that names this house (%d), oldest first, word for word ===" % len(rec["emails"])]
    emails = []
    for a in rec["emails"]:
        p = a.get("participants") or {}
        emails.append("--- EMAIL %s | from %s | to %s | subject: %s%s\n%s" % (
            _et(a["when"]), ", ".join(p.get("from") or []), ", ".join((p.get("to") or [])[:6]), a.get("subject"),
            (" | attached: " + ", ".join(a.get("attachment_names") or [])) if a.get("attachment_names") else "", (a.get("body_clean") or "")[:EMAIL_CHARS]))
    papers = ["--- PAPER %s | %s\n%s" % (a.get("filename"), a["when"].strftime("%d %b %Y"), (a.get("text") or "")[:PAPER_CHARS]) for a in rec["papers"]]
    # If it does not all fit, the oldest papers are cut to their first pages and say so; the emails stay whole.
    budget = TOTAL_CHARS - sum(len(x) for x in emails) - len(parts[0])
    n = 0
    while sum(len(x) for x in papers) > max(budget, 60000) and n < len(papers):
        papers[n] = papers[n][:4000] + "\n[... the rest of this paper is not shown here; use a look-up to read it ...]"
        n += 1
    parts += emails + ["", "=== THE RECORD: every paper that names this house (%d), oldest first ===" % len(papers)] + papers
    parts.append("\nAnswer from this file and this record. Emails and papers carry no property tag for this house, so when you search, search by the street name. "
                 "Say what you could not find rather than guess. Figures the system worked out (the 65% rule, the foreclosure test) are RKB's rules: explain them, do not replace them.")
    return "\n".join(parts)
