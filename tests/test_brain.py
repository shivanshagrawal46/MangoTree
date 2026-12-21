"""The parts of the brain that must be exactly right without a model: which
workbook row belongs to which property, how a figure is shown, when two to-dos
are the same to-do, how much of a draft survived into the sent email, and that
a record cut for space always says so."""
from datetime import datetime, timedelta, timezone

from mangotree.brain import money
from mangotree.brain import checks
from mangotree.brain.context import clip
from mangotree.brain.drafts import body_html, similarity
from mangotree.brain.store import BrainStore, norm_owner, parse_day
from mangotree.brain.updater import BOOTSTRAP_SCHEMA, EVENT_SCHEMA, _similar


# ---------------------------------------------------------------- money
def test_two_bayshore_loans_never_merge():
    assert money.match_property("904 Bayshore") == "bayshore_904"
    assert money.match_property("910 Bayshore") == "bayshore_910"
    assert money.match_property("910 Bayshore Dr., Terra Ceia, FL") == "bayshore_910"
    assert money.match_property("904 Bayshore Dr, Terra Ceia FL 34250") == "bayshore_904"


def test_sheet_names_and_addresses_resolve():
    assert money.match_property("Varnum") == "varnum"
    assert money.match_property("1512 Varnum St NW, Washington, DC") == "varnum"
    assert money.match_property("Ridge Road") == "ridge_road"
    assert money.match_property("Summary") is None
    assert money.match_property("") is None


def test_figures_are_shown_as_entered():
    assert money.fmt("Note amount", 361131.59) == "$361,131.59"
    assert money.fmt("Rate of interest", 0.17) == "17%"
    assert money.fmt("Rate of interest", 0.099) == "9.90%"
    assert money.fmt("Daily interest (360-day year)", 170.53) == "$170.53"
    assert money.fmt("Contract date", datetime(2024, 4, 5)) == "2024-04-05"
    assert money.fmt("Late fees", "5% of any delinquent payment") == "5% of any delinquent payment"
    assert money.fmt("Maturity", None) is None
    assert money.fmt("Maturity", "   ") is None


# ---------------------------------------------------------------- store
def test_owner_names_normalise():
    assert norm_owner("Rakesh Sir") == "rakesh"
    assert norm_owner("JP") == "jp"
    assert norm_owner("Manjunath Sir") == "manjunath"
    assert norm_owner("Wes Stone") == "wes"
    assert norm_owner("the title company") == "other"
    assert norm_owner(None) == "other"


def test_due_dates_parse_or_are_left_empty():
    assert parse_day("2026-11-14") == datetime(2026, 11, 14, tzinfo=timezone.utc)
    assert parse_day("2026-11-14T09:00:00Z") == datetime(2026, 11, 14, tzinfo=timezone.utc)
    assert parse_day("next Friday") is None
    assert parse_day("2026-13-40") is None
    assert parse_day(None) is None


def test_new_item_is_clean_and_open():
    it = BrainStore.new_item(title="  Send the insurance certificate  ", owner="Manjunath Sir", kind="nonsense", due="2026-11-20")
    assert it["title"] == "Send the insurance certificate"
    assert it["owner"] == "manjunath" and it["kind"] == "action" and it["status"] == "open"
    assert it["due"] == datetime(2026, 11, 20, tzinfo=timezone.utc)
    assert BrainStore.open_items({"open_items": [it, {**it, "id": "x", "status": "done"}]}) == [it]


# -------------------------------------------------------------- updater
def test_same_todo_in_other_words_is_not_added_twice():
    assert _similar("Ask Erin for the filing date and service returns", "Ask Erin for the filing date, and the service returns.")
    assert not _similar("Ask Erin for the filing date", "Fund the $2,549.06 contribution through AppFolio")
    assert not _similar("", "anything")


def test_schemas_are_closed_objects():
    """Structured output needs every object closed and every field required."""
    def walk(node):
        if isinstance(node, dict):
            if node.get("type") == "object":
                assert node.get("additionalProperties") is False
                assert set(node.get("required") or []) == set(node.get("properties") or {})
            for v in node.values():
                walk(v)
        elif isinstance(node, list):
            for v in node:
                walk(v)
    walk(EVENT_SCHEMA)
    walk(BOOTSTRAP_SCHEMA)


# --------------------------------------------------------------- drafts
def test_kept_ratio_measures_what_survived():
    draft = "Jason,\n\nThank you. I approve the revised $537.90 for the three ridge caps.\n\nRakesh"
    assert similarity(draft, draft) == 1.0
    assert similarity(draft, "Jason,\n\nThank you.  I approve the revised $537.90 for the three ridge caps.\n\nRakesh\n") == 1.0
    assert similarity(draft, "Jason, thank you. I approve the revised $537.90 for the three ridge caps. Please send photos. Rakesh") > 0.8
    assert similarity(draft, "Call me.") < 0.3
    assert similarity("", draft) == 0.0


def test_draft_html_escapes_and_keeps_paragraphs():
    html = body_html("Hi Erin,\n\nCase <2026-CA-002551> & service.\nSecond line.\n\nThanks")
    assert html.count("<p>") == 3
    assert "&lt;2026-CA-002551&gt; &amp; service.<br>Second line." in html


# -------------------------------------------------------------- context
def test_a_cut_record_always_says_so():
    assert clip("short", 100) == "short"
    cut = clip("x" * 500, 100, sha="a1b2c3d4e5f6a7b8", what="attachment")
    assert cut.startswith("x" * 100)
    assert "400 more characters" in cut and "open_document('a1b2c3d4e5f6')" in cut


# --------------------------------------------------------------- checks
READ = """Kelly: the revised handyman quote is $537.90. Landscaping $3,188.9 with half up front.
Case No. 2026-CA-002551 was accepted. Rate 0.17 per the workbook; late fee 5% of any amount.
Confirmation P2PUGPTZ98BAL4 on BILL-10040. Contribution 2549.06 through AppFolio."""


def test_figures_that_were_read_pass():
    draft = ("I approve $537.90 and landscaping at $3,188.90. We will send $2,549.06. Case 2026-CA-002551, "
             "BILL-10040, confirmation P2PUGPTZ98BAL4. Interest is 17% and the late fee 5%.")
    assert checks.not_found(draft, [READ]) == []


def test_a_figure_that_was_never_read_is_reported():
    draft = "We will wire $12,500.00 by Friday under BILL-99999 at 18%."
    assert checks.not_found(draft, [READ]) == ["$12,500.00", "18%", "BILL-99999"]


def test_dates_and_plain_words_are_not_treated_as_references():
    assert checks.figures("Please reply by 2026-11-13, or call 703-678-5684 about the well-known follow-up.") == []
    assert checks.figures("Paid $500 on BILL-10040") == ["$500", "BILL-10040"]


def test_rounded_figures_are_not_checked_but_exact_ones_are():
    assert checks.figures("about $205.6K, or $1.2M; pay $500 monthly; $12,500.00 by Friday.") == ["$500", "$12,500.00"]


def test_everything_in_front_of_the_model_counts_as_read():
    system = [{"type": "text", "text": "file: total due $447,460.82"}]
    messages = [{"role": "user", "content": "the fee is $175"},
                {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "t", "content": "pool service $187/month"},
                                             {"type": "text", "text": "reserve $500"}]}]
    read = checks.texts_of(system, messages)
    assert checks.not_found("Total $447,460.82; fee $175; pool $187; reserve $500.", read) == []
    assert checks.not_found("Deposit $100.", read) == ["$100"]


# -------------------------------------------------- second check, lessons
def test_workbook_floats_match_the_rounded_figure_on_the_page():
    read = ["Builder Cost=387.1485297107643 | 6180.148529710765 | Contractor=5562.133676739688 | Hold-back=618.0148529710765"]
    draft = "This draw is $6,180.15 of work, $5,562.13 payable, holdback $618.01, prep $387.15, and $999.99 extra."
    assert checks.not_found(draft, read) == ["$999.99"]


def test_checker_findings_go_back_to_the_writer_and_to_the_person_in_plain_words():
    from mangotree.brain import verify
    problems = [{"statement": "We have not received the certificate.", "kind": "overtaken",
                 "record_shows": "Kelly sent it on 10 Nov (COI.pdf).", "fix": "Acknowledge it was received."}]
    told = verify.as_instruction(problems)
    assert "We have not received the certificate." in told and "Kelly sent it on 10 Nov" in told and "overtaken" in told
    shown = verify.for_person(problems)
    assert shown[0]["label"] == "A later record changes this" and shown[0]["statement"].startswith("We have not received")
    assert set(verify.KINDS) >= {"unsupported", "contradicted", "overtaken", "misattributed"}


def test_only_a_real_change_is_learned_from():
    from mangotree.brain.lessons import changed_enough
    draft = "Jason,\n\nThank you. I approve the revised $537.90 for the three ridge caps.\n\nRakesh Bhargava"
    assert not changed_enough(draft, draft)
    assert not changed_enough(draft, "Jason,\n\nThank you.  I approve the revised $537.90 for the three ridge caps.\n\nRakesh Bhargava\n")
    assert changed_enough(draft, "Jason,\n\n1. Ridge caps: approved at $537.90.\n\nRakesh")
    assert not changed_enough("", draft) and not changed_enough(draft, "")


def test_the_record_block_is_recognised_for_long_caching():
    from mangotree.brain.llm import RECORD_MARK, system_blocks
    blocks = system_blocks("who we are", RECORD_MARK + " — every email …", "the property file", "the job")
    assert "cache_control" not in blocks[0]
    assert blocks[1]["cache_control"] == {"type": "ephemeral", "ttl": "1h"}
    assert blocks[2]["cache_control"] == {"type": "ephemeral"} and blocks[3]["cache_control"] == {"type": "ephemeral"}


# ------------------------------------------------- has it already been answered?
class _FakeRecords:
    def rkb_addresses(self):
        return ["rakesh@mtreh.com", "Manjunath@mtreh.com", "jp@mtreh.com"]


def test_a_reply_from_anyone_at_rkb_counts_whichever_folder_it_was_found_in():
    from mangotree.brain.answered import Answered
    a = Answered(mongo=None, records=_FakeRecords())
    assert a.from_rkb({"participants": {"from": ["manjunath@mtreh.com"]}})      # arrived as received mail: still ours
    assert a.from_rkb({"participants": {"from": ["Rakesh@mtreh.com"]}})
    assert not a.from_rkb({"participants": {"from": ["kelly@roiblocks.com"]}})
    assert not a.from_rkb({"participants": {}})


def test_an_email_we_sent_is_never_itself_waiting_for_our_reply():
    from mangotree.brain.answered import Answered
    a = Answered(mongo=None, records=_FakeRecords())
    ours = {"sha256": "x" * 64, "date": datetime(2026, 11, 10, tzinfo=timezone.utc), "participants": {"from": ["rakesh@mtreh.com"]}}
    assert a.candidates(ours) == []
    assert a.check(ours)["status"] == "not_answered" and a.check(ours)["candidates"] == 0


# ------------------------------------------------- the top of the property page
def test_a_contact_is_attached_on_a_full_name_only():
    from mangotree.brain import snapshot

    class _People:
        def find(self, *a, **k):
            return [{"display_name": "Jessica Moore (buyer agent)", "addresses": ["jessica@example.com"]},
                    {"display_name": "Jackie Thomas", "addresses": ["jackie@title.example"]}]

    class _Mongo:
        people = _People()

    class _Terms:
        def find_one(self, *a, **k):
            return None

    class _Store:
        loan_terms = _Terms()

    file = {"facts": [{"key": "Title company", "value": "Mid-Atlantic Title, Jackie Thomas / Jessica Tolley; file 26-MA-2095"}]}
    rows = snapshot.people(_Mongo(), _Store(), "marmon", file)
    assert [r["role"] for r in rows] == ["Title company"]
    assert [c["name"] for c in rows[0]["contacts"]] == ["Jackie Thomas"]      # not the other Jessica


def test_a_number_missing_from_the_workbooks_says_where_it_came_from():
    from mangotree.brain import snapshot

    class _Terms:
        def find_one(self, *a, **k):
            return None

    class _Store:
        loan_terms = _Terms()

    n = snapshot.numbers(_Store(), "marmon", {"facts": [{"key": "Note amount", "value": "$133,215.59"}]})
    by = {x["key"]: x for x in n["main"]}
    assert not n["in_workbooks"]
    assert by["note_amount"]["from"] == "file" and by["note_amount"]["value"] == "$133,215.59"
    assert by["maturity"]["from"] == "missing" and by["daily_interest"]["value"] is None


# ------------------------------------------------- Buildertrend: the contractor's site diary and bills
def test_a_buildertrend_job_is_matched_to_its_property_by_house_number_and_street():
    from mangotree.brain.buildertrend import match_property
    assert match_property("1631 N Durham St") == "durham_st"
    assert match_property("24333 Narrow Gauge Rd") == "narrow_guage"       # the registry spells it "Guage"
    assert match_property("912 Decatur St. NW") == "decatur_st"
    assert match_property("904 Bayshore Dr") == "bayshore_904" and match_property("910 Bayshore Dr.") == "bayshore_910"
    assert match_property("7828 Michele Dr") is None                         # not one of the active properties
    assert match_property("") is None


def _bt_row(**over):
    row = {"id": 1, "jobId": 9, "billNumberLink": {"title": "BILL-0019-PO-0002"}, "billTitleLink": {"title": "General Remodel-5 (Hold-back)"},
           "payTo": {"payTo": "Tutt Painting"}, "paymentAmount": {"value": 836.86}, "amountPaid": {"value": 0}, "remainingBalance": {"value": 836.86},
           "purchaseOrderPaymentStatus": {"paymentStatus": 8}, "invoicedDate": "2026-11-11T18:15:36", "dueDate": {"date": "2026-11-12T23:59:00", "isPastDue": False},
           "datePaid": None, "approvers": {"approvers": [{"status": 1, "approverName": "Manjunath RKB"}]}, "documentType": "Bill"}
    row.update(over)
    return row


def test_a_bill_is_in_review_only_when_buildertrend_lists_it_under_in_review():
    from mangotree.brain.buildertrend import Buildertrend, IN_REVIEW, PAID, READY
    b = Buildertrend._bill(_bt_row(), "durham_st", True, None)
    assert b["status"] == IN_REVIEW and b["in_review"] and b["amount"] == 836.86 and b["approvers"] == ["Manjunath RKB"]
    assert Buildertrend._bill(_bt_row(purchaseOrderPaymentStatus={"paymentStatus": 1}), "durham_st", False, None)["status"] == READY
    paid = Buildertrend._bill(_bt_row(purchaseOrderPaymentStatus={"paymentStatus": 2}, datePaid="2026-11-01T00:00:00", amountPaid={"value": 836.86}, remainingBalance={"value": 0}), "durham_st", False, None)
    assert paid["status"] == PAID and not paid["in_review"]
    # A status this code does not know is shown as unknown, never guessed into a known one.
    assert Buildertrend._bill(_bt_row(purchaseOrderPaymentStatus={"paymentStatus": 7}), "durham_st", False, None)["status"].startswith("Other")


def test_a_bill_is_waiting_when_it_is_on_the_need_your_approval_list_not_just_under_in_review():
    from mangotree.brain.buildertrend import Buildertrend, IN_REVIEW
    # Under Buildertrend's "In Review" tab but not on "Bills need your approval": its status stays, it is not waiting for RKB.
    b = Buildertrend._bill(_bt_row(), "durham_st", True, None, waiting=False)
    assert b["status"] == IN_REVIEW and b["bt_in_review"] and not b["in_review"] and b["to_approve"] is False
    b = Buildertrend._bill(_bt_row(), "durham_st", True, None, waiting=True)
    assert b["in_review"] and b["to_approve"] is True
    # A pull that does not carry the approval list falls back to the tab.
    b = Buildertrend._bill(_bt_row(), "durham_st", True, None)
    assert b["in_review"] and b["to_approve"] is None


def test_a_bill_in_review_is_given_to_the_model_line_by_line():
    from mangotree.brain.buildertrend import Buildertrend
    detail = {"createdByName": "Kelly Stone", "description": {"value": ""}, "attachedFiles": {"files": [{"title": "invoice.pdf"}]},
              "lineItems": {"value": [{"title": "Garage door", "description": "Material and installation", "costCodeTitle": "21- Miscellaneous Exterior ",
                                       "quantity": 1, "unitCost": 4012.94, "builderCost": 4012.94, "varianceCodeTitle": "-- Not a Variance --"},
                                      {"title": "Extra framing", "costCodeTitle": "07 - Framing", "builderCost": 500, "varianceCodeTitle": "72 - Customer change order"}]}}
    text = Buildertrend.render_bill(Buildertrend._bill(_bt_row(), "durham_st", True, detail))
    assert "BILL-0019-PO-0002" in text and "$836.86" in text and "Manjunath RKB" in text and "entered by Kelly Stone" in text
    assert "Garage door — $4,012.94 [21- Miscellaneous Exterior]" in text
    assert "variance: 72 - Customer change order" in text and "Not a Variance" not in text
    assert "invoice.pdf" in text and "not read here" in text


# ------------------------------------------------- how the site work is going
def _log(log_id, day, n_photos, first_photo):
    return {"log_id": log_id, "date": datetime(2026, 11, day, 12, tzinfo=timezone.utc), "photos": [{"file_id": first_photo + i} for i in range(n_photos)]}


def test_every_log_keeps_a_place_when_there_are_more_photos_than_fit():
    from mangotree.brain.sitework import pick_photos
    logs = [_log(1, 1, 30, 100), _log(2, 5, 30, 200), _log(3, 9, 2, 300)]
    have = {p["file_id"] for l in logs for p in l["photos"]}
    chosen = pick_photos(logs, have, budget=20)
    assert sum(len(v) for v in chosen.values()) == 20
    assert chosen[3] == [300, 301]                      # the small newest log is shown whole
    assert len(chosen[1]) >= 8 and len(chosen[2]) >= 8  # the older ones share the rest, neither dropped
    assert pick_photos(logs, {100}, budget=20) == {1: [100], 2: [], 3: []}   # a photo not on file is never "shown"


def test_a_remark_about_workmanship_with_no_photo_behind_it_is_dropped():
    from mangotree.brain.sitework import SiteWork
    d = {"observations": [{"kind": "defect", "what": "cracked tile", "photo_ids": [7, 999]}, {"kind": "concern", "what": "wiring looks unsafe", "photo_ids": [999]}],
         "work": [{"work": "tile", "status": "done", "photo_ids": [999]}, {"work": "paint", "status": "done", "photo_ids": [7]}],
         "mismatches": [{"log_says": "done", "photos_show": "not done", "photo_ids": [7, 8]}], "best_photos": [{"photo_id": 999, "caption": "x"}, {"photo_id": 7, "caption": "y"}]}
    out = SiteWork._clean(d, shown={7})
    assert [o["what"] for o in out["observations"]] == ["cracked tile"] and out["observations"][0]["photo_ids"] == [7]
    assert out["dropped_unsupported"] == 1
    assert out["work"][0]["status"] == "claimed_not_shown" and out["work"][1]["status"] == "done"
    assert out["mismatches"][0]["photo_ids"] == [7] and [b["photo_id"] for b in out["best_photos"]] == [7]


