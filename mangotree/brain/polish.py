"""The weekly report in plain, full sentences, with no fact changed (admin, 2026-12-10).

The weekly writer (``weekly.py``) leaves notes: "CO-0004: $5,200 sheet, $6,300 approved — which is right?".
Here each note becomes a sentence a person outside the job can read, with no internal code and every name
spelled as RKB's own records spell it.

Three steps; the second is code, not a model:

1. The model rewrites the notes, one field at a time, told what each code stands for.
2. ``faults`` compares every rewritten field with its own note: each sum of money, share, date, time, count
   and person in the note must be in the sentence, and the sentence may hold none that the note did not
   (or that the thing a code stands for does not carry). It also refuses a code or an unexplained
   abbreviation left in, a name spelled differently from the records, a "no" that went missing or appeared,
   a claim ("the log says") turned into a fact, and an "about" that was dropped.

3. A second reading compares only the meaning, pair by pair: two sums swapped, a thing done turned into a thing
   to do, a cause that was not there. Matching figures do not show that.

A field that fails is sent back once with the reason. If it fails again, the note itself is shown, with only
its names corrected: the language may stay rough, a fact never changes. The notes are kept beside the
sentences (``doc["notes"]``), so either can be read.
"""
from __future__ import annotations

import json
import re
from datetime import datetime
from decimal import Decimal
from typing import Any, Callable, Dict, List, Optional, Sequence, Set, Tuple

from mangotree.core.logging import logger

MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"]
_M = r"(Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|June?|July?|Aug(?:ust)?|Sept?(?:ember)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)"
_DAYS = re.compile(r"(?<![\d$.,])((?:\d{1,2}(?:st|nd|rd|th)?\s*(?:,\s*and|,|–|-|/|&|and|to|through|or)\s*)*\d{1,2})(?:st|nd|rd|th)?\s+(?:of\s+)?" + _M + r"\b\.?")
_US = re.compile(r"\b" + _M + r"\.?\s+(\d{1,2})(?:st|nd|rd|th)?\b(?!\d)")
_ISO = re.compile(r"\b(20\d\d)-(\d\d)-(\d\d)\b")
_TIME = re.compile(r"\b(\d{1,2}):(\d{2})\s*([ap]\.?m\.?)?(?![\d])|\b(\d{1,2})\s*([ap]\.?m\b\.?)", re.I)
_MONEY = re.compile(r"\$\s?(\d[\d,]*(?:\.\d+)?)")
_SHARE = re.compile(r"(\d+(?:\.\d+)?)\s*(?:%|percent\b|per cent\b)")
_NUM = re.compile(r"(?<![\w.])(\d[\d,]*(?:\.\d+)?)(?=$|[^\w]|[a-z]{1,2}\b|-)")
WORDS = {w: i for i, w in enumerate("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen twenty".split())}
WORDS.update(thirty=30, forty=40, fifty=50, sixty=60, ninety=90)

#: What RKB, ROI Blocks, Buildertrend and the city call things among themselves. None of it belongs in the report.
CODE = re.compile(
    r"\bBILL-[\w-]*\w|\bCOs\s+\d{1,4}(?:\s*(?:,|and|&)\s*\d{1,4}\b)*|\bPO-[\w-]*\w|\bCO[- ]?\d{1,4}(?:-\d+)?\b|§+\s?\d[\d.]*\d|\b(?:HVAC|Repair|Remodel)-\d+\b"
    r"|#\s?\d{4,}|\b[A-Z]{1,2}\d{5,}\b|(?<![\d$,.])\d{5,}(?!\d|,\d|\.\d)|(?<=\bbill )\d{3,4}\b(?!,\d|\.\d)", re.I)
