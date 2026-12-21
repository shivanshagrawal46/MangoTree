"""The weekly update as a PDF, emailed on the day it is written, Thursday since 2026-12-10 (admin, 2026-12-07: "send the pdf now and make it automatic").

When the weekly run has written the weekly update (``weekly.Weekly.write_all``), the same pages are printed
as one PDF — a cover table, then one Letter-landscape page per property with its photos — and emailed from
Rakesh Sir's mailbox to Rakesh Sir, Manjunath Sir, JP Sir and Shivansh. It is the layout sent by hand on
1 and 7 December 2026. The PDF is printed by headless Chromium (Playwright) in a separate process, so the
scheduler never holds a browser. Each week is emailed once (outbox kind ``weekly_pdf``, ref = the week).

    python -m mangotree.brain.weeklypdf build out.pdf     # this week's PDF, nothing sent
    python -m mangotree.brain.weeklypdf send              # email this week's PDF (once per week)
"""
from __future__ import annotations

import base64
import html as _html
import io
import os
import subprocess
import sys
import tempfile
from datetime import datetime, timedelta
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from mangotree.core import eastern
from mangotree.core.logging import logger
from mangotree.storage.mongo import Mongo

KIND = "weekly_pdf"
TO: List[Tuple[str, str]] = [("Rakesh Sir", "rakesh@mtreh.com"), ("Manjunath Sir", "manjunath@mtreh.com"),
                             ("JP Sir", "jp@mtreh.com"), ("Shivansh", "shivansh@mtreh.com")]
PAGE_URL = "https://app.mtreh.com/weekly"

STATUS = {"behind": ("Behind", "#c2410c"), "concerns": ("Concerns", "#b45309"), "at_risk": ("At risk", "#b45309"),
          "steady": ("Steady", "#15803d"), "on_track": ("On track", "#15803d"), "not_started": ("Not started", "#999"),
          "no_site_work": ("No site work", "#999")}
PERSON = {"rakesh": "Rakesh Sir", "jp": "JP Sir", "manjunath": "Manjunath Sir", "wes": "Wes", "kelly": "Kelly"}
MARK = {"late": ("Late", "#c2410c", "#fff1ea"), "today": ("Today", "#b45309", "#fff7e6"), "can_close": ("Can close", "#15803d", "#e9f7ee")}
PHASES = [("demolition", "Demo"), ("framing", "Framing"), ("rough_in", "Rough-in"), ("drywall", "Drywall"), ("finishes", "Finishes"),
          ("punch_list", "Punch list"), ("complete", "Done")]


def e(s: Any) -> str:
    return _html.escape("" if s is None else str(s))          # 0 is a figure: "0% → 100%"


def _dt(v: Any) -> Optional[datetime]:
    if isinstance(v, datetime):
        return v
    if v:
        try:
            return datetime.fromisoformat(str(v).replace(" ", "T"))
        except ValueError:
            return None
    return None


def day(v: Any) -> str:
    """A calendar day as stored (midnight UTC): never shifted to another zone."""
    d = _dt(v)
    return f"{d.day} {d:%B}" if d else ""


def updated_label(page: Dict[str, Any]) -> str:
    """"Monday 7 December 2026": the day the update was written, on the firm's clock."""
    w = eastern.to_et(_dt(page.get("written_at")) or datetime.now().astimezone())
    return f"{w:%A} {w.day} {w:%B %Y}"


def usd(v: Any) -> str:
    return f"${float(v or 0):,.2f}"


def _change(w: Optional[Dict[str, Any]]) -> str:
    """The change since last week: "▲ 15 pts", "no change", or nothing in the first week."""
    if not w or w.get("last_percent") is None:
        return ""
    d = (w.get("percent") or 0) - w["last_percent"]
    pts = "pt" if abs(d) == 1 else "pts"
    return f'<span class="up">▲ {d} {pts}</span>' if d > 0 else f'<span class="down">▼ {-d} {pts}</span>' if d < 0 else '<span class="flat">no change</span>'


def _gap(p: Dict[str, Any]) -> Optional[int]:
    """Paid ahead of work done (positive) or behind it, in points; None where the two cannot be set side by side."""
    w, m = p.get("work"), p.get("money")
    return m["percent"] - w["percent"] if w and m and m.get("comparable") else None