def test_the_days_before_a_job_began_are_not_a_gap_in_the_work():
    from mangotree.brain import sitework
    logs = [{"date": sitework.now() - timedelta(days=d)} for d in (12, 6, 1)]
    whole = sitework.stats(logs, days=31)
    began = sitework.stats(logs, days=31, job_began=logs[0]["date"])
    assert whole["longest_gap_days"] == 19 and began["longest_gap_days"] == 6
    assert began["days_with_a_log"] == 3 and began["days_since_last_log"] == 1


# ------------------------------------------------- bills: RKB's four steps and the time each took
def _bill_tracker():
    import mongomock
    from mangotree.brain.billtrack import BillTracker

    class _M:
        db = mongomock.MongoClient().db

    t = BillTracker(_M())
    t.bills.insert_many([
        {"bill_id": 1, "property_id": "durham_st", "title": "Framing", "amount": 462.14, "in_review": True, "status": "In review", "invoice_date": datetime(2026, 10, 29, 17, 40, tzinfo=timezone.utc)},
        {"bill_id": 2, "property_id": "lodestone", "title": "Materials", "amount": 4289.4, "in_review": True, "status": "In review", "invoice_date": datetime(2026, 11, 11, 10, 3, tzinfo=timezone.utc)},
        {"bill_id": 3, "property_id": "varnum", "title": "Old paid bill", "amount": 10.0, "in_review": False, "status": "Paid", "invoice_date": datetime(2026, 1, 1, tzinfo=timezone.utc)},
    ])
    return t


def test_the_bills_list_is_what_buildertrend_has_in_review_newest_bill_first():
    t = _bill_tracker()
    assert [r["bill_id"] for r in t.rows("open")] == [2, 1] and t.open_count() == 2
    assert t.rows("paid") == []


def test_a_tick_records_when_and_who_and_a_paid_bill_moves_to_paid():
    t = _bill_tracker()
    user = {"user_id": "manjunath", "name": "Manjunath Sir"}
    r = t.set_step(1, "manju_approved", True, user)
    assert r["steps"]["manju_approved"]["by_name"] == "Manjunath Sir" and r["steps"]["manju_approved"]["at"] and r["steps"]["paid"] is None
    t.set_step(1, "manju_approved", False, user)                           # unticking removes the time
    assert t.rows("open")[1]["steps"]["manju_approved"] is None
    t.set_step(1, "paid", True, user)
    assert [r["bill_id"] for r in t.rows("open")] == [2] and [r["bill_id"] for r in t.rows("paid")] == [1] and t.open_count() == 1
    assert len(t.track.find_one({"bill_id": 1})["history"]) == 3            # every tick and untick is kept


def test_a_comment_on_a_bill_is_kept_with_who_wrote_it_and_can_be_changed_or_removed():
    import pytest
    t = _bill_tracker()
    manju, jp = {"user_id": "manjunath", "name": "Manjunath Sir"}, {"user_id": "jp", "name": "JP Sir"}
    r = t.set_comment(2, "  Waiting for the\nrevised invoice  ", manju)
    assert r["comment"]["text"] == "Waiting for the revised invoice" and r["comment"]["by_name"] == "Manjunath Sir" and r["comment"]["at"]
    assert [x["comment"] and x["comment"]["text"] for x in t.rows("open")] == ["Waiting for the revised invoice", None]   # on the list, on its own bill
    assert t.open_count() == 2 and t.rows("open")[0]["steps"]["paid"] is None                                               # a comment ticks nothing
    t.set_comment(2, "Invoice received 16 Nov", jp)
    t.set_comment(2, "Invoice received 16 Nov", manju)                                                                      # the same text again: nothing changes
    assert t.rows("open")[0]["comment"]["by_name"] == "JP Sir"
    assert t.set_comment(2, "", jp)["comment"] is None and t.rows("open")[0]["comment"] is None                            # empty removes it
    assert [h["comment"] for h in t.track.find_one({"bill_id": 2})["history"]] == ["Waiting for the revised invoice", "Invoice received 16 Nov", ""]
    assert t.set_comment(1, "", jp)["comment"] is None and t.track.find_one({"bill_id": 1}) is None                        # nothing written for an empty comment
    with pytest.raises(KeyError):
        t.set_comment(99, "x", jp)


# ------------------------------------------------- brokers: who RKB knows, by area, with where each entry came from
def test_brokers_are_listed_by_area_with_their_source_and_the_last_email_from_the_mail(monkeypatch):
    import mongomock
    import pytest
    from mangotree.brain import brokers as bk

    class _M:
        db = mongomock.MongoClient().db

    m = _M()
    monkeypatch.setattr(bk, "name_of", lambda pid: {"tower_road": "14376 Tower Road"}.get(pid, pid))
    b = bk.Brokers(m)
    b.set_area("unionville_va", "Unionville, VA", 1, ["tower_road"])
    b.set_area("other", "Other areas", 2, [])
    m.db["property_files"].insert_one({"property_id": "tower_road", "stage": {"stage": "listed", "recovery": False}})
    b.upsert({"area": "unionville_va", "name": "Rob Smith III", "brokerage": "Century 21 New Millennium", "phones": [{"label": "cell", "number": "540-818-5707"}, {"label": "", "number": " "}],
              "emails": ["RobSellsDMV@gmail.com", "not an address"], "property_ids": ["tower_road"], "source": "records", "source_note": "their email signature"})
    b.upsert({"area": "unionville_va", "name": "Web Person", "phones": [], "emails": [], "source": "web", "source_url": "https://example.com/agent"})
    b.upsert({"area": "unionville_va", "name": "Rob Smith III", "brokerage": "from a web page", "phones": [], "emails": [], "source": "web"})   # the web never replaces our own record
    with pytest.raises(ValueError):
        b.upsert({"area": "other", "name": "X", "source": "guess"})
    m.db["artifacts"].insert_many([
        {"source_type": "email", "date": datetime(2026, 8, 1), "participants": {"from": ["robsellsdmv@gmail.com"], "to": ["rakesh@mtreh.com"], "cc": []}},
        {"source_type": "email", "date": datetime(2026, 8, 15), "participants": {"from": ["wes@roiblocks.com"], "to": ["rakesh@mtreh.com"], "cc": ["RobSellsDMV@gmail.com"]}}])
    p = b.page()
    area = p["areas"][0]
    assert area["label"] == "Unionville, VA" and area["properties"] == [{"property_id": "tower_road", "name": "14376 Tower Road", "group": "market"}]
    assert [r["name"] for r in area["brokers"]] == ["Rob Smith III", "Web Person"]                    # our own records first
    rob = area["brokers"][0]
    assert rob["brokerage"] == "Century 21 New Millennium" and rob["emails"] == ["robsellsdmv@gmail.com"] and rob["phones"] == [{"label": "cell", "number": "540-818-5707"}]
    assert rob["last_email"] == datetime(2026, 8, 15) and rob["source_label"] == "In our records"     # copied on the newer email
    assert area["brokers"][1]["last_email"] is None and area["counts"] == {"records": 1, "wes_list": 0, "web": 1}
    assert p["counts"]["all"] == 2 and p["counts"]["with_email"] == 1 and p["counts"]["with_phone"] == 1


def test_a_bill_part_way_through_stays_on_the_list_after_buildertrend_moves_it_on_or_deletes_it():
    t = _bill_tracker()
    t.set_step(2, "team_reviewed", True, {"user_id": "jp", "name": "JP Sir"})
    t.bills.update_one({"bill_id": 2}, {"$set": {"in_review": False, "status": "Ready for payment"}})
    assert 2 in [r["bill_id"] for r in t.rows("open")]                      # no longer "in review" there, still ours to finish
    t.bills.delete_one({"bill_id": 2})
    row = next(r for r in t.rows("open") if r["bill_id"] == 2)
    assert row["title"] == "Materials" and row["in_buildertrend"] is False and row["steps"]["team_reviewed"]["by_name"] == "JP Sir"


def test_an_unknown_step_or_bill_is_refused():
    import pytest
    t = _bill_tracker()
    with pytest.raises(ValueError):
        t.set_step(1, "approved_by_someone", True, {"user_id": "x"})
    with pytest.raises(KeyError):
        t.set_step(999, "paid", True, {"user_id": "x"})


# ------------------------------------------------- Outlook: a draft is a reply-all inside the conversation
class _Resp:
    def __init__(self, code, body=None):
        self.status_code, self._body, self.text = code, body or {}, ""

    def json(self):
        return self._body


def _outlook_writer(monkeypatch, *, original_found=True, files=None):
    from types import SimpleNamespace
    from mangotree.brain.drafts import DraftWriter
    calls = []
    on_email = []                 # the files the email in Outlook carries

    class Sess:
        def get(self, url, **k):
            calls.append(("GET", url))
            if url.split("?")[0].endswith("/attachments"):
                return _Resp(200, {"value": [{"id": str(i), "isInline": False} for i, _ in enumerate(on_email)]})
            return _Resp(200 if original_found else 404, {"id": "orig", "value": []})

        def post(self, url, json=None, **k):
            calls.append(("POST", url, json))
            on_email.extend(((json or {}).get("message") or {}).get("attachments") or [])
            return _Resp(201, {"id": "new1", "body": {"content": "<html><body dir=\"ltr\"><div>QUOTED ORIGINAL</div></body></html>"},
                               "toRecipients": [{"emailAddress": {"address": "wes@roiblocks.com"}}],
                               "ccRecipients": [{"emailAddress": {"address": "kelly@roiblocks.com"}}, {"emailAddress": {"address": "jp@mtreh.com"}}]})

        def patch(self, url, json=None, **k):
            calls.append(("PATCH", url, json))
            return _Resp(200, {"id": "new1", "webLink": "https://outlook/x", "conversationId": "conv-1", "subject": "RE: 1631 N Durham",
                               "toRecipients": json.get("toRecipients", [{"emailAddress": {"address": "wes@roiblocks.com"}}]),
                               "ccRecipients": json.get("ccRecipients", [{"emailAddress": {"address": "kelly@roiblocks.com"}}, {"emailAddress": {"address": "jp@mtreh.com"}}])})

        def delete(self, url, **k):
            calls.append(("DELETE", url))
            return _Resp(204)

    graph = SimpleNamespace(mailbox="rakesh@mtreh.com", timeout=30, _session=Sess(), auth=SimpleNamespace(access_token=lambda scopes: "token"))
    saved_new = []

    class FakeOutbox:
        def __init__(self, mongo):
            pass

        def _graph(self):
            return graph

        def save_draft(self, **kw):
            saved_new.append(kw)
            return {"graph_message_id": "plain1", "web_link": "https://outlook/plain"}

    monkeypatch.setattr("mangotree.mail.outbox.Outbox", FakeOutbox)
    draft = {"draft_id": "d1", "reply_to_sha": "sha1", "subject": "RE: 1631 N Durham", "body": "Wes,\n\nThe ALTA confirms it.",
             "to": [{"email": "wes@roiblocks.com", "name": "Wes Stone"}], "cc": [{"email": "Manjunath@mtreh.com"}, {"email": "rakesh@mtreh.com"}],
             "attachments": [{"sha256": s, "name": n, "content_type": "application/pdf"} for s, n, _ in files or []]}
    updates = {}
    import mongomock
    db = mongomock.MongoClient().db
    db.occurrences.insert_one({"artifact_sha": "sha1", "provider": "gmail"})
    w = DraftWriter.__new__(DraftWriter)
    stored = {s: b for s, _, b in files or []}
    w.mongo = SimpleNamespace(artifacts=db.artifacts, occurrences=db.occurrences, get_original=stored.get)
    w.records = SimpleNamespace(provider_message_id=lambda sha: "orig" if original_found else None)
    w.store = SimpleNamespace(get_draft=lambda i: dict(draft), update_draft=lambda i, f: updates.update(f))
    return w, calls, saved_new, updates


def test_an_outlook_draft_is_a_reply_all_in_the_conversation_of_the_email_it_answers(monkeypatch):
    w, calls, saved_new, updates = _outlook_writer(monkeypatch)
    info = w.to_outlook("d1")
    assert info["as_reply"] and info["conversation_id"] == "conv-1" and not saved_new          # Outlook made the reply; no new email
    assert any(c[0] == "POST" and c[1].endswith("/messages/orig/createReplyAll") for c in calls)
    patch = next(c[2] for c in calls if c[0] == "PATCH")
    body = patch["body"]["content"]
    assert body.index("The ALTA confirms it.") < body.index("QUOTED ORIGINAL") and body.startswith("<html><body dir=\"ltr\"><p>Wes,")   # our text above the quote
    assert "toRecipients" not in patch                                         # everyone Outlook addressed stays as addressed
    cc = [x["emailAddress"]["address"].lower() for x in patch["ccRecipients"]]
    assert cc == ["kelly@roiblocks.com", "manjunath@mtreh.com"]  # the draft's extra person added; the mailbox itself never; JP Sir off the copy line
    assert [x["emailAddress"]["address"] for x in patch["bccRecipients"]] == ["jp@mtreh.com"]   # ... and in Bcc (2026-12-01)
    assert updates["outlook"]["as_reply"] is True


def test_when_the_original_is_not_in_outlook_it_says_so_instead_of_pretending(monkeypatch):
    w, calls, saved_new, updates = _outlook_writer(monkeypatch, original_found=False)
    info = w.to_outlook("d1")
    assert info["as_reply"] is False and len(saved_new) == 1 and "Gmail" in info["why_not"]
    assert saved_new[0]["bcc"] == [("Jaspreet Pahwa", "jp@mtreh.com")]
    assert not any(c[0] == "POST" for c in calls)


def test_the_files_of_a_reply_go_in_the_one_request_that_makes_it_and_are_counted_back(monkeypatch):
    """2026-12-01: a reply that says a file is attached carries it, like a Gmail draft."""
    import pytest
    w, calls, _, _ = _outlook_writer(monkeypatch, files=[("a" * 64, "Exhibit A.pdf", b"%PDF-1 exhibit"), ("b" * 64, "Agreement.docx", b"PK docx")])
    info = w.to_outlook("d1")
    made = next(c for c in calls if c[0] == "POST" and c[1].endswith("/createReplyAll"))
    assert [a["name"] for a in made[2]["message"]["attachments"]] == ["Exhibit A.pdf", "Agreement.docx"]   # in the request that makes the reply
    assert not any(c[0] == "POST" and c[1].endswith("/attachments") for c in calls)
    assert info["files"] == 2 and info["files_in_outlook"] == 2
    w2, *_ = _outlook_writer(monkeypatch, files=[("c" * 64, "x.pdf", None)])
    with pytest.raises(RuntimeError, match="could not be read"):          # a file that cannot be read stops it: never sent without it
        w2.to_outlook("d1")


def test_a_reply_saying_attached_with_nothing_attached_is_flagged():
    from mangotree.brain import attach
    body = "Sharon,\n\nExhibit A, with the balance, is attached. Please sign it.\n\nThank you,\n\nRakesh Bhargava"
    assert attach.missing_file({"body": body, "attachments": []})
    assert not attach.missing_file({"body": body, "attachments": [{"sha256": "a" * 64, "name": "Exhibit A.pdf"}]})
    assert not attach.missing_file({"body": "Wes,\n\nThe ALTA confirms it.\n\nThank you,\n\nRakesh", "attachments": []})
    assert attach.says_attached("Please find enclosed the agreement.")
    # A large file goes after the request; small ones inside it, in their order.
    small, big = ("s.pdf", b"x" * 10, "application/pdf"), ("big.pdf", b"x" * (attach.INLINE_LIMIT + 1), "application/pdf")
    inline, later = attach.split([big, small])
    assert inline == [small] and later == [big]


def test_a_writer_can_attach_only_files_on_record():
    import mongomock
    from types import SimpleNamespace
    from mangotree.brain import attach
    db = mongomock.MongoClient().db
    db.artifacts.insert_many([{"sha256": "a" * 64, "filename": "1512_Varnum_Second_Modification.docx", "source_type": "attachment", "raw_size": 12581},
                              {"sha256": "e" * 64, "subject": "an email", "source_type": "email"}])
    m = SimpleNamespace(artifacts=db.artifacts)
    resolve = lambda ref: next((d["sha256"] for d in db.artifacts.find() if d["sha256"].startswith(ref)), None)
    got, bad = attach.from_refs(m, resolve, ["[sha=aaaaaaaaaaaa]", "eeeeeeeeeeee", "zzz", "aaaaaaaaaaaa"])
    assert [g["name"] for g in got] == ["1512_Varnum_Second_Modification.docx"] and got[0]["by"] == "writer"
    assert bad == ["eeeeeeeeeeee", "zzz"]                                    # an email is not a file to attach; an unknown tag is reported


def test_hold_back_bills_are_never_bills_to_process():
    from mangotree.brain.buildertrend import is_holdback
    assert is_holdback("General Remodel / Repair-5 (Hold-back)") and is_holdback("Materials (Holdback)") and is_holdback("Retainage release")
    assert not is_holdback("General Remodel / Repair-5 (Contractor)") and not is_holdback(None)
    t = _bill_tracker()
    t.bills.insert_one({"bill_id": 9, "property_id": "durham_st", "title": "Repair-5 (Hold-back)", "amount": 836.86, "balance": 836.86, "in_review": True, "holdback": True,
                        "status": "In review", "invoice_date": datetime(2026, 11, 11, 18, 15, tzinfo=timezone.utc)})
    assert 9 not in [r["bill_id"] for r in t.rows("open")] and t.open_count() == 2
    t.set_step(9, "manju_approved", True, {"user_id": "rakesh", "name": "Rakesh Sir"})       # even if somebody ticks it
    assert 9 not in [r["bill_id"] for r in t.rows("open")] and t.open_count() == 2
    h = t.held_back()
    assert h["in_review"] == 1 and h["in_review_amount"] == 836.86 and h["held_amount"] == 836.86


# ------------------------------------------------- site photos live on the server's storage only
class _FakeSpaces:
    def __init__(self):
        self.objects = {}

    def exists(self, sha):
        return sha in self.objects

    def put(self, sha, data, filename, metadata):
        self.objects[sha] = data
        return "s3://bucket/" + sha

    def get(self, sha):
        return self.objects.get(sha)

    def presigned_url(self, sha, *, expires=900):
        return f"https://spaces.example/{sha}?expires={expires}"


