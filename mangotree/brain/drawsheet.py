"""Kelly's draw report: the Excel sheet Kelly emails for each job, read and checked (admin, 2026-12-10).

Rakesh Sir's schedule of 2026-12-07: on Wednesday Kelly sends the draw request and the projections for
the following week; on Thursday the system writes the property update; on Monday the team meets.

The sheet has one row per line of work and, to the right, one block of columns per draw:

    Balance fwd | % or a label | amount | Contractor (90%) | Hold-back (10%)

The block headed PROJECTED is what Kelly expects to draw NEXT week. Two things are easy to get wrong:

* The % is of the BALANCE still left on the line, not of the line. "75%" on a line already 40% drawn
  takes it to 85%. So what is reported is always how much of the LINE has been drawn, before and after.
* A PROJECTED block with another draw after it is an old projection that has since been drawn.

Every figure here is worked out in code from the cells, and checked: each balance against the one before
it, each total against its lines, each draw against the Buildertrend bill it became, the lines against the
proposal and the approved change orders. A sheet whose layout is not understood is reported as "could not
be read"; it is never guessed at. The model only says whether the logs and photos show the work (weekly.py).

Nothing here says whether a bill should be paid: Manjunath Sir approves bills.

Collection: ``draw_sheets`` (one row per file read, by sha256; a new ``VERSION`` reads it again).
"""
from __future__ import annotations

import io
import re
from datetime import date, datetime, timedelta, timezone
from itertools import combinations
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from mangotree.core import eastern
from mangotree.core.logging import logger

VERSION = 2                                    # 2: a line with a cost under the totals row is read, not refused (2026-12-14)
CENT = 0.05                                    # sheets keep fractions of a cent; Buildertrend rounds each line
SINCE = datetime(2026, 8, 1, tzinfo=timezone.utc)
#: Kelly sends the sheet on Wednesday (Rakesh Sir, 2026-12-07); the first one due was 9 December 2026.
DUE_WEEKDAY = 2
FIRST_DUE = date(2026, 12, 9)
FILE = re.compile(r"draw.*\.xls[xm]$", re.I)
META = {"cost code": "code", "title": "title", "parent group": "group", "description": "desc", "builder cost": "cost",
        "client price": "price", "internal notes": "notes"}
GENERIC = {"st", "street", "ave", "avenue", "dr", "drive", "pl", "place", "rd", "road", "ct", "court", "ln", "lane_", "nw", "ne", "sw", "se",
           "n", "s", "e", "w", "north", "south", "east", "west", "the", "way", "blvd", "cir", "ter"}


#: What the site shows of a line: in the photos; only the contractor's log says so; some of it; nothing.
SEEN = ["shown", "logged", "partly", "not_shown"]


class Unreadable(ValueError):
    """The workbook is not laid out as a draw sheet this reader understands. The message is for people."""


# ---------------------------------------------------------------- small helpers
def norm(s: Any) -> str:
    return re.sub(r"[^a-z0-9]+", " ", str(s or "").lower()).strip()


def usd(v: Optional[float]) -> str:
    v = float(v or 0)
    return f"-${-v:,.2f}" if v < 0 else f"${v:,.2f}"


def longday(v: Any) -> str:
    return f"{v.day} {v:%B}" if v else ""


TYPOS = {"Bathromm": "Bathroom", "Recordng": "Recording"}


def nice(title: str) -> str:
    """A line's name as the report prints it: the sheet's spacing and known typing slips put right, its words kept."""
    t = re.sub(r"\s+", " ", re.sub("[\ufffd\x80-\x9f]+", "-", title or "")).strip()
    t = re.sub(r"(?<=\w)- (?=\w)|(?<=\w) -(?=\w)", " - ", t)
    return re.sub(r"\b(" + "|".join(TYPOS) + r")\b", lambda m: TYPOS[m.group(0)], t)


def short(s: str, n: int = 44) -> str:
    s = re.sub(r"\s+", " ", re.sub("[\ufffd\x80-\x9f]+", "-", s or "")).strip()      # a dash Buildertrend sent in another encoding
    return s if len(s) <= n else s[:n + 1].rsplit(" ", 1)[0].rstrip(" ,-&") + "…"


def day(v: Any) -> str:
    return f"{v.day} {v:%b}" if v else ""


def _num(v: Any) -> Optional[float]:
    if isinstance(v, bool) or v is None:
        return None
    if isinstance(v, (int, float)):
        return float(v)
    if isinstance(v, str):
        m = re.fullmatch(r"\s*(-?)\$?\s*([\d,]+(?:\.\d+)?)\s*(%?)\s*", v)
        if m:
            x = float(m.group(2).replace(",", "")) * (-1 if m.group(1) else 1)
            return x / 100 if m.group(3) else x
    return None


def _et_day(v: Optional[datetime]) -> Optional[date]:
    return eastern.to_et(v).date() if v else None


def _wall_day(v: Optional[datetime]) -> Optional[date]:
    """A Buildertrend date, stored as it came (the builder's own clock)."""
    return v.date() if v else None


def monday_after(d: date) -> date:
    """The week a projection is for: the Monday after the day the sheet was sent."""
    return d + timedelta(days=7 - d.weekday())


def due_day(today: date) -> Optional[date]:
    """The last Wednesday before today on which a sheet was due, or None before the schedule began."""
    back = (today.weekday() - DUE_WEEKDAY) % 7 or 7
    d = today - timedelta(days=back)
    return d if d >= FIRST_DUE else None


def pct(part: float, whole: float) -> Optional[int]:
    return int(round(100 * part / whole)) if abs(whole) > 0.005 else None


# ---------------------------------------------------------------- reading the workbook
def _comment(c: Any) -> str:
    t = getattr(getattr(c, "comment", None), "text", "") or ""
    return re.sub(r"\s+", " ", t.split("Comment:", 1)[1] if "Comment:" in t else t).strip()[:200]


def _header_row(ws: Any) -> Optional[int]:
    for r in range(1, min(ws.max_row, 12) + 1):
        seen = [norm(c.value) for c in ws[r]]
        if "builder cost" in seen and "title" in seen and any(s.startswith("balance f") for s in seen):
            return r
    return None


def _contractor_of(tab: str, filename: str) -> str:
    """"Lane PL NE - KVC" -> "KVC"; "Durham St - Tutt PO Draws.xlsx" -> "Tutt"; "" when neither says."""
    for s in (tab, re.sub(r"\.xls[xm]$", "", filename, flags=re.I)):
        m = re.search(r"\s[-–]\s*(.+)$", s.strip())
        if m:
            name = re.sub(r"\b(po|draws?)\b", "", m.group(1), flags=re.I).strip(" -–")
            if name:
                return name[:40]
    return ""


