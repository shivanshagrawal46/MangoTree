"""Kelly's draw report (admin, 2026-12-10): the sheet is read to the cent, checked, or refused. Houses and figures are made up."""
import io
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace

import mongomock
import openpyxl
import pytest

from mangotree.brain import drawsheet as ds

HEAD = ["Cost Code", "Title", "Parent Group", "Description", "Builder Cost", "Client Price", "Internal Notes"]
UTC = timezone.utc


def sheet(lines, draws, *, tab="Oak St - ABC", total=True, hidden=None, edit=None):
    """A workbook in Kelly's layout. ``lines``: (title, cost) or (title, cost, group, desc).
    ``draws``: (label, {line index: share of what is left, or ("$", contractor, held)})."""
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = tab
    for c, h in enumerate(HEAD, 1):
        ws.cell(1, c, h)
    left = []
    for i, l in enumerate(lines):
        title, cost, group, desc = (list(l) + ["", ""])[:4]
        for c, v in zip(range(1, 6), ("01 - X", title, group, desc, cost)):
            ws.cell(2 + i, c, v)
        left.append(cost or 0.0)
    tot = 3 + len(lines)
    if total:
        ws.cell(tot, 5, sum(left))
    col = 8
    for label, what in draws:
        for k, h in enumerate(["Balance fwd", label or None, None, "Contractor", "Hold-back"]):
            if h:
                ws.cell(1, col + k, h)
        pay = 0.0
        for i in range(len(lines)):
            ws.cell(2 + i, col, left[i])
            w = what.get(i)
            if isinstance(w, tuple):
                c, h = w[1], w[2]
                ws.cell(2 + i, col + 2, c + h)
            elif w:
                amt = left[i] * w
                c, h = amt * .9, amt * .1
                ws.cell(2 + i, col + 1, w)
                ws.cell(2 + i, col + 2, amt)
            else:
                c = h = 0.0
            ws.cell(2 + i, col + 3, c)
            ws.cell(2 + i, col + 4, h)
            left[i] -= c + h
            pay += c
        if total:
            ws.cell(tot, col + 3, pay)
        col += 5
    if hidden:
        other = wb.create_sheet(hidden)
        other.sheet_state = "hidden"
        other.append(HEAD)
    if edit:
        edit(wb, ws)
    b = io.BytesIO()
    wb.save(b)
    return b.getvalue()


PLUMB = [("Plumbing", 10_000.0), ("Paint", 4_000.0), ("Floors", 2_000.0)]


def test_a_share_is_of_what_is_left_so_the_page_shows_how_much_of_the_line_is_drawn():
    s, = ds.read_workbook(sheet(PLUMB, [("", {0: .4}), ("", {0: .75, 1: .5}), ("PROJECTED", {1: 1, 2: 1})], hidden="Calculations"), "Oak St Draws.xlsx")
    assert s["contractor"] == "ABC" and s["cost"] == 16_000 and not s["issues"]
    assert [d["contractor"] for d in s["draws"]] == [3_600, 5_850] and [d["contractor"] for d in s["planned"]] == [3_600]
    second = s["draws"][1]["lines"][0]
    assert (second["asked"], second["before"], second["after"]) == (75, 40, 85)            # "75%" of the 6,000 left: the line goes from 40% to 85%
    plan = {l["title"]: (l["before"], l["after"]) for l in s["planned"][0]["lines"]}
    assert plan == {"Paint": (50, 100), "Floors": (0, 100)}
    assert [(l["drawn"], l["planned"]) for l in s["lines"]] == [(8_500, 0), (2_000, 2_000), (0, 2_000)]


def test_a_projection_with_a_draw_after_it_was_drawn_and_an_empty_one_is_nothing():
    s, = ds.read_workbook(sheet(PLUMB, [("PROJECTED", {1: .5}), ("", {0: 1}), ("PROJECTED", {})]))
    assert [d["contractor"] for d in s["draws"]] == [1_800, 9_000] and s["planned"] == []
    s, = ds.read_workbook(sheet(PLUMB, [("", {0: 1}), ("PROPOSED", {1: .5})]))             # the other word used for it
    assert len(s["draws"]) == 1 and s["planned"][0]["contractor"] == 1_800


