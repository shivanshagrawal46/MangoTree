"use client";

/* Step 2 · Quick check. Only the answer of RKB's rules on what page 1 holds.

   The answer first. When the 65% rule and the foreclosure test pass and nothing
   stops the deal, the page says "RKB can fund the deal" in green and celebrates,
   whatever the budget test says: the budget is Manju Sir's to look at and never
   holds the answer (asked for on 2026-11-21). Then the three rules as three rows,
   the one needing attention first, each with its working behind a click; then
   RKB's waterfall: what stands against the house, and what is left for RKB if
   the house had to be sold in a foreclosure. Nothing is entered here. */

import * as React from "react";
import { PartyPopper } from "lucide-react";
import { Button } from "@/components/ui";
import { cn } from "@/lib/utils";
import { num, pct, usd, type Assessment, type Flip } from "@/lib/uw";
import { MoneyTable, PageHead, Panel, Status, linkBtn, type Tone } from "./bits";
import { Celebrate, celebrated } from "./celebrate";
import { NewState } from "./newstate";
import { PhotosBlock } from "./photos";
import { BrainChat } from "@/components/brain/chat";
import type { PageProps } from "./workspace";

function Rule({ tone, word, name, line, figure, under, working }: { tone: Tone; word: string; name: string; line: React.ReactNode; figure: string; under: string; working: React.ReactNode }) {
  const [open, setOpen] = React.useState(false);
  return (
    <div className="grid grid-cols-[minmax(0,1fr)_auto] md:grid-cols-[170px_minmax(0,1fr)_auto] gap-x-3.5 gap-y-1 px-3.5 py-3 border-b border-line last:border-b-0 items-center">
      <div className="col-span-2 md:col-span-1"><Status tone={tone}>{word}</Status></div>
      <div className="min-w-0"><b className="font-semibold">{name}</b><div className="text-muted">{line}</div>
        <button type="button" className={cn(linkBtn, "font-normal text-[12px]")} onClick={() => setOpen(!open)}>{open ? "Hide the working" : "Show the working"}</button></div>
      <div className="text-right"><div className="text-[20px] font-bold tnum leading-tight">{figure}</div><div className="text-[11.5px] text-muted">{under}</div></div>
      {open && <div className="col-span-2 md:col-start-2 text-[12.5px] text-muted">{working}</div>}
    </div>
  );
}

/* One line of a waterfall: a name, a thin bar placed where the amount sits on the scale, the amount.
   Names and amounts stay in ink; the bar alone carries the colour. */
function Step({ label, note, from, size, scale, amount, kind }: { label: string; note?: string; from: number; size: number; scale: number; amount: string; kind: "start" | "less" | "left" | "rkb" | "short" }) {
  const left = Math.max(0, Math.min(100, (100 * from) / scale)), width = Math.max(0.6, Math.min(100 - left, (100 * Math.max(0, size)) / scale));
  const bar = { start: "bg-fg/55", less: "bg-fg/20", left: "bg-good", rkb: "bg-accent", short: "bg-critical" }[kind];
  const total = kind === "left" || kind === "start";
  return (
    <div className={cn("grid grid-cols-[minmax(0,1fr)_auto] sm:grid-cols-[minmax(0,230px)_minmax(0,1fr)_112px] gap-x-3 gap-y-1 items-center py-1.5 border-b border-line last:border-b-0", total && "font-semibold")} title={`${label}: ${amount}`}>
      <span className="min-w-0">{label}{note && <span className="text-muted font-normal"> · {note}</span>}</span>
      <span className="order-3 sm:order-none col-span-2 sm:col-span-1 relative h-2.5 rounded-[3px] bg-sunken"><span className={cn("absolute top-0 h-2.5 rounded-[3px]", bar)} style={{ left: `${left}%`, width: `${width}%` }} /></span>
      <span className="text-right tnum whitespace-nowrap">{amount}</span>
    </div>
  );
}