def read_workbook(data: bytes, filename: str = "") -> List[Dict[str, Any]]:
    """Every visible draw sheet in the file. Raises ``Unreadable`` when there is none it understands."""
    import openpyxl
    try:
        values = openpyxl.load_workbook(io.BytesIO(data), data_only=True)
        formulas = openpyxl.load_workbook(io.BytesIO(data))
    except Exception as exc:
        raise Unreadable(f"the file could not be opened as an Excel workbook ({type(exc).__name__})")
    out, why = [], []
    for ws in values.worksheets:
        if ws.sheet_state != "visible":
            continue
        hdr = _header_row(ws)
        if not hdr:
            continue
        try:
            out.append(_read_sheet(ws, formulas[ws.title], hdr, filename))
        except Unreadable as exc:
            why.append(str(exc))
    if why:                                    # part of a file understood is not the file understood
        raise Unreadable("; ".join(why))
    if not out:
        raise Unreadable("no sheet in it has the columns Title, Builder Cost and Balance fwd")
    return out


def _read_sheet(ws: Any, wf: Any, hdr: int, filename: str) -> Dict[str, Any]:
    from openpyxl.utils import get_column_letter as L
    heads = {c.column: str(c.value).strip() for c in ws[hdr] if c.value not in (None, "")}
    fwd = [c for c, t in sorted(heads.items()) if norm(t).startswith("balance f")]
    cols: Dict[str, int] = {}
    for c, t in sorted(heads.items()):
        if c < fwd[0] and norm(t) in META:
            cols.setdefault(META[norm(t)], c)
    if "cost" not in cols or "title" not in cols:
        raise Unreadable(f"'{ws.title}': no Builder Cost or Title column before the first draw")
    if any(re.match(r"(contractor|hold[\s-]?back)", t, re.I) for c, t in heads.items() if c < fwd[0]):
        raise Unreadable(f"'{ws.title}': a draw comes before the first Balance fwd column (the older layout)")

    def val(r: int, c: int) -> Any:
        v, f = ws.cell(r, c).value, wf.cell(r, c).value
        if v is None and isinstance(f, str) and f.startswith("="):
            raise Unreadable(f"'{ws.title}': cell {L(c)}{r} holds a formula with no saved result; open the file in Excel, save it and send it again")
        if isinstance(v, str) and re.match(r"#(REF|VALUE|DIV/0|N/A|NAME|NUM|NULL)", v):
            raise Unreadable(f"'{ws.title}': cell {L(c)}{r} shows the Excel error {v}")
        return v

    def number(r: int, c: int) -> Optional[float]:
        return _num(val(r, c))

    # ---- the lines of work, and the totals row under them
    last = max(ws.max_column, fwd[-1])
    lines: List[Dict[str, Any]] = []
    total_row = None
    for r in range(hdr + 1, ws.max_row + 1):
        text = {k: str(ws.cell(r, cols[k]).value or "").strip() for k in ("title", "code", "group", "desc", "notes") if k in cols}
        cost = number(r, cols["cost"])
        if text.get("title") or text.get("desc") or (text.get("code") and cost is not None):
            # A line under the totals row is read when it has a Builder Cost of its own: Kelly's Durham sheet of
            # 11 December 2026 put the contingency there, outside the sums (admin, 2026-12-14). It is a line like
            # the others, said in the checks, and kept out of the checks of the sheet's own totals. Anything else
            # under the totals is still refused.
            if total_row and not (cost and cost > CENT):
                raise Unreadable(f"'{ws.title}': a line of work (row {r}) sits under the totals row {total_row}")
            lines.append({"row": r, "title": text.get("title") or text.get("desc", "")[:60] or text.get("code"), "code": text.get("code", ""),
                          "group": text.get("group", ""), "desc": text.get("desc", "")[:300], "cost": cost or 0.0, "below": bool(total_row)})
        elif lines and not total_row and max(abs(cost or 0), abs(number(r, fwd[0]) or 0)) > CENT:
            total_row = r                      # some sheets total only the balances, and have empty formula rows (0.00) above the totals
    if not lines:
        raise Unreadable(f"'{ws.title}': no lines of work under the headings")

    named: Dict[str, List[Dict[str, Any]]] = {}
    for l in lines:
        l["name"] = nice(l["title"])
        named.setdefault(norm(l["title"]), []).append(l)
    for same in named.values():
        if len(same) > 1:
            groups = [re.sub(r"^\s*[\d.]+\s*-?\s*|\s*\(.*?\)", "", l["group"]).strip() for l in same]
            tell = groups if len(set(groups)) == len(same) and all(groups) else [short(re.split(r"\.\s|\n", re.sub(r"^[\s\-–•]+|[()]", "", l["desc"]))[0].rstrip(". "), 60) for l in same]
            for l, t in zip(same, tell):
                l["name"] = f"{nice(l['title'])} ({t})" if t else nice(l["title"])

    issues: List[Dict[str, Any]] = []
    below = [l for l in lines if l["below"]]
    for l in below:
        issues.append({"block": 0, "text": f"{nice(l['title'])} ({usd(l['cost'])}) is in row {l['row']}, under the totals row {total_row}, so the sheet's totals leave it out; it is counted here as a line."})
    cost_sum = sum(l["cost"] for l in lines)
    above_sum = sum(l["cost"] for l in lines if not l["below"])
    said_cost = next((v for v in (number(total_row, cols["cost"]), number(total_row, fwd[0])) if v), None) if total_row else None
    if said_cost is not None and abs(said_cost - above_sum) > CENT:
        issues.append({"block": 0, "text": f"The sheet's total for Builder Cost, in row {total_row}, is {usd(said_cost)}, but its lines add up to {usd(above_sum)}."})

    # ---- the draws
    left = {l["row"]: l["cost"] for l in lines}
    draws: List[Dict[str, Any]] = []
    for n, a in enumerate(fwd, 1):
        b = fwd[n] if n < len(fwd) else last + 1
        between = range(a + 1, b)
        pay = [c for c in between if re.match(r"(contractor|materials? only)\b", heads.get(c, ""), re.I)]
        held = [c for c in between if re.match(r"hold[\s-]?back", heads.get(c, ""), re.I)]
        if not pay:
            if any(abs(number(l["row"], c) or 0) > CENT for l in lines for c in between):
                raise Unreadable(f"'{ws.title}': the draw at column {L(a)} has amounts but no Contractor column")
            continue
        if not held and pay[-1] + 1 < b and pay[-1] + 1 not in heads:      # the Hold-back heading was left out
            held = [pay[-1] + 1]
        rest = [c for c in between if c not in pay and c not in held]
        label = re.sub(r"\s+", " ", " ".join(heads.get(c, "") for c in rest)).strip()
        d: Dict[str, Any] = {"n": n, "column": L(a), "label": label, "projected": bool(re.search(r"project|propos", label, re.I)),
                             "kind": "materials" if re.search(r"material", label + " " + heads.get(pay[0], ""), re.I) else "deposit" if re.search(r"deposit", label, re.I) else "work",
                             "lines": []}
        chain, rate = [], []
        for l in lines:
            r = l["row"]
            c_amt = sum(number(r, c) or 0.0 for c in pay)
            h_amt = sum(number(r, c) or 0.0 for c in held)
            before, fv = left[r], number(r, a)
            if fv is not None and abs(fv - before) > CENT:
                chain.append((r, fv, before, l["title"]))
            asked = number(r, rest[0]) if rest else None
            amount = c_amt + h_amt
            if asked is not None and 0 < asked <= 1 and abs(asked * before - amount) > CENT:
                rate.append((r, asked, before, amount, l["title"]))
            if abs(amount) < 0.005:
                continue
            left[r] = before - amount
            note = next((x for x in (_comment(wf.cell(r, c)) for c in between) if x), "")
            d["lines"].append({"row": r, "title": l["title"], "name": l["name"], "contractor": round(c_amt, 2), "held": round(h_amt, 2), "amount": round(amount, 2),
                               "before": pct(l["cost"] - before, l["cost"]), "after": pct(l["cost"] - left[r], l["cost"]),
                               "asked": round(100 * asked) if asked is not None and 0 < asked <= 1 else None, "note": note})
        raw_pay = sum(number(l["row"], c) or 0.0 for l in lines for c in pay)
        d["contractor"] = round(raw_pay, 2)
        d["held"] = round(sum(number(l["row"], c) or 0.0 for l in lines for c in held), 2)
        d["amount"] = round(d["contractor"] + d["held"], 2)
        if chain and (d["lines"] or n == 1):
            r, fv, before, t = chain[0]
            more = f" The same happens on {len(chain) - 1} more line{'s' if len(chain) > 2 else ''}." if len(chain) > 1 else ""
            issues.append({"block": n, "text": f"The sheet carries {usd(fv)} forward for {nice(t)} in cell {L(a)}{r}, but {usd(before)} is what is left on that line.{more}"})
        for r, asked, before, amount, t in rate[:2] if d["lines"] else []:      # an unused block is a template: nothing in it is a draw
            issues.append({"block": n, "text": f"For {nice(t)}, {asked:.0%} of the {usd(before)} left is {usd(asked * before)}, but the sheet draws {usd(amount)} (row {r}, column {L(a)})."})
        if total_row and d["lines"]:
            said = number(total_row, pay[0])
            summed = sum(number(l["row"], c) or 0.0 for l in lines if not l["below"] for c in pay)       # the totals row sums the lines above it only
            if said is not None and len(pay) == 1 and abs(said - summed) > CENT:
                issues.append({"block": n, "text": f"The draw's total in cell {L(pay[0])}{total_row} is {usd(said)}, but its lines add up to {usd(summed)}."})
        if d["lines"]:
            draws.append(d)

    planned: List[Dict[str, Any]] = []
    drawn = list(draws)
    while drawn and drawn[-1]["projected"]:    # only the last block(s): a projection with a draw after it was drawn
        planned.insert(0, drawn.pop())
    got: Dict[int, float] = {}
    for d in drawn:
        for x in d["lines"]:
            got[x["row"]] = got.get(x["row"], 0.0) + x["amount"]
    plan: Dict[int, float] = {}
    for d in planned:
        for x in d["lines"]:
            plan[x["row"]] = plan.get(x["row"], 0.0) + x["amount"]
    for l in lines:
        l["left"] = round(l["cost"] - got.get(l["row"], 0.0) - plan.get(l["row"], 0.0), 2) + 0.0        # from the full figures, so no cent is lost; + 0.0: never "-0.00"
        l["cost"] = round(l["cost"], 2)
        l["drawn"], l["planned"] = round(got.get(l["row"], 0.0), 2), round(plan.get(l["row"], 0.0), 2)
        if l["drawn"] + l["planned"] > l["cost"] + 1:
            issues.append({"block": 0, "text": f"{nice(l['title'])} has {usd(l['drawn'] + l['planned'])} drawn and planned on a line of only {usd(l['cost'])}."})
    return {"tab": ws.title, "contractor": _contractor_of(ws.title, filename), "lines": lines, "cost": round(cost_sum, 2),
            "draws": drawn, "planned": planned, "issues": issues}