def _gap_tag(g: Optional[int]) -> str:
    if g is None:
        return '<span class="none">—</span>'
    return (f'<span class="tag red">paid +{g}</span>' if g >= 5 else f'<span class="tag green">work +{-g}</span>' if g <= -5 else '<span class="tag">level</span>')


def _site(p: Dict[str, Any]) -> str:
    s = p.get("site") or {}
    if s.get("logs"):
        span = f'from {day(p.get("week"))} to {day(p.get("through"))}' if p.get("through") else "this week"
        return f'{s["logs"]} daily log{"s" if s["logs"] != 1 else ""} and {s.get("photos", 0)} photos {span}'
    return f'No daily log since {day(s.get("last_log"))}' if s.get("last_log") else "No daily log yet"


def _progress(p: Dict[str, Any]) -> str:
    """Section 1: work done (last week marked) and paid on one scale, the verdict, and the lines that moved."""
    w, m = p.get("work") or None, p.get("money") or None
    wp = (w or {}).get("percent") or 0
    mark = f'<i style="left:{min(100, w["last_percent"])}%"></i>' if w and w.get("last_percent") is not None else ""
    stage = next((label for k, label in PHASES if k == p.get("phase")), "")
    lastw = f"last week {w['last_percent']}%" if w and w.get("last_percent") is not None else ""
    rows = (f'<div class="pr"><span class="lab">Work done</span><div class="bar"><div class="wk" style="width:{min(100, wp)}%"></div>{mark}</div>'
            f'<div class="nm"><b>{str(wp) + "%" if w else "—"}</b> {_change(w)}<div class="fn">{lastw}{" · stage: " + stage if stage else ""}</div></div></div>')
    if m and m.get("comparable"):
        held = max(0.0, min(100 - m["percent"], 100 * m["held"] / m["budget"]))
        extra = (f' · {usd(m["held"])} held back' if m.get("held") else "") + (f' · {usd(m["waiting"])} waiting' if m.get("waiting") else "")
        rows += (f'<div class="pr"><span class="lab">Paid</span><div class="bar"><div class="pd" style="width:{min(100, m["percent"])}%"></div>'
                 f'<div class="hb" style="left:{min(100, m["percent"])}%;width:{held}%"></div></div>'
                 f'<div class="nm"><b>{m["percent"]}%</b><div class="fn">{usd(m["paid"])} of {usd(m["budget"])}{extra}</div></div></div>')
        g = _gap(p)
        verdict = (f'<div class="vd red">Paid is <b>{g} points ahead</b> of the work done.</div>' if g >= 5 else
                   f'<div class="vd green">Work done is <b>{-g} points ahead</b> of the money paid.</div>' if g <= -5 else '<div class="vd">Paid and work done are level.</div>')
    else:
        rows += '<div class="pr"><span class="lab">Paid</span><div class="bar hatch"></div><div class="nm"><b>—</b><div class="fn">not comparable</div></div></div>'
        verdict = (f'<div class="vd">Most of this job\'s bills ({m["other_bills"]}, {usd(m["other_paid"])}) are not tied to a proposal line in Buildertrend, so what is paid cannot be set against the work.</div>'
                   if m else '<div class="vd">There is no money sheet to set against the work.</div>')
    lines = (w or {}).get("by_line") or []
    up = sorted([l for l in lines if l.get("last") is not None and l.get("percent") is not None and l["percent"] > l["last"]],
                key=lambda l: -(l["percent"] - l["last"]) * (l.get("price") or 0))[:5]
    down = [l for l in lines if l.get("last") is not None and l.get("percent") is not None and l["percent"] < l["last"]]
    if not w or w.get("last_percent") is None:
        moved = '<div class="none">The first week with figures line by line.</div>'
    elif not up and not down:
        moved = '<div class="none">No line moved this week.</div>'
    else:
        moved = "<table class='t'>" + "".join(f"<tr><td>{e(l['title'])}</td><td class='n'>{l['last']}% → <b>{l['percent']}%</b></td></tr>" for l in up) + "".join(
            f"<tr><td>{e(l['title'])}<div class='fn'>{e(l.get('reason'))}</div></td><td class='n red'>{l['last']}% → <b>{l['percent']}%</b></td></tr>" for l in down) + "</table>"
    return f'<div class="two"><div>{rows}{verdict}</div><div><h4>What moved since last week</h4>{moved}</div></div>'


