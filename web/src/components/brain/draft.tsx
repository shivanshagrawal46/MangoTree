"use client";

/* A reply that is written and waiting. Read it, change a word if needed, and then one of:
     Send          — it goes out now, from Rakesh Sir's mailbox, to the people it is addressed to
                     (his press only, and asked once more before it goes: it cannot be taken back);
     Send to team  — it is handed to one or more of Manjunath Sir, JP Sir, Shivansh and Payeal Ma'am:
                     it moves to their list, an email with the whole reply goes to them, and it stays
                     on the list until it has gone out;
     Put in Outlook Drafts, Copy — as before, for sending by hand.
   Every reply says whom it is for ("For Manjunath Sir"). Rakesh Sir can send any of them (2026-11-30); Manjunath
   Sir's login has only Copy, I sent it and Not needed: he sends from his own mailbox. */

import * as React from "react";
import Link from "next/link";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { Check, Copy, ExternalLink, Mail, MailOpen, Paperclip, RefreshCw, Send, Upload, Users, X } from "lucide-react";
import { api, subscribeJob } from "@/lib/api";
import { Badge, Button, Dialog, DialogContent, Input } from "@/components/ui";
import { useEvidence } from "@/components/evidence";
import { useUser } from "@/components/providers";
import { ago, cn, fmtDate, fmtET } from "@/lib/utils";
import { OWNER_LABEL, errText, type Draft, type HandTo, type Person, type Verification } from "@/lib/brain";
import { copyText } from "@/components/email-draft";

function people(list: Person[] | undefined) {
  return (list || []).map((p) => (p.name && p.name !== p.email ? `${p.name}${p.email ? ` <${p.email}>` : ""}` : p.email || p.name || "")).filter(Boolean).join(", ");
}

/* The site is reached over plain HTTP, where the browser's clipboard API does not exist: copyText falls back to the selection copy. */
const copy = (text: string) => copyText(text);

/* Send answers at once (2026-12-01: "it should be a second, like Gmail"): the server marks the reply as on its way and
   Outlook sends it behind. This follows it to the end, even after the page has moved on, and says "Sent" — or why not. */
function followSend(id: string, to: string, onEnd: () => void) {
  const toastId = `send-${id}`;
  toast.loading(`Sending to ${to}…`, { id: toastId });
  const started = Date.now();
  const look = async () => {
    try {
      const d = await api.get<Draft>(`/brain/drafts/${id}`);
      if (d.status === "sent") {
        toast.success(`Sent to ${to}`, { id: toastId, description: d.closed_note?.includes("as a new email") ? "It went as a new email, not inside the conversation." : undefined });
        onEnd(); return;
      }
      if (d.send_try?.error && !d.sending) {
        toast.error("Not sent", { id: toastId, description: d.send_try.error, duration: 20_000, action: { label: "Open", onClick: () => window.location.assign(`/replies/${id}`) } });
        onEnd(); return;
      }
    } catch { /* keep looking */ }
    if (Date.now() - started > 180_000) { toast.message("Still sending", { id: toastId, description: "Outlook has not answered yet. Look in Sent Items in a minute." }); onEnd(); return; }
    setTimeout(look, 1200);
  };
  setTimeout(look, 1200);
}

export function useDraftRefresh() {
  const qc = useQueryClient();
  return React.useCallback(() => {
    qc.invalidateQueries({ queryKey: ["brain", "home"] });
    qc.invalidateQueries({ queryKey: ["brain", "drafts"] });
    qc.invalidateQueries({ queryKey: ["brain", "counts"] });
    qc.invalidateQueries({ queryKey: ["brain", "property"] });
  }, [qc]);
}

/* The email being answered, shown above the reply (asked for on 2026-11-21: "we should see the email
   that came, to know what we are replying for"). Its own words only — what it quotes from earlier
   messages is left out — in a box that scrolls, with the whole email one click away. */
function Incoming({ o, onOpen, roomy }: { o: NonNullable<Draft["original"]>; onOpen: () => void; roomy?: boolean }) {
  const [all, setAll] = React.useState(false);
  const text = (o.body || "").trim();
  const long = text.length > 900 || text.split("\n").length > 12;
  return (
    <div className="mb-3">
      <div className="mb-1 flex flex-wrap items-baseline justify-between gap-x-3 gap-y-0.5">
        <div className="text-[11.5px] font-medium text-muted">The email you are replying to</div>
        <button type="button" onClick={onOpen} className="text-[12px] font-medium text-accent hover:underline">Open the whole email</button>
      </div>
      <div className="rounded-md border border-line bg-sunken/50">
        <div className="border-b border-line px-3 py-1.5 text-[12.5px]">
          <span className="font-semibold">{o.from || "—"}</span>
          <span className="text-muted"> · {fmtET(o.date, { year: true })}</span>
          <div className="truncate text-muted">{o.subject || "(no subject)"}</div>
        </div>
        <div className={cn("whitespace-pre-wrap px-3 py-2", roomy ? "text-[15px] leading-[1.65]" : "text-[13px] leading-[1.6]", !all && (roomy ? "max-h-[260px] overflow-y-auto" : "max-h-[190px] overflow-y-auto"))}>{text || "(This email has no words of its own. Open the whole email to see what it carried.)"}</div>
        {((o.attachments || []).length > 0 || long) && (
          <div className="flex flex-wrap items-baseline justify-between gap-x-3 border-t border-line px-3 py-1.5 text-[12px] text-muted">
            <span className="min-w-0 truncate">{(o.attachments || []).length > 0 ? `Attached: ${(o.attachments || []).join(", ")}` : ""}</span>
            {long && <button type="button" onClick={() => setAll((v) => !v)} className="font-medium text-accent hover:underline">{all ? "Show less" : "Show all of it"}</button>}
          </div>
        )}
      </div>
    </div>
  );
}