# ---------------------------------------------------------------- against Buildertrend
PAID, READY = "Paid", "Ready for payment"


def _titles(b: Dict[str, Any]) -> set:
    return {norm(l.get("title")) for l in b.get("line_items") or [] if abs(l.get("amount") or 0) > 0.005}


def _overlap(d: Dict[str, Any], b: Dict[str, Any]) -> float:
    x, y = {norm(l["title"]) for l in d["lines"]}, _titles(b)
    return len(x & y) / len(x | y) if x and y else 0.0


def match_bills(draws: Sequence[Dict[str, Any]], bills: Sequence[Dict[str, Any]]) -> List[Optional[Dict[str, Any]]]:
    """The Buildertrend bill(s) each draw became: {"bills": [...], "diff": billed less drawn}, or None.

    In the order they were drawn, oldest bill first. The amount must agree to the cent (or to a dollar with
    the same lines); then several bills of the same few days adding up to the draw; last, one bill with mostly
    the same lines at another amount, whose difference is then reported."""
    pool = sorted([b for b in bills if not b.get("holdback") and (b.get("amount") or 0) > 0], key=lambda b: (b.get("created") or SINCE, b["bill_id"]))
    out: List[Optional[Dict[str, Any]]] = [None] * len(draws)
    used: set = set()

    def take(i: int, bs: Sequence[Dict[str, Any]]) -> None:
        used.update(b["bill_id"] for b in bs)
        out[i] = {"bills": list(bs), "diff": round(sum(b["amount"] for b in bs) - draws[i]["contractor"], 2)}

    free = lambda: [b for b in pool if b["bill_id"] not in used]
    for i, d in enumerate(draws):                                                # 1. one bill, the same amount
        same = [b for b in free() if abs(b["amount"] - d["contractor"]) <= CENT or (abs(b["amount"] - d["contractor"]) <= 1 and _overlap(d, b) > 0)]
        if same:
            best = max(_overlap(d, b) > 0 for b in same)
            take(i, [next(b for b in same if (_overlap(d, b) > 0) == best)])
    for i, d in enumerate(draws):                                                # 2. two to four bills of the same days
        if out[i] is None and d["contractor"] > 0:
            f = [b for b in free() if b["amount"] < d["contractor"]][:14]
            for k in (2, 3, 4):
                hit = next((c for c in combinations(f, k) if abs(sum(b["amount"] for b in c) - d["contractor"]) <= CENT
                            and (c[-1].get("created") or SINCE) - (c[0].get("created") or SINCE) <= timedelta(days=10)), None)
                if hit:
                    take(i, hit)
                    break
    for i, d in enumerate(draws):                                                # 3. the same lines at another amount
        if out[i] is None:
            near = [b for b in free() if _overlap(d, b) >= 0.6]
            if near:
                take(i, [max(near, key=lambda b: (_overlap(d, b), -abs(b["amount"] - d["contractor"])))])
    return out