def _bt(monkeypatch, store):
    import mongomock
    from mangotree.brain import buildertrend as b

    class _M:
        db = mongomock.MongoClient().db

    monkeypatch.setattr(b, "photo_store", lambda: store)
    bt = b.Buildertrend(_M())
    # The in-memory test database does not accept this pymongo's bulk operations; apply them one by one.
    for coll in (bt.jobs, bt.logs, bt.bills):
        monkeypatch.setattr(coll, "bulk_write", lambda ops, ordered=False, coll=coll: [coll.update_one(o._filter, o._doc, upsert=o._upsert) for o in ops])
    return bt, b


def test_a_photo_goes_to_the_server_and_is_refused_when_the_server_cannot_be_reached(monkeypatch):
    import pytest
    spaces = _FakeSpaces()
    bt, b = _bt(monkeypatch, spaces)
    assert bt.add_photo(11, 500, b"jpeg-bytes") is True and len(spaces.objects) == 1
    assert bt.add_photo(11, 500, b"jpeg-bytes") is False                       # already there: not stored twice
    doc = bt.photos.find_one({"file_id": 11})
    assert doc["where"] == "server" and bt.photo(11) == b"jpeg-bytes"
    assert bt.photo_url(11).startswith("https://spaces.example/")              # the browser is sent to the server's storage
    no_keys, _ = _bt(monkeypatch, None)
    with pytest.raises(b.ServerStorageMissing):
        no_keys.add_photo(12, 500, b"x")                                       # never kept on the laptop instead
    assert no_keys.photos.count_documents({}) == 0 and no_keys.photo_url(12) is None


def test_photos_still_on_the_laptop_are_moved_and_only_confirmed_ones_are_deleted(monkeypatch, tmp_path):
    import hashlib
    spaces = _FakeSpaces()
    bt, b = _bt(monkeypatch, spaces)
    folder = tmp_path / "pull"
    (folder / "photos" / "500").mkdir(parents=True)
    for fid, blob in ((1, b"one"), (2, b"two")):
        (folder / "photos" / "500" / f"{fid}.jpg").write_bytes(blob)
        bt.photos.insert_one({"file_id": fid, "job_id": 500, "sha256": hashlib.sha256(blob).hexdigest(), "bytes": len(blob)})
    bt.photos.insert_one({"file_id": 3, "job_id": 500, "sha256": "0" * 64, "bytes": 1})          # its file is gone from the laptop
    monkeypatch.setattr(b.Buildertrend, "_local_bytes", lambda self, d, folder=None: (folder / "photos" / "500" / f"{d['file_id']}.jpg").read_bytes()
                        if folder and (folder / "photos" / "500" / f"{d['file_id']}.jpg").exists() else None)
    r = bt.move_photos_to_server(folder)
    assert r["moved"] == 2 and r["not_found_on_this_machine"] == 1 and r["on_server"] == 2 and r["on_this_machine_only"] == 1
    del spaces.objects[hashlib.sha256(b"two").hexdigest()]                      # pretend one did not really arrive
    monkeypatch.setattr("mangotree.storage.objectstore.LocalObjectStore._path", lambda self, sha: tmp_path / "nowhere" / sha)
    d = bt.delete_local_copies(folder)
    assert d["files_removed"] == 1 and d["photos_kept_because_not_confirmed_on_server"] == 1
    assert not (folder / "photos" / "500" / "1.jpg").exists() and (folder / "photos" / "500" / "2.jpg").exists()


def test_only_properties_with_new_logs_are_read_again_after_a_pull(monkeypatch):
    spaces = _FakeSpaces()
    bt, b = _bt(monkeypatch, spaces)
    bt.jobs.insert_many([{"job_id": 500, "property_id": "durham_st"}, {"job_id": 600, "property_id": "lane_pl"}])
    log = lambda i, d: {"dailyLogId": i, "logDate": f"2026-11-{d:02d}T10:00:00", "logTitle": "t", "logNotes": "n", "addedBy": "x", "images": [], "files": []}  # noqa: E731
    first = bt.import_logs({"pulled_at": "2026-11-12T12:00:00Z", "logs": {"500": [log(1, 10)], "600": [log(2, 10)]}})
    assert first["new_logs"] == {"durham_st": 1, "lane_pl": 1}
    bt.pulls.update_many({}, {"$set": {"analysed": True}})
    second = bt.import_logs({"pulled_at": "2026-11-13T12:00:00Z", "logs": {"500": [log(1, 10), log(3, 12)], "600": [log(2, 10)]}})
    assert second["new_logs"] == {"durham_st": 1}                               # Lane Pl got nothing new

    from mangotree.brain import sitework
    read = []

    class _SW:
        def __init__(self, mongo):
            self.bt, self.store = bt, None

        def analyse(self, pid):
            read.append(pid)
            return {"overall": "acceptable", "pace": "on_track", "headline": "h", "cost_usd": 0.5}

    monkeypatch.setattr(sitework, "SiteWork", _SW)
    monkeypatch.setattr("mangotree.brain.snapshot.refresh_stage", lambda mongo, store, pid: None)
    out = sitework.after_pull(None)
    assert read == ["durham_st"] and out["properties_with_new_logs"] == ["durham_st"] and out["cost_usd"] == 0.5
    assert sitework.after_pull(None)["properties_with_new_logs"] == []           # the pull is marked: not read twice


# ------------------------------------------------- bill emails: Eastern time, sent by the tick, never twice
def test_eastern_time_and_the_time_a_bill_took():
    from mangotree.core import eastern
    tick = datetime(2026, 11, 12, 21, 10, tzinfo=timezone.utc)                 # a tick, stored in UTC
    assert eastern.label(eastern.to_et(tick)) == "12 Nov 2026, 4:10 PM EST"
    assert eastern.label(eastern.to_et(datetime(2026, 7, 1, 16, 0, tzinfo=timezone.utc))) == "1 Jul 2026, 12:00 PM EDT"   # summer is EDT, not EST
    bill = datetime(2026, 11, 11, 18, 3, 0, tzinfo=timezone.utc)                # Buildertrend's wall clock, stored as it came
    at = eastern.wall_clock_et(bill)
    assert eastern.label(at) == "11 Nov 2026, 6:03 PM EST"                      # read as Eastern, not shifted five hours
    assert eastern.took(at, eastern.to_et(tick)) == "22 hours 7 minutes"
    assert eastern.took(at, at + timedelta(days=2, hours=5, minutes=30)) == "2 days 5 hours"
    assert eastern.took(at, at + timedelta(minutes=12)) == "12 minutes" and eastern.label(None) == "not recorded"


def _bill_mail(monkeypatch):
    import mongomock
    from mangotree.brain import billmail as bm
    from mangotree.mail.outbox import Outbox

    class _M:
        db = mongomock.MongoClient().db

    class _Store:
        def setting(self, key, default=None):
            return default

    mail = bm.BillMail(_M(), _Store(), outbox=Outbox(_M()))
    monkeypatch.setattr(bm.BillMail, "property_rows", lambda self, pid: [("Address", "1631 N Durham St"), ("RKB invested", "$25,000.00")])
    monkeypatch.setattr(bm.BillMail, "property_bill_rows", lambda self, pid, this: ([("Billed in Buildertrend", "$67,050.23 across 16 bills")], []))
    row = {"bill_id": 77, "property_id": "durham_st", "number": "BILL-0018-PO-0002", "title": "General Remodel / Repair-5 (Contractor)", "pay_to": "Tutt Painting and Remodeling LLC",
           "amount": 7531.88, "bill_date": datetime(2026, 11, 11, 18, 3, tzinfo=timezone.utc), "line_items": [{"title": "Framing", "amount": 7531.88, "cost_code": "07 - Framing"}],
           "steps": {"manju_approved": {"at": datetime(2026, 11, 12, 14, 15, tzinfo=timezone.utc), "by_name": "Manjunath Sir"}, "team_reviewed": None,
                     "ready_to_pay": {"at": datetime(2026, 11, 12, 20, 0, tzinfo=timezone.utc), "by_name": "Rakesh Sir"},
                     "paid": {"at": datetime(2026, 11, 12, 21, 10, tzinfo=timezone.utc), "by_name": "Rakesh Sir"}}}
    return mail, row


def test_ready_to_pay_emails_jp_sir_with_the_bill_and_the_property(monkeypatch):
    mail, row = _bill_mail(monkeypatch)
    m = mail.compose(row, "ready_to_pay", "Rakesh Sir")
    assert m["to"] == [("JP Sir", "jp@mtreh.com")] and m["cc"] == []
    assert m["subject"].startswith("Ready to pay — General Remodel / Repair-5 (Contractor) — ") and "$7,531.88" in m["subject"]
    for piece in ("$7,531.88", "11 Nov 2026, 6:03 PM EST", "Tutt Painting and Remodeling LLC", "Framing", "THE PROPERTY", "RKB invested", "$25,000.00",
                  "12 Nov 2026, 9:15 AM EST — Manjunath Sir", "ticked by Rakesh Sir"):
        assert piece in m["text"], piece
    import re
    assert re.search(r"Team reviewed\s+not recorded", m["text"])               # a step nobody ticked is said to be missing, not left out


def test_paid_emails_wes_and_kelly_with_every_time_in_eastern_and_how_long_it_took(monkeypatch):
    mail, row = _bill_mail(monkeypatch)
    m = mail.compose(row, "paid", "Rakesh Sir")
    assert [a for _, a in m["to"]] == ["wes@roiblocks.com", "kelly@roiblocks.com"] and [a for _, a in m["cc"]] == ["manjunath@mtreh.com"]
    assert m["text"].startswith("Wes, Kelly, this bill has been paid.")
    for piece in ("BILL-0018-PO-0002", "$7,531.88", "Bill date     11 Nov 2026, 6:03 PM EST", "Paid          12 Nov 2026, 4:10 PM EST", "Paid within   22 hours 7 minutes of the bill date",
                  "Ready to pay         12 Nov 2026, 3:00 PM EST — Rakesh Sir"):
        assert piece in m["text"], piece
    assert "UTC" not in m["text"] and "RKB invested" not in m["text"]            # Eastern only; the property's money is not sent to the contractor


def test_a_confirmed_tick_sends_at_once_and_an_outage_only_delays_the_email(monkeypatch):
    mail, row = _bill_mail(monkeypatch)
    user = {"user_id": "rakesh", "name": "Rakesh Sir"}
    ob = mail.outbox()
    tried = []

    def accepted(doc):
        tried.append(doc["outbox_id"])
        ob.coll.update_one({"outbox_id": doc["outbox_id"]}, {"$set": {"status": "sent", "sent_at": datetime.now(timezone.utc)}})
        return {"status": "sent"}

    def timing_out(doc):
        tried.append(doc["outbox_id"])
        ob.coll.update_one({"outbox_id": doc["outbox_id"]}, {"$set": {"error": "HTTP 504"}, "$inc": {"attempts": 1}})
        return {"status": "queued", "error": "HTTP 504"}

    assert mail.on_step(row, "team_reviewed", True, user) is None                 # that step sends nothing
    assert mail.on_step(row, "manju_approved", True, user)["status"] == "not_sent" and ob.coll.count_documents({}) == 0   # already ready to pay: JP Sir has that email
    monkeypatch.setattr(ob, "send_one", timing_out)                               # the mail service is down
    st = mail.on_step(row, "ready_to_pay", True, user)
    assert st["now"] == "not_accepted" and st["status"] == "queued" and st["to"] == ["JP Sir"] and len(tried) == 1   # tried at once
    assert ob.coll.find_one({"ref": "77:ready_to_pay"})["status"] == "queued"     # not lost: kept for the retry
    monkeypatch.setattr(ob, "send_one", accepted)                                 # the service is back
    assert mail.on_step(row, "ready_to_pay", True, user)["now"] == "sent"         # the same email goes; not a second one
    assert ob.coll.count_documents({"ref": "77:ready_to_pay"}) == 1 and len(tried) == 2
    assert mail.on_step(row, "ready_to_pay", True, user)["now"] == "already_sent" and len(tried) == 2   # once gone, never again
    st = mail.on_step(row, "paid", True, user)
    assert st["now"] == "sent" and st["to"] == ["Wes Stone", "Kelly Stone"] and st["cc"] == ["Manjunath Sir"]
    monkeypatch.setattr(ob, "send_one", timing_out)
    other = dict(row, bill_id=79)
    mail.on_step(other, "paid", True, user)
    assert mail.on_step(other, "paid", False, user) == {"status": "cancelled"}    # unticked while it had not managed to go: stopped
    hold = dict(row, bill_id=78, title="General Remodel / Repair-5 (Hold-back)")
    assert mail.on_step(hold, "paid", True, user)["status"] == "not_sent" and ob.coll.count_documents({"ref": "78:paid"}) == 0
    assert mail.recipients() == {"manju_approved": {"to": ["JP Sir"], "cc": []}, "ready_to_pay": {"to": ["JP Sir"], "cc": []},
                                 "paid": {"to": ["Wes Stone", "Kelly Stone"], "cc": ["Manjunath Sir"]}}


def test_manju_sir_approved_emails_jp_sir_once(monkeypatch):
    mail, row = _bill_mail(monkeypatch)
    row = dict(row, steps={"manju_approved": {"at": datetime(2026, 11, 12, 14, 15, tzinfo=timezone.utc), "by_name": "Manjunath Sir"}, "team_reviewed": None, "ready_to_pay": None, "paid": None})
    user = {"user_id": "manjunath", "name": "Manjunath Sir"}
    ob = mail.outbox()

    def accepted(doc):
        ob.coll.update_one({"outbox_id": doc["outbox_id"]}, {"$set": {"status": "sent", "sent_at": datetime.now(timezone.utc)}})
        return {"status": "sent"}

    monkeypatch.setattr(ob, "send_one", accepted)
    st = mail.on_step(row, "manju_approved", True, user)
    assert st["now"] == "sent" and st["to"] == ["JP Sir"]
    d = ob.coll.find_one({"ref": "77:manju_approved"})
    assert d["subject"].startswith("Approved — General Remodel / Repair-5 (Contractor) — ") and [x["address"] for x in d["to"]] == ["jp@mtreh.com"] and d["cc"] == []
    for piece in ("JP Sir, this bill has been approved by Manjunath Sir. It is now with you.", "$7,531.88", "Framing", "THE PROPERTY", "/bills/77",
                  "12 Nov 2026, 9:15 AM EST — Manjunath Sir", "“Manju Sir approved” was ticked by Manjunath Sir"):
        assert piece in d["text"], piece
    assert mail.on_step(row, "manju_approved", True, user)["now"] == "already_sent" and ob.coll.count_documents({}) == 1    # ticked again: not a second email
    hold = dict(row, bill_id=78, title="General Remodel / Repair-5 (Hold-back)")
    assert mail.on_step(hold, "manju_approved", True, user)["status"] == "not_sent"


def test_new_bills_are_told_to_manju_sir_once_in_one_email(monkeypatch):
    from mangotree.brain import billmail as bm
    mail, _ = _bill_mail(monkeypatch)
    db = mail.mongo.db
    day = datetime(2026, 11, 23, 13, 0, tzinfo=timezone.utc)
    line = [{"title": "Cabinets", "amount": 100.0}]

    def bill(i, **k):
        return {"bill_id": i, "property_id": "durham_st", "title": f"Bill {i}", "number": f"B-{i}", "pay_to": "KVC", "amount": 100.0 * i, "invoice_date": day,
                "due_date": day + timedelta(days=2), "in_review": True, "status": "In review", "created_by": "Kelly Stone", "line_items": line, **k}
    db["bt_bills"].insert_many([bill(1), bill(2, file_names=["Quote.pdf"]), bill(3, title="Bill 3 (Hold-back)", holdback=True), bill(4, source="contractor"), bill(5, line_items=[]),
                                bill(6), bill(7)])
    db["bill_tracking"].insert_one({"bill_id": 6, "steps": {"manju_approved": {"at": day, "by_name": "Manjunath Sir"}}})      # approved already: nothing to tell
    db["bill_tracking"].insert_one({"bill_id": 7, "told_new": {"at": day}})                                                    # told before
    monkeypatch.setattr(bm.BillMail, "_found", lambda self, i: [f"Line of bill {i}: Not in the record."])
    ob = mail.outbox()
    sent = []

    def accepted(doc):
        sent.append(doc["outbox_id"])
        ob.coll.update_one({"outbox_id": doc["outbox_id"]}, {"$set": {"status": "sent", "sent_at": datetime.now(timezone.utc)}})
        return {"status": "sent"}

    monkeypatch.setattr(ob, "send_one", accepted)
    assert [r["bill_id"] for r in mail.new_bills()] == [1, 2]            # not the hold-back, the portal bill, the one with no lines yet, the approved one, the one told
    st = mail.tell_new()
    assert st["now"] == "sent" and st["bill_ids"] == [1, 2] and len(sent) == 1
    d = ob.coll.find_one({"kind": "bill_new"})
    assert [x["address"] for x in d["to"]] == ["manjunath@mtreh.com"] and d["subject"] == "New bills to approve — 2 bills — $300.00" and d["meta"]["bill_ids"] == [1, 2]
    for piece in ("Manjunath Sir, 2 new bills have come in from Buildertrend", "Bill 1", "Bill 2", "Quote.pdf", "Line of bill 2: Not in the record.", "/bills/1", "25 Nov 2026",
                  "STILL WAITING FOR YOUR APPROVAL FROM BEFORE", "Bill 7", "not an inspection"):
        assert piece in d["text"], piece
    assert "Bill 6" not in d["text"] and "Hold-back" not in d["text"]
    assert mail.tell_new() == {"status": "none"} and len(sent) == 1      # told once: the next pull says nothing about them
    db["bt_bills"].update_one({"bill_id": 5}, {"$set": {"line_items": line}})            # its lines arrive: now it is told, alone
    st = mail.tell_new()
    assert st["bill_ids"] == [5] and ob.coll.find_one({"meta.bill_ids": [5]})["subject"].startswith("New bill to approve — Bill 5 — ")
    assert db["bill_tracking"].find_one({"bill_id": 5})["told_new"]["outbox_id"] == st["outbox_id"]


def test_a_line_buildertrend_ties_to_an_approved_change_order_is_a_change_order_line():
    import mongomock
    from mangotree.brain.moneysheet import MoneySheet

    class _M:
        db = mongomock.MongoClient().db

    sheet = MoneySheet(_M(), store=object())
    estimate = {"groups": [{"title": "Interior", "lines": [{"line_id": 1, "title": "Framing", "cost_code": "07 - Framing", "builder_cost": 5000.0, "price": 5500.0, "po_line_id": 11}]}]}
    bills = [{"bill_id": 1, "status": "In review", "in_review": True, "amount": 4250.0,
              "line_items": [{"title": "Mold remediation - basement", "cost_code": "06 - Subcontractor Services", "amount": 4250.0, "unit_cost": 8500.0, "po_line_id": 555, "variance": None}]}]
    rows, _ = sheet._rows(estimate, bills, set())
    mold = next(r for r in rows if r["title"].startswith("Mold"))
    assert mold["kind"] == "other" and mold["revised"] == 0.0                              # nothing ties it: billed outside the proposal
    rows, _ = sheet._rows(estimate, bills, set(), {555: {"co_id": 9}})
    mold = next(r for r in rows if r["title"].startswith("Mold"))
    assert mold["kind"] == "change_order" and mold["group"] == "Change orders" and mold["change_orders"] == 8500.0 and mold["po_line_ids"] == [555]   # the variance box was left empty
    assert sheet.change_order_for(mold, {555: {"co_id": 9, "number": "0002", "approved": True}})["number"] == "0002"


