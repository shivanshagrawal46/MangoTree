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


def _bar(p: Dict[str, Any], small: bool = False) -> str:
    w = p.get("work")
    pct = (w or {}).get("percent")
    fill = max(0, min(100, pct or 0))
    shown = f"{pct}%" if pct is not None else "—"
    if small:
        return f'<div class="sbar"><div style="width:{fill}%"></div></div><b>{shown}</b>'
    at = next((i for i, (k, _) in enumerate(PHASES) if k == p.get("phase")), -1)
    labels = "".join(f'<span class="{"cur" if i == at else ("past" if i < at else "")}">{label}</span>' for i, (_, label) in enumerate(PHASES))
    note = ("read from the contractor's logs and photos against the proposal, line by line, weighted by price" if w and not w.get("entered")
            else (f"{w['entered']} of {w['lines']} lines entered by Manjunath Sir, the rest read from the logs and photos" if w else "no proposal on file"))
    return (f'<div class="work"><div class="wl"><span class="lab">Work done</span><span class="pct">{shown}</span>'
            f'<span class="note">{e(note)}</span></div><div class="bar"><div style="width:{fill}%"></div></div><div class="stages">{labels}</div></div>')


def _site(p: Dict[str, Any]) -> str:
    s = p.get("site") or {}
    if s.get("logs"):
        return f'{s["logs"]} daily log{"s" if s["logs"] != 1 else ""} and {s.get("photos", 0)} photos'
    return f'There has been no daily log since {day(s.get("last_log"))}.' if s.get("last_log") else "There is no daily log yet."


def _draw(p: Dict[str, Any]) -> str:
    """Kelly's draw report on one property, in a few lines. They are printed together after the property pages, which
    stay one page each; the page in MangoTree has every line."""
    d = p.get("draw") or {}
    if d.get("state") not in ("ok", "unread"):
        return ""
    out = f'<div class="dr"><h3>{e(p.get("name"))}</h3><div>The sheet {e((d.get("unread") or {}).get("filename"))} could not be read.</div></div>' if d["state"] == "unread" else ""
    usd = lambda v: f"${float(v or 0):,.2f}"
    words = {"shown": "in photos", "logged": "logged only", "partly": "partly seen", "not_shown": "not seen", "not_checked": "not checked"}

    def part(x: Optional[Dict[str, Any]], title: str, none: str) -> str:
        if not x:
            return f"<div><b>{title}</b><div class='none'>{none}</div></div>"
        ls = x.get("lines") or []
        rows = "".join(f"<tr><td>{e(l['title'])}</td><td class='n'>{e(l.get('before'))}% → {e(l.get('after'))}%</td><td class='n'>{usd(l.get('contractor'))}</td>"
                       f"<td class='s'>{words.get(l.get('seen') or 'not_checked', '')}</td></tr>" for l in ls[:7])
        more = f"<tr><td colspan='4' class='none'>and {len(ls) - 7} more lines</td></tr>" if len(ls) > 7 else ""
        return f"<div><b>{title} · {usd(x.get('contractor'))}</b><table>{rows}{more}</table></div>"
    for s in (d.get("sheets") or [])[:1]:
        due = f' · <span style="color:#b45309">this week\'s sheet, due {day(d.get("due"))}, has not come</span>' if d.get("late") else ""
        pl = s.get("planned")
        fix = [c["text"] for c in s.get("checks") or [] if c.get("level") == "fix"][:2]
        out += (f'<div class="dr"><h3>{e(p.get("name"))} · sheet of {day(eastern.to_et(_dt(s.get("sent"))))}{e(" · " + s["contractor"]) if s.get("contractor") else ""} · '
                f'{s.get("percent")}% drawn ({usd(s.get("drawn"))} of {usd(s.get("cost"))}){due}</h3><div class="dg">'
                + part(s.get("this"), "Last draw", "Nothing drawn yet.") + part(pl, f"Planned for the week of {day((pl or {}).get('week'))}", "Nothing planned on this sheet.")
                + "</div>" + "".join(f"<div class='fx'>{e(t)}</div>" for t in fix) + "</div>")
    return out


