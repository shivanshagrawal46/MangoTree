"use client";

/* Weekly update (2026-12-01) — one report, one screen per construction property, the next one
   under it as you scroll. Each shows only what matters: where the job stands, how much of the
   work is done, three photos, what needs attention, who does what, and the questions for Wes
   and Kelly as emails ready to send. Written every Monday morning from the week's records. */

import * as React from "react";
import { useRouter } from "next/navigation";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { IconHammer } from "@tabler/icons-react";
import { api, subscribeJob } from "@/lib/api";
import { Skeleton } from "@/components/ui";
import { Btn, PageBody, PageHead, Tag, type Tone } from "@/components/ds";
import { cn } from "@/lib/utils";
import { errText } from "@/lib/brain";

type Who = { person: string; other_name?: string; what: string; mark: "none" | "late" | "today" | "can_close"; item_id?: string };
type Ask = { questions: string[]; subject: string; body: string; draft_id?: string | null };
type Week = {
  property_id: string; name: string; at: string; status: string; where: string; finish: string; finish_note: string;
  site: { logs: number; photos: number; last_log?: string | null }; figures: { label: string; value: string }[];
  attention: string[]; who: Who[]; phase: string; work?: { percent: number; lines: number; entered: number; basis?: string } | null;
  photos: { photo_id: number; caption: string; date?: string | null }[]; asks: Record<string, Ask>;
};
type Page = { week?: string | null; week_end?: string | null; weeks: string[]; written_at?: string | null; properties: Week[]; can_write: boolean; writing: boolean };

const STATUS: Record<string, { label: string; tone: string }> = {
  behind: { label: "Behind", tone: "text-critical" }, concerns: { label: "Concerns", tone: "text-high" }, at_risk: { label: "At risk", tone: "text-high" },
  steady: { label: "Steady", tone: "text-good" }, on_track: { label: "On track", tone: "text-good" },
  not_started: { label: "Not started", tone: "text-faint" }, no_site_work: { label: "No site work", tone: "text-faint" },
};
const PERSON: Record<string, string> = { rakesh: "Rakesh Sir", jp: "JP Sir", manjunath: "Manjunath Sir", wes: "Wes", kelly: "Kelly" };
const MARK: Record<string, { label: string; tone: Tone }> = { late: { label: "Late", tone: "red" }, today: { label: "Today", tone: "amber" }, can_close: { label: "Can close", tone: "green" } };
const PHASES = [["demolition", "Demo"], ["framing", "Framing"], ["rough_in", "Rough-in"], ["drywall", "Drywall"], ["finishes", "Finishes"], ["punch_list", "Punch list"], ["complete", "Done"]];

/** A calendar day, as stored (midnight or midday UTC): "24 Nov". */
const day = (iso?: string | null) => (iso ? new Date(iso).toLocaleDateString("en-GB", { timeZone: "UTC", day: "numeric", month: "short" }) : "");
/** The day the update was written, in Eastern time: "1 Dec", or "Tuesday 1 Dec 2026" in full. */
const updated = (iso?: string | null, full = false) => (iso ? new Date(iso).toLocaleDateString("en-GB", { timeZone: "America/New_York", day: "numeric", month: "short",
  ...(full ? { weekday: "long", year: "numeric" } as const : {}) }).replace(",", "") : "");
const short = (name: string) => name.replace(/^\d+\s+/, "").replace(/^(North|South|East|West|N|S|E|W)\s+/i, "").split(" ")[0];