function Waterfall({ a }: { a: Assessment }) {
  const r = a.rule_65, fin = a.foreclosure.finished, m = a.money;
  const arv = fin.value || 1;
  const pc = (x: number) => `${Math.max(0, Math.min(100, (100 * x) / arv))}%`;
  const cushion = fin.left_for_rkb - fin.rkb_out;
  // What comes off the value, in the order it is paid, each bar hanging where the one before it ended.
  const off: { label: string; note: string; amount: number }[] = [
    { label: "Forced sale", note: "15% off", amount: fin.value - fin.marked_down },
    { label: "Selling cost", note: "8%", amount: fin.marked_down - fin.after_selling },
    { label: "Mortgage ahead of RKB", note: "paid first", amount: fin.mortgage_ahead },
    { label: "Its growth meanwhile", note: `${fin.months} months`, amount: fin.mortgage_growth },
    { label: "Holding the house", note: `${fin.months} months`, amount: fin.holding },
    { label: "Foreclosure cost", note: `about ${fin.months} months`, amount: fin.foreclosure_cost },
  ].filter((x) => x.amount > 0);
  const ends = off.map((_, i) => fin.value - off.slice(0, i + 1).reduce((s, x) => s + x.amount, 0));
  return (
    <Panel className="mt-3 overflow-hidden">
      <div className="px-3.5 py-2.5 border-b border-line"><h3 className="text-[13.5px] font-semibold">RKB&apos;s waterfall</h3>
        <p className="text-[12.5px] text-muted">From the value of the finished house down to RKB. The note is the owner&apos;s number and is not used here.</p></div>
      <div className="grid grid-cols-1 lg:grid-cols-2">
        <div className="px-3.5 py-3 lg:border-r border-b lg:border-b-0 border-line">
          <h4 className="font-semibold mb-2">What stands against the house</h4>
          {/* One bar the width of the after-repair value: the mortgage ahead, then RKB's money, and the 65% line. */}
          <div className="relative pt-5 pb-5">
            <div className="flex h-3.5 rounded-[4px] bg-sunken overflow-hidden gap-[2px]" role="img" aria-label={`${usd(r.exposure)} stands against a house worth ${usd(arv)}; the limit is ${usd(r.limit_amount)}`}>
              {m.staying > 0 && <span className="bg-fg/45 h-full" style={{ width: pc(m.staying) }} title={`Mortgage that stays ahead of RKB: ${usd(m.staying)}`} />}
              <span className={cn("h-full", r.passed ? "bg-accent" : "bg-critical")} style={{ width: pc(r.rkb_money) }} title={`RKB's money in the deal: ${usd(r.rkb_money)}`} />
            </div>
            <span className="absolute top-3.5 bottom-3.5 w-[2px] bg-fg" style={{ left: `${r.limit * 100}%` }} />
            <span className="absolute top-0 text-[11px] font-semibold -translate-x-1/2 whitespace-nowrap" style={{ left: `${r.limit * 100}%` }}>65% limit · {usd(r.limit_amount)}</span>
            <span className="absolute bottom-0 left-0 text-[11px] text-muted">$0</span>
            <span className="absolute bottom-0 right-0 text-[11px] text-muted">ARV {usd(arv)}</span>
          </div>
          <div className="flex flex-wrap gap-x-4 gap-y-1 text-[12px] text-muted mb-2">
            {m.staying > 0 && <span className="inline-flex items-center gap-1.5"><i className="h-2.5 w-2.5 rounded-[2px] bg-fg/45" />Mortgage ahead of RKB</span>}
            <span className="inline-flex items-center gap-1.5"><i className={cn("h-2.5 w-2.5 rounded-[2px]", r.passed ? "bg-accent" : "bg-critical")} />RKB&apos;s money in the deal</span>
          </div>
          <MoneyTable rows={[...r.parts.filter((p) => p.amount > 0).map((p) => ({ label: p.label, amount: usd(p.amount, true) })),
            ...(m.commission.known ? [] : [{ label: "Paid to ROI Blocks at closing", amount: "after the price to the owner" }])]}
            total={{ label: `Stands against the house · ${pct(r.ratio)} of ARV`, amount: usd(r.exposure, true) }} />
          <MoneyTable rows={[{ label: "65% of the after-repair value", amount: usd(r.limit_amount, true) }, { label: r.room >= 0 ? "Room under the limit" : "Over the limit by", amount: usd(Math.abs(r.room), true) },
            ...(r.max_purchase != null ? [{ label: "Most that can be paid for the house at this builder's cost", amount: usd(r.max_purchase, true) }] : [])]} />
        </div>
        <div className="px-3.5 py-3">
          <h4 className="font-semibold mb-2">If RKB had to foreclose</h4>
          <Step label="Finished house (ARV)" from={0} size={fin.value} scale={arv} amount={usd(fin.value)} kind="start" />
          {off.map((x, i) => <Step key={x.label} label={x.label} note={x.note} from={ends[i]} size={x.amount} scale={arv} amount={`− ${usd(x.amount)}`} kind="less" />)}
          <Step label="Left for RKB" from={0} size={fin.left_for_rkb} scale={arv} amount={usd(fin.left_for_rkb)} kind={fin.passed ? "left" : "short"} />
          <Step label="RKB's money in the deal" from={0} size={fin.rkb_out} scale={arv} amount={`− ${usd(fin.rkb_out)}`} kind="rkb" />
          <Step label={cushion >= 0 ? "Cushion after RKB is repaid" : "RKB is short by"} from={cushion >= 0 ? fin.rkb_out : Math.max(0, fin.left_for_rkb)} size={Math.abs(cushion)} scale={arv} amount={usd(Math.abs(cushion))} kind={cushion >= 0 ? "left" : "short"} />
          <p className="mt-2 text-[12px] text-muted">{a.foreclosure.state_route ? `${a.state_name ?? "This state"}: ${a.foreclosure.state_route}.` : ""}{a.foreclosure.estimate ? " The months and the cost are RKB's estimate." : ""}{a.foreclosure.worst_case ? " This state is not set up, so the slowest and costliest foreclosure we know is assumed." : ""}</p>
        </div>
      </div>
      {a.flip && <Sale flip={a.flip} />}
    </Panel>
  );
}

