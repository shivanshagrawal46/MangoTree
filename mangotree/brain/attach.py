"""Files that go WITH a written reply (admin, 2026-12-01: "if we are drafting any email saying attachments it
should already have the attachments attached and we could see, as in the Gmail draft emails").

A reply carries ``attachments``: [{sha256, name, size, content_type, by}], where ``by`` is "writer" (picked by
the model from the files on record) or the user id of whoever added it on the page (a file on record, or one
uploaded from the computer). The bytes are the stored originals, addressed by sha256. Send and "Put in Outlook
Drafts" carry every one of them; the page shows them like a Gmail draft does, each one opening the exact file.

A reply whose words say a file is attached while nothing is attached is flagged on the page and in the Send dialog.
"""
from __future__ import annotations

import mimetypes
import re
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from mangotree.core.logging import logger

#: Words that say the email carries a file. "the attached invoice" in a thank-you also matches: it is only a warning.
SAYS_ATTACHED = re.compile(r"\b(attach(ed|ing|ment|ments)?|enclos(ed|ing|ure|ures))\b", re.I)

#: Outlook takes files inside the request up to about 3 MB in all (the request limit is 4 MB, and base64 adds a third).
#: A larger file goes in after, by an upload session. Outlook will not take an email larger than this in all.
INLINE_LIMIT = 2_800_000
TOTAL_LIMIT = 30_000_000

#: Things that are never a file to send: an email record, a picture inside an email's body.
NOT_A_FILE = ("email",)


def _body_only(body: str) -> str:
    """The reply's own words: the sign-off and what follows it are left out."""
    text = body or ""
    cut = re.search(r"\n(Thank you|Thanks|Regards|Best regards|Kind regards|Sincerely|Best),?\s*\n", text, re.I)
    return text[:cut.start()] if cut else text


def says_attached(body: str) -> bool:
    return bool(SAYS_ATTACHED.search(_body_only(body)))


def missing_file(d: Dict[str, Any]) -> bool:
    """The words say a file is attached and nothing is."""
    return says_attached(d.get("body") or "") and not (d.get("attachments") or [])


def entry(mongo, sha: str, by: str) -> Optional[Dict[str, Any]]:
    """One file on record, as it goes on a reply. None when it is not a file (an email, or not found)."""
    a = mongo.artifacts.find_one({"sha256": sha}, {"_id": 0, "sha256": 1, "filename": 1, "content_type": 1, "raw_size": 1,
                                                  "source_type": 1, "is_inline_image": 1})
    if not a or a.get("source_type") in NOT_A_FILE or a.get("is_inline_image"):
        return None
    name = a.get("filename") or f"{sha[:12]}"
    return {"sha256": a["sha256"], "name": name, "size": a.get("raw_size"),
            "content_type": a.get("content_type") or mimetypes.guess_type(name)[0] or "application/octet-stream", "by": by}


def merged(current: Sequence[Dict[str, Any]], more: Iterable[Optional[Dict[str, Any]]]) -> List[Dict[str, Any]]:
    """The list with the new files added at the end, each file once."""
    out = list(current or [])
    have = {a["sha256"] for a in out}
    for a in more:
        if a and a["sha256"] not in have:
            out.append(a)
            have.add(a["sha256"])
    return out


def from_refs(mongo, resolve, refs: Sequence[str], by: str = "writer") -> Tuple[List[Dict[str, Any]], List[str]]:
    """The model's list of files (a [sha=…] tag, a #N or a file name) as reply attachments, and the refs that are not files."""
    got: List[Dict[str, Any]] = []
    bad: List[str] = []
    for ref in refs or []:
        ref = str(ref or "").strip().strip("[]").replace("sha=", "")
        if not ref:
            continue
        try:
            sha = resolve(ref)
        except Exception:
            sha = None
        e = entry(mongo, sha, by) if sha else None
        if e:
            got = merged(got, [e])
        else:
            bad.append(ref)
    return got, bad


