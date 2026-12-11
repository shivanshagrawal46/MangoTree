"""The fixed list each person owes, and the locks.

A list is built from four answers: the kind of deal, the state, who owns the
house, and what mortgage sits on it. Nobody is asked for anything that is not on
their list.

Every line is **compulsory** or **optional**. A compulsory line holds the file:
nothing moves to the documents until every one of them is done. An optional line
is asked for because it helps (photos, comparable sales), and never holds anything.

A line is done in one of three ways: the paper is uploaded and the system's
reading passes every check; its fields are filled in; or a person at RKB confirms
it. RKB may confirm any line, with or without a paper, and every confirmation
asks for RKB's confirmation password and is written to the log with the person's
name, so Rakesh Sir sees at review exactly which lines rest on RKB's word.

``foreclosure`` marks what a foreclosure will ask for. On Euclid the borrower's
Social Security number and date of birth were never collected, and the filing
waited four months for the military-service search.

Identity numbers are never stored here. The attorney's office holds them; this
file records only who confirmed it and when.
"""
from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from . import engine as E
from . import states as S

OWNER, ROI, CONTRACTOR, TITLE, INSURANCE, ATTORNEY, RKB = "owner", "roi", "contractor", "title", "insurance", "attorney", "rkb"
PARTY_LABEL = {OWNER: "Owner", ROI: "Wes · ROI Blocks", CONTRACTOR: "Contractor", TITLE: "Title company", INSURANCE: "Insurance agent",
               ATTORNEY: "RKB's attorney", RKB: "RKB"}
PARTY_ORDER = (OWNER, ROI, CONTRACTOR, TITLE, INSURANCE, ATTORNEY, RKB)

#: When an item is due. ``file`` gates clear to close; ``closing`` gates the first
#: dollar; ``after`` completes the foreclosure file once the papers come back.
FILE, CLOSING, AFTER = "file", "closing", "after"

OPEN, RECEIVED, OK, REJECTED = "open", "received", "ok", "rejected"
DONE = (OK,)

#: The short name a line carries in a list. The full sentence (``label``) says exactly what is asked and is shown when the line is opened.
NAMES = {
    "owner_contact": "Owner's notice address and contact", "occupancy": "Vacant and not owner-occupied (signed at closing)", "owners_all": "All owners and marital status",
    "estate_authority": "Estate papers", "trust_authority": "Trust papers", "llc_authority": "Company papers", "guarantor": "Personal guarantor",
    "mortgage_statement": "Mortgage statement", "payoff_permission": "Authorization to request payoff (signed at closing)", "listing": "Listing agent",
    "mortgage_going": "Owner keeps paying the mortgage", "mortgage_monthly": "Monthly proof the mortgage was paid", "insurance_quote": "Answers for the insurance quote",
    "contract": "Customer agreement (signed at closing)", "purchase_contract": "Purchase contract", "budget": "Builder's cost proposal", "measurement": "Measurement (CubiCasa scan)", "photos": "Photos", "comps": "Comparable sales",
    "schedule": "Completion date and construction schedule", "related": "Related-party statement", "no_work": "No work started",
    "licence": "Contractor's licence", "liability": "Contractor's liability insurance", "workers_comp": "Workers' compensation", "scope": "Proposal sent to the homeowner", "w9": "Form W-9",
    "no_lien": "Contractor lien covenant", "final_lien_release": "Final lien release", "commitment": "Title commitment", "searches": "Judgment, lien and bankruptcy searches", "taxes": "Tax and water certificate",
    "liens_clear": "Other liens cleared", "payoff_letters": "Payoff and reinstatement figures", "foreclosure_status": "Old lender's foreclosure status", "settlement": "Settlement statement",
    "cpl": "Closing protection letter and wire details", "endorsements": "Construction-loan endorsement", "recording": "Deed of trust recorded",
    "notice_of_commencement": "Notice of commencement", "request_for_notice": "Request for notice of sale", "original_note": "Original note to the custodian",
    "recorded_copy": "Recorded deed of trust and loan policy", "insurance": "Insurance binder or EOI naming RKB", "identity": "Patriot Act form to RKB's custodian",
    "arv": "ARV file", "trustee": "Virginia trustee", "budget_look": "Manju Sir's answer on the budget", "exception": "Rakesh Sir's decision",
}

#: Asked for because they help; they never hold the file. Workers' compensation was here until
#: 25 Nov 2026: RKB's letter of 24 Nov on 21st St asks for it (or the written exemption) before closing.
#: The monthly proof of the mortgage payment runs after closing for as long as the loan does, so it is
#: chased on the closing page and never holds anything.
OPTIONAL = ("photos", "comps", "related", "listing", "endorsements", "w9", "insurance_quote", "mortgage_monthly",
            # comes at the sale, months after closing: chased on the closing page, never holding it
            "final_lien_release")

#: A line RKB may allow to come in after closing, on its password, as an exception for one loan
#: (on 21st St, the signed measurement). Never a line the foreclosure file needs, and never one that
#: is about who may sign or whether the lien is good.
MAY_FOLLOW = ("measurement", "photos", "comps", "schedule", "related", "listing", "workers_comp", "w9", "endorsements")

_TRADING = re.compile(r",?\s+(?:trading as|t/a|d/b/a|dba|doing business as)\s+", re.I)

#: Items only a person at RKB may mark done. ROI Blocks compiles the file; RKB verifies it.
RKB_VERIFIES = ("identity", "recording", "licence", "trustee", "budget_look", "exception", "original_note", "request_for_notice",
                "notice_of_commencement", "cpl", "guarantor", "owners_all")
#: Who at RKB answers an item that is one named person's call.
ONLY = {"budget_look": "manjunath", "exception": "rakesh"}

#: Whose licence the work is done under: ROI Blocks' own, or a subcontractor's where ROI Blocks holds none.
OWN, SUB = "roi", "sub"
LICENCE_HOLDERS = {OWN: "ROI Blocks' own licence", SUB: "A subcontractor's licence"}

LENDER_NAME = "RKB Consulting Group, Inc."
LENDER_CLAUSE = "RKB Consulting Group, Inc., its successors and/or assigns (ISAOA/ATIMA), 24 Oak Lane, Roslyn Heights, NY 11577"