/* roomy: the reply on its own page (2026-12-01: "the email font should be large and take the whole width of the screen"). */
export function DraftCard({ draft, compact, onChange, showProperty = true, roomy }: { draft: Draft; compact?: boolean; onChange?: (d: Draft) => void; showProperty?: boolean; roomy?: boolean }) {
  const [d, setD] = React.useState<Draft>(draft);
  const [body, setBody] = React.useState(draft.body || "");
  const [subject, setSubject] = React.useState(draft.subject || "");
  const [busy, setBusy] = React.useState<string | null>(null);
  const [redo, setRedo] = React.useState(false);
  const [instruction, setInstruction] = React.useState("");
  const [open, setOpen] = React.useState(!compact);
  const refresh = useDraftRefresh();
  const evidence = useEvidence();
  const { user } = useUser();
  const qc = useQueryClient();
  const [ask, setAsk] = React.useState<"send" | "team" | null>(null);
  // The email it answers comes with a single draft, not with a list of them: fetched when the card is opened.
  const whole = useQuery({ queryKey: ["brain", "draft-original", draft.draft_id], queryFn: () => api.get<Draft>(`/brain/drafts/${draft.draft_id}`),
    enabled: open && !!draft.reply_to_sha && !draft.original, staleTime: 10 * 60_000 });
  const original = draft.original || whole.data?.original;

  // When the draft changes underneath (the chat revised it, or it was sent), take the new version.
  const [seen, setSeen] = React.useState(draft);
  if (draft !== seen && (draft.draft_id !== seen.draft_id || draft.body !== seen.body || draft.subject !== seen.subject || draft.status !== seen.status)) {
    setSeen(draft); setD(draft); setBody(draft.body || ""); setSubject(draft.subject || "");
  }

  const patch = async (fields: Partial<Draft>, label?: string) => {
    setBusy(label || "save");
    try {
      const next = await api.patch<Draft>(`/brain/drafts/${d.draft_id}`, fields);
      setD(next); onChange?.(next); refresh();
      return next;
    } catch (e) { toast.error(errText(e, "Could not save")); } finally { setBusy(null); }
  };
  const saveIfChanged = () => {
    if (body.trim() !== (d.body || "").trim() || subject.trim() !== (d.subject || "").trim()) patch({ body, subject });
  };
  const toOutlook = async () => {
    setBusy("outlook");
    try {
      if (body.trim() !== (d.body || "").trim() || subject.trim() !== (d.subject || "").trim()) await api.patch<Draft>(`/brain/drafts/${d.draft_id}`, { body, subject });
      const info = await api.post<Draft["outlook"]>(`/brain/drafts/${d.draft_id}/outlook`);
      setD((cur) => ({ ...cur, outlook: info })); refresh();
      toast.success(info?.as_reply ? "It is in your Outlook Drafts, as a reply in the same conversation" : "It is in your Outlook Drafts");
    } catch (e) { toast.error(errText(e, "Could not reach Outlook")); } finally { setBusy(null); }
  };
  const rewrite = () => {
    setBusy("redo");
    api.post<{ job_id: string }>(`/brain/drafts/${d.draft_id}/redo`, { instruction }).then(({ job_id }) => {
      subscribeJob(job_id, (e) => {
        if (e.kind === "result" && e.data?.draft_id) { setD(e.data); setBody(e.data.body || ""); setSubject(e.data.subject || ""); onChange?.(e.data); }
        if (e.kind === "result" && e.data?.needed === false) toast.message("No reply seems needed", { description: e.data?.note });
        if (e.kind === "error") toast.error(e.data?.error || "Rewrite failed");
      }, () => { setBusy(null); setRedo(false); setInstruction(""); refresh(); });
    }).catch((e) => { toast.error(errText(e)); setBusy(null); });
  };

  const changed = () => body.trim() !== (d.body || "").trim() || subject.trim() !== (d.subject || "").trim();
  /* Send: what is on the screen goes out now, from Rakesh Sir's mailbox, inside the conversation it answers. */
  const send = async () => {
    setBusy("send");
    try {
      if (changed()) await api.patch<Draft>(`/brain/drafts/${d.draft_id}`, { body, subject });
      const next = await api.post<Draft>(`/brain/drafts/${d.draft_id}/send`);
      setAsk(null); setD(next);
      const after = () => { refresh(); qc.invalidateQueries({ queryKey: ["brain", "myday"] }); qc.invalidateQueries({ queryKey: ["brain", "draft"] }); };
      after();
      followSend(d.draft_id, (next.to || []).map((t) => t.name || t.email).join(", "), after);
      onChange?.(next);
    } catch (e) { toast.error(errText(e, "Could not send it")); } finally { setBusy(null); }
  };
  /* Send to team: the reply moves to their list and an email with the whole of it goes to them. */
  const toTeam = async (people: HandTo[], note: string) => {
    setBusy("team");
    try {
      if (changed()) await api.patch<Draft>(`/brain/drafts/${d.draft_id}`, { body, subject });
      const next = await api.post<Draft>(`/brain/drafts/${d.draft_id}/team`, { to: people.map((p) => p.person), note });
      setAsk(null); setD(next); refresh(); qc.invalidateQueries({ queryKey: ["brain", "myday"] });
      toast.success(`Sent to ${people.map((p) => p.name).join(", ")}`, { description: "It is on their list now, and an email with the reply is on its way to them." });
      onChange?.(next);
    } catch (e) { toast.error(errText(e, "Could not send it to the team")); } finally { setBusy(null); }
  };

  const done = d.status !== "ready";
  // The words on the screen say "attached" and nothing is attached.
  const missing = saysAttached(body) && !(d.attachments || []).length;
  const names = (d.properties || []).map((p) => p.name).join(" · ");
  // Whom the reply is for (2026-11-30): "For Manjunath Sir", "For Rakesh Sir".
  const forNames = d.for_names?.length ? d.for_names : [OWNER_LABEL[d.sender || "rakesh"] || d.sender || "Rakesh Sir"];
  // Manjunath Sir's login has no Send, Send to team or Put in Outlook: he copies the reply and sends it
  // from his own mailbox, then presses "I sent it" (2026-11-30). The server refuses the same.
  // The one exception: the weekly update's questions to Wes and Kelly, which he may review and send himself (2026-12-01).
  const weeklyByManju = user?.role === "operations" && d.origin === "weekly";
  const copyOnly = user?.role === "operations" && !weeklyByManju;
  // Why Send is switched off on this reply, in words (the server refuses for the same reasons). Rakesh Sir can
  // send ANY written reply — one for Manjunath Sir, one out of date (the Send dialog warns) — 2026-11-30.
  const noSend = user?.role !== "ceo" && !weeklyByManju ? "Only Rakesh Sir can send from his mailbox"
    : !(d.to || []).some((t) => t.email) ? "Nobody is in To" : "";
  return (
    <div className="rounded-lg border border-line bg-elev overflow-hidden">
      <button type="button" onClick={() => setOpen((v) => !v)} className="w-full text-left px-4 pt-3 pb-2.5 flex items-start gap-3">
        <div className={cn("h-8 w-8 rounded-xl grid place-items-center shrink-0", done ? "bg-sunken text-muted" : "bg-accent-soft text-accent")}><Mail size={15} /></div>
        <div className="min-w-0 flex-1">
          <div className={cn("font-semibold leading-snug truncate", roomy ? "text-[16px]" : "text-[13.5px]")}>{subject || "(no subject)"}</div>
          {d.in_reply_to?.subject && (
            <div className="text-xs mt-0.5 truncate"><span className="font-medium text-fg">Answers the email from {d.in_reply_to.from_name || (d.in_reply_to.from || [])[0] || "—"}</span>
              <span className="text-muted"> of {fmtET(d.in_reply_to.date)} — “{d.in_reply_to.subject}”</span></div>
          )}
          <div className="text-xs text-muted mt-0.5 truncate">To {people(d.to) || "—"}{d.cc?.length ? ` · cc ${people(d.cc)}` : ""}{d.bcc?.length ? ` · bcc ${people(d.bcc)}` : ""}</div>
          <div className="mt-1 flex flex-wrap items-center gap-1.5 text-[11px] text-faint">
            {d.status === "ready" && <Badge tone="accent">For {forNames.join(", ")}</Badge>}
            {showProperty && names && <Badge>{names}</Badge>}
            {d.status === "sent" && <Badge tone="good"><Check size={10} /> {d.sent_by ? `Sent by ${d.sent_by}` : "Sent"}{d.sent_at ? ` · ${fmtDate(d.sent_at, "d MMM")}` : ""}{d.kept_ratio != null ? ` · ${Math.round(d.kept_ratio * 100)}% as written` : ""}</Badge>}
            {d.status === "sent" && d.auto_closed && <Badge>Closed automatically</Badge>}
            {d.status === "ready" && d.answer_check?.status === "not_answered" && <Badge tone="info">No reply sent yet{d.answer_check.checked_at ? ` · checked ${ago(d.answer_check.checked_at)}` : ""}</Badge>}
            {d.status === "dismissed" && <Badge>Dismissed</Badge>}
            {d.status === "superseded" && <Badge>Replaced by a newer draft</Badge>}
            {d.status === "ready" && d.urgency === "today" && <Badge tone="high">Reply today</Badge>}
            {d.status === "ready" && (d.team?.names?.length || 0) > 0 && <Badge tone="accent"><Users size={10} /> With {d.team!.names.join(", ")}{d.team!.by_name ? ` · sent by ${d.team!.by_name}` : ""}{d.team!.at ? ` · ${fmtET(d.team!.at)}` : ""}</Badge>}
            {d.outlook?.saved_at && d.outlook.as_reply && <Badge tone="good">In Outlook — reply all, in the conversation</Badge>}
            {d.outlook?.saved_at && !d.outlook.as_reply && <Badge tone="high">In Outlook — as a new email, not in the conversation</Badge>}
            <span>written {ago(d.created_at)}</span>
          </div>
        </div>
      </button>

      {open && (
        <div className="px-4 pb-3">
          {done && d.closed_note && (
            <div className="mb-2.5 rounded-xl bg-good-soft/70 border border-good/25 px-3 py-2 text-[12.5px] leading-relaxed">
              <span className="font-semibold text-good">{d.answered_before_draft ? "This had already been answered. " : "Sent and done. "}</span>{d.closed_note}
              {d.sent_sha && <button type="button" onClick={() => evidence.open({ sha: d.sent_sha! })} className="ml-2 underline text-good">See what was sent</button>}
            </div>
          )}
          {!done && d.sending && <div className="mb-2.5 text-[12.5px] text-muted">Sending… it is on its way from Rakesh Sir&apos;s mailbox.</div>}
          {!done && !d.sending && d.send_try?.error && (
            <div className="mb-2.5 rounded-xl bg-critical-soft border border-critical/30 px-3 py-2 text-[12.5px] leading-relaxed">
              <span className="font-semibold text-critical">Not sent. </span>{d.send_try.error}
            </div>
          )}
          {d.stale?.why && !done && (
            <div className="mb-2.5 rounded-xl bg-critical-soft border border-critical/30 px-3 py-2 text-[12.5px] leading-relaxed">
              <span className="font-semibold text-critical">Do not send this as it is. </span>{d.stale.why} Rewrite it before sending.
              {d.reply_to_sha && d.origin !== "chat" && <button type="button" onClick={rewrite} disabled={busy === "redo"} className="ml-2 underline text-critical">{busy === "redo" ? "Rewriting…" : "Rewrite now"}</button>}
            </div>
          )}
          {!done && d.verification && <Checked v={d.verification} figures={d.checks?.not_found} />}
          {!done && !d.verification && d.origin !== "chat" && d.origin !== "weekly" && (
            <div className="mb-2.5 rounded-xl bg-high-soft/70 border border-high/20 px-3 py-2 text-[12.5px] leading-relaxed">
              <span className="font-semibold text-high">Not yet checked. </span>This draft was written before the statement-by-statement check was added. Rewrite it before relying on it.
              {d.reply_to_sha && <button type="button" onClick={rewrite} disabled={busy === "redo"} className="ml-2 underline text-high">{busy === "redo" ? "Rewriting…" : "Rewrite and check now"}</button>}
            </div>
          )}
          {ownNote(d.note) && !done && (
            <div className="mb-2.5 rounded-xl bg-high-soft/70 border border-high/20 px-3 py-2 text-[12.5px] leading-relaxed text-fg whitespace-pre-line">
              <span className="font-semibold text-high">Before you send: </span>{ownNote(d.note)}
            </div>
          )}
          {original && <Incoming o={original} roomy={roomy} onOpen={() => evidence.open({ sha: original.sha256 })} />}
          {original && <div className="mb-1 text-[11.5px] font-medium text-muted">Your reply</div>}
          {/* A reply that has gone (or was set aside) can still be read and copied in full: its words stay dark,
              the boxes only stop taking changes. (A switched-off box is drawn in pale grey by the browser.) */}
          <Input value={subject} onChange={(e) => setSubject(e.target.value)} onBlur={saveIfChanged} readOnly={done} className={cn("mb-2 font-medium text-fg", roomy ? "h-10 text-[15px]" : "text-[13px]")} aria-label="Subject" />
          <Body value={body} onChange={setBody} onBlur={saveIfChanged} readOnly={done} roomy={roomy} />
          <Files d={d} done={done} missing={missing} roomy={roomy} onChange={(next) => { setD(next); onChange?.(next); refresh(); }} />
          {redo && (
            <div className="mt-2 flex gap-2">
              <Input autoFocus value={instruction} onChange={(e) => setInstruction(e.target.value)} placeholder="What should change? e.g. firmer on the insurance, drop the second paragraph"
                onKeyDown={(e) => { if (e.key === "Enter") rewrite(); }} />
              <Button variant="primary" onClick={rewrite} disabled={busy === "redo"}>{busy === "redo" ? "Rewriting…" : "Rewrite"}</Button>
            </div>
          )}
          <div className="mt-2.5 flex flex-wrap items-center gap-1.5">
            {!done && (
              <>
                {!copyOnly && (
                  <>
                    <Button size="sm" variant="primary" onClick={() => setAsk("send")} disabled={!!busy || !!noSend}><Send size={13} /> {busy === "send" ? "Sending…" : "Send"}</Button>
                    {!weeklyByManju && <Button size="sm" onClick={() => setAsk("team")} disabled={!!busy}><Users size={13} /> {busy === "team" ? "Sending…" : "Send to team"}</Button>}
                    {!weeklyByManju && <Button size="sm" onClick={toOutlook} disabled={!!busy}><MailOpen size={13} /> {busy === "outlook" ? "Placing…" : d.outlook?.saved_at ? "Update in Outlook Drafts" : "Put in Outlook Drafts"}</Button>}
                  </>
                )}
                <Button size="sm" onClick={async () => { if (await copy(`Subject: ${subject}\n\n${unbold(body)}`)) toast.success("Copied"); }}><Copy size={13} /> Copy</Button>
                {d.reply_to_sha && d.origin !== "chat" && <Button size="sm" variant="ghost" onClick={() => setRedo((v) => !v)}><RefreshCw size={13} /> Rewrite</Button>}
                <Button size="sm" variant="ghost" onClick={() => patch({ status: "sent" }, "sent").then(() => toast.success("Marked as sent"))}><Check size={13} /> I sent it</Button>
                <Button size="sm" variant="ghost" onClick={() => patch({ status: "dismissed" }, "dismiss")}><X size={13} /> Not needed</Button>
              </>
            )}
            {done && <Button size="sm" variant="ghost" onClick={() => patch({ status: "ready" })}>Reopen</Button>}
            <span className="flex-1" />
            {d.outlook?.web_link && <a href={d.outlook.web_link} target="_blank" rel="noreferrer" className="text-xs text-accent hover:underline flex items-center gap-1"><ExternalLink size={11} /> Open in Outlook</a>}
            {d.outlook?.saved_at && !d.outlook.as_reply && d.outlook.why_not && <span className="basis-full text-[11.5px] text-high">Saved as a new email because {d.outlook.why_not}.</span>}
            {!done && weeklyByManju && <span className="basis-full text-[12px] text-faint">Send goes from Rakesh Sir&apos;s mailbox as written, with you in copy and JP Sir in Bcc.</span>}
            {!done && copyOnly && <span className="basis-full text-[12px] text-faint">Copy it, send it from your own mailbox with Rakesh Sir in copy and JP Sir in Bcc, then press I sent it.</span>}
            {!done && !copyOnly && noSend && <span className="basis-full text-[12px] text-faint">Send is off here: {noSend.charAt(0).toLowerCase() + noSend.slice(1)}.</span>}
            {d.reply_to_sha && !original && <button type="button" onClick={() => evidence.open({ sha: d.reply_to_sha! })} className="text-xs text-accent hover:underline">See the email it answers</button>}
          </div>
          {d.lookups?.length ? <div className="mt-2 text-[11px] text-faint">Looked at: {d.lookups.slice(0, 3).join("; ")}</div> : null}
        </div>
      )}

      <Dialog open={ask === "send"} onOpenChange={(o) => !o && busy !== "send" && setAsk(null)}>
        <DialogContent title="Send this reply now?" description={`It goes from Rakesh Sir's mailbox, ${d.reply_to_sha ? "as a reply in the same conversation" : "as a new email"}. Once sent it cannot be taken back.`}>
          <dl className="grid grid-cols-[64px_minmax(0,1fr)] gap-x-3 gap-y-1.5 text-[13px]">
            <dt className="text-muted">To</dt><dd className="break-words">{people(d.to) || "—"}</dd>
            {(d.cc || []).length > 0 && <><dt className="text-muted">Copy</dt><dd className="break-words">{people(d.cc)}</dd></>}
            {(d.bcc || []).length > 0 && <><dt className="text-muted">Bcc</dt><dd className="break-words">{people(d.bcc)}</dd></>}
            <dt className="text-muted">Subject</dt><dd className="break-words">{subject || "(no subject)"}</dd>
            <dt className="text-muted">For</dt><dd className="break-words">{forNames.join(", ")}</dd>
            <dt className="text-muted">Files</dt><dd className="break-words">{(d.attachments || []).length ? (d.attachments || []).map((f) => f.name).join(", ") : <span className="text-muted">none</span>}</dd>
          </dl>
          {missing && <div className="mt-3 rounded-md border border-critical/30 bg-critical-soft px-3 py-2 text-[12.5px] leading-relaxed"><span className="font-semibold text-critical">Nothing is attached, </span>but the email says a file is. Cancel and attach it, or take those words out.</div>}
          {!forNames.includes("Rakesh Sir") && <div className="mt-3 text-[12.5px] text-fg/80">It is written for {forNames.join(", ")}. It will go from your mailbox: check the sign-off at the end.</div>}
          {d.stale?.why && <div className="mt-3 rounded-md border border-critical/30 bg-critical-soft px-3 py-2 text-[12.5px] leading-relaxed"><span className="font-semibold text-critical">This reply is marked out of date. </span>{d.stale.why}</div>}
          {(d.verification?.open?.length || 0) > 0 && <div className="mt-3 text-[12.5px] text-high">{d.verification!.open.length} point{d.verification!.open.length === 1 ? " is" : "s are"} still marked “check before you rely on this” on this reply.</div>}
          <div className="mt-5 flex justify-end gap-2">
            <Button variant="ghost" onClick={() => setAsk(null)} disabled={busy === "send"}>Cancel</Button>
            <Button variant="primary" onClick={send} disabled={busy === "send"}><Send size={13} /> {busy === "send" ? "Sending…" : "Send now"}</Button>
          </div>
        </DialogContent>
      </Dialog>
      <Dialog open={ask === "team"} onOpenChange={(o) => !o && busy !== "team" && setAsk(null)}>
        <DialogContent title="Send to team" description="It moves to their list and an email with the whole reply goes to them. Nothing goes to the people the reply is addressed to.">
          {ask === "team" && <TeamPick already={d.team?.to || []} busy={busy === "team"} onCancel={() => setAsk(null)} onSend={toTeam} />}
        </DialogContent>
      </Dialog>
    </div>
  );
}

