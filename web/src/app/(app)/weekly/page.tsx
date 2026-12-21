"use client";

/* Weekly update (2026-12-01) — one report, one screen per construction property, the next one
   under it as you scroll. Written every Thursday morning, the day after Kelly's sheets are due.
   Since 2026-12-14 ("a very well structured report"), a summary table on top, then each property in
   one flow, Kelly's sheet folded into its sections rather than a second report under it:
   1 work done against paid, and the change since last week; 2 Kelly's plan for the week that is over,
   the draw and the site; 3 Kelly's plan for next week; 4 what needs doing; 5 the questions to send. */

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
import { NextPlan, PlanCheck, SheetFacts, usd, type Draw, type Plan } from "@/components/brain/drawreport";

type Who = { person: string; other_name?: string; what: string; mark: "none" | "late" | "today" | "can_close"; item_id?: string };
/** What Wes or Kelly wrote under a question, from their own login (2026-12-16). */
type Answer = { text: string; by: string; by_name?: string; at: string };
type Ask = { questions: string[]; subject?: string; body?: string; draft_id?: string | null; answers?: Record<string, Answer> };
type FollowUp = { key: string; property_id?: string | null; property?: string; title: string; detail?: string; days?: number | null; level?: string; answer?: Answer | null };
type Week = {
  property_id: string; name: string; at: string; week?: string; status: string; where: string; finish: string; finish_note: string;
  site: { logs: number; photos: number; last_log?: string | null; last_photo?: string | null }; through?: string | null; figures: { label: string; value: string }[];
  attention: string[]; who: Who[]; phase: string; work?: Work | null; money?: Money | null; plan?: Plan[] | null;
  photos: { photo_id: number; caption: string; date?: string | null }[]; asks: Record<string, Ask>; draw?: Draw | null;
  /** The short notes each sentence was written from, and the ones shown as noted because their sentence did not pass the check. */
  notes?: { where: string; note: string; text: string }[]; polish?: { fields: number; passed: number; kept: { where: string; note: string; why: string[] }[] };
};
type ByLine = { key?: string; title: string; price: number; percent?: number | null; last?: number | null; reason?: string; by: string };
type Work = { percent: number; lines: number; entered: number; basis?: string; last_percent?: number | null; by_line?: ByLine[] };
/** Paid against the proposal and the approved change orders (held back and waiting apart); not comparable where most bills are not tied to a line. */
type Money = { budget: number; paid: number; held: number; waiting: number; other_paid: number; other_bills: number; comparable: boolean; percent: number };
type Page = { week?: string | null; week_end?: string | null; weeks: string[]; week_ends?: string[]; written_at?: string | null; properties: Week[]; can_write: boolean; writing: boolean;
  /** Wes's or Kelly's login: whose questions are answered on this page (null for RKB). */ answers_as?: string | null; followups?: FollowUp[] };

const STATUS: Record<string, { label: string; tone: string }> = {
  behind: { label: "Behind", tone: "text-critical" }, concerns: { label: "Concerns", tone: "text-high" }, at_risk: { label: "At risk", tone: "text-high" },
  steady: { label: "Steady", tone: "text-good" }, on_track: { label: "On track", tone: "text-good" },
  not_started: { label: "Not started", tone: "text-faint" }, no_site_work: { label: "No site work", tone: "text-faint" },
};
const PERSON: Record<string, string> = { rakesh: "Rakesh Sir", jp: "JP Sir", manjunath: "Manjunath Sir", wes: "Wes", kelly: "Kelly" };
const MARK: Record<string, { label: string; tone: Tone }> = { late: { label: "Late", tone: "red" }, today: { label: "Today", tone: "amber" }, can_close: { label: "Can close", tone: "green" } };
const PHASES = [["demolition", "Demo"], ["framing", "Framing"], ["rough_in", "Rough-in"], ["drywall", "Drywall"], ["finishes", "Finishes"], ["punch_list", "Punch list"], ["complete", "Done"]];

