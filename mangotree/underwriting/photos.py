"""The photos of the house on an underwriting file, and what they show.

The inspection photos are the first honest look at a house: they are taken before
anyone has a reason to make it look better. They sit on the file (asked for on
4 Dec 2026), and the quick check has them read: one reading by Opus 5.5 of every
photo together with the builder's proposal, answering the questions a person at
RKB asks when he pages through them (as Rakesh Sir did by hand for Walbrook on
4 Dec 2026): what condition is the house in, does the budget pay for work that is
needed or for work that is already done, what is missing from the budget, is
anyone living there, and what was not photographed at all.

The reading never changes the answer of the three rules by itself. It is shown
beside them with its own word (Matches / For a person to look / Does not match),
and a person decides.

Where the pictures are: the bytes are in the object store under their SHA-256,
like every paper; the file keeps one row per photo. Photos taken from
Buildertrend's "Inspection Photos" folder of the job were put on the server by
the pull and are listed in ``bt_photos``.
"""
from __future__ import annotations

import base64
import re
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List, Optional

from . import engine as E

MAX_PHOTOS = 80          # in one reading
MAX_TOKENS = 40000       # for the answer and the thinking before it; at 16,000 a long reading was cut off part-way (4 Dec 2026)
MATCHES, LOOK, NO = "matches", "look", "does_not_match"
WORD = {MATCHES: "Matches what was entered", LOOK: "For a person to look", NO: "Does not match what was entered"}

SYSTEM = """You look at the photographs of a house for a private lender, RKB Consulting Group, before it lends on the house.
RKB funds the renovation of a house (sometimes its purchase too) and is repaid only when the finished house is sold. If the
work costs more than the budget, or the house cannot be finished, RKB loses money. The photographs are the lender's only
look at the house before it decides.

You are given: what was entered on the file (address, scope of work, builder's cost, value after repair), the builder's
proposal when one is on file, and the photographs, each with its number.

Work like a careful construction manager, not a salesman:
- Say only what a photograph shows. Give the photo numbers for every statement. Never guess at a room you cannot see.
- A thing that is not photographed is "not shown", never "fine".
- Judge each line of the proposal against the photographs: is the work needed, partly needed, already done (so the money
  would redo finished work), or can it not be seen?
- Name work the house plainly needs that the proposal does not price (roof, structure, water, fire, mould, electrical
  service, heating and cooling, windows, a failing deck or stair).
- Say whether anyone appears to live in the house (furnished rooms, food, made beds, a car, toiletries). RKB cannot lend on
  a house a person lives in, so this matters more than anything else.
- Say which parts of the house were not photographed: every room, kitchen, every bathroom, basement, roof, furnace or
  boiler, water heater, electrical panel, each side of the outside.

BE BRIEF. The reader looks at this for a few seconds, next to the photographs themselves (4 Dec 2026: "writing so long,
what is wrong"; "while just giving a quick look the person should get to understand everything"). So:
- rkb_view: ONE line, at most 28 words: your own view of this house as RKB's lender (4 Dec 2026: "the view of AI on the
  property in one line ... from the RKB perspective"). Is RKB's money safe in this house on what the photographs show:
  can the work be finished inside the budget and the house sold at the value entered? Say so plainly and give the one
  main reason. Weigh the answer of RKB's rules given on the file. It is an opinion for a person to weigh, not a decision.
- headline: one sentence, at most 14 words, the single most important thing.
- key_points: at most 4, each at most 12 words, the things a person must check before RKB goes on.
- summary: at most 2 sentences, 40 words.
- a red flag's name: at most 8 words. Give each a severity: high (could stop the deal or cost thousands outside the
  budget), medium (must be priced or checked), low (worth a question).
The TABLES are where the detail lives, and they must be complete and specific (4 Dec 2026: "the line item wise analysis
... was great"): judge EVERY priced line of the proposal, one row each, with its amount; in each "why" say exactly what
the photos show and name figures from the proposal (one or two full sentences, up to 35 words). The same for why a red
flag matters, for work that is not priced, and room by room.
Never repeat the same point in two places.

Write short plain sentences for a reader whose first language is not English. No technical terms where a simple word does.
Amounts in dollars come only from the proposal or the file: never estimate a cost that is not written there, except to say
"not priced"."""