def test_a_mail_service_outage_never_drops_an_email_but_a_refused_email_ends(monkeypatch):
    import mongomock
    from types import SimpleNamespace
    from mangotree.mail.outbox import Outbox

    class _M:
        db = mongomock.MongoClient().db

    ob = Outbox(_M())
    answer = {"code": 504}

    class Sess:
        def get(self, url, **k):
            return _Resp(200, {"value": []})

        def post(self, url, **k):
            return _Resp(answer["code"])

    ob._client = SimpleNamespace(mailbox="rakesh@mtreh.com", timeout=30, _session=Sess(), auth=SimpleNamespace(access_token=lambda scopes=None: "t"))
    q = ob.queue(kind="bill_step", ref="77:paid", to=[("Wes Stone", "wes@roiblocks.com")], subject="Paid — X", html="<p>x</p>", text="x")
    doc = ob.coll.find_one({"outbox_id": q["outbox_id"]})
    for _ in range(9):                                                            # far more failures than the old limit of six
        assert ob.send_one(doc)["status"] == "queued"
    assert ob.coll.find_one({"outbox_id": q["outbox_id"]})["attempts"] == 9
    answer["code"] = 400                                                          # the email itself is refused: that does end it
    assert ob.send_one(doc)["status"] == "failed"


# ------------------------------------------------- queued mail goes on time, whatever else the scheduler is doing
def test_the_outbox_is_sent_by_its_own_pass_and_only_one_pass_runs_at_a_time():
    import threading
    from mangotree.briefing.morning import Scheduler
    s = Scheduler.__new__(Scheduler)                      # no database, no model: only the sending logic
    s._outbox_lock = threading.Lock()
    s.intake_enabled = True
    sent, recorded = [], []
    s._due_outbox = lambda: True
    s.flush_outbox = lambda: (sent.append(1) or {"sent": 1})
    s._record = lambda job, ok, detail: recorded.append((job, ok))
    assert s.outbox_pass() == {"sent": 1} and sent == [1] and recorded == [("outbox", True)] and s._last_outbox is not None
    s._outbox_lock.acquire()                              # a pass is already running
    assert s.outbox_pass() == {} and sent == [1]          # a second one does nothing, so an email cannot be sent twice
    s._outbox_lock.release()
    s._due_outbox = lambda: False                         # nothing due
    assert s.outbox_pass() == {} and sent == [1]
    s.intake_enabled = False; s._due_outbox = lambda: True
    assert s.outbox_pass() == {} and sent == [1]          # a machine that is not the mail server never sends


def test_a_send_that_timed_out_is_not_sent_twice_if_it_did_go(monkeypatch):
    import mongomock
    from types import SimpleNamespace
    from mangotree.mail.outbox import Outbox

    class _M:
        db = mongomock.MongoClient().db

    ob = Outbox(_M())
    posts = []
    sent_items = {"value": []}

    class Sess:
        def get(self, url, **k):
            return _Resp(200, sent_items)

        def post(self, url, **k):
            posts.append(url)
            return _Resp(504)

    ob._client = SimpleNamespace(mailbox="rakesh@mtreh.com", timeout=30, _session=Sess(), auth=SimpleNamespace(access_token=lambda scopes=None: "t"))
    monkeypatch.setattr(ob, "_find_sent", lambda doc, since: None)
    q = ob.queue(kind="bill_step", ref="77:ready_to_pay", to=[("JP Sir", "jp@mtreh.com")], subject="Ready to pay — X", html="<p>x</p>", text="x")
    doc = ob.coll.find_one({"outbox_id": q["outbox_id"]})
    assert ob.send_one(doc)["status"] == "queued" and len(posts) == 1            # the mail service timed out: kept for another try
    # Sent Items cannot be read either: we cannot tell whether it went, so this try does not send.
    readable = Sess.get
    Sess.get = lambda self, url, **k: _Resp(504)
    assert ob.send_one(doc)["status"] == "queued" and len(posts) == 1
    assert ob.coll.find_one({"outbox_id": q["outbox_id"]})["attempts"] == 1
    Sess.get = readable
    # ...but the email did in fact go out. The next try finds it in Sent Items and does not send again.
    sent_items["value"] = [{"id": "m1", "subject": "Ready to pay — X", "internetMessageId": "<a@b>", "conversationId": "c1",
                            "toRecipients": [{"emailAddress": {"address": "JP@mtreh.com"}}]}]
    assert ob.send_one(doc)["status"] == "sent" and len(posts) == 1
    assert ob.coll.find_one({"outbox_id": q["outbox_id"]})["found_in_sent_items"] is True


def test_a_failed_send_is_retried_within_minutes(monkeypatch):
    import mongomock
    import threading
    from mangotree.briefing.morning import Scheduler
    from mangotree.mail.outbox import Outbox

    class _M:
        db = mongomock.MongoClient().db

    s = Scheduler.__new__(Scheduler)
    s.mongo, s._outbox, s._outbox_lock = _M(), Outbox(_M()), threading.Lock()
    now = datetime.now(timezone.utc)
    s._last_outbox = now - timedelta(minutes=3)                                   # the ten-minute round is not due
    s._outbox.coll.insert_one({"outbox_id": "ob-1", "status": "queued", "attempts": 1, "queued_at": now - timedelta(minutes=9),
                               "send_after": now - timedelta(minutes=7), "last_attempt_at": now - timedelta(seconds=20)})
    assert s._due_outbox() is False                                               # tried 20 seconds ago: wait the minute
    s._outbox.coll.update_one({"outbox_id": "ob-1"}, {"$set": {"last_attempt_at": now - timedelta(seconds=75)}})
    assert s._due_outbox() is True                                                # a minute has passed: try again
    s._outbox.coll.update_one({"outbox_id": "ob-1"}, {"$set": {"attempts": 3}})
    assert s._due_outbox() is False                                               # third failure waits four minutes


# ------------------------------------------------- the side panel's three lists, and days on the market
def test_properties_sort_into_construction_market_and_non_performing():
    from mangotree.brain.snapshot import days_on_market, group_of, stage_view
    assert group_of({"stage": "construction", "recovery": False}) == "construction"
    assert group_of({"stage": "closing"}) == "construction" and group_of(None) == "construction"
    assert group_of({"stage": "listed"}) == "market" and group_of({"stage": "under_contract"}) == "market"
    assert group_of({"stage": "listed", "recovery": True}) == "nonperforming"      # a foreclosure is non-performing even if listed
    assert group_of({"stage": "sold_repaid"}) == "sold"
    listed = datetime(2026, 10, 1)
    today = datetime(2026, 11, 13, 3, 0, tzinfo=timezone.utc)                       # still 12 November in US Eastern
    assert days_on_market({"stage": "listed", "listed_date": listed}, today) == 42
    assert days_on_market({"stage": "listed", "listed_date": None}, today) is None  # no record of the date: no number
    assert days_on_market({"stage": "construction", "listed_date": listed}, today) is None
    v = stage_view({"stage": {"stage": "listed", "recovery": False, "listed_date": listed}})
    assert v["group"] == "market" and v["on_market"] is True and v["days_on_market"] >= 42 and v["listed_date"].hour == 12


# ------------------------------------------------- every model call starts from the firm's deal rules
def test_the_deal_model_is_part_of_the_shared_core():
    from mangotree.brain import prompts
    from mangotree.brain.dealmodel import DEAL_MODEL
    assert DEAL_MODEL in prompts.CORE
    for rule in ("Months 1 to 6: the homeowner is charged no interest", "From month 7: interest accrues against the homeowner on the FULL note amount",
                 "A construction draw pays 90% against completed work", "65% of ARV", "never to ROI Blocks", "WHAT STAYS INSIDE RKB", "NOT YET SETTLED"):
        assert rule in prompts.CORE, rule


def test_the_core_states_how_the_markup_is_shared_and_no_longer_says_no_profit_share():
    from mangotree.brain import prompts
    assert "off the top of the markup, RKB takes its two points and its interest for the" in prompts.CORE
    assert "RKB gets 50% of the remainder; ROI Blocks gets 25% of it at the start and 25% after the" in prompts.CORE
    assert "no profit share" not in prompts.CORE


# ------------------------------------------------- the proposal, line by line, from Buildertrend's Estimate
def test_an_estimate_is_stored_line_by_line_with_cost_markup_and_price(monkeypatch):
    import mongomock
    from mangotree.brain.buildertrend import Buildertrend

    class _M:
        db = mongomock.MongoClient().db

    bt = Buildertrend(_M())
    monkeypatch.setattr(type(bt.estimates), "bulk_write", lambda self, ops, ordered=False: [self.update_one(o._filter, o._doc, upsert=True) for o in ops], raising=False)
    bt.jobs.insert_one({"job_id": 45, "property_id": "durham_st"})

    def line(t, code, cost, price, order):
        return {"id": order, "itemTitle": t, "costCodeTitle": code, "builderCost": cost, "ownerPrice": price, "markupAmount": price - cost, "markupPercent": 55.5,
                "quantity": 1, "unit": "EA", "unitCost": cost, "worksheetDisplayOrder": order, "hasRelatedPurchaseOrder": True}

    ws = {"worksheetId": 9, "worksheetLocked": True, "lockedByName": "Kelly Stone", "defaultMarkup": 55.5, "formatData": [
        {"title": "02 - Demolition", "displayOrder": 2, "lineItems": [line("Disposal", "02 - Demolition", 1500, 2332.5, 2), line("Demolition Labor", "02 - Demolition", 3000, 4665, 1)],
         "subGroups": [{"title": "2.1 Interior", "displayOrder": 1, "lineItems": [line("Haul", "02 - Demolition", 100, 155.5, 3)]}]},
        {"title": "01 - Permits", "displayOrder": 1, "lineItems": [line("Permits", "03 - Permits", 500, 777.5, 1)]}]}
    r = bt.import_estimates({"estimates": {"45": ws, "99": ws}})
    assert r["estimates"] == 1 and r["lines"] == 4 and r["unmatched"] == [99]
    e = bt.estimate_of("durham_st")
    assert [g["title"] for g in e["groups"]] == ["01 - Permits", "02 - Demolition", "2.1 Interior"] and e["groups"][2]["parent"] == "02 - Demolition"
    assert [x["title"] for x in e["groups"][1]["lines"]] == ["Demolition Labor", "Disposal"]          # in the order the proposal lists them
    assert e["totals"] == {"builder_cost": 5100.0, "price": 7930.5, "markup": 2830.5, "lines": 4} and e["locked"] is True and e["locked_by"] == "Kelly Stone"


# ------------------------------------------------- the money sheet: proposal lines against the bills
def _money_sheet(monkeypatch):
    import mongomock
    from mangotree.brain import moneysheet
    from mangotree.brain.store import BrainStore

    class _M:
        db = mongomock.MongoClient().db

    m = _M()
    ms = moneysheet.MoneySheet(m, BrainStore(m))
    monkeypatch.setattr(moneysheet.snapshot, "numbers", lambda store, pid, file: {
        "main": [{"key": "invested", "value": "$25,000.00", "note": "to Sep 30, 2026"}, {"key": "note_amount", "value": None}, {"key": "maturity", "value": None}],
        "extra": {"closing": {"value": "2026-09-01"}}, "in_workbooks": True})
    est = lambda i, title, code, cost: {"line_id": i, "title": title, "cost_code": code, "builder_cost": cost, "price": round(cost * 1.5, 2)}
    m.db["bt_estimates"].insert_one({"property_id": "durham_st", "job_id": 45, "locked": True, "totals": {"builder_cost": 17700.0, "price": 26550.0, "markup": 8850.0, "lines": 3},
                                     "groups": [{"title": "03 - Structural", "lines": [est(1, "Framing/Masonry", "44- Carpentry", 12000.0), est(2, "Framing/Masonry", "44- Carpentry", 2700.0)]},
                                                {"title": "02 - Demolition", "lines": [est(3, "Demolition Labor", "02 - Demolition", 3000.0)]}]})
    li = lambda title, code, unit, amount, variance=None: {"title": title, "cost_code": code, "unit_cost": unit, "amount": amount, "variance": variance}
    lines = lambda f: [li("Framing/Masonry", "44- Carpentry", 12000.0, 6000.0 * f), li("Framing/Masonry", "44- Carpentry", 2700.0, 0.0), li("Demolition Labor", "02 - Demolition", 3000.0, 3000.0 * f),
                       li("Roof Framing", "51 - Roofing", 3600.0, 3600.0 * f, "72 - Customer change order")]
    m.db["bt_bills"].insert_many([
        {"bill_id": 1, "property_id": "durham_st", "title": "Repair-1 (Contractor)", "amount": 11340.0, "status": "Paid", "holdback": False, "invoice_date": datetime(2026, 10, 1), "line_items": lines(0.9)},
        {"bill_id": 2, "property_id": "durham_st", "title": "Repair-1 (Hold-back)", "amount": 1260.0, "status": "Ready for payment", "holdback": True, "invoice_date": datetime(2026, 10, 1), "line_items": lines(0.1)},
        {"bill_id": 3, "property_id": "durham_st", "title": "Windows (materials)", "amount": 954.0, "status": "In review", "in_review": True, "holdback": False, "invoice_date": datetime(2026, 10, 28),
         "line_items": [li("", "06 - Subcontractor Services", 954.0, 954.0)]},
        {"bill_id": 4, "property_id": "durham_st", "title": "Old bill", "amount": 100.0, "status": "Paid", "holdback": False, "invoice_date": datetime(2026, 9, 5)},
    ])
    return ms, m


def test_the_sheet_puts_every_bill_line_on_its_proposal_row_and_adds_up(monkeypatch):
    ms, m = _money_sheet(monkeypatch)
    s = ms.build("durham_st", today=datetime(2027, 3, 11, tzinfo=timezone.utc))
    rows = {(r["title"], r["proposal"]): r for r in s["rows"]}
    big = rows[("Framing/Masonry", 12000.0)]                                        # two lines share a name: told apart by their price
    assert (big["billed"], big["paid"], big["held_back"], big["left"], big["billed_percent"]) == (6000.0, 5400.0, 600.0, 6000.0, 50)
    assert rows[("Framing/Masonry", 2700.0)]["billed"] == 0 and rows[("Demolition Labor", 3000.0)]["left"] == 0
    co = next(r for r in s["rows"] if r["kind"] == "change_order")
    assert (co["title"], co["change_orders"], co["revised"], co["billed"], co["left"]) == ("Roof Framing", 3600.0, 3600.0, 3600.0, 0.0)
    other = next(r for r in s["rows"] if r["kind"] == "other")
    assert other["in_review"] == 954.0 and other["left"] == 0.0                     # billed outside the proposal: shown, never netted off it
    t = s["totals"]
    assert t["proposal"] == 17700.0 and t["change_orders"] == 3600.0 and t["revised"] == 21300.0
    assert t["billed"] == 13554.0 == round(sum(b["amount"] for b in s["bills"]) - 100.0, 2)   # every bill that has lines is in the columns...
    assert "1 bill(s) have not had their lines read" in s["notes"][0]                # ...and the one without lines is named, not hidden
    assert t["paid"] + t["held_back"] + t["in_review"] + t["to_pay"] == t["billed"]
    mk = s["deal"]["markup"]                                                         # the firm's rule: points and six months' interest on the builder cost, then halves
    assert (mk["points"], mk["six_months_interest"], mk["remainder"], mk["rkb_half"], mk["roi_at_start"]) == (354.0, 1239.0, 7257.0, 3628.5, 1814.25)
    it = s["deal"]["interest"]
    assert it["starts"].strftime("%Y-%m-%d") == "2027-03-01" and it["why_not"] == "the amount on the note is not on record" and it["accrued"] is None


def test_only_jp_and_rakesh_change_a_figure_and_the_change_is_recorded(monkeypatch):
    import pytest
    ms, m = _money_sheet(monkeypatch)
    jp, manju = {"user_id": "jp", "name": "JP Sir", "role": "accountant"}, {"user_id": "manjunath", "name": "Manjunath Sir", "role": "operations"}
    with pytest.raises(PermissionError):
        ms.set_figure("durham_st", "note_amount", "156744", manju)
    with pytest.raises(ValueError):
        ms.set_figure("durham_st", "rate", "140", jp)
    ms.set_figure("durham_st", "note_amount", "$156,744.00", jp)
    ms.set_figure("durham_st", "rate", "18", jp)
    s = ms.build("durham_st", today=datetime(2027, 3, 11, tzinfo=timezone.utc))
    f = s["figures"]["note_amount"]
    assert f["value"] == 156744.0 and f["system"] is None and f["set_by"] == "JP Sir"
    it = s["deal"]["interest"]                                                       # six months free, then daily on the FULL note at the note's rate
    assert it["daily"] == round(156744.0 * 0.18 / 365, 2) and it["days"] == 10 and it["accrued"] == round(it["daily"] * 10, 2)
    assert s["figures"]["funded"]["value"] == 25000.0 and "workbook" in s["figures"]["funded"]["source"]
    key = next(r["key"] for r in s["rows"] if r["title"] == "Demolition Labor")
    ms.set_line("durham_st", key, manju, work_done="100", note="checked on site 9 Mar")
    with pytest.raises(PermissionError):
        ms.set_line("durham_st", key, {"user_id": "wes", "role": "contractor"}, note="x")
    s = ms.build("durham_st")
    row = next(r for r in s["rows"] if r["key"] == key)
    assert (row["work_done"], row["note"], row["input_by"]) == (100, "checked on site 9 Mar", "Manjunath Sir")
    assert [h["what"] for h in s["history"]] == ["line", "figure", "figure"]          # newest first
    ms.set_figure("durham_st", "note_amount", "", jp)                                # cleared: back to the system's own reading
    assert ms.build("durham_st")["figures"]["note_amount"]["value"] is None
    assert len(ms.xlsx("durham_st")) > 4000