def test_materials_are_paid_in_full_with_no_hold_back():
    s, = ds.read_workbook(sheet(PLUMB, [("MATERIALS", {0: ("$", 2_569.06, 0.0)})]))
    d = s["draws"][0]
    assert d["kind"] == "materials" and d["contractor"] == 2_569.06 and d["held"] == 0 and d["lines"][0]["after"] == 26


@pytest.mark.parametrize("edit, says", [
    (lambda wb, ws: ws.cell(2, 13, 9_999.0), "carries $9,999.00 forward for Plumbing in cell M2, but $6,000.00"),          # a balance typed over
    (lambda wb, ws: ws.cell(2, 16, 1_000.0), "For Plumbing, 75% of the $6,000.00 left is $4,500.00, but the sheet draws $1,450.00"),
    (lambda wb, ws: ws.cell(6, 16, 1.0), "total in cell P6 is $1.00, but its lines add up to $4,050.00"),
    (lambda wb, ws: ws.cell(6, 5, 20_000.0), "total for Builder Cost, in row 6, is $20,000.00, but its lines add up to $16,000.00"),
])
def test_sums_that_do_not_agree_are_named_with_their_cell(edit, says):
    s, = ds.read_workbook(sheet(PLUMB, [("", {0: .4}), ("", {0: .75})], edit=edit))
    assert any(says in x["text"] for x in s["issues"]), s["issues"]


def test_a_sheet_that_totals_only_the_balances_is_checked_too():
    def drop(wb, ws, wrong=False):
        for c in range(1, 13):                                     # an empty formula row (0.00) first, the real totals under it
            ws.cell(6, c).value = 0.0 if c >= 8 else None
        ws.cell(9, 8, 16_000 if not wrong else 15_000)
        ws.cell(9, 11, 3_600)
    s, = ds.read_workbook(sheet(PLUMB, [("", {0: .4})], edit=drop))
    assert not s["issues"]
    s, = ds.read_workbook(sheet(PLUMB, [("", {0: .4})], edit=lambda wb, ws: drop(wb, ws, True)))
    assert "in row 9, is $15,000.00" in s["issues"][0]["text"]