#: Abbreviations everyone who reads the report knows. Any other run of capitals must be written out.
KNOWN = {"RKB", "ROI", "HVAC", "KVC", "KVS", "LP", "JP", "G&N", "EST", "EDT", "DC", "VA", "MD", "NW", "NE", "SW", "SE", "LLC", "US", "AC", "PVC", "AM", "PM", "N", "S", "E", "W", "A", "I", "GE"}
SPELL_OUT = {"LVL": "laminated support beam", "DOB": "the city's Department of Buildings", "COI": "certificate of insurance", "EOI": "evidence of insurance", "MEP": "mechanical, electrical and plumbing",
             "DOT": "deed of trust", "PM": "project management", "CO": "change order", "PO": "purchase order", "EFT": "electronic transfer", "BT": "Buildertrend", "HD": "Home Depot", "ARV": "after-repair value",
             "BR": "bedroom", "TBD": "to be decided", "ETA": "expected date", "PDF": "PDF document"}
_STRONG = re.compile(r"\b(no|not|none|never|nothing|nobody|without|cannot|neither|nor|cancelled|canceled|lapsed|failed|denied)\b|n't\b|\bun(?!til\b|der|it|ion|iversal|ique)\w+", re.I)
_LACKS = re.compile(r"\b(missing|outstanding|lacks?|lacking|absent|awaiting|waiting for|yet to|still to|empty)\b", re.I)
_SOFT = re.compile(r"\b(only|awaiting|await|waiting|still|yet|late|overdue|owed|missing|outstanding|remind\w*|lack\w*|open|pending|stalled|paused|idle|hold|before|until|fail\w*|vacant|drop\w*|left out|apart from|except|beyond|which|whether|when|why|what|where|who|how|is|are|was|were|did|does|do|has|have|can|could)\b", re.I)
_CLAIM = re.compile(r"\b(logged|logs?|reported|reports?|claims?|claimed|says?|said|according|states?|stated|wrote|per|told|noted?|notes|recorded|records?)\b", re.I)
_ABOUT = re.compile(r"~|\b(about|approx\w*|around|roughly|nearly|almost|some)\b", re.I)
_VAGUE_NAMES = {"stone", "young", "little", "fields", "cross", "smith", "thomas", "brown", "white", "green", "price", "day", "may", "grant", "banks", "wood", "woods", "love", "rich", "page"}
_PLAIN_CAPS = set("""Buildertrend Home Depot Zelle Goosehead Sir Mr Mrs Ms Monday Tuesday Wednesday Thursday Friday Saturday Sunday Department Buildings District Columbia Exhibit Excel Eastern Carrier
I Virginia Maryland Washington Water Gas""".lower().split())


# ---------------------------------------------------------------- what a text states
def _month(s: str) -> int:
    return next(i for i, m in enumerate(MONTHS, 1) if m.lower().startswith(s.lower()[:3]))


def _dec(s: str) -> Decimal:
    return Decimal(s.replace(",", "").rstrip(".")).normalize()


def facts(text: str) -> Dict[str, Set[Any]]:
    """The sums, shares, dates, times and other numbers in a text, in one form whatever way they are written:
    "2–3 Dec" and "2 and 3 December", "$1,314.9" and "$1,314.90", "18:09" and "6:09 pm", "two" and "2"."""
    t = text or ""
    out: Dict[str, Set[Any]] = {"money": set(), "share": set(), "date": set(), "time": set(), "number": set()}

    def eat(rx: "re.Pattern[str]", f: Callable[[Any], None]) -> None:
        nonlocal t
        for m in rx.finditer(t):
            f(m)
        t = rx.sub(" ~ ", t)
    eat(_ISO, lambda m: out["date"].add((int(m.group(2)), int(m.group(3)))))
    eat(_MONEY, lambda m: out["money"].add(_dec(m.group(1))))
    eat(_DAYS, lambda m: out["date"].update((_month(m.group(2)), int(d)) for d in re.findall(r"\d{1,2}", m.group(1))))
    eat(_US, lambda m: out["date"].add((_month(m.group(1)), int(m.group(2)))))

    def clock(m: Any) -> None:
        h, mi, ap = (m.group(1), m.group(2), m.group(3)) if m.group(1) else (m.group(4), "0", m.group(5))
        h = int(h)
        if ap:
            h = h % 12 + (12 if ap.lower().startswith("p") else 0)
        out["time"].add(h * 60 + int(mi))
    eat(_TIME, clock)
    eat(_SHARE, lambda m: out["share"].add(_dec(m.group(1))))
    eat(_NUM, lambda m: out["number"].add(_dec(m.group(1))))
    for w in re.findall(r"[a-z]+", t.lower()):
        if WORDS.get(w, 0) >= 2:                       # "one" and "zero" are too often not a count
            out["number"].add(Decimal(WORDS[w]))
    return out


