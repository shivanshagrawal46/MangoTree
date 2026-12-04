"use client";

/* The photos of the house, on the quick check. Laid out to be understood in one look
   (research of 4 Dec 2026: inspection-report summaries such as Spectora and HomeGauge,
   condition lists such as Encompass, NN/g on scanning):
   - a header with the system's word and ONE sentence;
   - count chips, one per kind of finding; a chip chooses the list shown;
   - problems first, the worst first, each as a card with its photos beside the words;
   - everything else (the proposal line by line, room by room, all photos) one click away.
   The reading is one look by Opus 5.5 at every photo together with the builder's proposal.
   It never changes the answer of the rules by itself: a person decides. */

import * as React from "react";
import { toast } from "sonner";
import { subscribeJob } from "@/lib/api";
import { Button } from "@/components/ui";
import { cn } from "@/lib/utils";
import { day, errText, uw, type PhotoReview, type UwFile } from "@/lib/uw";
import { Panel, Status, td, th, type Tone } from "./bits";

const TONE: Record<PhotoReview["matches"], Tone> = { matches: "pass", look: "look", does_not_match: "fail" };
const VERDICT: Record<string, string> = { needed: "Needed", partly_needed: "Partly needed", already_done: "Already done", cannot_see: "Cannot be seen" };
const LIVES: Record<string, string> = { vacant: "Looks empty", signs_someone_lives_there: "Someone may live there", cannot_tell: "Cannot tell if anyone lives there" };
const SEV: Record<string, { word: string; cls: string }> = {
  high: { word: "High", cls: "bg-critical-soft text-critical" }, medium: { word: "Medium", cls: "bg-high-soft text-high" }, low: { word: "Low", cls: "bg-sunken text-muted" },
};
const IN: Record<string, string> = { yes: "In the proposal", partly: "Partly in the proposal", no: "Not in the proposal", no_proposal: "No proposal on record" };
type Tab = "flags" | "missing" | "done" | "lines" | "rooms" | "unseen" | "ask" | "all";