/* One line of the sale waterfall, kept to a single line: the name with its note (cut short when long; the whole of
   it shows on hover), the bar where the amount sits on the scale, the amount. */
function Line({ label, note, est, more, from, size, scale, amount, kind }: { label: string; note?: string; est?: boolean; more?: string | null; from: number; size: number; scale: number; amount: string; kind: "start" | "less" | "left" | "rkb" | "short" }) {
  const left = Math.max(0, Math.min(100, (100 * from) / scale)), width = Math.max(0.6, Math.min(100 - left, (100 * Math.max(0, size)) / scale));
  const bar = { start: "bg-fg/55", less: "bg-fg/20", left: "bg-good", rkb: "bg-accent", short: "bg-critical" }[kind];
  const total = kind !== "less" && kind !== "rkb";
  return (
    <div className={cn("grid grid-cols-[minmax(0,1fr)_92px] sm:grid-cols-[minmax(0,300px)_minmax(0,1fr)_92px] lg:grid-cols-[minmax(0,430px)_minmax(0,1fr)_92px] gap-x-3 items-center h-[25px] border-b border-line last:border-b-0", total && "font-semibold")}
      title={`${label}${note ? ` · ${note}` : ""}: ${amount}${est ? " (estimate: RKB's usual figure for a flip, not on the file)" : ""}${more ? `. ${more}` : ""}`}>
      <span className="truncate">{label}{est && <span className="ml-1 px-1 rounded-[3px] bg-high-soft text-high text-[10.5px] font-semibold align-[1px]">est.</span>}{note && <span className="text-muted font-normal"> · {note}</span>}</span>
      <span className="hidden sm:block relative h-2 rounded-[3px] bg-sunken"><span className={cn("absolute top-0 h-2 rounded-[3px]", bar)} style={{ left: `${left}%`, width: `${width}%` }} /></span>
      <span className="text-right tnum whitespace-nowrap">{amount}</span>
    </div>
  );
}

/* A purchase, when the finished house is sold: the same waterfall as above, one line a row. Every cost in the order
   it is met, each bar hanging where the one before it ended, down to what is left. What RKB collects is in the
   accent colour. */