SCHEMA: Dict[str, Any] = {
    "type": "object",
    "properties": {
        "rkb_view": {"type": "string", "description": "One line, at most 28 words: your view of this house as RKB's lender. Is RKB's money safe in it on what the photographs show, and the one main reason."},
        "headline": {"type": "string", "description": "One sentence, at most 14 words: the single most important thing about this house."},
        "key_points": {"type": "array", "items": {"type": "string"}, "description": "At most 4 points, each at most 12 words: what a person must check before RKB goes on."},
        "summary": {"type": "string", "description": "At most two short sentences (40 words): the condition of the house and whether the budget fits it."},
        "work_level": {"type": "string", "enum": ["light", "moderate", "heavy", "full_gut", "cannot_tell"], "description": "How much work the photographs show the house needs."},
        "occupied": {"type": "string", "enum": ["vacant", "signs_someone_lives_there", "cannot_tell"]},
        "occupied_why": {"type": "string"},
        "areas": {"type": "array", "items": {"type": "object", "properties": {
            "area": {"type": "string"}, "photos": {"type": "array", "items": {"type": "integer"}},
            "condition": {"type": "string", "enum": ["good", "fair", "poor", "damaged", "gutted"]}, "what_it_shows": {"type": "string"}, "work_needed": {"type": "string"}},
            "required": ["area", "photos", "condition", "what_it_shows"]}},
        "red_flags": {"type": "array", "items": {"type": "object", "properties": {
            "flag": {"type": "string"}, "severity": {"type": "string", "enum": ["high", "medium", "low"]}, "photos": {"type": "array", "items": {"type": "integer"}},
            "why_it_matters": {"type": "string"}, "in_the_proposal": {"type": "string", "enum": ["yes", "partly", "no", "no_proposal"]}},
            "required": ["flag", "severity", "photos", "why_it_matters", "in_the_proposal"]}},
        "proposal_lines": {"type": "array", "description": "One row for each main line of the proposal. Empty when no proposal is on file.", "items": {"type": "object", "properties": {
            "line": {"type": "string"}, "amount": {"type": "string"}, "verdict": {"type": "string", "enum": ["needed", "partly_needed", "already_done", "cannot_see"]},
            "photos": {"type": "array", "items": {"type": "integer"}}, "why": {"type": "string"}},
            "required": ["line", "verdict", "why"]}},
        "missing_from_proposal": {"type": "array", "items": {"type": "object", "properties": {"work": {"type": "string"}, "photos": {"type": "array", "items": {"type": "integer"}}, "why": {"type": "string"}},
                                                             "required": ["work", "why"]}},
        "not_photographed": {"type": "array", "items": {"type": "string"}},
        "scope_fits": {"type": "string", "enum": ["yes", "no", "cannot_tell"], "description": "Does the scope entered on the file fit what the photographs show?"},
        "scope_why": {"type": "string"},
        "matches": {"type": "string", "enum": [MATCHES, LOOK, NO], "description": "matches: the house is as entered and the budget fits. look: a person must look at one or more points before RKB goes on. does_not_match: the house is plainly not as entered (someone lives there, or damage far beyond the budget)."},
        "matches_why": {"type": "string"},
        "questions": {"type": "array", "items": {"type": "string"}, "description": "Up to six short questions RKB should put to ROI Blocks or the contractor."},
    },
    "required": ["rkb_view", "headline", "summary", "work_level", "occupied", "areas", "red_flags", "proposal_lines", "missing_from_proposal", "not_photographed", "scope_fits", "matches", "matches_why", "questions"],
}


def _now() -> datetime:
    return datetime.now(timezone.utc)