# ------------------------------------------------- follow-ups: worked out from the records, never kept by hand
def _follow(monkeypatch):
    import mongomock
    from mangotree.brain import followlist, moneysheet
    from mangotree.brain.store import BrainStore

    class _M:
        db = mongomock.MongoClient().db

    m = _M()
    monkeypatch.setattr(followlist, "name_of", lambda pid: {"durham_st": "1631 North Durham St", "marmon": "3704 Marmon Ave"}.get(pid, pid))
    monkeypatch.setattr(moneysheet.snapshot, "numbers", lambda store, pid, file: {
        "main": [{"key": "invested", "value": "$25,000.00"}, {"key": "note_amount", "value": None}, {"key": "maturity", "value": "2027-01-10"}],
        "extra": {"closing": {"value": "2026-09-01"}}, "in_workbooks": True})
    fu = followlist.FollowUps(m, BrainStore(m))
    m.db["property_files"].insert_many([{"property_id": "durham_st", "stage": {"stage": "construction", "recovery": False}},
                                        {"property_id": "marmon", "stage": {"stage": "construction", "recovery": False}},
                                        {"property_id": "tahona", "stage": {"stage": "listed", "recovery": False}}])
    m.db["bt_jobs"].insert_one({"job_id": 45, "property_id": "durham_st"})
    m.db["bt_estimates"].insert_one({"property_id": "durham_st", "job_id": 45, "locked": False, "totals": {"builder_cost": 3000.0, "price": 4500.0},
                                     "groups": [{"title": "02 - Demolition", "lines": [{"line_id": 3, "title": "Demolition Labor", "cost_code": "02 - Demolition", "builder_cost": 3000.0, "price": 4500.0}]}]})
    li = lambda amount, variance=None, title="Demolition Labor", unit=3000.0: {"title": title, "cost_code": "02 - Demolition", "unit_cost": unit, "amount": amount, "variance": variance}
    day = lambda d: datetime(2026, 11, d)
    m.db["bt_bills"].insert_many([
        {"bill_id": 1, "property_id": "durham_st", "title": "Repair-1 (Contractor)", "amount": 2700.0, "status": "Ready for payment", "holdback": False, "invoice_date": day(1), "line_items": [li(2700.0)]},
        {"bill_id": 2, "property_id": "durham_st", "title": "Repair-1 (Hold-back)", "amount": 300.0, "status": "Ready for payment", "holdback": True, "invoice_date": day(1), "line_items": [li(300.0)]},
        {"bill_id": 3, "property_id": "durham_st", "title": "Repair-2 (Contractor)", "amount": 900.0, "status": "In review", "in_review": True, "holdback": False, "invoice_date": day(9), "created": day(11),
         "line_items": [li(900.0)]},
        {"bill_id": 4, "property_id": "durham_st", "title": "Roof framing", "amount": 500.0, "status": "Paid", "holdback": False, "invoice_date": day(2),
         "line_items": [li(500.0, "72 - Customer change order", "Roof Framing", 500.0)]},
    ])
    m.db["bt_daily_logs"].insert_one({"log_id": 1, "property_id": "durham_st", "date": day(1)})
    return fu, m


def test_follow_ups_come_from_the_records_and_each_has_one_owner(monkeypatch):
    fu, m = _follow(monkeypatch)
    today = datetime(2026, 11, 13, 12, tzinfo=timezone.utc)
    items = fu.build(today=today)
    by = {i["kind"]: i for i in items}
    assert {i["property_id"] for i in items} == {"durham_st", "marmon"}                 # only the properties under construction
    assert by["approve_bill"]["owner"] == "manju" and by["approve_bill"]["days"] == 4 and by["approve_bill"]["level"] == "high"
    assert by["pay_bills"]["owner"] == "jp" and by["pay_bills"]["amount"] == 2700.0     # the hold-back is not a bill to pay now
    assert by["overbilled"]["owner"] == "manju" and by["overbilled"]["amount"] == 900.0  # 3,900 billed on a 3,000 line
    assert by["change_order"]["owner"] == "jp" and by["figures"]["owner"] == "jp" and "amount on the note" in by["figures"]["title"]
    assert by["proposal_open"]["owner"] == "wes" and by["no_log"]["owner"] == "wes" and by["no_log"]["days"] == 12
    assert by["maturity"]["owner"] == "rakesh" and "in 58 days" in by["maturity"]["title"]
    assert by["no_job"]["property_id"] == "marmon"
    msg = fu.message_for_wes(items)
    assert "1631 North Durham St:" in msg and "No daily log for 12 days" in msg and "3704 Marmon Ave:" in msg and "Approve or query" not in msg


def test_a_follow_up_goes_by_itself_and_one_put_aside_returns_when_things_change(monkeypatch):
    fu, m = _follow(monkeypatch)
    today = datetime(2026, 11, 13, 12, tzinfo=timezone.utc)
    jp = {"user_id": "jp", "name": "JP Sir", "role": "accountant"}
    key = next(i["key"] for i in fu.build(today=today) if i["kind"] == "pay_bills")
    fu.mark(key, "done", jp, "wire sent 12 Nov")
    assert "pay_bills" not in {i["kind"] for i in fu.build(today=today)}                # put aside: not on the list
    aside = next(i for i in fu.build(today=today, include_put_aside=True) if i["key"] == key)
    assert aside["mark"]["state"] == "done" and aside["mark"]["by_name"] == "JP Sir"
    m.db["bill_tracking"].insert_one({"bill_id": 3, "steps": {"manju_approved": {"at": datetime(2026, 11, 13), "by_name": "Manjunath Sir"}}})
    items = fu.build(today=today)
    assert "approve_bill" not in {i["kind"] for i in items}                             # approved: that item went by itself
    again = next(i for i in items if i["kind"] == "pay_bills")
    assert again["key"] != key and again["amount"] == 3600.0                            # a new bill is waiting: JP's item is back
    m.db["bt_bills"].update_many({"bill_id": {"$in": [1, 3]}}, {"$set": {"status": "Paid"}})
    assert "pay_bills" not in {i["kind"] for i in fu.build(today=today)}                # paid in Buildertrend: nothing to chase
    a = fu.alerts({"role": "operations"}, today=today)
    assert a["mine"]["owner"] == "manju" and a["mine"]["open"] == 1 and a["counts"]["wes"]["open"] == 3
    s = fu.sheet.build("durham_st", today=today)
    assert s["payments"]["paid"] == 4100.0 and s["payments"]["paid_count"] == 3 and s["payments"]["held_back"] == 300.0 and s["payments"]["to_pay"] == 0.0


def test_a_bill_line_goes_to_the_proposal_line_buildertrend_ties_it_to_and_is_never_guessed(monkeypatch):
    # Lane Pl, 16 Nov 2026: two "Plumbing- Modify and Upgrade" lines, same cost code, same unit price. The bill's
    # $1,433.61 was put on the $3,882.68 line ("most room left"); Buildertrend has it on the $3,185.79 one.
    ms, m = _money_sheet(monkeypatch)
    plumb = lambda i, cost, po, text: {"line_id": i, "title": "Plumbing- Modify and Upgrade", "cost_code": "47 - Plumbing", "builder_cost": cost, "unit_cost": 995.56,
                                       "price": cost, "po_line_id": po, "description": text}
    m.db["bt_estimates"].update_one({"property_id": "durham_st"}, {"$push": {"groups": {"title": "03 - Plumbing", "lines": [
        plumb(7, 3882.68, 329, "Repair leak in main level bathroom."), plumb(8, 3185.79, 298, "Install water lines to move washer.")]}}})
    line = lambda **more: {"title": "Plumbing- Modify and Upgrade", "cost_code": "47 - Plumbing", "unit_cost": 995.56, "amount": 1433.61, **more}
    bill = lambda i, **more: {"bill_id": i, "property_id": "durham_st", "title": "Remodel-6", "amount": 1433.61, "status": "Paid", "holdback": False,
                              "invoice_date": datetime(2026, 11, 13), "line_items": [line(**more)]}
    billed = lambda: {r["proposal"]: r["billed"] for r in ms.build("durham_st")["rows"] if r["title"].startswith("Plumbing")}
    m.db["bt_bills"].insert_one(bill(9, po_line_id=298))                              # Buildertrend's own tie: the purchase-order line
    assert billed() == {3882.68: 0.0, 3185.79: 1433.61}
    m.db["bt_bills"].delete_one({"bill_id": 9})
    m.db["bt_bills"].insert_one(bill(10, description="Install water lines to move washer."))   # no tie read yet: the description leaves one line
    assert billed() == {3882.68: 0.0, 3185.79: 1433.61}
    m.db["bt_bills"].delete_one({"bill_id": 10})
    m.db["bt_bills"].insert_one(bill(11))                                             # nothing tells the two apart: not placed, never guessed
    s = ms.build("durham_st")
    assert {r["proposal"]: r["billed"] for r in s["rows"] if r["kind"] == "proposal" and r["title"].startswith("Plumbing")} == {3882.68: 0.0, 3185.79: 0.0}
    loose = next(r for r in s["rows"] if r.get("unplaced"))
    assert (loose["kind"], loose["billed"]) == ("other", 1433.61) and "more than once" in loose["group"]
    assert any(o["amount"] == 1433.61 for o in s["outside"])                          # listed where a person puts it on a line


def test_in_review_on_the_sheet_is_the_need_your_approval_list_not_buildertrends_in_review_tab(monkeypatch):
    ms, m = _money_sheet(monkeypatch)
    li = {"title": "Demolition Labor", "cost_code": "02 - Demolition", "unit_cost": 3000.0, "amount": 400.0}
    m.db["bt_bills"].insert_one({"bill_id": 9, "property_id": "durham_st", "title": "Under the tab only", "amount": 400.0, "status": "In review", "in_review": False,
                                 "holdback": False, "invoice_date": datetime(2026, 11, 1), "line_items": [li]})
    # Approved in Buildertrend but not paid, with its hold-back twin: not counted either — the sheet takes paid bills and the approval list only.
    ready = lambda i, title, amount, held: {"bill_id": i, "property_id": "durham_st", "title": title, "amount": amount, "status": "Ready for payment", "holdback": held,
                                            "invoice_date": datetime(2026, 11, 5), "line_items": [{**li, "amount": amount}]}
    m.db["bt_bills"].insert_many([ready(10, "Repair-2 (Contractor)", 270.0, False), ready(11, "Repair-2 (Hold-back)", 30.0, True)])
    s = ms.build("durham_st")
    assert s["totals"]["in_review"] == 954.0 and s["payments"]["in_review"] == 954.0 and s["payments"]["in_review_count"] == 1   # only the bill on the approval list
    demo = next(r for r in s["rows"] if r["title"] == "Demolition Labor")
    assert (demo["billed"], demo["held_back"], demo["billed_all"]) == (3000.0, 300.0, 3700.0)                                    # not in the columns; the over-billing check still sees them
    assert any("3 bill(s) are neither paid nor on RKB's approval list ($700.00)" in n and "Repair-2 (Contractor) $270.00" in n for n in s["notes"])
    assert {9, 10, 11} <= {b["bill_id"] for b in s["bills"]}                                                                     # ...and they stay in the bill list
    assert s["totals"]["paid"] == 11340.0 and s["payments"]["paid"] == 11440.0 and s["payments"]["to_pay"] == 0.0                # paid is paid bills only
    assert s["totals"]["to_pay"] == 0.0 and s["payments"]["held_back"] == 1260.0                                                 # the hold-back of a counted bill stays held back


# ------------------------------------------------- the sheet as a funding ledger
def test_every_dollar_of_the_builder_cost_is_in_one_place_and_people_can_write_approved_and_paid(monkeypatch):
    import pytest
    ms, m = _money_sheet(monkeypatch)
    jp, manju = {"user_id": "jp", "name": "JP Sir", "role": "accountant"}, {"user_id": "manjunath", "name": "Manjunath Sir", "role": "operations"}
    s = ms.build("durham_st")
    f = s["funding"]
    assert (f["budget"], f["paid"], f["held_back"], f["in_review"], f["to_pay"], f["not_billed"], f["left"]) == (21300.0, 11340.0, 1260.0, 0.0, 0.0, 8700.0, 9960.0)
    assert round(f["paid"] + f["held_back"] + f["to_pay"] + f["in_review"] + f["not_billed"], 2) == f["budget"]     # nothing counted twice, nothing lost
    assert [o["title"] for o in s["outside"]] == ["06 - Subcontractor Services"] or s["outside"][0]["amount"] == 954.0  # the bill that is not a proposal line
    assert s["outside"][0]["category"] is None and f["outside"][-1]["label"] == "Not yet named"                      # a person has to say what it is
    demo = next(r for r in s["rows"] if r["title"] == "Demolition Labor")
    assert (demo["approved"], demo["paid"], demo["approved_by"], demo["to_fund"]) == (3000.0, 2700.0, None, 300.0)   # as Buildertrend shows it
    ms.set_line("durham_st", demo["key"], manju, approved="2,500")                    # Manjunath Sir approves less than was billed
    ms.set_line("durham_st", demo["key"], jp, paid="$2,000.00")                       # JP Sir has paid 2,000 of it so far
    ms.set_line("durham_st", s["outside"][0]["key"], jp, category="contingency")      # ...and names the payment outside the proposal
    with pytest.raises(ValueError):
        ms.set_line("durham_st", demo["key"], jp, paid="lots")
    s = ms.build("durham_st")
    demo = next(r for r in s["rows"] if r["key"] == demo["key"])
    assert (demo["approved"], demo["approved_by"], demo["paid"], demo["paid_by"], demo["sys_paid"], demo["to_fund"]) == (2500.0, "Manjunath Sir", 2000.0, "JP Sir", 2700.0, 1000.0)
    assert demo["to_pay"] == 200.0 and s["funding"]["paid"] == 10640.0 and s["funding"]["left"] == 10660.0           # 2,500 approved - 2,000 paid - 300 held back
    assert s["outside"][0]["category"] == "contingency" and next(c for c in s["funding"]["outside"] if c["key"] == "contingency")["count"] == 1
    ms.set_line("durham_st", demo["key"], jp, paid="")                                # taken away: back to what Buildertrend shows
    assert next(r for r in ms.build("durham_st")["rows"] if r["key"] == demo["key"])["paid"] == 2700.0


def test_a_payment_to_the_homeowner_is_written_by_a_person_and_counted_apart_from_the_builder_cost(monkeypatch):
    import pytest
    ms, m = _money_sheet(monkeypatch)
    jp = {"user_id": "jp", "name": "JP Sir", "role": "accountant"}
    with pytest.raises(ValueError):
        ms.save_entry("durham_st", jp, category="", title="x", amount="100")
    with pytest.raises(PermissionError):
        ms.save_entry("durham_st", {"role": "contractor"}, category="homeowner", amount="100")
    e = ms.save_entry("durham_st", jp, category="homeowner", title="Paid to Tysha Redman at closing", amount="$5,000", date="2026-09-01", approved=True, paid=True)
    ms.save_entry("durham_st", jp, category="contingency", title="Sewer line", amount="1800", approved=True)
    s = ms.build("durham_st")
    f = s["funding"]
    assert (f["homeowner_paid"], f["homeowner_count"], f["outside_paid"], f["budget"], f["paid"], f["total_paid_out"]) == (5000.0, 1, 5000.0, 21300.0, 11340.0, 16340.0)
    mine = next(o for o in s["outside"] if o["key"] == e["id"])
    assert (mine["source"], mine["paid"], mine["by_name"], mine["date"].strftime("%Y-%m-%d")) == ("entry", 5000.0, "JP Sir", "2026-09-01")
    ms.save_entry("durham_st", jp, entry_id=e["id"], category="homeowner", title="Paid to Tysha Redman at closing", amount="5000", paid=False)
    assert ms.build("durham_st")["funding"]["homeowner_paid"] == 0.0                   # unticked: not counted as paid
    ms.delete_entry("durham_st", e["id"], jp)
    s = ms.build("durham_st")
    assert e["id"] not in [o["key"] for o in s["outside"]] and s["history"][0]["what"] == "payment_removed"
    assert len(ms.xlsx("durham_st")) > 5000


def test_a_bill_under_another_name_is_put_on_its_line_by_a_person_never_by_itself(monkeypatch):
    import pytest
    ms, m = _money_sheet(monkeypatch)
    manju = {"user_id": "manjunath", "name": "Manjunath Sir", "role": "operations"}
    li = lambda title, code, amount: {"title": title, "cost_code": code, "unit_cost": amount, "amount": amount, "variance": None}
    m.db["bt_bills"].insert_many([
        {"bill_id": 20, "property_id": "durham_st", "title": "Demo crew", "amount": 400.0, "status": "Paid", "holdback": False, "invoice_date": datetime(2026, 10, 3),
         "line_items": [li("Trash out", "02 - Demolition", 400.0)]},                          # same cost code as the one Demolition line, in proportion
        {"bill_id": 21, "property_id": "durham_st", "title": "Taxes", "amount": 24000.0, "status": "Paid", "holdback": False, "invoice_date": datetime(2026, 10, 4),
         "line_items": [li("Delinquent taxes", "02 - Demolition", 24000.0)]},                 # same code, but eight times the line: no suggestion
        {"bill_id": 22, "property_id": "durham_st", "title": "Framing extra", "amount": 500.0, "status": "Paid", "holdback": False, "invoice_date": datetime(2026, 10, 5),
         "line_items": [li("Extra studs", "44- Carpentry", 500.0)]},                          # two proposal lines share this code: no suggestion
    ])
    s = ms.build("durham_st")
    out = {o["title"]: o for o in s["outside"]}
    demo = next(r for r in s["rows"] if r["title"] == "Demolition Labor")
    assert out["Trash out"]["suggest"] == {"key": demo["key"], "title": "Demolition Labor"}
    assert out["Delinquent taxes"]["suggest"] is None and out["Extra studs"]["suggest"] is None and s["funding"]["suggested"] == 1
    assert demo["billed"] == 3000.0 and s["outside"][0]["title"] == "Delinquent taxes"        # nothing has moved; the largest unnamed is first
    with pytest.raises(ValueError):
        ms.set_line("durham_st", demo["key"], manju, assign=demo["key"])                     # a proposal line cannot be put on a line
    assert ms.accept_suggestions("durham_st", manju) == {"assigned": 1}
    ms.set_line("durham_st", out["Delinquent taxes"]["key"], manju, category="homeowner")
    s = ms.build("durham_st")
    demo = next(r for r in s["rows"] if r["key"] == demo["key"])
    assert (demo["billed"], demo["paid"], demo["to_fund"], demo["includes"]) == (3400.0, 3100.0, -100.0, [{"key": out["Trash out"]["key"], "title": "Trash out", "amount": 400.0}])
    assert "Trash out" not in [o["title"] for o in s["outside"]] and s["funding"]["homeowner_paid"] == 24000.0
    assert round(sum(r["billed"] for r in s["rows"]) , 2) == round(sum(b["amount"] for b in s["bills"]) - 100.0, 2)   # still every bill line, once
    ms.set_line("durham_st", out["Trash out"]["key"], manju, assign="")                      # taken off the line again
    s = ms.build("durham_st")
    assert next(r for r in s["rows"] if r["key"] == demo["key"])["billed"] == 3000.0 and "Trash out" in [o["title"] for o in s["outside"]]