function Sale({ flip }: { flip: Flip }) {
  const price = flip.sale_price || 1;
  // Where each bar starts: what is still left of the sale price after this row and every row before it.
  const amounts = flip.groups.flatMap((g) => g.rows.map((r) => r.amount));
  const before = flip.groups.map((_, i) => flip.groups.slice(0, i).reduce((n, g) => n + g.rows.length, 0));
  const leftAfter = (n: number) => flip.sale_price - amounts.slice(0, n + 1).reduce((s, x) => s + x, 0);
  return (
    <div className="border-t border-line px-3.5 py-3">
      <div className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1 mb-1.5">
        <h4 className="font-semibold">When the house is sold <span className="text-muted font-normal">· the whole deal, {flip.months} months</span></h4>
        <span className="text-[12.5px] text-muted">RKB collects <b className="font-semibold text-fg tnum">{usd(flip.rkb_collects)}</b> on {usd(flip.loan)} in {flip.months} months</span>
      </div>
      <Line label="Sale price" note="the value after repair" from={0} size={flip.sale_price} scale={price} amount={usd(flip.sale_price)} kind="start" />
      {flip.groups.map((g, gi) => (
        <React.Fragment key={g.key}>
          <div className="flex items-center justify-between h-[22px] mt-1 text-[11px] font-semibold uppercase tracking-wide text-muted border-b border-line"><span>{g.title}</span><span className="tnum">− {usd(g.total)}</span></div>
          {g.rows.map((r, ri) => <Line key={r.label} label={r.label} note={r.note} est={r.estimate} more={r.more} from={Math.max(0, leftAfter(before[gi] + ri))} size={r.amount} scale={price} amount={`− ${usd(r.amount)}`} kind={g.key === "rkb" ? "rkb" : "less"} />)}
          {g.key === "sale" && <Line label="Net from the sale" from={0} size={flip.net_sale} scale={price} amount={usd(flip.net_sale)} kind="start" />}
        </React.Fragment>
      ))}
      <Line label={flip.left >= 0 ? "Left after everything is paid" : "Short after everything is paid"} note="the profit; how it is shared is not set" from={0} size={Math.abs(flip.left)} scale={price} amount={usd(Math.abs(flip.left))} kind={flip.left >= 0 ? "left" : "short"} />
      <p className="mt-2 text-[12px] text-muted">RKB&apos;s money is the purchase price plus the renovation, the figure the 65% rule counts. <b className="font-semibold">est.</b> is RKB&apos;s usual figure for a flip, not on the file; the contract or the title company gives the real one. Taxes: the law&apos;s default, half to each side.</p>
    </div>
  );
}

/* One number of the deal: a small grey label, the number large, one comparison under it. Red only when it breaks a rule. */
function Tile({ label, value, sub, bad, children }: { label: string; value: string; sub?: string; bad?: boolean; children?: React.ReactNode }) {
  return (
    <div className="px-3.5 py-3 border-r border-b md:border-b-0 border-line last:border-r-0 min-w-0">
      <div className="text-[12px] text-muted truncate">{label}</div>
      <div className={cn("text-[21px] font-semibold tnum leading-tight mt-0.5", bad && "text-critical")}>{value}</div>
      {children}
      {sub && <div className="text-[12px] text-muted mt-1 truncate">{sub}</div>}
    </div>
  );
}

/* Celebrate once for each quick check: coming back to the same answer does not throw paper again in this
   browser session. A change saved on page 1 makes the next quick check a fresh one (see details.tsx). */
function useFirstTime(fileId: string, good: boolean, mark: string): boolean {
  const [first] = React.useState(() => good && !celebrated.is(fileId, mark));
  React.useEffect(() => { if (good) celebrated.set(fileId, mark); else celebrated.forget(fileId); }, [fileId, good, mark]);
  return first;
}