/* Who the reply is handed to: one or more of the four, and a line to go with it if wanted. */
function TeamPick({ already, busy, onCancel, onSend }: { already: string[]; busy: boolean; onCancel: () => void; onSend: (people: HandTo[], note: string) => void }) {
  const q = useQuery({ queryKey: ["brain", "team-for-replies"], queryFn: () => api.get<HandTo[]>("/brain/team-for-replies"), staleTime: Infinity });
  const [picked, setPicked] = React.useState<string[]>(already);
  const [note, setNote] = React.useState("");
  const all = q.data || [];
  const flip = (p: string) => setPicked((cur) => (cur.includes(p) ? cur.filter((x) => x !== p) : [...cur, p]));
  return (
    <div className="space-y-4">
      <div>
        <div className="mb-1.5 text-[12px] font-medium text-muted">Who <span className="font-normal text-faint">(one or more)</span></div>
        <div className="flex flex-wrap gap-2">
          {all.map((p) => {
            const on = picked.includes(p.person);
            return (
              <button key={p.person} type="button" role="checkbox" aria-checked={on} onClick={() => flip(p.person)}
                className={cn("inline-flex h-8 items-center gap-2 rounded-lg border px-3 text-[13px] transition-colors", on ? "border-accent bg-accent-soft font-medium text-accent" : "border-line-strong/70 text-fg hover:bg-hover")}>
                <span className={cn("grid h-4 w-4 place-items-center rounded border", on ? "border-accent bg-accent text-white" : "border-line-strong bg-elev")}>{on && <Check size={11} strokeWidth={3} />}</span>
                {p.name}
              </button>
            );
          })}
        </div>
      </div>
      <div>
        <div className="mb-1.5 text-[12px] font-medium text-muted">A line for them <span className="font-normal text-faint">(optional)</span></div>
        <Input value={note} onChange={(e) => setNote(e.target.value)} placeholder="e.g. Check the amount with Wes before it goes" maxLength={300} />
      </div>
      <div className="flex justify-end gap-2">
        <Button variant="ghost" onClick={onCancel} disabled={busy}>Cancel</Button>
        <Button variant="primary" disabled={busy || picked.length === 0} onClick={() => onSend(all.filter((p) => picked.includes(p.person)), note.trim())}><Users size={13} /> {busy ? "Sending…" : "Send to team"}</Button>
      </div>
    </div>
  );
}