def test_a_draft_is_closed_once_rkb_has_replied_to_that_email_even_if_not_to_every_point():
    from mangotree.brain.answered import replied
    to_him = {"link": "same_conversation", "reached_sender": True}
    assert replied({"status": "answered", "by": [{"link": "to_same_person", "reached_sender": True}]})
    assert replied({"status": "partly_answered", "by": [to_him]})                                              # Rakesh Sir replied in the conversation: no draft waits
    assert replied({"status": "partly_answered", "by": [{"link": "direct_reply", "reached_sender": True}]})
    assert not replied({"status": "partly_answered", "by": [{"link": "same_conversation", "reached_sender": False}]})   # an internal forward: the writer has heard nothing
    assert not replied({"status": "partly_answered", "by": [{"link": "to_same_person", "reached_sender": True}]})       # another subject: may be another matter
    assert not replied({"status": "not_answered", "by": []}) and not replied({"status": "unknown", "by": [to_him]})
    from mangotree.brain.drafts import _left_open
    assert _left_open({"status": "partly_answered", "still_owed": ["the wire date"]}) == " Not taken up in that reply: the wire date."
    assert _left_open({"status": "answered", "still_owed": []}) == ""


def test_an_old_partly_answered_is_looked_at_once_more_and_a_reply_in_the_conversation_is_never_crowded_out():
    import mongomock
    from mangotree.brain.answered import RULE, Answered
    from mangotree.brain.drafts import _unseen
    assert _unseen({"status": "partly_answered", "latest": "a"}, "a")                      # judged before a reply to that email closed a draft
    assert not _unseen({"status": "partly_answered", "latest": "a", "rule": RULE}, "a")    # judged under today's rule: not paid for twice
    assert not _unseen({"status": "not_answered", "latest": "a"}, "a") and _unseen({"status": "not_answered", "latest": "a"}, "b")

    class M:
        artifacts = mongomock.MongoClient().db["artifacts"]

    class R:
        def rkb_addresses(self):
            return ["rakesh@mtreh.com"]
    asked = {"sha256": "in", "source_type": "email", "date": datetime(2026, 11, 9), "thread_key": "t-questions", "participants": {"from": ["wes@roiblocks.com"]}}
    other = [{"sha256": f"o{i:02d}", "source_type": "email", "date": datetime(2026, 11, 9, 1) + timedelta(hours=i), "thread_key": f"t{i}",
              "participants": {"from": ["rakesh@mtreh.com"], "to": ["wes@roiblocks.com"]}} for i in range(30)]
    reply = {"sha256": "reply", "source_type": "email", "date": datetime(2026, 11, 12), "thread_key": "t-questions",
             "participants": {"from": ["rakesh@mtreh.com"], "to": ["wes@roiblocks.com"]}}
    M.artifacts.insert_many([asked, *other, reply])
    cands = Answered(M(), R()).candidates(asked)
    assert len(cands) == 26 and cands[-1]["sha256"] == "reply" and cands[-1]["link"] == "same_conversation"      # the 31st email RKB sent him, still seen


# ------------------------------------------------- one bill, checked line by line
def _bill_check(monkeypatch):
    from mangotree.brain.billcheck import BillCheck
    ms, m = _money_sheet(monkeypatch)
    return BillCheck(m, ms.store), m


def test_a_bill_is_checked_as_one_request_with_its_hold_back_and_each_line_on_its_proposal_line(monkeypatch):
    bc, m = _bill_check(monkeypatch)
    d = bc.draw(2)                                                      # opened from the hold-back bill: it is the same request
    assert (d["bill_id"], d["title"], d["gross"], d["pay_now"], d["held"]) == (1, "Repair-1", 12600.0, 11340.0, 1260.0)
    lines = {l["title"]: l for l in d["lines"]}
    assert (lines["Framing/Masonry"]["budget"], lines["Framing/Masonry"]["this"], lines["Framing/Masonry"]["percent_after"], lines["Framing/Masonry"]["left"]) == (12000.0, 6000.0, 50, 6000.0)
    assert (lines["Demolition Labor"]["this"], lines["Demolition Labor"]["held"], lines["Demolition Labor"]["pay_now"]) == (3000.0, 300.0, 2700.0)
    assert [f["kind"] for f in lines["Roof Framing"]["flags"]] == ["change_order"] and lines["Roof Framing"]["state"] is None
    checks = {c["key"]: c["ok"] for c in d["checks"]}
    assert checks == {"in_proposal": True, "within_budget": True, "holdback": True, "adds_up": True}
    assert d["job"] == {"budget": 21300.0, "before": 0.0, "after": 12600.0, "paid": 11340.0, "has_proposal": True, "this": 12600.0, "left": 8700.0}
    assert d["summary"]["unread"] == {"count": 3, "amount": 12600.0} and d["message_for_wes"] == ""


def test_a_line_billed_past_its_budget_or_outside_the_proposal_is_flagged_without_any_reading(monkeypatch):
    bc, m = _bill_check(monkeypatch)
    li = {"title": "Demolition Labor", "cost_code": "02 - Demolition", "unit_cost": 3000.0, "variance": None}
    m.db["bt_bills"].insert_many([
        {"bill_id": 5, "property_id": "durham_st", "title": "Repair-2 (Contractor)", "number": "B5", "amount": 900.0, "status": "In review", "in_review": True, "holdback": False,
         "invoice_date": datetime(2026, 11, 2), "line_items": [{**li, "amount": 900.0}]},
        {"bill_id": 6, "property_id": "durham_st", "title": "Repair-2 (Hold-back)", "amount": 50.0, "status": "In review", "in_review": True, "holdback": True,
         "invoice_date": datetime(2026, 11, 2), "line_items": [{**li, "amount": 50.0}]}])
    d = bc.draw(5)
    l = d["lines"][0]
    assert (l["before"], l["this"], l["after"], l["percent_after"], l["state"]) == (3000.0, 950.0, 3950.0, 132, "check")      # the first draw already used the line up
    assert "Over this line's budget by $950.00" in l["flags"][0]["text"]
    checks = {c["key"]: c for c in d["checks"]}
    assert checks["within_budget"]["ok"] is False and checks["holdback"]["ok"] is False and "5.3%" in checks["holdback"]["text"]
    assert "Demolition Labor" in d["message_for_wes"] and "$950.00 of the $950.00 requested" in d["message_for_wes"]
    w = bc.draw(3)                                                      # a bill for something that is not in the proposal
    assert w["lines"][0]["kind"] == "other" and w["lines"][0]["state"] == "check" and {c["key"]: c["ok"] for c in w["checks"]}["in_proposal"] is False
    assert {c["key"]: c["ok"] for c in w["checks"]}["holdback"] is None


def test_the_reading_only_suggests_and_a_persons_mark_stands_over_it(monkeypatch):
    import pytest
    from mangotree.brain.billcheck import clean_reading
    bc, m = _bill_check(monkeypatch)
    keys = {l["title"]: l["key"] for l in bc.draw(1)["lines"]}
    raw = {"lines": [
        {"key": keys["Framing/Masonry"], "verdict": "shown", "basis": "Framing seen on 3 Oct.", "log_dates": ["2026-10-03"], "photo_ids": [11, 99], "ask": "ignored"},
        {"key": keys["Demolition Labor"], "verdict": "shown", "basis": "Log says demolition done.", "log_dates": ["2026-10-03", "2026-01-01"], "photo_ids": [99], "ask": "A photo of the cleared rooms."},
        {"key": keys["Roof Framing"], "verdict": "against", "basis": "Log of 3 Oct says the roof lumber has not arrived.", "log_dates": ["2026-10-03"], "photo_ids": [], "ask": "Delivery date."},
        {"key": "e999", "verdict": "shown", "basis": "a line this bill does not have", "log_dates": [], "photo_ids": [11], "ask": ""}],
        "other_points": ["A change order was promised on 30 Sep.", "", "x", "y", "z"]}
    from mangotree.brain.billcheck import plain_dates
    assert plain_dates("The 2026-11-05 log and the 2026-11-11 photos.") == "The 5 Nov log and the 11 Nov photos."
    r = clean_reading(raw, set(keys.values()), {11, 12}, {"2026-10-03"})
    assert set(r["lines"]) == set(keys.values()) and len(r["points"]) == 3
    assert r["lines"][keys["Framing/Masonry"]] == {"verdict": "shown", "basis": "Framing seen on 3 Oct.", "log_dates": ["2026-10-03"], "photo_ids": [11], "ask": ""}   # a photo never shown is dropped
    assert r["lines"][keys["Demolition Labor"]]["verdict"] == "said" and r["lines"][keys["Demolition Labor"]]["log_dates"] == ["2026-10-03"]                        # "shown" with no photo behind it is not shown
    m.db["bill_checks"].insert_one({"bill_id": 1, "reading": {"at": datetime(2026, 10, 4), "lines": r["lines"], "points": r["points"], "last_log": datetime(2026, 10, 3)}})
    d = bc.draw(1)
    state = {l["title"]: l["state"] for l in d["lines"]}
    assert state == {"Framing/Masonry": "ok", "Demolition Labor": "ok", "Roof Framing": "check"}
    assert d["summary"]["ok"] == {"count": 2, "amount": 9000.0} and d["summary"]["check"] == {"count": 1, "amount": 3600.0} and d["summary"]["log_only"]["count"] == 1
    assert "1. Roof Framing (Change orders), $3,600.00: Delivery date." in d["message_for_wes"]
    manju = {"user_id": "manjunath", "name": "Manjunath Sir", "role": "operations"}
    with pytest.raises(PermissionError):
        bc.decide(1, keys["Roof Framing"], {"user_id": "wes", "role": "contractor"}, decision="ok")
    with pytest.raises(ValueError):
        bc.decide(1, "e999", manju, decision="ok")
    d = bc.decide(1, keys["Roof Framing"], manju, decision="ok", note="Seen on site on 5 Oct.")
    d = bc.decide(2, keys["Framing/Masonry"], manju, decision="hold", note="Only half the framing is up.")      # through the hold-back bill: same record
    state = {l["title"]: (l["state"], l["suggest"]) for l in d["lines"]}
    assert state["Roof Framing"] == ("ok", "check") and state["Framing/Masonry"] == ("hold", "ok")
    assert "Framing/Masonry (03 - Structural), $6,000.00: Only half the framing is up." in d["message_for_wes"] and "Roof Framing" not in d["message_for_wes"]
    d = bc.decide(1, keys["Framing/Masonry"], manju, decision="")                                                # the mark is taken off: the suggestion shows again
    assert {l["title"]: l["state"] for l in d["lines"]}["Framing/Masonry"] == "ok" and len(m.db["bill_checks"].find_one({"bill_id": 1})["history"]) == 3


def test_waiting_bills_are_checked_by_themselves_and_only_when_something_has_changed(monkeypatch):
    import re
    from datetime import timedelta
    from mangotree.brain import billcheck
    from mangotree.brain.billtrack import BillTracker
    bc, m = _bill_check(monkeypatch)
    today = datetime.now(timezone.utc)
    li = {"title": "Framing/Masonry", "cost_code": "44- Carpentry", "unit_cost": 12000.0, "variance": None}      # half of this line is still unbilled
    m.db["bt_bills"].update_one({"bill_id": 3}, {"$set": {"in_review": True}})
    m.db["bt_bills"].insert_one({"bill_id": 7, "property_id": "durham_st", "title": "Repair-3", "number": "B7", "amount": 500.0, "status": "In review", "in_review": True, "holdback": False,
                                 "invoice_date": datetime(2026, 11, 3), "line_items": [{**li, "amount": 500.0}]})
    m.db["bt_daily_logs"].insert_one({"log_id": 1, "property_id": "durham_st", "date": today - timedelta(days=3), "title": "Demo", "notes": "Demolition finished.", "photos": []})
    calls = []

    def fake(**kw):                                                     # the model: every billed line "said in a log"
        text = kw["user"][0]["text"]
        calls.append(text)
        day = re.search(r"LOG (\d{4}-\d{2}-\d{2})", kw["user"][1]["text"]).group(1)
        return {"data": {"lines": [{"key": k, "verdict": "said", "basis": f"The {day} log says so.", "log_dates": [day], "photo_ids": [], "ask": "A photo."}
                                   for k in re.findall(r"^  (\S+) \| ", text, re.M)], "other_points": []}, "usage": {}}
    monkeypatch.setattr(billcheck, "structured", fake)
    assert sorted(r["bill_id"] for r in bc.waiting()) == [3, 7] and bc.stale(7) == "not checked yet"
    out = bc.read_waiting()
    assert sorted(x["bill_id"] for x in out["read"]) == [3, 7] and len(calls) == 2 and not out["failed"]
    s = bc.summaries([3, 7, 99])
    assert (s[7]["lines"], s[7]["ok"]["count"], s[7]["check"]["count"]) == (1, 1, 0) and 99 not in s
    assert (s[3]["check"]["count"], s[3]["check"]["amount"]) == (1, 954.0)                 # said in a log, but not a line of the proposal: still to look at
    assert bc.stale(7) is None and bc.read_waiting()["read"] == [] and len(calls) == 2     # nothing changed: nothing is read, nothing is paid for
    m.db["bt_daily_logs"].insert_one({"log_id": 2, "property_id": "durham_st", "date": today - timedelta(days=1), "title": "Update", "notes": "More.", "photos": []})
    assert bc.stale(7) == "a newer log has come in"
    assert len(bc.read_waiting()["read"]) == 2 and bc.stale(7) is None
    m.db["bt_bills"].update_one({"bill_id": 7}, {"$set": {"amount": 600.0, "line_items": [{**li, "amount": 600.0}]}})
    assert bc.stale(7) == "the bill has changed"
    # A reading that looked at photos is not thrown away by a machine that does not hold them.
    m.db["bill_checks"].update_one({"bill_id": 7}, {"$set": {"reading.photos_shown": 40, "reading.sig": billcheck.signature(bc.draw(7)["lines"])}})
    before = len(calls)
    assert bc.read(7)["kept"] is True and len(calls) == before
    assert "kept" not in bc.read(7, force=True) and len(calls) == before + 1
    BillTracker(m).set_step(7, "manju_approved", True, {"user_id": "manjunath", "name": "Manjunath Sir"})
    assert [r["bill_id"] for r in bc.waiting()] == [3]                                     # approved: no longer read by itself


# ------------------------------------------------- reading a new record into its file (2026-11-14)
def test_an_email_with_only_a_name_and_a_number_under_it_asks_nothing():
    from mangotree.brain.context import says_nothing
    frm = {"participants": {"from": ["kelly@roiblocks.com"]}}
    assert says_nothing({**frm, "body_clean": "Kelly Stone\n\n(678) 778-7915"})                    # a draw sheet sent with a signature only
    assert says_nothing({**frm, "body_clean": ""}) and says_nothing({**frm, "body_clean": "Thanks,\nKelly\nkelly@roiblocks.com\nCell: 678-778-7915"})
    assert not says_nothing({**frm, "body_clean": "Final.\n\nKelly Stone\n\n(678) 778-7915"})      # one word of her own: the model decides
    assert not says_nothing({**frm, "body_clean": "Can you send the receipt for the second payment?\n\nKelly Stone"})
    assert not says_nothing({**frm, "body_clean": "Wes Stone\nFounder & CEO ROIBLOCKS\n276-496-6472"})   # not the sender's name: left to the model


def test_a_new_record_gets_three_look_ups_and_no_more():
    from mangotree.brain.updater import LOOKUP_TOOLS, CappedKit

    class _Kit:
        calls = []

        def specs(self):
            return [{"name": n} for n in ("search_records", "open_document", "property_file", "save_draft", "recent_mail")]

        def run(self, name, args):
            self.calls.append(name)
            return "text of the document", False, f"Opened {args.get('ref')}"

    kit = CappedKit(_Kit(), limit=3)
    assert [t["name"] for t in kit.specs()] == ["search_records", "open_document", "recent_mail"]      # nothing that writes, no whole other file
    assert "property_file" not in LOOKUP_TOOLS and kit.run("save_draft", {})[1] is True and kit.used == 0
    for left in ("2 look-ups left", "1 look-up left", "0 look-ups left"):
        content, is_error, _ = kit.run("open_document", {"ref": "abc"})
        assert not is_error and left in content
    content, is_error, _ = kit.run("open_document", {"ref": "abc"})
    assert is_error and "submit_update now" in content and len(_Kit.calls) == 3 and kit.labels == ["Opened abc"] * 3


def test_text_kept_for_an_hour_is_costed_at_twice_the_input_price():
    from mangotree.brain.llm import cost_of, usage_dict

    class _U:
        input_tokens, output_tokens, cache_read_input_tokens, cache_creation_input_tokens = 1000, 0, 0, 200_000

        class cache_creation:
            ephemeral_1h_input_tokens, ephemeral_5m_input_tokens = 150_000, 50_000

    class _R:
        usage = _U

    u = usage_dict(_R)
    assert u["cache_write"] == 200_000 and u["cache_write_1h"] == 150_000
    assert cost_of(u) == round(1000 * 4 / 1e6 + 150_000 * 8 / 1e6 + 50_000 * 5 / 1e6, 4)
    assert cost_of({"cache_write": 100_000}) == 0.5                                                 # older rows carry no split: as before


def test_the_new_reading_is_told_the_documents_are_a_list_and_chat_is_told_what_it_always_was():
    from mangotree.brain import prompts
    assert "RETRIEVED FROM THE RECORDS" in prompts.CORE and "each one in full" in prompts.CORE
    assert "RETRIEVED FROM THE RECORDS" not in prompts.CORE_LEAN and "It\nis a list, not the documents" in prompts.CORE_LEAN
    assert "Nothing has been searched for you in advance" in prompts.CORE_LEAN
    assert prompts.CORE_LEAN.endswith(prompts._RULES) and prompts.CORE.endswith(prompts._RULES)     # the same rules of evidence for both
    assert "You have 5 look-ups for this record" in prompts.EVENT_LEAN and "submit_update" in prompts.EVENT_LEAN
    for job in (prompts.EVENT, prompts.EVENT_LEAN):                                                 # the reply rule holds either way
        assert "in the words of this message" in job and "is not\n  a request for a reply" in job and "@@" not in job