def test_the_pdf_has_each_property_in_five_sections_and_the_summary_on_the_cover():
    # admin, 2026-12-14: work done against paid, the week's change, Kelly's plan against what happened, one flow per property
    from mangotree.brain import weeklypdf as wp
    part = {"contractor": 1_800.0, "held": 200.0, "amount": 2_000.0, "week": "2026-12-14", "lines": [{"title": "Paint <1>", "before": 50, "after": 100, "contractor": 1_800.0, "held": 200.0, "seen": "logged"}]}
    s = {"sent": datetime(2026, 12, 2, 18, tzinfo=UTC), "contractor": "ABC", "percent": 38, "drawn": 6_000, "cost": 16_000, "this": None, "planned": part, "checks": []}
    work = {"percent": 69, "last_percent": 54, "lines": 3, "entered": 0, "by_line": [
        {"title": "Floors", "price": 5_000, "percent": 100, "last": 0}, {"title": "Door", "price": 900, "percent": 0, "last": 50, "reason": "Taken out again on 9 Dec."}]}
    money = {"budget": 100_000, "paid": 82_000, "held": 5_000, "waiting": 0, "other_paid": 0, "other_bills": 0, "comparable": True, "percent": 82}
    plan = [{"sent": datetime(2026, 11, 25, 18, tzinfo=UTC), "week": "2026-11-30", "since": datetime(2026, 12, 2, 18, tzinfo=UTC), "contractor": "ABC", "planned": 2, "done": 1,
             "planned_amount": 4_000, "drawn_amount": 5_000, "lines": [
                 {"title": "Paint", "planned": 2_000, "drawn": 2_000, "seen": "shown", "why": "2 Dec photos", "result": "done"},
                 {"title": "Floors", "planned": 2_000, "drawn": 0, "seen": "not_shown", "why": "", "result": "not_done"},
                 {"title": "Plumbing", "planned": 0, "drawn": 1_000, "seen": "partly", "why": "", "result": "unplanned"}]}]
    page = {"week": datetime(2026, 12, 3, tzinfo=UTC), "week_end": datetime(2026, 12, 9, tzinfo=UTC), "written_at": datetime(2026, 12, 10, 12, tzinfo=UTC),
            "properties": [{"property_id": "oak_st", "name": "12 Oak St", "work": work, "money": money, "plan": plan,
                            "draw": {"state": "ok", "late": True, "due": "2026-12-09", "sheets": [s]}},
                           {"property_id": "elm", "name": "9 Elm Ave", "money": {**money, "comparable": False, "other_bills": 142, "other_paid": 388_506.6}}]}
    html = wp.build_html(page, {})
    cover = html.split('<section class="sheet">')[0]
    assert "54% → <b>69%</b>" in cover and "▲ 15 pts" in cover and "paid +13" in cover and "1 of 2" in cover
    oak = html.split('<section class="sheet">')[1]
    assert [h in oak for h in ("Work done against paid", "Last week: Kelly's plan, the draw and the site", "Next week: Kelly's plan", "What needs doing", "Questions ready to send")] == [True] * 5
    assert "Paid is <b>13 points ahead</b>" in oak and "0% → <b>100%</b>" in oak and "Taken out again on 9 Dec." in oak
    assert "<b>1 of 2 done as planned</b>" in oak and "Drawn, not planned" in oak and "Not done" in oak and "not planned" in oak
    assert "Paint &lt;1&gt;" in oak and "50% → 100%" in oak and "logged only" in oak and "due 9 December, has not come" in oak
    elm = html.split('<section class="sheet">')[2]
    assert "not comparable" in elm and "142" in elm and "Kelly has not sent a draw sheet" in elm and 'class="draws"' not in html


def test_more_than_the_line_is_flagged():
    s, = ds.read_workbook(sheet(PLUMB, [("", {2: ("$", 1_800, 200)}), ("PROJECTED", {2: ("$", 900, 100)})]))
    assert any("Floors has $3,000.00 drawn and planned on a line of only $2,000.00" in x["text"] for x in s["issues"])


@pytest.mark.parametrize("edit, says", [
    (lambda wb, ws: ws.cell(1, 5, "Price"), "no sheet in it has the columns"),
    (lambda wb, ws: ws.cell(3, 11, "=A1*2"), "formula with no saved result"),
    (lambda wb, ws: ws.cell(3, 11, "#REF!"), "Excel error #REF!"),
    (lambda wb, ws: ws.cell(1, 11, "Paid out"), "has amounts but no Contractor column"),
    (lambda wb, ws: ws.cell(1, 7, "Contractor - Total"), "older layout"),
    (lambda wb, ws: ws.cell(8, 2, "Added under the total"), "sits under the totals row"),
])
def test_a_layout_not_understood_is_refused_never_guessed(edit, says):
    with pytest.raises(ds.Unreadable) as e:
        ds.read_workbook(sheet(PLUMB, [("", {0: .4})], edit=edit))
    assert says in str(e.value)
    with pytest.raises(ds.Unreadable):
        ds.read_workbook(b"not a workbook")