/* Bold in a reply (2026-12-03: "we also require bold if we need to bold anything"). The words are kept as plain text
   and a bold run as **words** on one line — the server's rule (drafts.BOLD) — so the writer, the checks and the
   comparison with what was sent all keep working on text. The box shows the bold, and it goes out as bold. */
const BOLD = /\*\*(?=\S)([^\n]+?)(?<=\S)\*\*/g;
export const unbold = (t: string) => (t || "").replace(BOLD, "$1");
const esc = (t: string) => t.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
function toHtml(text: string) {
  const h = esc(text || "").replace(BOLD, "<b>$1</b>").replace(/\n/g, "<br>");
  return text.endsWith("\n") ? h + "<br>" : h; // a last line break needs a second one to show
}
/** The box's contents back to text: <b>/<strong>/bold style become **…**, kept to one line and with spaces outside the marks. */
function fromDom(root: HTMLElement) {
  const walk = (n: Node, inBold: boolean): string => {
    if (n.nodeType === Node.TEXT_NODE) return (n.textContent || "").replace(/ /g, " ");
    if (!(n instanceof HTMLElement)) return "";
    if (n.tagName === "BR") return "\n";
    const w = n.style.fontWeight;
    const bold = !inBold && (n.tagName === "B" || n.tagName === "STRONG" || w === "bold" || Number(w) >= 600);
    let inner = Array.from(n.childNodes).map((c) => walk(c, inBold || bold)).join("");
    if (bold) inner = inner.split("\n").map((s) => { const m = s.match(/^(\s*)(.*?)(\s*)$/)!; return m[2] ? `${m[1]}**${m[2]}**${m[3]}` : s; }).join("\n");
    if ((n.tagName === "DIV" || n.tagName === "P") && n !== root) return (n.previousSibling ? "\n" : "") + inner;
    return inner;
  };
  let t = walk(root, false);
  if (root.lastChild instanceof HTMLElement && root.lastChild.tagName === "BR" && t.endsWith("\n")) t = t.slice(0, -1);
  return t.replace(/\*\*\*\*/g, "");
}

