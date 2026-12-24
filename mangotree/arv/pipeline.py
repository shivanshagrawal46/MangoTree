"""The ARV job, end to end, and the instant recompute.

``run`` is what the API starts as a job: it emits a ``phase`` event as each
stage starts and finishes, ``partial`` events carrying the pieces of the file
as they land (so the page fills in while the model is still thinking), and
returns the finished document. ``recompute`` is the deterministic half alone —
called on every edit (a comp toggled, an assumption changed, a rehab line
typed) and back in well under a second.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Callable, Dict, List, Optional

from mangotree.core.logging import logger

from . import analyst, config as cfg, engine, facts, feeds, land, market as market_mod, providers, rehab as rehab_mod, steady
from .geocode import GeocodeError, geocode, school_district, school_districts
from .store import ArvStore

Emit = Callable[[str, Dict[str, Any]], None]

SUBJECT_FIELDS = ("address", "unit", "property_type", "beds", "baths", "sqft", "lot_sqft", "year_built", "stories", "garage_spaces", "basement", "pool",
                  "condition_current", "condition_after", "quality", "notes", "lat", "lon",
                  # 2026-12-18: detached or attached (a townhouse, a row house); the county calls both "single family"
                  "house_kind",
                  # as repaired, when the plan changes the house itself
                  "beds_after", "baths_after", "sqft_after",
                  # 2026-12-18: full and half baths apart (``baths`` stays the total, 2.5 = 2 full + 1 half) and the area below
                  # grade beside the area above it (``sqft`` is above grade), today and after the work
                  "baths_full", "baths_half", "sqft_below", "sqft_below_total", "baths_full_after", "baths_half_after", "sqft_below_after",
                  # structure, systems, site, situation
                  "roof_age_years", "heating", "cooling", "foundation", "exterior", "parking", "zoning", "view", "waterfront", "occupancy", "hoa_monthly",
                  "known_issues", "planned_work", "fact_sources")
NUMERIC = ("beds", "baths", "sqft", "lot_sqft", "year_built", "stories", "garage_spaces", "lat", "lon", "beds_after", "baths_after", "sqft_after", "roof_age_years", "hoa_monthly",
           "baths_full", "baths_half", "sqft_below", "sqft_below_total", "baths_full_after", "baths_half_after", "sqft_below_after")
INTEGER = ("beds", "sqft", "lot_sqft", "year_built", "stories", "garage_spaces", "beds_after", "sqft_after", "roof_age_years",
           "baths_full", "baths_half", "sqft_below", "sqft_below_total", "baths_full_after", "baths_half_after", "sqft_below_after")
BOOLEAN = ("pool", "waterfront")
LISTS = ("known_issues", "planned_work")


def _num(v):
    try:
        if v is None or v == "":
            return None
        return float(v)
    except (TypeError, ValueError):
        return None


def clean_subject(s: Dict[str, Any]) -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    for k in SUBJECT_FIELDS:
        v = (s or {}).get(k)
        if k in NUMERIC:
            v = _num(v)
            if v is not None and k in INTEGER:
                v = int(round(v))
        elif k in BOOLEAN:
            v = None if v in (None, "", "unknown") else bool(v)
        elif k in LISTS:
            v = [str(x).strip() for x in (v or []) if str(x).strip()] if isinstance(v, (list, tuple)) else []
        elif k == "fact_sources":
            v = {str(kk): str(vv) for kk, vv in (v or {}).items()} if isinstance(v, dict) else {}
        elif isinstance(v, str):
            v = v.strip() or None
        out[k] = v
    # "land" (2026-12-23): a vacant lot, valued by mangotree.arv.land; every house rule below leaves it alone.
    out["property_type"] = out.get("property_type") if out.get("property_type") in engine.PROPERTY_TYPES + ("land",) else "single_family"
    out["condition_after"] = out.get("condition_after") if out.get("condition_after") in engine.CONDITION_RANK else "C2"
    out["condition_current"] = out.get("condition_current") if out.get("condition_current") in engine.CONDITION_RANK else None
    out["basement"] = out.get("basement") if out.get("basement") in ("none", "unfinished", "finished") else "unknown"
    out["occupancy"] = out.get("occupancy") if out.get("occupancy") in ("vacant", "owner", "tenant") else None
    _sync_baths(out)
    if out["basement"] == "unknown" and (out.get("sqft_below") or out.get("sqft_below_total")):
        out["basement"] = "finished" if out.get("sqft_below") else "unfinished"
    return out


def _sync_baths(out: Dict[str, Any]) -> None:
    """Keep the bath total and its full / half parts saying the same thing. The
    parts win when a person gave them; a total given alone is split. A total the
    parts already describe is left exactly as it was."""
    full, half = out.get("baths_full"), out.get("baths_half")
    if full is None and half is None:
        out["baths_full"], out["baths_half"] = facts.split_baths(out.get("baths"))
    elif facts.split_baths(out.get("baths")) != (full or 0, half or 0):
        out["baths"] = facts.total_baths(full, half)
    af, ah = out.get("baths_full_after"), out.get("baths_half_after")
    if af is None and ah is None:
        out["baths_full_after"], out["baths_half_after"] = facts.split_baths(out.get("baths_after"))
    else:
        # One part left blank means the plan does not change it.
        af = af if af is not None else out.get("baths_full")
        ah = ah if ah is not None else out.get("baths_half")
        if facts.split_baths(out.get("baths_after")) != (af or 0, ah or 0):
            out["baths_after"] = facts.total_baths(af, ah)


def merge_subject(old: Dict[str, Any], changes: Dict[str, Any]) -> Dict[str, Any]:
    """An edit laid over the subject. A new bath total replaces the old split,
    and a split cleared by hand clears the total it stood for."""
    out = {**(old or {}), **(changes or {})}
    for tail in ("", "_after"):
        total, parts = "baths" + tail, ("baths_full" + tail, "baths_half" + tail)
        if total in changes and not any(p in changes for p in parts):
            out[parts[0]] = out[parts[1]] = None
        elif any(p in changes for p in parts) and all(out.get(p) in (None, "") for p in parts):
            out[total] = None
    return clean_subject(out)


def as_repaired(subject: Dict[str, Any]) -> Dict[str, Any]:
    """The house the comps are compared with: today's facts, with the room
    count and living area the plan produces where those are given."""
    out = dict(subject)
    for k in ("beds", "baths", "sqft"):
        v = out.get(k + "_after")
        if v not in (None, 0):
            out[k] = v
    for k in ("baths_full", "baths_half", "sqft_below"):
        if out.get(k + "_after") is not None:
            out[k] = out[k + "_after"]
    if out.get("sqft_below_after"):
        out["basement"] = "finished"      # the plan finishes space below grade
    return out


#: The condition an as-is file is valued at when nobody stated one and no feed graded the house.
AS_IS_DEFAULT_CONDITION = "C4"


def is_as_is(doc: Dict[str, Any]) -> bool:
    """An as-is file (2026-11-12) asks one question: what is the house worth
    today, in its current condition. No plan, no rehab budget, no deal, no ARV.
    Every file without the flag is an ARV file and runs exactly as before."""
    return (doc or {}).get("mode") == "as_is"


def as_it_stands(subject: Dict[str, Any]) -> Dict[str, Any]:
    """The house an as-is file compares the comps with: today's rooms and area,
    at today's condition. The engine reads the condition it values at from
    ``condition_after``, so the current condition is put there on this copy."""
    out = dict(subject)
    for k in ("beds_after", "baths_after", "sqft_after", "baths_full_after", "baths_half_after", "sqft_below_after"):
        out[k] = None
    out["condition_after"] = out.get("condition_current") if out.get("condition_current") in engine.CONDITION_RANK else AS_IS_DEFAULT_CONDITION
    out["_as_is"] = True
    return out


def valued_subject(doc: Dict[str, Any]) -> Dict[str, Any]:
    """The subject as the file values it: as it stands (as-is file) or as repaired (ARV file)."""
    return as_it_stands(doc["subject"]) if is_as_is(doc) else as_repaired(doc["subject"])


def new_document(*, subject: Dict[str, Any], assumptions: Dict[str, Any], rehab: Dict[str, Any], settings: Dict[str, Any], user: Dict[str, Any],
                 property_id: Optional[str] = None, label: Optional[str] = None, mode: Optional[str] = None) -> Dict[str, Any]:
    st = {"use_rentcast": bool(cfg.RENTCAST_API_KEY), "use_web_search": True, "radius_mi": cfg.COMP_RADIUS_MILES, "months": cfg.COMP_MONTHS,
          "target": cfg.COMP_TARGET, "run_analyst": True, "web_searches": 10,
          # 2026-10-20: recorded sales + subject file (RealEstateAPI), analyst shortlist, HouseCanary condition on the shortlist
          "use_reapi": bool(cfg.REALESTATEAPI_KEY), "use_shortlist": True, "shortlist_size": cfg.SHORTLIST_SIZE,
          "use_housecanary": bool(cfg.HOUSECANARY_API_KEY and cfg.HOUSECANARY_API_SECRET)}
    st.update({k: v for k, v in (settings or {}).items() if v is not None})
    if not cfg.RENTCAST_API_KEY:
        st["use_rentcast"] = False
    if not cfg.REALESTATEAPI_KEY:
        st["use_reapi"] = False
    if not (cfg.HOUSECANARY_API_KEY and cfg.HOUSECANARY_API_SECRET):
        st["use_housecanary"] = False
    return {"analysis_id": ArvStore.new_id(), "status": "queued", "created_by": user.get("user_id"), "created_by_name": user.get("name"),
            "mode": "as_is" if mode == "as_is" else "arv", "property_id": property_id, "label": label, "subject_input": clean_subject(subject), "subject": clean_subject(subject),
            "assumptions": dict(assumptions or {}), "rehab": dict(rehab or {}), "settings": st, "comps": [], "documents": [], "answers": [], "chat": [],
            "phases": [], "data_sources": [], "cost_usd": 0.0}


def _phase(doc: Dict[str, Any], emit: Optional[Emit], key: str, label: str, status: str, detail: str = "") -> None:
    now = datetime.now(timezone.utc).isoformat()
    row = next((p for p in doc["phases"] if p["key"] == key), None)
    if row is None:
        row = {"key": key, "label": label}
        doc["phases"].append(row)
    row.update({"status": status, "detail": detail, "at": now})
    if emit:
        emit("phase", dict(row))


def merge_records(subject: Dict[str, Any], records: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """What the person typed wins; public records fill the blanks."""
    if not records:
        return subject
    out = dict(subject)
    filled = []
    no_basement = out.get("basement") == "none"      # said by the person: a record does not add area below grade to it
    no_baths = out.get("baths") is None
    for k in ("property_type", "beds", "baths", "sqft", "lot_sqft", "year_built", "stories", "garage_spaces", "basement", "pool", "sqft_below", "sqft_below_total"):
        if k.startswith("sqft_below") and no_basement:
            continue
        if out.get(k) in (None, "unknown") and records.get(k) not in (None, "unknown"):
            out[k] = records[k]
            filled.append(k)
    if no_baths and out.get("baths") is not None:
        out["baths_full"], out["baths_half"] = facts.split_baths(out["baths"])
    out["filled_from_records"] = filled
    return out


def arv_used(doc: Dict[str, Any], *, basis: Optional[str] = None) -> Dict[str, Any]:
    """The one ARV the file is underwritten on (2026-10-29): the AI analyst's
    opinion when the review has run, else the engine's sales comparison. The
    engine's number stays on ``valuation`` for the audit trail; everything a
    person reads as "the ARV" — the headline, the max offer, profit, the lender
    checks, the report and the calculator — comes from this block.

    ``basis="engine"`` forces the sales comparison (used while the analyst is
    about to review the file, so it critiques the engine's math, not its own
    last opinion)."""
    v = doc.get("valuation") or {}
    an = doc.get("analysis") or {}
    eng = _num(v.get("arv"))
    op = _num(an.get("arv_opinion"))
    out: Dict[str, Any] = {"engine": eng, "analyst": op, "engine_low": _num(v.get("arv_low")), "engine_high": _num(v.get("arv_high"))}
    if basis != "engine" and op and op > 0:
        out.update({"value": op, "low": _num(an.get("arv_low")) or op, "high": _num(an.get("arv_high")) or op, "basis": "analyst",
                    "label": "AI analyst opinion", "model": an.get("model"), "at": an.get("at"),
                    "diff_pct": round((op - eng) / eng * 100, 1) if eng else None})
    else:
        out.update({"value": eng, "low": _num(v.get("arv_low")), "high": _num(v.get("arv_high")), "basis": "engine",
                    "label": "sales comparison (engine)", "model": None, "at": v.get("computed_at"), "diff_pct": None})
    return out


def as_is_used(doc: Dict[str, Any], *, basis: Optional[str] = None) -> Dict[str, Any]:
    """The as-is value an as-is file stands on, in the shape of ``arv_used``:
    the AI analyst's opinion once the review has run, else the engine's sales
    comparison at the house's condition today (kept on ``valuation``)."""
    v = doc.get("valuation") or {}
    an = doc.get("analysis") or {}
    eng = _num(v.get("arv"))
    op = _num(an.get("as_is_opinion"))
    out: Dict[str, Any] = {"engine": eng, "analyst": op, "engine_low": _num(v.get("arv_low")), "engine_high": _num(v.get("arv_high")),
                           "condition": as_it_stands(doc["subject"])["condition_after"],
                           "condition_stated": bool((doc.get("subject") or {}).get("condition_current"))}
    if basis != "engine" and op and op > 0:
        out.update({"value": op, "low": _num(an.get("as_is_low")) or op, "high": _num(an.get("as_is_high")) or op, "basis": "analyst",
                    "label": "AI analyst opinion", "model": an.get("model"), "at": an.get("at"),
                    "diff_pct": round((op - eng) / eng * 100, 1) if eng else None})
    else:
        out.update({"value": eng, "low": _num(v.get("arv_low")), "high": _num(v.get("arv_high")), "basis": "engine",
                    "label": "sales comparison (engine)", "model": None, "at": v.get("computed_at"), "diff_pct": None})
    return out