def test_a_line_with_a_cost_under_the_totals_is_read_and_said_but_left_out_of_the_total_checks():
    # admin, 2026-12-14: Kelly's Durham sheet of 11 December put the contingency in row 50, under the totals in row 45
    def contingency(wb, ws):
        ws.cell(9, 2, "Contractual Costs / Contingency")
        ws.cell(9, 5, 3_000.0)
        ws.cell(9, 8, 3_000.0)                                    # its own Balance fwd, and a materials draw of $500 with no hold-back
        ws.cell(9, 11, 500.0)
    s, = ds.read_workbook(sheet(PLUMB, [("", {0: .4})], edit=contingency))
    assert s["cost"] == 19_000 and [l["title"] for l in s["lines"]][-1] == "Contractual Costs / Contingency"
    assert s["draws"][0]["contractor"] == 4_100                        # $3,600 on Plumbing and $500 on the contingency
    texts = [x["text"] for x in s["issues"]]
    assert texts == ["Contractual Costs / Contingency ($3,000.00) is in row 9, under the totals row 6, so the sheet's totals leave it out; it is counted here as a line."]
    with pytest.raises(ds.Unreadable) as e:                            # a title with no cost of its own under the totals is still refused
        ds.read_workbook(sheet(PLUMB, [("", {0: .4})], edit=lambda wb, ws: ws.cell(9, 2, "A note")))
    assert "sits under the totals row" in str(e.value)


def test_two_lines_of_one_name_are_told_apart():
    s, = ds.read_workbook(sheet([("Drywall", 100.0, "02 - General", "x"), ("Drywall", 200.0, "09. Basement", "x"),
                                 ("Floors", 50.0, "05 Flooring", "Fill the holes"), ("Floors", 60.0, "05 Flooring", "- Sand and stain")], [("", {0: 1})]))
    assert [l["name"] for l in s["lines"]] == ["Drywall (General)", "Drywall (Basement)", "Floors (Fill the holes)", "Floors (Sand and stain)"]


def bill(i, amount, when, *titles, hold=False, po="PO-0001-Work", status="Paid", **k):
    return {"bill_id": i, "number": f"BILL-{i:04d}", "amount": amount, "created": datetime(2026, 12, when, 12, tzinfo=UTC), "holdback": hold, "status": status,
            "purchase_orders": [po], "title": f"Work-{i}", "line_items": [{"title": t, "amount": amount / max(1, len(titles))} for t in titles], **k}


def test_each_draw_is_tied_to_its_bill_and_two_bills_of_one_amount_go_in_order():
    d = lambda pay, *t: {"contractor": pay, "lines": [{"title": x} for x in t]}
    bills = [bill(3, 2_340, 3, "Dig"), bill(1, 2_340, 1, "Dig"), bill(2, 260, 1, "Dig", hold=True), bill(4, 500.4, 4, "Paint"), bill(5, 900, 5, "Trim", "Paint"), bill(6, 77, 6, "Other")]
    m = ds.match_bills([d(2_340, "Dig"), d(2_340, "Dig"), d(500, "Paint"), d(1_000, "Trim", "Paint"), d(5_555, "Roof")], bills)
    assert [x and [b["bill_id"] for b in x["bills"]] for x in m] == [[1], [3], [4], [5], None]
    assert m[3]["diff"] == -100
    m = ds.match_bills([d(4_680, "CO - 0004")], bills)                                       # one projection, billed in two halves
    assert [b["bill_id"] for b in m[0]["bills"]] == [1, 3] and m[0]["diff"] == 0


def test_the_sheet_against_the_proposal_and_the_approved_change_orders():
    lines = lambda *x: {"lines": [{"title": t, "cost": c, "group": g, "desc": ""} for t, c, g in x]}
    est = {"groups": [{"lines": [{"title": "Paint", "builder_cost": 4_000}, {"title": "Cabinets", "builder_cost": 3_555}, {"title": "", "cost_code": "06 - Services", "builder_cost": 18_933.85}]}]}
    cos = [{"number": "0004", "title": "Basement digging", "builder_cost": 6_300}, {"number": "12Oak-0005", "title": "Window replacement", "builder_cost": 12_350}]
    v = ds.against_proposal(lines(("Paint", 4_500, ""), ("CO - 0004", 5_200, ""), ("New windows", 12_350, "CO"), ("Contingency", 18_933.85, ""), ("Hot tub", 800, "")), est, cos)
    assert v["higher"] == [{"title": "Paint", "sheet": 4_500, "proposal": 4_000}]
    assert v["order_amount"] == [{"number": "CO-0004", "title": "Basement digging", "sheet": 5_200, "approved": 6_300}]
    assert v["missing"] == [{"title": "Cabinets", "proposal": 3_555}]                        # the contingency is there, under another name
    assert v["unknown"] == [{"title": "Hot tub", "sheet": 800}]
    assert not any(ds.against_proposal(lines(("Paint", 1, "")), None, cos).values())          # no proposal read: nothing is claimed