def _say(kind: str, v: Any) -> str:
    return {"money": lambda: f"${v:,f}", "share": lambda: f"{v:f}%", "date": lambda: f"{v[1]} {MONTHS[v[0] - 1]}", "time": lambda: f"{v // 60}:{v % 60:02d}"}.get(kind, lambda: f"{v:f}")()


# ---------------------------------------------------------------- names
def near(a: str, b: str) -> bool:
    """One letter added, dropped, changed or swapped."""
    a, b = a.lower(), b.lower()
    if a == b or abs(len(a) - len(b)) > 1:
        return False
    if len(a) == len(b):
        d = [i for i in range(len(a)) if a[i] != b[i]]
        return len(d) == 1 or (len(d) == 2 and d[1] == d[0] + 1 and a[d[0]] == b[d[1]] and a[d[1]] == b[d[0]])
    s, l = sorted((a, b), key=len)
    return any(l[:i] + l[i + 1:] == s for i in range(len(l)))


class Names:
    """The people, as RKB's records spell them: {"Duwayne Tutt": "contractor on ..."}."""

    def __init__(self, people: Dict[str, str], sure: Optional[Set[str]] = None):
        """``sure``: those whose full name may stand where a note has only the first. The others stay as the note
        has them: two people share a first name, and one person signs under two surnames."""
        self.people = dict(people)
        self.sure = set(people) if sure is None else set(sure)
        self.by_token: Dict[str, Set[str]] = {}
        for full in self.people:
            for tok in re.findall(r"[A-Za-z]{2,}", full):
                # "Bill" in this report is a bill; a person of that name is known by the surname.
                if tok.lower() not in ("sir", "mr", "mrs", "bill") and (tok.lower() not in _VAGUE_NAMES or tok == re.findall(r"[A-Za-z]{2,}", full)[0]):
                    self.by_token.setdefault(tok.lower(), set()).add(full)

    def fix(self, text: str) -> str:
        """A name one letter off the record's ("Dwayne" for "Duwayne") is put right. Only names of six letters or more:
        "Eric" and "Erin" are two people."""
        def one(m: Any) -> str:
            w = m.group(0)
            if w.lower() in self.by_token or len(w) < 6:
                return w
            hit = {t for t in self.by_token if len(t) >= 6 and near(w, t)}
            return hit.pop().capitalize() if len(hit) == 1 else w
        return re.sub(r"\bManju\b(?!\s*nath)", "Manjunath", re.sub(r"\b[A-Z][a-z]{4,}\b", one, text or ""))

    def said(self, text: str) -> List[Set[str]]:
        """For each name in the text, whom it may be."""
        return [self.by_token[w.lower()] for w in re.findall(r"\b[A-Z][a-z]+|\bJP\b", text or "") if w.lower() in self.by_token]