/* The reply's words. It grows with its text by itself, so typing never makes the page jump (2026-12-03: "whenever
   we click in the draft email to write in, it automatically scrolls down" — the old box shrank to nothing and grew
   back on every key, and the page's scroll was cut short each time). */
function Body({ value, onChange, onBlur, readOnly, roomy }: { value: string; onChange: (t: string) => void; onBlur: () => void; readOnly: boolean; roomy?: boolean }) {
  const el = React.useRef<HTMLDivElement>(null);
  const mine = React.useRef<string | null>(null);
  // Text from outside (a rewrite, another version) is drawn again; the box's own typing is not, so the cursor stays put.
  React.useLayoutEffect(() => { if (el.current && value !== mine.current) { el.current.innerHTML = toHtml(value); mine.current = value; } }, [value]);
  const changed = () => { if (!el.current) return; const t = fromDom(el.current); mine.current = t; onChange(t); };
  const bold = () => { el.current?.focus({ preventScroll: true }); document.execCommand("styleWithCSS", false, "false"); document.execCommand("bold"); changed(); };
  return (
    <div className="rounded-lg border border-line bg-elev focus-within:border-accent">
      {!readOnly && (
        <div className="flex items-center gap-1 border-b border-line px-1.5 py-1">
          <button type="button" onMouseDown={(e) => { e.preventDefault(); bold(); }} title="Bold (Ctrl+B)" aria-label="Bold"
            className="grid h-7 w-7 place-items-center rounded text-[14px] font-bold text-muted hover:bg-hover hover:text-fg">B</button>
          <span className="text-[11.5px] text-faint">Select words and press B, or Ctrl+B</span>
        </div>
      )}
      <div ref={el} contentEditable={!readOnly} suppressContentEditableWarning role="textbox" aria-multiline aria-label="Email text" spellCheck
        onInput={changed} onBlur={onBlur}
        onKeyDown={(e) => {
          if (e.key === "Enter" && !e.nativeEvent.isComposing) { e.preventDefault(); document.execCommand("insertLineBreak"); changed(); }
          if ((e.ctrlKey || e.metaKey) && (e.key === "i" || e.key === "u")) e.preventDefault(); // bold only: the email is sent as plain text with bold
        }}
        onPaste={(e) => { e.preventDefault(); document.execCommand("insertText", false, e.clipboardData.getData("text/plain")); changed(); }}
        onDrop={(e) => e.preventDefault()}
        className={cn("min-h-[120px] w-full whitespace-pre-wrap break-words text-fg focus:outline-none [&_b]:font-bold [&_strong]:font-bold",
          roomy ? "px-4 py-3.5 text-[16px] leading-[1.7]" : "px-3.5 py-3 text-[13px] leading-[1.65]")} />
    </div>
  );
}