RESULT = {"done": ("Done", "green"), "logged": ("Logged only", "amber"), "partly": ("Partly", "amber"), "paid_not_seen": ("Drawn, not seen", "red"),
          "not_done": ("Not done", "red"), "not_checked": ("Not checked", ""), "unplanned": ("Drawn, not planned", "amber")}
SEEN = {"shown": "in photos", "logged": "logged only", "partly": "partly seen", "not_shown": "not seen yet", "not_checked": "not checked"}


def _plan(p: Dict[str, Any]) -> str:
    """Section 2: Kelly's plan for the week that is over, against what was drawn and what the site shows."""
    plans = p.get("plan") or []
    if not plans:
        return ('<div class="none">Kelly has not sent a draw sheet for this job, so there is no plan to check.</div>' if (p.get("draw") or {}).get("state") in (None, "none")
                else '<div class="none">Kelly\'s sheets have no plan for a week that is already over.</div>')
    out = ""
    for c in plans:
        since = (f' Drawn since, on the sheet of {day(eastern.to_et(_dt(c["since"])))}: {usd(c["drawn_amount"])}.' if c.get("since")
                 else " No sheet has come since.")
        rows = "".join(
            f"<tr><td>{e(l['title'])}</td><td class='n'>{usd(l['planned']) if l['planned'] > 0 else '<span class=none>not planned</span>'}</td><td class='n'>{usd(l['drawn'])}</td>"
            f"<td>{e(l.get('why') or SEEN.get(l.get('seen'), ''))}</td><td class='n'><span class='tag {RESULT.get(l['result'], ('', ''))[1]}'>{RESULT.get(l['result'], (l['result'], ''))[0]}</span></td></tr>"
            for l in c["lines"][:10])
        out += (f'<p class="ld">Kelly\'s sheet of {day(eastern.to_et(_dt(c["sent"])))} planned {c["planned"]} line{"s" if c["planned"] != 1 else ""} ({usd(c["planned_amount"])}) '
                f'for the week of {day(c.get("week"))}: <b>{c["done"]} of {c["planned"]} done as planned</b>.{since}</p>'
                f'<table class="t"><tr><th>Line</th><th class="n">Kelly planned</th><th class="n">Drawn since</th><th>What the site shows</th><th class="n">Result</th></tr>{rows}</table>')
    return out


def _next(p: Dict[str, Any]) -> str:
    """Section 3: what Kelly plans to draw next."""
    d = p.get("draw") or {}
    if d.get("state") not in ("ok",):
        return '<div class="none">No draw sheet for this job.</div>' if d.get("state") in (None, "none") else '<div class="none">Kelly\'s sheet could not be read.</div>'
    out = ""
    for s in d.get("sheets") or []:
        late = f' <span class="tag amber">this week\'s sheet, due {day(d.get("due"))}, has not come</span>' if d.get("late") else ""
        head = f'Kelly\'s sheet of {day(eastern.to_et(_dt(s.get("sent"))))}: {s.get("percent")}% drawn ({usd(s.get("drawn"))} of {usd(s.get("cost"))}).{late}'
        pl = s.get("planned")
        if not pl:
            out += f'<p class="ld">{head} It plans no draw for the following week.</p>'
            continue
        ls = pl.get("lines") or []
        rows = "".join(f"<tr><td>{e(l['title'])}</td><td class='n'>{e(l.get('before'))}% → {e(l.get('after'))}%</td><td class='n'>{usd((l.get('contractor') or 0) + (l.get('held') or 0))}</td>"
                       f"<td>{SEEN.get(l.get('seen') or 'not_checked', '')}</td></tr>" for l in ls[:8])
        more = f"<tr><td colspan='4' class='none'>and {len(ls) - 8} more lines</td></tr>" if len(ls) > 8 else ""
        out += (f'<p class="ld">{head} For the week of {day(pl.get("week"))}: <b>{usd(pl.get("amount"))}</b>.</p>'
                f'<table class="t"><tr><th>Line</th><th class="n">Of the line</th><th class="n">Amount</th><th>Site so far</th></tr>{rows}{more}</table>')
    return out