/** A calendar day, as stored (midnight or midday UTC): "24 November". */
const day = (iso?: string | null) => (iso ? new Date(iso).toLocaleDateString("en-GB", { timeZone: "UTC", day: "numeric", month: "long" }) : "");
const MONTH: Record<string, string> = { Jan: "January", Feb: "February", Mar: "March", Apr: "April", Jun: "June", Jul: "July", Aug: "August", Sep: "September", Oct: "October", Nov: "November", Dec: "December" };
/** "Done 20 Nov" -> "Done 20 November". */
const longMonth = (s: string) => s.replace(/\b(\d{1,2}) (Jan|Feb|Mar|Apr|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\b/g, (_, d, m) => `${d} ${MONTH[m]}`);
/** The days an update covers: "10–16 December", "28 November – 4 December". */
const span = (a: string, b?: string | null) => (!b ? day(a) : day(a).split(" ")[1] === day(b).split(" ")[1] ? `${day(a).split(" ")[0]}–${day(b)}` : `${day(a)} – ${day(b)}`);
/** The day the update was written, in Eastern time: "1 Dec" in the bar, "Tuesday 1 December 2026" on the page. */
const updated = (iso?: string | null, full = false) => (iso ? new Date(iso).toLocaleDateString("en-GB", { timeZone: "America/New_York", day: "numeric", month: full ? "long" : "short",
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
            {d.weeks.map((w, i) => <option key={w} value={w.slice(0, 10)}>{span(w, d.week_ends?.[i])}</option>)}
          </select>
        )}
        {d?.can_write && <Btn size="sm" onClick={write} disabled={writing || d.writing}>{writing || d.writing ? "Writing…" : d.properties.length ? "Write again" : "Write now"}</Btn>}
      </PageHead>
      <PageBody>
        {!d ? <div className="p-8 space-y-4 max-w-[1180px] mx-auto"><Skeleton className="h-8 w-80" /><Skeleton className="h-64" /></div>
          : !d.properties.length ? <div className="p-10 text-center text-muted">No weekly update has been written yet. It is written every Thursday at 7 am ET.</div>
          : (
            <>
              <div className="max-w-[1180px] mx-auto px-4 sm:px-8 pt-6">
                <h1 className="text-[20px] font-semibold text-fg">Update of {updated(d.written_at, true)}</h1>
                <div className="mt-1 text-[12px] text-muted">
                  This update covers {d.properties.length} properties under construction, for the week from {day(d.week)} to {day(d.week_end)}. It was written at {d.written_at ? new Date(d.written_at).toLocaleTimeString("en-US", { timeZone: "America/New_York", hour: "numeric", minute: "2-digit" }) + " ET" : ""}.
                </div>
              </div>
              <Summary ps={d.properties} go={go} />
              {(d.followups?.length ?? 0) > 0 && <FollowUps items={d.followups || []} me={d.answers_as || null} />}
              {d.properties.map((p, i) => <Sheet key={p.property_id} p={p} n={i + 1} of={d.properties.length} week={d.week || ""} me={d.answers_as || null} />)}
            </>
          )}
      </PageBody>
    </>
  );
}