export function CheckPage({ f, go, save }: PageProps) {
  const a = f.assessment, r = a.rule_65, fc = a.foreclosure, b = a.budget, m = a.money, g = f.gates;
  const pr = f.photo_review, np = (f.photos || []).length;
  const good = a.verdict === "fits" && !a.new_state, exc = a.verdict === "exception";
  const fire = useFirstTime(f.file_id, good, pct(r.ratio));
  const waiting = (b.pending || []).length > 0 && !b.looks.length;      // the budget test has not got its answers yet
  const more = (g.more_missing || []).length;
  const rules = [
    { order: r.passed ? 2 : 0, el: <Rule key="r" tone={r.passed ? "pass" : "fail"} word={r.passed ? "Pass" : "Fail"} name="65% rule"
      line={<><b className="font-semibold text-fg">{pct(r.ratio)}</b> against a limit of 65% · <b className={cn("font-semibold", r.room >= 0 ? "text-good" : "text-critical")}>{usd(Math.abs(r.room))} {r.room >= 0 ? "under" : "over"}</b></>} figure={pct(r.ratio)} under="of ARV, limit 65%"
      working={<>{r.parts.filter((p) => p.amount > 0).map((p) => `${p.label}: ${usd(p.amount, true)}`).join(" · ")}. {m.commission.known ? <>The note ({usd(m.principal, true)}) is the owner&apos;s number and is not counted here.</> : <>The note is the owner&apos;s number and is not counted here.</>}</>} /> },
    { order: fc.passed ? 2 : 0, el: <Rule key="f" tone={fc.passed ? "pass" : "fail"} word={fc.passed ? "Pass" : "Fail"} name="Foreclosure test"
      line={<><b className="font-semibold text-fg">{usd(fc.finished.left_for_rkb)}</b> left for RKB, {usd(fc.finished.rkb_out)} needed · <b className={cn("font-semibold", fc.passed ? "text-good" : "text-critical")}>{usd(Math.abs(fc.finished.left_for_rkb - fc.finished.rkb_out))} {fc.passed ? "cushion" : "short"}</b></>}
      figure={fc.finished.cover !== null ? `${fc.finished.cover.toFixed(1)}×` : ""} under="covered"
      working={<>Finished house {usd(fc.finished.value)}, less 15% = {usd(fc.finished.marked_down)}, less 8% selling cost = {usd(fc.finished.after_selling)}
        {fc.finished.mortgage_ahead > 0 && <>, less the mortgage ahead {usd(fc.finished.mortgage_ahead)} and its growth {usd(fc.finished.mortgage_growth)}</>}, less a foreclosure of about {fc.finished.months} months ({usd(fc.finished.foreclosure_cost)}).
        {fc.estimate && " The months and the cost are RKB's estimate for this state."}{fc.worst_case && " This state is not set up, so the slowest and costliest foreclosure we know is assumed."}</>} /> },
    { order: b.passed ? 2 : 1, el: <Rule key="b" tone={b.passed ? "pass" : waiting ? "needed" : "look"} word={b.passed ? "Pass" : waiting ? "After the remaining details" : "For Manju Sir"} name="Budget test · Manju Sir"
      line={<>{b.per_sqft !== null && <><b className="font-semibold text-fg">${Math.round(b.per_sqft)}</b> a square foot{b.range ? ` · usual $${b.range[0]} to $${b.range[1]}` : ""}</>}
        {waiting ? ` · waits for: ${(b.pending || []).join(", ")}` : !b.passed && b.looks.length ? ` · ${b.looks[0]}` : b.contingency_share !== null ? ` · contingency ${pct(b.contingency_share)}` : ""}</>}
      figure={b.per_sqft !== null ? `$${Math.round(b.per_sqft)}` : "—"} under="a square foot"
      working={<>Builder&apos;s cost {usd(m.work, true)} over {num(b.area)} sq ft.{b.contingency_share !== null && !(b.pending || []).includes("the contingency") ? ` Contingency is ${pct(b.contingency_share)} of the work; at least 10% is asked.` : " At least 10% contingency is asked."} A budget outside the range is not refused: one person looks and answers on the file page.</>} /> },
    /* The photos: read by the system, shown with its own word. It does not change the answer above by itself; a person decides. */
    { order: pr ? (pr.matches === "matches" ? 2 : pr.matches === "look" ? 1 : 0) : 1, el: <Rule key="p" tone={!pr ? "needed" : pr.matches === "matches" ? "pass" : pr.matches === "look" ? "look" : "fail"}
      word={!pr ? (np ? "Not read yet" : "No photos yet") : pr.matches === "matches" ? "Matches" : pr.matches === "look" ? "For a person to look" : "Does not match"} name="Photos of the house"
      line={pr ? <>{pr.headline || (pr.matches_why || pr.summary || "").split(". ")[0]} · <b className="font-semibold text-fg">{pr.red_flags.length}</b> to look at, <b className="font-semibold text-fg">{pr.missing_from_proposal.length}</b> not priced{pr.behind && <span className="text-high"> · photos added since</span>}</> : np ? `${np} photos on the file, not read yet` : "No photos on the file yet"}
      figure={String(np)} under={np === 1 ? "photo" : "photos"}
      working={pr ? <>{pr.photos_read} photos read{pr.proposal ? `, against ${pr.proposal}` : "; no proposal on record"}. {pr.red_flags.length} point{pr.red_flags.length === 1 ? "" : "s"} to look at, {pr.proposal_lines.filter((x) => x.verdict === "already_done").length} proposal line(s) for work already done, {pr.missing_from_proposal.length} thing(s) the proposal does not price. The detail is under &quot;Photos of the house&quot; below. This does not change the answer of the rules: a person decides.</>
        : "One reading of every photo together with the builder's proposal: the condition of the house, whether the budget pays for work that is needed, what is missing from it, and whether anyone lives there."} /> },
    /* The mortgage that stays, if the owner stopped paying it (call of 8 Dec 2026, Michele Dr). Shown for a decision, never a rule. */
    ...(a.carry ? [{ order: a.carry.passes_if ? 2 : 1, el: <Rule key="c" tone={a.carry.passes_if ? "pass" : "look"} word={a.carry.passes_if ? "Still inside" : "For Rakesh Sir"} name="If the owner stops paying the mortgage"
      line={<>RKB carrying {usd(a.carry.monthly, true)} a month for {a.carry.months} months = <b className="font-semibold text-fg">{usd(a.carry.total)}</b> · the 65% rule would read <b className={cn("font-semibold", a.carry.passes_if ? "text-good" : "text-critical")}>{pct(a.carry.ratio_if)}</b>
        {" "}({usd(Math.abs(a.carry.room_if))} {a.carry.passes_if ? "under" : "over"})</>}
      figure={pct(a.carry.ratio_if)} under="if RKB pays it"
      working={<>The mortgage that stays ahead of RKB is paid by the owner. If the owner stopped and RKB paid it to protect its lien, six months of payments would be RKB&apos;s money too. This is not one of RKB&apos;s rules: it shows the room left if that happened, for Rakesh Sir&apos;s decision. The file asks the owner&apos;s word that the payments will be made, and proof each month after closing.</>} /> }] : []),
  ].sort((x, y) => x.order - y.order);
  const st = a.state_name;
  const title = good ? "RKB can fund the deal" : exc ? "For Rakesh Sir to decide" : a.verdict === "incomplete" ? "Not enough to check yet" : a.rejected_second_mortgage ? "Rejected: second mortgage" : a.verdict === "fits" ? "The numbers pass; this state is not set up" : "RKB cannot fund this deal as entered";
  return (
    <>
      <Celebrate fire={fire} />
      <PageHead n={2} title="Quick check" line="The answer of RKB's rules on what page 1 holds. Nothing is entered here."
        holds={<>Holding the next step: <b className="text-fg">{g.verdict_ok ? "nothing" : a.new_state ? "this state is not set up" : "the rules below"}</b></>} />
      <Panel className={cn("px-4 py-3.5 border-l-4 flex flex-wrap items-center gap-x-6 gap-y-2", good ? "border-l-good border-good/50 bg-good-soft" : exc ? "border-l-high" : "border-l-critical")}>
        {good && <span className="h-11 w-11 rounded-full bg-good text-white grid place-items-center shrink-0"><PartyPopper size={22} /></span>}
        <div className="min-w-0">
          <div className={cn("font-bold", good ? "text-[24px] text-good leading-tight" : "text-[20px]")}>{title}</div>
          <div className={good ? "text-fg" : "text-muted"}>{good ? <>{pct(r.ratio)} of ARV against a limit of 65%. The 65% rule and the foreclosure test both pass.{!m.commission.known && " ROI Blocks' commission is added once the price to the owner is entered."}</> : a.headline}</div>
        </div>
        <div className="ml-auto text-right"><div className="text-[11px] uppercase tracking-[.05em] text-faint font-semibold">{r.room >= 0 ? "Room under the 65% limit" : "Over the 65% limit by"}</div><b className="text-[17px] tnum">{usd(Math.abs(r.room))}</b></div>
        <div className="w-full flex flex-wrap gap-2 justify-end">
          <Button onClick={() => go(1)}>Change the numbers</Button>
          <Button variant="primary" disabled={!g.steps[2]?.open} onClick={() => go(g.steps[3]?.open && !more ? 4 : 3)}>{more ? `Go on: ${more} more detail${more === 1 ? "" : "s"}` : g.steps[3]?.open ? "Go to the file" : "Go to the remaining details"}</Button>
        </div>
      </Panel>
      {/* The deal in five numbers: read before anything else on the page. */}
      {a.verdict !== "incomplete" && (
        <Panel className="mt-3 grid grid-cols-2 md:grid-cols-5 overflow-hidden">
          <Tile label="RKB's money against the value" value={pct(r.ratio)} sub="limit 65%" bad={!r.passed}>
            <div className="relative h-1.5 rounded-full bg-sunken mt-2"><span className={cn("absolute inset-y-0 left-0 rounded-full", r.passed ? "bg-accent" : "bg-critical")} style={{ width: `${Math.min(100, (r.ratio || 0) * 100)}%` }} />
              <span className="absolute -top-1 -bottom-1 w-[2px] bg-fg" style={{ left: "65%" }} /></div>
          </Tile>
          <Tile label="RKB's money in the house" value={usd(r.exposure - m.staying)} sub={m.staying > 0 ? `plus ${usd(m.staying)} mortgage ahead` : `limit ${usd(r.limit_amount)}`} />
          <Tile label="Value after repair" value={usd(Number(f.facts.arv || 0))} sub={m.buying ? `purchase ${usd(m.purchase || 0)}` : f.facts.as_is_value ? `today ${usd(f.facts.as_is_value)}` : "ARV"} />
          <Tile label={fc.passed ? "Cushion if RKB forecloses" : "Short if RKB forecloses"} value={usd(Math.abs(fc.finished.left_for_rkb - fc.finished.rkb_out))} sub={`about ${fc.finished.months} months`} bad={!fc.passed} />
          <Tile label="Builder's cost" value={usd(m.work)} sub={b.per_sqft !== null ? `$${Math.round(b.per_sqft)} a square foot` : ""} />
        </Panel>
      )}
      {a.reasons.length > 0 && (
        <Panel className="mt-3 px-3.5 py-3 border-critical/40"><h3 className="font-semibold mb-1">Why</h3>
          <ul className="flex flex-col gap-1.5">{a.reasons.map((x) => <li key={x} className="flex gap-2"><Status tone="fail">{""}</Status><span>{x}</span></li>)}</ul></Panel>
      )}
      {a.new_state && <NewState f={f} />}
      <Panel className="mt-3">{rules.map((x) => x.el)}</Panel>
      {a.verdict !== "incomplete" && <Waterfall a={a} />}
      <PhotosBlock f={f} save={save} />
      {f.me.can_chat && (
        <Panel className="mt-3 overflow-hidden">
          <div className="px-3.5 py-2.5 border-b border-line"><h3 className="text-[13.5px] font-semibold">Ask about this house</h3>
            <p className="text-[12.5px] text-muted">Answers from this file, the photo reading, and every email and paper on record that names the house. For RKB&apos;s people only.</p></div>
          <div className="h-[560px]"><BrainChat key={f.file_id} propertyId={`uw:${f.file_id}`} bar={false} /></div>
        </Panel>
      )}
      <div className="grid grid-cols-1 md:grid-cols-2 gap-3 mt-3 items-start">
        <Panel className="px-3.5 py-3"><h3 className="font-semibold mb-1.5">Where RKB&apos;s money goes</h3>
          <MoneyTable rows={m.lines.map((l) => ({ label: l.label, amount: usd(l.amount, true) }))} total={{ label: "RKB pays out", amount: usd(m.cash_out, true) }} /></Panel>
        <Panel className="px-3.5 py-3"><h3 className="font-semibold mb-1.5">{a.new_state ? `${st} is not set up yet` : `What ${st ?? "the state"} changes`}</h3>
          <MoneyTable rows={[
            { label: "Lien", amount: a.lien_position === "second" ? "Second, behind one mortgage" : "First" },
            { label: "If RKB must foreclose", amount: `About ${fc.finished.months} months, ${usd(fc.finished.foreclosure_cost)}` },
            ...(m.commission.known ? [{ label: "Note to RKB (the owner's number)", amount: usd(m.principal, true) }] : []),
            { label: "The note's rate, points, term", amount: `${r.rate}% · ${r.points} points · ${r.term_months} months${r.interest_free_months ? ` · ${r.interest_free_months} interest-free` : ""}` },
          ]} />
          {a.notices.length > 0 && <ul className="mt-2 flex flex-col gap-1.5 text-[12.5px] text-muted list-disc pl-4">{a.notices.map((x) => <li key={x}>{x}</li>)}</ul>}
        </Panel>
      </div>
    </>
  );
}