def _sheet(p: Dict[str, Any], n: int, of: int, photos: Dict[str, str], updated: str) -> str:
    st, col = STATUS.get(p.get("status"), ("", "#999"))
    phs = "".join(f'<figure><img src="data:image/jpeg;base64,{photos[str(ph["photo_id"])]}"><figcaption>{e(ph.get("caption"))}'
                  f'{"" if day(ph.get("date")) in (ph.get("caption") or "") else " · " + day(ph.get("date"))}</figcaption></figure>'
                  for ph in p.get("photos") or [] if str(ph.get("photo_id")) in photos)
    if not p.get("photos") and (p.get("site") or {}).get("last_photo"):
        phs = f'<div class="none">No new photos since {day(p["site"]["last_photo"])}.</div>'
    att = "".join(f"<li>{e(a)}</li>" for a in p.get("attention") or []) or '<li class="none">Nothing pressing.</li>'
    who = ""
    for w in p.get("who") or []:
        name = PERSON.get(w.get("person")) or w.get("other_name") or "Other"
        m = MARK.get(w.get("mark"))
        tag = f'<span class="tag" style="color:{m[1]};background:{m[2]}">{m[0]}</span>' if m else ""
        who += f'<tr><td class="wn">{e(name)}</td><td>{e(w.get("what"))}</td><td class="wt">{tag}</td></tr>'
    asks = ""
    for k, label in (("wes", "Wes"), ("kelly", "Kelly")):
        a = (p.get("asks") or {}).get(k)
        if a and a.get("questions"):
            asks += (f'<div class="ask"><div class="ah">To {label} · {len(a["questions"])} questions</div><ol>'
                     + "".join(f"<li>{e(q)}</li>" for q in a["questions"]) + "</ol></div>")
    asks = f'<div class="two">{asks}</div>' if asks else '<div class="none">No questions this week.</div>'
    sec = lambda n, t, body: f'<div class="sec"><h3><span>{n}</span>{t}</h3>{body}</div>'
    return f"""
<section class="sheet">
  <div class="top">
    <div><div class="kick">{n} of {of} · Update of {updated}</div>
      <h2>{e(p.get("name"))} <span class="st" style="color:{col}">● {st}</span></h2></div>
    <div class="fin"><div class="fl">Finish</div><div class="fv big">{e(p.get("finish"))}</div><div class="fn">{e(p.get("finish_note"))}</div></div>
  </div>
  <p class="where">{e(p.get("where"))} <span class="fn">{e(_site(p))}.</span></p>
  <div class="photos">{phs}</div>
  {sec(1, "Work done against paid", _progress(p))}
  {sec(2, "Last week: Kelly's plan, the draw and the site", _plan(p))}
  {sec(3, "Next week: Kelly's plan", _next(p))}
  {sec(4, "What needs doing", f'<div class="two"><div><h4>Needs attention</h4><ul class="att">{att}</ul></div><div><h4>Who does what</h4><table class="who">{who}</table></div></div>')}
  {sec(5, "Questions ready to send", asks)}
</section>"""


