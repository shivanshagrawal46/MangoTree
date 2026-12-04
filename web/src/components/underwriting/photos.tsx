"use client";

/* The photos of the house, on the quick check, laid out as an admin system lays out a
   report: a short header (the system's word, one sentence, at most four points, counts),
   then every finding in its own table, all on the page: points to look at, the proposal
   line by line against the photos, work that is not priced, room by room, what was not
   photographed, the questions to ask, and the photos. Each row carries its photos, so the
   picture is beside the words. The reading is one look by Opus 5.5 at every photo together
   with the builder's proposal; it never changes the answer of the rules by itself. */

import * as React from "react";
import { toast } from "sonner";
import { subscribeJob } from "@/lib/api";
import { Button } from "@/components/ui";
import { cn } from "@/lib/utils";
import { day, errText, uw, type PhotoReview, type UwFile } from "@/lib/uw";
import { Panel, Status, td, th, type Tone } from "./bits";

const TONE: Record<PhotoReview["matches"], Tone> = { matches: "pass", look: "look", does_not_match: "fail" };
const VERDICT: Record<string, { word: string; cls: string }> = {
  needed: { word: "Needed", cls: "bg-good-soft text-good" }, partly_needed: { word: "Partly needed", cls: "bg-high-soft text-high" },
  already_done: { word: "Already done", cls: "bg-critical-soft text-critical" }, cannot_see: { word: "Cannot be seen", cls: "bg-sunken text-muted" },
};
const LIVES: Record<string, string> = { vacant: "Looks empty", signs_someone_lives_there: "Someone may live there", cannot_tell: "Cannot tell if anyone lives there" };
const SEV: Record<string, { word: string; cls: string }> = {
  high: { word: "High", cls: "bg-critical-soft text-critical" }, medium: { word: "Medium", cls: "bg-high-soft text-high" }, low: { word: "Low", cls: "bg-sunken text-muted" },
};
const IN: Record<string, { word: string; cls: string }> = {
  yes: { word: "Yes", cls: "bg-good-soft text-good" }, partly: { word: "Partly", cls: "bg-high-soft text-high" },
  no: { word: "No", cls: "bg-critical-soft text-critical" }, no_proposal: { word: "No proposal", cls: "bg-sunken text-muted" },
};
const COND: Record<string, string> = { good: "bg-good-soft text-good", fair: "bg-sunken text-muted", poor: "bg-high-soft text-high", damaged: "bg-critical-soft text-critical", gutted: "bg-critical-soft text-critical" };
const Pill = ({ word, cls }: { word: string; cls: string }) => <span className={cn("h-5 px-1.5 rounded-[4px] text-[11.5px] font-semibold inline-flex items-center whitespace-nowrap", cls)}>{word.charAt(0).toUpperCase() + word.slice(1)}</span>;