def plain_bill(title: Any) -> str:
    """A bill's name without Buildertrend's numbering: "PO-0012 - Basement mold remediation-2" -> "Basement mold remediation"."""
    t = re.sub(r"^PO-[\w-]*\d+\s*-\s*", "", re.sub(r"\s+", " ", str(title or "")).strip())
    return nice(re.sub(r"\s*-\s*\d+$", "", re.sub(r"\s*\((?:contractor|hold[\s-]?back)\)\s*$", "", t, flags=re.I))) or "a bill"


def bill_word(b: Dict[str, Any], paid_on: Optional[date] = None) -> str:
    if b.get("status") == PAID or paid_on:
        on = _wall_day(b.get("date_paid")) or paid_on          # Buildertrend's own date first, then the day it was ticked paid here
        return f"paid on {longday(on)}" if on else "paid"
    if b.get("in_review"):
        return "waiting for approval"
    return "approved but not paid yet" if b.get("status") == READY else str(b.get("status") or "").lower()


def against_proposal(sheet: Dict[str, Any], estimate: Optional[Dict[str, Any]], orders: Sequence[Dict[str, Any]]) -> Dict[str, List[Dict[str, Any]]]:
    """The sheet's lines against the proposal and the approved change orders: what is missing, what is
    higher than the proposal, which change orders carry another amount, and what is on neither."""
    out: Dict[str, List[Dict[str, Any]]] = {"missing": [], "higher": [], "order_amount": [], "unknown": []}
    props = [l for g in (estimate or {}).get("groups") or [] for l in g.get("lines") or []]
    if not props:
        return out
    key = lambda t: norm(t)
    want: Dict[str, List[Any]] = {}
    for l in props:
        w = want.setdefault(key(l.get("title") or l.get("cost_code")), [l.get("title") or l.get("cost_code"), 0.0])
        w[1] += l.get("builder_cost") or 0.0
    have: Dict[str, List[Any]] = {}
    for l in sheet["lines"]:
        h = have.setdefault(key(l["title"]), [l["title"], 0.0, []])
        h[1] += l["cost"]
        h[2].append(l)
    by_number: Dict[int, Dict[str, Any]] = {}
    for c in orders:
        m = re.search(r"(\d{1,4})$", str(c.get("number") or ""))
        if m:
            by_number[int(m.group(1))] = c
    found: Dict[int, float] = {}
    for k, (title, cost, ls) in have.items():
        if k in want and not any(re.search(r"\bco\s*-?\s*0*\d+\b", f"{l['title']} {l['group']}", re.I) for l in ls):
            if cost > want[k][1] + 1:
                # the same name used for a change order of that exact amount is not a raised line
                extra = cost - want[k][1]
                if not any(abs((c.get("builder_cost") or 0) - extra) <= 1 for c in orders):
                    out["higher"].append({"title": title, "sheet": round(cost, 2), "proposal": round(want[k][1], 2)})
            continue
        for l in ls:
            if l["cost"] <= 1:
                continue
            m = re.search(r"\bco\s*-?\s*0*(\d+)\b", f"{l['title']} {l['group']}", re.I)
            if m and int(m.group(1)) in by_number:
                found[int(m.group(1))] = found.get(int(m.group(1)), 0.0) + l["cost"]
                continue
            amounts = [c.get("builder_cost") or 0 for c in orders] + [p.get("builder_cost") or 0 for c in orders for p in c.get("po_lines") or []]
            if any(abs(a - l["cost"]) <= 1 for a in amounts):
                continue
            words = set(norm(l["title"]).split()) - {"and", "of", "the", "new", "co"}
            named = [c for c in orders if len(words & set(norm(c.get("title")).split())) >= 2]
            if named:
                c = named[0]
                out["order_amount"].append({"number": str(c.get("number")), "title": l["title"], "sheet": l["cost"], "approved": round(c.get("builder_cost") or 0, 2)})
            else:
                out["unknown"].append({"title": l["title"], "sheet": l["cost"]})
    for n, cost in found.items():
        c = by_number[n]
        if abs(cost - (c.get("builder_cost") or 0)) > 1:
            out["order_amount"].append({"number": f"CO-{n:04d}", "title": c.get("title") or "", "sheet": round(cost, 2), "approved": round(c.get("builder_cost") or 0, 2)})
    for k, (title, cost) in want.items():
        if cost > 1 and k not in have:
            out["missing"].append({"title": title, "proposal": round(cost, 2)})
    for u in list(out["unknown"]):                 # the same amount under another name (Durham: "Contractual Costs / Contingency")
        twin = next((m for m in out["missing"] if abs(m["proposal"] - u["sheet"]) <= 1), None)
        if twin:
            out["missing"].remove(twin)
            out["unknown"].remove(u)
    out["missing"].sort(key=lambda x: -x["proposal"])
    return out


def last_plan(sheet: Dict[str, Any], before: Dict[str, Any]) -> List[Dict[str, Any]]:
    """What the sheet before projected, line by line, and how much of it this sheet shows as drawn since; then
    the lines drawn since that were not in that plan (planned 0). ``before``/``after``: the share of the line
    drawn before the plan, and what the plan (or, for a line not planned, the draw) took it to (2026-12-14)."""
    key = lambda l: (norm(l["title"]), norm(l["desc"])[:80])
    now: Dict[Any, Dict[str, Any]] = {}
    for l in sheet["lines"]:
        x = now.setdefault(key(l), {"title": l["title"], "name": l["name"], "drawn": 0.0, "cost": 0.0})
        x["drawn"] += l["drawn"]
        x["cost"] += l["cost"]
    rows: Dict[Any, Dict[str, Any]] = {}
    for l in before["lines"]:
        x = rows.setdefault(key(l), {"title": l["title"], "name": l["name"], "planned": 0.0, "had": 0.0, "cost": 0.0})
        x["planned"] += l["planned"]
        x["had"] += l["drawn"]
        x["cost"] += l["cost"]
    out, late = [], []
    for k, x in rows.items():
        since = round(max(0.0, (now.get(k) or {}).get("drawn", x["had"]) - x["had"]), 2)
        if x["planned"] > 0.005:
            out.append({"title": x["title"], "name": x["name"], "planned": round(x["planned"], 2), "drawn": since,
                        "before": pct(x["had"], x["cost"]), "after": pct(x["had"] + x["planned"], x["cost"])})
        elif since > 0.005:
            c = (now.get(k) or {}).get("cost") or x["cost"]
            late.append({"title": x["title"], "name": x["name"], "planned": 0.0, "drawn": since, "before": pct(x["had"], c), "after": pct(x["had"] + since, c)})
    for k, x in now.items():                    # a line that is new on this sheet and already drawn
        if k not in rows and x["drawn"] > 0.005:
            late.append({"title": x["title"], "name": x["name"], "planned": 0.0, "drawn": round(x["drawn"], 2), "before": 0, "after": pct(x["drawn"], x["cost"])})
    return out + late if out else []