# ---------------------------------------------------------------- the check
def faults(note: str, text: str, *, refs: Sequence[str] = (), names: Optional[Names] = None, place: str = "", kind: str = "sentence") -> List[str]:
    """Why ``text`` may not stand for ``note``; empty when every fact matches. ``refs``: what the codes in the
    note stand for, whose own figures may be used. ``place``: the property's name, which may always be said."""
    names = names or Names({})
    bad: List[str] = []
    t = (text or "").strip()
    if not t:
        return ["it is empty"]
    if kind != "label":
        if not re.search(r"[.?!][\"”’)]?$", t):
            bad.append("it does not end as a sentence")
        if kind == "question" and not t.endswith("?") and not re.match(r"(please|this is a reminder|as a reminder|could|can|we )", t, re.I):
            bad.append("a question must ask, or start with Please")
        if len(t.split()) < 4:
            bad.append("it is not a full sentence")
        if kind == "done" and not re.search(r"\bclosed?\b", t, re.I):
            bad.append("the thing is done: say so, and that it can be closed")
    if not re.match(r"[\"“(]?[A-Z0-9$]", t):
        bad.append("it does not start with a capital")
    codes = [m.group(0) for m in CODE.finditer(re.sub(_MONEY, " ", t))]
    if codes:
        bad.append(f"it still has an internal code: {', '.join(codes[:3])}")
    caps = [w for w in re.findall(r"(?<![\w$])[A-Z][A-Z&]+(?![\w])", t) if w not in KNOWN and w not in place.upper().split()]
    caps += ["PM"] if re.search(r"(?<!\d )(?<!\d)\bPM\b", t) else []
    if caps:
        bad.append("write out: " + ", ".join(f"{w} ({SPELL_OUT[w]})" if w in SPELL_OUT else w for w in dict.fromkeys(caps)))

    plain = CODE.sub(" ", note)
    want, got = facts(plain), facts(t)
    allowed = facts(" . ".join([plain, *refs, place]))
    in_codes = {_dec(d) for c in CODE.findall(note) for d in re.findall(r"\d+(?:\.\d+)?", c)} if not refs else set()
    for k, label in (("money", "the amount"), ("share", "the share"), ("date", "the date"), ("time", "the time"), ("number", "the number")):
        lost, new = want[k] - got[k], got[k] - allowed[k]
        if k == "number":
            lost -= facts(place)["number"]             # the house number need not be said again
            new -= in_codes | {Decimal(len(set(re.findall(r"\d+", " ".join(CODE.findall(note))))))}      # "bills 13290 and 13305": "the two bills"
            new = {n for n in new if n not in {Decimal(d) for _, d in allowed["date"]}}
        for v in sorted(lost):
            bad.append(f"{label} {_say(k, v)} is in the note and not in the sentence")
        for v in sorted(new):
            bad.append(f"{label} {_say(k, v)} is not in the note")

    # ---- people
    src = " ".join([note, *refs, place])
    there, here = names.said(note), names.said(t)
    for who in there:
        if not any(who & h for h in here):
            bad.append(f"{sorted(who)[0]} is in the note and not in the sentence")
    for h in here:
        if not any(h & w for w in names.said(src)):
            bad.append(f"{sorted(h)[0]} is not in the note")
    for full in names.people:
        ws = re.findall(r"[A-Za-z]{2,}", full)
        if full not in names.sure and len(ws) > 1 and re.search(rf"\b{ws[0]}\s+(?:\w+\.?\s+)?{ws[-1]}\b", t) and not re.search(rf"\b{ws[-1]}\b", src):
            bad.append(f"the note does not say which {ws[0]}: write only {ws[0]}")
    known = {w.lower() for w in re.findall(r"[A-Za-z]+", src)} | _PLAIN_CAPS | {m.lower() for m in MONTHS} | {w for s in SPELL_OUT.values() for w in s.lower().split()}
    for who in (x for s in there for x in s):
        known |= {w.lower() for w in re.findall(r"[A-Za-z]+", who + " " + names.people.get(who, ""))}
    for m in re.finditer(r"\b[A-Z][a-z]{2,}\b", t):
        w, before = m.group(0), t[:m.start()].rstrip()
        starts = not before or before[-1] in ".?!:\"“("
        if w.lower() in known or w.lower() in names.by_token:
            continue
        spelled = [k for k in names.by_token if len(k) >= 5 and near(w, k)]
        if spelled:
            bad.append(f"the name {w} is spelled {spelled[0].capitalize()} in RKB's records")
        elif not starts:
            bad.append(f"the name {w} is not in the note")

    # ---- what is said of them
    neg_note, neg_text = len(_STRONG.findall(plain)), len(_STRONG.findall(t))
    stand_in = max(0, len(_LACKS.findall(t)) - len(_LACKS.findall(plain)))        # "no permit" -> "the permit is missing"
    if neg_text + stand_in < neg_note:
        bad.append("the note says something is not so, and the sentence does not" if not neg_text else
                   f"the note says \"no\" or \"not\" {neg_note} times and the sentence {neg_text}: keep each one")
    if neg_text and not neg_note and not _SOFT.search(plain):
        bad.append("the sentence says something is not so, and the note does not")
    if re.search(r"\blogs?\b|\blogged\b|\bclaim", note, re.I) and not _CLAIM.search(t):
        bad.append("the note gives it as what the contractor logged or claimed; the sentence gives it as a fact")
    if re.search(r"~\s?[\d$]", note) and not _ABOUT.search(t):
        bad.append('the note gives an approximate figure; say "about"')
    return list(dict.fromkeys(bad))