def test_wednesday_is_the_day_and_the_projection_is_for_the_monday_after():
    assert ds.due_day(date(2026, 12, 10)) == date(2026, 12, 9) and ds.due_day(date(2026, 12, 14)) == date(2026, 12, 9)
    assert ds.due_day(date(2026, 12, 9)) is None                                             # due that day, not yet late; none was due before
    assert ds.due_day(date(2026, 12, 16)) == date(2026, 12, 9)
    assert ds.monday_after(date(2026, 12, 2)) == ds.monday_after(date(2026, 12, 6)) == date(2026, 12, 7) and ds.monday_after(date(2026, 12, 7)) == date(2026, 12, 14)


def test_only_the_line_above_the_signature_is_quoted():
    assert ds.kellys_note("Hi Rakesh,\nHardwoods begin next week.\n\nKelly Stone\n(555) 555-5555") == "Hardwoods begin next week."
    for none in ("Please see attached.\n\nBest regards,\nKelly Stone", "Kelly Stone\nx", "Updated...\nKelly Stone", "", "word " * 80):
        assert ds.kellys_note(none) == ""


def world(files, *, bills=(), orders=(), estimate=None):
    """A database with the emailed files: (day, filename, bytes, body)."""
    db = mongomock.MongoClient(tz_aware=True).db
    raw = {}
    for n, (when, name, data, body) in enumerate(files):
        at = datetime(2026, *when, 18, tzinfo=UTC)
        raw[f"f{n}"] = data
        db.artifacts.insert_many([
            {"sha256": f"m{n}", "source_type": "email", "participants": {"from": ["kelly@example.com"]}, "body_clean": body, "date": at},
            {"sha256": f"f{n}", "source_type": "attachment", "property_ids": ["oak_st"], "filename": name, "date": at, "created_at": at, "parent_email_shas": [f"m{n}"]}])
    for b in bills:
        db.bt_bills.insert_one({**b, "property_id": "oak_st"})
    bt = SimpleNamespace(bills=db.bt_bills, estimate_of=lambda p: estimate, change_orders_of=lambda p: list(orders))
    return SimpleNamespace(db=db, get_original=raw.get), bt