export default function WeeklyPage() {
  const [week, setWeek] = React.useState<string | null>(null);
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["brain", "weekly", week], queryFn: () => api.get<Page>(`/brain/weekly${week ? `?week=${week.slice(0, 10)}` : ""}`), placeholderData: (p) => p });
  const [active, setActive] = React.useState<string | null>(null);
  const [writing, setWriting] = React.useState(false);
  const d = q.data;

  React.useEffect(() => {
    if (!d?.properties.length) return;
    const io = new IntersectionObserver((es) => es.forEach((e) => e.isIntersecting && setActive(e.target.id.slice(2))), { rootMargin: "-45% 0px -50% 0px" });
    d.properties.forEach((p) => { const el = document.getElementById(`p-${p.property_id}`); if (el) io.observe(el); });
    return () => io.disconnect();
  }, [d]);

  const write = () => {
    setWriting(true);
    api.post<{ job_id: string }>("/brain/weekly/write").then(({ job_id }) => {
      toast.message("Writing this week's update: about two minutes a property, three at a time.");
      subscribeJob(job_id, (e) => { if (e.kind === "error") toast.error(e.data?.error || "The weekly update failed"); },
        () => { setWriting(false); setWeek(null); qc.invalidateQueries({ queryKey: ["brain", "weekly"] }); });
    }).catch((e) => { toast.error(errText(e)); setWriting(false); });
  };
  const go = (pid: string) => document.getElementById(`p-${pid}`)?.scrollIntoView({ behavior: "smooth", block: "start" });

  return (
    <>
      <PageHead icon={<IconHammer size={16} stroke={1.6} />} crumbs={[{ label: d?.written_at ? `Weekly update · ${updated(d.written_at)}` : "Weekly update" }]}>
        <div className="flex items-center gap-0.5 overflow-x-auto min-w-0" style={{ scrollbarWidth: "none" }}>
          {d?.properties.map((p) => (
            <button key={p.property_id} type="button" onClick={() => go(p.property_id)}
              className={cn("h-6 px-2 rounded text-[12px] whitespace-nowrap", active === p.property_id ? "bg-hover text-fg font-medium" : "text-muted hover:bg-hover hover:text-fg")}>
              {short(p.name)}
            </button>
          ))}
        </div>
        {d && d.weeks.length > 1 && (
          <select value={(week || d.week || "").slice(0, 10)} onChange={(e) => setWeek(e.target.value)} className="h-7 rounded border border-line bg-elev px-1.5 text-[12px] text-muted">
            {d.weeks.map((w) => <option key={w} value={w.slice(0, 10)}>Week of {day(w)}</option>)}
          </select>
        )}
        {d?.can_write && <Btn size="sm" onClick={write} disabled={writing || d.writing}>{writing || d.writing ? "Writing…" : d.properties.length ? "Write again" : "Write now"}</Btn>}
      </PageHead>
      <PageBody>
        {!d ? <div className="p-8 space-y-4 max-w-[1180px] mx-auto"><Skeleton className="h-8 w-80" /><Skeleton className="h-64" /></div>
          : !d.properties.length ? <div className="p-10 text-center text-muted">No weekly update has been written yet. It is written every Monday at 7 am ET.</div>
          : (
            <>
              <div className="max-w-[1180px] mx-auto px-4 sm:px-8 pt-6">
                <h1 className="text-[20px] font-semibold text-fg">Update of {updated(d.written_at, true)}</h1>
                <div className="mt-1 text-[12px] text-muted">
                  Construction · the week {day(d.week)} – {day(d.week_end)} · {d.properties.length} properties · written {d.written_at ? new Date(d.written_at).toLocaleTimeString("en-US", { timeZone: "America/New_York", hour: "numeric", minute: "2-digit" }) + " ET" : ""}
                </div>
              </div>
              {d.properties.map((p, i) => <Sheet key={p.property_id} p={p} n={i + 1} of={d.properties.length} week={d.week || ""} />)}
            </>
          )}
      </PageBody>
    </>
  );
}