/* Files that go with the reply (2026-12-01: "if we are drafting any email saying attachments it should already have the
   attachments attached and we could see, as in the Gmail draft emails"). Each opens the exact file that will be sent. */
const SAYS_ATTACHED = /\b(attach(ed|ing|ment|ments)?|enclos(ed|ing|ure|ures))\b/i;
/** Its own words (the sign-off and after left out) say a file is attached. Same rule as the server's. */
export function saysAttached(body: string) {
  const cut = body.search(/\n(Thank you|Thanks|Regards|Best regards|Kind regards|Sincerely|Best),?\s*\n/i);
  return SAYS_ATTACHED.test(cut >= 0 ? body.slice(0, cut) : body);
}
function size(n?: number | null) {
  if (!n) return "";
  return n >= 1_000_000 ? `${(n / 1_000_000).toFixed(1)} MB` : `${Math.max(1, Math.round(n / 1000))} KB`;
}

function Files({ d, done, missing, roomy, onChange }: { d: Draft; done: boolean; missing: boolean; roomy?: boolean; onChange: (d: Draft) => void }) {
  const [busy, setBusy] = React.useState(false);
  const [pick, setPick] = React.useState(false);
  const input = React.useRef<HTMLInputElement>(null);
  const files = d.attachments || [];
  const run = async (p: Promise<Draft>) => {
    setBusy(true);
    try { onChange(await p); } catch (e) { toast.error(errText(e, "Could not change the files")); } finally { setBusy(false); if (input.current) input.current.value = ""; }
  };
  const upload = (list: FileList | null) => {
    if (!list?.length) return;
    const form = new FormData();
    Array.from(list).forEach((f) => form.append("files", f));
    run(api.upload<Draft>(`/brain/drafts/${d.draft_id}/attachments/upload`, form));
  };
  if (done && !files.length) return null;
  return (
    <div className="mt-2">
      {missing && !done && (
        <div className="mb-2 rounded-md border border-critical/30 bg-critical-soft px-3 py-2 text-[12.5px] leading-relaxed">
          <span className="font-semibold text-critical">Nothing is attached. </span>The email says a file is attached. Attach it below, or take those words out before it goes.
        </div>
      )}
      <div className="flex flex-wrap items-center gap-2">
        {files.map((f) => (
          <span key={f.sha256} className={cn("inline-flex max-w-full items-center gap-2 rounded-md border border-line bg-sunken/50 pl-2.5 pr-1.5", roomy ? "h-9 text-[13.5px]" : "h-8 text-[12.5px]")}>
            <Paperclip size={13} className="shrink-0 text-muted" />
            <a href={`/api/brain/drafts/${d.draft_id}/attachments/${f.sha256}`} target="_blank" rel="noreferrer" className="min-w-0 truncate font-medium text-fg hover:text-accent hover:underline" title={`Open ${f.name}`}>{f.name}</a>
            {f.size ? <span className="shrink-0 text-faint tnum">{size(f.size)}</span> : null}
            {!done && <button type="button" onClick={() => run(api.del<Draft>(`/brain/drafts/${d.draft_id}/attachments/${f.sha256}`))} disabled={busy} className="grid h-6 w-6 shrink-0 place-items-center rounded text-faint hover:bg-hover hover:text-fg" aria-label={`Remove ${f.name}`} title="Remove"><X size={12} /></button>}
          </span>
        ))}
        {!done && (
          <>
            <Button size="sm" variant="ghost" onClick={() => setPick(true)} disabled={busy || !(d.property_ids || []).length}><Paperclip size={13} /> Attach from the file</Button>
            <Button size="sm" variant="ghost" onClick={() => input.current?.click()} disabled={busy}><Upload size={13} /> {busy ? "Attaching…" : "From computer"}</Button>
            <input ref={input} type="file" multiple hidden onChange={(e) => upload(e.target.files)} />
          </>
        )}
      </div>
      <Dialog open={pick} onOpenChange={setPick}>
        <DialogContent wide title="Attach a file from the property" description="The documents on file for this property, newest first. The exact file is sent.">
          {pick && <FilePick d={d} onPick={(sha) => { setPick(false); run(api.post<Draft>(`/brain/drafts/${d.draft_id}/attachments`, { sha256: sha })); }} />}
        </DialogContent>
      </Dialog>
    </div>
  );
}