#: What became of a line of Kelly's plan for a week that is over: read from the site (the model's "seen") and the sheet.
OUTCOMES = ["done", "logged", "partly", "paid_not_seen", "not_done", "not_checked", "unplanned"]


def outcome(planned: float, drawn: float, seen: str) -> str:
    if planned <= 0.005:
        return "unplanned"
    if seen == "shown":
        return "done"
    if seen in ("logged", "partly"):
        return seen
    if seen == "not_shown":
        return "paid_not_seen" if drawn > 0.005 else "not_done"
    return "not_checked"


def plan_check(rep: Optional[Dict[str, Any]], today: date) -> List[Dict[str, Any]]:
    """For each current sheet: the last plan of Kelly's for a week that is over, against what was drawn and what
    the site shows (admin, 2026-12-14: "tell what Kelly told for the previous week in his planned week target and
    do they achieve that or not"). The newest sheet's own plan when its week is over and no sheet came since;
    otherwise the plan of the sheet before it. Lines drawn since that were not in the plan come last."""
    out = []
    for s in (rep or {}).get("sheets") or []:
        p, lp = s.get("planned"), s.get("last_plan")
        if p and date.fromisoformat(p["week"]) + timedelta(days=7) <= today:
            done = bool(p.get("billed"))
            rows = [{"key": l["key"], "title": l["title"], "planned": round(l["contractor"] + l["held"], 2), "drawn": round(l["contractor"] + l["held"], 2) if done else 0.0,
                     "before": l["before"], "after": l["after"], "seen": l.get("seen") or "not_checked", "why": l.get("why") or ""} for l in p["lines"]]
            src = {"sent": s["sent"], "week": p["week"], "since": None}
        elif lp and lp.get("lines"):
            rows = [{k: l.get(k) for k in ("key", "title", "planned", "drawn", "before", "after")} | {"seen": l.get("seen") or "not_checked", "why": l.get("why") or ""} for l in lp["lines"]]
            src = {"sent": lp["sent"], "week": lp.get("week"), "since": s["sent"]}
        else:
            continue
        for x in rows:
            x["result"] = outcome(x["planned"], x["drawn"], x["seen"])
        planned = [x for x in rows if x["planned"] > 0.005]
        out.append({**src, "contractor": s.get("contractor") or "", "lines": rows, "planned": len(planned), "done": sum(1 for x in planned if x["result"] == "done"),
                    "planned_amount": round(sum(x["planned"] for x in planned), 2), "drawn_amount": round(sum(x["drawn"] for x in rows), 2)})
    return out


# ---------------------------------------------------------------- the emails
def kellys_note(body: str) -> str:
    """The line or two written above Kelly's name: "Hardwoods and basement work to begin in earnest next week."
    Empty when there is none, or when the email is a discussion rather than a covering note."""
    keep = []
    for line in (body or "").splitlines():
        s = line.strip()
        if re.match(r"(kelly|wes) stone|best regards|thank you|thanks|sincerely|\(?\d{3}\)?[\s-]\d{3}|\[cid|from:|sent:|get outlook", s, re.I):
            break
        if s and not re.match(r"(hi|hello|good (morning|afternoon))\b.{0,30}$", s, re.I):
            keep.append(s)
    note = " ".join(keep).strip()
    if not note or len(note) > 220 or re.fullmatch(r"(please )?see (the )?attached[^.]*\.?|here'?s the [^.]*\.?|updated[.… ]*|\.*", note, re.I):
        return ""
    return note