CSS = """
@page { size: letter landscape; margin: 0.42in 0.5in; }
* { box-sizing: border-box; }
body { margin: 0; font-family: Inter, "Segoe UI", Arial, sans-serif; color: #333; font-size: 10.5px; line-height: 1.4; }
.sheet, .draws { page-break-before: always; break-before: page; }
.brand { display: flex; align-items: center; gap: 8px; font-weight: 600; font-size: 12px; color: #1f6f5f; }
.brand i { display: inline-block; width: 18px; height: 18px; border-radius: 4px; background: #1f6f5f; color: #fff; font-style: normal; text-align: center; line-height: 18px; font-size: 11px; }
.cover h1 { font-size: 26px; margin: 18px 0 2px; color: #222; }
.cover .sub { color: #666; font-size: 12px; margin-bottom: 16px; }
.sum { width: 100%; border-collapse: collapse; }
.sum th { text-align: left; font-weight: 500; color: #999; font-size: 9.5px; text-transform: uppercase; letter-spacing: .04em; border-bottom: 1px solid #d6d6d6; padding: 6px 8px; }
.sum td { border-bottom: 1px solid #ebebeb; padding: 8px; vertical-align: top; }
.sum .pn { font-weight: 600; white-space: nowrap; }
.sum .s { white-space: nowrap; }
.sum .wb { white-space: nowrap; width: 150px; }
.sum .fa { color: #555; }
.sbar { display: inline-block; width: 90px; height: 6px; border-radius: 3px; background: #f1f1f1; overflow: hidden; vertical-align: middle; margin-right: 6px; }
.sbar div { height: 100%; background: #1f6f5f; border-radius: 3px; }
.fn { color: #999; font-size: 9.5px; }
.legend { margin-top: 14px; color: #888; font-size: 9.5px; }
.top { display: flex; justify-content: space-between; align-items: flex-start; gap: 20px; }
.kick { color: #999; font-size: 9.5px; }
h2 { font-size: 19px; margin: 2px 0 0; color: #222; }
h2 .st { font-size: 11px; font-weight: 500; margin-left: 6px; }
.fin { text-align: right; }
.fl { color: #888; font-size: 9.5px; }
.fv { font-weight: 600; }
.big { font-size: 15px; }
.where { font-size: 12.5px; margin: 8px 0 10px; max-width: 760px; color: #333; }
.work { max-width: 620px; margin-bottom: 10px; }
.wl { display: flex; align-items: baseline; gap: 7px; margin-bottom: 3px; }
.lab { color: #666; } .pct { font-size: 14px; font-weight: 700; } .note { color: #999; font-size: 9.5px; }
.bar { height: 7px; border-radius: 4px; background: #f1f1f1; overflow: hidden; }
.bar div { height: 100%; background: #1f6f5f; border-radius: 4px; }
.stages { display: flex; justify-content: space-between; margin-top: 2px; font-size: 9px; color: #bbb; }
.stages .past { color: #888; } .stages .cur { color: #222; font-weight: 700; }
.figs { display: grid; grid-template-columns: repeat(3, 1fr); gap: 20px; margin-bottom: 8px; } .figs .fv { font-weight: 500; }
.photos { display: flex; gap: 8px; margin-bottom: 10px; }
figure { margin: 0; width: 200px; }
figure img { width: 200px; height: 96px; object-fit: cover; border-radius: 3px; display: block; }
figcaption { color: #777; font-size: 9px; margin-top: 2px; }
.cols { display: grid; grid-template-columns: 1fr 1.25fr 1.15fr; gap: 18px; border-top: 1px solid #ebebeb; padding-top: 8px; }
h3 { font-size: 9.5px; text-transform: uppercase; letter-spacing: .05em; color: #888; font-weight: 600; margin: 0 0 5px; }
.att { margin: 0; padding-left: 13px; } .att li { margin-bottom: 4px; } .att li::marker { color: #b45309; }
.who { border-collapse: collapse; width: 100%; }
.who td { padding: 3px 4px 3px 0; vertical-align: top; border-bottom: 1px solid #f1f1f1; }
.who .wn { white-space: nowrap; color: #666; width: 1%; padding-right: 8px; }
.who .wt { text-align: right; width: 1%; }
.tag { font-size: 8.5px; font-weight: 600; padding: 1px 5px; border-radius: 3px; white-space: nowrap; }
.ask { margin-bottom: 6px; } .ah { font-weight: 600; margin-bottom: 2px; }
.ask ol { margin: 0; padding-left: 15px; } .ask li { margin-bottom: 2px; }
.none { color: #999; }
.sec { border-top: 1px solid #ebebeb; margin-top: 8px; padding-top: 6px; break-inside: avoid; page-break-inside: avoid; }
.sec h3 { text-transform: none; letter-spacing: 0; color: #222; font-size: 11px; margin-bottom: 5px; }
.sec h3 span { display: inline-block; width: 15px; height: 15px; border-radius: 50%; background: #f1f1f1; color: #666; text-align: center; line-height: 15px; font-size: 9px; margin-right: 6px; }
h4 { font-size: 9px; text-transform: uppercase; letter-spacing: .05em; color: #888; font-weight: 600; margin: 0 0 4px; }
.two { display: grid; grid-template-columns: 1fr 1fr; gap: 22px; }
.pr { display: grid; grid-template-columns: 60px 1fr 175px; gap: 10px; align-items: center; margin-bottom: 7px; }
.pr .bar { position: relative; height: 9px; overflow: visible; }
.pr .wk { position: absolute; top: 0; bottom: 0; left: 0; background: #1f6f5f; border-radius: 4px; }
.pr .pd { position: absolute; top: 0; bottom: 0; left: 0; background: #6b7280; border-radius: 4px; }
.pr .hb { position: absolute; top: 0; bottom: 0; background: #d1d1d1; }
.pr i { position: absolute; top: -3px; bottom: -3px; width: 2px; background: #222; }
.pr .nm b { font-size: 13px; }
.bar.hatch { background: repeating-linear-gradient(45deg, #f1f1f1, #f1f1f1 5px, #fff 5px, #fff 10px); }
.up { color: #15803d; font-weight: 700; } .down { color: #c2410c; font-weight: 700; } .flat { color: #999; }
.vd { padding: 5px 8px; border-radius: 4px; background: #f4f4f4; color: #555; }
.vd.red { background: #fff1ea; color: #c2410c; } .vd.green { background: #e9f7ee; color: #15803d; }
.t { width: 100%; border-collapse: collapse; } .t th { text-align: left; color: #999; font-weight: 500; font-size: 9px; border-bottom: 1px solid #d6d6d6; padding: 2px 6px 2px 0; }
.t td { padding: 2.5px 6px 2.5px 0; border-bottom: 1px solid #f1f1f1; vertical-align: top; } .t .n { text-align: right; white-space: nowrap; } .t .red { color: #c2410c; }
.ld { margin: 0 0 4px; }
.tag.red { color: #c2410c; background: #fff1ea; } .tag.green { color: #15803d; background: #e9f7ee; } .tag.amber { color: #b45309; background: #fff7e6; } .tag { background: #f1f1f1; color: #666; }
.dr { border-top: 1px solid #ebebeb; margin-top: 10px; padding-top: 7px; font-size: 9.5px; break-inside: avoid; page-break-inside: avoid; }
.dr h3 { text-transform: none; letter-spacing: 0; color: #555; }
.dg { display: grid; grid-template-columns: 1fr 1fr; gap: 18px; }
.dr table { width: 100%; border-collapse: collapse; } .dr td { padding: 1.5px 6px 1.5px 0; border-bottom: 1px solid #f4f4f4; vertical-align: top; }
.dr .n { text-align: right; white-space: nowrap; } .dr .s { white-space: nowrap; color: #777; width: 1%; }
.dr .fx { margin-top: 3px; color: #b45309; }
"""

