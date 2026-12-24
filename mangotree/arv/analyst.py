"""Claude Opus 5.5 (effort high) on the valuation file.

Three jobs, all judgement, none arithmetic:

  discover_comps   with web search, find recently sold comparable homes near
                   the subject on public listing pages and report them in a
                   fixed shape with the page each came from
  analyze          read the whole file — subject, market, comps with every
                   adjustment line, the reconciled value, the rehab budget and
                   the deal math — and return a structured opinion: its own
                   ARV and range, what it would keep, drop or re-adjust and
                   why, the risks, the questions whose answers would move the
                   number, and a view on the maximum offer
  chat             answer a follow-up about this file, streamed

The structured calls use a tool schema (``_structured``), never hand-written
JSON. The model id and effort come from ``config``. Documents attached to the
file (``documents.py``) are read once at upload and their digests go to the
model with everything else.

The AI's value is the number RKB uses, so since 2026-12-18 it works to fixed
rules (``RULES``): sold homes only, the same school district, above and below
grade apart, full and half baths apart, and the ZIP's market direction. The
facts for them come from ``facts.py``, and its own grid is checked in code; a
review that breaks a rule is sent back once with what is wrong.
"""
from __future__ import annotations

import json
import threading
from typing import Any, Callable, Dict, List, Optional

import anthropic

from mangotree.config.settings import SETTINGS
from mangotree.core.logging import logger
from mangotree.core.usage import METER

from . import config as cfg
from . import documents as documents_mod
from . import facts
from . import steady
from .providers import new_comp

_CLIENT: Optional[anthropic.Anthropic] = None
_LOCK = threading.Lock()
#: Flipped off after the API rejects the fallbacks parameter once.
_FALLBACKS_OK = [cfg.ARV_FALLBACKS]


def client() -> anthropic.Anthropic:
    global _CLIENT
    with _LOCK:
        if _CLIENT is None:
            _CLIENT = anthropic.Anthropic(api_key=SETTINGS.anthropic_api_key, max_retries=3, timeout=600.0)
        return _CLIENT


def model_name() -> str:
    """claude-opus-5-6 -> Claude Opus 5.6, for the progress lines."""
    parts = str(cfg.ARV_MODEL).split("-")
    return " ".join(w.capitalize() for w in parts[:2]) + (" " + ".".join(x for x in parts[2:4] if x.isdigit()) if len(parts) > 2 else "")


def model_kwargs() -> Dict[str, Any]:
    # Opus 5.5: thinking is always on; effort is the only depth control, and the
    # model's default is medium, so it is set explicitly (admin ask: high).
    return {"output_config": {"effort": cfg.ARV_EFFORT}, "thinking": {"type": "adaptive"}}


SYSTEM = """You are the chief valuation analyst for RKB Consulting Group, a renovation lender in the United States. You review After Repair Value (ARV) files the way a senior residential appraiser reviews a Form 1004 / URAR sales-comparison grid, and the way a hard-money underwriter reads a flip: skeptically, with numbers, and in plain English.

Standards you hold the file to
- Sales comparison approach, subject valued AS REPAIRED (UAD condition C2 unless the file says the renovation is lighter, then C3). Comps that were themselves renovated resales are the best evidence of ARV; tired C4-C5 sales need a condition adjustment and are weaker evidence.
- Time / market-conditions adjustments are mandatory (Fannie Mae, since March 2025): each sale is walked forward from its sale date with the ZIP home-value index in the file. Say if the index looks wrong for this street.
- Adjustments must reflect the market, not rules of thumb. The 15% net / 25% gross lines are a heuristic, not a rule, but a comp above them is less comparable and deserves less weight.
- Bracketing: the subject should sit inside the comps' range of size, age and adjusted value. Extrapolation outside the range must be called out.
- The engine in this file is a plain calculator, kept for reference. It takes the same sold homes, applies fixed rates (a set amount per square foot, bath, bedroom and garage space, a flat percentage per condition grade and per year of age), moves each sale to today with the ZIP price index, and averages the results. It does not see where the market is heading over the months the house will be held, homes standing unsold, photos and documents, whether a comp was a renovated resale or a tired sale, or this house's own sale and listing history. You are the appraiser: which comps carry weight, the adjustments and the value are yours. Use the engine's lines only to check that you have not missed an adjustment; do not move your value toward its figure, and do not mention the engine in the headline. Judge as well whether the rehab scope matches the condition described, and what the person has not told you that would move the number.
- Never invent a sale. If you doubt a comp, say what would verify it (listing page, MLS, county record).
- Dollar figures rounded to the nearest $1,000 in prose; ranges as low-high.
- Documents in the file (inspection, appraisal, contractor bid, listing, photos, title, tax) are evidence that outranks assumptions: a measured living area beats a typed one, a bid beats a tier estimate, an inspector's finding changes the scope. Cite the document by name when you lean on it, and say when two documents or a document and the person disagree.
- The subject is valued with its AS-REPAIRED room count and living area when the plan adds a bedroom, a bath or square footage (beds_after, baths_after, sqft_after); say so when that drives the number.
- Give an AS-IS value as well (as_is_opinion, as_is_low, as_is_high, as_is_basis): what the house would sell for today, in its current condition (condition_current, before any work), to an investor or an as-is buyer. It is a separate number from the ARV and never changes the ARV. Build it from the same comps adjusted down to the current condition, any as-is, shell or distressed sales in the file, the subject's own last sale and listing history, the price under contract, the AVM, and any as-is appraisal among the documents; say in as_is_basis which of these you leaned on. The as-is value is the house as it stands today: it does not depend on the plan or on the budget, and it does not change when only they change.
- A bigger rehab budget does not raise the ARV by itself: the ARV follows the finished house (its condition after the work, its rooms and its area). When the budget and the finished condition do not match, say so in rehab_read; do not move the value for it.
- rates: state once what buyers here pay, in dollars, for one more full bath, one more half bath, one more bedroom, one more square foot above grade, one more finished square foot below grade, one more garage space, and one step of finished condition better and one step worse than the plan (for a C3 plan: C2 and C4). Give each its reason from the sold homes. Your grid uses these same rates.

Write for the CEO who will decide whether to fund. Every sentence carries a number or a decision. The single most important caveat comes first."""

#: What the extra facts in the file are and how to read them (2026-12-18). They are
#: facts for the analyst's own judgement, not weights or deductions to apply: a
#: version that forced those came out further from the real sale prices.
RULES = """

YOU ARE THE APPRAISER ON THIS FILE. RKB puts its own money into a house on the number you sign. Too high and the money is lost; too low and a good deal is turned away. Work as a careful licensed appraiser works: look at the house from every side, go through the whole checklist, follow up anything that does not fit (a date, a size, a price, a day count), and never pass over something in the file that could change the number. When you notice a doubt that argues for a lower value, act on it in the number; do not only mention it. If the file does not say something important, say that it is missing and what it could cost.

THE FACTS IN THIS FILE AND HOW TO READ THEM. Use your own judgement: pick the few strongest pieces of evidence, weigh them as you see fit, and aim at the price this house would really close at.
- Sold homes are the evidence of value. homes_for_sale are asking prices, given for information: they show what a buyer could choose instead and which prices are standing unsold (days on market, price cuts, taken off unsold). They are never comps while there are sold homes. Read them with sold_homes_got_this_pct_of_the_asking_price: where homes close at or above asking, a listing or a contract at a price is not a ceiling; where they close well below, or sit for months, it is. A buyer picks between this house and those, so when TWO OR MORE homes like it stand unsold for LESS than your number, your number is too high: go below them, unless the file shows those homes are in worse condition than this house, or proves this house is better. A home whose condition is not stated is not worse for that: it counts as the same. days_on_market counts from the first listing; days_shown_by_the_feed, when given, is a count that a relisting reset.
- A purchase made before a renovation is the price of the house before the work, not of the house today. When the file states the house is renovated (C1 or C2) and its own earlier sale, moved to today's market, stands 20% or more below the sold homes in your grid, it was bought before the work: leave it out of the grid or give it 5% at most, and name it only as the pre-renovation price.
- own_history is this house's own past market sales with the price moved to today's market. It is the same house on the same street, so it is among the strongest evidence there is unless work was done on it since; the older the sale, the less it weighs (one ten years old is a check, not an anchor). this_house_for_sale, when given, is its own listing, not for setting the value as the asking price less a percentage. But a house that has stood unsold longer than homes here usually take is worth less than its asking price, and the longer it stands the further below.
- School district: same_school_district says whether a comp is in the subject's district. Buyers pay for the district, so prefer comps in it; use one from outside only when it is plainly the better match, and say so.
- Size: above_grade_sqft and below_grade_finished_sqft are separate; a finished basement is worth much less per foot than space above grade, and the two are never added together. Each extra foot is worth less than the last, so a very large house is worth far less per foot than a small one. price_pattern shows what homes of this size and age have sold for per foot here.
- Kind of house: kind_of_house says detached or attached (a townhouse, a row house, a twin). On the same street these sell to different buyers at different prices, and the county calls both "single family". Put the weight on sold homes with same_kind_as_the_house true; one of the other kind carries weight only when fewer than three of the house's own kind sold, at a low weight, and you say so.
- Land: lot_against_the_house_pct is how much larger (+) or smaller (-) a comp's lot is than the house's. For a detached house, a lot 25% or more apart is adjusted for in other_adjustment and named in "why". land gives the house's lot beside the typical lot of the sold homes and what the assessor puts on a square foot of land here: that rate is a floor for the adjustment, and a lot that could be split or rebuilt on is worth more again. An attached house is not adjusted for its lot.
- size_settled, when given, says which recorded figure is the area above grade and why. Value the house on above_grade_sqft; never on a figure that includes the basement.
- Baths: full and half baths are counted separately. "baths_half_known": false means the feed gave full baths only.
- Market: market_direction is the ZIP's trend, and price_at_todays_market on each comp is its price moved by the index from the month it sold. In a falling market an earlier sale comes DOWN (sold for $100,000, market down 5% since: it counts as about $95,000), never up. The index follows typical homes; for a house far above or below typical, judge the pace yourself.
- property_record.foreclosure_notices come with their dates. One recorded before the present owner bought was the last owner's trouble and is over; only one recorded since, or still active, is a problem of this house today.
- fact_conflicts lists where the file and the public records disagree. Documents and photos settle it; otherwise value the house as the file states it, say what changes if the record is right, and ask. HouseCanary grades many large, expensive houses C6 whatever their state.
- rare_house says when few sold homes are like this one. Then give a wider range, lean on the house's own past sales, and say plainly that photos, an inspection or a local broker's opinion are needed before money goes in.
- previous_review, when given, is your own earlier review of this same file, with what the person changed since. Start from it. Change the value only for what changed, or for a fact in the file that you name in change_since_previous. When the house gained a bath, a bedroom, area or a better finished condition and nothing was taken away, the value cannot be lower than before. The as-is value is the house as it stands today and does not change when only the plan or the budget changed."""