def _item(key: str, party: str, label: str, why: str, *, when: str = FILE, file: bool = True, hard: bool = False, foreclosure: bool = False,
          checks: Optional[List[str]] = None, fields: Optional[List[Dict[str, str]]] = None, confirm: Optional[str] = None) -> Dict[str, Any]:
    # Who makes an item "ok": the system's reading of the uploaded paper; a person at
    # RKB (never the party who supplied it); or simply every field being filled.
    verify = "rkb" if key in RKB_VERIFIES else ("reading" if file else "filled")
    return {"key": key, "party": party, "label": label, "why": why, "when": when, "needs_file": file, "hard": hard, "foreclosure": foreclosure,
            "checks": checks or [], "fields": fields or [], "confirm": confirm, "verify": verify, "status": OPEN}


def _f(key: str, label: str, kind: str = "text", optional: bool = False) -> Dict[str, Any]:
    f: Dict[str, Any] = {"key": key, "label": label, "type": kind}
    if optional:
        f["optional"] = True        # shown and kept, but a blank one does not keep the line open
    return f


#: The contractor's own papers: kept on RKB's list once, never asked again on a file that picked the contractor.
CONTRACTOR_PAPERS = ("licence", "liability", "workers_comp", "w9")
#: What the title company does at or after the table and nobody needs to see before it: the Patriot Act form it completes at signing,
#: and who must sign (Wes on Michele, 19 Nov 2026: "Title will determine proper parties needing signing"). On a file that picked its title
#: company these are not asked of anyone. The TITLE PAPERS (commitment, searches, tax certificate, liens cleared, payoff and reinstatement
#: figures, settlement statement, closing protection letter) are NOT here: RKB collects and reads them itself (8 Dec 2026, corrected
#: the same day after they had been marked "handled": a commitment that insured RKB for $59,981 against a $114,329 note was hidden).
TITLE_HANDLES = ("identity", "owners_all")
#: The title company's papers RKB collects. One paper is read once against all of them (``routes.uw_upload``).
TITLE_PAPERS = ("commitment", "searches", "taxes", "liens_clear", "foreclosure_status", "payoff_letters", "settlement", "cpl", "endorsements")
#: Every title paper is due at closing, on the last step, and none holds the file, the documents or the signature (Shivansh, 10 Dec 2026:
#: "the title company things we don't need that at files section time, we need that at the time of closing means at the last section").
#: These are the ones that were asked on the file until then. They are still conditions of the loan, so the commitment letter goes on
#: listing them while they are open; the money stays locked until they are done.
TITLE_CONDITIONS = ("commitment", "searches", "taxes", "liens_clear", "foreclosure_status")