def recompute(doc: Dict[str, Any], *, basis: Optional[str] = None) -> Dict[str, Any]:
    """Deterministic half: rehab budget, sales comparison, underwriting.
    Underwriting runs on ``arv_used`` (the analyst's ARV once there is one)."""
    if land.is_land(doc):          # a vacant lot has no engine: its value is the AI's review of the sold lots
        return land.recompute(doc, basis=basis)
    if is_as_is(doc):
        # One sales comparison at the condition today. No rehab budget, no deal math and no ARV on this file.
        doc["valuation"] = engine.value(valued_subject(doc), doc.get("comps") or [], doc.get("market") or {}, doc.get("avm"), _engine_settings(doc))
        doc["as_is"] = as_is_used(doc, basis=basis)
        doc["arv"] = doc["rehab_budget"] = doc["underwriting"] = None
        doc["what_if"], doc["for_sale"] = None, _for_sale(doc)
        doc["computed_at"] = datetime.now(timezone.utc).isoformat()
        return doc
    subj = as_repaired(doc["subject"])
    geo = doc.get("geocode") or {}
    state = geo.get("state") or None
    sqft = _num(subj.get("sqft")) or 0.0
    doc["rehab_budget"] = rehab_mod.budget(doc.get("rehab") or {}, sqft=sqft, state=state)
    avm = doc.get("avm")
    doc["valuation"] = engine.value(subj, doc.get("comps") or [], doc.get("market") or {}, avm, _engine_settings(doc))
    doc["arv"] = arv_used(doc, basis=basis)
    arv = doc["arv"].get("value")
    a = dict(doc.get("assumptions") or {})
    rec = doc.get("records") or {}
    if a.get("property_taxes_annual") in (None, "") and rec.get("tax_annual"):
        a["property_taxes_annual"] = rec["tax_annual"]
        a["property_taxes_basis"] = "county record %s" % rec.get("tax_year", "")
    if a.get("hoa_monthly") in (None, "") and rec.get("hoa_monthly"):
        a["hoa_monthly"] = rec["hoa_monthly"]
    doc["underwriting"] = engine.underwrite(arv, doc["rehab_budget"]["total"], a, state=state, sqft=sqft or None, market=doc.get("market"))
    doc["underwriting"]["arv_basis"] = doc["arv"]["basis"]
    doc["what_if"] = steady.what_if_table(doc)          # each upgrade: what the AI says it adds here, and what it costs
    doc["for_sale"] = _for_sale(doc)
    doc["computed_at"] = datetime.now(timezone.utc).isoformat()
    return doc


