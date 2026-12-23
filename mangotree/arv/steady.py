"""A file keeps its value until something in it changes (2026-12-22).

On 21 Dec 2026 one file (7911 Springway Rd) gave $670,000, then $610,000 after
a bath and a bigger budget were added, then $685,000 on the same inputs eight
minutes later. Every re-run was a new appraisal from nothing: new comps, a new
grid, and no knowledge of the value it had just given.

What is here:

  inputs(doc)       what a review stood on: the house, the finished house, the
                    budget, the sold homes it was given, what the person told it
  changes(a, b)     what moved between two of those, in plain words
  previous(doc)     the earlier review as the AI is given it
  problems(...)     the firm checks: nothing changed and the value moved; only
                    the budget changed; the house gained and the value fell
  hold_as_is(...)   the as-is value of an ARV file stays when the house as it
                    stands, the sold homes and the facts given are the same
  what_if(...)      a small change to the plan, worked out from the AI's own
                    rates (no new review)
  stages_for(...)   which steps a re-run needs: new comps only when the house
                    itself changed, they are old, or the person asks for them
  remember(...)     every review's result kept on the file

Nothing here touches a first review: with no earlier review on the file, every
function returns nothing.
"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from . import facts

#: The features the AI prices once per file (analyst._RATES_SCHEMA).
RATE_FEATURES = ("full_bath", "half_bath", "bedroom", "above_grade_sqft", "below_grade_finished_sqft", "garage_space",
                 "condition_one_step_better", "condition_one_step_worse")

#: The house as it stands. A change here is a different house: new comps.
HOUSE = ("address", "unit", "property_type", "house_kind", "beds", "baths_full", "baths_half", "baths", "sqft", "sqft_below", "sqft_below_total",
         "lot_sqft", "year_built", "stories", "garage_spaces", "basement", "pool", "condition_current", "quality")
#: The finished house, as the plan leaves it. Name -> the words a person reads.
FINISHED = {"beds": "bedrooms after the work", "baths_full": "full baths after the work", "baths_half": "half baths after the work",
            "sqft": "area above grade after the work (sq ft)", "sqft_below": "finished area below grade after the work (sq ft)",
            "condition": "condition after the work"}
HOUSE_WORDS = {"condition_current": "condition today", "sqft": "area above grade (sq ft)", "sqft_below": "finished area below grade (sq ft)", "beds": "bedrooms",
               "baths_full": "full baths", "baths_half": "half baths", "baths": "baths", "lot_sqft": "lot (sq ft)", "year_built": "year built", "house_kind": "kind of house"}

#: A move smaller than this is the same value (rounding).
SAME = 0.005
#: With nothing changed, a move larger than this has to name its reason.
UNEXPLAINED = 0.02
#: Comps older than this are collected again on the next re-run.
COMPS_KEEP_DAYS = 30
#: A what-if on rates covers small changes only; more than this goes to the AI.
WHAT_IF_MAX_AREA = 0.15
RUNS_KEPT = 40

_f = facts._f


def _rank(c: Any) -> Optional[int]:
    s = str(c or "").upper().strip()
    return int(s[1]) if len(s) == 2 and s[0] == "C" and s[1].isdigit() else None


def finished(doc: Dict[str, Any]) -> Dict[str, Any]:
    """The house the value is given for: as repaired on an ARV file, as it stands on an as-is file."""
    s = doc.get("subject") or {}
    if doc.get("mode") == "as_is":
        return {"beds": s.get("beds"), "baths_full": s.get("baths_full"), "baths_half": s.get("baths_half"), "sqft": s.get("sqft"), "sqft_below": s.get("sqft_below"),
                "condition": s.get("condition_current")}
    full, half = s.get("baths_full"), s.get("baths_half")
    if s.get("baths_full_after") is not None or s.get("baths_half_after") is not None:
        full = s.get("baths_full_after") if s.get("baths_full_after") is not None else full
        half = s.get("baths_half_after") if s.get("baths_half_after") is not None else half
    elif s.get("baths_after") not in (None, 0):
        full, half = facts.split_baths(s.get("baths_after"))
    return {"beds": s.get("beds_after") or s.get("beds"), "baths_full": full, "baths_half": half,
            "sqft": s.get("sqft_after") or s.get("sqft"), "sqft_below": s.get("sqft_below_after") if s.get("sqft_below_after") is not None else s.get("sqft_below"),
            "condition": s.get("condition_after")}


def _told(doc: Dict[str, Any]) -> str:
    """A fingerprint of what the person gave the file beyond the house's facts: documents, answers, notes, known issues, the work planned, comps set by hand."""
    s = doc.get("subject") or {}
    seen = {"documents": sorted(str(d.get("doc_id") or d.get("filename") or "") for d in doc.get("documents") or [] if isinstance(d, dict)),
            "answers": [(a.get("question"), a.get("answer")) for a in doc.get("answers") or [] if isinstance(a, dict)],
            "notes": s.get("notes"), "known_issues": s.get("known_issues"), "planned_work": s.get("planned_work"),
            "by_hand": sorted((str(c.get("comp_id")), bool(c.get("included")), str(c.get("condition") or "")) for c in doc.get("comps") or []
                              if c.get("source") == "manual" or c.get("edited_by") or c.get("forced"))}
    return hashlib.sha1(json.dumps(seen, sort_keys=True, default=str).encode("utf8")).hexdigest()[:16]