#: One page per property where it fits: a page whose sentences run long is printed a little smaller, never below 80%;
#: past that it runs on to a second page, its sections never cut. 960 x 735 is what a landscape Letter page holds inside
#: the margins of ``@page`` above.
FIT = """<script>
function fit() {
  document.querySelectorAll(".sheet").forEach(function (s) {
    function set(z) { s.style.zoom = z; s.style.width = (960 / z) + "px"; s.dataset.fit = z + " " + Math.round(s.getBoundingClientRect().height); return s.getBoundingClientRect().height; }
    for (var z = 100; set(z / 100) > 720 && z > 80; z -= 2);
    if (set(z / 100) > 720) set(1);
  });
}
fit(); if (document.fonts && document.fonts.ready) document.fonts.ready.then(fit);
</script>"""

LEGEND = ("Work done: each proposal line judged from the contractor's logs and photos over the whole job, weighted by its price; a line keeps "
          "last week's figure unless a record shows a change, and a figure Manjunath Sir enters on the money sheet replaces the estimate for that line. "
          "Paid: bills paid against the proposal and the approved change orders, money held back shown apart. Kelly's plan done: the lines Kelly "
          "planned for the week that is over, shown done in the photos. A reading of the contractor's photos, not an "
          "inspection. Bills are approved by Manjunath Sir and paid by JP Sir once approved. The questions for Wes and Kelly are ready as "
          "emails in MangoTree → Weekly update; nothing is sent to them without Rakesh Sir's word.")