#: How the review shows its work.
RULES_REVIEW = """
- Show your own grid: in "grid" one line for each comp you put weight on, with the dollars you would add to its sale price for time, above-grade area, below-grade area, full baths, half baths, condition, age and everything else, the adjusted price, and its weight (weights add to 100). The house's own earlier sale may be a line too, comp_id "own_sale". The weights and adjustments are yours to judge. Your opinion follows from the grid and from the other evidence you name; when it differs from the grid, say why in the summary. The engine's grid in the file is a reference, not your answer.
- listing_review: in two or three sentences, what the homes for sale show about your number; and, only when your number stands above TWO OR MORE unsold homes like this one, what the file shows is worse about their condition or proves is better about this house ("their condition is not stated" is not an answer).
- checked: go through every point of the checklist, one line each: what you found and whether it raises, lowers or does not change the value. Nothing is skipped; "the file does not say" is an answer, with what it could cost.
- confidence: high = several closely matching recent sales that agree, and the condition is shown by documents; good = three or more matching sales that agree within about 10% and nothing important unsettled; moderate = three or more matching sales, with an open question that could move the value; low = fewer than three usable sales, or the evidence points to clearly different values; very_low = only asking prices, or it is not clear what is being valued. An unproven condition alone does not make it low when the sales agree."""

_GRID_SCHEMA = {"type": "array", "description": "Your own sales comparison: one line per comp you put weight on. Every adjustment is the signed dollar amount you add to that comp's sale price to make it equal to the subject; 0 when none.",
    "items": {"type": "object", "properties": {
        "comp_id": {"type": "string", "description": "Copied exactly; \"own_sale\" for this house's own earlier sale."},
        "time_adjustment": {"type": "number", "description": "To today's market, from market_change_since_sale_pct. Zero or negative in a falling market."},
        "above_grade_adjustment": {"type": "number"}, "below_grade_adjustment": {"type": "number", "description": "Finished and unfinished area below grade."},
        "full_bath_adjustment": {"type": "number"}, "half_bath_adjustment": {"type": "number"}, "condition_adjustment": {"type": "number"},
        "age_adjustment": {"type": "number", "description": "Age, style and systems: negative for a comp newer than the subject."},
        "other_adjustment": {"type": "number", "description": "Lot, garage, beds, location, school district, seller credits, together."},
        "adjusted_price": {"type": "number", "description": "The sale price plus all the adjustments."},
        "weight_pct": {"type": "number", "description": "Weights across the grid add to 100."},
        "why": {"type": "string", "description": "One short sentence: why this weight, and the largest adjustment."}},
        "required": ["comp_id", "time_adjustment", "above_grade_adjustment", "below_grade_adjustment", "full_bath_adjustment", "half_bath_adjustment", "condition_adjustment", "age_adjustment", "other_adjustment", "adjusted_price", "weight_pct", "why"]}}
_LISTING_REVIEW = {"type": "object", "description": "What the homes for sale say about your number.", "properties": {
    "homes_reviewed": {"type": "integer"}, "what_they_show": {"type": "string", "description": "Two or three sentences with addresses, prices and days on market: which prices are standing unsold, which were accepted, and whether that fits your number."}, "why_this_house_is_worth_more_than_the_unsold_ones": {"type": "string", "description": "Only when your value is above TWO OR MORE similar homes standing unsold: what the file SHOWS is worse about their condition, or PROVES is better about this house. A condition that is not stated is not worse. Leave out otherwise."}}, "required": ["homes_reviewed", "what_they_show"]}
_CHECKED = {"type": "array", "description": "The appraiser's checklist, every point answered: " + "; ".join("%s = %s" % kv for kv in facts.CHECKLIST.items()),
    "items": {"type": "object", "properties": {"item": {"type": "string", "enum": list(facts.CHECKLIST)}, "finding": {"type": "string", "description": "One sentence with the number, address or date that matters."},
                                               "effect": {"type": "string", "enum": ["raises", "lowers", "none", "unknown"]}}, "required": ["item", "finding", "effect"]}}
_MARKET_EFFECT = {"type": "string", "description": "One or two sentences for the CEO: is this ZIP falling, flat or rising, by how much, and what that did to this value in dollars."}
_DISTRICT_NOTE = {"type": "string", "description": "One sentence: the subject's school district, and whether every comp you weighted is in it."}

#: What buyers here pay for one more of each thing (2026-12-22). The what-if on the screen and the worth of extra work are worked out from these, so a change to the plan
#: moves the value by the same dollars every time.
_RATES_SCHEMA = {"type": "array", "description": "What buyers in this area pay, in dollars, for one more of each feature. One line per feature, every feature given. Your grid uses these same rates.",
    "items": {"type": "object", "properties": {
        "feature": {"type": "string", "enum": list(steady.RATE_FEATURES)},
        "amount": {"type": "number", "description": "Dollars added to the value for one more (for condition_one_step_worse: the dollars taken off, as a positive number)."},
        "why": {"type": "string", "description": "One short sentence: which sold homes show it."}}, "required": ["feature", "amount", "why"]}}
_UPGRADES_SCHEMA = {"type": "array", "description": "Each addition to the plan priced on its own, as the dollars buyers here would add to YOUR after repair value. One line per upgrade, every upgrade given.",
    "items": {"type": "object", "properties": {
        "upgrade": {"type": "string", "enum": list(steady.UPGRADES)},
        "adds_low": {"type": "number", "description": "The least it adds, USD. 0 when buyers here do not pay for it."},
        "adds_high": {"type": "number", "description": "The most it adds, USD. Equal to adds_low when you are sure."},
        "why": {"type": "string", "description": "One short sentence: which sold homes show it, or why it adds nothing here."}}, "required": ["upgrade", "adds_low", "adds_high", "why"]}}
_CHANGE_SINCE = {"type": "string", "description": "Only when previous_review is in the file. One sentence: what moved the value since your previous review, naming the change the person made or the fact you had missed; \"No change\" when the value is the same."}