function Sheet({ p, n, of, week }: { p: Week; n: number; of: number; week: string }) {
  const s = STATUS[p.status] || STATUS.steady;
  const site = p.site.logs ? `${p.site.logs} log${p.site.logs > 1 ? "s" : ""} · ${p.site.photos} photos` : p.site.last_log ? `No log since ${day(p.site.last_log)}` : "No log";
  const figs = [{ label: "Site this week", value: site }, ...p.figures];
  const asks = Object.entries(p.asks || {}).filter(([, a]) => a.questions?.length);
  return (
    <section id={`p-${p.property_id}`} className="max-w-[1180px] mx-auto px-4 sm:px-8 pt-6 pb-9 border-b-8 border-line-soft min-h-[calc(100vh-48px)]" style={{ scrollMarginTop: 48 }}>
      <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
        <span className="text-faint text-[12px]">{n} of {of}</span>
        <h2 className="text-[20px] font-semibold">{p.name}</h2>
        <span className={cn("font-medium whitespace-nowrap inline-flex items-center gap-1.5", s.tone)}><span className="h-2 w-2 rounded-full bg-current" />{s.label}</span>
        <div className="ml-auto text-right">
          <div className="text-[12px] text-muted">Finish</div>
          <div className="text-[16px] font-semibold leading-tight">{p.finish}</div>
          <div className="text-[12px] text-muted">{p.finish_note}</div>
        </div>
      </div>
      <p className="text-[15px] leading-relaxed max-w-[78ch] mt-1.5 mb-4">{p.where}</p>

      <WorkBar p={p} />

      <div className="flex flex-wrap gap-x-8 gap-y-2 mb-4">
        {figs.map((f) => <div key={f.label}><div className="text-[12px] text-muted">{f.label}</div><div className="font-semibold">{f.value}</div></div>)}
      </div>

      {p.photos.length > 0 && (
        <div className="grid grid-cols-2 sm:grid-cols-3 gap-2.5 mb-6">
          {p.photos.map((ph) => (
            <figure key={ph.photo_id} className="m-0 min-w-0">
              <a href={`/api/brain/site/photo/${ph.photo_id}`} target="_blank" rel="noreferrer">
                {/* eslint-disable-next-line @next/next/no-img-element */}
                <img src={`/api/brain/site/photo/${ph.photo_id}`} alt="" loading="lazy" className="w-full h-[200px] object-cover rounded bg-line-soft" />
              </a>
              <figcaption className="text-[12px] text-muted mt-1 truncate">{ph.caption}{ph.date && !ph.caption.includes(day(ph.date)) ? ` · ${day(ph.date)}` : ""}</figcaption>
            </figure>
          ))}
        </div>
      )}

      <div className="grid grid-cols-1 lg:grid-cols-[1fr_1fr_1.15fr] gap-7">
        <div>
          <h3 className="text-[12px] font-semibold text-muted mb-1">Needs attention</h3>
          {p.attention.length ? (
            <ul>{p.attention.map((a, i) => <li key={i} className="flex gap-2 py-1.5 border-b border-line-soft"><span className="mt-[7px] h-1.5 w-1.5 shrink-0 rounded-full bg-high" />{a}</li>)}</ul>
          ) : <div className="text-faint py-1.5">Nothing this week.</div>}
        </div>
        <div>
          <h3 className="text-[12px] font-semibold text-muted mb-1">Who does what</h3>
          <ul>
            {p.who.map((w, i) => (
              <li key={i} className="flex items-baseline gap-2.5 py-1.5 border-b border-line-soft">
                <span className="w-[96px] shrink-0 text-muted">{PERSON[w.person] || w.other_name || "Other"}</span>
                <span className="flex-1 min-w-0">{w.what}</span>
                {MARK[w.mark] && <Tag tone={MARK[w.mark].tone}>{MARK[w.mark].label}</Tag>}
              </li>
            ))}
          </ul>
        </div>
        <div>
          <h3 className="text-[12px] font-semibold text-muted mb-1">Ready to send</h3>
          {asks.length ? asks.map(([to, a]) => <AskCard key={to} to={to} a={a} pid={p.property_id} week={week} />) : <div className="text-faint py-1.5">No questions this week.</div>}
        </div>
      </div>
    </section>
  );
}

/** How much of the work is done: the proposal lines weighted by their price, and where the job stands. */
function WorkBar({ p }: { p: Week }) {
  const w = p.work;
  const at = PHASES.findIndex(([k]) => k === p.phase);
  return (
    <div className="mb-4 max-w-[720px]">
      <div className="flex items-baseline gap-2 mb-1">
        <span className="text-[12px] text-muted">Work done</span>
        <span className="text-[16px] font-semibold">{w ? `${w.percent}%` : "—"}</span>
        <span className="text-[12px] text-faint truncate" title={w?.basis || ""}>
          {w ? (w.entered ? `${w.entered} of ${w.lines} lines entered by Manjunath Sir, the rest read from the logs and photos` : "read from the logs and photos against the proposal") : "no proposal on file"}
        </span>
      </div>
      <div className="h-2 rounded-full bg-line-soft overflow-hidden" role="progressbar" aria-valuenow={w?.percent || 0} aria-valuemin={0} aria-valuemax={100}>
        <div className="h-full rounded-full bg-accent" style={{ width: `${Math.max(0, Math.min(100, w?.percent || 0))}%` }} />
      </div>
      <div className="flex justify-between mt-1 text-[11px]">
        {PHASES.map(([k, label], i) => <span key={k} className={cn(i === at ? "text-fg font-semibold" : cn("hidden sm:inline", i < at ? "text-muted" : "text-faint"))}>{label}</span>)}
      </div>
    </div>
  );
}

function AskCard({ to, a, pid, week }: { to: string; a: Ask; pid: string; week: string }) {
  const router = useRouter();
  const [busy, setBusy] = React.useState(false);
  const open = () => {
    setBusy(true);
    api.post<{ draft_id: string }>(`/brain/weekly/${week.slice(0, 10)}/${pid}/ask/${to}`)
      .then(({ draft_id }) => router.push(`/replies/${draft_id}`))
      .catch((e) => { toast.error(errText(e)); setBusy(false); });
  };
  return (
    <div className="border border-line rounded-md px-3 py-2.5 mb-2.5">
      <div className="flex items-center gap-2"><span className="font-medium">To {PERSON[to] || to}</span><span className="text-[12px] text-muted">{a.questions.length} question{a.questions.length > 1 ? "s" : ""}</span></div>
      <ol className="list-decimal pl-[18px] my-1.5 space-y-0.5">{a.questions.map((x, i) => <li key={i}>{x}</li>)}</ol>
      <Btn size="sm" variant="accent" onClick={open} disabled={busy}>{busy ? "Opening…" : a.draft_id ? "Open the email" : "Review and send"}</Btn>
    </div>
  );
}