function Sheet({ p, n, of, week, me }: { p: Week; n: number; of: number; week: string; me: string | null }) {
  const s = STATUS[p.status] || STATUS.steady;
  const site = p.site.logs ? `The contractor posted ${p.site.logs} daily log${p.site.logs > 1 ? "s" : ""}${p.site.photos ? ` with ${p.site.photos} photo${p.site.photos > 1 ? "s" : ""}` : " and no photos"} ${p.through ? `from ${day(p.week)} to ${day(p.through)}` : "this week"}.`
    : p.site.last_log ? `There has been no daily log since ${day(p.site.last_log)}.` : "There is no daily log yet.";
  const asks = Object.entries(p.asks || {}).filter(([, a]) => a.questions?.length);
  return (
    <section id={`p-${p.property_id}`} className="max-w-[1180px] mx-auto px-4 sm:px-8 pt-6 pb-9 border-b-8 border-line-soft" style={{ scrollMarginTop: 48 }}>
      <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1 pb-3 border-b border-line">
        <span className="text-faint text-[12px]">{n} of {of} · written {updated(p.at)}</span>
        <h2 className="text-[20px] font-semibold">{p.name}</h2>
        <span className={cn("font-medium whitespace-nowrap inline-flex items-center gap-1.5", s.tone)}><span className="h-2 w-2 rounded-full bg-current" />{s.label}</span>
        <div className="ml-auto text-right">
          <div className="text-[12px] text-muted">Finish</div>
          <div className="text-[16px] font-semibold leading-tight">{longMonth(p.finish)}</div>
          <div className="text-[12px] text-muted max-w-[260px]">{p.finish_note}</div>
        </div>
      </div>
      <p className="text-[15px] leading-relaxed max-w-[78ch] mt-3 mb-1">{p.where}</p>
      <p className="text-[12px] text-muted mb-3">{site}</p>

      {p.photos.length > 0 && (
        <div className="grid grid-cols-2 sm:grid-cols-3 gap-2.5 mb-2">
          {p.photos.map((ph) => (
            <figure key={ph.photo_id} className="m-0 min-w-0">
              <a href={`/api/brain/site/photo/${ph.photo_id}`} target="_blank" rel="noreferrer">
                {/* eslint-disable-next-line @next/next/no-img-element */}
                <img src={`/api/brain/site/photo/${ph.photo_id}`} alt="" loading="lazy" className="w-full h-[200px] object-cover rounded bg-line-soft" />
              </a>
              <figcaption className="text-[12px] text-muted mt-1">{ph.caption}{ph.date && !longMonth(ph.caption).includes(day(ph.date)) ? ` (${day(ph.date)})` : ""}</figcaption>
            </figure>
          ))}
        </div>
      )}

      {!p.photos.length && p.site.last_photo && <p className="text-[13px] text-muted mb-2">No new photos since {day(p.site.last_photo)}.</p>}

      <Part n={1} title="Work done against paid"><Progress p={p} /></Part>
      <Part n={2} title="Last week: Kelly's plan, the draw and the site"><PlanCheck plans={p.plan} d={p.draw} /></Part>
      <Part n={3} title="Next week: Kelly's plan"><NextPlan d={p.draw} /><SheetFacts d={p.draw} /></Part>
      <Part n={4} title="What needs doing">
        <div className="grid grid-cols-1 lg:grid-cols-2 gap-x-8 gap-y-4">
          <div className="min-w-0">
            <h4 className="text-[12px] font-semibold text-muted mb-1">Needs attention</h4>
            {p.attention.length ? (
              <ul>{p.attention.map((a, i) => <li key={i} className="flex gap-2 py-1.5 border-b border-line-soft"><span className="mt-[7px] h-1.5 w-1.5 shrink-0 rounded-full bg-high" />{a}</li>)}</ul>
            ) : <div className="text-faint py-1.5">Nothing this week.</div>}
          </div>
          <div className="min-w-0">
            <h4 className="text-[12px] font-semibold text-muted mb-1">Who does what</h4>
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
        </div>
      </Part>
      <Part n={5} title={me ? "Questions from RKB" : "Questions ready to send"}>
        {asks.length ? <div className="grid grid-cols-1 lg:grid-cols-2 gap-x-6">{asks.map(([to, a]) => <AskCard key={to} to={to} a={a} pid={p.property_id} week={week} me={me} />)}</div>
          : <div className="text-faint">No questions this week.</div>}
      </Part>

      <Notes p={p} />
    </section>
  );
}

/** One numbered section of a property. */
function Part({ n, title, children }: { n: number; title: string; children: React.ReactNode }) {
  return (
    <div className="mt-5 pt-4 border-t border-line-soft">
      <h3 className="flex items-center gap-2 text-[14px] font-semibold mb-2.5">
        <span className="inline-flex h-5 w-5 items-center justify-center rounded-full bg-line-soft text-[11px] text-muted">{n}</span>{title}
      </h3>
      {children}
    </div>
  );
}

/** The change since last week: up, down or level. */
function Change({ now, last }: { now: number; last?: number | null }) {
  if (last == null) return <span className="text-[12px] text-faint">first week</span>;
  const d = now - last;
  return d > 0 ? <span className="text-[12px] font-semibold text-good">▲ {d} pt{d === 1 ? "" : "s"}</span> : d < 0 ? <span className="text-[12px] font-semibold text-critical">▼ {-d} pt{d === -1 ? "" : "s"}</span> : <span className="text-[12px] text-faint">no change</span>;
}

