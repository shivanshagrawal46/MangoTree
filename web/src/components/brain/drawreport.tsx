"use client";

/* Kelly's draw report on the weekly page (2026-12-10). The Excel sheet, read cell by cell on the
   server: the last draw, what Kelly plans for the coming week, what the logs and photos show of each
   line, and where the sheet does not agree with Buildertrend. Every figure comes from the sheet or
   from Buildertrend; only "in photos" and the like is a reading,
   and work that only the contractor's log claims is marked "logged only". */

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
  this: Part | null; planned: (Part & { week: string }) | null; last_plan: { sent: string; lines: { title: string; planned: number; drawn: number }[] } | null;
  outside: { title: string; amount: number }[]; checks: { level: "fix" | "note"; text: string; refs?: string[] }[];
  lines: { title: string; group: string; cost: number; drawn: number; planned: number; left: number }[];
};
export type Draw = {
  state: "none" | "unread" | "ok"; due?: string | null; late: boolean; sheets: SheetView[]; elsewhere: string[];
  unread?: { filename: string; sent: string; error: string; sha256: string } | null;
};

const usd = (v?: number | null) => (v || 0).toLocaleString("en-US", { style: "currency", currency: "USD" });
/** A moment as a day in Eastern time; a bare calendar day as it is. */
const day = (s?: string | null) => (s ? new Date(s.length === 10 ? `${s}T12:00:00Z` : s).toLocaleDateString("en-GB", { timeZone: s.length === 10 ? "UTC" : "America/New_York", day: "numeric", month: "long" }) : "");
const open = (sha: string) => `/api/evidence/original/${sha}`;
/** What became of the draw, in words. The bill numbers are in the tooltip. */
const billed = (p: Part, plan?: boolean) => {
  const bs = p.billed?.bills || [];
  if (!bs.length) return plan ? "" : "No bill for this draw was found in Buildertrend.";
  const is = (b: { status: string }) => `${b.status.startsWith("paid") ? "was" : "is"} ${b.status}`;
  return (plan ? "This has already been billed. " : "") + (bs.length === 1 ? `The bill ${is(bs[0])}.` : bs.map((b) => `The ${usd(b.amount)} bill ${is(b)}.`).join(" "));
};
const FOLD = 6;
const RANK: Record<string, number> = { not_shown: 0, partly: 1, logged: 2, not_checked: 3, shown: 4 };

export function DrawReport({ d }: { d?: Draw | null }) {
  if (!d) return null;
  if (d.state === "none") {
    return <div className="mt-7 pt-3 border-t border-line-soft text-[12px] text-faint">Kelly has not sent a draw sheet for this job.</div>;
  }
  return (
    <div className="mt-7 pt-4 border-t border-line-soft">
      {d.unread && (
        <p className="mb-2 text-[13px]"><span className="text-high font-medium">A sheet could not be read.</span>{" "}
          <a className="hover:underline" href={open(d.unread.sha256)} target="_blank" rel="noreferrer">{d.unread.filename}</a>, sent on {day(d.unread.sent)}: {d.unread.error}.</p>
      )}
      {d.sheets.map((s, i) => <One key={s.sha256 + i} s={s} due={d.late ? d.due : null} />)}
    </div>
  );
}

function One({ s, due }: { s: SheetView; due?: string | null }) {
  const [all, setAll] = React.useState(false);
  const missed = (s.last_plan?.lines || []).filter((l) => l.planned - l.drawn > 1);
  const pct = Math.max(0, Math.min(100, s.percent || 0));
  return (
    <div className="mb-5 last:mb-0">
      <div className="flex flex-wrap items-center gap-x-2.5 gap-y-1 mb-1">
        <h3 className="text-[13px] font-semibold">Kelly&apos;s draw report</h3>
        <span className="text-[12px] text-muted">The sheet of {day(s.sent)}{s.contractor ? `, for ${s.contractor}` : ""}</span>
        {due && <Tag tone="amber">This week&apos;s sheet, due {day(due)}, has not come</Tag>}
        <a href={open(s.sha256)} target="_blank" rel="noreferrer" title={s.filename} className="ml-auto inline-flex items-center gap-1 text-[12px] text-muted hover:text-fg">Open the sheet <ExternalLink size={12} /></a>
      </div>
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-[13px]">
        <span className="font-semibold">{s.percent ?? "—"}% drawn</span>
        <div className="h-1.5 w-40 rounded-full bg-line-soft overflow-hidden" aria-hidden><div className="h-full bg-accent" style={{ width: `${pct}%` }} /></div>
        <span className="text-muted">{usd(s.drawn)} of {usd(s.cost)} has been drawn, of which {usd(s.held)} is held back. {usd(s.left)} is left.</span>
      </div>
      {s.notes.length > 0 && <p className="mt-1.5 text-[13px] text-muted">{s.notes.map((n, i) => <span key={i}>{i > 0 && " "}Kelly wrote on {day(n.on)}: “{n.text}”</span>)}</p>}

      <div className="mt-3 grid grid-cols-1 lg:grid-cols-2 gap-x-8 gap-y-4">
        <PartTable title="Last draw" p={s.this} empty="Nothing has been drawn on this sheet yet." />
        <PartTable title={s.planned ? `Planned for the week of ${day(s.planned.week)}` : "Planned next"} p={s.planned} empty="Kelly planned nothing for the following week on this sheet." plan />
      </div>

      {(s.checks.length > 0 || missed.length > 0) && (
        <div className="mt-3">
          <div className="text-[12px] font-semibold text-muted mb-0.5">Checked against Buildertrend and Kelly&apos;s earlier sheets</div>
          <ul>
            {s.checks.map((c, i) => (
              <li key={i} className="flex gap-2 py-1 text-[13px]" title={c.refs?.join(", ") || undefined}><span className={cn("mt-[7px] h-1.5 w-1.5 shrink-0 rounded-full", c.level === "fix" ? "bg-high" : "bg-line-strong")} /><span className="min-w-0">{c.text}</span></li>
            ))}
            {missed.length > 0 && (
              <li className="flex gap-2 py-1 text-[13px]"><span className="mt-[7px] h-1.5 w-1.5 shrink-0 rounded-full bg-line-strong" />
                <span className="min-w-0">The sheet of {day(s.last_plan?.sent)} planned work that has not been drawn in full since: {missed.slice(0, 4).map((m) => `${m.title} (${usd(m.drawn)} of ${usd(m.planned)})`).join(", ")}{missed.length > 4 ? ` and ${missed.length - 4} more lines` : ""}.</span></li>
            )}
          </ul>
        </div>
      )}

      <button type="button" onClick={() => setAll(!all)} className="mt-1.5 text-[12px] text-muted hover:text-fg underline underline-offset-2" aria-expanded={all}>{all ? "Hide the lines" : `Every line of the sheet (${s.lines.length})`}</button>
      {all && <AllLines s={s} />}
    </div>
  );
}