class DrawSheets:
    """The draw sheets of a property, as emailed."""

    def __init__(self, mongo: Any, *, fetch: Optional[Callable[[str], Optional[bytes]]] = None, keep: bool = True):
        self.mongo = mongo
        self.fetch = fetch or mongo.get_original
        self.keep = keep
        self.coll = mongo.db["draw_sheets"]

    def parsed(self, art: Dict[str, Any]) -> Dict[str, Any]:
        """{"sheets": [...]} or {"error": "..."}; kept by the file's sha256. A file whose bytes are not
        here is an error that is not kept, so it is tried again."""
        sha = art["sha256"]
        have = self.coll.find_one({"sha256": sha, "version": VERSION}, {"_id": 0}) if self.keep else None
        if have:
            return have
        data = self.fetch(sha)
        if not data:
            return {"sha256": sha, "error": "the file itself is not in the store"}
        doc: Dict[str, Any] = {"sha256": sha, "version": VERSION, "filename": art.get("filename"), "read_at": datetime.now(timezone.utc)}
        try:
            doc["sheets"] = read_workbook(data, art.get("filename") or "")
        except Unreadable as exc:
            doc["error"] = str(exc)
        except Exception as exc:
            logger.exception("draw sheet %s could not be read", art.get("filename"))
            doc["error"] = f"an unexpected layout ({type(exc).__name__})"
        if self.keep:
            self.coll.replace_one({"sha256": sha}, doc, upsert=True)
        return doc

    @staticmethod
    def names_it(pid: str, name: str, text: str) -> bool:
        """Does the file or its tab name this house? "Lane PL NE Draws.xlsx" for 4251 Lane Pl. A file put under the wrong property is not read as its draws."""
        said = set(norm(text).split())
        want = {w for w in norm(name).split() if w not in GENERIC and not w.isdigit()}
        want |= {w for w in pid.split("_") if w not in GENERIC and not w.isdigit()}
        return bool(want & said) or not want

    def of(self, pid: str, name: str, *, until: Optional[datetime] = None) -> Dict[str, List[Dict[str, Any]]]:
        """Every draw sheet emailed for the property, newest first; the files that could not be read; the files that name another house."""
        out: Dict[str, List[Dict[str, Any]]] = {"sheets": [], "unread": [], "elsewhere": []}
        when: Dict[str, Any] = {"$gte": SINCE}
        if until:
            when["$lte"] = until
        for a in self.mongo.db["artifacts"].find({"source_type": "attachment", "property_ids": pid, "filename": FILE, "date": when},
                                                 {"_id": 0, "sha256": 1, "filename": 1, "date": 1, "parent_email_shas": 1}).sort("date", -1):
            mail = self.mongo.db["artifacts"].find_one({"sha256": {"$in": a.get("parent_email_shas") or []}}, {"_id": 0, "body_clean": 1, "participants": 1, "subject": 1}) or {}
            sender = ((mail.get("participants") or {}).get("from") or [""])[0]
            base = {"sha256": a["sha256"], "filename": a.get("filename"), "sent": a.get("date"), "sender": sender, "note": kellys_note(mail.get("body_clean") or "") if "stone" in sender or "kelly" in sender or "wes" in sender else ""}
            got = self.parsed(a)
            if got.get("error"):
                out["unread"].append({**base, "error": got["error"]})
                continue
            for s in got["sheets"]:
                (out["sheets"] if self.names_it(pid, name, f"{a.get('filename')} {s['tab']}") else out["elsewhere"]).append({**base, **s})
        return out

    # ------------------------------------------------------------ the report
    def report(self, pid: str, name: str, *, today: Optional[datetime] = None, bt: Any = None) -> Dict[str, Any]:
        """What the weekly update shows of Kelly's draw report. ``state``: none (Kelly has sent none), unread, ok."""
        today = today or datetime.now(timezone.utc)
        et = eastern.to_et(today).date()
        got = self.of(pid, name, until=today)
        due = due_day(et)
        newest_unread = got["unread"][0] if got["unread"] else None
        out: Dict[str, Any] = {"state": "none", "due": due.isoformat() if due else None, "late": False, "sheets": [],
                               "elsewhere": [x["filename"] for x in got["elsewhere"][:3]], "unread": None}
        if not got["sheets"]:
            if newest_unread:
                out.update(state="unread", unread={k: newest_unread[k] for k in ("filename", "sent", "error", "sha256")})
            return out
        if newest_unread and newest_unread["sent"] > got["sheets"][0]["sent"]:
            out["unread"] = {k: newest_unread[k] for k in ("filename", "sent", "error", "sha256")}
        # the newest sheet of each contractor; a sheet with no contractor's name gives way to any newer one
        current: List[Dict[str, Any]] = []
        for s in got["sheets"]:
            same = [c for c in current if norm(c["contractor"]) == norm(s["contractor"]) or not s["contractor"] or not c["contractor"]]
            if not same:
                current.append(s)
        bills = list(bt.bills.find({"property_id": pid}, {"_id": 0, "raw": 0})) if bt else []
        tracked = {t["bill_id"]: _et_day(((t.get("steps") or {}).get("paid") or {}).get("at"))
                   for t in self.mongo.db["bill_tracking"].find({"bill_id": {"$in": [b["bill_id"] for b in bills]}}, {"_id": 0, "bill_id": 1, "steps.paid.at": 1})} if bills else {}
        estimate = bt.estimate_of(pid) if bt else None
        orders = bt.change_orders_of(pid) if bt else []
        out["state"] = "ok"
        for i, s in enumerate(current):
            earlier = [x for x in got["sheets"] if x["sent"] < s["sent"] and (norm(x["contractor"]) == norm(s["contractor"]) or not x["contractor"])]
            out["sheets"].append(self._view(i, s, earlier, bills, tracked, estimate, orders, et, whole=len(current) == 1))
        newest = max(_et_day(s["sent"]) for s in current)
        open_work = any(v["left"] > 1 and not (v["planned"] and v["planned"]["billed"] and v["left"] - v["planned"]["amount"] <= 1) for v in out["sheets"])
        out["late"] = bool(due and open_work and newest < due - timedelta(days=2))      # sent on the Monday or Tuesday before is on time
        return out

    def _view(self, i: int, s: Dict[str, Any], earlier: List[Dict[str, Any]], bills, tracked, estimate, orders, today: date, *, whole: bool) -> Dict[str, Any]:
        sent = _et_day(s["sent"])
        draws, plan = s["draws"], s["planned"]
        matched = match_bills(draws + plan, bills)
        # a projection can only have become a bill entered on or after the day it was sent
        for j in range(len(draws), len(draws) + len(plan)):
            if matched[j] and any((_wall_day(b.get("created")) or sent) < sent - timedelta(days=1) for b in matched[j]["bills"]):
                matched[j] = None
        tell = lambda m: None if not m else {"diff": m["diff"], "bills": [
            {"number": b.get("number"), "title": re.sub(r"\s+", " ", b.get("title") or "").strip(), "amount": b.get("amount"),
             "status": bill_word(b, tracked.get(b["bill_id"])), "on": (_wall_day(b.get("created")) or sent).isoformat()} for b in m["bills"]]}
        drawn = round(sum(d["amount"] for d in draws), 2)
        held = round(sum(d["held"] for d in draws), 2)
        checks: List[Dict[str, str]] = []
        say = lambda level, text, refs=(): checks.append({"level": level, "text": text, "refs": [str(r) for r in refs if r]})
        for x in s["issues"]:
            say("fix", x["text"])

        # ---- the latest draw: the last block, with the blocks billed within a day of it (work and materials are separate blocks of one request)
        this = None
        def called(x: Dict[str, Any]) -> str:            # "CO - 0003" says nothing; the approved change order has the name
            m = re.fullmatch(r"\s*co\s*-?\s*0*(\d+)\s*", x["title"], re.I)
            c = next((c for c in orders if m and re.search(rf"(?:^|\D)0*{m.group(1)}$", str(c.get("number") or ""))), None)
            return f"Change order: {short(nice(c.get('title') or ''), 60)}" if c else x["name"]
        row = lambda key, x: {"key": key, "title": called(x), **{f: x[f] for f in ("before", "after", "contractor", "held", "note")}}
        born = lambda m: max(b.get("created") or SINCE for b in m["bills"]) if m else None
        take = [len(draws) - 1] if draws else []
        while take and take[0] > 0 and matched[take[0]] and matched[take[0] - 1] and abs(born(matched[take[0]]) - born(matched[take[0] - 1])) <= timedelta(days=1, hours=12):
            take.insert(0, take[0] - 1)
        if take:
            ds, ms = [draws[j] for j in take], [matched[j] for j in take]
            kinds = {d["kind"] for d in ds}
            this = {"n": len(draws), "contractor": round(sum(d["contractor"] for d in ds), 2), "held": round(sum(d["held"] for d in ds), 2),
                    "amount": round(sum(d["amount"] for d in ds), 2), "kind": ds[0]["kind"] if len(kinds) == 1 else "work",
                    "billed": tell({"diff": round(sum(m["diff"] for m in ms), 2), "bills": [b for m in ms for b in m["bills"]]}) if all(ms) else None,
                    "lines": [row(f"s{i}d{k}", x) for k, x in enumerate([x for d in ds for x in d["lines"]], 1)]}
            for d, m in zip(ds, ms):
                if not m and bills:
                    say("fix", f"The last draw on the sheet pays the contractor {usd(d['contractor'])}, and no bill for that amount was found in Buildertrend.")
                elif m and abs(m["diff"]) > 1:
                    b = m["bills"][0]
                    off = [x for x in d["lines"] if norm(x["title"]) not in _titles(b)] if len(m["bills"]) == 1 else []
                    later = next((o for o in bills if off and o["bill_id"] != b["bill_id"] and not o.get("holdback") and (o.get("created") or SINCE) >= (b.get("created") or SINCE)
                                  and all(any(norm(l.get("title")) == norm(x["title"]) and abs((l.get("amount") or 0) - x["contractor"]) <= 1 for l in o.get("line_items") or []) for x in off)), None)
                    extra = f" {', '.join(nice(x['title']) for x in off[:3])} {'is' if len(off) == 1 else 'are'} not on that bill" + (", and came on a later one." if later else ".") if off else ""
                    say("note" if later else "fix", f"The last draw is {usd(d['contractor'])} on the sheet, but its bill in Buildertrend is {usd(d['contractor'] + m['diff'])}.{extra}",
                        [b.get("number"), (later or {}).get("number")])
                if d["held"] > 1 and m and abs(m["diff"]) <= 1 and not any(h.get("holdback") and abs((h.get("amount") or 0) - d["held"]) <= 1 for h in bills):
                    say("fix", f"The {usd(d['held'])} held back on the last draw has no hold-back bill in Buildertrend.")
        for d, m in list(zip(draws, matched))[:take[0] if take else 0]:
            if not m and bills:
                what = " and ".join(dict.fromkeys(f"{nice(x['title'])}{' (' + x['note'] + ')' if x['note'] else ''}" for x in d["lines"][:2]))
                say("fix", f"An earlier draw of {usd(d['contractor'])} for {short(what, 110)} has no bill in Buildertrend.")
        planned = None
        if plan:
            lines = [x for d in plan for x in d["lines"]]
            ms = [m for m in matched[len(draws):] if m]
            whole_plan = len(ms) == len(plan)
            planned = {"week": monday_after(sent).isoformat(), "contractor": round(sum(d["contractor"] for d in plan), 2), "held": round(sum(d["held"] for d in plan), 2),
                       "amount": round(sum(d["amount"] for d in plan), 2), "kind": plan[-1]["kind"],
                       "billed": tell({"diff": round(sum(m["diff"] for m in ms), 2), "bills": [b for m in ms for b in m["bills"]]}) if whole_plan else None,
                       "lines": [row(f"s{i}p{k}", x) for k, x in enumerate(lines, 1)]}
        for d, what in ((draws[-1] if draws else None, "last draw"), (plan[-1] if plan else None, "projected draw")):
            bare = [x for x in (d or {}).get("lines", []) if x["contractor"] > 1 and abs(x["held"]) < 0.005] if d and d["kind"] == "work" else []
            if bare:
                say("note", f"The usual 10% was not held back on {usd(sum(x['contractor'] for x in bare))} of the {what} ({', '.join(nice(x['title']) for x in bare[:3])}).")

        # ---- against the proposal and the approved change orders
        v = against_proposal(s, estimate, orders)
        for x in v["order_amount"][:2]:
            say("fix", f"The change order \"{short(nice(x['title']), 60)}\" is {usd(x['sheet'])} on the sheet, but {usd(x['approved'])} was approved in Buildertrend.", [x["number"]])
        for x in v["unknown"][:2]:
            say("fix", f"{nice(x['title'])} ({usd(x['sheet'])}) is on the sheet, but it is not in the proposal or in an approved change order.")
        for x in v["higher"][:2]:
            say("fix", f"{nice(x['title'])} is {usd(x['sheet'])} on the sheet, but {usd(x['proposal'])} in the proposal.")

        # ---- what Buildertrend shows that the sheet does not
        used = {b["bill_id"] for m in matched if m for b in m["bills"]}
        po = lambda b: {str(p)[:7] for p in b.get("purchase_orders") or []}
        ours = {p for m in matched if m for b in m["bills"] for p in po(b)}
        rest = [b for b in bills if not b.get("holdback") and b["bill_id"] not in used and (b.get("amount") or 0) > 0]
        since = [b for b in rest if (_wall_day(b.get("created")) or sent) > sent and (not ours or po(b) & ours)]
        outside: Dict[str, float] = {}
        for b in rest:
            if ours and po(b) and not (po(b) & ours):
                label = re.sub(r"^PO-\d+\s*-?\s*", "", str((b.get("purchase_orders") or [""])[0])).strip() or str(b.get("title"))
                outside[label] = outside.get(label, 0.0) + (b.get("amount") or 0)
        if since:
            named = ", ".join(f"{plain_bill(b.get('title'))} ({usd(b.get('amount'))})" for b in since[:3])
            say("note", f"Billed since this sheet was sent, and not on it: {named}" + (f" and {len(since) - 3} more bills." if len(since) > 3 else "."), [b.get("number") for b in since])
        if v["missing"]:
            gone = sum(x["proposal"] for x in v["missing"])
            say("note", f"The proposal has {usd(gone)} of work that is not on this sheet: {', '.join(nice(x['title']) for x in v['missing'][:4])}" + (f" and {len(v['missing']) - 4} more lines." if len(v["missing"]) > 4 else ".")
                + (" Some of it is billed under other orders." if outside or not whole else ""))

        # ---- what was changed on the sheet itself since the one before: a past draw, or the lines' cost
        before = next((e for e in earlier if (s["sent"] - e["sent"]) > timedelta(hours=12)), None)
        if before:
            on = longday(_et_day(before["sent"]))
            moved = [(n, a["contractor"], b["contractor"]) for n, (a, b) in enumerate(zip(before["draws"], draws), 1) if abs(a["contractor"] - b["contractor"]) > 1]
            for n, was, is_now in moved[:2]:
                say("note", f"Draw {n} was {usd(was)} on the sheet of {on} and is {usd(is_now)} on this one.")
            if abs(before["cost"] - s["cost"]) > 1:
                had = {norm(l["title"]) for l in before["lines"]}
                new = [l["title"] for l in s["lines"] if norm(l["title"]) not in had and l["cost"] > 1]
                say("note", f"The sheet's total has gone from {usd(before['cost'])} to {usd(s['cost'])} since the sheet of {on}." + (f" {', '.join(nice(x) for x in new[:3])} {'was' if len(new) == 1 else 'were'} added." if new else ""))

        # ---- what Kelly wrote with it; a sheet sent again a day later often says the useful thing in the first email
        notes: List[Dict[str, str]] = []
        for x in [s] + [e for e in earlier if s["sent"] - e["sent"] <= timedelta(days=4)]:
            if x["note"] and x["note"] not in {n["text"] for n in notes}:
                notes.append({"on": _et_day(x["sent"]).isoformat(), "text": x["note"]})
        prev = next((e for e in earlier if any(l["planned"] > 0.005 for l in e["lines"]) and timedelta(days=3) < s["sent"] - e["sent"] <= timedelta(days=21)), None)
        result = [{**{k: v for k, v in x.items() if k != "name"}, "key": f"s{i}q{k}", "title": called(x)} for k, x in enumerate(last_plan(s, prev) if prev else [], 1)]
        return {
            "sha256": s["sha256"], "filename": s["filename"], "sent": s["sent"], "sender": s["sender"], "notes": notes, "contractor": s["contractor"], "tab": s["tab"],
            "cost": s["cost"], "drawn": drawn, "to_contractor": round(drawn - held, 2), "held": held, "percent": pct(drawn, s["cost"]), "left": round(s["cost"] - drawn, 2),
            "draws": len(draws), "tied": sum(1 for m in matched[:len(draws)] if m and abs(m["diff"]) <= 1),
            "this": this, "planned": planned, "last_plan": {"sent": prev["sent"], "week": monday_after(_et_day(prev["sent"])).isoformat(), "lines": result} if result else None,
            "outside": [{"title": k, "amount": round(a, 2)} for k, a in sorted(outside.items(), key=lambda x: -x[1])],
            "checks": sorted(checks, key=lambda c: c["level"] != "fix"),
            "lines": [{"title": l["name"], "group": l["group"], "cost": l["cost"], "drawn": l["drawn"], "planned": l["planned"], "left": l["left"]} for l in s["lines"] if abs(l["cost"]) > 0.005 or abs(l["drawn"]) > 0.005],
        }