/** Dollars without cents, for the figures beside the bars. */
const whole = (v: number) => v.toLocaleString("en-US", { style: "currency", currency: "USD", maximumFractionDigits: 0 });

/** Work paid ahead of work done, or the other way, in points. Five points either way is "level". */
const gapOf = (w?: Work | null, m?: Money | null) => (w && m?.comparable ? m.percent - w.percent : null);

/** Section 1: work done (with last week's mark) and paid, on one scale; then the lines that moved. */
function Progress({ p }: { p: Week }) {
  const w = p.work, m = p.money;
  const at = PHASES.find(([k]) => k === p.phase)?.[1];
  const gap = gapOf(w, m);
  const lines = w?.by_line || [];
  const up = lines.filter((l) => l.last != null && l.percent != null && l.percent > l.last).sort((a, b) => ((b.percent! - b.last!) * b.price) - ((a.percent! - a.last!) * a.price)).slice(0, 5);
  const down = lines.filter((l) => l.last != null && l.percent != null && l.percent < l.last);
  const bar = "relative h-3 rounded bg-line-soft";
  return (
    <div className="grid grid-cols-1 lg:grid-cols-2 gap-x-10 gap-y-4">
      <div className="min-w-0">
        <div className="grid grid-cols-[76px_minmax(0,1fr)] sm:grid-cols-[76px_minmax(0,1fr)_168px] items-center gap-x-3 gap-y-1 sm:gap-y-3">
          <span className="text-muted whitespace-nowrap">Work done</span>
          <div className={bar} role="progressbar" aria-valuenow={w?.percent || 0} aria-valuemin={0} aria-valuemax={100}>
            <div className="absolute inset-y-0 left-0 rounded bg-accent" style={{ width: `${Math.min(100, w?.percent || 0)}%` }} />
            {w?.last_percent != null && <div className="absolute -top-1 -bottom-1 w-0.5 bg-fg" style={{ left: `${Math.min(100, w.last_percent)}%` }} title={`Last week ${w.last_percent}%`} />}
          </div>
          <div className="min-w-0 col-span-2 sm:col-span-1 mb-2 sm:mb-0"><span className="text-[16px] font-semibold mr-2">{w ? `${w.percent}%` : "—"}</span>{w && <Change now={w.percent} last={w.last_percent} />}
            <div className="text-[12px] text-faint">{w?.last_percent != null ? `last week ${w.last_percent}%` : w ? "" : "no proposal on file"}{at ? ` · stage: ${at}` : ""}</div></div>

          <span className="text-muted">Paid</span>
          {m?.comparable ? (
            <div className={bar}>
              <div className="absolute inset-y-0 left-0 rounded bg-fg/60" style={{ width: `${Math.min(100, m.percent)}%` }} />
              <div className="absolute inset-y-0 bg-line-strong" style={{ left: `${Math.min(100, m.percent)}%`, width: `${Math.max(0, Math.min(100 - m.percent, (100 * m.held) / m.budget))}%` }} title="Held back" />
            </div>
          ) : <div className={cn(bar, "bg-[repeating-linear-gradient(45deg,var(--color-line-soft),var(--color-line-soft)_6px,transparent_6px,transparent_12px)]")} />}
          <div className="min-w-0 col-span-2 sm:col-span-1">
            <span className="text-[16px] font-semibold">{m?.comparable ? `${m.percent}%` : "—"}</span>
            <div className="text-[12px] text-faint">{!m ? "no money sheet" : m.comparable ? `${whole(m.paid)} of ${whole(m.budget)}${m.held ? ` · ${whole(m.held)} held back` : ""}${m.waiting ? ` · ${whole(m.waiting)} waiting` : ""}` : "not comparable"}</div>
          </div>
        </div>
        <div className={cn("mt-3 rounded px-3 py-2 text-[13px]", gap == null ? "bg-line-soft text-muted" : gap >= 5 ? "bg-critical-soft text-critical" : gap <= -5 ? "bg-good-soft text-good" : "bg-line-soft text-muted")}>
          {m && !m.comparable ? `Most of this job's bills (${m.other_bills}, ${usd(m.other_paid)}) are not tied to a proposal line in Buildertrend, so what is paid cannot be set against the work.`
            : gap == null ? "Paid cannot be set against the work: there is no proposal or money sheet."
            : gap >= 5 ? <>Paid is <b>{gap} points ahead</b> of the work done.</> : gap <= -5 ? <>Work done is <b>{-gap} points ahead</b> of the money paid.</> : "Paid and work done are level."}
        </div>
      </div>
      <div className="min-w-0">
        <h4 className="text-[12px] font-semibold text-muted mb-1">What moved since last week</h4>
        {w?.last_percent == null ? <div className="text-faint py-1">This is the first week with figures line by line.</div>
          : !up.length && !down.length ? <div className="text-faint py-1">No line moved this week.</div> : (
          <div className="overflow-x-auto"><table className="w-full border-collapse text-[13px]">
            <tbody>
              {up.map((l, i) => <tr key={`u${i}`}><td className="py-1.5 pr-2 border-b border-line-soft">{l.title}</td><td className="py-1.5 px-2 border-b border-line-soft text-right tnum text-muted">{whole(l.price)}</td><td className="py-1.5 pl-2 border-b border-line-soft text-right tnum whitespace-nowrap">{l.last}% → <b>{l.percent}%</b></td></tr>)}
              {down.map((l, i) => <tr key={`d${i}`} title={l.reason}><td className="py-1.5 pr-2 border-b border-line-soft">{l.title}<div className="text-[12px] text-faint">{l.reason}</div></td><td className="py-1.5 px-2 border-b border-line-soft text-right tnum text-muted align-top">{whole(l.price)}</td><td className="py-1.5 pl-2 border-b border-line-soft text-right tnum whitespace-nowrap text-critical align-top">{l.last}% → <b>{l.percent}%</b></td></tr>)}
            </tbody>
          </table></div>
        )}
      </div>
    </div>
  );
}