# ---------------------------------------------------------------- what the codes stand for
def _title(s: str) -> str:
    s = re.sub(r"^PO-\d+\s*-\s*", "", re.sub("[�\x80-\x9f]+", "-", s or ""))
    s = re.sub(r"\s*\((?:contractor|hold[\s-]?back)\)\s*$", "", s, flags=re.I)
    return re.sub(r"\s+", " ", re.sub(r"\s*-\s*\d+$", "", s)).strip()


def _long(d: Optional[datetime]) -> str:
    return f"{d.day} {MONTHS[d.month - 1]}" if d else ""


class Legend:
    """Code -> the plain words for it, from Buildertrend's own bills and change orders."""

    def __init__(self, bills: Sequence[Dict[str, Any]] = (), orders: Sequence[Dict[str, Any]] = ()):
        self.words: Dict[str, str] = {}
        for b in bills:
            number = str(b.get("number") or "")
            plain = f"the ${b.get('amount') or 0:,.2f} {'hold-back on the ' if b.get('holdback') else ''}bill for \"{_title(b.get('title') or '')}\"" + (f" entered on {_long(b.get('created'))}" if b.get("created") else "")
            tail = re.search(r"(\d+)(?:-PO-\d+)?$", number)
            raw = re.sub(r"\s+", " ", str(b.get("title") or "")).strip()
            for k in {number, re.sub(r"-PO-\d+$", "", number), tail.group(1) if tail and len(tail.group(1)) >= 3 else "", *re.findall(r"\b(?:HVAC|Repair|Remodel)-\d+\b", raw)}:
                if k and not (b.get("holdback") and k in self.words):
                    self.words[k.lower()] = plain
        for c in orders:
            m = re.search(r"(\d{1,4})$", str(c.get("number") or ""))
            if m:
                self.words[f"co{int(m.group(1))}"] = f"the approved change order for \"{_title(c.get('title') or '')}\""

    def of(self, code: str) -> str:
        if re.match(r"COs\s", code, re.I):
            each = [self.words.get(f"co{int(n)}", "") for n in re.findall(r"\d+", code)]
            return " and ".join(each) if all(each) else ""
        m = re.fullmatch(r"CO[- ]?0*(\d+)(?:-\d+)?", code, re.I)
        if m:
            return self.words.get(f"co{int(m.group(1))}", "")
        return self.words.get(code.lower(), "") or self.words.get(re.sub(r"^#\s?", "", code).lower(), "")

    def refs(self, note: str) -> Dict[str, str]:
        return {c: w for c in dict.fromkeys(m.group(0) for m in CODE.finditer(note)) for w in [self.of(c)] if w}


