"use client";

/* The photos of the house, on the quick check. One block: the system's word on them
   (Matches / For a person to look / Does not match) with its reasons, then the
   findings as plain tables, then the photos themselves, each with the number the
   reading uses. The reading is one look by Opus 5.5 at every photo together with
   the builder's proposal; it never changes the answer of the rules by itself. */

import * as React from "react";
import { toast } from "sonner";
import { subscribeJob } from "@/lib/api";
import { Button } from "@/components/ui";
import { cn } from "@/lib/utils";
import { day, errText, uw, type PhotoReview, type UwFile } from "@/lib/uw";
import { Panel, Status, td, th, type Tone } from "./bits";

const TONE: Record<PhotoReview["matches"], Tone> = { matches: "pass", look: "look", does_not_match: "fail" };
const VERDICT: Record<string, string> = { needed: "Needed", partly_needed: "Partly needed", already_done: "Already done", cannot_see: "Cannot be seen" };
const LIVES: Record<string, string> = { vacant: "The house looks empty", signs_someone_lives_there: "Signs that someone lives there", cannot_tell: "Cannot tell from the photos" };
const nums = (xs?: number[]) => (xs && xs.length ? xs.join(", ") : "");

export function PhotosBlock({ f, save }: { f: UwFile; save: (n: UwFile) => void }) {
  const photos = f.photos || [], r = f.photo_review;
  const [busy, setBusy] = React.useState(false);
  const [open, setOpen] = React.useState<string | null>(null);
  const [all, setAll] = React.useState(false);
  const fileRef = React.useRef<HTMLInputElement>(null);
  const number = (sha: string, i: number) => r?.numbers?.[sha] ?? i + 1;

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

  return (
    <Panel className="mt-3 overflow-hidden">
      <div className="px-3.5 py-2.5 border-b border-line flex flex-wrap items-center gap-x-3 gap-y-2">
        <div className="min-w-0">
          <h3 className="text-[13.5px] font-semibold">Photos of the house</h3>
          <p className="text-[12.5px] text-muted">{photos.length ? `${photos.length} on the file${photos[0]?.folder ? `, from ${[...new Set(photos.map((p) => p.source === "buildertrend" ? `Buildertrend · ${p.folder}` : "this page"))].join(" and ")}` : ""}.` : "None on the file yet."}
            {r ? ` Read ${day(r.at)}: ${r.photos_read} photo${r.photos_read === 1 ? "" : "s"}${r.proposal ? `, against ${r.proposal}` : ", no proposal on record"}.` : photos.length ? " Not read yet." : ""}</p>
        </div>
        <div className="ml-auto flex gap-2">
          <input ref={fileRef} type="file" accept="image/jpeg,image/png,image/webp" multiple hidden onChange={(e) => { add(e.target.files); e.target.value = ""; }} />
          <Button size="sm" className="h-8" disabled={busy} onClick={() => fileRef.current?.click()}>Add photos</Button>
          <Button size="sm" variant="primary" className="h-8" disabled={busy || !photos.length} onClick={read}>{busy ? "Working…" : r ? "Read the photos again" : "Read the photos"}</Button>
        </div>
      </div>

      {r && (
        <div className="px-3.5 py-3 border-b border-line flex flex-col gap-2.5">
          <div className="flex flex-wrap items-center gap-x-3 gap-y-1"><Status tone={TONE[r.matches]}>{r.word}</Status><span>{r.matches_why}</span></div>
          {r.behind && <div className="text-[12.5px] text-high">Photos were added after this reading. Read the photos again to include them.</div>}
          <p className="max-w-[110ch]">{r.summary}</p>
          <div className="flex flex-wrap gap-x-6 gap-y-1 text-[12.5px]">
            <span><span className="text-muted">Anyone living there: </span><b className={r.occupied === "signs_someone_lives_there" ? "text-critical" : undefined}>{LIVES[r.occupied || "cannot_tell"]}</b>{r.occupied_why ? `. ${r.occupied_why}` : ""}</span>
            <span><span className="text-muted">Scope entered fits the photos: </span><b className={r.scope_fits === "no" ? "text-critical" : undefined}>{r.scope_fits === "yes" ? "Yes" : r.scope_fits === "no" ? "No" : "Cannot tell"}</b>{r.scope_why ? `. ${r.scope_why}` : ""}</span>
          </div>
        </div>
      )}

      {r && r.red_flags.length > 0 && (
        <Table title={`Points to look at · ${r.red_flags.length}`} head={["Point", "Why it matters", "In the proposal", "Photos"]}
          rows={r.red_flags.map((x) => [<b key="f" className="font-semibold text-critical">{x.flag}</b>, x.why_it_matters, x.in_the_proposal === "no_proposal" ? "No proposal" : x.in_the_proposal === "yes" ? "Yes" : x.in_the_proposal === "partly" ? "Partly" : <b key="n" className="text-critical">No</b>, nums(x.photos)])} />
      )}
      {r && r.proposal_lines.length > 0 && (
        <Table title="The proposal, line by line, against the photos" head={["Line", "Amount", "What the photos say", "Why", "Photos"]}
          rows={r.proposal_lines.map((x) => [x.line, x.amount || "", <span key="v" className={cn("font-semibold whitespace-nowrap", x.verdict === "already_done" && "text-critical", x.verdict === "needed" && "text-good")}>{VERDICT[x.verdict]}</span>, x.why, nums(x.photos)])} />
      )}
      {r && r.missing_from_proposal.length > 0 && (
        <Table title="Work the house needs that the proposal does not price" head={["Work", "Why", "Photos"]} rows={r.missing_from_proposal.map((x) => [x.work, x.why, nums(x.photos)])} />
      )}
      {r && r.areas.length > 0 && (
        <Table title="Room by room" head={["Part of the house", "Condition", "What the photos show", "Work needed", "Photos"]}
          rows={r.areas.map((x) => [x.area, <span key="c" className="capitalize">{x.condition}</span>, x.what_it_shows, x.work_needed || "", nums(x.photos)])} />
      )}
      {r && (r.not_photographed.length > 0 || r.questions.length > 0) && (
        <div className="px-3.5 py-3 border-b border-line grid grid-cols-1 md:grid-cols-2 gap-x-8 gap-y-3">
          {r.not_photographed.length > 0 && <div><h4 className="font-semibold mb-1">Not photographed</h4><ul className="list-disc pl-4 text-[12.5px] flex flex-col gap-0.5">{r.not_photographed.map((x) => <li key={x}>{x}</li>)}</ul></div>}
          {r.questions.length > 0 && <div><h4 className="font-semibold mb-1">To ask ROI Blocks or the contractor</h4><ol className="list-decimal pl-4 text-[12.5px] flex flex-col gap-0.5">{r.questions.map((x) => <li key={x}>{x}</li>)}</ol></div>}
        </div>
      )}

      {photos.length > 0 && (
        <div className="px-3.5 py-3">
          <div className="grid grid-cols-4 sm:grid-cols-6 lg:grid-cols-8 xl:grid-cols-10 gap-1.5">
            {(all ? photos : photos.slice(0, 20)).map((p, i) => (
              <button key={p.sha256} type="button" onClick={() => setOpen(p.sha256)} className="relative aspect-square rounded-[4px] overflow-hidden border border-line bg-sunken" title={`Photo ${number(p.sha256, i)}`}>
                {/* eslint-disable-next-line @next/next/no-img-element */}
                <img src={uw.photoUrl(f.file_id, p.sha256)} alt={`Photo ${number(p.sha256, i)}`} loading="lazy" className="h-full w-full object-cover" />
                <span className="absolute left-0 top-0 bg-black/65 text-white text-[10.5px] font-semibold px-1 rounded-br-[4px] tnum">{number(p.sha256, i)}</span>
              </button>
            ))}
          </div>
          {photos.length > 20 && <button type="button" className="mt-2 text-accent font-semibold text-[12.5px] hover:underline" onClick={() => setAll(!all)}>{all ? "Show fewer" : `Show all ${photos.length} photos`}</button>}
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

function Table({ title, head, rows }: { title: string; head: string[]; rows: React.ReactNode[][] }) {
  return (
    <div className="border-b border-line overflow-x-auto">
      <h4 className="font-semibold px-3.5 pt-3 pb-1.5">{title}</h4>
      <table className="w-full border-collapse min-w-[640px]">
        <thead><tr>{head.map((h) => <th key={h} className={th}>{h}</th>)}</tr></thead>
        <tbody>{rows.map((r, i) => <tr key={i}>{r.map((c, n) => <td key={n} className={cn(td, "h-auto py-2 align-top", n === r.length - 1 && "text-muted tnum whitespace-nowrap", n === 0 && "font-medium")}>{c}</td>)}</tr>)}</tbody>
      </table>
    </div>
  );
}