def test_the_report_from_the_email_to_the_page():
    one = sheet(PLUMB, [("", {0: .4}), ("PROJECTED", {1: .5, 2: 1})])
    two = sheet(PLUMB, [("", {0: .4}), ("", {1: .5}), ("PROJECTED", {1: 1})])
    mongo, bt = world([((11, 18), "Oak St Draws.xlsx", one, "Kelly Stone"), ((12, 2), "Oak St Draws.xlsx", two, "Paint finishes next week.\nKelly Stone"),
                       ((12, 2), "Elm Ave Draws.xlsx", sheet(PLUMB, [("", {0: 1})], tab="Elm Ave - ABC"), "")],
                      bills=[bill(1, 3_600, 1, "Plumbing"), bill(2, 1_800, 2, "Paint"), bill(3, 200, 2, "Paint", hold=True, status="Ready for payment"),
                             bill(4, 700, 5, "Trim"), bill(5, 14_000, 5, "HVAC", po="PO-0004-HVAC")])
    D = ds.DrawSheets(mongo)
    r = D.report("oak_st", "12 Oak St", today=datetime(2026, 12, 10, 12, tzinfo=UTC), bt=bt)
    assert r["state"] == "ok" and r["late"] and r["due"] == "2026-12-09" and r["elsewhere"] == ["Elm Ave Draws.xlsx"]      # another house's file is not read as this one's
    s, = r["sheets"]
    assert (s["drawn"], s["held"], s["percent"], s["left"]) == (6_000, 600, 38, 10_000) and s["tied"] == s["draws"] == 2
    assert s["notes"] == [{"on": "2026-12-02", "text": "Paint finishes next week."}]
    assert s["this"]["contractor"] == 5_400 and [l["title"] for l in s["this"]["lines"]] == ["Plumbing", "Paint"]           # billed a day apart: one request
    assert s["this"]["billed"]["bills"][1]["status"] == "paid" and s["planned"]["week"] == "2026-12-07" and s["planned"]["contractor"] == 1_800
    assert [{k: l[k] for k in ("key", "title", "planned", "drawn", "before", "after")} for l in s["last_plan"]["lines"]] == [
        {"key": "s0q1", "title": "Paint", "planned": 2_000, "drawn": 2_000, "before": 0, "after": 50}, {"key": "s0q2", "title": "Floors", "planned": 2_000, "drawn": 0, "before": 0, "after": 100}]
    assert s["last_plan"]["week"] == "2026-11-23"
    assert s["outside"] == [{"title": "HVAC", "amount": 14_000}]
    said = " | ".join(c["text"] for c in s["checks"])
    assert "Billed since this sheet was sent, and not on it: Work ($700.00)." in said and "BILL-" not in said and "$400.00 held back on the last draw has no hold-back bill" in said
    assert "14,000" not in said and "[BILL-0004]" in ds.render(r)                             # the number is kept for the questions to Kelly, not printed
    assert mongo.db.draw_sheets.count_documents({}) == 3                                     # read once, then kept by the file's hash
    mongo.get_original = lambda sha: pytest.fail("read again")
    assert ds.DrawSheets(mongo).report("oak_st", "12 Oak St", today=datetime(2026, 12, 10, 12, tzinfo=UTC), bt=bt)["sheets"][0]["drawn"] == 6_000

    text = ds.render(r)
    assert "NOT arrived" in text and "[s0p1] Paint: 50% -> 100% of the line, $1,800.00" in text and "[s0q2] Floors: planned $2,000.00 (0% -> 100% of the line), drawn since $0.00" in text


def test_kellys_plan_for_a_week_that_is_over_against_the_draw_and_the_site():
    # admin, 2026-12-14: "tell what Kelly told for the previous week in his planned week target and do they achieve that or not"
    one = sheet(PLUMB, [("", {0: .4}), ("PROJECTED", {1: .5, 2: 1})])
    two = sheet(PLUMB, [("", {0: .4}), ("", {1: .5, 0: .5}), ("PROJECTED", {1: 1})])            # Paint drawn as planned, Floors not, Plumbing drawn unplanned
    mongo, bt = world([((11, 18), "Oak St Draws.xlsx", one, ""), ((12, 2), "Oak St Draws.xlsx", two, "")],
                      bills=[bill(1, 3_600, 1, "Plumbing"), bill(2, 4_500, 2, "Paint")])
    r = ds.DrawSheets(mongo).report("oak_st", "12 Oak St", today=datetime(2026, 12, 10, 12, tzinfo=UTC), bt=bt)
    lp = r["sheets"][0]["last_plan"]
    assert [(l["key"], l["title"], l["planned"], l["drawn"]) for l in lp["lines"]] == [("s0q1", "Paint", 2_000, 2_000), ("s0q2", "Floors", 2_000, 0), ("s0q3", "Plumbing", 0, 3_000)]
    ds.judged(r, [{"key": "s0q1", "seen": "shown", "note": "2 Dec photos: painted"}, {"key": "s0q2", "seen": "not_shown", "note": ""},
                  {"key": "s0q3", "seen": "partly", "note": "on 9 Dec"}], "2 Dec")
    c, = ds.plan_check(r, date(2026, 12, 10))
    assert (c["week"], c["planned"], c["done"]) == ("2026-11-23", 2, 1)
    assert [l["result"] for l in c["lines"]] == ["done", "not_done", "unplanned"] and c["lines"][2]["why"] == ""      # "9 Dec" is not in the record: not shown as fact
    # the newest sheet's own plan, once its week is over and no sheet has come since
    c, = ds.plan_check(r, date(2026, 12, 14))
    assert c["week"] == "2026-12-07" and [(l["title"], l["planned"], l["drawn"], l["result"]) for l in c["lines"]] == [("Paint", 2_000, 0, "not_checked")]
    assert ds.outcome(500, 500, "not_shown") == "paid_not_seen" and ds.outcome(500, 0, "logged") == "logged"


