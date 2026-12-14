"use client";

/* Kelly's draw sheet on the weekly page, in the property's own sections (2026-12-14: "it seems like we
   are reading two things in one property"). The Excel sheet is read cell by cell on the server:
   - PlanCheck: Kelly's plan for the week that is over, what was drawn since and what the site shows;
   - NextPlan: what Kelly plans to draw next;
   - SheetFacts: the sheet itself (drawn so far, Kelly's note, the checks against Buildertrend, every line).
   Every figure comes from the sheet or from Buildertrend; only "in photos" and the like is a reading,
   and work that only the contractor's log claims is "logged only". */

import * as React from "react";
import { ExternalLink } from "lucide-react";
import { Tag, type Tone } from "@/components/ds";
import { cn } from "@/lib/utils";

type Seen = "shown" | "logged" | "partly" | "not_shown" | "not_checked";
type Line = { key: string; title: string; before?: number | null; after?: number | null; contractor: number; held: number; note?: string; seen?: Seen; why?: string };
type Billed = { diff: number; bills: { number?: string; title?: string; amount?: number; status: string; on: string }[] } | null;
type Part = { contractor: number; held: number; amount: number; kind: string; billed: Billed; lines: Line[] };
type SheetView = {
  sha256: string; filename: string; sent: string; contractor: string; notes: { on: string; text: string }[];
  cost: number; drawn: number; held: number; percent?: number | null; left: number; draws: number; tied: number;
  this: Part | null; planned: (Part & { week: string }) | null;
  outside: { title: string; amount: number }[]; checks: { level: "fix" | "note"; text: string; refs?: string[] }[];
  lines: { title: string; group: string; cost: number; drawn: number; planned: number; left: number }[];
};
export type Draw = {
  state: "none" | "unread" | "ok"; due?: string | null; late: boolean; sheets: SheetView[]; elsewhere: string[];
  unread?: { filename: string; sent: string; error: string; sha256: string } | null;
};
export type Outcome = "done" | "logged" | "partly" | "paid_not_seen" | "not_done" | "not_checked" | "unplanned";
export type Plan = {
  sent: string; week?: string | null; since?: string | null; contractor: string; planned: number; done: number; planned_amount: number; drawn_amount: number;
  lines: { key?: string; title: string; planned: number; drawn: number; before?: number | null; after?: number | null; seen: Seen; why: string; result: Outcome }[];
};

export const usd = (v?: number | null) => (v || 0).toLocaleString("en-US", { style: "currency", currency: "USD" });
/** A moment as a day in Eastern time; a bare calendar day as it is. */
const day = (s?: string | null) => (s ? new Date(s.length === 10 ? `${s}T12:00:00Z` : s).toLocaleDateString("en-GB", { timeZone: s.length === 10 ? "UTC" : "America/New_York", day: "numeric", month: "long" }) : "");
const open = (sha: string) => `/api/evidence/original/${sha}`;
const FOLD = 8;

export const RESULT: Record<Outcome, { label: string; tone: Tone; hint: string }> = {
  done: { label: "Done", tone: "green", hint: "The photos show it done to the planned share." },
  logged: { label: "Logged only", tone: "amber", hint: "The contractor's log says it is done; no photo shows it." },
  partly: { label: "Partly", tone: "amber", hint: "The photos or logs show some of it." },
  paid_not_seen: { label: "Drawn, not seen", tone: "red", hint: "Money was drawn for it, and nothing on site shows the work." },
  not_done: { label: "Not done", tone: "red", hint: "Not drawn, and nothing on site shows it." },
  not_checked: { label: "Not checked", tone: "gray", hint: "The reading did not answer for this line." },
  unplanned: { label: "Drawn, not planned", tone: "amber", hint: "Drawn since, though Kelly's plan did not have it." },
};
const SEEN: Record<Seen, { label: string; tone: Tone }> = {
  shown: { label: "In photos", tone: "green" }, logged: { label: "Logged only", tone: "gray" }, partly: { label: "Partly seen", tone: "amber" },
  not_shown: { label: "Not seen yet", tone: "gray" }, not_checked: { label: "Not checked", tone: "gray" },
};

const th = "py-1.5 px-2 text-left text-[12px] font-medium text-faint border-b border-line whitespace-nowrap";
const td = "py-1.5 px-2 border-b border-line-soft align-top";

/** Section 2: Kelly's plan for the week that is over, against what was drawn and what the site shows. */
export function PlanCheck({ plans, d }: { plans?: Plan[] | null; d?: Draw | null }) {
  if (!plans?.length) {
    const why = !d || d.state === "none" ? "Kelly has not sent a draw sheet for this job, so there is no plan to check."
      : "Kelly's sheets have no plan for a week that is already over.";
    return <p className="text-faint">{why}</p>;
  }
  return <>{plans.map((p, i) => <OnePlan key={i} p={p} many={plans.length > 1} />)}</>;
}