def rows_from_buildertrend(mongo, job_id: int, *, folder: str = "Inspection Photos", by: Optional[str] = None, taken: Optional[str] = None) -> List[Dict[str, Any]]:
    """The photos the pull put on the server for one Buildertrend job, as rows for a file."""
    out = []
    for p in mongo.db["bt_photos"].find({"job_id": int(job_id), "where": "server"}, {"_id": 0}).sort("file_id", 1):
        out.append({"sha256": p["sha256"], "bytes": p.get("bytes"), "source": "buildertrend", "folder": folder, "bt_job_id": int(job_id), "bt_file_id": p["file_id"],
                    "name": "%s.jpg" % p["file_id"], "added_by": by, "taken": taken, "added_at": _now()})
    return out


def add(doc: Dict[str, Any], rows: List[Dict[str, Any]]) -> int:
    """Put photos on the file; one that is already there (same picture) is not added twice."""
    have = {p["sha256"] for p in doc.get("photos") or []}
    new = [r for r in rows if r["sha256"] not in have and not have.add(r["sha256"])]
    if new:
        doc["photos"] = (doc.get("photos") or []) + new
        if doc.get("photo_review"):
            doc["photo_review"]["behind"] = True          # read before these photos came
    return len(new)


def _facts_block(doc: Dict[str, Any]) -> str:
    f, a = doc.get("facts") or {}, doc.get("assessment") or {}
    m = a.get("money") or {}
    lines = ["Property: %s" % (f.get("address") or "not entered"),
             "Kind of deal: %s" % E.DEALS.get(f.get("deal") or E.RENOVATION),
             "Scope entered on the file: %s" % (f.get("scope") or "not entered"),
             "Builder's cost entered: %s%s" % (("$%s" % format(E._n(f.get("builder_cost")), ",.2f")) if f.get("builder_cost") else "not entered",
                                              (", plus contingency $%s" % format(E._n(f.get("contingency")), ",.2f")) if f.get("contingency") else ""),
             "Value after repair: %s" % (("$%s" % format(E._n(f.get("arv")), ",.0f")) if f.get("arv") else "not entered"),
             "Area: %s sq ft above grade, %s below; %s bedrooms, %s bathrooms after the work" % (f.get("sqft_above") or "?", f.get("sqft_below") or "?", f.get("beds") or "?", f.get("baths") or "?"),
             "Owner lives in the house, as entered: %s" % ({True: "yes", False: "no"}.get(f.get("owner_lives_there"), "not answered"))]
    if m.get("purchase"):
        lines.append("Purchase price: $%s" % format(m["purchase"], ",.2f"))
    if a.get("headline"):          # so its one-line view is the lender's, not only a builder's
        r = a.get("rule_65") or {}
        lines.append("What RKB's rules answer on these figures: %s%s" % (a["headline"], (" RKB's money would be %.1f%% of the value after repair; the limit is 65%%." % (E._n(r.get("ratio")) * 100)) if r.get("ratio") else ""))
    return "\n".join(lines)


