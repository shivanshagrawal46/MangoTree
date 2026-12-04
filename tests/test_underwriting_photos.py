"""The kind of deal (fund the renovation only, or purchase then renovate), the photos of the house and
their reading, and the record a file's chat answers from (4 Dec 2026)."""
from __future__ import annotations

from datetime import datetime, timezone

import mongomock
import pytest

from mangotree.underwriting import checklist as C, engine as E, photos as PH, records as R, store as st


class FakeMongo:
    def __init__(self):
        self.db = mongomock.MongoClient().db
        self.artifacts = self.db["artifacts"]


WES = {"user_id": "wes", "name": "Wes", "role": "contractor", "side": "contractor"}
WALBROOK = {"address": "1908 Walbrook Ave, Baltimore, MD 21217", "state": "MD", "county": "Baltimore City", "arv": 160000, "sqft_above": 1200, "builder_cost": 45000,
            "has_mortgage": False}


def test_a_purchase_is_counted_as_the_purchase_price_plus_the_renovation():
    # "Purchase price plus renovation must stay within 65% of ARV" (Rakesh Sir to Wes, 1 Dec 2026)
    plain = E.assess(WALBROOK)
    assert plain["deal"] == E.RENOVATION and plain["rule_65"]["max_purchase"] is None and not plain["money"]["buying"]
    assert E.details_missing(dict(WALBROOK, deal="purchase")) == ["Purchase price of the house"]
    assert E.assess(dict(WALBROOK, deal="purchase"))["verdict"] == E.INCOMPLETE
    a = E.assess(dict(WALBROOK, deal="purchase", purchase_price=50000))
    assert a["verdict"] == E.FITS and a["rule_65"]["exposure"] == 95000 and a["rule_65"]["max_purchase"] == 59000 and a["kind_label"].startswith("Purchase")
    assert [p["label"] for p in a["rule_65"]["parts"] if p["amount"]] == ["Purchase price of the house", "Renovation: the builder's cost, in full"]
    # what is not set for a purchase is not assumed: ROI Blocks' share is not worked out
    assert a["money"]["roi_at_closing"] == 0 and not a["money"]["commission"]["known"] and a["money"]["commission"]["not_set"]
    assert any("Not set yet for a purchase" in n for n in a["notices"])
    over = E.assess(dict(WALBROOK, deal="purchase", purchase_price=70000))
    assert over["verdict"] == E.DOES_NOT_FIT and "65% rule" in over["reasons"][0]


def test_a_purchase_asks_for_the_purchase_contract_and_its_loan_papers_wait_for_the_terms():
    s = st.UwStore(FakeMongo())
    doc = st.create(s, dict(WALBROOK, deal="purchase", purchase_price=50000, owner_kind="llc", owner_name="Buyer LLC", owner_lives_there=False, scope="moderate",
                            contingency=4500, measured=True, contract_price=110000, closing_costs=0, interest="free_6"), WES)
    keys = {i["key"]: i for i in doc["items"]}
    assert keys["purchase_contract"]["hard"] and any("$50,000.00" in c for c in keys["purchase_contract"]["checks"])
    assert "purchase_contract" not in {i["key"] for i in C.build(WALBROOK)}
    assert doc["gates"]["more_missing"] == []
    with pytest.raises(st.Refused, match="purchase"):
        st.make_documents(doc, WES)
    assert st.clean_facts({"deal": "something else"})["deal"] is None


def test_photos_are_kept_once_and_a_reading_is_never_better_than_its_findings():
    doc = {"facts": dict(WALBROOK), "photos": []}
    rows = [{"sha256": "a" * 64, "name": "1.jpg"}, {"sha256": "b" * 64, "name": "2.jpg"}]
    assert PH.add(doc, rows) == 2 and PH.add(doc, rows + [{"sha256": "c" * 64}]) == 1 and len(doc["photos"]) == 3
    raw = {"summary": "s", "work_level": "light", "occupied": "vacant", "scope_fits": "yes", "matches": "matches", "matches_why": "w",
           "areas": [{"area": "Kitchen", "photos": [1, 9], "condition": "good", "what_it_shows": "new"}],
           "red_flags": [], "missing_from_proposal": [], "not_photographed": ["Roof"], "questions": ["q"],
           "proposal_lines": [{"line": "Flooring", "amount": "$5,800", "verdict": "already_done", "photos": [2], "why": "new floors"}]}
    r = PH.tidy(raw, photos=doc["photos"], read=[1, 2], unread=[3], proposal="bid.pdf")
    assert r["matches"] == PH.LOOK and r["word"] == "For a person to look"         # a line for work already done is never "matches"
    assert r["areas"][0]["photos"] == [1] and r["photos_unread"] == [3]             # photo 9 does not exist
    lived = PH.tidy(dict(raw, proposal_lines=[], occupied="signs_someone_lives_there"), photos=doc["photos"], read=[1, 2, 3], unread=[], proposal=None)
    assert lived["matches"] == PH.NO and lived["proposal_lines"] == []
    clean = PH.tidy(dict(raw, proposal_lines=[]), photos=doc["photos"], read=[1, 2, 3], unread=[], proposal=None)
    assert clean["matches"] == PH.MATCHES
    # the reader's own view as RKB's lender is one line, asked for in every reading, and kept as written
    assert "rkb_view" in PH.SCHEMA["required"] and PH.tidy(dict(raw, rkb_view="Safe on what is shown."), photos=doc["photos"], read=[1, 2, 3], unread=[], proposal=None)["rkb_view"] == "Safe on what is shown."
    assert "What RKB's rules answer" in PH._facts_block({"facts": dict(WALBROOK), "assessment": {"headline": "RKB can fund this deal", "rule_65": {"ratio": 0.5}}})
    doc["photo_review"] = clean
    PH.add(doc, [{"sha256": "d" * 64}])
    assert doc["photo_review"]["behind"]                                              # read before this photo came