def build_html(page: Dict[str, Any], photos: Dict[str, str]) -> str:
    """The print page: a cover table of every property, then one page per property."""
    props = page.get("properties") or []
    updated = updated_label(page)
    rows = ""
    for p in props:
        st, col = STATUS.get(p.get("status"), ("", "#999"))
        first = (p.get("attention") or [""])[0]
        w, m, c = p.get("work") or None, p.get("money") or None, (p.get("plan") or [None])[0]
        work = (("" if w.get("last_percent") is None else f"{w['last_percent']}% → ") + f"<b>{w['percent']}%</b> {_change(w)}" if w else "—")
        planc = f"{c['done']} of {c['planned']}" if c else "—"
        rows += (f'<tr><td class="pn">{e(p.get("name"))}</td><td class="s"><span style="color:{col}">●</span> {st}</td><td class="wb">{work}</td>'
                 f'<td class="s">{str(m["percent"]) + "%" if m and m.get("comparable") else "—"}</td><td class="s">{_gap_tag(_gap(p))}</td>'
                 f'<td class="s">{planc}</td>'
                 f'<td>{e(p.get("finish"))}<div class="fn">{e(p.get("finish_note"))}</div></td><td class="fa">{e(first)}</td></tr>')
    sheets = "".join(_sheet(p, i + 1, len(props), photos, updated) for i, p in enumerate(props))
    return f"""<!doctype html><html><head><meta charset="utf-8"><title>Construction weekly update · {updated}</title>
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&display=swap">
<style>{CSS}</style></head><body>
<section class="cover">
  <div class="brand"><i>M</i> MangoTree · RKB Consulting Group</div>
  <h1>Construction weekly update</h1>
  <div class="sub"><b style="color:#333">Update of {updated}</b> · the week {day(page.get("week"))} – {day(page.get("week_end"))} · {len(props)} properties under construction</div>
  <table class="sum"><thead><tr><th>Property</th><th>Status</th><th>Work done (last week → now)</th><th>Paid</th><th>Paid vs work</th><th>Kelly's plan done</th><th>Finish</th><th>Most pressing</th></tr></thead><tbody>{rows}</tbody></table>
  <div class="legend">{e(LEGEND)}</div>
</section>
{sheets}
{FIT}
</body></html>"""


def render(html: str, *, timeout: int = 240) -> bytes:
    """Print the page to PDF with headless Chromium, in a separate process."""
    with tempfile.TemporaryDirectory() as d:
        src, out = os.path.join(d, "weekly.html"), os.path.join(d, "weekly.pdf")
        with open(src, "w", encoding="utf-8") as f:
            f.write(html)
        r = subprocess.run([sys.executable, "-m", "mangotree.brain.weeklypdf", "_print", src, out], capture_output=True, text=True, timeout=timeout)
        if r.returncode != 0 or not os.path.exists(out):
            raise RuntimeError(f"the weekly PDF could not be printed: {(r.stderr or r.stdout)[-600:]}")
        with open(out, "rb") as f:
            return f.read()


def _print(src: str, out: str) -> None:
    from playwright.sync_api import sync_playwright
    with sync_playwright() as pw:
        browser = pw.chromium.launch(args=["--no-sandbox"])
        try:
            page = browser.new_page()
            with open(src, encoding="utf-8") as f:
                page.set_content(f.read(), wait_until="networkidle", timeout=120_000)
            page.evaluate("async () => { await document.fonts.ready; fit(); }")     # the pages are measured in the real font
            page.pdf(path=out, format="Letter", landscape=True, print_background=True, prefer_css_page_size=True)
        finally:
            browser.close()