type RecordFile = { sha256: string; name: string; date?: string; size?: number; from_email?: boolean };
function FilePick({ d, onPick }: { d: Draft; onPick: (sha: string) => void }) {
  const [q, setQ] = React.useState("");
  const [term, setTerm] = React.useState("");
  React.useEffect(() => { const t = setTimeout(() => setTerm(q), 250); return () => clearTimeout(t); }, [q]);
  const list = useQuery({ queryKey: ["brain", "draft-files", d.draft_id, term], placeholderData: (p) => p,
    queryFn: () => api.get<RecordFile[]>(`/brain/drafts/${d.draft_id}/files?q=${encodeURIComponent(term)}`) });
  const on = new Set((d.attachments || []).map((a) => a.sha256));
  return (
    <div>
      <Input autoFocus value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search by file name, e.g. Modification" />
      <div className="mt-3 max-h-[55vh] overflow-y-auto rounded-md border border-line">
        {list.isLoading && <div className="px-3 py-3 text-[13px] text-muted">Loading…</div>}
        {list.data && list.data.length === 0 && <div className="px-3 py-3 text-[13px] text-muted">No file with that name on this property.</div>}
        {(list.data || []).map((f) => (
          <div key={f.sha256} className="grid grid-cols-[minmax(0,1fr)_auto_auto] items-center gap-x-4 border-b border-line px-3 py-2 text-[13px] last:border-0 sm:grid-cols-[minmax(0,1fr)_96px_56px_auto]">
            <a href={`/api/evidence/original/${f.sha256}`} target="_blank" rel="noreferrer" className="min-w-0 truncate font-medium hover:text-accent hover:underline" title={`Open ${f.name}`}>{f.name}</a>
            <span className="whitespace-nowrap text-muted">{f.date ? fmtDate(f.date, "d MMM yyyy") : ""}</span>
            <span className="hidden whitespace-nowrap text-right text-faint tnum sm:block">{size(f.size)}</span>
            <span className="text-right">
              {on.has(f.sha256) ? <span className="text-[12px] text-good">Attached</span>
                : <Button size="sm" onClick={() => onPick(f.sha256)}><Paperclip size={12} /> Attach</Button>}
            </span>
          </div>
        ))}
      </div>
    </div>
  );
}