def inputs(doc: Dict[str, Any]) -> Dict[str, Any]:
    """What a review of this file stands on, small enough to keep with every review."""
    s = doc.get("subject") or {}
    return {"mode": doc.get("mode") or "arv", "house": {k: s.get(k) for k in HOUSE}, "finished": finished(doc),
            "budget": _f((doc.get("rehab_budget") or {}).get("total")),
            "comps": sorted(str(c.get("comp_id")) for c in facts.usable_comps(doc)["comps"]), "told": _told(doc)}


def _same(a: Any, b: Any) -> bool:
    fa, fb = _f(a), _f(b)
    if fa is not None and fb is not None:
        return abs(fa - fb) < 1e-9
    return (a in (None, "", 0) and b in (None, "", 0)) or str(a).strip().lower() == str(b).strip().lower()


def changes(before: Optional[Dict[str, Any]], now: Dict[str, Any]) -> List[Dict[str, Any]]:
    """What moved between two sets of inputs. ``gain`` is +1 when the finished
    house got more (a room, area, a better condition), -1 when it got less."""
    if not before:
        return []
    out: List[Dict[str, Any]] = []
    for k in HOUSE:
        a, b = (before.get("house") or {}).get(k), (now.get("house") or {}).get(k)
        if not _same(a, b):
            out.append({"part": "house", "what": HOUSE_WORDS.get(k, k.replace("_", " ")), "was": a, "now": b, "gain": 0})
    for k, words in FINISHED.items():
        if now.get("mode") == "as_is":
            break                                     # on an as-is file the finished house is the house: listed above
        a, b = (before.get("finished") or {}).get(k), (now.get("finished") or {}).get(k)
        if _same(a, b):
            continue
        if k == "condition":
            ra, rb = _rank(a), _rank(b)
            gain = 0 if ra is None or rb is None else (1 if rb < ra else -1)
        else:
            gain = 1 if (_f(b) or 0) > (_f(a) or 0) else -1
        out.append({"part": "plan", "what": words, "was": a, "now": b, "gain": gain})
    a, b = before.get("budget"), now.get("budget")
    if not _same(a, b) and now.get("mode") != "as_is":
        out.append({"part": "budget", "what": "rehab budget", "was": a, "now": b, "gain": 0})
    if before.get("comps") is not None and sorted(before.get("comps") or []) != sorted(now.get("comps") or []):
        was, got = set(before.get("comps") or []), set(now.get("comps") or [])
        out.append({"part": "comps", "what": "sold homes in the file", "was": len(was), "now": len(got), "gain": 0, "added": len(got - was), "gone": len(was - got)})
    if before.get("told") and before.get("told") != now.get("told"):
        out.append({"part": "told", "what": "documents, answers, notes or comps set by hand", "was": None, "now": None, "gain": 0})
    return out


def kind(ch: List[Dict[str, Any]]) -> str:
    """none | budget | plan | new_facts (the house, the sold homes or what the person told the file changed: the AI is free)."""
    parts = {c["part"] for c in ch}
    if not parts:
        return "none"
    if parts & {"house", "comps", "told"}:
        return "new_facts"
    return "budget" if parts == {"budget"} else "plan"


def _money(v: Any) -> str:
    x = _f(v)
    return "$" + format(int(round(x)), ",") if x is not None else "nothing"