export function PhotosBlock({ f, save }: { f: UwFile; save: (n: UwFile) => void }) {
  const photos = React.useMemo(() => f.photos || [], [f.photos]), r = f.photo_review;
  const [busy, setBusy] = React.useState(false);
  const [open, setOpen] = React.useState<string | null>(null);
  const [tab, setTab] = React.useState<Tab>("flags");
  const fileRef = React.useRef<HTMLInputElement>(null);
  const number = (sha: string, i: number) => r?.numbers?.[sha] ?? i + 1;
  const shaOf = React.useMemo(() => { const m: Record<number, string> = {}; photos.forEach((p, i) => { m[r?.numbers?.[p.sha256] ?? i + 1] = p.sha256; }); return m; }, [photos, r]);

  const read = async () => {
    setBusy(true);
    try {
      const res = await uw.readPhotos(f.file_id);
      subscribeJob(res.job_id, () => {}, async () => {
        try { const fresh = await uw.get(f.file_id); save(fresh); toast.success(`The photos were read: ${fresh.photo_review?.word ?? ""}`); }
        catch (e) { toast.error(errText(e)); } finally { setBusy(false); }
      });
    } catch (e) { toast.error(errText(e)); setBusy(false); }
  };
  const add = async (files: FileList | null) => {
    if (!files || !files.length) return;
    setBusy(true);
    try { save(await uw.addPhotos(f.file_id, Array.from(files))); toast.success("Photos added."); } catch (e) { toast.error(errText(e)); } finally { setBusy(false); }
  };

  /* A row of small photos for a finding: the picture says more than its number. */
  const Thumbs = ({ ns, max = 4 }: { ns?: number[]; max?: number }) => {
    const xs = (ns || []).filter((n) => shaOf[n]);
    if (!xs.length) return null;
    return (
      <div className="flex gap-1 shrink-0">
        {xs.slice(0, max).map((n) => (
          <button key={n} type="button" onClick={() => setOpen(shaOf[n])} className="relative h-14 w-14 rounded-[4px] overflow-hidden border border-line bg-sunken" title={`Photo ${n}`}>
            {/* eslint-disable-next-line @next/next/no-img-element */}
            <img src={uw.photoUrl(f.file_id, shaOf[n])} alt={`Photo ${n}`} loading="lazy" className="h-full w-full object-cover" />
            <span className="absolute left-0 top-0 bg-black/65 text-white text-[10px] font-semibold px-1 rounded-br-[4px] tnum">{n}</span>
          </button>
        ))}
        {xs.length > max && <span className="self-center text-[12px] text-muted pl-0.5">+{xs.length - max}</span>}
      </div>
    );
  };

  const done = r ? r.proposal_lines.filter((x) => x.verdict === "already_done") : [];
  const chips: [Tab, string, number | null, boolean][] = r ? [
    ["flags", "To look at", r.red_flags.length, r.red_flags.length > 0], ["missing", "Not priced", r.missing_from_proposal.length, r.missing_from_proposal.length > 0],
    ["done", "Paid for work already done", done.length, done.length > 0], ["unseen", "Not photographed", r.not_photographed.length, false],
    ["ask", "Questions", r.questions.length, false], ["lines", "Proposal lines", r.proposal_lines.length, false], ["rooms", "Room by room", r.areas.length, false], ["all", "All photos", photos.length, false],
  ] : [];
  const points = r ? (r.key_points?.length ? r.key_points : []) : [];

  return (
    <Panel className="mt-3 overflow-hidden">
      <div className="px-3.5 py-2.5 border-b border-line flex flex-wrap items-center gap-x-3 gap-y-2">
        <h3 className="text-[13.5px] font-semibold">Photos of the house</h3>
        {r && <Status tone={TONE[r.matches]}>{r.word}</Status>}
        {r && <span className={cn("text-[12px] px-1.5 h-5 inline-flex items-center rounded-[4px]", r.occupied === "signs_someone_lives_there" ? "bg-critical-soft text-critical font-semibold" : "bg-sunken text-muted")} title={r.occupied_why || ""}>{LIVES[r.occupied || "cannot_tell"]}</span>}
        {r && r.scope_fits === "no" && <span className="text-[12px] px-1.5 h-5 inline-flex items-center rounded-[4px] bg-critical-soft text-critical font-semibold" title={r.scope_why || ""}>Scope does not fit</span>}
        <span className="text-[12px] text-muted">{photos.length ? `${photos.length} photos` : "No photos yet"}{r ? ` · read ${day(r.at)}${r.proposal ? "" : " · no proposal on record"}` : ""}</span>
        <div className="ml-auto flex gap-2">
          <input ref={fileRef} type="file" accept="image/jpeg,image/png,image/webp" multiple hidden onChange={(e) => { add(e.target.files); e.target.value = ""; }} />
          <Button size="sm" className="h-8" disabled={busy} onClick={() => fileRef.current?.click()}>Add photos</Button>
          <Button size="sm" variant={r ? "secondary" : "primary"} className="h-8" disabled={busy || !photos.length} onClick={read}>{busy ? "Working…" : r ? "Read again" : "Read the photos"}</Button>
        </div>
      </div>

      {r && (
        <div className="px-3.5 pt-3 pb-2.5 border-b border-line">
          <div className="text-[15px] font-semibold leading-snug">{r.headline || (r.matches_why || r.summary || "").split(". ")[0]}</div>
          {points.length > 0 && <ul className="mt-1.5 grid grid-cols-1 md:grid-cols-2 gap-x-6 gap-y-0.5 list-disc pl-4 text-[13px]">{points.map((x) => <li key={x}>{x}</li>)}</ul>}
          {r.behind && <div className="mt-1.5 text-[12.5px] text-high">Photos were added after this reading. Read again to include them.</div>}
          <div className="mt-2.5 flex flex-wrap gap-1.5">
            {chips.filter(([k, , n]) => (n ?? 0) > 0 || k === "flags").map(([k, label, n, hot]) => (
              <button key={k} type="button" aria-pressed={tab === k} onClick={() => setTab(k)}
                className={cn("h-7 px-2.5 rounded-[4px] border inline-flex items-baseline gap-1.5 text-[12.5px]", tab === k ? "border-accent bg-accent-soft text-accent font-semibold" : "border-line hover:bg-sunken")}>
                <b className={cn("tnum text-[13px]", hot && tab !== k && "text-critical")}>{n}</b>{label}</button>
            ))}
          </div>
        </div>
      )}

      {r && tab === "flags" && (r.red_flags.length ? r.red_flags.map((x) => (
        <Card key={x.flag} pill={SEV[x.severity || "medium"]} title={x.flag} line={x.why_it_matters} foot={<span className={x.in_the_proposal === "no" ? "text-critical font-semibold" : undefined}>{IN[x.in_the_proposal]}</span>}><Thumbs ns={x.photos} /></Card>
      )) : <Empty>Nothing to look at: the photos show the house as entered.</Empty>)}
      {r && tab === "missing" && r.missing_from_proposal.map((x) => <Card key={x.work} title={x.work} line={x.why}><Thumbs ns={x.photos} /></Card>)}
      {r && tab === "done" && done.map((x) => <Card key={x.line} pill={SEV.medium} title={`${x.line}${x.amount ? ` · ${x.amount}` : ""}`} line={x.why}><Thumbs ns={x.photos} /></Card>)}
      {r && tab === "unseen" && <ul className="px-3.5 py-3 border-b border-line grid grid-cols-1 md:grid-cols-2 gap-x-8 gap-y-1 list-disc pl-8">{r.not_photographed.map((x) => <li key={x}>{x}</li>)}</ul>}
      {r && tab === "ask" && <ol className="px-3.5 py-3 border-b border-line flex flex-col gap-1 list-decimal pl-8">{r.questions.map((x) => <li key={x}>{x}</li>)}</ol>}
      {r && tab === "lines" && (
        <Table head={["Line", "Amount", "What the photos say", "Why", ""]} rows={r.proposal_lines.map((x) => [x.line, x.amount || "",
          <span key="v" className={cn("font-semibold whitespace-nowrap", x.verdict === "already_done" && "text-critical", x.verdict === "needed" && "text-good")}>{VERDICT[x.verdict]}</span>, x.why, <Thumbs key="t" ns={x.photos} max={2} />])} />
      )}
      {r && tab === "rooms" && (
        <Table head={["Part of the house", "Condition", "What the photos show", ""]} rows={r.areas.map((x) => [x.area, <span key="c" className={cn("capitalize font-semibold", (x.condition === "damaged" || x.condition === "poor") && "text-critical")}>{x.condition}</span>, x.what_it_shows, <Thumbs key="t" ns={x.photos} max={3} />])} />
      )}

      {photos.length > 0 && (!r || tab === "all") && (
        <div className="px-3.5 py-3">
          <div className="grid grid-cols-4 sm:grid-cols-6 lg:grid-cols-8 xl:grid-cols-10 gap-1.5">
            {photos.map((p, i) => (
              <button key={p.sha256} type="button" onClick={() => setOpen(p.sha256)} className="relative aspect-square rounded-[4px] overflow-hidden border border-line bg-sunken" title={`Photo ${number(p.sha256, i)}`}>
                {/* eslint-disable-next-line @next/next/no-img-element */}
                <img src={uw.photoUrl(f.file_id, p.sha256)} alt={`Photo ${number(p.sha256, i)}`} loading="lazy" className="h-full w-full object-cover" />
                <span className="absolute left-0 top-0 bg-black/65 text-white text-[10.5px] font-semibold px-1 rounded-br-[4px] tnum">{number(p.sha256, i)}</span>
              </button>
            ))}
          </div>
        </div>
      )}

      {open && (
        <div className="fixed inset-0 z-50 bg-black/80 grid place-items-center p-4" onClick={() => setOpen(null)} role="dialog" aria-label="Photo">
          {/* eslint-disable-next-line @next/next/no-img-element */}
          <img src={uw.photoUrl(f.file_id, open)} alt="" className="max-h-full max-w-full rounded-[4px]" />
          <span className="absolute top-3 left-4 text-white text-[13px] font-semibold">Photo {number(open, photos.findIndex((p) => p.sha256 === open))} · click anywhere to close</span>
        </div>
      )}
    </Panel>
  );
}