def people_of(mongo: Any, pid: str, bt: Any = None) -> Names:
    """Everyone the report may name, as RKB's records spell them: the registry, the contractor and title list,
    and whoever approved this job's change orders. Sure of: RKB, ROI Blocks, the contractors and agents RKB
    works with, and the people recorded on this property."""
    from mangotree.config.registry import PEOPLE, PROPERTY_CONTACTS
    own = {"rakesh": "Rakesh Sir", "jp": "JP Sir", "manjunath": "Manjunath Sir"}
    out: Dict[str, str] = {own.get(p.person_id, re.sub(r"\s*\(.*?\)", "", p.display_name)): re.split(r"\s+[—-]\s+", p.role)[0] for p in PEOPLE}
    sure = {own.get(p.person_id, re.sub(r"\s*\(.*?\)", "", p.display_name)) for p in PEOPLE
            if p.side.value == "rkb" or p.person_id in ("wes", "kelly") or p.role.startswith("Contractor") or p.person_id in PROPERTY_CONTACTS.get(pid, [])}
    first = {n.split()[0].lower() for n in out}
    try:
        for d in mongo.db["uw_directory"].find({"person": {"$nin": [None, ""]}}, {"_id": 0, "person": 1, "company": 1}):
            name = re.sub(r"\s*\(.*?\)", "", d["person"]).split()
            if name and name[0].lower() not in first and name[-1].lower() not in {n.split()[-1].lower() for n in out}:
                full = f"{name[0]} {name[-1]}" if len(name) < 4 else f"{name[0]} {name[2]}"
                out[full] = str(d.get("company") or "")
                sure.add(full)
        for c in (bt.change_orders_of(pid) if bt else []):
            m = re.match(r"Approved by ([A-Z][\w'’-]+(?: [A-Z][\w'’.-]+)+) on ", str(c.get("status_text") or ""))
            if m:
                out.setdefault(m.group(1), "homeowner")
                sure.add(m.group(1))
    except Exception:
        logger.exception("polish: the names on file could not all be read")
    return Names(out, sure)