def _sheet(p: Dict[str, Any], n: int, of: int, photos: Dict[str, str], updated: str) -> str:
    st, col = STATUS.get(p.get("status"), ("", "#999"))
    figs = [("Site this week", _site(p))] + [(f.get("label"), f.get("value")) for f in p.get("figures") or []]
    figs_html = "".join(f'<div class="fig"><div class="fl">{e(label)}</div><div class="fv">{e(v)}</div></div>' for label, v in figs)
    phs = "".join(f'<figure><img src="data:image/jpeg;base64,{photos[str(ph["photo_id"])]}"><figcaption>{e(ph.get("caption"))}'
                  f'{"" if day(ph.get("date")) in (ph.get("caption") or "") else " · " + day(ph.get("date"))}</figcaption></figure>'
                  for ph in p.get("photos") or [] if str(ph.get("photo_id")) in photos)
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
    asks = asks or '<div class="none">No questions this week.</div>'
    return f"""
<section class="sheet">
  <div class="top">
    <div><div class="kick">{n} of {of} · Update of {updated}</div>
      <h2>{e(p.get("name"))} <span class="st" style="color:{col}">● {st}</span></h2></div>
    <div class="fin"><div class="fl">Finish</div><div class="fv big">{e(p.get("finish"))}</div><div class="fn">{e(p.get("finish_note"))}</div></div>
  </div>
  <p class="where">{e(p.get("where"))}</p>
  {_bar(p)}
  <div class="figs">{figs_html}</div>
  <div class="photos">{phs}</div>
  <div class="cols">
    <div><h3>Needs attention</h3><ul class="att">{att}</ul></div>
    <div><h3>Who does what</h3><table class="who">{who}</table></div>
    <div><h3>Questions ready to send</h3>{asks}</div>
  </div>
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
figure img { width: 200px; height: 104px; object-fit: cover; border-radius: 3px; display: block; }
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
.dr { border-top: 1px solid #ebebeb; margin-top: 10px; padding-top: 7px; font-size: 9.5px; break-inside: avoid; page-break-inside: avoid; }
.dr h3 { text-transform: none; letter-spacing: 0; color: #555; }
.dg { display: grid; grid-template-columns: 1fr 1fr; gap: 18px; }
.dr table { width: 100%; border-collapse: collapse; } .dr td { padding: 1.5px 6px 1.5px 0; border-bottom: 1px solid #f4f4f4; vertical-align: top; }
.dr .n { text-align: right; white-space: nowrap; } .dr .s { white-space: nowrap; color: #777; width: 1%; }
.dr .fx { margin-top: 3px; color: #b45309; }
"""

#: One page per property: a page whose sentences run long is printed a little smaller, never cut and never below three quarters.
#: 960 x 735 is what a landscape Letter page holds inside the margins of ``@page`` above.
FIT = """<script>
function fit() {
  document.querySelectorAll(".sheet").forEach(function (s) {
    function set(z) { s.style.zoom = z; s.style.width = (960 / z) + "px"; s.dataset.fit = z + " " + Math.round(s.getBoundingClientRect().height); return s.getBoundingClientRect().height; }
    for (var z = 100; set(z / 100) > 720 && z > 75; z -= 2);
  });
}
fit(); if (document.fonts && document.fonts.ready) document.fonts.ready.then(fit);
</script>"""

LEGEND = ("Work done: each proposal line judged from the contractor's logs and photos over the whole job, weighted by its price; a figure "
          "Manjunath Sir enters on the money sheet replaces the estimate for that line. A reading of the contractor's photos, not an "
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
        rows += (f'<tr><td class="pn">{e(p.get("name"))}</td><td class="s"><span style="color:{col}">●</span> {st}</td><td class="wb">{_bar(p, small=True)}</td>'
                 f'<td>{e(p.get("finish"))}<div class="fn">{e(p.get("finish_note"))}</div></td><td class="fa">{e(first)}</td></tr>')
    sheets = "".join(_sheet(p, i + 1, len(props), photos, updated) for i, p in enumerate(props))
    draws = "".join(_draw(p) for p in props)
    if draws:
        sheets += (f'<section class="draws"><div class="kick">Update of {updated}</div><h2>Kelly\'s draw reports</h2>'
                   '<div class="fn">Read from the Excel sheets Kelly sends. The shares are of each line drawn, before and after; the last column is what the site photos and logs show.</div>'
                   f"{draws}</section>")
    return f"""<!doctype html><html><head><meta charset="utf-8"><title>Construction weekly update · {updated}</title>
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&display=swap">
<style>{CSS}</style></head><body>
<section class="cover">
  <div class="brand"><i>M</i> MangoTree · RKB Consulting Group</div>
  <h1>Construction weekly update</h1>
  <div class="sub"><b style="color:#333">Update of {updated}</b> · the week {day(page.get("week"))} – {day(page.get("week_end"))} · {len(props)} properties under construction</div>
  <table class="sum"><thead><tr><th>Property</th><th>Status</th><th>Work done</th><th>Finish</th><th>Most pressing</th></tr></thead><tbody>{rows}</tbody></table>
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