def contents(mongo, atts: Sequence[Dict[str, Any]]) -> List[Tuple[str, bytes, str]]:
    """(name, bytes, content type) of every file on the reply. Raises if one cannot be read: a reply
    never goes without a file it says it carries."""
    out = []
    for a in atts or []:
        raw = mongo.get_original(a["sha256"])
        if raw is None:
            raise RuntimeError(f"the file {a.get('name') or a['sha256'][:12]} could not be read from the store")
        out.append((a.get("name") or a["sha256"][:12], raw, a.get("content_type") or "application/octet-stream"))
    total = sum(len(b) for _, b, _ in out)
    if total > TOTAL_LIMIT:
        raise RuntimeError(f"the files come to {total / 1e6:.1f} MB; Outlook takes about {TOTAL_LIMIT / 1e6:.0f} MB in one email")
    return out


def graph_item(name: str, raw: bytes, ct: str) -> Dict[str, Any]:
    import base64
    return {"@odata.type": "#microsoft.graph.fileAttachment", "name": name, "contentType": ct,
            "contentBytes": base64.b64encode(raw).decode("ascii")}


def split(files: Sequence[Tuple[str, bytes, str]]) -> Tuple[List[Tuple[str, bytes, str]], List[Tuple[str, bytes, str]]]:
    """The files that fit inside the one request that makes the email, and the larger rest."""
    inline, later, used = [], [], 0
    for f in sorted(files, key=lambda x: len(x[1])):
        if used + len(f[1]) <= INLINE_LIMIT:
            inline.append(f)
            used += len(f[1])
        else:
            later.append(f)
    order = {id(f): i for i, f in enumerate(files)}
    return sorted(inline, key=lambda f: order[id(f)]), sorted(later, key=lambda f: order[id(f)])


def upload_large(session, base: str, headers: Dict[str, str], message_id: str, name: str, raw: bytes, ct: str, timeout: int) -> None:
    """A file too large to go inside the request, put on the email by an upload session (Graph's way for 3–150 MB)."""
    from urllib.parse import quote
    r = session.post(f"{base}/messages/{quote(message_id)}/attachments/createUploadSession", headers=headers, timeout=timeout,
                     json={"AttachmentItem": {"attachmentType": "file", "name": name, "size": len(raw), "contentType": ct}})
    if r.status_code != 201:
        raise RuntimeError(f"Outlook would not take the file {name} (HTTP {r.status_code})")
    url = r.json()["uploadUrl"]
    step = 320 * 1024 * 12                          # chunks must be multiples of 320 KiB
    for start in range(0, len(raw), step):
        part = raw[start:start + step]
        # The upload URL carries its own permission: no Authorization header on these.
        p = session.put(url, data=part, timeout=timeout, headers={"Content-Length": str(len(part)), "Content-Type": "application/octet-stream",
                                                                  "Content-Range": f"bytes {start}-{start + len(part) - 1}/{len(raw)}"})
        if p.status_code not in (200, 201, 202):
            raise RuntimeError(f"Outlook stopped taking the file {name} (HTTP {p.status_code})")


def count_on(session, base: str, headers: Dict[str, str], message_id: str, timeout: int) -> int:
    """How many files the email in Outlook really carries (read back before it is sent)."""
    from urllib.parse import quote
    r = session.get(f"{base}/messages/{quote(message_id)}/attachments?$select=id,name,isInline", headers=headers, timeout=timeout)
    if r.status_code != 200:
        return -1
    return sum(1 for a in r.json().get("value") or [] if not a.get("isInline"))


def note_line(d: Dict[str, Any]) -> str:
    return ("The email says a file is attached, but nothing is attached to it. Attach the file below, "
            "or take those words out before it goes.") if missing_file(d) else ""


def log_bad(draft_id: str, bad: Sequence[str]) -> None:
    if bad:
        logger.info("draft %s: the writer named files that are not on record: %s", draft_id, ", ".join(bad)[:300])