export function PhotosBlock({ f, save }: { f: UwFile; save: (n: UwFile) => void }) {
  const photos = React.useMemo(() => f.photos || [], [f.photos]), r = f.photo_review;
  const [busy, setBusy] = React.useState(false);
  const [open, setOpen] = React.useState<string | null>(null);
  const [all, setAll] = React.useState(false);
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

  /* The photos of a row: the picture says more than its number. */
  const Thumbs = ({ ns, max = 3 }: { ns?: number[]; max?: number }) => {
    const xs = (ns || []).filter((n) => shaOf[n]);
    if (!xs.length) return <span className="text-faint">—</span>;
    return (
      <div className="flex gap-1 items-center">
        {xs.slice(0, max).map((n) => (
          <button key={n} type="button" onClick={() => setOpen(shaOf[n])} className="relative h-11 w-11 rounded-[4px] overflow-hidden border border-line bg-sunken shrink-0" title={`Photo ${n}`}>
            {/* eslint-disable-next-line @next/next/no-img-element */}
            <img src={uw.photoUrl(f.file_id, shaOf[n])} alt={`Photo ${n}`} loading="lazy" className="h-full w-full object-cover" />
            <span className="absolute left-0 top-0 bg-black/65 text-white text-[9.5px] font-semibold px-0.5 rounded-br-[4px] tnum">{n}</span>
          </button>
        ))}
        {xs.length > max && <span className="text-[12px] text-muted" title={`Photos ${xs.slice(max).join(", ")}`}>+{xs.length - max}</span>}
      </div>
    );
  };

  const done = r ? r.proposal_lines.filter((x) => x.verdict === "already_done").length : 0;
  const counts: [string, string, number, boolean][] = r ? [
    ["ph-flags", "To look at", r.red_flags.length, r.red_flags.length > 0], ["ph-lines", "Proposal lines", r.proposal_lines.length, false],
    ["ph-lines", "Paying for work already done", done, done > 0], ["ph-missing", "Not priced", r.missing_from_proposal.length, r.missing_from_proposal.length > 0],
    ["ph-rooms", "Parts of the house", r.areas.length, false], ["ph-unseen", "Not photographed", r.not_photographed.length, false], ["ph-all", "Photos", photos.length, false],
  ] : [];
  const jump = (id: string) => document.getElementById(id)?.scrollIntoView({ behavior: "smooth", block: "start" });

  return (
    <Panel className="mt-3 overflow-hidden">
      <div className="px-3.5 py-2.5 border-b border-line flex flex-wrap items-center gap-x-3 gap-y-2">
        <h3 className="text-[13.5px] font-semibold">Photos of the house</h3>
        {r && <Status tone={TONE[r.matches]}>{r.word}</Status>}
        {r && <span className={cn("text-[12px] px-1.5 h-5 inline-flex items-center rounded-[4px]", r.occupied === "signs_someone_lives_there" ? "bg-critical-soft text-critical font-semibold" : "bg-sunken text-muted")} title={r.occupied_why || ""}>{LIVES[r.occupied || "cannot_tell"]}</span>}
        {r && r.scope_fits === "no" && <span className="text-[12px] px-1.5 h-5 inline-flex items-center rounded-[4px] bg-critical-soft text-critical font-semibold" title={r.scope_why || ""}>Scope does not fit</span>}
        <span className="text-[12px] text-muted">{photos.length ? `${photos.length} photos` : "No photos yet"}{r ? ` · read ${day(r.at)}${r.proposal ? ` against ${r.proposal}` : " · no proposal on record"}` : ""}</span>
        <div className="ml-auto flex gap-2">
          <input ref={fileRef} type="file" accept="image/jpeg,image/png,image/webp" multiple hidden onChange={(e) => { add(e.target.files); e.target.value = ""; }} />
          <Button size="sm" className="h-8" disabled={busy} onClick={() => fileRef.current?.click()}>Add photos</Button>
          <Button size="sm" variant={r ? "secondary" : "primary"} className="h-8" disabled={busy || !photos.length} onClick={read}>{busy ? "Working…" : r ? "Read again" : "Read the photos"}</Button>
        </div>
      </div>

      {r && (
        <div className="px-3.5 pt-3 pb-3 border-b border-line">
          {r.rkb_view && (
            <div className="mb-3 flex items-baseline gap-2.5 border-l-[3px] border-accent bg-sunken rounded-r-[4px] px-3 py-2">
              <span className="text-[11.5px] font-semibold uppercase tracking-wide text-muted whitespace-nowrap">AI&apos;s view for RKB</span>
              <span className="text-[14px] font-medium leading-snug">{r.rkb_view}</span>
            </div>
          )}
          <div className="text-[15px] font-semibold leading-snug">{r.headline || (r.matches_why || r.summary || "").split(". ")[0]}</div>
          {(r.key_points || []).length > 0 && <ul className="mt-1.5 grid grid-cols-1 md:grid-cols-2 gap-x-6 gap-y-0.5 list-disc pl-4">{(r.key_points || []).map((x) => <li key={x}>{x}</li>)}</ul>}
          {r.behind && <div className="mt-1.5 text-[12.5px] text-high">Photos were added after this reading. Read again to include them.</div>}
          <div className="mt-3 grid grid-cols-2 sm:grid-cols-4 lg:grid-cols-7 border border-line rounded-[4px] overflow-hidden">
            {counts.map(([id, label, n, hot]) => (
              <button key={label} type="button" onClick={() => jump(id)} className="text-left px-2.5 py-1.5 border-r border-line last:border-r-0 hover:bg-sunken">
                <div className={cn("text-[17px] font-semibold tnum leading-tight", hot && "text-critical")}>{n}</div><div className="text-[12px] text-muted truncate">{label}</div></button>
            ))}
          </div>
        </div>
      )}

      {r && r.red_flags.length > 0 && (
        <Section id="ph-flags" title="Points to look at" count={r.red_flags.length} head={["Severity", "Point", "Why it matters", "In the proposal", "Photos"]} widths={["84px", "24%", "", "118px", "184px"]}
          rows={r.red_flags.map((x) => [<Pill key="s" {...SEV[x.severity || "medium"]} />, <b key="f" className="font-semibold">{x.flag}</b>, x.why_it_matters, <Pill key="i" {...(IN[x.in_the_proposal] || IN.no_proposal)} />, <Thumbs key="t" ns={x.photos} />])} />
      )}
      {r && r.proposal_lines.length > 0 && (
        <Section id="ph-lines" title="The proposal, line by line, against the photos" count={r.proposal_lines.length} head={["Line", "Amount", "What the photos say", "Why", "Photos"]} widths={["24%", "100px", "128px", "", "184px"]}
          rows={r.proposal_lines.map((x) => [<b key="l" className="font-medium">{x.line}</b>, <span key="a" className="tnum">{x.amount || ""}</span>, <Pill key="v" {...VERDICT[x.verdict]} />, x.why, <Thumbs key="t" ns={x.photos} />])} />
      )}
      {r && r.missing_from_proposal.length > 0 && (
        <Section id="ph-missing" title="Work the house needs that the proposal does not price" count={r.missing_from_proposal.length} head={["Work", "Why", "Photos"]} widths={["30%", "", "184px"]}
          rows={r.missing_from_proposal.map((x) => [<b key="w" className="font-medium">{x.work}</b>, x.why, <Thumbs key="t" ns={x.photos} />])} />
      )}
      {r && r.areas.length > 0 && (
        <Section id="ph-rooms" title="Room by room" count={r.areas.length} head={["Part of the house", "Condition", "What the photos show", "Work needed", "Photos"]} widths={["18%", "92px", "", "24%", "184px"]}
          rows={r.areas.map((x) => [<b key="a" className="font-medium">{x.area}</b>, <Pill key="c" word={x.condition} cls={COND[x.condition] || "bg-sunken text-muted"} />, x.what_it_shows, x.work_needed || "", <Thumbs key="t" ns={x.photos} />])} />
      )}
      {r && (r.not_photographed.length > 0 || r.questions.length > 0) && (
        <div id="ph-unseen" className="border-b border-line grid grid-cols-1 md:grid-cols-2">
          <div className="px-3.5 py-3 md:border-r border-line"><h4 className="font-semibold mb-1.5">Not photographed <span className="text-muted font-normal">· {r.not_photographed.length}</span></h4>
            <ul className="list-disc pl-4 flex flex-col gap-0.5">{r.not_photographed.map((x) => <li key={x}>{x}</li>)}</ul></div>
          <div className="px-3.5 py-3"><h4 className="font-semibold mb-1.5">To ask ROI Blocks or the contractor <span className="text-muted font-normal">· {r.questions.length}</span></h4>
            <ol className="list-decimal pl-4 flex flex-col gap-0.5">{r.questions.map((x) => <li key={x}>{x}</li>)}</ol></div>
        </div>
      )}

      {photos.length > 0 && (
        <div id="ph-all" className="px-3.5 py-3">
          <h4 className="font-semibold mb-2">All photos <span className="text-muted font-normal">· {photos.length}</span></h4>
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

/* One table of findings: a titled section with its count, fixed column widths, every row in full. */
function Section({ id, title, count, head, widths, rows }: { id: string; title: string; count: number; head: string[]; widths: string[]; rows: React.ReactNode[][] }) {
  return (
    <div id={id} className="border-b border-line overflow-x-auto scroll-mt-3">
      <h4 className="font-semibold px-3.5 pt-3 pb-1.5">{title} <span className="text-muted font-normal">· {count}</span></h4>
      <table className="w-full border-collapse min-w-[760px] table-fixed">
        <colgroup>{widths.map((w, i) => <col key={i} style={w ? { width: w } : undefined} />)}</colgroup>
        <thead><tr>{head.map((h) => <th key={h} className={th}>{h}</th>)}</tr></thead>
        <tbody>{rows.map((r, i) => <tr key={i} className="hover:bg-sunken/60">{r.map((c, n) => <td key={n} className={cn(td, "h-auto py-2 align-top whitespace-normal")}>{c}</td>)}</tr>)}</tbody>
      </table>
    </div>
  );
}