def build(facts: Dict[str, Any], assessment: Optional[Dict[str, Any]] = None, on_file: Optional[Dict[str, Any]] = None) -> List[Dict[str, Any]]:
    a = assessment or E.assess(facts)
    state = (facts.get("state") or "").upper()
    st = S.state_of(state) or {}
    owner = facts.get("owner_kind") or S.INDIVIDUAL
    kind = a["kind"]
    liens = a["money"]["liens"]
    staying = [l for l in liens if not l["payoff_at_closing"]]
    paid_off = [l for l in liens if l["payoff_at_closing"]]
    instrument = st.get("instrument", "Deed of Trust")
    register = st.get("licence_register", "the state contractor licence")
    address = facts.get("address") or "the property"
    out: List[Dict[str, Any]] = []
    add = out.append

    # ------------------------------------------------------------- the owner
    # The notice address: the owner signs it at closing (in the occupancy certification and on the Patriot Act form).
    # No utility bill or other proof: Brian Gallagher, 7 Dec 2026, "The address notice is sufficient".
    add(_item("owner_contact", OWNER, "The owner's notice address (not the property), phone and email",
              "Every notice in a default goes to this address, not to the empty house. The owner signs it at closing; no utility bill or other proof is asked "
              "(Brian Gallagher, 7 Dec 2026: the address notice is sufficient).", file=False, foreclosure=True,
              fields=[_f("mailing_address", "Notice address (not the property)"), _f("phone", "Phone"), _f("email", "Email")]))
    # Vacant and not owner-occupied: what makes this a business loan (Wes on the call of 8 Dec 2026: "that's important
    # because of the commercial aspect of the note"). It is signed at the closing table, in two papers of RKB's set.
    add(_item("occupancy", OWNER, "Signed at closing: the house is vacant and is not owner-occupied",
              "Our loan cannot be made on a home someone lives in. The owner signs this at closing in the business-purpose and non-owner-occupancy affidavit and the "
              "occupancy certification. Brian Gallagher, 7 Dec 2026: these certificates are enough; no separate vacancy statement and no proof of address.",
              when=CLOSING, file=False, hard=True,
              confirm="Confirmed when the owner has signed the business-purpose and non-owner-occupancy affidavit and the occupancy certification at the table."))
    if owner == S.INDIVIDUAL:
        add(_item("owners_all", OWNER, "Every owner on the deed, and marital status", "Everyone on title signs the %s, or it does not bind their share." % instrument, file=False, hard=True, foreclosure=True,
                  fields=[_f("owners", "Full legal name of every owner on the deed"), _f("marital_status", "Marital status of each"), _f("spouse", "Spouse's full name, if married")]))
    elif owner == S.ESTATE:
        note = {"MD": "In Maryland a personal representative may mortgage; the letters must be current and carry no restriction.",
                "VA": "In Virginia a personal representative has no power over the house unless the will gives it: otherwise the heirs sign.",
                "DC": "In DC, a court order or the title insurer's written agreement to insure the personal representative's signature.",
                "FL": "In Florida, the will must give the power to mortgage or the court must authorise it."}.get(state, "")
        add(_item("estate_authority", OWNER, "Estate: letters of administration, the will, and proof the estate is open",
                  "The person signing must have the power to put a lien on the house. " + note, hard=True, foreclosure=True,
                  checks=["Letters of administration name the person who will sign and are still in force", "The estate is open (not closed) on the date of the letters or a later court record",
                          "Nothing in the letters or the will limits the power to mortgage the house", "Every heir is named, or the will is on file"]))
    elif owner == S.TRUST:
        add(_item("trust_authority", OWNER, "Trust: the trust instrument and a certificate of trust",
                  "The trustee needs the power to encumber, not only to sell. On Old Brentford the first paper gave the power to sell only.", hard=True, foreclosure=True,
                  checks=["The trustee who will sign is the current trustee", "The trust gives the trustee power to mortgage or encumber real property, in those words or their equal",
                          "Whether the person who made the trust is living, and whether the trust can be revoked"]))
    elif owner == S.LLC:
        add(_item("llc_authority", OWNER, "Company: articles, operating agreement, certificate of good standing, signed resolution, W-9",
                  "The company must exist, be in good standing, and have authorised this loan.", hard=True, foreclosure=True,
                  checks=["Articles of organization and the operating agreement with every amendment", "Certificate of good standing dated within 30 days",
                          "A resolution signed by every member authorising the loan and naming who signs", "Nothing in the operating agreement limits the power to mortgage",
                          "Form W-9 in the company's name with its EIN"]))
        add(_item("guarantor", OWNER, "Personal guaranty: who guarantees the loan", "A company with one house has nothing else to collect from.", file=False, hard=True, foreclosure=True,
                  fields=[_f("guarantor_name", "Guarantor's full legal name"), _f("guarantor_address", "Home address")]))
    if liens:
        # A recent statement is enough to size the deal: the exact figure to the day (payoff or reinstatement) is the title company's,
        # at closing (Wes on Michele, 27 Oct 2026: "Title will resolve"). Shivansh, 8 Dec 2026: this is real estate, not a parts list.
        # Dated within 30 days (restored the same day: a 15 Oct statement had passed on 8 Dec, with the arrears on the file projected,
        # not read). The lender's reinstatement or payoff quote good through closing does as well, and is better.
        add(_item("mortgage_statement", OWNER, "A statement dated within 30 days for every mortgage on the house, or the lender's reinstatement or payoff quote",
                  "The balance and whether it is paid up to date decide the kind of deal and what RKB pays at closing.", hard=True,
                  checks=["A statement from the lender dated within the last 30 days (today, or the closing date), or the lender's reinstatement or payoff quote good through closing",
                          "The balance", "The monthly payment and any amount past due"]))
    if staying:
        # A document of RKB's set, signed at the table (call of 8 Dec 2026). Rakesh Sir: "the homeowner authorizes us to request
        # the payoff from any mortgage lender ... we can send that blanket statement to anybody"; Wes: title companies use a
        # template for this all the time, and RKB asks KVS (Rikki) for it to mirror. On Tower Road RKB kept chasing the owner for it.
        add(_item("payoff_permission", OWNER, "Signed at closing: the owner's authorization for RKB to request the payoff and the loan's status from any mortgage lender",
                  "RKB sits behind this mortgage. If the owner stops paying it, RKB must know at once and be able to pay it, without chasing the owner (Tower Road).",
                  when=CLOSING, file=False, foreclosure=True,
                  confirm="Confirmed when the owner has signed the Authorization to request payoff and loan information (in RKB's set) at the table."))
        late = [l for l in staying if l["status"] != E.LIEN_CURRENT or l["arrears"] > 0]
        names = " and ".join(l["holder"] for l in staying)
        pay = sum(l["monthly_payment"] for l in staying)
        # Wes on the call of 8 Dec 2026 (Michele Dr, 4 payments missed): "ask them, number one, are you able to make the payments
        # moving forward? And number two, get them to verify, document after each month that they've made the payment."
        add(_item("mortgage_going", OWNER, "The owner's word that %s will be paid every month from closing until the sale%s" % (names, (" (${:,.2f} a month)".format(pay)) if pay else ""),
                  ("The mortgage stays ahead of RKB. %sIf the owner stops paying, RKB either pays it to protect its lien or watches it grow ahead of RKB."
                   % ("It is behind today, and RKB brings it up to date at closing. " if late else "")),
                  file=False, fields=[_f("can_pay", "Can the owner make the payment every month? (yes or no, in the owner's words)"),
                                      _f("from_what", "From what money (pay, rent, other)"), _f("asked_on", "Asked on", "date")]))
        add(_item("mortgage_monthly", OWNER, "Every month after closing: proof that %s was paid that month" % names,
                  "RKB learns of a missed payment the month it happens, not when the lender's notice of default arrives.", when=AFTER,
                  checks=["A statement, payment confirmation or bank record from or to %s" % names, "Shows the month's payment made, with the date"]))
    # The listing: a disclosure signed at closing (call of 8 Dec 2026). Wes: "I understand that after this property is renovated it is
    # to go on the market and be listed by X listing agent ... or any other listing agent who may be hired". Rakesh Sir: "and you have
    # our permission to contact the listing agent to get access to the property". It is in the acknowledgment of RKB's set.
    add(_item("listing", OWNER, "The listing agent expected to sell the house (the owner signs at closing that it will be listed by this agent or any other agent hired)",
              "The loan is repaid from the sale. The owner also allows RKB to contact the listing agent and get into the house.", file=False,
              fields=[_f("agent", "Listing agent"), _f("brokerage", "Brokerage", optional=True)]))
    # What Goosehead (Eric Smalls) asks before it can quote (his email of 7 Dec 2026). The owner's date of birth goes from the
    # owner to Eric directly and is never typed here.
    add(_item("insurance_quote", OWNER, "What the insurance agent needs to quote the house (Eric Smalls, Goosehead, 7 Dec 2026)",
              "A new policy is needed on almost every house (Wes, 8 Dec 2026). The owner's date of birth goes from the owner straight to the agent, never here.",
              file=False, fields=[_f("name", "Owner's name"), _f("llc_name", "LLC name, if any", optional=True), _f("mailing_address", "Mailing address"),
                                  _f("phone", "Phone"), _f("email", "Email"), _f("property_address", "Property address"), _f("value", "Property value or purchase price"),
                                  _f("rehab_budget", "Rehab budget"), _f("scope_of_work", "Scope of work"), _f("how_long", "How long the work will take"),
                                  _f("contractor", "Contractor's name"), _f("roof_age", "Age of the roof, if known", optional=True), _f("acv_or_rcv", "ACV or RCV")]))

    # ------------------------------------------------------------- Wes · ROI Blocks
    # ROI Blocks' agreement still gives ROI Blocks a lien (7.3), bars other financing (7.2) and sends disputes
    # to arbitration (10.10). That is not a reason to send it back: the Amendment in the loan set deletes
    # those sections by number at closing (21st St, 24 Nov 2026). What the reading checks is that the
    # numbers the Amendment names are the right ones, and that the agreement is signed and dated.
    contract_checks = ["The property address is exactly %s" % address, "The owner named is the owner on the deed",
                       "Signed by the owner, with the date of signing",
                       "Section 7.2 is the clause barring other financing, section 7.3 is ROI Blocks' lien clause, and section 10.10 is the arbitration clause "
                       "(the Amendment signed at closing deletes them by these numbers)",
                       "The contract price is stated and matches the note amount"]
    # Maryland's lien notice and three-day right to cancel are for a person's own home-improvement contract, not for a company's.
    contract_checks += [x for x in st.get("contract_must_have") or [] if not (owner == S.LLC and "right to cancel" in x)]
    # Whose licence the work is done under (2026-11-23). ROI Blocks uses its own where it holds one;
    # where it holds none, the work is done under a subcontractor's (308 E 21st St: Duwayne Tutt's).
    holder = facts.get("licence_holder")
    contractor = str(facts.get("contractor_name") or "").strip()
    if holder == SUB:
        contract_checks.append("The contract names the subcontractor whose licence the work is done under%s, and the licence number on it is that subcontractor's"
                               % ((" (%s)" % contractor) if contractor else ""))
    # Signed in ink at the closing table with the Amendment (Wes on Michele, 27 Oct and 4 Dec 2026: "Proposal is not contract. That will be
    # signed in ink at closing"). Nothing to chase before it: the Amendment signed at the same table deletes ROI Blocks' lien and arbitration clauses.
    add(_item("contract", ROI, "Customer agreement signed in ink by the owner at closing, with the Amendment",
              "The note is given for the contract price. The clauses that give ROI Blocks a lien and send disputes to arbitration are deleted by the Amendment signed at the same table.",
              when=CLOSING, file=False, hard=True,
              confirm="Confirmed when the owner has signed the customer agreement and the Amendment at the table."))
    del contract_checks
    if E.is_purchase(facts):
        # A fix and flip (Rakesh Sir's list to Wes for Walbrook, 1 Dec 2026): the signed purchase contract comes first.
        price = E._n(facts.get("purchase_price"))
        add(_item("purchase_contract", ROI, "Signed purchase contract: the price, the deposit, the settlement date, and any as-is terms or contingencies",
                  "RKB funds a purchase only on the signed contract, at a price the 65% rule allows.", hard=True,
                  checks=["Signed by the seller and by the buyer named on this file", "The property address is exactly %s" % address,
                          ("The price is ${:,.2f}, the purchase price on this file".format(price)) if price else "The purchase price is stated",
                          "The deposit and the settlement date are stated", "Any as-is terms and contingencies are stated"]))
    # $0 lines (call of 8 Dec 2026). Rakesh Sir: a $0 line can say "this work is done, inside the line above"; in time the
    # proposal should be categories and subcategories. Wes: until then, a $0 line carries a note saying which line it is
    # included in, so that a figure that was simply forgotten still shows up.
    # Shivansh, 8 Dec 2026: "just we have to get the builder's cost proposal that's it and in that 0 dollar means it has been included in
    # above work, this is real estate we cannot be very fine". So the paper is the builder's cost proposal, and nothing more is checked on it.
    add(_item("budget", ROI, "The builder's cost proposal", "Draws are measured against the builder's cost, never against the price to the owner. A $0 line is work "
              "included in the lines above it.", checks=["The builder's cost proposal for this house, with its total"]))
    # The measurement (call of 8 Dec 2026). Wes: CubiCasa asks you to confirm the address and geolocates where you measure, so a
    # signature adds nothing; "if it's not CubiCasa, then we need somebody to sketch one out and sign it". Agreed.
    add(_item("measurement", ROI, "Measurement: a CubiCasa scan of this house (no signature needed), or a sketch signed by whoever measured. Square feet above and below grade, beds and baths",
              "The value, the insurance and the budget all rest on the area.", hard=True,
              # Not fine-grained (Shivansh, 8 Dec 2026): the CubiCasa scan of the house, with its area, is the measurement.
              checks=["A CubiCasa floor plan or scan of the house (no signature or address needed on it), or a sketch signed by whoever measured",
                      "The area of the house is shown"]))
    add(_item("photos", ROI, "Photos today: every room, basement, roof, mechanicals, outside", "The starting condition, before a dollar is spent. Inspection photos taken "
              "in Buildertrend are brought onto the file by RKB, so they need not be uploaded here.",
              checks=["Dated", "Kitchen, every bathroom, basement, roof, furnace or boiler, electrical panel, water heater, each side of the outside"]))
    if not facts.get("arv_analysis_id"):
        # Wes, 7 Dec 2026: "Using RKB analysis. No CMA required. Only required if refuting RKB valuation." With RKB's own ARV
        # file on the deal, comparable sales are not asked again.
        add(_item("comps", ROI, "Closed comparable sales", "Our ARV stands on sold prices, not asking prices.",
                  checks=["At least three closed sales", "Within about a mile and six months", "Renovated, of similar size"]))
    # The draw schedule (call of 8 Dec 2026). Wes: build a construction schedule in Buildertrend (demo first, then HVAC ...), send it,
    # and RKB maps the proposal onto it to make its own draw schedule and cash flow, "as opposed to asking the contractor".
    add(_item("schedule", ROI, "Completion date, who pulls the permits, and the construction schedule (the order of the work, from Buildertrend)",
              "A stalled job earns interest against a house worth less than when it started. RKB makes the draw schedule and its cash-flow view from the "
              "construction schedule and the proposal.", file=False,
              fields=[_f("completion_date", "Work complete by", "date"), _f("permits_by", "Permits pulled by"),
                      _f("construction_schedule", "Order of the work, phase by phase, with weeks (Buildertrend's schedule)", optional=True)]))
    add(_item("related", ROI, "Related-party statement", "Who owns the contractor, and who is paid what from this deal.", file=False,
              fields=[_f("statement", "Any tie between ROI Blocks, the contractor, the agent and the owner; or 'none'")]))
    add(_item("no_work", ROI, "No work has started and no materials are on site", "Work before the %s is recorded can put a contractor's lien ahead of RKB. %s" % (instrument.lower(), st.get("mechanics_lien", "")),
              when=CLOSING, file=False, hard=True, confirm="ROI Blocks and the contractor each confirm, on the day of recording, that no work has been done and nothing delivered."))

    # ------------------------------------------------------------- the contractor
    unlicensed = "An unlicensed contractor's contract may be void, and with it the price our note stands on."
    named = (": %s" % contractor) if contractor else " entered on this line"
    if holder == SUB:
        lic_label = "Subcontractor's licence the work is done under: exact legal name and licence number (%s)" % register
        lic_why = "ROI Blocks holds no licence of its own here, so the work is done under the subcontractor's. " + unlicensed
        lic_name, lic_check = "Subcontractor's exact legal name, as on the licence", "The licence is in the name of the subcontractor%s (as the licensee or its trade name)" % named
    elif holder == OWN:
        lic_label, lic_why = "ROI Blocks' own licence: exact legal name and licence number (%s)" % register, unlicensed
        lic_name, lic_check = "Exact legal name, as on the licence", "The licence is in the name of ROI Blocks, the name on the contract"
    else:
        lic_label, lic_why, lic_name = "Exact legal name and licence number: " + register, unlicensed, "Exact legal name"
        lic_check = ("The licence is in the name of the contractor%s (as the licensee or its trade name)" % named) if contractor else "The name on the licence is the name on the contract"
    # The contractor's licence, insurance and W-9 are RKB's back office (call of 8 Dec 2026, Wes: "this should be something hidden
    # from us ... you guys should have all this stuff already"). They come from RKB's contractor list when the file names one.
    lic_why += " RKB keeps this on its contractor list and fills it from there."
    add(_item("licence", RKB, lic_label, lic_why, hard=True,
              # The expiry date and the address are printed in the papers: a licence that runs out before the work
              # is done stops the draws until it is renewed (Construction Draw Agreement 2.4).
              fields=[_f("legal_name", lic_name), _f("licence_number", "Licence number"), _f("expires_on", "Licence expires on", "date"), _f("address", "Address on the licence"),
                      _f("checked_on_register", "Looked up on the state register on", "date"), _f("checked_by", "Looked up by")],
              checks=["Licence is active and not expired", lic_check]))
    # The liability certificate names RKB and this house, so the contractor sends one for each job: it stays the contractor's line.
    # When another company does the work under the licensed contractor (Michele Dr: David under LP), its own certificate is asked too.
    performer = str(facts.get("performer_name") or "").strip()
    crew = performer if performer and performer.lower() != contractor.lower() else ""
    add(_item("liability", CONTRACTOR, "Liability certificates naming RKB, for this house: %s" % (("%s, and %s who does the work" % (contractor or "the contractor", crew)) if crew else (contractor or "the contractor")),
              "An injury or damage on site must not land on the lender.",
              checks=(["A certificate for each: %s and %s" % (contractor or "the contractor", crew)] if crew else []) + ["$1,000,000 each occurrence and $2,000,000 aggregate, or more",
                      "%s, ISAOA/ATIMA, is named as additional insured (being the certificate holder is not enough)" % LENDER_NAME,
                      "The certificate refers to the property, %s" % address, "In force through the completion date"]))
    add(_item("workers_comp", RKB, "Contractor's workers' compensation, or the state's written exemption", "Required by law where the contractor has employees.",
              checks=["Certificate in force, or the exemption document"]))
    # The scope (call of 8 Dec 2026). The contractor sends its proposal on its own letterhead by email; ROI Blocks amends it and
    # sends it back as a purchase order in Buildertrend; the contractor accepts the purchase order there. Rakesh Sir: no signature
    # is needed "as long as it comes from them as an email to us" and the email chain is kept (an .eml download is fine); RKB then
    # writes to the contractor that its funding rests on that proposal, accepted by it. It carries the contractor's prices, so it
    # goes with Schedule 2 and is never attached to a paper the owner signs.
    # Changed again the same day (Shivansh, 8 Dec 2026): "in the contractor's proposal we need that proposal which is sent to homeowner or
    # retail and we do not need the buildertrend approval for it now". So the paper is the retail proposal the owner received.
    person = _TRADING.split(contractor, maxsplit=1)[0].strip() if len(_TRADING.split(contractor, maxsplit=1)) == 2 else ""
    add(_item("scope", ROI, "The proposal sent to the homeowner (the retail proposal)",
              "It is the work and the price the owner agreed to, which the note and the customer agreement stand on.", hard=True,
              checks=["The proposal sent to the homeowner for this house, with the work and the price"]))
    add(_item("w9", RKB, "Contractor's Form W-9", "RKB pays the contractor directly.", checks=["Name matches the licence", "Tax number present"]))
    add(_item("no_lien", CONTRACTOR, "No-lien and subordination covenant signed by ROI Blocks and the contractor",
              "Whatever they are owed stands behind RKB's lien. Signed before the %s is released for recording." % instrument.lower(), when=CLOSING, hard=True, foreclosure=True,
              checks=["Signed by ROI Blocks and by the contractor, notarized", "Says any lien or claim of theirs is behind RKB's %s, including later draws" % instrument.lower()]))
    # Lien releases (call of 8 Dec 2026). Wes: a partial lien release goes with every payment (a standard paper, sent, not signed),
    # and a full one, signed, when the last money is paid. Wes is sending Buildertrend's lien release to copy.
    add(_item("final_lien_release", CONTRACTOR, "Final lien release signed by the contractor, before the last 10% held back is paid",
              "Once it is signed, nobody who worked on the house can lien it for this job. A partial lien release goes with each payment before that.",
              when=AFTER,
              checks=["Signed by the contractor, for %s" % address, "Releases every lien right for all work and materials on this job, for the total paid"]))

    # ------------------------------------------------------------- the title company
    position = "second" if staying else "first"
    # The title company's papers follow the NOTE. On 21st St they were made for the smaller amount RKB funds
    # ($99,861.00 against a note of $120,304.86) with a lender fee charged to the owner and $5,027.22 due from
    # him, because that is what RKB had written to the title company. These checks catch each of those.
    note = "${:,.2f}".format(a["money"]["principal"])
    fee_charged = E._n(a["rule_65"].get("points")) > 0
    signer = str(facts.get("signer_name") or "").strip()
    # The TITLE PAPERS (8 Dec 2026). The title company prepares them and RKB collects them from it directly (call of 8 Dec 2026, Wes:
    # "that's going to be something that, Rakesh, you guys are going to work directly with"; the searches "should all come in the title
    # company"); Wes is never asked for them. RKB still reads each one: it is how RKB knows it will be insured, for how much and where,
    # and what must be cleared. They are split into sub-lines because title companies send them in pieces (Michele Dr: pre-title docs,
    # then a commitment, then an affidavit), and one paper the title company sends is read once and ticks every sub-line it covers.
    # All of them are due at closing (10 Dec 2026): they are asked on the last step and hold the money, never the file.
    staying_names = " and ".join(l["holder"] for l in staying)
    title_checks = ["Proposed insured reads exactly: %s, its successors and/or assigns" % LENDER_NAME,
                    "Amount of insurance is the note amount, %s, or more" % note,
                    ("RKB's lien is insured in second position: %s stays as an exception RKB takes subject to" % staying_names) if staying else "RKB's lien is insured in first position",
                    "The owner shown is the person or company signing",
                    "Dated within 30 days of closing, or brought down to the closing date"]
    if owner != S.INDIVIDUAL:
        title_checks.append("The signer for the owner%s, and the signer's title, read the same as in the loan documents" % ((" (%s)" % signer) if signer else ""))
    if state == "MD":
        title_checks.append("Ground rent: none, or redeemed and insured as fee simple")
    add(_item("commitment", TITLE, "Title commitment: RKB insured, for the note amount, in the right position",
              "It says who owns the house, what is against it, and that RKB's lien can be insured where we expect. The documents are written from it.",
              when=CLOSING, hard=True, foreclosure=True, checks=title_checks))
    add(_item("searches", TITLE, "Judgment, lien and bankruptcy searches on every signer",
              "A judgment or a bankruptcy against a signer can sit ahead of RKB or stop the loan. The title company runs them; they often come with the commitment.",
              when=CLOSING, hard=True, checks=["Run on every person signing%s" % (" and on the company" if owner == S.LLC else ""), "Clear, or every item is to be paid at closing", "No open bankruptcy"]))
    add(_item("taxes", TITLE, "Property tax, water and city-lien certificate", "Taxes and city charges come ahead of every lender.", when=CLOSING, hard=True,
              checks=["No tax sale and no tax-sale certificate outstanding", "Taxes, water and city charges paid, or paid on the settlement statement"]))
    add(_item("liens_clear", TITLE, "Every other lien on the title cleared", "Anything else recorded against the house (an old deed of trust, a financing statement, "
              "a judgment) is released at closing or insured over in writing, or it sits ahead of RKB.", when=CLOSING, hard=True, foreclosure=True,
              checks=["Each lien or financing statement on the title other than %s is released at closing, or the title company confirms in writing that it insures over it"
                      % (staying_names or "RKB's own")]))
    late = [l for l in staying if l["arrears"] > 0 or l["status"] != E.LIEN_CURRENT]
    if paid_off or late:
        figs = (["Payoff letter from %s good through the closing date, for the amount to the day" % l["holder"] for l in paid_off] +
                ["Reinstatement quote from %s good through the closing date: every missed payment, late fee and charge" % l["holder"] for l in late])
        add(_item("payoff_letters", TITLE, "Payoff and reinstatement figures from the lenders, good through closing",
                  "A mortgage paid off must be released, not just paid; one brought up to date must be cured to the dollar.", when=CLOSING, hard=True, foreclosure=True,
                  checks=figs + ["The settlement statement pays exactly these amounts"]))
    if kind == E.KIND_C:
        add(_item("foreclosure_status", TITLE, "Written status of the old lender's foreclosure, with any sale date", "RKB must close before a sale date, with time to spare.", when=CLOSING, hard=True,
                  checks=["From the lender or its foreclosure attorney", "Says whether a sale is set, and when"]))
    add(_item("settlement", TITLE, "Settlement statement for RKB's approval", "No loan money goes to the owner, and every fee is one we agreed.", when=CLOSING, hard=True,
              checks=["Lender is %s" % LENDER_NAME, "The loan amount shown is the note amount, %s" % note, "Cash to the borrower is $0.00",
                      ("The lender's loan fee shown is the fee in the note" if fee_charged else "No lender loan fee, origination fee or points are charged to the borrower"),
                      "Nothing is due from the borrower at closing: the closing costs are paid from RKB's wire",
                      "Recording tax is worked out on the note amount, and the recording fees are shown",
                      "The borrower's name, signer and mailing address are those in the file%s" % ((" (%s)" % facts["borrower_address"]) if facts.get("borrower_address") else ""),
                      "Every payoff matches its payoff letter"]))
    add(_item("cpl", TITLE, "Closing protection letter and the agent's wire instructions", "The insurer stands behind the settlement agent who holds our money.", when=CLOSING,
              checks=["Closing protection letter addressed to %s" % LENDER_NAME, "Wire instructions on the agent's letterhead"],
              fields=[_f("wire_confirmed_by_phone", "Wire details confirmed by phone with", "text"), _f("wire_confirmed_on", "On", "date")]))
    add(_item("endorsements", TITLE, "Construction-loan endorsement agreed in writing", "Later draws must be insured in the same position as the first dollar.", when=CLOSING,
              checks=["The insurer's written agreement to issue the construction-loan (ALTA 32 family) endorsement, and what it asks of RKB"]))
    add(_item("recording", TITLE, "The %s is recorded" % instrument.lower(), "No money moves, and no work starts, until this is confirmed.", when=CLOSING, file=False, hard=True, foreclosure=True,
              fields=[_f("recorded_on", "Recorded on", "date"), _f("reference", "Book and page, or instrument number"), _f("confirmed_by", "Confirmed by (at the title company)")]))
    if state == "FL":
        add(_item("notice_of_commencement", TITLE, "Notice of commencement recorded after the mortgage", "In Florida the order is mortgage, then the notice, then money. Any other order can put contractors ahead of RKB.",
                  when=CLOSING, hard=True, foreclosure=True, fields=[_f("recorded_on", "Recorded on", "date"), _f("reference", "Official records book and page")]))
    if state == "MD" and staying:
        add(_item("request_for_notice", TITLE, "Request for notice of sale recorded", "If the first lender forecloses, RKB is told in time to act.", when=AFTER, file=False, foreclosure=True,
                  fields=[_f("recorded_on", "Recorded on", "date"), _f("reference", "Book and page")]))
    add(_item("original_note", TITLE, "Original signed note sent to RKB's custodian", "A foreclosure needs the original note. A copy is not enough.", when=AFTER, file=False, foreclosure=True,
              fields=[_f("sent_on", "Sent on", "date"), _f("tracking", "Courier tracking number"), _f("received_by", "Received by")]))
    add(_item("recorded_copy", TITLE, "Recorded %s and the final loan policy" % instrument.lower(), "The recorded instrument and the policy are the first two papers of any foreclosure.", when=AFTER, foreclosure=True,
              checks=["Recording stamp with book and page or instrument number", "Loan policy names %s, in %s position, for at least the note amount" % (LENDER_NAME, position)]))

    # ------------------------------------------------------------- insurance
    # Before closing, not at settlement (Rakesh Sir to Wes, 8 Dec 2026): RKB funds nothing until the policy is in place. A binder
    # or the agent's evidence of insurance (EOI) is enough (his signing list of 7 Dec 2026); a quote is not.
    add(_item("insurance", INSURANCE, "Insurance binder or evidence of insurance (EOI) naming RKB, before closing", "If the house burns, the cheque comes to RKB. RKB funds nothing until "
              "the policy is in place, so it cannot wait for the settlement.", hard=True, foreclosure=True,
              checks=["A binder, an evidence of insurance (EOI) or a declarations page. A quote is not enough",
                      "Named insured is the owner on the deed", "Mortgagee and lender's loss payee, on the one policy, reads exactly: " + LENDER_CLAUSE,
                      "Builder's risk, or a dwelling policy that allows the house to be vacant and under renovation, with premises liability",
                      "The dwelling or builder's risk limit is at least RKB's note amount", "In force from closing to the maturity date or later, with the premium paid or paid at closing"]))

    # ------------------------------------------------------------- identity: the Patriot Act form
    # Call of 8 Dec 2026, Rakesh Sir: "let's not send it to Brian ... let it go to the custodian. It's the whole closing package [that] go[es] to
    # the custodian", and if it ever comes to a foreclosure Brian gets everything from the custodian. The form asks the full name, date of birth,
    # Social Security or tax number and current physical address (Rakesh Sir on the call); title completes it at signing (Rikki, 4 Dec 2026)
    # and its post-closer sends it encrypted (Rikki, 7 Dec 2026). Brian, 7 Dec 2026: signing it is enough for the address.
    who = "every signer" + (" and the guarantor" if owner == S.LLC else "")
    add(_item("identity", TITLE, "ID verification / Patriot Act form for %s: completed by the title company at signing and sent, with the copy of the ID and the closing package, "
              "securely to RKB's custodian" % who,
              "A foreclosure cannot be filed without the borrower's Social Security number and date of birth (the military-service search). On Euclid they were never "
              "collected. They are never sent to RKB, never kept in the settlement file and never typed here.", when=CLOSING, file=False, hard=True, foreclosure=True,
              confirm="Sent by the title company's post-closer, encrypted, to RKB's custodian with the closing package. Do not type or upload the numbers here.",
              fields=[_f("sent_on", "Sent to the custodian on", "date"), _f("sent_by", "Sent by (at the title company)"), _f("received_by", "Received by (at the custodian)")]))

    # ------------------------------------------------------------- RKB
    add(_item("arv", RKB, "ARV file", "The value every test rests on.", file=False, fields=[_f("analysis_id", "ARV file")]))
    if state == "VA":
        t = st.get("trustee") or {}
        item = _item("trustee", RKB, "A Virginia trustee is named", "Virginia requires the trustee to be a Virginia resident or company. A trustee from another state can undo a sale. "
                     "Our recorded Virginia deeds of trust name %s." % (t.get("name") or "no one yet"), file=False, hard=True, foreclosure=True,
                     fields=[_f("trustee_name", "Trustee"), _f("trustee_address", "Virginia address")])
        item["values"] = {"trustee_name": t.get("name") or "", "trustee_address": t.get("address") or ""}   # offered, not confirmed: a person at RKB still marks it
        add(item)
    if a.get("person_checks"):
        add(_item("budget_look", RKB, "Manju Sir: can this budget finish the work?", " ".join(a["budget"]["looks"]), file=False,
                  fields=[_f("answer", "Yes or no, and why")]))
    if a["verdict"] == E.EXCEPTION:
        add(_item("exception", RKB, "Rakesh Sir's decision on the exception", a["headline"], file=False, hard=True, fields=[_f("decision", "Approved or not, and on what terms")]))
    # A state whose sheet Claude wrote and RKB approved: the papers that state adds.
    extra = {}
    for l in S.EXTRA_LINES.get(state) or []:
        item = _item(l["key"], l["party"], l["label"], l.get("why") or "", when=l["when"], file=bool(l.get("needs_file")), foreclosure=bool(l.get("foreclosure")), checks=l.get("checks") or [],
                     fields=[] if l.get("needs_file") else [_f("record", "What was done, by whom and when")])
        item["added_for_state"] = st.get("name") or state
        extra[l["key"]] = l
        add(item)
    for i in out:
        i["may_follow"] = i["key"] in MAY_FOLLOW and i["when"] == FILE and not i["foreclosure"]
        i["required"] = bool(extra[i["key"]].get("required", True)) if i["key"] in extra else i["key"] not in OPTIONAL
        if i["key"] in extra:
            i["name"] = extra[i["key"]]["name"]
            continue
        i["name"] = NAMES.get(i["key"], i["label"])
        if instrument == "Mortgage":
            i["name"] = i["name"].replace("Deed of trust recorded", "Mortgage recorded").replace("Recorded deed of trust", "Recorded mortgage")
    _from_the_lists(out, facts, on_file or {})
    return out