/* One finding: a severity pill, a short bold title, one line of why, and its photos beside the words. */
function Card({ pill, title, line, foot, children }: { pill?: { word: string; cls: string }; title: string; line?: string; foot?: React.ReactNode; children?: React.ReactNode }) {
  return (
    <div className="px-3.5 py-2.5 border-b border-line flex items-start gap-3">
      {pill && <span className={cn("mt-0.5 h-5 px-1.5 rounded-[4px] text-[11.5px] font-semibold inline-flex items-center shrink-0 w-[58px] justify-center", pill.cls)}>{pill.word}</span>}
      <div className="min-w-0 flex-1">
        <div className="font-semibold">{title}</div>
        {line && <div className="text-muted">{line}</div>}
        {foot && <div className="text-[12px] text-muted mt-0.5">{foot}</div>}
      </div>
      {children}
    </div>
  );
}

function Empty({ children }: { children: React.ReactNode }) {
  return <div className="px-3.5 py-4 border-b border-line text-muted">{children}</div>;
}

function Table({ head, rows }: { head: string[]; rows: React.ReactNode[][] }) {
  return (
    <div className="border-b border-line overflow-x-auto">
      <table className="w-full border-collapse min-w-[640px]">
        <thead><tr>{head.map((h, i) => <th key={i} className={th}>{h}</th>)}</tr></thead>
        <tbody>{rows.map((r, i) => <tr key={i}>{r.map((c, n) => <td key={n} className={cn(td, "h-auto py-2 align-top", n === 0 && "font-medium")}>{c}</td>)}</tr>)}</tbody>
      </table>
    </div>
  );
}