def review(doc: Dict[str, Any], load: Callable[[str], Optional[bytes]], *, proposal: Optional[Dict[str, str]] = None) -> Dict[str, Any]:
    """One reading of the file's photos. ``load`` gives a photo's bytes by SHA-256; ``proposal`` is
    {"name", "text"} of the builder's proposal when one is on file. Returns the reading, ready to be
    kept on the file under ``photo_review``. Nothing is saved here."""
    from mangotree.arv.analyst import _structured
    from mangotree.arv.config import ARV_MODEL_BEFORE          # underwriting stays on the model it was tested on
    from mangotree.core.usage import METER
    photos = (doc.get("photos") or [])[:MAX_PHOTOS]
    if not photos:
        raise ValueError("no photos on this file")
    blocks: List[Dict[str, Any]] = [{"type": "text", "text": "THE FILE\n%s\n\n%s" % (
        _facts_block(doc), ("THE BUILDER'S PROPOSAL (%s)\n%s" % (proposal.get("name"), (proposal.get("text") or "")[:60000])) if proposal and proposal.get("text")
        else "THE BUILDER'S PROPOSAL: none on file. Leave proposal_lines empty and say in_the_proposal = no_proposal.")}]
    read, unread = [], []
    for n, p in enumerate(photos, start=1):
        blob = load(p["sha256"])
        if not blob:
            unread.append(n)
            continue
        kind = "image/png" if blob[:4] == b"\x89PNG" else "image/webp" if blob[8:12] == b"WEBP" else "image/jpeg"
        blocks.append({"type": "text", "text": "[photo %d]" % n})
        blocks.append({"type": "image", "source": {"type": "base64", "media_type": kind, "data": base64.b64encode(blob).decode("ascii")}})
        read.append(n)
    if not read:
        raise RuntimeError("none of the photos could be opened")
    before = METER.snapshot()
    raw = _structured(system=[{"type": "text", "text": SYSTEM}], user=blocks, tool_name="read_photos", schema=SCHEMA, model=ARV_MODEL_BEFORE,
                      description="What the photographs of the house show, for the lender.", max_tokens=MAX_TOKENS)
    usage = METER.summarize(METER.diff(before, METER.snapshot()))
    cut = [k for k in SCHEMA["required"] if k not in raw]
    if cut:          # the answer ran out of room part-way: a half reading (no proposal lines, no questions) must never be kept as if whole
        raise RuntimeError("the reading was cut off before it finished (%s not written); nothing was kept, read again" % ", ".join(cut))
    return tidy(raw, photos=photos, read=read, unread=unread, proposal=(proposal or {}).get("name"), usage=usage)


_COST = re.compile(r"\$\s?\d")


def tidy(raw: Dict[str, Any], *, photos: List[Dict[str, Any]], read: List[int], unread: List[int], proposal: Optional[str], usage: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """The model's answer, made safe to keep: photo numbers that do not exist are dropped, and the one
    word is never better than its own findings (someone living there is never "matches")."""
    ok = set(read)
    nums = lambda xs: [int(x) for x in (xs or []) if isinstance(x, int) and x in ok]      # noqa: E731
    out: Dict[str, Any] = {k: raw.get(k) for k in ("rkb_view", "headline", "summary", "work_level", "occupied", "occupied_why", "scope_fits", "scope_why", "matches", "matches_why")}
    out["key_points"] = [str(x) for x in raw.get("key_points") or [] if x][:4]
    out["areas"] = [{**a, "photos": nums(a.get("photos"))} for a in raw.get("areas") or [] if a.get("area")][:30]
    rank = {"high": 0, "medium": 1, "low": 2}
    out["red_flags"] = sorted([{**a, "severity": a.get("severity") if a.get("severity") in rank else "medium", "photos": nums(a.get("photos"))}
                               for a in raw.get("red_flags") or [] if a.get("flag")][:20], key=lambda a: rank[a["severity"]])      # the worst first
    out["proposal_lines"] = [{**a, "photos": nums(a.get("photos"))} for a in raw.get("proposal_lines") or [] if a.get("line")][:60] if proposal else []
    out["missing_from_proposal"] = [{**a, "photos": nums(a.get("photos"))} for a in raw.get("missing_from_proposal") or [] if a.get("work")][:20]
    out["not_photographed"] = [str(x) for x in raw.get("not_photographed") or [] if x][:20]
    out["questions"] = [str(x) for x in raw.get("questions") or [] if x][:6]
    if out.get("matches") not in WORD:
        out["matches"] = LOOK
    if out.get("occupied") == "signs_someone_lives_there":
        out["matches"] = NO
    elif out["matches"] == MATCHES and (out["red_flags"] or out.get("scope_fits") == "no" or any(l.get("verdict") == "already_done" for l in out["proposal_lines"])):
        out["matches"] = LOOK
    out["word"] = WORD[out["matches"]]
    out.update({"at": _now(), "photos_read": len(read), "photos_unread": unread, "photos_on_file": len(photos), "proposal": proposal,
                "order": [p["sha256"] for p in photos], "behind": False})
    if usage is not None:
        out["cost_usd"] = round(float(usage.get("total_cost_usd") or 0), 4)
    return out