function OnePlan({ p, many }: { p: Plan; many: boolean }) {
  const unplanned = p.lines.filter((l) => l.result === "unplanned");
  return (
    <div className="mb-4 last:mb-0 min-w-0">
      <p className="mb-2">
        {many && p.contractor ? `${p.contractor}: ` : ""}Kelly&apos;s sheet of {day(p.sent)} planned {p.planned} line{p.planned === 1 ? "" : "s"} ({usd(p.planned_amount)}) for the week of {day(p.week)}:{" "}
        <b>{p.done} of {p.planned} done as planned</b>.
        {p.since ? <span className="text-muted"> Drawn since, on the sheet of {day(p.since)}: {usd(p.drawn_amount)}{unplanned.length ? `, of which ${usd(unplanned.reduce((a, l) => a + l.drawn, 0))} was not in the plan` : ""}.</span>
          : <span className="text-muted"> No sheet has come since, so nothing of it has been drawn on a sheet.</span>}
      </p>
      <div className="overflow-x-auto">
        <table className="w-full border-collapse text-[13px]">
          <thead><tr><th className={th}>Line</th><th className={cn(th, "text-right")}>Kelly planned</th><th className={cn(th, "text-right")}>Drawn since</th><th className={th}>What the site shows</th><th className={th}>Result</th></tr></thead>
          <tbody>
            {p.lines.map((l, i) => {
              const r = RESULT[l.result] || RESULT.not_checked;
              return (
                <tr key={l.key || i}>
                  <td className={cn(td, "min-w-[180px]")}>{l.title}{l.before != null && l.after != null && <div className="text-[12px] text-faint tnum">{l.before}% → {l.after}% of the line</div>}</td>
                  <td className={cn(td, "text-right tnum whitespace-nowrap")}>{l.planned > 0 ? usd(l.planned) : <span className="text-faint">not planned</span>}</td>
                  <td className={cn(td, "text-right tnum whitespace-nowrap", !l.drawn && "text-faint")}>{usd(l.drawn)}</td>
                  <td className={cn(td, "min-w-[220px]", !l.why && "text-faint")}>{l.why || SEEN[l.seen]?.label || ""}</td>
                  <td className={cn(td, "whitespace-nowrap")}><Tag tone={r.tone} title={r.hint}>{r.label}</Tag></td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </div>
  );
}

/** Section 3: what Kelly plans to draw next, with what the site shows of each line so far. */
export function NextPlan({ d }: { d?: Draw | null }) {
  if (!d || d.state === "none") return <p className="text-faint">No draw sheet for this job.</p>;
  if (!d.sheets.length) return <p className="text-faint">Kelly&apos;s sheet could not be read, so the plan is not known.</p>;
  return <>{d.sheets.map((s) => <OneNext key={s.sha256} s={s} many={d.sheets.length > 1} />)}</>;
}

function OneNext({ s, many }: { s: SheetView; many: boolean }) {
  const [more, setMore] = React.useState(false);
  const p = s.planned;
  if (!p) return <p className="text-faint mb-3">{many && s.contractor ? `${s.contractor}: ` : ""}Kelly&apos;s sheet of {day(s.sent)} plans no draw for the following week.</p>;
  const rows = more ? p.lines : p.lines.slice(0, FOLD);
  const billed = p.billed?.bills?.length ? ` Already billed in Buildertrend: ${p.billed.bills.map((b) => `${usd(b.amount)} ${b.status}`).join("; ")}.` : "";
  return (
    <div className="mb-4 last:mb-0 min-w-0">
      <p className="mb-2">{many && s.contractor ? `${s.contractor}: ` : ""}For the week of {day(p.week)}: <b>{usd(p.amount)}</b> <span className="text-muted">({usd(p.contractor)} to the contractor, {usd(p.held)} held back).{billed}</span></p>
      <div className="overflow-x-auto">
        <table className="w-full border-collapse text-[13px]">
          <thead><tr><th className={th}>Line</th><th className={cn(th, "text-right")}>Of the line</th><th className={cn(th, "text-right")}>Amount</th><th className={th}>Site so far</th></tr></thead>
          <tbody>
            {rows.map((l) => (
              <tr key={l.key}>
                <td className={cn(td, "min-w-[180px]")} title={l.note || undefined}>{l.title}</td>
                <td className={cn(td, "text-right tnum whitespace-nowrap text-muted")}>{l.before ?? "—"}% → {l.after ?? "—"}%</td>
                <td className={cn(td, "text-right tnum whitespace-nowrap")}>{usd(l.contractor + l.held)}</td>
                <td className={cn(td, "min-w-[200px]")}><Tag tone={SEEN[l.seen || "not_checked"].tone}>{SEEN[l.seen || "not_checked"].label}</Tag>{l.why && <span className="ml-2 text-[12px] text-faint">{l.why}</span>}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {p.lines.length > FOLD && <button type="button" onClick={() => setMore(!more)} className="mt-1 text-[12px] text-muted hover:text-fg underline underline-offset-2">{more ? "Show fewer" : `Show all ${p.lines.length} lines`}</button>}
    </div>
  );
}

/** Under section 3: the sheet itself — how much has been drawn, Kelly's note, the checks against Buildertrend, every line. */
export function SheetFacts({ d }: { d?: Draw | null }) {
  if (!d || d.state === "none") return null;
  return (
    <div className="mt-3 pt-3 border-t border-line-soft text-[13px]">
      {d.unread && (
        <p className="mb-2"><span className="text-high font-medium">A sheet could not be read.</span>{" "}
          <a className="hover:underline" href={open(d.unread.sha256)} target="_blank" rel="noreferrer">{d.unread.filename}</a>, sent on {day(d.unread.sent)}: {d.unread.error}.</p>
      )}
      {d.sheets.map((s) => <Facts key={s.sha256} s={s} due={d.late ? d.due : null} />)}
    </div>
  );
}

function Facts({ s, due }: { s: SheetView; due?: string | null }) {
  const [all, setAll] = React.useState(false);
  const [checks, setChecks] = React.useState(false);
  const fix = s.checks.filter((c) => c.level === "fix").length;
  return (
    <div className="mb-3 last:mb-0">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-muted">
        <span className="font-medium text-fg">Kelly&apos;s sheet of {day(s.sent)}{s.contractor ? `, ${s.contractor}` : ""}</span>
        <span>{s.percent ?? "—"}% drawn: {usd(s.drawn)} of {usd(s.cost)}, of which {usd(s.held)} held back</span>
        {due && <Tag tone="amber">This week&apos;s sheet, due {day(due)}, has not come</Tag>}
        <a href={open(s.sha256)} target="_blank" rel="noreferrer" title={s.filename} className="inline-flex items-center gap-1 text-[12px] hover:text-fg">Open the sheet <ExternalLink size={12} /></a>
      </div>
      {s.notes.length > 0 && <p className="mt-1 text-muted">{s.notes.map((n, i) => <span key={i}>{i > 0 && " "}Kelly wrote on {day(n.on)}: “{n.text}”</span>)}</p>}
      <div className="mt-1 flex flex-wrap gap-x-4 text-[12px] text-muted">
        {s.checks.length > 0 && <button type="button" onClick={() => setChecks(!checks)} aria-expanded={checks} className="underline underline-offset-2 hover:text-fg">
          {checks ? "Hide the checks" : `Checked against Buildertrend: ${s.checks.length} point${s.checks.length > 1 ? "s" : ""}${fix ? `, ${fix} to look at` : ""}`}</button>}
        <button type="button" onClick={() => setAll(!all)} aria-expanded={all} className="underline underline-offset-2 hover:text-fg">{all ? "Hide the lines" : `Every line of the sheet (${s.lines.length})`}</button>
      </div>
      {checks && (
        <ul className="mt-1.5">
          {s.checks.map((c, i) => (
            <li key={i} className="flex gap-2 py-1" title={c.refs?.join(", ") || undefined}><span className={cn("mt-[7px] h-1.5 w-1.5 shrink-0 rounded-full", c.level === "fix" ? "bg-high" : "bg-line-strong")} /><span className="min-w-0">{c.text}</span></li>
          ))}
        </ul>
      )}
      {all && <AllLines s={s} />}
    </div>
  );
}

function AllLines({ s }: { s: SheetView }) {
  return (
    <div className="mt-2 overflow-x-auto">
      <table className="w-full text-[12px] border-collapse">
        <thead><tr><th className={th}>Line</th><th className={cn(th, "text-right")}>Builder cost</th><th className={cn(th, "text-right")}>Drawn</th><th className={cn(th, "text-right")}>Share</th><th className={cn(th, "text-right")}>Planned</th><th className={cn(th, "text-right")}>Left after</th></tr></thead>
        <tbody>
          {s.lines.map((l, i) => (
            <tr key={i}>
              <td className={td}>{l.title}</td><td className={cn(td, "text-right tnum")}>{usd(l.cost)}</td>
              <td className={cn(td, "text-right tnum", !l.drawn && "text-faint")}>{l.drawn ? usd(l.drawn) : "—"}</td>
              <td className={cn(td, "text-right tnum", !l.drawn && "text-faint")}>{l.drawn && l.cost ? `${Math.round((100 * l.drawn) / l.cost)}%` : "—"}</td>
              <td className={cn(td, "text-right tnum", !l.planned && "text-faint")}>{l.planned ? usd(l.planned) : "—"}</td>
              <td className={cn(td, "text-right tnum")}>{usd(l.left)}</td>
            </tr>
          ))}
        </tbody>
      </table>
      {s.outside.length > 0 && <p className="mt-2 text-[12px] text-muted">Billed under other orders, and not part of this sheet: {s.outside.map((o) => `${o.title} ${usd(o.amount)}`).join(", ")}.</p>}
      <p className="mt-1 text-[12px] text-faint">Amounts include the 10% held back. {s.tied} of the {s.draws} draws on the sheet match a Buildertrend bill to the dollar.</p>
    </div>
  );
}