# ---------------------------------------------------------------- for the model
def _span(x: Dict[str, Any]) -> str:
    return f"{x['before'] if x['before'] is not None else '?'}% -> {x['after'] if x['after'] is not None else '?'}% of the line"


def render(rep: Optional[Dict[str, Any]]) -> str:
    """The report as plain text, for the weekly update's record."""
    if not rep:
        return "KELLY'S DRAW REPORT (Excel): it could not be read this time; say nothing about it."
    out = ["KELLY'S DRAW REPORT (the Excel sheet Kelly emails; every figure below was worked out from its cells and is exact):"]
    if rep["state"] == "none":
        return out[0] + "\n(Kelly has not sent one for this job)"
    if rep.get("late"):
        out.append(f"This week's sheet, due Wednesday {day(date.fromisoformat(rep['due']))}, has NOT arrived. What follows is the last one Kelly sent.")
    if rep.get("unread"):
        u = rep["unread"]
        out.append(f"A file Kelly sent, {u['filename']} ({day(_et_day(u['sent']))}), could not be read: {u['error']}.")
    for s in rep["sheets"]:
        out += ["", f"SHEET of {day(_et_day(s['sent']))}{' · contractor ' + s['contractor'] if s['contractor'] else ''}: {usd(s['drawn'])} drawn of {usd(s['cost'])} ({s['percent']}%), of which {usd(s['held'])} held back."]
        out += [f"Kelly wrote on {day(date.fromisoformat(n['on']))}: \"{n['text']}\"" for n in s["notes"]]
        t = s["this"]
        if t:
            b = t["billed"]
            out.append(f"THE LAST DRAW: {usd(t['contractor'])} to the contractor, {usd(t['held'])} held back"
                       + (f"; bill {', '.join(str(x['number']) + ' ' + x['status'] for x in b['bills'])}" if b else "") + (" (materials)" if t["kind"] == "materials" else ""))
            out += [f"- [{x['key']}] {x['title']}: {_span(x)}, {usd(x['contractor'])}{' · note: ' + x['note'] if x['note'] else ''}" for x in t["lines"]]
        p = s["planned"]
        if p:
            out.append(f"WHAT KELLY PROJECTS FOR THE WEEK OF {day(date.fromisoformat(p['week']))}: {usd(p['contractor'])} to the contractor, {usd(p['held'])} held back"
                       + (f"; already billed as {', '.join(str(x['number']) + ' (' + x['status'] + ')' for x in p['billed']['bills'])}" if p["billed"] else ""))
            out += [f"- [{x['key']}] {x['title']}: {_span(x)}, {usd(x['contractor'])}{' · note: ' + x['note'] if x['note'] else ''}" for x in p["lines"]]
        else:
            out.append("KELLY PROJECTS NOTHING for the following week on this sheet.")
        if s["last_plan"]:
            lp = s["last_plan"]
            out.append(f"KELLY'S PLAN ON THE SHEET BEFORE ({day(_et_day(lp['sent']))}), FOR THE WEEK OF {day(date.fromisoformat(lp['week']))}, and what has been drawn since"
                       " (amounts include the hold-back; a line with no plan was drawn without being planned):")
            out += [f"- [{x['key']}] {x['title']}: " + (f"planned {usd(x['planned'])} ({x['before']}% -> {x['after']}% of the line), drawn since {usd(x['drawn'])}" if x["planned"] > 0.005
                    else f"NOT IN THE PLAN, drawn since {usd(x['drawn'])} ({x['before']}% -> {x['after']}% of the line)") for x in lp["lines"][:16]]
        if s["outside"]:
            out.append("Billed on other orders, not part of this sheet: " + "; ".join(f"{x['title']} {usd(x['amount'])}" for x in s["outside"][:8]))
        if s["checks"]:
            out.append("CHECKS the system made on the sheet:")
            out += [f"- {c['text']}" + (f" [{', '.join(c['refs'][:4])}]" if c.get("refs") else "") for c in s["checks"]]
    return "\n".join(out)