def test_an_earlier_draw_with_no_bill_is_said():
    data = sheet(PLUMB, [("MATERIALS", {2: ("$", 342.16, 0.0)}), ("", {0: .4})], edit=lambda wb, ws: setattr(ws["K4"], "comment", openpyxl.comments.Comment("Comment: Deck boards", "x")))
    mongo, bt = world([((12, 2), "Oak St Draws.xlsx", data, "")], bills=[bill(1, 3_600, 1, "Plumbing"), bill(2, 400, 1, "Plumbing", hold=True)])
    s, = ds.DrawSheets(mongo).report("oak_st", "12 Oak St", today=datetime(2026, 12, 4, tzinfo=UTC), bt=bt)["sheets"]
    assert [c["text"] for c in s["checks"]] == ["An earlier draw of $342.16 for Floors (Deck boards) has no bill in Buildertrend."]


def test_on_time_none_sent_and_a_file_that_cannot_be_read():
    good = sheet(PLUMB, [("", {0: .4})])
    mongo, bt = world([((12, 8), "Oak St Draws.xlsx", good, "")])
    assert not ds.DrawSheets(mongo).report("oak_st", "12 Oak St", today=datetime(2026, 12, 10, 12, tzinfo=UTC), bt=bt)["late"]      # sent a day early
    mongo, bt = world([])
    r = ds.DrawSheets(mongo).report("oak_st", "12 Oak St", bt=bt)
    assert r["state"] == "none" and not r["late"] and "has not sent one" in ds.render(r)
    mongo, bt = world([((12, 9), "Oak St Draws.xlsx", b"broken", "")])
    r = ds.DrawSheets(mongo).report("oak_st", "12 Oak St", today=datetime(2026, 12, 10, 12, tzinfo=UTC), bt=bt)
    assert r["state"] == "unread" and "could not be opened" in r["unread"]["error"]
    mongo, bt = world([((12, 2), "Oak St Draws.xlsx", good, ""), ((12, 9), "Oak St Draws v2.xlsx", b"broken", "")])
    r = ds.DrawSheets(mongo).report("oak_st", "12 Oak St", today=datetime(2026, 12, 10, 12, tzinfo=UTC), bt=bt)
    assert r["state"] == "ok" and r["unread"]["filename"] == "Oak St Draws v2.xlsx"           # the old sheet is shown, and the new one is said to be unread
    mongo.get_original = lambda sha: None
    mongo.db.draw_sheets.delete_many({})
    assert ds.DrawSheets(mongo).report("oak_st", "12 Oak St", bt=bt)["state"] == "unread" and mongo.db.draw_sheets.count_documents({}) == 0   # bytes missing: tried again next time


def test_two_contractors_on_one_house_each_have_their_sheet():
    mongo, bt = world([((12, 1), "Oak St Draws - ABC.xlsx", sheet(PLUMB, [("", {0: .4})]), ""), ((12, 2), "Oak St Draws - XYZ.xlsx", sheet(PLUMB, [("", {1: 1})], tab="Oak St - XYZ"), "")])
    r = ds.DrawSheets(mongo).report("oak_st", "12 Oak St", today=datetime(2026, 12, 10, tzinfo=UTC), bt=bt)
    assert [s["contractor"] for s in r["sheets"]] == ["XYZ", "ABC"] and r["sheets"][1]["this"]["lines"][0]["key"] == "s1d1"