def test_an_entry_gets_a_second_reading_and_what_it_finds_goes_back_to_the_writer_in_plain_words():
    from mangotree.brain import config as bc, eventcheck, prompts
    from mangotree.brain.updater import SUBMIT_UPDATE, _NoLookups
    entry = {"relevance": "minor", "title": "Rakesh forwards a bounce", "summary": "Yahoo blocked the copy to Duwayne.", "headline": None, "status": None,
             "facts_set": [], "items_add": [], "items_close": [], "items_update": [], "reply": {"needed": False}}
    shown = eventcheck.render_entry(entry)
    assert "rating: minor" in shown and "items: none added, closed or changed" in shown and shown.endswith("reply owed: no")
    sound = {"missed": [], "wrong": [], "actions": [], "reply_right": True, "reply_note": "", "rating_right": True, "rating_note": ""}
    assert eventcheck.findings(sound) == [] and eventcheck.summary(sound, corrected=False)["corrected"] is False
    found = eventcheck.findings({**sound, "missed": ["Crystal is holding the file from underwriting over the $121,000 figure."],
                                 "actions": ["Rakesh: fix mtreh.com email authentication (DKIM/SPF)."], "reply_right": False, "reply_note": "Kelly asks for the $954."})
    assert [f.split(":")[0] for f in found] == ["Left out", "No item for", "The reply decision is wrong"]
    text = eventcheck.as_instruction(found)
    assert "Crystal is holding the file" in text and "call submit_update again" in text and "already open on the file" in text
    assert eventcheck.summary({**sound, "missed": ["x"]}, corrected=True) == {"ran": True, "missed": 1, "wrong": 0, "actions": 0, "reply_right": True,
                                                                              "rating_right": True, "corrected": True}
    # The second reader is told the same reply rule, looks nothing up, and reads at the writer's effort so the stored prompt is shared.
    assert "in the words of this message" in eventcheck.BRIEF and "Do not call submit_update" in eventcheck.BRIEF
    assert _NoLookups().specs() == [] and _NoLookups().run("open_document", {})[1] is True
    assert eventcheck.SUBMIT_CHECK["strict"] and SUBMIT_UPDATE["strict"] and bc.EVENT_EFFORT == "high"
    assert "as long as\n  the record needs and no longer" in prompts.EVENT_LEAN and "one to three\n  plain sentences" in prompts.EVENT
    assert "something is broken, failing or blocked" in prompts.EVENT_LEAN


def _lean_records():
    import mongomock
    from mangotree.brain.context import Records
    db = mongomock.MongoClient(tz_aware=True).db

    class _M:
        pass

    m = _M()
    m.db, m.artifacts, m.chunks, m.occurrences, m.people = db, db["artifacts"], db["chunks"], db["occurrences"], db["people"]
    utc = timezone.utc

    def mail(sha, when, body, **kw):
        return {"sha256": sha * 64, "source_type": "email", "property_ids": ["lodestone"], "date": when, "created_at": when,
                "participants": {"from": ["kelly@roiblocks.com"], "to": ["rakesh@mtreh.com"]}, "body_clean": body, **kw}

    def doc(sha, when, name, text, parent=None, **kw):
        return {"sha256": sha * 64, "source_type": "attachment", "property_ids": ["lodestone"], "date": when, "created_at": when, "filename": name,
                "text": text, "extraction": {"char_count": len(text)}, "parent_email_shas": [parent * 64] if parent else [], **kw}

    m.artifacts.insert_many([
        mail("a", datetime(2026, 11, 10, 15, 29, tzinfo=utc), "Here is the Cornerstone draw spreadsheet.", subject="Lodestone Dr - Draw update", thread_key="t1"),
        mail("b", datetime(2026, 11, 13, 9, 0, tzinfo=utc), "The painters start on Monday.", subject="Painting"),
        mail("c", datetime(2026, 11, 13, 14, 39, tzinfo=utc), "Kelly Stone\n\n(678) 778-7915", subject="Lodestone Dr - Draw update", thread_key="t1"),
        doc("d", datetime(2026, 11, 10, 15, 29, tzinfo=utc), "Lodestone Draws.xlsx", "DRAW ONE LINE BY LINE 4,289.40 " * 20, parent="a"),
        doc("e", datetime(2026, 11, 13, 14, 39, tzinfo=utc), "Lodestone Draws v2.xlsx", "DRAW TWO TOTAL 10,559.77 " * 20, parent="c"),
        doc("f", datetime(2026, 6, 1, tzinfo=utc), "Deed of Trust.pdf", "THIS DEED OF TRUST " * 50, doc_class="deed_of_trust"),
        doc("9", datetime(2026, 11, 12, tzinfo=utc), "image001.png", "", parent="b"),
    ])
    m.chunks.insert_many([{"artifact_sha": "d" * 64, "ordinal": 0, "tier1": "Draw sheet for Lodestone Dr from Cornerstone Remodeling, draw 1."},
                          {"artifact_sha": "f" * 64, "ordinal": 0, "tier1": "First page of the deed of trust."}])
    return Records(m), datetime(2026, 11, 13, 15, 0, tzinfo=utc)


def test_a_new_record_is_read_with_the_emails_in_full_and_the_documents_as_a_list():
    from mangotree.brain import cleanmail
    cleanmail.Signatures._cache.clear()
    r, as_of = _lean_records()
    new = r.art.find_one({"sha256": "c" * 64})
    view = r.mail_view("lodestone", new=new, as_of=as_of)
    mail = view["stable"] + view["live"]
    assert view["stable"].startswith("=== THE MAIL") and (view["emails"], view["conversations"], view["full"], view["listed"]) == (2, 1, 1, 0)
    assert "--- CONVERSATION: “Painting” — 1 message(s)" in view["live"] and "The painters start on Monday." in view["live"]   # today's conversation is the live part
    assert "The painters" not in view["stable"] and "Cornerstone draw spreadsheet" not in mail   # the new record's own conversation is given with the record
    assert "DRAW ONE LINE BY LINE" not in mail and view["last_day"] == 1                         # an attachment's text is never sent with the mail

    docs = r.documents_block("lodestone", as_of=as_of)
    line = {ln.split("]")[0][5:]: ln for ln in docs.splitlines() if ln.startswith("[sha=")}
    assert list(line) == ["f" * 12, "d" * 12, "e" * 12]                                             # every document, oldest first; the logo is left off
    assert "first page: Draw sheet for Lodestone Dr" in line["d" * 12] and "came from Kelly Stone with “Lodestone Dr - Draw update”" in line["d" * 12]
    assert line["f" * 12].endswith("Deed of Trust.pdf · deed of trust")                             # older than 90 days: its name, date and kind only
    assert "DRAW ONE" not in docs and "THIS DEED OF TRUST" not in docs and "1 picture, video or archive" in docs

    r.art.update_one({"sha256": "a" * 64}, {"$set": {"internet_message_id": "<m1@x>"}})
    new = {**new, "in_reply_to": ["<m1@x>"]}
    text = r.render_record(new, direction="received")
    assert "THIS CONVERSATION SO FAR (1 message(s), oldest first):" in text and "Here is the Cornerstone draw spreadsheet." in text   # the chain, unbroken
    assert "(starts the conversation)\nHere is the Cornerstone" in text                              # each message says where it stands in the chain …
    assert "(replying to the message of 2026-11-10 10:29 EST from Kelly Stone [sha=aaaaaaaaaaaa])" in text   # … and which message it answers
    assert "(replying to a message that is not on file)" in r.render_message({**new, "in_reply_to": ["<gone@x>"]}, direction="received", earlier=[])
    assert "Lodestone Draws.xlsx [sha=dddddddddddd]" in text and "DRAW ONE LINE BY LINE" not in text   # an earlier message's file is named, not pasted
    assert "(no words of their own in this email" in text and "(678) 778-7915" not in text          # a signature is not words
    assert "DRAW TWO TOTAL 10,559.77" in text and "Lodestone Draws v2.xlsx" in text                 # the new email's own attachment, in full


def test_a_conversation_is_shown_once_and_never_broken():
    from mangotree.brain import cleanmail as cm
    first = "Hello\nI called Duwayne and he will pick up the windows and pay for the windows. Once\nwe have a receipt we will immediately reimburse him"
    # A reply that quotes the first message under it, re-wrapped and with ">" in front, as a mail client does.
    reply = ("Rakesh,\nDuwayne has paid for and picked up the windows (see attached). Please get him reimbursed as soon as possible.\n\nThank you both!\n\n"
             "On Thu, Nov 12, 2026 at 2:07 PM Rakesh Bhargava <rakesh.bhargava@gmail.com> wrote:\n\n"
             "> Hello\n> I called Duwayne and he will pick up the windows and pay for\n> the windows. Once we have a receipt we will immediately reimburse him\n")
    own, pieces = cm.split_quoted(reply)
    assert own.endswith("Thank you both!") and len(pieces) == 1 and cm.covered(pieces[0], [first])
    # As the system runs (admin directive 2026-11-14): the email is kept as it was sent, its chain under it, whole.
    c = cm.clean(reply, "", [first])
    assert c["why"] == ["sent"] and "immediately reimburse him" in c["kept"][0] and c["left_out"] == 0 and c["own"].endswith("Thank you both!")
    # With repeats left out (kept for measuring, not in use): a message held in the chain is shown once.
    c = cm.clean(reply, "", [first], drop_repeats=True)
    assert c["kept"] == [] and (c["quoted"], c["left_out"]) == (1, 1) and "reimbursed as soon as possible" in c["own"]
    # Even then, when the first message is NOT on file the quote is all there is of it, so it stays, word for word.
    c = cm.clean(reply, "", [], drop_repeats=True)
    assert c["why"] == ["not_held"] and "immediately reimburse him" in c["kept"][0]
    # A forward of somebody else's email is not a repeat of anything, either way.
    forward = "See below.\n\n[Forwarded message]\nFrom: Kina Jenkins <kina@loudouninsurancegroup.com>\nDate: Thursday, September 10, 2026\nTo: Wes Stone\nSubject: Certificates\n\nHello,\nPlease see attached for the requested certificates for the three properties.\n"
    for drop in (False, True):
        c = cm.clean(forward, "", [first, reply], drop_repeats=drop)
        assert c["own"] == "See below." and len(c["kept"]) == 1 and "requested certificates" in c["kept"][0]
    # Where the mail client stored the quote apart from the body, it is judged the same way.
    assert cm.clean("Thanks Kelly", "From: Kelly Stone <kelly@roiblocks.com>\nSent: Friday\nTo: Rakesh\nSubject: Re: Windows\n\n" + reply.split("\n\nOn Thu")[0], [reply])["kept"] == []
    # Answers typed INSIDE the quoted email are words that exist nowhere else: that quote is always kept whole.
    asked = "Rakesh,\nCan you confirm the following before closing?\n1. The loan amount is $99,861.\n2. The carrier will raise the limit this week.\n3. George signs the guaranty on Friday."
    inline = ("See my answers below.\n\nFrom: Wes Stone <wes@roiblocks.com>\nSent: Friday\nTo: Rakesh\nSubject: Closing\n\n" + asked.replace(
        "1. The loan amount is $99,861.", "1. The loan amount is $99,861.\nYes.").replace("3. George signs the guaranty on Friday.", "3. George signs the guaranty on Friday.\nNo, Monday."))
    c = cm.clean(inline, "", [asked], drop_repeats=True)
    assert cm.covered(cm.split_quoted(inline)[1][0], [asked]) and cm.written_inside(cm.split_quoted(inline)[1][0], [asked])
    assert c["why"] == ["inside"] and "No, Monday." in c["kept"][0] and "Yes." in c["kept"][0]
    assert not cm.written_inside(pieces[0], [first]) and cm.clean(reply, "", [first], drop_repeats=True)["inside"] == []   # a plain re-wrapped quote has nothing written inside it
    # A line of underscores above a person's own signature is not the start of somebody else's message …
    signed = "I will send the wire today.\n\n______________________________\n\n*Rakesh Bhargava*\nManaging Partner\nPhone: 516-484-0018"
    assert cm.split_quoted(signed)[1] == []
    # … and it is, when a quoted message's header follows it.
    assert len(cm.split_quoted("Ok.\n________________________________\nFrom: Wes Stone <wes@roiblocks.com>\nSent: Friday\nTo: Rakesh\nSubject: Wire\n\nPlease confirm the wire of $6,685.03 went out today.")[1]) == 1


def test_only_the_signature_comes_off_and_only_from_the_end():
    from mangotree.brain import cleanmail as cm
    sig = "\n\nBest Regards,\n\n*Rakesh*\n\n*Rakesh Bhargava*\nManager of General Partner\nMangoTree Real Estate Holdings L.P. <http://www.mtreh.com/>\nPhone: 631-223-7157\nConnect with me on Linkedin\nOur business thrives on referral\nMight you have a referral for us?\n\nv>"
    bodies = ["Thanks Kelly. I texted him for the other two receipts." + sig, "Please confirm the wire." + sig, "Send the dec page." + sig,
              "Call me at 4.\nPlease see attached." + sig, "Approved.\nPlease see attached." + sig, "No signature on this one.\nPlease see attached."]
    learned = cm.Signatures(None).learn(bodies)
    assert "manager of general partner" in learned and "rakesh bhargava" in learned and "might you have a referral for us?" in learned
    assert "please see attached." not in learned and "best regards," not in learned            # a sentence three times is not a signature; a courtesy never is
    shown = cm.clean(bodies[0], "", [], learned=learned, names=["Rakesh Bhargava (Rakesh Sir)", "rakesh"])["own"]
    assert shown == "Thanks Kelly. I texted him for the other two receipts.\n\nBest Regards,"
    # The same words in the middle of a message are the message, not a signature.
    middle = "Rakesh Bhargava\nis the name on the note, and the Manager of General Partner signs.\nSend it today." + sig
    assert cm.clean(middle, "", [], learned=learned, names=["rakesh"])["own"].startswith("Rakesh Bhargava\nis the name on the note")
    # Too few emails to learn from: phone, address and the sender's own name still come off, nothing else.
    assert cm.clean("Please confirm receipt.\n\nJessica Tolley\n(301) 555-0188\njtolley@mid-atlantictitle.com", "", [], names=["jtolley"])["own"] == "Please confirm receipt.\n\nJessica Tolley"
    assert cm.clean("Please confirm receipt.\n\nJessica Tolley\n(301) 555-0188", "", [], names=["Jessica Tolley"])["own"] == "Please confirm receipt."
    # What no person reads goes; what a person wrote stays, even when it looks like a header.
    assert cm.tidy("Join here https://zoom.us/j/1<https://www.google.com/url?q=https://zoom.us/j/1&sa=D&source=calendar&usd=2&usg=AOvVaw0908M08ZHXXrxzPGHwvPsX> now") == "Join here https://zoom.us/j/1 now"
    assert cm.tidy("Received: $500 from the title company today.\nPlease book it.") == "Received: $500 from the title company today.\nPlease book it."
    dump = "The message was blocked.\nARC-Seal: i=1; a=rsa-sha256;\n b=RH9HqyPLad6GxfTTUPlWM5v7L1TTZ59UzLUodXwdV45eLz+s0nP36xfu64PQdWP\nX-Received: by 2002:a05\nX-Gm-Gg: AYBFou216pY8Jh4+lRXHWMLnpURat00gZL9r5qSqfyB2\nSubject: Re: Windows"
    assert cm.tidy(dump) == "The message was blocked.\n(… 4 lines of mail-server headers left out)\nSubject: Re: Windows"


def test_jp_sir_is_never_on_to_or_copy_and_always_in_bcc_unless_the_reply_is_written_to_him():
    from types import SimpleNamespace
    from mangotree.brain.drafts import DraftWriter
    w = DraftWriter.__new__(DraftWriter)
    w.mongo = SimpleNamespace()            # no people on file: JP Sir's own address is still known
    d = {"to": [{"email": "wes@roiblocks.com"}], "cc": [{"email": "JP@mtreh.com", "name": "JP"}, {"email": "rakesh@mtreh.com"}]}
    lines = w.lines_of(d)
    assert [c["email"] for c in lines["cc"]] == ["rakesh@mtreh.com"] and [b["email"] for b in lines["bcc"]] == ["jp@mtreh.com"]
    to_him = w.lines_of({"to": [{"email": "jp@mtreh.com"}], "cc": []})
    assert to_him["bcc"] == [] and [t["email"] for t in to_him["to"]] == ["jp@mtreh.com"]


def test_send_answers_at_once_and_outlook_sends_behind(monkeypatch):
    import threading
    from types import SimpleNamespace
    from mangotree.brain.drafts import DraftWriter
    import mongomock
    db = mongomock.MongoClient().db
    db.drafts.insert_one({"draft_id": "d1", "status": "ready", "to": [{"email": "wes@roiblocks.com"}], "body": "Hello"})
    gate, delivered = threading.Event(), []
    w = DraftWriter.__new__(DraftWriter)
    w.store = SimpleNamespace(drafts=db.drafts, get_draft=lambda i: db.drafts.find_one({"draft_id": i}, {"_id": 0}),
                              update_draft=lambda i, f: db.drafts.update_one({"draft_id": i}, {"$set": f}))
    monkeypatch.setattr(DraftWriter, "_deliver", lambda self, d, by: (gate.wait(5), delivered.append(d["draft_id"])))
    done = threading.Event()
    out = w.send_soon("d1", {"user_id": "rakesh"}, on_done=done.set)
    assert out["sending_at"] and not delivered                       # back before Outlook has done anything
    try:
        w.send_soon("d1", {"user_id": "rakesh"})                       # a second press while it is on its way
        assert False, "a second press must be refused"
    except ValueError as exc:
        assert "being sent" in str(exc)
    gate.set(); assert done.wait(5) and delivered == ["d1"]


def test_weekly_work_done_is_the_proposal_weighted_by_price_and_a_persons_figure_wins():
    from mangotree.brain.weekly import Weekly, week_start
    lines = [{"key": "e1", "price": 1000.0}, {"key": "e2", "price": 3000.0, "work_done": 50}, {"key": "e3", "price": 6000.0}]
    w = Weekly.work_figure(lines, {"e1": 100, "e2": 100, "e3": 20, "zz": 100})
    # e1 100% of 1000 + e2 50% (entered, beats the model's 100) of 3000 + e3 20% of 6000 = 1000 + 1500 + 1200 of 10000
    assert w == {"percent": 37, "lines": 3, "entered": 1, "budget": 10000.0}
    assert Weekly.work_figure([], {}) is None
    # Written on Monday 30 Nov 2026 (morning, ET): the seven days 23 to 29 Nov.
    assert week_start(datetime(2026, 11, 30, 13, tzinfo=timezone.utc)) == datetime(2026, 11, 23, tzinfo=timezone.utc)