def test_a_reading_that_was_cut_off_part_way_is_never_kept(monkeypatch):
    # 4 Dec 2026: at 16,000 tokens Evesham's answer stopped before the proposal lines and was saved as if whole
    import mangotree.arv.analyst as A
    whole = {k: [] if PH.SCHEMA["properties"][k]["type"] == "array" else "x" for k in PH.SCHEMA["required"]}
    doc = {"facts": dict(WALBROOK), "photos": [{"sha256": "a" * 64}]}
    monkeypatch.setattr(A, "_structured", lambda **kw: {k: v for k, v in whole.items() if k not in ("proposal_lines", "questions", "matches_why")})
    with pytest.raises(RuntimeError, match="cut off"):
        PH.review(doc, lambda sha: b"\xff\xd8jpeg")
    monkeypatch.setattr(A, "_structured", lambda **kw: dict(whole, matches="look", occupied="vacant"))
    assert PH.review(doc, lambda sha: b"\xff\xd8jpeg")["word"] == "For a person to look" and PH.MAX_TOKENS >= 32000


def test_the_record_of_a_house_is_found_by_its_street():
    assert R.street("1223 Evesham Ave, Baltimore, MD 21239") == {"number": "1223", "name": "Evesham"}
    assert R.street("308 East 21st Street, Baltimore, Maryland 21218") == {"number": "308", "name": "21st"}
    m = FakeMongo()
    when = datetime(2026, 12, 1, tzinfo=timezone.utc)
    m.artifacts.insert_many([
        {"sha256": "1", "source_type": "email", "date": when, "subject": "Walbrook and Evesham", "body_clean": "terms", "participants": {"from": ["wes@roiblocks.com"]}},
        {"sha256": "2", "source_type": "email", "date": when, "subject": "This week", "body_clean": "The comps for 1908 Walbrook are in.", "participants": {}},
        {"sha256": "3", "source_type": "email", "date": when, "subject": "Lunch", "body_clean": "Michele will join us.", "participants": {}},          # a person, not the street
        {"sha256": "4", "source_type": "attachment", "date": when, "filename": "Walbrook proposal.pdf", "text": "Demo $3,600"},
        {"sha256": "5", "source_type": "attachment", "date": when, "filename": "notes.pdf", "text": "7828 Michele Dr is a townhouse"},
        {"sha256": "6", "source_type": "email", "date": when, "subject": "see you on the 21st", "body_clean": "ok", "participants": {}}])
    rec = R.related(m, WALBROOK, fresh=True)
    assert [a["sha256"] for a in rec["emails"]] == ["1", "2"] and [a["sha256"] for a in rec["papers"]] == ["4"]
    assert R.proposal(m, WALBROOK)["name"].startswith("Walbrook proposal.pdf")
    mich = R.related(m, {"address": "7828 Michele Drive, Landover, Maryland 20785"}, fresh=True)
    assert [a["sha256"] for a in mich["emails"]] == [] and [a["sha256"] for a in mich["papers"]] == ["5"]
    assert R.related(m, {"address": "308 East 21st Street, Baltimore, Maryland 21218"}, fresh=True)["emails"] == []
    s = st.UwStore(m)
    doc = st.create(s, dict(WALBROOK, deal="purchase", purchase_price=50000), WES)
    block = R.chat_block(m, doc["file_id"])
    assert "UNDERWRITING FILE: 1908 Walbrook Ave" in block and "Purchase the house" in block and "Walbrook and Evesham" in block and "Demo $3,600" in block
    assert "Most that can be paid for the house inside the limit: $59,000.00" in block and "Michele will join us" not in block