/** The summary on top: one row per property. */
function Summary({ ps, go }: { ps: Week[]; go: (pid: string) => void }) {
  const th = "py-1.5 px-2 text-left text-[12px] font-medium text-faint border-b border-line whitespace-nowrap";
  const td = "py-2 px-2 border-b border-line-soft align-top";
  return (
    <div className="max-w-[1180px] mx-auto px-4 sm:px-8 pt-4 pb-6 border-b-8 border-line-soft">
      <div className="overflow-x-auto">
        <table className="w-full border-collapse text-[13px]">
          <thead><tr><th className={th}>Property</th><th className={th}>Status</th><th className={cn(th, "text-right")}>Work done</th><th className={cn(th, "text-right")}>Paid</th><th className={th}>Paid vs work</th><th className={cn(th, "text-right")}>Kelly&apos;s plan done</th><th className={th}>Finish</th><th className={th}>Most pressing</th></tr></thead>
          <tbody>
            {ps.map((p) => {
              const st = STATUS[p.status] || STATUS.steady, w = p.work, m = p.money, gap = gapOf(w, m);
              const plan = p.plan?.[0];
              return (
                <tr key={p.property_id}>
                  <td className={cn(td, "min-w-[150px]")}><button type="button" onClick={() => go(p.property_id)} className="text-left text-accent hover:underline">{p.name}</button></td>
                  <td className={cn(td, "whitespace-nowrap font-medium", st.tone)}>{st.label}</td>
                  <td className={cn(td, "text-right tnum whitespace-nowrap")}>{w ? <>{w.last_percent != null && <span className="text-muted">{w.last_percent}% → </span>}<b>{w.percent}%</b> <Change now={w.percent} last={w.last_percent} /></> : "—"}</td>
                  <td className={cn(td, "text-right tnum")}>{m?.comparable ? `${m.percent}%` : "—"}</td>
                  <td className={cn(td, "whitespace-nowrap")}>{gap == null ? <span className="text-faint">—</span> : gap >= 5 ? <Tag tone="red">paid +{gap}</Tag> : gap <= -5 ? <Tag tone="green">work +{-gap}</Tag> : <Tag>level</Tag>}</td>
                  <td className={cn(td, "text-right tnum whitespace-nowrap")}>{plan ? `${plan.done} of ${plan.planned}` : <span className="text-faint">—</span>}</td>
                  <td className={cn(td, "whitespace-nowrap")}>{longMonth(p.finish)}</td>
                  <td className={cn(td, "min-w-[320px]")}>{p.attention[0] || ""}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      <p className="mt-2 text-[12px] text-faint">Work done: each proposal line judged from the logs and photos, weighted by price; a line keeps last week&apos;s figure unless a record shows a change. Paid: bills paid against the proposal and the approved change orders; money held back is shown apart. Kelly&apos;s plan done: the lines Kelly planned for the week that is over, shown done in the photos.</p>
    </div>
  );
}

/** Where the sentences come from. Each was checked against its note; one that failed is shown as it was noted. */
function Notes({ p }: { p: Week }) {
  const [open, setOpen] = React.useState(false);
  if (!p.polish || !p.notes?.length) return null;
  const kept = p.polish.kept.length;
  return (
    <div className="mt-6 pt-3 border-t border-line-soft text-[12px] text-faint">
      Every amount, date and name above was checked against the original notes.{kept > 0 && ` ${kept} line${kept > 1 ? "s are" : " is"} shown as first noted.`}{" "}
      <button type="button" onClick={() => setOpen(!open)} aria-expanded={open} className="underline underline-offset-2 hover:text-fg">{open ? "Hide the original notes" : "Show the original notes"}</button>
      {open && (
        <ul className="mt-2 grid gap-y-1.5">
          {p.notes.filter((n) => n.note !== n.text).map((n) => (
            <li key={n.where} className="grid sm:grid-cols-2 gap-x-6 border-b border-line-soft pb-1.5"><span className="text-muted">{n.text}</span><span>{n.note}</span></li>
          ))}
        </ul>
      )}
    </div>
  );
}

function AskCard({ to, a, pid, week, me }: { to: string; a: Ask; pid: string; week: string; me: string | null }) {
  const router = useRouter();
  const qc = useQueryClient();
  const [busy, setBusy] = React.useState(false);
  const open = () => {
    setBusy(true);
    api.post<{ draft_id: string }>(`/brain/weekly/${week.slice(0, 10)}/${pid}/ask/${to}`)
      .then(({ draft_id }) => router.push(`/replies/${draft_id}`))
      .catch((e) => { toast.error(errText(e)); setBusy(false); });
  };
  // Wes or Kelly answers the questions written to them; the other one's questions are shown with their answers.
  const mine = me === to;
  const save = (index: number, text: string) => api.post(`/brain/weekly/${week.slice(0, 10)}/${pid}/answer/${to}`, { index, text })
    .then(() => { qc.invalidateQueries({ queryKey: ["brain", "weekly"] }); toast.success(text.trim() ? "Answer saved. RKB sees it on this page." : "Answer taken back."); });
  const answered = Object.keys(a.answers || {}).length;
  return (
    <div className={cn("border rounded-md px-3 py-2.5 mb-2.5", mine ? "border-accent/50" : "border-line")}>
      <div className="flex items-center gap-2">
        <span className="font-medium">{mine ? "To you" : `To ${PERSON[to] || to}`}</span>
        <span className="text-[12px] text-muted">{a.questions.length} question{a.questions.length > 1 ? "s" : ""}{answered > 0 && ` · ${answered} answered`}</span>
      </div>
      <ol className="list-decimal pl-[18px] my-1.5 space-y-2">
        {a.questions.map((x, i) => (
          <li key={i}>
            {x}
            {mine ? <AnswerBox answer={a.answers?.[String(i)]} onSave={(t) => save(i, t)} />
              : a.answers?.[String(i)] && <Said a={a.answers[String(i)]} />}
          </li>
        ))}
      </ol>
      {!me && <Btn size="sm" variant="accent" onClick={open} disabled={busy}>{busy ? "Opening…" : a.draft_id ? "Open the email" : "Review and send"}</Btn>}
    </div>
  );
}

/** An answer as RKB (or the other partner) reads it: the words, who wrote them and when (Eastern time). */
function Said({ a }: { a: Answer }) {
  const when = new Date(a.at).toLocaleString("en-US", { timeZone: "America/New_York", month: "short", day: "numeric", hour: "numeric", minute: "2-digit" });
  return (
    <div className="mt-1 border-l-2 border-accent/60 pl-2.5 text-[13px]">
      <div className="whitespace-pre-wrap text-fg">{a.text}</div>
      <div className="text-[11.5px] text-faint">{a.by_name || PERSON[a.by] || a.by} answered · {when} ET</div>
    </div>
  );
}

/** Wes's or Kelly's answer to one question: written here, saved when they press Save. Emptied and saved, it is taken back. */
function AnswerBox({ answer, onSave }: { answer?: Answer; onSave: (text: string) => Promise<unknown> }) {
  const [text, setText] = React.useState(answer?.text || "");
  const [editing, setEditing] = React.useState(!answer);
  const [busy, setBusy] = React.useState(false);
  if (answer && !editing) {
    return (
      <div className="mt-1">
        <Said a={answer} />
        <button type="button" onClick={() => { setText(answer.text); setEditing(true); }} className="mt-0.5 ml-2.5 text-[12px] text-accent hover:underline">Change the answer</button>
      </div>
    );
  }
  const go = () => {
    setBusy(true);
    onSave(text).then(() => setEditing(!text.trim())).catch((e) => toast.error(errText(e))).finally(() => setBusy(false));
  };
  return (
    <div className="mt-1.5 flex flex-col gap-1.5">
      <textarea value={text} onChange={(e) => setText(e.target.value)} rows={2} placeholder="Your answer"
        className="w-full rounded-md border border-line bg-elev px-2.5 py-1.5 text-[13px] leading-snug focus:outline-none focus:border-accent resize-y" />
      <div className="flex gap-2">
        <Btn size="sm" variant="accent" onClick={go} disabled={busy || (!text.trim() && !answer)}>{busy ? "Saving…" : "Save the answer"}</Btn>
        {answer && <Btn size="sm" onClick={() => setEditing(false)} disabled={busy}>Cancel</Btn>}
      </div>
    </div>
  );
}

/** ROI's open follow-ups (worked out from the records). Wes's and Kelly's login answers them here; RKB sees the answered ones. */
function FollowUps({ items, me }: { items: FollowUp[]; me: string | null }) {
  const qc = useQueryClient();
  const save = (key: string, text: string) => api.post("/brain/followups/answer", { key, text })
    .then(() => { qc.invalidateQueries({ queryKey: ["brain", "weekly"] }); toast.success(text.trim() ? "Answer saved. RKB sees it on this page." : "Answer taken back."); });
  return (
    <section className="max-w-[1180px] mx-auto px-4 sm:px-8 pt-6 pb-6 border-b-8 border-line-soft">
      <h2 className="text-[16px] font-semibold">{me ? "Follow-ups for ROI Blocks" : "ROI's answers to its follow-ups"}</h2>
      <div className="mt-0.5 text-[12px] text-muted">{me ? "What RKB is waiting on from ROI. Answer each one here; RKB reads the answers on this page." : "What Wes or Kelly wrote against an open follow-up."}</div>
      <ol className="mt-3 divide-y divide-line-soft">
        {items.map((f) => (
          <li key={f.key} className="py-2.5">
            <div className="flex items-baseline gap-2 flex-wrap">
              <span className="font-medium">{f.title}</span>
              {f.property && <span className="text-[12px] text-muted">{f.property}</span>}
              {f.days != null && f.days > 0 && <span className={cn("text-[12px]", f.level === "high" ? "text-critical" : "text-faint")}>{f.days} day{f.days === 1 ? "" : "s"}</span>}
            </div>
            {f.detail && <div className="text-[12.5px] text-muted">{f.detail}</div>}
            {me ? <AnswerBox answer={f.answer || undefined} onSave={(t) => save(f.key, t)} /> : f.answer && <Said a={f.answer} />}
          </li>
        ))}
      </ol>
    </section>
  );
}