def _for_sale(doc: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """The homes for sale like this one, with what buyers did, as the AI is given them: for the screen's price picture."""
    try:
        m = facts.market_for_listings(doc) or {}
        homes = [{k: h.get(k) for k in ("address", "asking_price", "status", "days_on_market", "what_the_market_says", "distance_mi")} for h in m.get("homes") or []]
        return {"homes": homes, "summary": m.get("summary")} if homes else None
    except Exception:          # a picture on the screen never stops a file from computing
        logger.exception("homes for sale for the screen")
        return None


def _add_districts(doc: Dict[str, Any], comps: List[Dict[str, Any]]) -> None:
    """The school district of the subject and of these comps (US Census, free)."""
    geo = doc.setdefault("geocode", {})
    if not geo.get("school_district") and geo.get("lat") is not None:
        geo["school_district"] = school_district(geo["lat"], geo["lon"])
    todo = [c for c in comps if not c.get("school_district") and c.get("lat") is not None and c.get("lon") is not None]
    for c, d in zip(todo, school_districts([(c["lat"], c["lon"]) for c in todo])):
        c["school_district"] = d


def _read_evidence(comps: List[Dict[str, Any]]) -> None:
    """Deed and MLS history for comps that have none yet (one paid look-up each)."""
    for c in comps:
        if c.get("evidence") is None:
            try:
                feeds.reapi_evidence(c)
            except Exception as exc:
                logger.info("reapi evidence %r: %s", c.get("address"), exc)


#: How many of the asking prices most like the house are checked against the deed record for a sale that has since closed.
LISTING_CHECKS = 6


def _engine_settings(doc: Dict[str, Any]) -> Dict[str, Any]:
    """The settings the engine's grid runs on. When the search had to go wider
    to find homes alike, the grid has to reach as far as the picks do."""
    st, used = doc.get("settings") or {}, doc.get("search_used") or {}
    if not used:
        return st
    return dict(st, radius_mi=max(_num(st.get("radius_mi")) or cfg.COMP_RADIUS_MILES, used["radius_mi"]), months=max(int(_num(st.get("months")) or cfg.COMP_MONTHS), used["months"]))


def _candidates(doc: Dict[str, Any], *, size: int, radius: float, months: int, say=None) -> Dict[str, Any]:
    """The sold homes the AI may choose from (2026-12-18): the subject's school
    district first, then similar size, then similar age. When there are too few
    of those nearby, the search goes wider and further back for homes ALIKE
    before it accepts a smaller, newer or other-district one. An asking price is
    a candidate only when there is no sold home at all.

    A row house or a townhouse is searched nearer first (2026-12-24): a third of
    a mile, then half a mile, and the usual mile only when those hold too few
    homes alike. Where the address names a quadrant (NE, NW, SE, SW) the homes
    on the house's own side of that line come first."""
    subj, st = dict(valued_subject(doc), quadrant=facts.quadrant_of(doc)), doc.get("settings") or {}
    deeds = bool(st.get("use_reapi") and cfg.REALESTATEAPI_KEY)
    geo = doc.get("geocode") or {}
    for c in doc.get("comps") or []:
        c.pop("in_pool", None)
    close = [(r, max(months, m), need) for r, m, need in facts.NEAR_RINGS if r < radius] if facts.row_house(subj) else []
    rings = [(max(radius, r), max(months, m)) for r, m in facts.RINGS]
    reach = (radius, months)

    def ranked():
        # One call with the limits fixed at the ring in use: the engine's own widening is not wanted here.
        for c in doc.get("comps") or []:
            sc = engine.score(subj, c, radius=reach[0], months=reach[1], gla_limit=None)
            c["similarity"], c["deductions"], c["fails"] = sc["score"], sc["deductions"], sc["fails"]
        return [c for c in doc["comps"] if not c["fails"] and c.get("included") is not False]

    def alike():
        rows = ranked()
        _add_districts(doc, [c for c in rows if facts.price_kind(c) == "sold"])
        return facts.alike_pool(subj, rows, district_id=(facts.district_of(doc) or {}).get("id"), limit=12)
    asked = 0
    trouble: List[str] = []
    nearby = False
    # A row house or a townhouse: the near rings first. The search stops at one when it holds enough homes alike, on the house's own side of the quadrant line where the address names one.
    for r, m, need in close:
        reach = (r, m)
        got = alike()
        if deeds and geo.get("lat") is not None and not (got["alike_near"] >= need and got["enough_near"]):
            try:
                n = feeds.reapi_similar(geo["lat"], geo["lon"], subj, radius_mi=r, months=m, size_band=facts.SIZE_BAND, count_only=True)
                if n >= need:                               # a free count says the ring may hold enough: the homes themselves are asked for
                    if say:
                        say("Looking for sold homes like this one within %g miles and %d months (%d found)…" % (r, m, n))
                    found = feeds.reapi_similar(geo["lat"], geo["lon"], subj, radius_mi=r, months=m, size_band=facts.SIZE_BAND, limit=25)
                    asked += len(found)
                    doc["comps"] = providers.dedupe((doc.get("comps") or []) + found, doc["subject"])
                    _not_itself(doc)
                    got = alike()
            except Exception as exc:
                logger.warning("similar homes search (near): %s", exc)
                trouble.append(str(exc)[:120])
        if got["alike_near"] >= need and got["enough_near"]:
            nearby = True
            break
    if not nearby:
        reach = (radius, months)
        got = alike()
    for i, ring in enumerate(rings):
        if nearby or got["enough"] or not deeds or geo.get("lat") is None:
            break
        last = i == len(rings) - 1
        try:
            n = feeds.reapi_similar(geo["lat"], geo["lon"], subj, radius_mi=ring[0], months=ring[1], size_band=facts.SIZE_BAND, count_only=True)
            if n < facts.ENOUGH and not last:
                continue                                    # a free count says this ring is too thin
            if say:
                say("Looking for sold homes like this one within %g miles and %d months (%d found)…" % (ring[0], ring[1], n))
            found = feeds.reapi_similar(geo["lat"], geo["lon"], subj, radius_mi=ring[0], months=ring[1], size_band=facts.SIZE_BAND, limit=25) if n else []
            asked += len(found)
            doc["comps"] = providers.dedupe((doc.get("comps") or []) + found, doc["subject"])
            _not_itself(doc)
        except Exception as exc:
            logger.warning("similar homes search: %s", exc)
            trouble.append(str(exc)[:120])
            if not last:
                continue
        reach = ring
        got = alike()
    if reach == (radius, months) and got["alike"] < facts.ENOUGH:      # no feed to ask: what the web search found further out still counts
        for ring in rings[1:]:
            reach = ring
            got = alike()
            if got["alike"] >= facts.ENOUGH:
                break
    doc["search_used"] = {"radius_mi": reach[0], "months": reach[1]}
    rows = ranked()
    turned = 0
    if deeds and not got["enough"]:
        asking = sorted([c for c in rows if facts.price_kind(c) == "asking"], key=lambda c: facts.unlikeness(subj, c))[:LISTING_CHECKS]
        _read_evidence(asking)
        for c in asking:
            # The deed flag on an old transfer says nothing about the asking price; the sale found below sets its own.
            c["arms_length"] = None
            turned += facts.sold_instead(c, reach[1])
    # The deeds of the homes chosen: one that was not a market sale drops out, and the next most alike takes its place.
    read = 0
    for _ in range(4):
        got = alike()
        todo = [c for c in got["pool"] if c.get("evidence") is None]
        if not deeds or not todo or read >= 24:
            break
        _read_evidence(todo)
        for c in todo:
            c.setdefault("evidence", {})
        read += len(todo)
    pool = list(got["pool"])
    rows = ranked()
    # The nearest sales by the engine's fit, as before: the house next door is often the best evidence there is.
    near = [c for c in sorted(rows, key=lambda c: -(c.get("similarity") or 0)) if c not in pool and facts.price_kind(c) == "sold"
            and (c.get("distance_mi") is None or c["distance_mi"] <= radius) and (facts.size_gap(subj, c) is None or facts.size_gap(subj, c) <= 0.45)
            and (len(pool) < facts.ENOUGH or (facts.same_district((facts.district_of(doc) or {}).get("id"), c) is not False and not facts.other_side(subj, c)))][:6]
    if deeds:
        _read_evidence(near)
    pool += [c for c in near if facts.price_kind(c) == "sold"]
    if not is_as_is(doc) and pool:
        # An ARV needs the renovated resales in view as well: the best-priced of the homes that are alike in size.
        high = [c for c in sorted(rows, key=lambda c: -(c.get("sale_price") or 0)) if c not in pool and facts.price_kind(c) == "sold" and (facts.size_gap(subj, c) or 0) <= facts.SIZE_BAND
                and facts.same_district((facts.district_of(doc) or {}).get("id"), c) is not False and not facts.other_side(subj, c)][:4]
        if deeds:
            _read_evidence(high)
        pool += [c for c in high if facts.price_kind(c) == "sold"]
    kind = "sold" if pool else "asking"
    if not pool:
        pool = sorted([c for c in rows if facts.price_kind(c) == "asking"], key=lambda c: facts.unlikeness(subj, c))[:max(cfg.SHORTLIST_POOL, size)]
        _add_districts(doc, pool)
        kind = "asking" if pool else "none"
    for c in pool:
        c["in_pool"] = True
    did = (facts.district_of(doc) or {}).get("id")
    other = [c for c in rows if c not in pool and facts.price_kind(c) == "sold" and facts.same_district(did, c) is False]
    # Say on each comp why it was never a choice.
    if kind == "sold":
        for c in doc["comps"]:
            if c in pool or c.get("included") is False:
                continue
            k = facts.price_kind(c)
            if k == "asking":
                c["ai_pick"], c["ai_reason"] = False, "for sale, not sold: read for the review of the market, not used as a comp"
            elif k == "estimate":
                c["ai_pick"], c["ai_reason"] = False, "a website estimate, not a sale"
            elif k == "rent":
                c["ai_pick"], c["ai_reason"] = False, "the figure is a monthly rent, not a sale price"
            elif k == "sold" and not c.get("fails"):
                gap = facts.size_gap(subj, c)
                c["ai_pick"] = False
                c["ai_reason"] = ("in another school district (%s)" % ((c.get("school_district") or {}).get("name") or "not the subject's")) if c in other else (
                    "its size differs by %.0f%%; homes closer in size were found" % (gap * 100)) if gap is not None and gap > facts.SIZE_BAND else (
                    "in %s, across the line from the house in %s; enough homes alike sold on the house's own side" % (facts.quadrant(c.get("address")), subj["quadrant"])) if facts.other_side(subj, c) else "sold, but others are closer in size, age, distance or date"
            elif k == "sold" and reach[0] < radius and c.get("distance_mi") is not None and reach[0] < c["distance_mi"] <= radius and len(c.get("fails") or []) == 1:
                # A row house searched nearer: the home is inside the usual mile, and the only thing against it is the distance.
                c["ai_pick"], c["ai_reason"] = False, "%.2f miles away: enough homes alike sold within %g miles, so the search for this %s stopped there" % (c["distance_mi"], reach[0], "row house or townhouse")
    _listings(doc, subj, radius=reach[0], deeds=deeds, trouble=trouble)
    index = market_mod.zhvi_tier(geo.get("zip"), ((doc.get("market") or {}).get("zhvi") or {}).get("value"), _median([c.get("sale_price") for c in pool])) if kind == "sold" else None
    if doc.get("market") is not None:
        doc["market"]["zhvi_tier"] = index
    return {"pool": pool, "kind": kind, "trouble": trouble[:1], "turned": turned, "other_district": len(other), "qualified": len(rows), "candidates": len(doc["comps"]), "alike": got["alike"], "aged": got["aged"], "searched": asked,
            "radius_mi": reach[0], "months": reach[1], "nearer_first": bool(close), "quadrant": subj["quadrant"], "alike_on_its_side": got["alike_near"] if subj["quadrant"] else None, "asking_left_out": sum(1 for c in doc["comps"] if facts.price_kind(c) == "asking" and c.get("included") is not False) if kind == "sold" else 0}


def _listings(doc: Dict[str, Any], subj: Dict[str, Any], *, radius: float, deeds: bool, trouble: List[str]) -> None:
    """Homes like this one that are for sale, under contract or came off the
    market unsold, marked for the AI's review (``in_review``). They never enter
    the grid while there are sold homes."""
    geo = doc.get("geocode") or {}
    for c in doc.get("comps") or []:
        c.pop("in_review", None)
    if deeds and geo.get("lat") is not None:
        try:
            found = feeds.reapi_listings(geo["lat"], geo["lon"], subj, radius_mi=max(radius, 1.0), limit=12)
            known = {id(c) for c in doc["comps"]}
            merged = providers.dedupe(doc["comps"] + found, doc["subject"])
            fresh = {providers._house_key(c): c for c in found}
            for c in merged:
                new = fresh.get(providers._house_key(c))
                if id(c) in known and new is not None and facts.price_kind(c) == "asking":      # the same listing from two feeds: today's price, status and days on market
                    c["sale_price"], c["listing_price"] = new["sale_price"], new["listing_price"]
                    c["dom"] = new["dom"] if new["dom"] is not None else c.get("dom")
                    c["raw"] = dict(c.get("raw") or {}, **new["raw"])
            doc["comps"] = merged
            _not_itself(doc)
        except Exception as exc:
            logger.warning("homes for sale: %s", exc)
            trouble.append(str(exc)[:120])
    asking = [c for c in doc["comps"] if facts.price_kind(c) == "asking" and c.get("included") is not False]
    near = sorted([c for c in asking if facts.size_gap(subj, c) is None or facts.size_gap(subj, c) <= 0.30], key=lambda c: facts.unlikeness(subj, dict(c, sale_date=None)))[:40]
    _add_districts(doc, near)
    picked = facts.listings_alike(subj, near, district_id=(facts.district_of(doc) or {}).get("id"))
    if deeds:
        _read_evidence(picked[:5])            # price cuts and earlier attempts to sell
    for c in picked:
        c["in_review"] = True


def _median(values) -> Optional[float]:
    v = sorted(float(x) for x in values if x)
    return v[len(v) // 2] if v else None


def _not_itself(doc: Dict[str, Any]) -> None:
    """The subject found again among the comps is not a comp. Its own sale is
    given to the AI apart (facts.own_history)."""
    for c in doc.get("comps") or []:
        if c.get("source") != "manual" and c.get("included") is not False and facts.is_subject(c, doc):
            c["included"], c["note"] = False, ", ".join(x for x in [c.get("note"), "this is the subject house itself, so it is not a comp"] if x)


def _shortlist_and_verify(doc: Dict[str, Any], store: ArvStore, emit: Optional[Emit], say, partial, sources: set, *, radius: float, months: int) -> None:
    """Rules decide which comps may be used (sold homes, same school district
    first); Opus 5.5 chooses the best few of them from the deed and MLS
    evidence; HouseCanary then verifies only those few plus the subject
    (condition grade, living area, recorded sale). Every step is optional and
    failure-tolerant."""
    st = doc.get("settings") or {}
    subj = valued_subject(doc)
    if facts.quadrant_of(doc):
        subj = dict(subj, quadrant=facts.quadrant_of(doc))      # the house's side of the city, for the AI that chooses the comps
    size = int(st.get("shortlist_size") or cfg.SHORTLIST_SIZE)
    comps = doc.get("comps") or []
    doc.pop("search_used", None)
    for c in comps:  # a fresh run forgets the last run's picks
        c.pop("ai_pick", None)
        c.pop("ai_rank", None)
        c.pop("ai_reason", None)
    pool: List[Dict[str, Any]] = []
    label = "Analyst shortlist (%s)" % analyst.model_name().replace("Claude ", "")
    if st.get("use_shortlist", True) and comps:
        _phase(doc, emit, "shortlist", label, "running")
        try:
            got = _candidates(doc, size=size, radius=radius, months=months, say=say)
            pool, comps = got["pool"], doc["comps"]          # the search for homes alike may have added to the list
            partial("comps", comps)
            bits = ["searched %g mi / %d months; %d of similar size in the school district, %d of them of similar age" % (got["radius_mi"], got["months"], got["alike"], got["aged"])] if got["kind"] == "sold" else []
            if bits and got["nearer_first"]:
                bits.append("a row house or townhouse, so the nearest streets were searched first")
            if bits and got["quadrant"]:
                bits.append("%d of them in %s, the house's own side of the city" % (got["alike_on_its_side"], got["quadrant"]))
            if got["asking_left_out"]:
                bits.append("%d asking price(s) left out" % got["asking_left_out"])
            if got["turned"]:
                bits.append("%d listing(s) had since sold and count as sales" % got["turned"])
            if got["other_district"]:
                bits.append("%d in another school district left out" % got["other_district"])
            if got["trouble"]:
                bits.insert(0, "the search for similar homes did not run (%s), so the comps are thinner than they should be" % got["trouble"][0])
            if got["kind"] == "asking":
                bits.append("no sold home was found, so asking prices are used at a very low weight")
            extra = ("; " + "; ".join(bits)) if bits else ""
            if len(pool) > size:
                out = analyst.shortlist(subj, pool, size=size, emit=say, as_is=is_as_is(doc), district=facts.district_of(doc), market=doc.get("market"), pattern=facts.price_pattern(doc, subj))
                doc["shortlist"] = out
                doc["cost_usd"] = round(float(doc.get("cost_usd") or 0) + float((out.get("usage") or {}).get("total_cost_usd") or 0), 4)
                _phase(doc, emit, "shortlist", label, "done", "%d chosen from %d %s (%d qualified of %d)%s" % (
                    len(out["picks"]), len(pool), "sold homes" if got["kind"] == "sold" else "candidates", got["qualified"], got["candidates"], extra))
            else:
                for i, c in enumerate(pool):
                    c["ai_pick"], c["ai_rank"], c["ai_reason"] = True, i + 1, "one of the only %d qualifying %s" % (len(pool), "sales" if got["kind"] == "sold" else "asking prices; no sold home was found")
                doc["shortlist"] = {"picks": [{"comp_id": c["comp_id"], "rank": c["ai_rank"], "reason": c["ai_reason"], "address": c.get("address")} for c in pool], "rejected": [],
                                    "notes": "Only %d %s qualified, so all of them are used; there was no choice to make." % (len(pool), "sold home(s)" if got["kind"] == "sold" else "asking price(s) and no sold home"),
                                    "size": size, "candidates": len(pool)}
                _phase(doc, emit, "shortlist", label, "done", "only %d qualifying %s; all kept%s" % (len(pool), "sale(s)" if got["kind"] == "sold" else "asking price(s)", extra))
            doc["shortlist"]["evidence"] = {k: got[k] for k in ("kind", "turned", "other_district", "asking_left_out", "alike", "aged", "radius_mi", "months", "trouble", "nearer_first", "quadrant", "alike_on_its_side")}
        except Exception as exc:
            logger.warning("shortlist: %s", exc)
            _phase(doc, emit, "shortlist", label, "failed", str(exc)[:160])
        partial("shortlist", doc.get("shortlist"))
        partial("geocode", doc.get("geocode"))
    else:
        _phase(doc, emit, "shortlist", label, "skipped", "switched off")
    picks = [c for c in comps if c.get("ai_pick")] or pool[:size]
    hlabel = "HouseCanary: condition grade and verified facts"
    if st.get("use_housecanary") and cfg.HOUSECANARY_API_KEY and cfg.HOUSECANARY_API_SECRET and picks:
        _phase(doc, emit, "housecanary", hlabel, "running")
        try:
            subject_addr = (doc.get("geocode") or {}).get("formatted") or doc["subject"].get("address")
            addrs = [subject_addr] + [c.get("address") for c in picks if c.get("address")]
            res = feeds.hc_enrich(addrs)
            by = res["by_address"]
            changed = {}
            for c in picks:
                hc = by.get(c.get("address"))
                if hc:
                    ch = feeds.apply_hc_to_comp(c, hc)
                    if ch:
                        changed[c.get("address")] = ch
            sub_hc = by.get(subject_addr)
            if sub_hc and sub_hc.get("match"):
                hc_facts = {k: sub_hc.get(k) for k in ("property_type", "beds", "baths", "sqft", "lot_sqft", "year_built", "stories", "garage_spaces", "basement", "pool", "sqft_below")}
                before_fill = set(doc["subject"].get("filled_from_records") or [])
                doc["subject"] = merge_records(doc["subject"], hc_facts)
                doc["subject"]["filled_from_records"] = sorted(before_fill | set(doc["subject"].get("filled_from_records") or []))
                if doc["subject"].get("condition_current") is None and sub_hc.get("condition"):
                    doc["subject"]["condition_current"] = sub_hc["condition"]
                    fs = dict(doc["subject"].get("fact_sources") or {})
                    fs["condition_current"] = "HouseCanary condition grade"
                    doc["subject"]["fact_sources"] = fs
            doc["housecanary"] = {"subject": sub_hc, "comps": {c["comp_id"]: c.get("hc") for c in picks if c.get("hc")}, "changed": changed, "errors": res.get("errors"),
                                  "cost_usd": res.get("cost_usd"), "billed_properties": res.get("billed_properties"), "at": datetime.now(timezone.utc).isoformat()}
            doc["data_cost_usd"] = round(float(doc.get("data_cost_usd") or 0) + float(res.get("cost_usd") or 0), 2)
            sources.add("housecanary")
            graded = sum(1 for c in picks if c.get("condition_source") == "housecanary" or c.get("condition_hc"))
            detail = "%d of %d comps graded%s; subject %s; $%.2f" % (graded, len(picks), (", subject %s" % sub_hc["condition"]) if sub_hc and sub_hc.get("condition") else "",
                                                                   "matched" if sub_hc and sub_hc.get("match") else "not matched", float(res.get("cost_usd") or 0))
            if res.get("errors"):
                detail += "; " + "; ".join(res["errors"][:2])
            _phase(doc, emit, "housecanary", hlabel, "done", detail)
        except Exception as exc:
            logger.warning("housecanary: %s", exc)
            _phase(doc, emit, "housecanary", hlabel, "failed", str(exc)[:160])
        partial("subject", doc["subject"])
        partial("housecanary", doc.get("housecanary"))
    elif picks:
        _phase(doc, emit, "housecanary", hlabel, "skipped", "no HouseCanary credentials" if not cfg.HOUSECANARY_API_KEY else "switched off")
    partial("comps", comps)
    store.save(doc)


def run(doc: Dict[str, Any], store: ArvStore, emit: Optional[Emit] = None, *, stages: Optional[List[str]] = None) -> Dict[str, Any]:
    """Run every stage (or only ``stages``: any of geocode, records, market,
    comps, analyst). Saves after each stage so a crash mid-way leaves the
    pieces that landed."""
    if land.is_land(doc):          # a vacant lot runs its own stages (2026-12-23)
        return land.run(doc, store, emit, stages=stages)
    stages = stages or ["geocode", "records", "market", "comps", "analyst"]
    st = doc.get("settings") or {}
    doc["status"] = "running"
    doc["error"] = None
    sources = set(doc.get("data_sources") or [])

    def say(text: str):
        if emit:
            emit("status", {"text": text})

    def partial(key: str, value: Any):
        if emit:
            emit("partial", {"key": key, "value": value})

    try:
        # ---------------------------------------------------------- geocode
        if "geocode" in stages or not doc.get("geocode"):
            _phase(doc, emit, "geocode", "Locate the address", "running")
            try:
                geo = geocode(doc["subject"].get("address") or "")
            except GeocodeError as exc:
                _phase(doc, emit, "geocode", "Locate the address", "failed", str(exc))
                raise
            doc["geocode"] = geo
            doc["subject"]["lat"], doc["subject"]["lon"] = geo["lat"], geo["lon"]
            sources.add(geo["provider"])
            _phase(doc, emit, "geocode", "Locate the address", "done", "%s (%s, tract %s)" % (geo["formatted"], geo["provider"], geo.get("tract") or "n/a"))
            partial("geocode", geo)
            store.save(doc)

        # ---------------------------------------------------------- records
        if "records" in stages:
            if st.get("use_rentcast") and cfg.RENTCAST_API_KEY:
                _phase(doc, emit, "records", "Public records (RentCast)", "running")
                try:
                    rec = providers.rentcast_record(doc["geocode"]["formatted"])
                    doc["records"] = rec
                    doc["subject"] = merge_records(doc["subject"], rec)
                    if rec:
                        sources.add("rentcast")
                        _phase(doc, emit, "records", "Public records (RentCast)", "done",
                               "%s · filled %s" % (rec.get("formatted_address"), ", ".join(doc["subject"].get("filled_from_records") or []) or "nothing new"))
                    else:
                        _phase(doc, emit, "records", "Public records (RentCast)", "done", "no record for this address")
                except Exception as exc:
                    logger.warning("rentcast record: %s", exc)
                    _phase(doc, emit, "records", "Public records (RentCast)", "failed", str(exc)[:160])
                partial("subject", doc["subject"])
                partial("records", doc.get("records"))
            else:
                _phase(doc, emit, "records", "Public records", "skipped", "no RentCast key — using what was entered")
            if st.get("use_reapi") and cfg.REALESTATEAPI_KEY:
                label = "Property file (RealEstateAPI): deeds, mortgages, MLS history"
                _phase(doc, emit, "profile", label, "running")
                try:
                    prof = feeds.reapi_profile(doc["geocode"]["formatted"])
                    doc["profile"] = prof
                    if prof:
                        doc["subject"] = merge_records(doc["subject"], prof.get("facts") or {})
                        if not doc.get("records"):
                            ls = prof.get("last_sale") or {}
                            tax = prof.get("tax") or {}
                            doc["records"] = {"source": "realestateapi", "formatted_address": prof.get("address"), "last_sale_price": ls.get("price"), "last_sale_date": ls.get("date"),
                                              "tax_annual": tax.get("annual"), "tax_year": tax.get("year"), "assessed_value": tax.get("assessed_value"),
                                              "zoning": (prof.get("facts") or {}).get("zoning")}
                        sources.add("realestateapi")
                        m = prof.get("mortgages") or []
                        first = (" ($%s %s)" % (format(int(m[0]["amount"]), ","), m[0].get("lender") or "")) if m and m[0].get("amount") else ""
                        _phase(doc, emit, "profile", label, "done", "%d deed event(s), %d open mortgage(s)%s, MLS %s; filled %s" % (
                            len(prof.get("sale_history") or []), len(m), first, (prof.get("mls") or {}).get("status") or "none",
                            ", ".join(doc["subject"].get("filled_from_records") or []) or "nothing new"))
                    else:
                        _phase(doc, emit, "profile", label, "done", "no record for this address")
                except Exception as exc:
                    logger.warning("reapi profile: %s", exc)
                    _phase(doc, emit, "profile", label, "failed", str(exc)[:160])
                partial("subject", doc["subject"])
                partial("records", doc.get("records"))
                partial("profile", doc.get("profile"))
            # One size above grade and the kind of house, settled before any home is searched for or compared (2026-12-18).
            settled = facts.settle_size(doc)
            doc["subject"]["house_kind"] = facts.kind_of(doc)
            if settled:
                _phase(doc, emit, "size", "Size above grade", "done", settled["why"])
                partial("subject", doc["subject"])
            store.save(doc)

        # ----------------------------------------------------------- market
        if "market" in stages:
            _phase(doc, emit, "market", "Market context (FRED, Zillow, FEMA, Census)", "running")
            got = []

            def on_market(k, v):
                if v is not None:
                    got.append(k)
                partial("market_" + k, v)
            doc["market"] = market_mod.gather(doc["geocode"], emit=on_market)
            sources.update({"mortgage": "fred", "zhvi": "zillow_zhvi", "flood": "fema_nfhl", "acs": "census_acs"}[k] for k in got)
            _phase(doc, emit, "market", "Market context (FRED, Zillow, FEMA, Census)", "done",
                   ", ".join(got) + ("; gaps: " + "; ".join(doc["market"].get("gaps") or []) if doc["market"].get("gaps") else ""))
            partial("market", doc["market"])
            store.save(doc)

        # ------------------------------------------------------------ comps
        if "comps" in stages:
            keep = [c for c in (doc.get("comps") or []) if c.get("source") == "manual"]
            found: List[Dict[str, Any]] = []
            radius, months = float(st.get("radius_mi") or cfg.COMP_RADIUS_MILES), int(st.get("months") or cfg.COMP_MONTHS)
            if st.get("use_rentcast") and cfg.RENTCAST_API_KEY:
                _phase(doc, emit, "avm", "RentCast value and comparables", "running")
                try:
                    avm = providers.rentcast_avm(doc["geocode"]["formatted"], valued_subject(doc), radius_mi=radius, months=months, comp_count=int(st.get("target") or 6) * 3)
                    if avm:
                        found.extend(avm.pop("comps"))
                        doc["avm"] = avm
                        sources.add("rentcast")
                        _phase(doc, emit, "avm", "RentCast value and comparables", "done",
                               ("AVM $%s (%s comparables)" % (format(int(avm["value"]), ","), len(found))) if avm.get("value") else ("%s comparables; %s" % (len(found), avm.get("note") or "no value")))
                    else:
                        _phase(doc, emit, "avm", "RentCast value and comparables", "done", "no estimate returned")
                except Exception as exc:
                    logger.warning("rentcast avm: %s", exc)
                    _phase(doc, emit, "avm", "RentCast value and comparables", "failed", str(exc)[:160])
                partial("avm", doc.get("avm"))
            else:
                _phase(doc, emit, "avm", "RentCast value and comparables", "skipped", "no RentCast key")
            if st.get("use_reapi") and cfg.REALESTATEAPI_KEY:
                _phase(doc, emit, "reapi", "Recorded sales nearby (RealEstateAPI)", "running")
                try:
                    rs = feeds.reapi_comps(doc["geocode"]["formatted"], doc["subject"], radius_mi=radius, months=months, max_results=30)
                    found.extend(rs["comps"])
                    doc["reapi_comps"] = {"found": len(rs["comps"]), "set_aside": rs["set_aside"], "avm": rs.get("avm"), "warning": rs.get("warning"), "returned": rs.get("returned")}
                    if rs.get("avm") and not doc.get("avm"):
                        doc["avm"] = dict(rs["avm"], as_of=datetime.now(timezone.utc).date().isoformat(), note="RealEstateAPI model value for the property as it stands (not as repaired).")
                    sources.add("realestateapi")
                    _phase(doc, emit, "reapi", "Recorded sales nearby (RealEstateAPI)", "done",
                           "%d recorded sale(s) within %.1f mi / %d months; %d transfer(s) set aside (no market price)" % (len(rs["comps"]), radius, months, len(rs["set_aside"])))
                except Exception as exc:
                    logger.warning("reapi comps: %s", exc)
                    _phase(doc, emit, "reapi", "Recorded sales nearby (RealEstateAPI)", "failed", str(exc)[:160])
            if st.get("use_web_search", True):
                _phase(doc, emit, "web", "AI web search for recent sales", "running")
                try:
                    web = analyst.discover_comps(valued_subject(doc), doc["geocode"], radius_mi=radius, months=months, emit=say,
                                                 max_searches=int(st.get("web_searches") or 10), as_is=is_as_is(doc), district=facts.district_of(doc))
                    doc["web_search"] = {"notes": web.get("notes"), "subject_facts_seen": web.get("subject_facts_seen"), "searches": web.get("searches"), "usage": web.get("usage"), "found": len(web.get("comps") or [])}
                    doc["cost_usd"] = round(float(doc.get("cost_usd") or 0) + float((web.get("usage") or {}).get("total_cost_usd") or 0), 4)
                    analyst._geocode_comps(web["comps"], doc["subject"], emit=say)
                    found.extend(web["comps"])
                    sources.add("web_search")
                    _phase(doc, emit, "web", "AI web search for recent sales", "done", "%d sale(s) reported after %d searches" % (len(web["comps"]), web.get("searches") or 0))
                except Exception as exc:
                    logger.warning("web comps: %s", exc)
                    doc["web_search"] = {"notes": "failed: %s" % str(exc)[:200], "searches": 0, "found": 0}
                    _phase(doc, emit, "web", "AI web search for recent sales", "failed", str(exc)[:160])
            else:
                _phase(doc, emit, "web", "AI web search for recent sales", "skipped", "switched off")
            doc["comps"] = providers.dedupe(keep + found, doc["subject"])
            doc["comps_for"] = {"at": datetime.now(timezone.utc).isoformat(), "house": {k: doc["subject"].get(k) for k in steady.HOUSE}}      # the house these comps were collected for
            _not_itself(doc)
            partial("comps", doc["comps"])
            store.save(doc)
            _shortlist_and_verify(doc, store, emit, say, partial, sources, radius=radius, months=months)
        elif "shortlist" in stages:
            # Re-pick from the comps already on file (no new search): the analyst shortlist and HouseCanary again.
            radius, months = float(st.get("radius_mi") or cfg.COMP_RADIUS_MILES), int(st.get("months") or cfg.COMP_MONTHS)
            _shortlist_and_verify(doc, store, emit, say, partial, sources, radius=radius, months=months)

        # ---------------------------------------------------------- compute
        as_is = is_as_is(doc)
        clabel = "Score, adjust, reconcile" if as_is else "Score, adjust, reconcile, underwrite"
        _phase(doc, emit, "compute", clabel, "running")
        reviewing = "analyst" in stages and st.get("run_analyst", True)
        # The analyst reviews the engine's math, so while a review is about to
        # run the file is underwritten on the engine; its opinion takes over below.
        recompute(doc, basis="engine" if reviewing else None)
        v = doc["valuation"]
        # While the AI's review is still to come no dollar figure goes to the screen: the value appears once, when it is final (2026-12-23).
        _phase(doc, emit, "compute", clabel, "done",
               ("The sold homes are lined up for the AI's review" if reviewing and v.get("arv") else
                "%s $%s (%s - %s), %s" % ("As-is value" if as_is else "ARV", format(int(v["arv"]), ","), format(int(v["arv_low"]), ","), format(int(v["arv_high"]), ","), v["confidence"]["label"])) if v.get("arv") else v.get("reconciliation", {}).get("error", "no value"))
        partial("valuation", v)
        partial("arv", doc["arv"])
        if as_is:
            partial("as_is", doc["as_is"])
        partial("rehab_budget", doc["rehab_budget"])
        partial("underwriting", doc["underwriting"])
        store.save(doc)

        # ---------------------------------------------------------- analyst
        if reviewing:
            _phase(doc, emit, "analyst", "AI review", "running")
            try:
                # The school district of every comp the AI reads. A file made before this was added gets it here.
                _add_districts(doc, [c for c in doc.get("comps") or [] if c.get("selected") or not c.get("fails")])
                partial("geocode", doc.get("geocode"))
                partial("comps", doc.get("comps"))
                an = analyst.analyze(doc, emit=say)
                an["at"] = datetime.now(timezone.utc).isoformat()
                doc["analysis"] = an
                steady.remember(doc, stages=stages)
                # What more work would add, priced one upgrade at a time: a small question after the review, which never fails it.
                if not as_is:
                    try:
                        priced = analyst.price_upgrades(doc)
                        if priced:
                            an["upgrades"] = priced["upgrades"]
                            doc["cost_usd"] = round(float(doc.get("cost_usd") or 0) + float((priced.get("usage") or {}).get("total_cost_usd") or 0), 4)
                    except Exception:
                        logger.exception("pricing the upgrades")
                else:
                    # An as-is file: what it is worth if it is not in the condition the file states. Also asked after the review.
                    try:
                        priced = analyst.price_conditions(doc)
                        if priced:
                            an["if_condition"] = priced["conditions"]
                            doc["cost_usd"] = round(float(doc.get("cost_usd") or 0) + float((priced.get("usage") or {}).get("total_cost_usd") or 0), 4)
                    except Exception:
                        logger.exception("pricing the other conditions")
                doc["cost_usd"] = round(float(doc.get("cost_usd") or 0) + float((an.get("usage") or {}).get("total_cost_usd") or 0), 4)
                _phase(doc, emit, "analyst", "AI review", "done", an.get("headline", "")[:200])
                partial("analysis", an)
                # The analyst's ARV is the file's ARV: max offer, profit and the
                # lender checks are re-run on it.
                recompute(doc)
                partial("arv", doc["arv"])
                partial("underwriting", doc["underwriting"])
                if as_is:
                    partial("as_is", doc["as_is"])
            except Exception as exc:
                logger.exception("arv analyst failed")
                doc["analysis_error"] = str(exc)[:300]
                _phase(doc, emit, "analyst", "AI review", "failed", str(exc)[:200])
                if doc.get("analysis"):  # an earlier review is still the file's ARV
                    recompute(doc)
                    partial("arv", doc["arv"])
                    partial("underwriting", doc["underwriting"])
                    if as_is:
                        partial("as_is", doc["as_is"])
        doc["status"] = "done"
    except Exception as exc:
        doc["status"] = "failed"
        doc["error"] = ("%s: %s" % (type(exc).__name__, exc))[:400]
        raise
    finally:
        doc["data_sources"] = sorted(sources)
        store.save(doc)
    return doc