const SEEN: Record<Seen, { label: string; plan: string; tone: Tone }> = {
  shown: { label: "In photos", plan: "In photos", tone: "green" }, logged: { label: "Logged only", plan: "Logged only", tone: "gray" }, partly: { label: "Partly seen", plan: "Partly seen", tone: "amber" },
  not_shown: { label: "Not seen", plan: "Not seen yet", tone: "red" }, not_checked: { label: "Not checked", plan: "Not checked", tone: "gray" },
};

function PartTable({ title, p, empty, plan }: { title: string; p: Part | null; empty: string; plan?: boolean }) {
  const [more, setMore] = React.useState(false);
  if (!p) return <div><div className="text-[12px] font-semibold text-muted pb-1 border-b border-line">{title}</div><div className="py-2 text-faint text-[13px]">{empty}</div></div>;
  const fold = p.lines.length > FOLD + 1;
  const ordered = fold ? [...p.lines].sort((a, b) => (RANK[a.seen || "not_checked"] ?? 3) - (RANK[b.seen || "not_checked"] ?? 3)) : p.lines;
  const rows = fold && !more ? ordered.slice(0, FOLD) : ordered;
  const seen = p.lines.filter((l) => l.seen === "shown").length;
  return (
    <div className="min-w-0">
      <div className="flex items-baseline gap-2 pb-1 border-b border-line">
        <span className="text-[12px] font-semibold text-muted">{title}</span>
        <span className="ml-auto text-[13px] font-semibold tnum">{usd(p.contractor)}</span>
      </div>
      <div className="pt-1 pb-0.5 text-[12px] text-faint" title={p.billed?.bills.map((b) => b.number).join(", ")}>
        {p.held > 0 ? `A further ${usd(p.held)} is held back. ` : "Nothing is held back. "}{billed(p, plan)}
      </div>
      <ul>
        {rows.map((l) => {
          const k = SEEN[l.seen || "not_checked"];
          return (
            <li key={l.key} className="py-1.5 border-b border-line-soft text-[13px]">
              <div className="flex flex-wrap items-baseline gap-x-3 gap-y-0.5">
                <span className="flex-[1_1_150px] min-w-0" title={l.note || undefined}>{l.title}</span>
                <span className="shrink-0 text-muted tnum whitespace-nowrap" title="Share of the line drawn, before and after">{l.before ?? "—"}% → {l.after ?? "—"}%</span>
                <span className="shrink-0 w-[78px] text-right tnum">{usd(l.contractor)}</span>
                <span className="shrink-0 w-[92px] text-right"><Tag tone={k.tone === "red" && plan ? "gray" : k.tone}>{plan ? k.plan : k.label}</Tag></span>
              </div>
              {l.why && <div className="text-[12px] text-faint">{l.why}</div>}
            </li>
          );
        })}
      </ul>
      {fold && <button type="button" onClick={() => setMore(!more)} className="mt-1 text-[12px] text-muted hover:text-fg underline underline-offset-2">{more ? "Show fewer" : `Show all ${p.lines.length} lines (${seen} in the photos)`}</button>}
    </div>
  );
}

function AllLines({ s }: { s: SheetView }) {
  const th = "py-1.5 pr-3 text-left font-medium text-muted border-b border-line whitespace-nowrap";
  const td = "py-1 pr-3 border-b border-line-soft align-baseline";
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