def _from_the_lists(items: List[Dict[str, Any]], facts: Dict[str, Any], on_file: Dict[str, Any]) -> None:
    """A contractor and a title company picked from RKB's list are not asked again for what the list covers (Shivansh, 8 Dec 2026:
    "when we have the LP as the contractor then why we are asking for the contractor things again in files and same goes with title company")."""
    from .directory import _day, papers
    c, p, t = on_file.get("contractor") or {}, on_file.get("performer") or {}, on_file.get("title") or {}
    until = _day(facts.get("completion_date"))
    if c:
        have = papers(c, until)
        crew = papers(p, until) if p and p.get("entry_id") != c.get("entry_id") else None
        who = c.get("short") or c.get("company") or "the contractor"
        for i in items:
            if i["key"] not in CONTRACTOR_PAPERS:
                continue
            got = have[i["key"]]
            if i["key"] == "liability" and crew is not None:
                got = ("%s: %s; %s: %s" % (who, got, p.get("short") or p.get("company"), crew["liability"])) if got and crew["liability"] else None
            # Never a request on the file: either the list holds it, or the gap is RKB's to fill on the list.
            i["required"] = False
            i["list"] = {"who": who, "has": got}
            i["name"] = "%s · %s" % (NAMES.get(i["key"], i["name"]), ("on RKB's list" if got else "not on RKB's list yet"))
    if t:
        by = t.get("short") or t.get("company") or "the title company"
        for i in items:
            if i["key"] in TITLE_HANDLES:
                i["required"] = False
                i["handled_by"] = by
                i["name"] = "%s · %s handles it" % (NAMES.get(i["key"], i["name"]), by)
                if i["when"] == FILE:
                    i["when"] = CLOSING     # the title company's work: shown with its other things at closing, never on the file (10 Dec 2026)