_MON = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()


def grounded(note: str, record: str) -> bool:
    """Every sum of money and every date in the model's note is in the record it was given."""
    flat = record.replace(",", "")
    for m in re.findall(r"\$\s?([\d,]+(?:\.\d+)?)", note):
        if not re.search(r"(?<![\d.])" + re.escape(m.replace(",", "")) + r"(?!\d)", flat):
            return False
    for d, mon in re.findall(r"\b(\d{1,2}) (Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)", note):
        iso = rf"-{_MON.index(mon) + 1:02d}-{int(d):02d}\b"
        if not re.search(rf"\b0?{int(d)} {mon}", record) and not re.search(iso, record):
            return False
    return True


def judged(rep: Optional[Dict[str, Any]], said: Sequence[Dict[str, Any]], record: str) -> Optional[Dict[str, Any]]:
    """Put the model's reading of each drawn and projected line beside it. A line it did not answer, or a note
    with a sum or a date that is not in the record, is marked as not checked rather than shown as fact."""
    by = {x.get("key"): x for x in said or []}
    for s in (rep or {}).get("sheets") or []:
        for part in (s["this"], s["planned"], s.get("last_plan")):
            for l in (part or {}).get("lines") or []:
                a = by.get(l["key"])
                ok = bool(a) and a.get("seen") in SEEN and grounded(a.get("note") or "", record)
                l["seen"], l["why"] = (a["seen"], (a.get("note") or "").strip()[:160]) if ok else ("not_checked", "")
    return rep