def test_the_weekly_writer_sees_what_rkb_did_with_a_bill_and_the_mornings_emails():
    """11 Dec 2026: the update asked for a bill Manjunath Sir had approved an hour before, and for one paid in November."""
    from datetime import timedelta
    from types import SimpleNamespace
    import mongomock
    from mangotree.brain.store import now
    from mangotree.brain.weekly import Weekly
    db = mongomock.MongoClient(tz_aware=True).db
    at = datetime(2026, 12, 11, 11, 18, tzinfo=timezone.utc)
    db.bill_tracking.insert_many([{"bill_id": 1, "steps": {"manju_approved": {"at": at}}}, {"bill_id": 2, "steps": {"manju_approved": {"at": at}, "paid": {"at": at}}}, {"bill_id": 3, "steps": {"paid": None}}])
    mail = lambda sha, hours, text: {"source_type": "email", "property_ids": ["oak_st"], "sha256": sha, "date": now() - timedelta(hours=hours), "subject": "Bill", "author_person_id": "manjunath", "body_clean": text}
    db.artifacts.insert_many([mail("new", 1, "Please send  photos. Account 1234567890"), mail("read", 2, "Read at six"), mail("old", 40, "Two days ago")])
    db.property_activity.insert_one({"property_id": "oak_st", "sha": "read", "at": now()})
    w = Weekly.__new__(Weekly)
    w.mongo, w.store = SimpleNamespace(db=db), SimpleNamespace(activity=db.property_activity)
    assert w._our_step({"bill_id": 1}) == " · AT RKB: approved by Manjunath Sir 11 Dec"
    assert w._our_step({"bill_id": 2}).endswith("marked paid by JP Sir 11 Dec") and w._our_step({"bill_id": 3}) == w._our_step({"bill_id": 4}) == ""
    assert w._videos({"files": [{"ext": "mp4"}, {"ext": ".MOV"}, {"ext": "pdf"}]}) == " · 2 VIDEOS POSTED, not viewed by you" and w._videos({}) == ""
    got = w._last_emails("oak_st")
    assert len(got) == 1 and "Please send photos. Account [number]" in got[0] and "manjunath" in got[0]


def test_weekly_leaves_out_904_bayshore_and_lodestone_though_they_stay_in_construction():
    # admin, 2026-12-07: "remove the 904 bayshore property from weekly report"; 2026-12-11: "remove the lodestone"
    import mongomock
    from types import SimpleNamespace
    from mangotree.brain.weekly import construction_ids
    db = mongomock.MongoClient().db
    db.property_files.insert_many([{"property_id": "bayshore_904", "stage": {"stage": "construction"}},
                                   {"property_id": "lodestone", "stage": {"stage": "construction"}},
                                   {"property_id": "durham_st", "stage": {"stage": "construction"}},
                                   {"property_id": "tahona", "stage": {"stage": "listed"}}])
    assert construction_ids(SimpleNamespace(files=db.property_files)) == ["durham_st"]


def test_weekly_pdf_goes_to_the_four_once_a_week(monkeypatch):
    # admin, 2026-12-07: "send the pdf now and make it automatic"
    import mongomock
    from types import SimpleNamespace
    from mangotree.brain import weeklypdf as wp
    week = datetime(2026, 11, 30, tzinfo=timezone.utc)
    page = {"week": week, "week_end": week + timedelta(days=6), "written_at": datetime(2026, 12, 7, 12, 3, tzinfo=timezone.utc),
            "properties": [{"property_id": "durham_st", "name": "1631 North Durham St", "status": "concerns", "where": "Slab poured.",
                            "work": {"percent": 42, "lines": 10, "entered": 0}, "phase": "framing", "finish": "31 Dec", "photos": [],
                            "who": [{"person": "manjunath", "what": "Approve the <draw>", "mark": "late"}],
                            "asks": {"wes": {"questions": ["Underpinning?"]}}, "attention": ["No permit on record."]}]}
    html = wp.build_html(page, {})
    assert "Update of Monday 7 December 2026" in html and "the week 30 November – 6 December" in html
    assert "1631 North Durham St" in html and "Approve the &lt;draw&gt;" in html and "To Wes · 1 questions" in html
    db = mongomock.MongoClient().db
    queued = []

    class Box:
        coll = db.outbox

        def queue(self, **k):
            queued.append(k)
            db.outbox.insert_one({"kind": k["kind"], "ref": k["ref"], "status": "queued", "outbox_id": "ob-1"})
            return {"outbox_id": "ob-1", "status": "queued"}
    w = wp.WeeklyPdf(SimpleNamespace(db=db), outbox=Box(), printer=lambda h: b"%PDF-1.7 test")
    monkeypatch.setattr(wp.WeeklyPdf, "page", lambda self, week=None: page)
    monkeypatch.setattr(wp.WeeklyPdf, "photos", lambda self, p: {})
    out = w.send()
    assert out["status"] == "queued" and out["week"] == "2026-11-30" and len(queued) == 1
    q = queued[0]
    assert [a for _, a in q["to"]] == ["rakesh@mtreh.com", "manjunath@mtreh.com", "jp@mtreh.com", "shivansh@mtreh.com"]
    assert q["kind"] == "weekly_pdf" and q["ref"] == "2026-11-30" and q["subject"] == "Construction weekly update · Monday 7 December 2026"
    assert q["attachments"][0][0] == "Construction weekly update 7 December 2026.pdf" and q["attachments"][0][1].startswith(b"%PDF")
    again = w.send()                                                         # the same week is never emailed twice
    assert again["deduped"] and len(queued) == 1
    monkeypatch.setattr(wp.WeeklyPdf, "page", lambda self, week=None: {"week": None, "properties": []})
    assert w.send()["status"] == "skipped"


def test_work_done_starts_from_last_week_and_goes_down_only_with_a_reason():
    # admin, 2026-12-14: "the percentage of work done last week to today increase" must mean something
    from mangotree.brain.weekly import Weekly
    lines = [{"key": "e1", "title": "Paint", "price": 100.0}, {"key": "e2", "title": "Door", "price": 100.0}, {"key": "e3", "title": "Tile", "price": 100.0},
             {"key": "e4", "title": "Trim", "price": 100.0}]
    before = {"work": {"percent": 40, "by_line": [{"title": "Paint", "price": 100.0, "percent": 50}, {"title": "Door", "price": 100.0, "percent": 50},
                                                  {"key": "e3", "title": "Tile (renamed)", "price": 1.0, "percent": 60}]}}
    last = Weekly.last_week(lines, before)
    assert last == {"e1": 50, "e2": 50, "e3": 60}                                            # an older update is matched by title and price
    for l in lines:
        l["last"] = last.get(l["key"])
    said = {"e1": {"percent": 80, "reason": ""}, "e2": {"percent": 0, "reason": ""}, "e4": {"percent": 30, "reason": ""}}
    got, why = Weekly.carried(lines, said)
    assert got == {"e1": 80, "e2": 50, "e3": 60, "e4": 30} and why == {}                     # lowered with no reason: last week's stands; not answered: kept
    got, why = Weekly.carried(lines, {**said, "e2": {"percent": 0, "reason": "The 10 Dec log says the door was taken out again."}})
    assert got["e2"] == 0 and why == {"e2": "The 10 Dec log says the door was taken out again."}


def test_weekly_never_gives_rakesh_sir_a_bill_and_the_email_becomes_a_draft_only_when_opened(monkeypatch):
    import mongomock
    from types import SimpleNamespace
    from mangotree.brain import weekly as wk
    db = mongomock.MongoClient().db
    made = []
    w = wk.Weekly.__new__(wk.Weekly)
    w.mongo, w.coll = SimpleNamespace(db=db), db.weekly_updates
    w.store = SimpleNamespace(get_file=lambda pid: {"open_items": [{"id": "i1", "status": "open"}]},
                              create_draft=lambda doc: made.append(doc) or {**doc, "draft_id": f"d{len(made)}"},
                              get_draft=lambda i: {"draft_id": i} if i.startswith("d") else None)
    w.bt = SimpleNamespace(logs=db.bt_logs, photos=db.bt_photos, _day=lambda d: d, latest_photos=lambda pid, limit=3: [])
    monkeypatch.setattr(wk.Weekly, "_lines", lambda self, pid: [{"key": "e1", "price": 100.0}])
    monkeypatch.setattr(wk.Weekly, "_record", lambda self, *a: "records")
    monkeypatch.setattr("mangotree.brain.sitework.SiteWork.__init__", lambda self, *a, **k: None)
    monkeypatch.setattr("mangotree.brain.sitework.SiteWork.latest", lambda self, pid: None)
    monkeypatch.setattr(wk, "name_of", lambda pid: "1631 North Durham St")
    ask = {"questions": ["What holds up the walls?"], "subject": "Durham: site questions", "body": "Hello Wes,\n\n1. What holds up the walls?"}
    monkeypatch.setattr(wk, "structured", lambda **k: {"usage": {}, "data": {
        "status": "behind", "where": "Framed.", "finish": "31 Dec", "finish_note": "at risk", "figures": [], "attention": [], "phase": "framing",
        "who": [{"person": "rakesh", "other_name": "", "what": "Approve the $2,835 dig-out bill", "mark": "none", "item_id": "nope"},
                {"person": "jp", "other_name": "", "what": "Pay Tutt's bill", "mark": "late", "item_id": "i1"}],
        "line_work": [{"key": "e1", "percent": 40}], "work_basis": "logs", "asks": {"wes": ask, "kelly": {"questions": [], "subject": "", "body": ""}}}})
    monkeypatch.setattr(wk, "cost_of", lambda u: 0.0)
    start = datetime(2026, 11, 23, tzinfo=timezone.utc)
    doc = w.write("durham_st", start=start)
    assert [x["person"] for x in doc["who"]] == ["manjunath", "jp"] and doc["who"][0]["item_id"] == "" and doc["who"][1]["item_id"] == "i1"
    assert doc["work"]["percent"] == 40 and list(doc["asks"]) == ["wes"] and not made
    assert doc["asks"]["wes"]["body"].endswith("516-603-9776")
    d1 = w.ask_draft(start, "durham_st", "wes", {"user_id": "rakesh"})
    assert d1 == w.ask_draft(start, "durham_st", "wes", {"user_id": "rakesh"}) and len(made) == 1     # pressed twice, one draft
    assert made[0]["to"] == [{"name": "Wes Stone", "email": "wes@roiblocks.com"}] and made[0]["origin"] == "weekly" and made[0]["sender"] == "rakesh"
    doc = w.write("durham_st", start=start)                                                          # written again: the draft is kept
    assert doc["asks"]["wes"]["draft_id"] == d1
    # Manjunath Sir may review and send the weekly questions himself (2026-12-01); every other reply stays Rakesh Sir's to send.
    from mangotree.brain.myday import holders, weekly_sendable
    assert weekly_sendable(made[0]) and holders(made[0]) == ["rakesh", "manjunath"]
    other = {"draft_id": "d-x", "sender": "rakesh", "origin": "reply"}
    assert not weekly_sendable(other) and holders(other) == ["rakesh"]


def test_bold_marks_go_out_bold_and_do_not_count_as_an_edit():
    out = body_html("Dear Wes,\n\nSend **the signed change order** by **Friday**.\n2 ** 3 stays, so does **  x**.")
    assert "<b>the signed change order</b>" in out and "<b>Friday</b>" in out
    assert "2 ** 3 stays" in out and "**  x**" in out
    assert similarity("Send **the order** now", "Send the order now") == 1.0


def _weekly_for_tests(monkeypatch, seen=None):
    """A Weekly on an empty test database, with the model's answer fixed; what the model was given goes into ``seen``."""
    import mongomock
    from types import SimpleNamespace
    from mangotree.brain import weekly as wk
    db = mongomock.MongoClient(tz_aware=True).db
    w = wk.Weekly.__new__(wk.Weekly)
    w.mongo, w.coll = SimpleNamespace(db=db), db.weekly_updates
    w.store = SimpleNamespace(get_file=lambda pid: {}, get_draft=lambda i: None)

    def latest(pid, limit=3):
        out = [{"photo_id": p["file_id"], "date": l["date"], "title": l.get("title")} for l in db.bt_logs.find({"property_id": pid}).sort("date", -1) for p in l.get("photos") or []]
        return out[:limit]
    w.bt = SimpleNamespace(logs=db.bt_logs, photos=db.bt_photos, _day=lambda d: d, latest_photos=latest)
    monkeypatch.setattr(wk.Weekly, "_lines", lambda self, pid: [{"key": "e1", "price": 100.0}])
    monkeypatch.setattr(wk.Weekly, "_record", lambda self, pid, start, logs, reading, lines, end=None: (seen if seen is not None else []).append((pid, len(logs), end)) or "records")
    monkeypatch.setattr(wk.Weekly, "_plain", lambda self, pid, doc: None)
    monkeypatch.setattr("mangotree.brain.sitework.SiteWork.__init__", lambda self, *a, **k: None)
    monkeypatch.setattr("mangotree.brain.sitework.SiteWork.latest", lambda self, pid: None)
    monkeypatch.setattr(wk, "construction_ids", lambda store: ["lane_pl", "ridge_road"])
    monkeypatch.setattr(wk, "cost_of", lambda u: 0.35)
    say = {"percent": 40, "q": "Who repairs the roof?"}
    monkeypatch.setattr(wk, "structured", lambda **k: {"usage": {}, "data": {
        "status": "behind", "where": "Framed.", "finish": "31 Dec", "finish_note": "", "figures": [], "attention": [], "phase": "framing", "who": [],
        "line_work": [{"key": "e1", "percent": say["percent"]}], "work_basis": "logs",
        "asks": {"kelly": {"questions": [say["q"]], "subject": "s", "body": "b"}, "wes": {"questions": [], "subject": "", "body": ""}}}})
    return w, wk, db, say


def _site_log(pid, day, ids, title="Update", month=12):
    return {"property_id": pid, "date": datetime(2026, month, day, tzinfo=timezone.utc), "title": title, "photos": [{"file_id": i} for i in ids]}


def test_weekly_photos_are_the_newest_and_never_from_before_the_days_covered(monkeypatch):
    # admin, 2026-12-21: "why we see old photos in weekly update ??"
    w, wk, db, _ = _weekly_for_tests(monkeypatch)
    db.bt_photos.insert_many([{"file_id": i} for i in (1, 2, 3, 10, 11, 20, 21, 22)])
    logs = [_site_log("lane_pl", 14, [1, 2, 3], "Tile"), _site_log("lane_pl", 18, [10, 11, 99], "Floors"), _site_log("lane_pl", 18, [20, 21, 22], "Kitchen")]
    got = w._photos("lane_pl", logs, {"best_photos": [{"photo_id": 1, "caption": "old best"}, {"photo_id": 21, "caption": "The open wall"}]})
    assert [p["photo_id"] for p in got] == [21, 10, 20]                       # the newest day; its best one first; then one from each log
    assert got[0]["caption"] == "The open wall" and got[1]["caption"] == "From the log “Floors”" and all(p["date"].day == 18 for p in got)
    assert [p["photo_id"] for p in w._photos("lane_pl", logs[:1] + [_site_log("lane_pl", 20, [22])], None)] == [22, 1, 2]     # then the day before it
    # Marmon, 18 Dec: two logs at different hours of one day, and one picture posted twice.
    db.bt_photos.insert_many([{"file_id": 30, "sha256": "a"}, {"file_id": 31, "sha256": "a"}, {"file_id": 32, "sha256": "b"}, {"file_id": 40, "sha256": "c"}])
    wall, tile = _site_log("lane_pl", 18, [30, 31, 32], "Wall"), _site_log("lane_pl", 18, [40], "Tile")
    wall["date"] = wall["date"].replace(hour=15)
    assert [p["photo_id"] for p in w._photos("lane_pl", [wall, tile], None)] == [30, 40, 32]
    db.bt_logs.insert_one(_site_log("ridge_road", 12, [1], "Tile"))
    doc = w.write("ridge_road", start=datetime(2026, 12, 14, tzinfo=timezone.utc))
    assert doc["photos"] == [] and doc["site"]["last_photo"].day == 12        # nothing in the days covered: no old photo, and since when


def test_a_pull_brings_the_weekly_update_up_to_date_only_where_something_is_new(monkeypatch):
    seen = []
    w, wk, db, say = _weekly_for_tests(monkeypatch, seen)
    utc = lambda d, h=0: datetime(2026, 12, d, h, tzinfo=timezone.utc)  # noqa: E731
    clock = {"now": utc(17, 13)}
    monkeypatch.setattr(wk, "now", lambda: clock["now"])
    db.bt_logs.insert_many([_site_log("lane_pl", 16, [1]), _site_log("ridge_road", 12, [2])])
    for pid in ("lane_pl", "ridge_road"):
        assert w.write(pid, start=utc(10))["through"] == utc(16)
    clock["now"] = utc(21, 14)
    assert w.refresh()["rewritten"] == []                                    # nothing new anywhere: nothing written, nothing spent
    db.bt_logs.insert_one(_site_log("lane_pl", 20, [3, 4], "Roof issues"))
    say.update(percent=60, q="A different question")
    db.partner_answers.insert_one({"kind": "weekly", "week": utc(10), "property_id": "lane_pl", "to": "kelly", "index": 0, "text": "KVC does"})
    seen.clear()
    out = w.refresh()
    assert out["rewritten"] == ["lane_pl"] and out["cost_usd"] == 0.35 and seen == [("lane_pl", 2, utc(22))]
    row = db.weekly_updates.find_one({"property_id": "lane_pl"})
    assert db.weekly_updates.count_documents({}) == 2 and row["week"] == utc(10) and row["through"] == utc(21)       # the same week, longer
    assert row["work"]["percent"] == 60 and row["base_work"]["percent"] == 40
    assert row["asks"]["kelly"]["questions"] == ["Who repairs the roof?"]    # answered already: the question stays above its answer
    assert w.refresh()["rewritten"] == []                                    # seen now
    db.bt_logs.update_one({"title": "Roof issues"}, {"$push": {"photos": {"file_id": 5}}})
    assert w.refresh()["rewritten"] == ["lane_pl"]                           # photos added to a log already seen
    page = w.page()
    assert page["week_end"] == utc(21) and page["week_ends"] == [utc(21)]
    assert w._before("lane_pl", utc(17))["work"]["percent"] == 40            # next week's progress starts from Thursday's figure
    clock["now"] = utc(24, 11)                                               # Thursday 6 am ET: the week's own run comes at 7
    db.bt_logs.insert_one(_site_log("lane_pl", 23, [6]))
    assert "skipped" in w.refresh()
    clock["now"] = utc(24, 13)
    w.write("lane_pl")
    assert [f"{x:%d}" for x in w.weeks()] == ["17", "10"] and w.page()["week_end"] == utc(23)
    clock["now"] = datetime(2027, 1, 20, tzinfo=timezone.utc)
    assert w.refresh()["skipped"] == "no current update"


def test_last_week_is_the_update_nearest_to_seven_days_back(monkeypatch):
    w, wk, db, _ = _weekly_for_tests(monkeypatch)
    for d, p in ((4, 10), (10, 20), (14, 30)):                               # the one of the 14th was an extra, written on a Monday
        db.weekly_updates.insert_one({"week": datetime(2026, 12, d, tzinfo=timezone.utc), "property_id": "lane_pl", "work": {"percent": p}})
    before = lambda d: (w._before("lane_pl", datetime(2026, 12, d, tzinfo=timezone.utc)) or {}).get("work", {}).get("percent")  # noqa: E731
    assert before(17) == 20 and before(14) == 20 and before(10) == 10 and before(4) is None and before(21) == 30