def merge(old: List[Dict[str, Any]], new: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Rebuild the list after the facts change, keeping everything people already did.
    An item that no longer applies is dropped; a new one starts open."""
    by_key = {i["key"]: i for i in old or []}
    out = []
    for item in new:
        prev = by_key.get(item["key"])
        if prev:
            for k in ("status", "values", "files", "reading", "reason", "history", "updated_at", "updated_by", "confirmed", "deferred", "from_list", "answers"):
                if k in prev:
                    item[k] = prev[k]
        if item.get("deferred") and item["when"] == FILE:
            item["when"] = AFTER        # allowed to follow the closing: it no longer holds the file, and is chased on the closing page
        out.append(item)
    return out


def set_status(item: Dict[str, Any], status: str, *, by: str, reason: Optional[str] = None) -> None:
    if status == REJECTED and not (reason or "").strip():
        raise ValueError("a reason is needed")
    now = datetime.now(timezone.utc)
    item.setdefault("history", []).append({"at": now, "by": by, "from": item.get("status"), "to": status, "reason": reason})
    item["status"] = status
    item["reason"] = reason if status == REJECTED else None
    if status != OK:
        item.pop("confirmed", None)
    item["updated_at"], item["updated_by"] = now, by


def _left(items: List[Dict[str, Any]], when: str) -> List[Dict[str, Any]]:
    return [i for i in items if i["when"] == when and i.get("required", True) and i.get("status") not in DONE]


STEPS = ("Property and cost", "Quick check", "Remaining details", "The file", "Documents", "Review and sign", "Closing")


def gates(items: List[Dict[str, Any]], assessment: Dict[str, Any], *, details_missing: Optional[List[str]] = None,
          more_missing: Optional[List[str]] = None, documents: Optional[Dict[str, int]] = None, signed: bool = False) -> Dict[str, Any]:
    """Where the file stands on the seven steps, and exactly what holds each one.

    1 Property and cost: the property, the builder's cost, the mortgage.   2 Quick check: the rules pass.
    3 Remaining details: the owner, the work, the loan, the closing.       4 The file: every compulsory line done.
    5 Documents: every one ticked by Rakesh Sir.   6 Review and sign: signed.   7 Closing: recorded, and the papers back.

    The file and the documents open once the remaining details are in (the list of papers depends on
    who owns the house). Review and sign opens only when steps 1 to 5 are complete; closing only
    after the signature."""
    def names(xs):
        return [{"key": i["key"], "party": i["party"], "name": i.get("name") or i["label"], "label": i["label"], "status": i.get("status")} for i in xs]
    docs = documents or {"total": 0, "approved": 0}
    file_left, closing_left, after_left = _left(items, FILE), _left(items, CLOSING), _left(items, AFTER)
    # A state RKB has not lent in holds the file shut until its rules are written and approved.
    verdict_ok = assessment.get("verdict") in (E.FITS, E.EXCEPTION) and not assessment.get("new_state")
    done = [not (details_missing or [])]
    done.append(done[0] and verdict_ok)
    done.append(done[1] and not (more_missing or []))
    done.append(done[2] and not file_left)
    done.append(done[3] and docs["total"] > 0 and docs["approved"] == docs["total"])
    done.append(done[4] and signed)
    done.append(done[5] and not closing_left and not after_left)
    step = next((n + 1 for n, d in enumerate(done) if not d), len(STEPS))
    opens = [True, done[0], done[1], done[2], done[2], done[4], done[5]]
    kit = [i for i in items if i.get("foreclosure")]
    kit_left = [i for i in kit if i.get("status") != OK]
    by_party: Dict[str, Dict[str, int]] = {}
    for i in items:
        if i["when"] != FILE:
            continue
        p = by_party.setdefault(i["party"], {"total": 0, "done": 0, "compulsory_left": 0})
        p["total"] += 1
        p["done"] += 1 if i.get("status") in DONE else 0
        p["compulsory_left"] += 1 if i.get("required", True) and i.get("status") not in DONE else 0
    counts = {s: sum(1 for i in items if i["when"] == FILE and i.get("status") == s) for s in (OPEN, RECEIVED, OK, REJECTED)}
    on_word = [i for i in items if (i.get("confirmed") or {}).get("without_paper")]
    return {"step": step, "steps": [{"n": n + 1, "name": STEPS[n], "done": done[n], "open": opens[n]} for n in range(len(STEPS))],
            "verdict_ok": verdict_ok, "details_missing": details_missing or [], "more_missing": more_missing or [], "file_complete": done[3], "documents": docs,
            "ready_to_sign": done[4], "signed": signed, "can_fund": done[5] and not closing_left,
            "waiting_file": names(file_left), "waiting_closing": names(closing_left), "waiting_after": names(after_left),
            "optional_open": names([i for i in items if not i.get("required", True) and i.get("status") not in DONE]),
            "counts": counts, "confirmed_on_rkbs_word": names(on_word), "allowed_after_closing": names([i for i in items if i.get("deferred")]),
            "foreclosure_file": {"total": len(kit), "held": len(kit) - len(kit_left), "missing": names(kit_left), "complete": not kit_left},
            "by_party": by_party}