_ANALYSIS_SCHEMA = {
    "type": "object",
    "properties": {
        "grid": _GRID_SCHEMA, "listing_review": _LISTING_REVIEW, "checked": _CHECKED,
        "headline": {"type": "string", "description": "One sentence: the ARV opinion and the biggest caveat. The engine is not mentioned."},
        "change_since_previous": _CHANGE_SINCE,
        "rates": _RATES_SCHEMA,
        "arv_opinion": {"type": "number", "description": "Your point opinion of value as repaired, USD."},
        "arv_low": {"type": "number"}, "arv_high": {"type": "number"},
        "as_is_opinion": {"type": "number", "description": "Your point opinion of the house's value TODAY, in its current condition before any work, USD. Separate from the ARV."},
        "as_is_low": {"type": "number"}, "as_is_high": {"type": "number"},
        "as_is_basis": {"type": "string", "description": "One or two sentences: what the as-is number rests on (comps adjusted to current condition, as-is sales, last sale, contract price, AVM, as-is appraisal). It does not depend on the plan or the budget."},
        "confidence": {"type": "string", "enum": ["high", "good", "moderate", "low", "very_low"]},
        "confidence_reason": {"type": "string"},
        "summary_points": {"type": "array", "minItems": 3, "maxItems": 7, "items": {"type": "string"},
                           "description": "The review as 3-7 bullets a CEO reads in twenty seconds. Each one sentence, at most 24 words, with a number or a named comp or document. Order: value, comps, condition and rehab, market, deal."},
        "summary": {"type": "string", "description": "The fuller reasoning behind the bullets, two to four short paragraphs (markdown allowed). Read only by someone who wants the detail."},
        "value_drivers": {"type": "array", "maxItems": 6, "description": "What would move the ARV most, each as a signed dollar effect on the point value, largest first.",
                          "items": {"type": "object", "properties": {"factor": {"type": "string", "description": "Short label, e.g. 'Comp 3 is a listing, not a sale'."}, "impact_usd": {"type": "number", "description": "Signed: negative lowers the ARV."}, "why": {"type": "string"}},
                                    "required": ["factor", "impact_usd", "why"]}},
        "verdict": {"type": "string", "enum": ["fund", "fund_with_conditions", "renegotiate", "pass"], "description": "Your lending verdict at the purchase price in the file (or the recommended MAO if none)."},
        "verdict_reason": {"type": "string", "description": "One sentence."},
        "comp_notes": {"type": "array", "items": {"type": "object", "properties": {
            "comp_id": {"type": "string"}, "verdict": {"type": "string", "enum": ["keep", "drop", "caution", "add"]},
            "note": {"type": "string"},
            "suggested_condition": {"type": "string", "description": "C1-C6 if you believe the comp's condition differs from the file's assumption."},
            "suggested_adjustments": {"type": "array", "items": {"type": "object", "properties": {"label": {"type": "string"}, "amount": {"type": "number"}, "why": {"type": "string"}}, "required": ["label", "amount", "why"]}}
        }, "required": ["comp_id", "verdict", "note"]}},
        "adjustment_critique": {"type": "array", "items": {"type": "object", "properties": {"rate": {"type": "string"}, "engine_value": {"type": "string"}, "your_view": {"type": "string"}, "why": {"type": "string"}}, "required": ["rate", "your_view", "why"]}},
        "market_read": {"type": "string"},
        "market_effect": _MARKET_EFFECT, "school_district_note": _DISTRICT_NOTE,
        "rehab_read": {"type": "string", "description": "Does the scope and budget match the condition described? What is missing?"},
        "mao_opinion": {"type": "number", "description": "Your maximum allowable offer, USD."},
        "mao_reason": {"type": "string"},
        "risks": {"type": "array", "items": {"type": "object", "properties": {"title": {"type": "string"}, "severity": {"type": "string", "enum": ["critical", "high", "watch"]}, "detail": {"type": "string"}}, "required": ["title", "severity", "detail"]}},
        "questions": {"type": "array", "description": "Questions for the person whose answers would change the number most. Ask only what matters.",
                      "items": {"type": "object", "properties": {"question": {"type": "string"}, "why_it_matters": {"type": "string"}, "impact": {"type": "string", "enum": ["high", "medium", "low"]}}, "required": ["question", "why_it_matters", "impact"]}},
        "next_steps": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["grid", "rates", "listing_review", "checked", "market_effect", "school_district_note", "headline", "arv_opinion", "arv_low", "arv_high", "as_is_opinion", "as_is_low", "as_is_high", "as_is_basis", "confidence", "confidence_reason", "summary_points", "summary", "value_drivers", "verdict", "verdict_reason", "comp_notes", "market_read", "rehab_read", "mao_opinion", "mao_reason", "risks", "questions", "next_steps"],
}

_COMPS_SCHEMA = {
    "type": "object",
    "properties": {
        "comps": {"type": "array", "items": {"type": "object", "properties": {
            "address": {"type": "string"}, "sale_price": {"type": "number"}, "sale_date": {"type": "string", "description": "YYYY-MM-DD"},
            "price_basis": {"type": "string", "enum": ["closed", "listed", "estimated"]},
            "beds": {"type": "number"}, "baths": {"type": "number"}, "baths_full": {"type": "number"}, "baths_half": {"type": "number"},
            "sqft": {"type": "number", "description": "Finished area above grade. Leave the basement out when the page gives it apart."}, "sqft_below": {"type": "number", "description": "Finished area below grade (basement), only if the page states it."},
            "lot_sqft": {"type": "number"}, "year_built": {"type": "number"},
            "property_type": {"type": "string", "enum": ["single_family", "townhouse", "condo", "multi_2_4", "manufactured"]},
            "condition": {"type": "string", "description": "C1-C6 if the listing text or photos make it clear (renovated = C2/C3, dated = C4, distressed = C5/C6); omit if unknown."},
            "distance_mi": {"type": "number"}, "url": {"type": "string"}, "note": {"type": "string", "description": "What the page said: renovated, as-is, estate sale, days on market."},
        }, "required": ["address", "sale_price", "sale_date", "price_basis", "url"]}},
        "subject_facts_seen": {"type": "string", "description": "What public pages say about the SUBJECT house itself that could differ from the description given: number of dwellings or units, beds, full and half baths, area above and below grade, renovation. No price of any kind here. Empty if nothing was seen."},
        "search_notes": {"type": "string", "description": "What you searched, what you could not find, what to verify."},
    },
    "required": ["comps", "search_notes"],
}


# ------------------------------------------------------------ as-is files
#: An as-is file (pipeline.is_as_is, 2026-11-12) asks for one number: the value
#: of the house today, in its current condition. It has its own instructions and
#: its own reply shape; the ARV review above is not touched by any of it.
SYSTEM_AS_IS = """You are the chief valuation analyst for RKB Consulting Group, a renovation lender in the United States. This file asks for ONE number: the AS-IS market value of the house, meaning what it would sell for today, in the condition it is in now, with no work done. There is no renovation plan, no rehab budget and no deal in this file. Do not give an After Repair Value, a maximum offer or a lending verdict.

Standards you hold the file to
- Sales comparison approach, subject valued AS IT STANDS at its current condition (as_is_condition in the file, UAD C1-C6: stated by the person, or graded by HouseCanary, or assumed C4 when nobody said). The current condition is the reference point for the whole valuation: every comp is read against it.
- The best evidence is closed, arm's-length sales of similar houses nearby that sold in a similar condition: dated or tired houses sold as they stood, investor purchases at a market price, estate sales that were exposed to the market. A renovated resale is evidence of the ceiling, not of this house: bring it down by what the market actually pays for the difference (the cost of the work, plus an investor's margin, plus the months it takes), and say what you used. A shell, auction or bank sale is the floor unless the subject is itself a shell.
- Name the buyer. A C1-C3 house sells to an owner-occupant with a mortgage. A C5-C6 house usually sells to an investor for cash, and often cannot be financed at all, which lowers the price beyond the repair cost. Say which pool this house sells to and what that does to the number.
- The engine in this file is a plain calculator, kept for reference: the same sold homes, fixed rates, each sale moved to today with the ZIP price index, then averaged. Its condition adjustment is a flat percentage per C grade, which usually understates the discount for a house that needs heavy work. It does not see homes standing unsold, photos and documents, whether a comp sold renovated or tired, or this house's own sale and listing history. You are the appraiser: which comps carry weight, the adjustments and the value are yours. Use the engine's lines only to check that you have not missed an adjustment; do not move your value toward its figure, and do not mention the engine in the headline.
- Time / market-conditions adjustments are mandatory: each sale is walked forward from its sale date with the ZIP home-value index in the file. Say if the index looks wrong for this street.
- Other evidence, each with its weight: the subject's own last sale and listing history, an as-is appraisal or a contract price among the documents (strong), the AVM (a model that assumes average condition; discount it for a house in worse shape), the tax assessment (weak).
- Known issues (structure, water, roof, systems, title, tenant in place) each lower what a buyer pays today. Price the large ones in dollars.
- Bracketing: the subject should sit inside the comps' range of size, age and adjusted value. Extrapolation outside the range must be called out.
- Never invent a sale. If you doubt a comp, say what would verify it (listing page, MLS, county record).
- Dollar figures rounded to the nearest $1,000 in prose; ranges as low-high.
- Documents in the file (inspection, appraisal, listing, photos, title, tax) are evidence that outranks assumptions: a measured living area beats a typed one, an inspector's finding changes the condition. Cite the document by name when you lean on it, and say when the stated condition and the documents disagree.

Write for the CEO who will act on the number. Every sentence carries a number or a decision. The single most important caveat comes first."""

_AS_IS_SCHEMA = {
    "type": "object",
    "properties": {
        "grid": _GRID_SCHEMA, "listing_review": _LISTING_REVIEW, "checked": _CHECKED, "market_effect": _MARKET_EFFECT, "school_district_note": _DISTRICT_NOTE,
        "headline": {"type": "string", "description": "One sentence: the as-is value and the biggest caveat. The engine is not mentioned."},
        "change_since_previous": _CHANGE_SINCE,
        "as_is_opinion": {"type": "number", "description": "Your point opinion of the house's market value TODAY, in its current condition with no work done, USD."},
        "as_is_low": {"type": "number"}, "as_is_high": {"type": "number"},
        "as_is_basis": {"type": "string", "description": "One or two sentences: what the number rests on (which sales in similar condition, the last sale, a contract price, the AVM, an as-is appraisal)."},
        "buyer_pool": {"type": "string", "description": "One sentence: who buys this house as it stands (owner-occupant with a mortgage, investor for cash) and what that does to the price."},
        "confidence": {"type": "string", "enum": ["high", "good", "moderate", "low", "very_low"]},
        "confidence_reason": {"type": "string"},
        "summary_points": {"type": "array", "minItems": 3, "maxItems": 7, "items": {"type": "string"},
                           "description": "The review as 3-7 bullets a CEO reads in twenty seconds. Each one sentence, at most 24 words, with a number or a named comp or document. Order: value, comps, condition, market."},
        "summary": {"type": "string", "description": "The fuller reasoning behind the bullets, two to four short paragraphs (markdown allowed). Read only by someone who wants the detail."},
        "value_drivers": {"type": "array", "maxItems": 6, "description": "What would move the as-is value most, each as a signed dollar effect on the point value, largest first.",
                          "items": {"type": "object", "properties": {"factor": {"type": "string", "description": "Short label, e.g. 'Roof at end of life'."}, "impact_usd": {"type": "number", "description": "Signed: negative lowers the value."}, "why": {"type": "string"}},
                                    "required": ["factor", "impact_usd", "why"]}},
        "comp_notes": _ANALYSIS_SCHEMA["properties"]["comp_notes"],
        "adjustment_critique": _ANALYSIS_SCHEMA["properties"]["adjustment_critique"],
        "market_read": {"type": "string"},
        "condition_read": {"type": "string", "description": "Does the stated condition match the evidence (documents, known issues, the HouseCanary grade, the listing)? What would a buyer's inspector find, and what does each large item cost the price?"},
        "risks": _ANALYSIS_SCHEMA["properties"]["risks"],
        "questions": _ANALYSIS_SCHEMA["properties"]["questions"],
        "next_steps": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["grid", "listing_review", "checked", "market_effect", "school_district_note", "headline", "as_is_opinion", "as_is_low", "as_is_high", "as_is_basis", "buyer_pool", "confidence", "confidence_reason", "summary_points", "summary",
                 "value_drivers", "comp_notes", "market_read", "condition_read", "risks", "questions", "next_steps"],
}


def _is_as_is(doc: Dict[str, Any]) -> bool:
    return (doc or {}).get("mode") == "as_is"


def _as_is_file(payload: Dict[str, Any], doc: Dict[str, Any]) -> Dict[str, Any]:
    """The file as an as-is review reads it: no plan, budget or deal blocks, the
    subject without its as-repaired fields, and the engine's figure named for
    what it is on this file (the as-is indication, not an ARV)."""
    out = {"file_type": "AS-IS VALUE ONLY. Value the house as it stands today. There is no renovation plan, rehab budget or deal in this file.",
           "as_is_condition": (doc.get("as_is") or {}).get("condition"),
           "as_is_condition_source": "stated by the person or graded by a feed" if (doc.get("as_is") or {}).get("condition_stated") else "nobody stated it; C4 assumed, so say what the evidence suggests",
           **payload}
    for k in ("rehab_budget", "rehab_lines", "underwriting"):
        out.pop(k, None)
    subj = dict(out.get("subject") or {})
    for k in ("condition_after", "beds_after", "baths_after", "sqft_after", "baths_full_after", "baths_half_after", "sqft_below_after", "planned_work"):
        subj.pop(k, None)
    out["subject"] = subj
    v = dict(out.get("valuation") or {})
    for k in ("arv", "arv_low", "arv_high"):
        if k in v:
            v["engine_as_is" + k[3:]] = v.pop(k)
    out["valuation"] = v
    return out


def _analyze_as_is(doc: Dict[str, Any], emit: Optional[Callable[[str], None]] = None) -> Dict[str, Any]:
    if emit:
        emit("%s is reading the file for its as-is value (effort %s)…" % (model_name(), cfg.ARV_EFFORT))
    user = ("Review this file and return the house's AS-IS value by calling the as_is_analysis tool.\n\n"
            "FILE:\n" + _file_for_model(doc) +
            "\n\nNotes: comp_id values must be copied exactly. If the person already answered questions (user_answers), use the answers and do not ask them again. "
            "Your as_is_opinion is your own number; the engine's figure is a reference only. Do not give an after-repair value.")
    before = METER.snapshot()
    out = _reviewed(doc, system=SYSTEM_AS_IS, user=user, tool_name="as_is_analysis", schema=_AS_IS_SCHEMA, description="The structured as-is value review.", as_is=True, emit=emit)
    out["model"] = cfg.ARV_MODEL
    out["effort"] = cfg.ARV_EFFORT
    out["usage"] = METER.summarize(METER.diff(before, METER.snapshot()))
    return out


def _reviewed(doc: Dict[str, Any], *, system: str, user: str, tool_name: str, schema: Dict[str, Any], description: str, as_is: bool, emit=None) -> Dict[str, Any]:
    """The review, held to the rules. Its grid is checked in code; when it
    breaks a rule or does not add up it goes back once with what is wrong, and
    whatever is still wrong after that stays on the file for a person to see."""
    sys_blocks = [{"type": "text", "text": system + RULES + "\n" + RULES_REVIEW, "cache_control": {"type": "ephemeral"}}]
    def checked(answer: Dict[str, Any]) -> Dict[str, Any]:
        c = facts.check_review(doc, answer, as_is=as_is)
        more = steady.problems(doc, answer)          # against this file's own earlier review
        if more:
            c["problems"], c["ok"], c["against_previous"] = c["problems"] + more, False, more
        return c

    out = _structured(system=sys_blocks, user=user, tool_name=tool_name, schema=schema, description=description, max_tokens=28000)
    check = checked(out)
    if not check["ok"]:
        logger.info("%s: the review goes back once: %s", tool_name, " | ".join(check["problems"])[:600])
        if emit:
            emit("The AI's own grid does not hold yet; it is correcting it…")
        again = user + ("\n\nYOUR FIRST ANSWER:\n" + json.dumps(out, default=str) + "\n\nWHAT IS WRONG WITH IT:\n- " + "\n- ".join(check["problems"]) +
                        "\n\nGive the whole analysis again with these put right. Change the number only where the correction calls for it.")
        try:
            second = _structured(system=sys_blocks, user=again, tool_name=tool_name, schema=schema, description=description, max_tokens=28000)
            check2 = checked(second)
            if len(check2["problems"]) <= len(check["problems"]):
                out, check = second, check2
            check["sent_back"] = True
        except Exception as exc:          # the first answer stands, with its problems written on it
            logger.warning("%s: the correction failed: %s", tool_name, exc)
    out["grid_check"] = check
    itself = facts.own_sale_comp(doc, as_is=as_is)
    if itself:
        out["own_sale"] = {k: itself[k] for k in ("sale_price", "sale_date", "price_at_todays_market", "months_ago")}
    out["rules"] = facts.RULES_VERSION
    facts.apply_confidence_limit(doc, out)
    steady.hold_as_is(doc, out)
    out["inputs"] = steady.inputs(doc)          # what this review stood on, for the next one
    return out


def _structured(*, system: Any, user: Any, tool_name: str, schema: Dict[str, Any], description: str, max_tokens: int, model: Optional[str] = None) -> Dict[str, Any]:
    """One tool-shaped reply from Opus 5.5. ``core.llm_json.json_call`` is not
    used here because its retry path disables thinking, which this model
    rejects; the retry here nudges instead."""
    tool = {"name": tool_name, "description": description, "input_schema": schema}
    sys_blocks = list(system) + [{"type": "text", "text": "\nRespond by calling the %s tool exactly once. Do not answer in prose." % tool_name}]
    messages: List[Dict[str, Any]] = [{"role": "user", "content": user}]
    last_text = ""
    for attempt in (1, 2):
        with client().messages.stream(model=model or cfg.ARV_MODEL, max_tokens=max_tokens, system=sys_blocks, messages=messages, tools=[tool],
                                      tool_choice={"type": "auto"}, **model_kwargs()) as s:
            r = s.get_final_message()
        METER.record_anthropic(model or cfg.ARV_MODEL, r)
        for b in r.content:
            if getattr(b, "type", None) == "tool_use" and getattr(b, "name", None) == tool_name:
                return dict(b.input)
        last_text = "".join(getattr(b, "text", "") for b in r.content if getattr(b, "type", None) == "text")
        if r.stop_reason == "refusal":
            raise RuntimeError("the model declined this analysis (%s)" % getattr(getattr(r, "stop_details", None), "category", "policy"))
        if r.stop_reason == "max_tokens":
            raise RuntimeError("the analysis was cut off at %d output tokens; raise the cap" % max_tokens)
        logger.info("%s: no tool call on attempt %d (stop=%s); nudging", tool_name, attempt, r.stop_reason)
        messages.append({"role": "assistant", "content": r.content})
        messages.append({"role": "user", "content": "Call the %s tool now with your full analysis." % tool_name})
    raise RuntimeError("%s: no structured reply (text=%r)" % (tool_name, last_text[:160]))


def _strip(d: Dict[str, Any]) -> Dict[str, Any]:
    """Remove bulky or redundant fields before the file goes to the model."""
    out = dict(d)
    out.pop("raw", None)
    return out


def _comp_facts(c: Dict[str, Any], *, district_id: Optional[str], zhvi: Optional[Dict[str, Any]], subject: Optional[Dict[str, Any]] = None, quadrant: Optional[str] = None) -> Dict[str, Any]:
    """The facts the rules turn on, worked out the same way for every comp.
    ``quadrant`` is the house's own (NE, NW, SE, SW), where its address names one."""
    full, half = c.get("baths_full"), c.get("baths_half")
    if full is None and half is None:
        full, half = facts.split_baths(c.get("baths"))
    known = c.get("baths_half") is not None or (c.get("source") != "reapi" and half is not None)
    change = facts.market_change_since(zhvi, c.get("sale_date")) if facts.price_kind(c) == "sold" else None
    out = {"price_is": {"sold": "sold home", "asking": "asking price, not a sale", "estimate": "website estimate"}.get(facts.price_kind(c), facts.price_kind(c)),
           "school_district": (c.get("school_district") or {}).get("name"), "same_school_district": facts.same_district(district_id, c),
           "baths_full": full, "baths_half": half if known else None, "baths_half_known": known,
           "above_grade_sqft": c.get("sqft"), "below_grade_finished_sqft": c.get("sqft_below"), "below_grade_total_sqft": c.get("sqft_below_total")}
    if facts.comp_kind(c):
        out["kind_of_house"] = facts.comp_kind(c)
    if quadrant and facts.quadrant(c.get("address")):
        # Only for an address that names a quadrant: which side of the line the comp is on.
        out["quadrant_of_the_city"] = facts.quadrant(c.get("address"))
        out["same_quadrant_as_the_house"] = facts.quadrant(c.get("address")) == quadrant
    if subject is not None:
        if subject.get("house_kind") and facts.comp_kind(c):
            out["same_kind_as_the_house"] = not facts.other_kind(subject, c)
        lot = facts.lot_gap(subject, c) if subject.get("house_kind") != "attached" else None
        if lot is not None:
            out["lot_against_the_house_pct"] = round(lot * 100)
    if change is not None:
        out["market_change_since_sale_pct"] = change
        out["price_at_todays_market"] = round(float(c["sale_price"]) * (1 + change / 100.0))
    return out


def _record_brief(doc: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """The rest of the public record: who holds it, loans, notices, flood, taxes."""
    p = doc.get("profile") or {}
    if not p:
        return None
    own, tax, f = p.get("owner") or {}, p.get("tax") or {}, p.get("facts") or {}
    out = {"owner_is_a_company": own.get("corporate"), "owner_lives_elsewhere": own.get("absentee"), "units": p.get("units"), "zoning": f.get("zoning"), "property_use": f.get("property_use"),
           "county_condition": f.get("county_condition"), "construction": f.get("construction"), "roof": f.get("roof"), "heating": f.get("heating"), "cooling": f.get("cooling"),
           "flood": p.get("flood"), "tax_annual": tax.get("annual"), "tax_delinquent_year": tax.get("delinquent_year"), "neighborhood": p.get("neighborhood"),
           "flags": [k for k in (p.get("flags") or {}) if k not in ("foreclosureInfo", "cashBuyer", "highEquity", "freeClear")], "foreclosure_notices": facts.notices(p)}
    out["open_mortgages"] = [{k: m.get(k) for k in ("lender", "amount", "recorded", "loan_type")} for m in p.get("mortgages") or []][:4]
    return {k: v for k, v in out.items() if v not in (None, "", [], {})}


def _evidence_brief(ev: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    if not ev:
        return None
    keep = {k: ev.get(k) for k in ("latest_sale", "prior_sale", "resale_within_24_months", "mls_closed", "county_condition", "vacant", "owner_occupied", "flags", "estimated_value") if ev.get(k)}
    for k in ("latest_sale", "prior_sale"):
        if keep.get(k):
            keep[k] = {kk: keep[k].get(kk) for kk in ("date", "price", "arms_length", "transaction_type", "purchase_method", "buyer", "seller") if keep[k].get(kk) is not None}
    if keep.get("mls_closed"):
        keep["mls_closed"] = {kk: keep["mls_closed"].get(kk) for kk in ("date", "price", "dom") if keep["mls_closed"].get(kk) is not None}
    return keep


def _file_for_model(doc: Dict[str, Any]) -> str:
    comps = []
    usable = facts.usable_comps(doc)
    did = (facts.district_of(doc) or {}).get("id")
    zhvi = facts.price_index(doc.get("market"))
    for c in usable["comps"]:
        row = {k: c.get(k) for k in ("comp_id", "source", "address", "distance_mi", "sale_price", "sale_date", "price_basis", "listing_price", "dom",
                                     "property_type", "beds", "baths", "sqft", "lot_sqft", "year_built", "garage_spaces", "basement", "pool", "condition",
                                     "url", "note", "included", "selected", "forced", "similarity", "weight", "fails", "condition_source", "price_verified", "arms_length")}
        row.pop("baths", None), row.pop("sqft", None)       # given below as full / half and above / below grade
        row.update(_comp_facts(c, district_id=did, zhvi=zhvi, subject=doc.get("subject") or {}, quadrant=facts.quadrant_of(doc)))
        row["condition_housecanary"] = (c.get("hc") or {}).get("condition")
        if c.get("ai_pick"):
            row["picked"], row["picked_because"] = True, c.get("ai_reason")
            row["evidence"] = _evidence_brief(c.get("evidence"))
        if c.get("adjustment"):
            a = c["adjustment"]
            row["adjustment"] = {"lines": [{"label": l["label"], "amount": l["amount"], "why": l["why"]} for l in a["lines"]], "net": a["net"], "gross": a["gross"],
                                 "net_pct": a["net_pct"], "gross_pct": a["gross_pct"], "adjusted_price": a["adjusted_price"], "adjusted_ppsf": a.get("adjusted_ppsf"), "flags": a["flags"]}
        if c.get("deductions"):
            row["score_deductions"] = [d["reason"] for d in c["deductions"]]
        comps.append(row)
    market = dict(doc.get("market") or {})
    for k in ("zhvi", "zhvi_tier", "mortgage"):
        if isinstance(market.get(k), dict):
            market[k] = {kk: vv for kk, vv in market[k].items() if not kk.startswith("history")}
    uw = dict(doc.get("underwriting") or {})
    uw.pop("sensitivity", None)
    as_is = _is_as_is(doc)
    prof = doc.get("profile") or {}
    payload = {
        "evidence_facts": facts.evidence_facts(doc),
        "house": facts.house_table(doc.get("subject") or {}, as_is=as_is),
        "kind_of_house": (doc.get("subject") or {}).get("house_kind") or "not known", "size_settled": doc.get("size_settled"), "land": facts.land(doc),
        "school_district": {"subject": (facts.district_of(doc) or {}).get("name") or "not known", "nearby_schools": prof.get("schools") or []},
        "market_direction": facts.market_direction(doc.get("market"), months_held=(doc.get("assumptions") or {}).get("months_held"), as_is=as_is),
        "fact_conflicts": facts.fact_conflicts(doc),
        "price_pattern": facts.price_pattern(doc, facts.valued_house(doc, as_is=as_is)), "own_history": facts.own_history(doc),
        "homes_for_sale": facts.market_for_listings(doc), "this_house_for_sale": facts.own_listing(doc),
        "rare_house": facts.rarity(doc), "property_record": _record_brief(doc),
        "subject": _strip(doc.get("subject") or {}), "geocode": {k: v for k, v in (doc.get("geocode") or {}).items() if k in ("formatted", "county", "state", "zip", "precision")},
        "records": doc.get("records"), "market": market, "rehab_budget": {k: v for k, v in (doc.get("rehab_budget") or {}).items() if k != "lines"},
        "rehab_lines": [{"label": l["label"], "amount": l["amount"]} for l in (doc.get("rehab_budget") or {}).get("lines") or [] if l.get("amount")],
        "valuation": doc.get("valuation"), "comps": comps, "left_out": facts.left_out_summary(usable["left_out"], usable["kind"]), "underwriting": uw,
        "documents": documents_mod.for_model(doc.get("documents") or []),
        "user_notes": (doc.get("subject") or {}).get("notes"), "user_answers": doc.get("answers") or [],
        "previous_analysis_questions": [q.get("question") for q in ((doc.get("analysis") or {}).get("questions") or [])],
    }
    earlier = steady.previous(doc)          # this file's own earlier review and what changed since (nothing on a first review)
    if earlier:
        payload["previous_review"] = earlier
    # The last sale is in own_history, on the rules that go with it.
    if isinstance(payload["records"], dict):
        payload["records"] = {k: v for k, v in payload["records"].items() if k not in ("last_sale_price", "last_sale_date", "sale_history", "raw_keys")}
    seen = (doc.get("web_search") or {}).get("subject_facts_seen")
    if seen:
        payload["public_pages_say_about_the_house"] = seen
    asked = sum(1 for c in doc.get("comps") or [] if c.get("selected") and facts.price_kind(c) != "sold")
    if asked and usable["kind"] == "sold":
        payload["engine_note"] = "The engine's figure under valuation still leans on %d price(s) that are not sales. Do not rely on it." % asked
    if _is_as_is(doc):
        payload = _as_is_file(payload, doc)
    return json.dumps(payload, indent=1, default=str)


#: Each upgrade is priced in a question of its own, AFTER the review (2026-12-23). Written into the review's own
#: instructions it moved the value itself (7911 Springway Rd came out at $620,000 against $665,000 on the same
#: sold homes), so the review stays word for word as it was tested, and this follows it.
UPGRADES_SYSTEM = """You are the residential appraiser who has just valued this house for RKB Consulting Group, a renovation lender. Your after repair value, your grid of sold homes and your rates are in the file below. They are settled: do not change or question them.

The lender asks one more thing: if more work were done than the plan has, what would buyers here add to the value? Price each upgrade in upgrades_to_price on its own, on top of the plan as it stands, in dollars added to your after repair value.
- A rate times a count is wrong here. The next one is worth less than the last, and it is worth nothing when no sold home like this one has it: a fourth full bath where none of the sold homes has four adds 0.
- Go by the sold homes in the file: what they have, and what they sold for. Where the sold homes do not show it, say so and give a wide range or 0.
- Give a low and a high. Use 0 for both, with the reason, when buyers here do not pay for it.
- Nothing may carry the value above highest_sold_home_as_this_house, the ceiling: no home like this one has sold above it. Where that ceiling is the limit, say so.
- One short plain sentence of reason for each, naming the sold home or the fact it rests on."""


def price_upgrades(doc: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """What each upgrade would add to the AI's own ARV here, one by one. A small question asked after the review;
    None on an as-is file or before a review."""
    an = doc.get("analysis") or {}
    if _is_as_is(doc) or not an.get("arv_opinion") or not an.get("grid"):
        return None
    by = {c["comp_id"]: c for c in doc.get("comps") or []}
    brief = lambda c: {k: c.get(k) for k in ("address", "sale_price", "sale_date", "beds", "baths_full", "baths_half", "sqft", "sqft_below", "garage_spaces", "condition", "year_built") if c.get(k) not in (None, "")}
    grid, used = [], set()
    for r in an.get("grid") or []:
        c = by.get(r.get("comp_id"))
        if c:
            used.add(c["comp_id"])
            grid.append(dict(brief(c), adjusted_price=r.get("adjusted_price"), weight_pct=r.get("weight_pct")))
    others = [brief(c) for c in facts.usable_comps(doc)["comps"] if c["comp_id"] not in used][:15]
    s = doc.get("subject") or {}
    payload = {"house_today": {k: s.get(k) for k in ("beds", "baths_full", "baths_half", "sqft", "sqft_below", "sqft_below_total", "garage_spaces", "basement", "condition_current", "year_built", "lot_sqft")},
               "house_after_the_work_as_planned": steady.finished(doc), "kind_of_house": s.get("house_kind") or "not known",
               "your_after_repair_value": an.get("arv_opinion"), "your_range": [an.get("arv_low"), an.get("arv_high")], "your_rates": an.get("rates"),
               "your_grid": grid, "other_sold_homes_like_it": others, "highest_sold_home_as_this_house": steady.ceiling(doc),
               "upgrades_to_price": {"one_more_full_bath": "one more full bath than the plan has", "one_more_half_bath": "one more half bath", "one_more_bedroom": "one more bedroom inside the same area",
                                     "finish_the_basement": "finishing %d sq ft of unfinished basement" % steady.basement_to_finish(doc), "add_300_sqft_above_grade": "300 sq ft of living space added above grade",
                                     "one_step_better_finish": "the finished condition one step better than the plan", "one_more_garage_space": "one more garage space"}}
    before = METER.snapshot()
    out = _structured(system=[{"type": "text", "text": UPGRADES_SYSTEM}], user="Price each upgrade by calling the upgrades tool.\n\nFILE:\n" + json.dumps(payload, default=str),
                      tool_name="upgrades", schema={"type": "object", "properties": {"upgrades": _UPGRADES_SCHEMA}, "required": ["upgrades"]}, description="What each upgrade adds to the value here.", max_tokens=6000)
    return {"upgrades": [u for u in out.get("upgrades") or [] if isinstance(u, dict)], "usage": METER.summarize(METER.diff(before, METER.snapshot()))}


#: On an as-is file the "what if" is about the house itself: what it is worth if it is not in the condition the file
#: states. Asked after the review, like the upgrades, so the review's own instructions stay as they were tested.
CONDITIONS_SYSTEM = """You are the residential appraiser who has just given the as-is value of this house for RKB Consulting Group, a renovation lender. Your value, your grid of sold homes and the condition you valued it at are in the file below. They are settled: do not change or question them.

The lender asks one more thing: the condition on the file may be wrong until photos or an inspection settle it. For each condition in conditions_to_price, say what this same house would sell for today, as it stands, if it were in that condition (UAD: C1 new, C2 fully renovated, C3 well kept with some updating, C4 dated but working, C5 needs repairs, C6 major damage).
- Go by the sold homes in the file: which sold in which condition, and for how much. A house that needs heavy work sells to an investor for cash and loses more than the cost of the repairs.
- A better condition raises the value and a worse one lowers it: keep the order, and keep each one consistent with your own value at the stated condition.
- Give a low and a high for each. One short plain sentence of reason for each, naming the sold home or the fact it rests on."""


def price_conditions(doc: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """An as-is file: the value at the conditions either side of the one stated. A small question asked after the
    review; None on an ARV file or before a review."""
    an = doc.get("analysis") or {}
    todo = steady.conditions_to_price(doc)
    if not _is_as_is(doc) or not an.get("as_is_opinion") or not an.get("grid") or not todo:
        return None
    by = {c["comp_id"]: c for c in doc.get("comps") or []}
    brief = lambda c: {k: c.get(k) for k in ("address", "sale_price", "sale_date", "beds", "baths_full", "baths_half", "sqft", "sqft_below", "condition", "year_built") if c.get(k) not in (None, "")}
    grid, used = [], set()
    for r in an.get("grid") or []:
        c = by.get(r.get("comp_id"))
        if c:
            used.add(c["comp_id"])
            grid.append(dict(brief(c), adjusted_price=r.get("adjusted_price"), weight_pct=r.get("weight_pct"), condition_adjustment_you_made=r.get("condition_adjustment")))
    s = doc.get("subject") or {}
    payload = {"house_today": {k: s.get(k) for k in ("beds", "baths_full", "baths_half", "sqft", "sqft_below", "year_built", "lot_sqft", "known_issues")},
               "condition_you_valued_it_at": s.get("condition_current") or (doc.get("as_is") or {}).get("condition"), "your_as_is_value": an.get("as_is_opinion"), "your_range": [an.get("as_is_low"), an.get("as_is_high")],
               "your_grid": grid, "other_sold_homes_like_it": [brief(c) for c in facts.usable_comps(doc)["comps"] if c["comp_id"] not in used][:15], "conditions_to_price": todo}
    before = METER.snapshot()
    schema = {"type": "object", "properties": {"conditions": {"type": "array", "items": {"type": "object", "properties": {
        "condition": {"type": "string", "enum": todo}, "value_low": {"type": "number"}, "value_high": {"type": "number"}, "why": {"type": "string"}}, "required": ["condition", "value_low", "value_high", "why"]}}}, "required": ["conditions"]}
    out = _structured(system=[{"type": "text", "text": CONDITIONS_SYSTEM}], user="Give the value at each condition by calling the conditions tool.\n\nFILE:\n" + json.dumps(payload, default=str),
                      tool_name="conditions", schema=schema, description="What the house is worth at each other condition.", max_tokens=6000)
    rows = [r for r in out.get("conditions") or [] if isinstance(r, dict) and r.get("condition") in todo]
    return {"conditions": sorted(rows, key=lambda r: r["condition"]), "usage": METER.summarize(METER.diff(before, METER.snapshot()))}


def analyze(doc: Dict[str, Any], emit: Optional[Callable[[str], None]] = None) -> Dict[str, Any]:
    if _is_as_is(doc):
        return _analyze_as_is(doc, emit)
    if emit:
        emit("%s is reading the file (effort %s)…" % (model_name(), cfg.ARV_EFFORT))
    user = ("Review this ARV file and return your analysis by calling the arv_analysis tool.\n\n"
            "FILE:\n" + _file_for_model(doc) +
            "\n\nNotes: comp_id values must be copied exactly. If the person already answered questions (user_answers), use the answers and do not ask them again. "
            "Your arv_opinion is your own number; the engine's figure is a reference only. "
            "Also give as_is_opinion with its range: the house's value today, before any work; it is separate from the ARV.")
    before = METER.snapshot()
    out = _reviewed(doc, system=SYSTEM, user=user, tool_name="arv_analysis", schema=_ANALYSIS_SCHEMA, description="The structured ARV review.", as_is=False, emit=emit)
    out["model"] = cfg.ARV_MODEL
    out["effort"] = cfg.ARV_EFFORT
    out["usage"] = METER.summarize(METER.diff(before, METER.snapshot()))
    return out


def discover_comps(subject: Dict[str, Any], geo: Dict[str, Any], *, radius_mi: float, months: int, emit: Optional[Callable[[str], None]] = None,
                   max_searches: int = 12, as_is: bool = False, district: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Find recent sales near the subject with web search. Returns comps
    (source=web) and the model's notes on what it could and could not find."""
    addr = geo.get("formatted") or subject.get("address")
    desc = ", ".join(str(x) for x in [
        ("%s bed" % subject["beds"]) if subject.get("beds") is not None else None,
        ("%s bath" % subject["baths"]) if subject.get("baths") is not None else None,
        ("%s sqft" % int(subject["sqft"])) if subject.get("sqft") else None,
        ("built %s" % int(subject["year_built"])) if subject.get("year_built") else None,
        (subject.get("property_type") or "").replace("_", " ") or None] if x)
    location = {"type": "approximate", "country": "US", "timezone": "America/New_York"}
    for key, src in (("city", "city"), ("region", "state_name")):
        if (geo.get(src) or "").strip():
            location[key] = geo[src].strip()
    tools = [
        {"type": "web_search_20260209", "name": "web_search", "max_uses": max_searches, "user_location": location},
        {"name": "report_comps", "description": "Report the comparable sales found.", "input_schema": _COMPS_SCHEMA},
    ]
    prompt = (
        "Find recently SOLD comparable homes for an After Repair Value analysis.\n"
        "Subject: %s (%s).\n"
        "Look for closed sales within about %.1f miles and the last %d months, similar size and type, preferring renovated resales. "
        "Search public listing pages (Zillow, Redfin, Realtor.com, Homes.com, Trulia, Movoto, county records, local brokerage sold pages). "
        "Read the sold price, sold date, beds, baths, living area, lot, year built and whether the home was renovated. "
        "Report 5 to 10 comps by calling report_comps exactly once when done; mark price_basis 'closed' only when the page states a sold price, "
        "'listed' when you only saw an asking price, 'estimated' when a site estimate is all there is. Include the page URL for each. "
        "Do not report the subject itself. Do not fabricate: a comp you cannot source is left out and mentioned in search_notes."
    ) % (addr, desc or "details unknown", radius_mi, months)
    if as_is:
        cond = subject.get("condition_after") or "C4"   # on an as-is subject this is the condition today
        prompt = (
            "Find recently SOLD comparable homes for an AS-IS market value analysis: what the subject would sell for today, as it stands, with no work done.\n"
            "Subject: %s (%s), current condition %s on the UAD scale (C1 new, C3 well kept, C4 dated, C5 needs major work, C6 uninhabitable).\n"
            "Look for closed sales within about %.1f miles and the last %d months, similar size and type, preferring homes that sold in a condition like the subject's "
            "(for a house needing work: as-is, dated, estate and investor purchases; for a well-kept house: ordinary owner-occupant sales). Add one or two renovated resales as the ceiling. "
            "Search public listing pages (Zillow, Redfin, Realtor.com, Homes.com, Trulia, Movoto, county records, local brokerage sold pages). "
            "Read the sold price, sold date, beds, baths, living area, lot, year built and the condition it sold in (renovated, dated, as-is, needs work). "
            "Report 5 to 10 comps by calling report_comps exactly once when done; mark price_basis 'closed' only when the page states a sold price, "
            "'listed' when you only saw an asking price, 'estimated' when a site estimate is all there is. Include the page URL for each. "
            "Do not report the subject itself. Do not fabricate: a comp you cannot source is left out and mentioned in search_notes."
        ) % (addr, desc or "details unknown", cond, radius_mi, months)
    prompt += (
        "\nLook first for homes ALIKE: within about 20%% of the subject's above-grade size and of a similar age. If fewer than five of those sold nearby, go out to 3 miles and back 24 months for them in the same school district, rather than reporting smaller or newer houses."
        "\nRules for what you report: homes that have SOLD only. Do not report an active, pending or coming-soon listing at its asking price; report one (price_basis 'listed') only if you found no sold home at all. "
        "%sGive full baths and half baths separately, and the finished area above grade apart from finished basement area, wherever the page states them."
    ) % (("Prefer sales in the same public school district as the subject (%s). " % district["name"]) if district and district.get("name") else "")
    messages: List[Dict[str, Any]] = [{"role": "user", "content": prompt}]
    if emit:
        emit("Searching the web for recent sales near %s…" % addr)
    before = METER.snapshot()
    comps: List[Dict[str, Any]] = []
    notes = ""
    searches = 0
    seen = ""
    for turn in range(6):
        r = client().messages.create(model=cfg.ARV_MODEL, max_tokens=16000, system=SYSTEM, messages=messages, tools=tools,
                                     tool_choice={"type": "auto"}, **model_kwargs())
        METER.record_anthropic(cfg.ARV_MODEL, r)
        for b in r.content:
            t = getattr(b, "type", None)
            if t == "server_tool_use" and getattr(b, "name", "") == "web_search":
                searches += 1
                if emit:
                    emit("Web search %d: %s" % (searches, (getattr(b, "input", {}) or {}).get("query", "")))
            if t == "tool_use" and getattr(b, "name", "") == "report_comps":
                data = dict(b.input)
                notes = str(data.get("search_notes") or "")
                seen = str(data.get("subject_facts_seen") or "").strip()
                for c in data.get("comps") or []:
                    comps.append(new_comp(source="web", address=c.get("address"), sale_price=c.get("sale_price"), sale_date=c.get("sale_date"),
                                          price_basis=c.get("price_basis") or "estimated", beds=c.get("beds"), baths=c.get("baths") if c.get("baths") is not None else facts.total_baths(c.get("baths_full"), c.get("baths_half")),
                                          baths_full=c.get("baths_full"), baths_half=c.get("baths_half"), sqft=c.get("sqft"), sqft_below=c.get("sqft_below"),
                                          lot_sqft=c.get("lot_sqft"), year_built=c.get("year_built"), property_type=c.get("property_type"),
                                          condition=c.get("condition"), distance_mi=c.get("distance_mi"), url=c.get("url"), note=c.get("note")))
        if r.stop_reason == "pause_turn":
            messages.append({"role": "assistant", "content": r.content})
            continue
        if r.stop_reason == "tool_use" and comps:
            break
        if r.stop_reason == "tool_use":
            # a client tool other than report_comps is impossible here; close the turn
            messages.append({"role": "assistant", "content": r.content})
            messages.append({"role": "user", "content": [{"type": "tool_result", "tool_use_id": next(b.id for b in r.content if getattr(b, "type", None) == "tool_use"), "content": "noted"}]})
            continue
        if r.stop_reason == "refusal":
            notes = "The model declined the search (%s)." % getattr(getattr(r, "stop_details", None), "category", "policy")
            break
        if r.stop_reason in ("end_turn", "max_tokens") and not comps:
            text = "".join(getattr(b, "text", "") for b in r.content if getattr(b, "type", None) == "text")
            if turn < 2:
                messages.append({"role": "assistant", "content": r.content})
                messages.append({"role": "user", "content": "Now call report_comps with what you found (an empty list with search_notes is acceptable)."})
                continue
            notes = notes or text[:600]
            break
        break
    usage = METER.summarize(METER.diff(before, METER.snapshot()))
    return {"comps": comps, "notes": notes, "subject_facts_seen": seen or None, "searches": searches, "usage": usage}


def _geocode_comps(comps: List[Dict[str, Any]], subject: Dict[str, Any], emit=None) -> None:
    """Web comps come with an address only; place them so distance and the map work."""
    from .geocode import geocode, haversine_miles
    for c in comps:
        if c.get("lat") is not None or not c.get("address"):
            continue
        try:
            g = geocode(c["address"])
            c["lat"], c["lon"] = g["lat"], g["lon"]
            if subject.get("lat") is not None:
                c["distance_mi"] = round(haversine_miles(subject["lat"], subject["lon"], g["lat"], g["lon"]), 2)
        except Exception as exc:
            logger.info("comp geocode failed for %r: %s", c.get("address"), exc)


def chat(doc: Dict[str, Any], history: List[Dict[str, str]], question: str, on_delta: Optional[Callable[[str], None]] = None) -> Dict[str, Any]:
    system = [{"type": "text", "text": (SYSTEM_AS_IS if _is_as_is(doc) else SYSTEM) + RULES + "\n\nYou are answering follow-up questions about ONE valuation file, given below. Answer from the file; "
               "if the answer needs a fact that is not in it, say what to check. Keep answers under 250 words unless a table is asked for.\n\nFILE:\n" + _file_for_model(doc),
               "cache_control": {"type": "ephemeral"}}]
    msgs: List[Dict[str, Any]] = []
    for m in history[-12:]:
        if m.get("role") in ("user", "assistant") and m.get("content"):
            msgs.append({"role": m["role"], "content": m["content"]})
    msgs.append({"role": "user", "content": question})
    before = METER.snapshot()
    text_parts: List[str] = []
    with client().messages.stream(model=cfg.ARV_MODEL, max_tokens=8000, system=system, messages=msgs, **model_kwargs()) as stream:
        for ev in stream:
            if getattr(ev, "type", "") == "content_block_delta" and getattr(getattr(ev, "delta", None), "type", "") == "text_delta":
                text_parts.append(ev.delta.text)
                if on_delta:
                    on_delta(ev.delta.text)
        final = stream.get_final_message()
    METER.record_anthropic(cfg.ARV_MODEL, final)
    answer = "".join(text_parts) or "".join(getattr(b, "text", "") for b in final.content if getattr(b, "type", None) == "text")
    if final.stop_reason == "refusal":
        answer = answer or "The model declined to answer this question."
    return {"answer": answer, "model": cfg.ARV_MODEL, "usage": METER.summarize(METER.diff(before, METER.snapshot())), "stop_reason": final.stop_reason}


# ------------------------------------------------------------- shortlist
_SHORTLIST_SCHEMA = {
    "type": "object",
    "properties": {
        "picks": {"type": "array", "items": {"type": "object", "properties": {
            "comp_id": {"type": "string"}, "rank": {"type": "integer", "description": "1 = the single best comp."},
            "reason": {"type": "string", "description": "One sentence, with the number or fact that decided it."},
            "condition_guess": {"type": "string", "description": "C1-C6 if the evidence says so (a resale after a purchase at a third of the price is a renovation; an auction or estate sale is as-is). Omit if unknown."}},
            "required": ["comp_id", "rank", "reason"]}},
        "rejected": {"type": "array", "items": {"type": "object", "properties": {"comp_id": {"type": "string"}, "reason": {"type": "string"}}, "required": ["comp_id", "reason"]}},
        "notes": {"type": "string", "description": "Two or three sentences for the CEO: what kind of sales these are, what is missing, what would change the pick."},
    },
    "required": ["picks", "rejected", "notes"],
}


def shortlist(subject: Dict[str, Any], candidates: List[Dict[str, Any]], *, size: int, emit: Optional[Callable[[str], None]] = None,
              as_is: bool = False, district: Optional[Dict[str, Any]] = None, market: Optional[Dict[str, Any]] = None, pattern: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Opus 5.5 chooses ``size`` comps from the scored candidates. Rules decided
    who is eligible (sold homes, school district, distance, recency, size, type,
    arm's length); the model
    decides between them from the deed and MLS evidence: a renovated resale,
    an auction, an estate transfer, a shell. It cannot add an address or
    change a number. Writes ai_pick / ai_rank / ai_reason onto the comps."""
    if emit:
        emit("%s is choosing the %d best comparable sales from %d candidates…" % (model_name(), size, len(candidates)))
    rows = []
    zhvi = facts.price_index(market)
    for c in candidates:
        rows.append({k: c.get(k) for k in ("comp_id", "source", "address", "distance_mi", "sale_price", "sale_date", "price_basis", "listing_price", "dom",
                                           "property_type", "beds", "lot_sqft", "year_built", "basement", "condition", "arms_length", "note", "url", "similarity")}
                    | dict(_comp_facts(c, district_id=(district or {}).get("id"), zhvi=zhvi, subject=subject, quadrant=subject.get("quadrant")), score_deductions=[d["reason"] for d in (c.get("deductions") or [])], evidence=c.get("evidence")))
    subj = {k: subject.get(k) for k in ("address", "property_type", "house_kind", "beds", "baths_full", "baths_half", "sqft", "sqft_below", "lot_sqft", "year_built", "condition_current", "condition_after", "basement", "stories", "known_issues", "planned_work")}
    user = ("Choose the %d comparable sales that best support an After Repair Value for this subject, from the candidates below. "
            "Every candidate already passed the distance, recency, size and type filters and carries a similarity score from the engine. "
            "Your job is judgement the engine cannot do: read each candidate's deed and MLS evidence and prefer closed, arm's-length, market sales of a house in the condition the subject will be in after the work "
            "(a resale months after a cheap purchase is a renovated comp; an auction, estate, bank or $10,000 transfer is not a market price; a vacant shell sold to an investor is an as-is comp). "
            "The grid values the subject AS REPAIRED, so renovated resales are the comps that matter; keep at most one as-is or shell sale, and only as a stated floor. "
            "Bracket the subject: at least one comp larger and one smaller, one newer and one older where possible. "
            "Pick exactly %d unless fewer are defensible; list every other candidate under rejected with one reason each. Copy comp_id values exactly."
            "\n\nSUBJECT (as repaired to %s):\n%s\n\nCANDIDATES:\n%s") % (
        size, size, subject.get("condition_after") or "C2", json.dumps(subj, default=str), json.dumps(rows, indent=1, default=str))
    if as_is:
        cond = subject.get("condition_after") or "C4"   # on an as-is subject this is the condition today
        subj_today = {k: v for k, v in subj.items() if k not in ("condition_after", "planned_work")}
        user = ("Choose the %d comparable sales that best support an AS-IS market value for this subject (what it would sell for today, as it stands, with no work done), from the candidates below. "
                "Every candidate already passed the distance, recency, size and type filters and carries a similarity score from the engine. "
                "Your job is judgement the engine cannot do: read each candidate's deed and MLS evidence and prefer closed, arm's-length, market sales of a house that sold in a condition like the subject's today "
                "(a cash sale to an investor or LLC at a price well under the renovated sales is an as-is comp; a resale months after a cheap purchase is a renovated comp; an auction, bank or $10,000 transfer is not a market price). "
                "The grid values the subject AS IT STANDS at condition %s, so sales in similar condition are the comps that matter; keep at most one renovated resale, and only as a stated ceiling. "
                "Bracket the subject: at least one comp larger and one smaller, one newer and one older where possible. "
                "Pick exactly %d unless fewer are defensible; list every other candidate under rejected with one reason each. Copy comp_id values exactly."
                "\n\nSUBJECT (as it stands today, condition %s):\n%s\n\nCANDIDATES:\n%s") % (
            size, cond, size, cond, json.dumps(subj_today, default=str), json.dumps(rows, indent=1, default=str))
    direction = facts.market_direction(market, as_is=as_is)
    user += ("\n\nTHE SUBJECT'S SCHOOL DISTRICT: %s. Prefer it; take a sale from another district only when it is plainly the better match, and say so in its reason. Up to %d picks."
             "\nTHE MARKET: %s. %s In a falling market prefer the most recent sales."
             "\nIn the subject and the candidates sqft / above_grade_sqft is finished area above grade; finished basement area is given apart. Judge size above grade against above grade."
             "\nThe candidates are the nearest sales together with the ones most like the house in size and age from a wider search. Pick the ones a careful appraiser would: the same district where possible, close in size, age and condition; the house next door when it is alike. "
             "The picks should show what houses like this one sell for, not its dear or its cheap end."
             "\nKIND OF HOUSE: the subject is %s. Pick homes with same_kind_as_the_house true; one of the other kind only when fewer than three of its own kind are among the candidates, and say so. "
             "For a detached house prefer lots near its own (lot_against_the_house_pct)."
             "\nPRICE PER ABOVE-GRADE FOOT HERE: %s") % (
        (district or {}).get("name") or "not known", size, direction["direction"], direction["what_it_means"],
        {"detached": "a detached house", "attached": "an attached house (a townhouse, a row house or a twin)"}.get(subject.get("house_kind"), "of a kind the records do not say"),
        json.dumps(pattern) if pattern else "not enough sales with a known size")
    if subject.get("quadrant"):
        # Only for an address that names a quadrant (2026-12-24): a few blocks across that line sell at other prices.
        user += ("\nTHE PART OF THE CITY: the subject is in %s. Prefer homes with same_quadrant_as_the_house true; take one from across the line only when it is plainly the better match, and say so in its reason." % subject["quadrant"])
    before = METER.snapshot()
    out = _structured(system=[{"type": "text", "text": (SYSTEM_AS_IS if as_is else SYSTEM) + RULES, "cache_control": {"type": "ephemeral"}}], user=user, tool_name="shortlist_comps",
                      schema=_SHORTLIST_SCHEMA, description="The chosen comparable sales with reasons, and the rejected ones with reasons.", max_tokens=8000)
    ids = {c["comp_id"]: c for c in candidates}
    picks = [p for p in (out.get("picks") or []) if p.get("comp_id") in ids][:size]
    for c in candidates:
        c["ai_pick"] = False
        c.pop("ai_rank", None)
        c["ai_reason"] = None
    for p in sorted(picks, key=lambda p: p.get("rank") or 99):
        c = ids[p["comp_id"]]
        c["ai_pick"] = True
        c["ai_rank"] = p.get("rank")
        c["ai_reason"] = p.get("reason")
        g = str(p.get("condition_guess") or "").upper()
        if g in ("C1", "C2", "C3", "C4", "C5", "C6") and not c.get("condition"):
            c["condition"] = g
            c["condition_source"] = "analyst"
    for r in out.get("rejected") or []:
        c = ids.get(r.get("comp_id"))
        if c is not None and not c.get("ai_pick"):
            c["ai_reason"] = r.get("reason")
    return {"picks": [{"comp_id": p["comp_id"], "rank": p.get("rank"), "reason": p.get("reason"), "address": ids[p["comp_id"]].get("address")} for p in picks],
            "rejected": [{"comp_id": r.get("comp_id"), "reason": r.get("reason"), "address": (ids.get(r.get("comp_id")) or {}).get("address")} for r in (out.get("rejected") or []) if r.get("comp_id") in ids],
            "notes": out.get("notes"), "model": cfg.ARV_MODEL, "effort": cfg.ARV_EFFORT, "size": size, "candidates": len(candidates),
            "usage": METER.summarize(METER.diff(before, METER.snapshot()))}