/** The writer's own note, without the "CHECK FIRST" lines — those are shown as a list by <Checked>. */
function ownNote(note?: string) {
  const n = (note || "").trim();
  if (!n.startsWith("CHECK FIRST")) return n;
  const i = n.indexOf("\n\n");
  return i >= 0 ? n.slice(i + 2).trim() : "";
}

/** What the second reading found. Open points are shown in full; a clean check is one quiet line. */
export function Checked({ v, figures }: { v?: Verification; figures?: string[] }) {
  if (!v) return null;
  const open = v.open || [];
  const fig = figures || [];
  if (!v.ran) {
    return <div className="mb-2.5 rounded-xl bg-critical-soft border border-critical/30 px-3 py-2 text-[12.5px]"><span className="font-semibold text-critical">Not checked. </span>The second check could not be run on this, so nothing in it has been independently confirmed.</div>;
  }
  if (!open.length && !fig.length) {
    return <div className="mb-2.5 text-[11.5px] text-good flex items-center gap-1.5"><Check size={12} /> Checked against the records: {v.statements_checked} statement{v.statements_checked === 1 ? "" : "s"}{v.corrected ? `, ${v.corrected} corrected before you saw it` : ""}, nothing left open.</div>;
  }
  return (
    <div className="mb-2.5 rounded-xl bg-critical-soft/70 border border-critical/30 px-3 py-2.5 text-[12.5px] leading-relaxed">
      <div className="font-semibold text-critical">Check before you rely on this{v.corrected ? ` (${v.corrected} other point${v.corrected === 1 ? " was" : "s were"} already corrected)` : ""}</div>
      <ul className="mt-1.5 space-y-2">
        {open.map((p, i) => (
          <li key={i}>
            <div className="font-medium">{p.label}: <span className="font-normal italic">“{p.statement}”</span></div>
            <div className="text-muted">{p.record_shows}</div>
          </li>
        ))}
        {fig.length > 0 && <li><div className="font-medium">Not found word for word in the records</div><div className="text-muted">{fig.join(", ")} — a calculation, or to be confirmed.</div></li>}
      </ul>
    </div>
  );
}

/** One line per waiting reply — for the home page and the property panel. */
export function DraftRow({ draft, onOpen }: { draft: Draft; onOpen: () => void }) {
  const names = (draft.properties || []).map((p) => p.name).join(" · ");
  return (
    <button type="button" onClick={onOpen} className="w-full text-left px-4 py-3 flex items-start gap-3 hover:bg-sunken/60 transition">
      <div className="h-8 w-8 rounded-xl bg-accent-soft text-accent grid place-items-center shrink-0"><Mail size={15} /></div>
      <div className="min-w-0 flex-1">
        <div className="flex items-center gap-2">
          <span className="text-[13.5px] font-semibold truncate">{draft.subject}</span>
          {draft.urgency === "today" && <Badge tone="high">Today</Badge>}
          {draft.stale?.why && <Badge tone="critical">Out of date</Badge>}
          {(draft.verification?.open?.length || 0) > 0 && <Badge tone="high">{draft.verification!.open.length} to check</Badge>}
        </div>
        <div className="text-xs text-muted mt-0.5 truncate">{draft.in_reply_to?.from_name ? `Answers ${draft.in_reply_to.from_name}'s email of ${fmtDate(draft.in_reply_to.date, "d MMM")}` : `To ${people(draft.to)}`}{names ? ` · ${names}` : ""}</div>
        <div className="text-[12.5px] text-muted mt-1 line-clamp-2 leading-relaxed">{unbold(draft.body || "").replace(/\s+/g, " ").slice(0, 220)}</div>
      </div>
      <span className="text-[11px] text-faint shrink-0 mt-0.5">{ago(draft.created_at)}</span>
    </button>
  );
}

export function DraftsLink({ count }: { count: number }) {
  if (!count) return null;
  return <Link href="/replies" className="text-xs text-accent hover:underline">All {count} drafts</Link>;
}