def _line(c: Dict[str, Any]) -> str:
    if c["part"] == "comps":
        return "sold homes in the file: %d added, %d no longer there" % (c.get("added") or 0, c.get("gone") or 0)
    if c["part"] == "told":
        return c["what"] + " changed"
    if c["part"] == "budget":
        return "rehab budget: %s -> %s" % (_money(c["was"]), _money(c["now"]))
    return "%s: %s -> %s" % (c["what"], c["was"] if c["was"] not in (None, "") else "not given", c["now"] if c["now"] not in (None, "") else "not given")


def _earlier(doc: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    an = doc.get("analysis") or {}
    name = "as_is_opinion" if doc.get("mode") == "as_is" else "arv_opinion"
    return an if _f(an.get(name)) else None


def previous(doc: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """The earlier review, as the AI is given it. None on a first review."""
    an = _earlier(doc)
    if not an:
        return None
    as_is = doc.get("mode") == "as_is"
    out: Dict[str, Any] = {"reviewed_at": str(an.get("at") or "")[:16]}
    for k in (("as_is_opinion", "as_is_low", "as_is_high") if as_is else ("arv_opinion", "arv_low", "arv_high", "as_is_opinion", "as_is_low", "as_is_high")):
        out[k] = an.get(k)
    if an.get("rates"):
        out["rates"] = [{"feature": r.get("feature"), "amount": r.get("amount")} for r in an["rates"] if isinstance(r, dict)]
    out["grid"] = [{"comp_id": r.get("comp_id"), "adjusted_price": r.get("adjusted_price"), "weight_pct": r.get("weight_pct")} for r in an.get("grid") or [] if isinstance(r, dict)]
    if not an.get("inputs"):
        out["what_changed_since"] = "not recorded (a review made before changes were tracked)"
        return out
    ch = changes(an["inputs"], inputs(doc))
    k = kind(ch)
    out["what_changed_since"] = [_line(c) for c in ch] or ["nothing"]
    name = "as-is value" if as_is else "ARV"
    out["what_this_means"] = {
        "none": "Nothing in the file changed. Keep your %s unless you name, in change_since_previous, a fact in the file that you had missed." % name,
        "budget": "Only the budget changed. The ARV follows the finished house, so it stays the same; say in rehab_read whether the budget now matches the finished condition.",
        "plan": "Only the plan changed. Move the ARV by what the change is worth at your rates and keep the rest of your grid; the as-is value stays the same.",
        "new_facts": "The house, the sold homes or what the person told the file changed, so look again; say in change_since_previous what moved the value.",
    }[k]
    return out


def problems(doc: Dict[str, Any], out: Dict[str, Any]) -> List[str]:
    """The firm checks against the earlier review. Empty on a first review, and
    when the house, the sold homes or the facts given changed."""
    an = _earlier(doc)
    if not an or not an.get("inputs"):
        return []
    as_is = doc.get("mode") == "as_is"
    name = "as_is_opinion" if as_is else "arv_opinion"
    was, now = _f(an.get(name)), _f(out.get(name))
    if not was or not now:
        return []
    ch = changes(an["inputs"], inputs(doc))
    k = kind(ch)
    moved = (now - was) / was
    when = str(an.get("at") or "")[:10]
    said = str(out.get("change_since_previous") or "").strip()
    label = "as-is value" if as_is else "ARV"
    if k == "none" and abs(moved) > UNEXPLAINED and (len(said) < 30 or said.lower().startswith("no change")):
        return ["Nothing in the file changed since your review of %s, when you gave %s. You now give %s (%+.1f%%). Keep %s, or name in change_since_previous the fact in the file that you had missed."
                % (when, _money(was), _money(now), moved * 100, _money(was))]
    if k == "budget" and abs(moved) > SAME:
        return ["Only the rehab budget changed since your review of %s (%s). The ARV follows the finished house, not the dollars spent: keep %s. If the budget no longer matches the finished condition, say so in rehab_read."
                % (when, "; ".join(_line(c) for c in ch), _money(was))]
    if k == "plan":
        gains = [c["gain"] for c in ch if c["part"] == "plan"]
        if gains and min(gains) >= 0 and max(gains) > 0 and moved < -SAME:
            return ["The finished house gained since your review of %s (%s) and nothing was taken away, on the same sold homes. Your %s fell from %s to %s. It cannot be lower than before: move it by what the change is worth at your rates."
                    % (when, "; ".join(_line(c) for c in ch if c["part"] == "plan"), label, _money(was), _money(now))]
        if gains and max(gains) <= 0 and min(gains) < 0 and moved > SAME:
            return ["The finished house lost since your review of %s (%s) and nothing was added, on the same sold homes. Your %s rose from %s to %s. It cannot be higher than before."
                    % (when, "; ".join(_line(c) for c in ch if c["part"] == "plan"), label, _money(was), _money(now))]
    return []


def hold_as_is(doc: Dict[str, Any], out: Dict[str, Any]) -> bool:
    """On an ARV file the as-is value is the house as it stands. While the house,
    the sold homes and the facts given are the same, it stays what it was."""
    an = _earlier(doc)
    if doc.get("mode") == "as_is" or not an or not an.get("inputs") or not _f(an.get("as_is_opinion")):
        return False
    if kind(changes(an["inputs"], inputs(doc))) == "new_facts":
        return False
    if abs((_f(out.get("as_is_opinion")) or 0) - _f(an["as_is_opinion"])) < 1:
        return False
    out["as_is_given_this_time"] = out.get("as_is_opinion")
    for k in ("as_is_opinion", "as_is_low", "as_is_high", "as_is_basis"):
        out[k] = an.get(k)
    out["as_is_held"] = "The house as it stands, the sold homes and the facts given are the same as on %s, so the as-is value stays." % str(an.get("at") or "")[:10]
    return True


def rate(an: Dict[str, Any], feature: str) -> Optional[float]:
    for r in (an or {}).get("rates") or []:
        if isinstance(r, dict) and r.get("feature") == feature and _f(r.get("amount")) is not None:
            return abs(_f(r["amount"]))
    return None


def what_if(doc: Dict[str, Any], plan: Dict[str, Any]) -> Dict[str, Any]:
    """The ARV with a small change to the finished house, from the AI's own
    rates on this file. ``plan`` holds any of beds, baths_full, baths_half,
    sqft, sqft_below, condition. A change the rates cannot carry (a large
    addition, two steps of condition, a missing rate) is marked for a review."""
    an = doc.get("analysis") or {}
    base, lo, hi = _f(an.get("arv_opinion")), _f(an.get("arv_low")), _f(an.get("arv_high"))
    if not base:
        return {"ok": False, "why": "no review on this file yet"}
    stood = (an.get("inputs") or {}).get("finished") or finished(doc)
    lines: List[Dict[str, Any]] = []
    ask: List[str] = []
    for key, feature in (("baths_full", "full_bath"), ("baths_half", "half_bath"), ("beds", "bedroom"), ("sqft", "above_grade_sqft"), ("sqft_below", "below_grade_finished_sqft")):
        if key not in plan or plan[key] in (None, ""):
            continue
        units = (_f(plan[key]) or 0) - (_f(stood.get(key)) or 0)
        if not units:
            continue
        r = rate(an, feature)
        if r is None:
            ask.append("no rate for %s in the review" % feature.replace("_", " "))
            continue
        if key == "sqft" and _f(stood.get("sqft")) and abs(units) / _f(stood["sqft"]) > WHAT_IF_MAX_AREA:
            ask.append("the area changes by more than %d%%" % int(WHAT_IF_MAX_AREA * 100))
        lines.append({"feature": feature, "units": units, "rate": r, "amount": round(units * r)})
    if plan.get("condition") and _rank(plan["condition"]) is not None and _rank(stood.get("condition")) is not None:
        steps = _rank(stood["condition"]) - _rank(plan["condition"])          # +1 = one step better
        if steps:
            r = rate(an, "condition_one_step_better" if steps > 0 else "condition_one_step_worse")
            if r is None:
                ask.append("no rate for a step of condition in the review")
            else:
                if abs(steps) > 1:
                    ask.append("the condition changes by more than one step")
                lines.append({"feature": "condition_one_step_better" if steps > 0 else "condition_one_step_worse", "units": abs(steps), "rate": r, "amount": round(steps * r)})
    delta = sum(l["amount"] for l in lines)
    return {"ok": True, "was": base, "value": round(base + delta, -3), "low": round((lo or base) + delta, -3), "high": round((hi or base) + delta, -3), "change": delta, "lines": lines,
            "needs_review": bool(ask), "why": "; ".join(ask) or None}


#: The additions to the plan the AI prices one by one in its review (analyst._UPGRADES_SCHEMA), in the order the screen
#: shows them. A flat rate times a count was wrong: a fourth bath adds nothing where no sold home has four (2026-12-23).
UPGRADES = {"finish_the_basement": "Finish the basement", "add_300_sqft_above_grade": "Add 300 sq ft of living space", "one_step_better_finish": "A better finish",
            "one_more_half_bath": "One more half bath", "one_more_full_bath": "One more full bath", "one_more_bedroom": "One more bedroom", "one_more_garage_space": "One more garage space"}
#: What each costs before the state multiplier, permits and contingency: rough contractor figures, shown as estimates.
UPGRADE_COST = {"one_more_full_bath": 22000.0, "one_more_half_bath": 8000.0, "one_more_bedroom": 11000.0, "one_more_garage_space": 32000.0}
BASEMENT_PER_SQFT, BASEMENT_SQFT, ADDED_SQFT = 40.0, 600.0, 300.0
NEXT_SCOPE = {"cosmetic": "moderate", "moderate": "full_gut", "full_gut": "addition"}


def basement_to_finish(doc: Dict[str, Any]) -> float:
    """The unfinished area below grade, when the file gives it; else a typical 600 sq ft."""
    s = doc.get("subject") or {}
    total, done = _f(s.get("sqft_below_total")), _f(s.get("sqft_below_after") if s.get("sqft_below_after") is not None else s.get("sqft_below")) or 0.0
    return total - done if total and total - done >= 100 else BASEMENT_SQFT


def upgrade_cost(doc: Dict[str, Any], key: str) -> Optional[float]:
    """What an upgrade costs here, from the same tables the repair budget uses."""
    from . import rehab as rehab_mod
    state = (doc.get("geocode") or {}).get("state")
    load = rehab_mod.state_multiplier(state) * (1 + (rehab_mod.DEFAULT_ADDERS["permit_pct"] + rehab_mod.DEFAULT_ADDERS["contingency_pct"]) / 100.0)
    if key in UPGRADE_COST:
        return round(UPGRADE_COST[key] * load, -2)
    if key == "finish_the_basement":
        return round(BASEMENT_PER_SQFT * basement_to_finish(doc) * load, -2)
    if key == "add_300_sqft_above_grade":
        return round(float(rehab_mod.SCOPE_TIERS["addition"]["mid"]) * ADDED_SQFT * load, -2)
    if key == "one_step_better_finish":
        rb, r = doc.get("rehab_budget") or {}, doc.get("rehab") or {}
        nxt = NEXT_SCOPE.get(r.get("scope") or (rb.get("tier") or {}).get("scope") or "")
        sqft = _f((finished(doc) or {}).get("sqft")) or 0.0
        if not nxt or not sqft or (r.get("mode") or rb.get("mode") or "tier") != "tier":
            return None
        more = rehab_mod.budget(dict(r, mode="tier", scope=nxt), sqft=sqft, state=state)["total"] - (_f(rb.get("total")) or 0.0)
        return round(more, -2) if more > 0 else None
    return None


def ceiling(doc: Dict[str, Any]) -> Optional[float]:
    """The highest sold home in the AI's own grid, adjusted to this house: nothing like it sold above this."""
    allowed = {c["comp_id"] for c in facts.usable_comps(doc)["comps"]}
    top = [_f(r.get("adjusted_price")) for r in (doc.get("analysis") or {}).get("grid") or [] if isinstance(r, dict) and r.get("comp_id") in allowed and (_f(r.get("weight_pct")) or 0) > 0]
    top = [x for x in top if x]
    return max(top) if top else None


def what_if_table(doc: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Each upgrade as the screen shows it: what the AI says it adds here (it may be nothing), what it costs,
    and how much of the cost comes back. None on an as-is file or before a review that priced them."""
    an = doc.get("analysis") or {}
    base = _f(an.get("arv_opinion"))
    said = {u.get("upgrade"): u for u in an.get("upgrades") or [] if isinstance(u, dict)}
    if doc.get("mode") == "as_is" or not base or not said:
        return None
    rows = []
    for key, label in UPGRADES.items():
        u = said.get(key)
        if not u:
            continue
        lo, hi = max(0.0, _f(u.get("adds_low")) or 0.0), max(0.0, _f(u.get("adds_high")) or 0.0)
        lo, hi = min(lo, hi), max(lo, hi)
        cost = upgrade_cost(doc, key)
        if key == "finish_the_basement":
            label = "Finish %d sq ft of basement" % basement_to_finish(doc)
        if key == "one_step_better_finish":
            rank = _rank((finished(doc) or {}).get("condition"))
            if rank is None or rank <= 1:
                continue
            label = "A better finish (C%d instead of C%d)" % (rank - 1, rank)
        mid = (lo + hi) / 2.0
        rows.append({"key": key, "label": label, "adds_low": round(lo), "adds_high": round(hi), "cost": cost, "back_pct": round(mid / cost * 100) if cost else None, "why": str(u.get("why") or "").strip()})
    top = ceiling(doc)
    return {"value": base, "ceiling": top, "room": max(0.0, top - base) if top else None, "upgrades": rows}


def conditions_to_price(doc: Dict[str, Any]) -> List[str]:
    """On an as-is file: the conditions up to two steps either side of the one the house is valued at.
    "What if the house is not in the condition the file says" (2026-12-23)."""
    s = doc.get("subject") or {}
    rank = _rank(s.get("condition_current") or (doc.get("as_is") or {}).get("condition"))
    if doc.get("mode") != "as_is" or rank is None:
        return []
    return ["C%d" % r for r in range(max(1, rank - 2), min(6, rank + 2) + 1) if r != rank]


def stages_for(doc: Dict[str, Any], asked: List[str], *, refresh: bool = False, today: Optional[datetime] = None) -> Dict[str, Any]:
    """Which steps a re-run really needs. New comps are collected when the
    person asks for them (``refresh``), when the house as it stands changed
    since they were collected, when they are older than COMPS_KEEP_DAYS, or
    when the file has none. Otherwise the same comps are reviewed again."""
    asked = list(asked or [])
    if not ({"comps", "shortlist"} & set(asked)):
        return {"stages": asked, "kept_comps": False, "why": None}
    if refresh:
        return {"stages": asked, "kept_comps": False, "why": "fresh comps were asked for"}
    have = [c for c in doc.get("comps") or [] if c.get("ai_pick") or c.get("selected")]
    at = (doc.get("comps_for") or {}).get("at") or ((doc.get("shortlist") or {}).get("at")) or ""
    if not have or not (doc.get("analysis") or {}):
        return {"stages": asked, "kept_comps": False, "why": "no comps or no review on the file yet"}
    stood = (doc.get("comps_for") or {}).get("house") or ((doc.get("analysis") or {}).get("inputs") or {}).get("house")
    s = doc.get("subject") or {}
    if not stood:
        return {"stages": asked, "kept_comps": False, "why": "the file does not record which house its comps were collected for"}
    if any(not _same(stood.get(k), s.get(k)) for k in HOUSE):
        return {"stages": asked, "kept_comps": False, "why": "the house as it stands changed"}
    try:
        age = ((today or datetime.now(timezone.utc)) - datetime.fromisoformat(str(at).replace("Z", "+00:00"))).days if at else None
    except ValueError:
        age = None
    if age is not None and age > COMPS_KEEP_DAYS:
        return {"stages": asked, "kept_comps": False, "why": "the comps are %d days old" % age}
    kept = [x for x in asked if x not in ("comps", "shortlist")]
    return {"stages": kept or ["analyst"], "kept_comps": True, "why": "the house as it stands is the same, so the same sold homes are kept"}


def remember(doc: Dict[str, Any], *, stages: Optional[List[str]] = None) -> None:
    """Every review's result stays on the file (the newest last), so a change can be traced."""
    an = doc.get("analysis") or {}
    if not an:
        return
    row = {"at": an.get("at"), "model": an.get("model"), "stages": list(stages or []), "inputs": an.get("inputs"), "change_since_previous": an.get("change_since_previous"),
           "sent_back": bool((an.get("grid_check") or {}).get("sent_back")), "as_is_held": bool(an.get("as_is_held"))}
    for k in ("arv_opinion", "arv_low", "arv_high", "as_is_opinion", "as_is_low", "as_is_high", "confidence"):
        row[k] = an.get(k)
    doc["runs"] = ((doc.get("runs") or []) + [row])[-RUNS_KEPT:]