# ---------------------------------------------------------------- the fields of a page
def fields_of(doc: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Every piece of the page the model wrote as a note: where it sits, what kind of text it becomes."""
    out: List[Dict[str, Any]] = []

    def add(path: Tuple[Any, ...], kind: str, limit: int) -> None:
        v: Any = doc
        for p in path:
            v = v[p]
        if isinstance(v, str) and v.strip():
            out.append({"id": f"f{len(out) + 1}", "path": path, "kind": kind, "limit": limit, "note": v.strip()})
    add(("where",), "sentence", 60)
    add(("finish_note",), "sentence", 18)
    for i, _ in enumerate(doc.get("figures") or []):
        add(("figures", i, "label"), "label", 5)
        add(("figures", i, "value"), "sentence", 18)
    for i, _ in enumerate(doc.get("attention") or []):
        add(("attention", i), "sentence", 32)
    for i, _ in enumerate(doc.get("who") or []):
        add(("who", i, "what"), "done" if doc["who"][i].get("mark") == "can_close" else "task", 26)
    for i, ph in enumerate(doc.get("photos") or []):
        if not ph.get("from_log"):                             # a log's own title is not a note to be rewritten
            add(("photos", i, "caption"), "sentence", 18)
    if doc.get("work"):
        add(("work", "basis"), "sentence", 34)
    for k, a in (doc.get("asks") or {}).items():
        for i, _ in enumerate(a.get("questions") or []):
            add(("asks", k, "questions", i), "question", 32)
    for i, s in enumerate((doc.get("draw") or {}).get("sheets") or []):
        for part in ("this", "planned"):
            for j, l in enumerate((s.get(part) or {}).get("lines") or []):
                if l.get("why"):
                    add(("draw", "sheets", i, part, "lines", j, "why"), "sentence", 26)
    return out


def _put(doc: Dict[str, Any], path: Tuple[Any, ...], text: str) -> None:
    v: Any = doc
    for p in path[:-1]:
        v = v[p]
    v[path[-1]] = text


BRIEF = """You edit RKB's weekly report on one construction property. A colleague left short notes. You turn each note
into plain English that the owner of the firm, or an outsider, reads once and understands. (Kelly Stone of ROI Blocks
is a man: he, him, his — never she or her.)

FOR EVERY NOTE
* Write full, natural sentences: a subject, a verb, a full stop. No telegraph style, no semicolon lists, no
  dashes standing in for words, no bare fragments. Kinds:
  - sentence: one sentence, two at most. For the caption of a photo, say what it shows.
  - task: what the person named beside it has to do, as a full sentence starting with the verb ("Send a dated
    schedule that covers the work up to 31 December."). Do not name that person again unless the note does.
  - done: something that was asked for and is now settled. Say what is done and that it can be closed ("The change order
    for the roof was approved by Wes Stone on 30 November, so this can be closed."). Never ask for it again.
  - question: a polite, complete question, or a request starting with "Please".
  - label: a plain title of two to four words, with no full stop.
* Keep within the word limit given.
* Say the same thing. Every amount, percentage, date, time, count and person in the note appears in your sentence,
  unchanged; nothing is added, worked out, rounded, explained or guessed. Never bring a fact from one note into
  another. Keep "about" where the note has "~". Keep "no", "not", "unsigned". When the note says a log, a call or a
  person says something, keep it as what they say, not as a fact. Do not soften or sharpen it.
* Dates as "9 December", ranges as "2 and 3 December" or "from 3 to 9 December". No year unless the note has it.
  Amounts exactly as written, with their cents.
* No internal codes: no bill, purchase order, change order, permit, policy, quote, event or section numbers. Each note
  comes with what its codes stand for; use those words ("the approved change order for the roof leak repair"). If a code
  has no meaning given, name the thing without its number ("the insurance policy", "the bill"). Its amount may be given
  where it helps the reader know which one is meant.
* Write abbreviations out: LVL is a laminated support beam, DOB the city's Department of Buildings, COI a certificate of
  insurance, EOI evidence of insurance, MEP mechanical, electrical and plumbing, DOT the deed of trust, CO a change
  order. RKB, HVAC, KVC, ROI Blocks and G&N may stay.
* Trade words an outsider would not know get a plain word when that changes nothing ("rough-in" may stay).
* Names exactly as in THE PEOPLE below; "Sir" stays with Rakesh Sir, JP Sir and Manjunath Sir. Where the note has only a
  first name, give the full name from the list, unless the list says otherwise. Do not use he or she: use the name.

A program compares every number, date and name of your sentence with the note and throws the sentence away when one differs.
Return every id once."""

SCHEMA = {"type": "object", "additionalProperties": False, "required": ["fields"], "properties": {
    "fields": {"type": "array", "items": {"type": "object", "additionalProperties": False, "required": ["id", "text"],
                                          "properties": {"id": {"type": "string"}, "text": {"type": "string"}}}}}}


REVIEW = """You compare pairs of texts about a construction job: a short NOTE and the SENTENCE written from it. Numbers, dates and
names have been checked by a program already. You judge only whether a careful reader would believe something DIFFERENT after the
sentence than after the note. Differences that matter:
* two figures or two people swapped, or a figure tied to another thing;
* something done written as still to do, or still to do written as done; a request made into a statement of fact, or the reverse;
* a cause, a blame, a certainty or a doubt that the note does not have; what someone says given as a fact;
* a condition, a "no", an "only" or a "still" that is lost or added; a code explained as the wrong thing.
"codes" says what the codes in the note stand for. Fuller grammar, a code replaced by its meaning, a fuller name, an abbreviation
written out and a plain word for a trade word are NOT differences. For the kind "done" the sentence is meant to end "so this can be
closed": those words are never a difference. Return only the ids that differ, each with the reason in at
most 20 words; an empty list when all agree."""

REVIEW_SCHEMA = {"type": "object", "additionalProperties": False, "required": ["differ"], "properties": {
    "differ": {"type": "array", "items": {"type": "object", "additionalProperties": False, "required": ["id", "reason"],
                                          "properties": {"id": {"type": "string"}, "reason": {"type": "string"}}}}}}


def polish(doc: Dict[str, Any], *, names: Names, legend: Legend, ask: Callable[..., Dict[str, Any]], cost: Callable[[Any], float] = lambda u: 0.0) -> Dict[str, Any]:
    """Rewrite the page's notes in place. ``doc["notes"]`` keeps each note that was changed; ``doc["polish"]`` says
    how many fields passed the check and which did not. Never raises for what the model does."""
    place = str(doc.get("name") or "")
    fields = fields_of(doc)
    for a in (doc.get("asks") or {}).values():                       # the emails keep their wording (Kelly needs the bill numbers); names are put right
        for k in ("subject", "body"):
            if isinstance(a.get(k), str):
                a[k] = names.fix(a[k])
    for f in fields:
        f["note"], f["raw"] = names.fix(f["note"]), f["note"]
        f["refs"] = legend.refs(f["note"])
    who = "\n".join(f"- {n}: {r}" + ("" if n in names.sure else " (only when the note gives the surname too; otherwise the first name alone)") for n, r in names.people.items())
    head = f"THE PROPERTY: {place}\n\nTHE PEOPLE\n{who}\n\nTHE NOTES\n"
    spent, todo, done = 0.0, list(fields), {}
    why: Dict[str, List[str]] = {}
    for turn in (1, 2):
        if not todo:
            break
        rows = [{"id": f["id"], "kind": f["kind"], "max_words": f["limit"], "note": f["note"], **({"codes": f["refs"]} if f["refs"] else {}),
                 **({"your_last_text": why[f["id"]][0], "refused_because": why[f["id"]][1:]} if f["id"] in why else {})} for f in todo]
        try:
            r = ask(system=BRIEF, user=head + json.dumps(rows, ensure_ascii=False, indent=1), schema=SCHEMA, effort="medium", max_tokens=12_000, label=f"weekly wording {doc.get('property_id')}")
        except Exception as exc:
            logger.warning("weekly wording for %s could not be done (try %d): %s", doc.get("property_id"), turn, exc)
            break
        spent += float(cost(r.get("usage")) or 0)
        said = {x.get("id"): str(x.get("text") or "").strip() for x in (r.get("data") or {}).get("fields") or []}
        left, good = [], []
        for f in todo:
            t = said.get(f["id"], "")
            bad = faults(f["note"], t, refs=list(f["refs"].values()), names=names, place=place, kind=f["kind"])
            if not bad and len(t.split()) > f["limit"] * 1.5:
                bad = [f"it is too long: at most {f['limit']} words"]
            if bad:
                why[f["id"]] = [t, *bad]
                left.append(f)
            else:
                good.append((f, t))
        if good:
            pairs = [{"id": f["id"], "kind": f["kind"], "note": f["note"], "sentence": t, **({"codes": f["refs"]} if f["refs"] else {})} for f, t in good]
            try:
                v = ask(system=REVIEW, user=head + json.dumps(pairs, ensure_ascii=False, indent=1), schema=REVIEW_SCHEMA, effort="medium", max_tokens=8_000, label=f"weekly meaning {doc.get('property_id')}")
                spent += float(cost(v.get("usage")) or 0)
                differ = {x.get("id"): str(x.get("reason") or "the meaning differs") for x in (v.get("data") or {}).get("differ") or []}
            except Exception as exc:              # unread is not passed: the notes are shown
                logger.warning("weekly wording for %s was not read for its meaning: %s", doc.get("property_id"), exc)
                differ = {f["id"]: "its meaning could not be checked" for f, _ in good}
            for f, t in good:
                if f["id"] in differ:
                    why[f["id"]] = [t, "the meaning changed: " + differ[f["id"]]]
                    left.append(f)
                else:
                    done[f["id"]] = t
        todo = left
    notes = []
    for f in fields:
        note = f["note"] if f["kind"] == "label" or f["note"][-1:] in ".?!" or len(f["note"].split()) < 4 else f["note"] + "."
        _put(doc, f["path"], done.get(f["id"], note))
        if f["id"] in done:
            notes.append({"where": ".".join(str(p) for p in f["path"]), "note": f["raw"], "text": done[f["id"]]})
    kept = [{"where": ".".join(str(p) for p in f["path"]), "note": f["note"], "why": why.get(f["id"], ["", "not rewritten"])[1:4]} for f in todo]
    if kept:
        logger.info("weekly wording for %s: %d of %d fields kept as noted: %s", doc.get("property_id"), len(kept), len(fields), kept[:4])
    doc["notes"] = notes
    doc["polish"] = {"fields": len(fields), "passed": len(done), "kept": kept, "cost_usd": round(spent, 4)}
    return doc