class WeeklyPdf:
    def __init__(self, mongo: Mongo, *, outbox=None, printer: Optional[Callable[[str], bytes]] = None):
        self.mongo = mongo
        self._outbox = outbox
        self.printer = printer or render

    def outbox(self):
        if self._outbox is None:
            from mangotree.mail.outbox import Outbox
            self._outbox = Outbox(self.mongo)
        return self._outbox

    def photos(self, page: Dict[str, Any]) -> Dict[str, str]:
        """Each page's photos from the server's store, turned upright and shrunk, as base64 JPEG."""
        from PIL import Image, ImageOps
        from .buildertrend import Buildertrend
        bt = Buildertrend(self.mongo)
        out: Dict[str, str] = {}
        for p in page.get("properties") or []:
            for ph in p.get("photos") or []:
                fid = str(ph.get("photo_id") or "")
                if not fid or fid in out:
                    continue
                try:
                    blob = bt.photo(int(fid))
                    if not blob:
                        continue
                    im = ImageOps.exif_transpose(Image.open(io.BytesIO(blob))).convert("RGB")
                    im.thumbnail((900, 900))
                    b = io.BytesIO()
                    im.save(b, "JPEG", quality=75)
                    out[fid] = base64.b64encode(b.getvalue()).decode()
                except Exception:
                    logger.exception("weekly PDF: photo %s could not be read", fid)
        return out

    def page(self, week: Optional[datetime] = None) -> Dict[str, Any]:
        from .weekly import Weekly
        return Weekly(self.mongo).page(week)

    def build(self, week: Optional[datetime] = None) -> Tuple[Dict[str, Any], bytes]:
        page = self.page(week)
        if not page.get("properties"):
            raise ValueError("there is no weekly update to print")
        return page, self.printer(build_html(page, self.photos(page)))

    @staticmethod
    def mail(page: Dict[str, Any]) -> Dict[str, str]:
        updated = updated_label(page)
        n = len(page.get("properties") or [])
        span = f"{day(page.get('week'))} – {day(page.get('week_end'))}"
        what = (f"a summary of the {n} properties on the first page, then one page per property — where it stands, work done, "
                "finish date, photos, what needs attention, who does what, and the questions ready for Wes and Kelly")
        return {"subject": f"Construction weekly update · {updated}",
                "filename": f"Construction weekly update {updated.split(' ', 1)[1]}.pdf",
                "text": (f"Hello,\n\nAttached is the construction weekly update of {updated}, for the week {span}: {what}.\n\n"
                         f"The same update is in MangoTree under Weekly update: {PAGE_URL}\n\nMangoTree"),
                "html": (f"<p>Hello,</p><p>Attached is the construction weekly update of <b>{e(updated)}</b>, for the week {e(span)}: {e(what)}.</p>"
                         f'<p>The same update is in MangoTree under <a href="{PAGE_URL}">Weekly update</a>.</p><p>MangoTree</p>')}

    def send(self, week: Optional[datetime] = None, *, to: Sequence[Tuple[str, str]] = tuple(TO)) -> Dict[str, Any]:
        """Email the week's PDF to the four, once per week (a week already emailed is not sent again)."""
        page = self.page(week)
        if not page.get("week") or not page.get("properties"):
            return {"status": "skipped", "why": "no weekly update written"}
        ref = f"{_dt(page['week']):%Y-%m-%d}"
        ob = self.outbox()
        done = ob.coll.find_one({"kind": KIND, "ref": ref, "status": {"$in": ["queued", "sent"]}}, {"_id": 0, "outbox_id": 1, "status": 1})
        if done:
            return {"status": done["status"], "outbox_id": done["outbox_id"], "deduped": True, "week": ref}
        page, pdf = self.build(page.get("week"))
        m = self.mail(page)
        q = ob.queue(kind=KIND, ref=ref, to=list(to), subject=m["subject"], html=m["html"], text=m["text"],
                     attachments=[(m["filename"], pdf, "application/pdf")], meta={"week": ref, "properties": len(page["properties"])})
        return {**q, "week": ref, "subject": m["subject"], "size": len(pdf), "properties": len(page["properties"])}


def main(argv: Optional[List[str]] = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if args[:1] == ["_print"] and len(args) == 3:
        _print(args[1], args[2])
        return 0
    from mangotree.storage.mongo import get_mongo
    if args[:1] == ["build"] and len(args) == 2:
        page, pdf = WeeklyPdf(get_mongo()).build()
        with open(args[1], "wb") as f:
            f.write(pdf)
        print(f"{args[1]}: {len(pdf) // 1024} KB, {len(page['properties'])} properties")
        return 0
    if args[:1] == ["send"]:
        print(WeeklyPdf(get_mongo()).send())
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