def test_what_the_model_says_is_dropped_when_it_is_not_in_the_records():
    rep = {"sheets": [{"this": {"lines": [{"key": k} for k in "abcde"]}, "planned": None}]}
    record = "08 Dec log: floors sanded. Bill $1,800.00"
    ds.judged(rep, [{"key": "a", "seen": "shown", "note": "8 Dec log: floors sanded"}, {"key": "b", "seen": "shown", "note": "11 Dec photos show it"},
                    {"key": "c", "seen": "logged", "note": "$9,999 of work"}, {"key": "d", "seen": "done", "note": ""}], record)
    assert [(l["seen"], bool(l["why"])) for l in rep["sheets"][0]["this"]["lines"]] == [("shown", True)] + [("not_checked", False)] * 4
    assert ds.grounded("Bill $1,800.00 and $1,800", record) and not ds.grounded("$180", record) and not ds.grounded("$800", record)
    assert ds.judged(None, [], "") is None


def test_a_sheet_that_comes_after_the_update_has_that_page_written_again_once(monkeypatch):
    from mangotree.brain import weekly as wk
    now = datetime(2026, 12, 10, 20, tzinfo=UTC)
    monkeypatch.setattr(wk, "now", lambda: now)
    monkeypatch.setattr(wk, "construction_ids", lambda store: ["oak_st", "elm_ave"])
    db = mongomock.MongoClient(tz_aware=True).db
    week = datetime(2026, 12, 3, tzinfo=UTC)
    w = wk.Weekly.__new__(wk.Weekly)
    w.mongo, w.coll, w.store = SimpleNamespace(db=db), db.weekly_updates, None
    wrote = []
    ok = {"v": True}

    def write(pid, start=None):
        wrote.append((pid, start))
        if not ok["v"]:
            return None
        db.weekly_updates.update_one({"property_id": pid}, {"$set": {"at": now}, "$unset": {"draw_tried": 1}})
        return {"ok": 1}
    w.write = write
    written = now - timedelta(hours=8)
    db.weekly_updates.insert_many([{"week": week, "property_id": p, "at": written, "draw": {"sheets": [{"sha256": "old"}]}} for p in ("oak_st", "elm_ave")])
    art = lambda sha, pid, at: {"sha256": sha, "source_type": "attachment", "property_ids": [pid], "filename": "Draws.xlsx", "date": at, "created_at": at}
    db.artifacts.insert_many([art("old", "oak_st", written - timedelta(days=7)), art("old", "elm_ave", written - timedelta(days=7))])
    assert w.rewrite_for_new_sheets() == {"rewritten": [], "failed": []} and not wrote
    db.artifacts.insert_one(art("new", "oak_st", now - timedelta(hours=1)))
    assert w.rewrite_for_new_sheets()["rewritten"] == ["oak_st"] and wrote == [("oak_st", week)]
    assert w.rewrite_for_new_sheets()["rewritten"] == [] and len(wrote) == 1                  # the same file is never written for twice
    ok["v"] = False
    db.artifacts.insert_one(art("bad", "elm_ave", now - timedelta(minutes=5)))
    assert w.rewrite_for_new_sheets()["failed"] == ["elm_ave"] and w.rewrite_for_new_sheets() == {"rewritten": [], "failed": []}
    monkeypatch.setattr(wk, "now", lambda: datetime(2026, 12, 16, 15, tzinfo=UTC))            # the next Wednesday's sheets wait for Thursday's run
    db.artifacts.insert_one(art("next", "oak_st", datetime(2026, 12, 16, 14, tzinfo=UTC)))
    assert w.rewrite_for_new_sheets() == {"rewritten": [], "failed": []}
