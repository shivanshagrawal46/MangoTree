"use client";

/* Step 1 · Property and cost, and step 3 · Remaining details. One form, two pages.

   Page 1 holds only what the quick check needs: the property (which the ARV file
   fills in), the builder's cost and the mortgage on the house. Page 3, after the
   quick check, asks everything that was left out: the owner, the rest of the work,
   the loan, the closing (asked for on 2026-11-21).

   A section shows what was entered, with "Change"; a section that still lacks an
   answer opens ready to fill. A question still open carries a red "Needed" tag or a
   green "Optional" one. Anything can be changed, the value after repair and the
   square footage included: the page keeps what the ARV file said beside the edited
   figure, with "put back". Nothing here is a paper. */

import * as React from "react";
import { useQuery } from "@tanstack/react-query";
import { Plus, X } from "lucide-react";
import { Button } from "@/components/ui";
import { cn } from "@/lib/utils";
import { num, usd, uw, type Assessment, type Entry, type Facts, type Lien, type UwConfig, type UwFile } from "@/lib/uw";
import { KV, PageHead, Panel, SectionHead, Status, Tag, input, linkBtn } from "./bits";
import { celebrated } from "./celebrate";
import type { PageProps } from "./workspace";

type Kind = "text" | "money" | "number" | "percent" | "select" | "yesno" | "date" | "long";
type F = { key: keyof Facts; label: string; kind: Kind; required?: boolean; unit?: string; options?: { key: string; label: string }[]; list?: string[]; show?: (f: Facts) => boolean; hint?: string };
type Section = { key: string; title: string; fields: F[] };

const blank = (v: unknown) => v === undefined || v === null || v === "";
/* The facts as one string for telling whether a save changed anything: blanks dropped, keys in order,
   so "not entered" before and "not entered" after do not count as a change. */
const same = (facts: Facts) => JSON.stringify(Object.entries(facts).filter(([, v]) => !blank(v) && !(Array.isArray(v) && !v.length)).sort(([a], [b]) => a.localeCompare(b)));

const DEALS = [{ key: "renovation", label: "Fund the renovation only: the owner keeps the house until it is sold" }, { key: "purchase", label: "Purchase the house, then renovate and sell it (fix and flip)" }];

/* Page 1: the kind of deal, the property, the builder's cost, the mortgage. */
function first(cfg: UwConfig | undefined, f: Facts): Section[] {
  return [
    /* Fund the renovation only (the owner keeps the house until it is sold), or purchase the house first and then renovate (fix and flip). */
    { key: "deal", title: "The kind of deal", fields: [
      { key: "deal", label: "What is RKB doing on this house?", kind: "select", options: cfg?.deals ?? DEALS },
      { key: "purchase_price", label: "Purchase price of the house", kind: "money", required: f.deal === "purchase", show: (x) => x.deal === "purchase" },
      { key: "sale_commission_pct", label: "Brokerage when the house is sold", kind: "percent", hint: "5% if left blank", show: (x) => x.deal === "purchase" },
    ] },
    { key: "property", title: "The property", fields: [
      { key: "address", label: "Address", kind: "text", required: true },
      { key: "state", label: "State (two letters)", kind: "text", required: true, list: (cfg?.states || []).map((s) => s.code) },
      { key: "county", label: "County or city", kind: "text", required: f.state === "MD", list: f.state === "MD" ? cfg?.md_counties : undefined },
      { key: "arv", label: "Value after repair (ARV)", kind: "money", required: true },
      { key: "sqft_above", label: "Square feet above grade", kind: "number", required: true, unit: "sq ft" },
      { key: "sqft_below", label: "Square feet below grade", kind: "number", unit: "sq ft", hint: "0 if none" },
      { key: "beds", label: "Bedrooms after the work", kind: "number" },
      { key: "baths", label: "Bathrooms after the work", kind: "number" },
      /* Kept for the record only when the ARV file gave one: no rule uses it (the foreclosure test is run at the after-repair value). */
      { key: "as_is_value", label: "Value as it stands today", kind: "money", show: (x) => !blank(x.as_is_value) },
    ] },
    { key: "cost", title: "The builder's cost", fields: [
      { key: "builder_cost", label: "Builder's cost of the work", kind: "money", required: true },
      { key: "contract_price", label: "Price to the owner (the note)", kind: "money", hint: "if known: ROI Blocks' commission is worked out from it" },
      /* Michele Dr (Wes, 2 Dec 2026): the owner asks RKB to pay the insurance at signing. Counted like missed mortgage payments RKB pays. */
      { key: "premium_at_closing", label: "Insurance premium RKB pays at closing for the owner", kind: "money", hint: "0 if none; repaid by the owner at the sale with 18%" },
    ] },
    { key: "mortgage", title: "Mortgage on the house", fields: [
      { key: "has_mortgage", label: "Is there a mortgage on the house?", kind: "yesno", required: true },
    ] },
  ];
}

const LICENCE_HOLDERS = [{ key: "roi", label: "ROI Blocks' own licence" }, { key: "sub", label: "A subcontractor's licence" }];
/* The same four choices the server gives (shown until its answer arrives). */
const INTEREST_PLANS = [{ key: "free_6", label: "Interest-free for 6 months, then interest (the usual terms)" }, { key: "free_3", label: "Interest-free for 3 months, then interest" },
  { key: "free_12", label: "Interest-free for 12 months" }, { key: "day_one", label: "Interest from day one" }];

/* RKB's list, as choices: "LP · Listing Prophet, LLC (Wes Stone) · MD licence 118361", a title company with "preferred". */
const choices = (dir: Entry[] | undefined, kind: Entry["kind"]) => (dir || []).filter((e) => e.kind === kind).map((e) => ({ key: e.entry_id,
  label: kind === "contractor" ? `${e.label}${e.licence_number ? ` · ${e.licence_state || ""} licence ${e.licence_number}` : " · no licence on RKB's list"}` : `${e.label}${e.preferred ? " · preferred" : ""}` }));

const ymd = (v?: string) => { if (!v) return ""; const [y, m, d] = v.slice(0, 10).split("-").map(Number); return `${d} ${["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"][m - 1]} ${y}`; };

/* What picking someone from the list fills in at once (the server fills the same on save). */
function fillFrom(dir: Entry[] | undefined, key: string, id: string): Record<string, string> {
  const e = (dir || []).find((x) => x.entry_id === id);
  if (!e) return {};
  const name = e.company || e.person || "";
  if (key === "contractor_id") {
    // A licence held by a person under a trade name (Duwayne) is written "<person>, trading as <trade name>", as the 21st St papers did.
    const own = e.licence_number && e.person && e.company && !/\b(LLC|Inc|Corp|Company)\b/i.test(e.company);
    return { contractor_name: own ? `${e.person}, trading as ${e.company}` : name, contractor_licence: e.licence_number || "", licence_holder: e.own_company ? "roi" : "sub" };
  }
  if (key === "performer_id") return { performer_name: name };
  if (key === "title_id") return { title_company: name };
  return {};
}
/* The fields a pick from the list fills, and which pick: they are shown, not typed, once someone is picked. */
const FILLED_BY: Partial<Record<keyof Facts, keyof Facts>> = { contractor_name: "contractor_id", contractor_licence: "contractor_id", licence_holder: "contractor_id", title_company: "title_id" };

/* One line under a pick: the papers RKB holds for a contractor, or the contact at a title company. */
function about(e?: Entry): string {
  if (!e) return "";
  if (e.kind !== "contractor") return [e.person, e.email, e.phone].filter(Boolean).join(" · ");
  const lic = e.licence_number ? `${e.licence_state || ""} licence ${e.licence_number}${e.licence_expires ? ` to ${ymd(e.licence_expires)}` : ""}` : "no licence on the list";
  const liab = e.liability_expires ? `liability insurance to ${ymd(e.liability_expires)}` : "no liability certificate on the list";
  return [lic, liab, e.w9_on_file ? "W-9 on file" : "", e.licence_number && !e.licence_checked_on ? "licence not yet looked up on the state register" : ""].filter(Boolean).join(" · ");
}

/* Page 3: everything page 1 left out. */
function rest(cfg: UwConfig | undefined, f: Facts, dir?: Entry[]): Section[] {
  const person = f.owner_kind === "individual" || !f.owner_kind;
  return [
    { key: "owner", title: "The owner", fields: [
      { key: "owner_kind", label: "Who owns the house", kind: "select", required: true, options: cfg?.owner_kinds },
      { key: "owner_name", label: "Owner's name as on the deed", kind: "text", required: true },
      { key: "owner_lives_there", label: "Does the owner live in the house?", kind: "yesno", required: true },
      { key: "borrower_address", label: "Owner's mailing address (not the property)", kind: "text" },
      { key: "signer_name", label: "Who signs for the owner", kind: "text", hint: "the full legal name, as the title company has it", show: () => !person },
      /* Our papers and the title company's must give the signer the same title (21st St: "Managing Member" against "Sole Member"). */
      { key: "signer_title", label: "The signer's title", kind: "text", hint: "e.g. Sole Member, Managing Member. Blank: Sole Member when the company has one member", show: () => !person },
      { key: "guarantor_name", label: "Personal guarantor", kind: "text", show: () => f.owner_kind === "llc" },
      /* Every member signs the resolution before a notary; the names are printed in it (21st St, 25 Nov 2026). */
      { key: "members", label: "Every member of the company", kind: "text", hint: "as in the operating agreement; separate names with ;", show: () => f.owner_kind === "llc" },
    ] },
    { key: "work", title: "The work", fields: [
      { key: "scope", label: "Scope", kind: "select", required: true, options: cfg?.scopes },
      { key: "contingency", label: "Contingency", kind: "money", required: true, hint: "0 if none" },
      { key: "measured", label: "Has the area been measured (a CubiCasa scan, or a signed sketch)?", kind: "yesno", required: true },
      /* Picked from RKB's list (call of 8 Dec 2026): LP, David, Duwayne, Endy... The name, the licence and whose licence it is fill in;
         the W-9 and workers' compensation lines settle from the list. */
      { key: "contractor_id", label: "Contractor whose licence the work is under", kind: "select", options: choices(dir, "contractor"), hint: "LP, David, Duwayne, Endy..." },
      /* Michele Dr: LP holds the licence and David's company does the work. Its own liability certificate is then asked as well. */
      { key: "performer_id", label: "Who does the work, if another company", kind: "select", options: choices(dir, "contractor") },
      /* ROI Blocks uses its own licence where it holds one; where it holds none the work is done under a subcontractor's (2026-11-23). */
      { key: "licence_holder", label: "Whose licence is the work done under?", kind: "select", options: LICENCE_HOLDERS },
      { key: "contractor_name", label: "Exact legal name, as on the licence", kind: "text" },
      { key: "contractor_licence", label: "Licence number", kind: "text" },
      { key: "completion_date", label: "Work complete by", kind: "date" },
      { key: "work_duration", label: "How long the work takes", kind: "text", hint: "e.g. 2 weeks, 45 days" },
    ] },
    { key: "loan", title: "The loan", fields: [
      { key: "contract_price", label: "Price to the owner (the note)", kind: "money", required: true },
      /* The Amendment names ROI Blocks' agreement by its date. */
      { key: "contract_date", label: "Customer agreement signed on", kind: "date" },
      { key: "closing_costs", label: "Closing costs, estimated", kind: "money", required: true, hint: "0 if not known yet" },
      { key: "cash_to_owner", label: "Cash to the owner", kind: "money" },
      /* Chosen on every file, never assumed: interest-free for a time (the usual terms), or interest from day one. */
      { key: "interest", label: "How is interest charged to the owner?", kind: "select", required: true, options: cfg?.interest_plans ?? INTEREST_PLANS },
      { key: "rate", label: "Rate", kind: "percent", unit: "% a year" },
      { key: "minimum_interest_months", label: "Minimum interest", kind: "number", unit: "months", hint: "0 if none", show: () => f.interest === "day_one" },
      /* RKB's own 2 points are inside the note and come out of ROI Blocks' margin: the owner is charged a fee only if one is entered here. */
      { key: "points", label: "Loan fee charged to the owner, on top of the note", kind: "percent", unit: " points", hint: "0 = none" },
      { key: "term_months", label: "Term", kind: "number", unit: "months" },
    ] },
    { key: "closing", title: "The closing", fields: [
      /* Wes on the call: drop the title companies down; KVS (Rikki) is the preferred one. */
      { key: "title_id", label: "Title company", kind: "select", options: choices(dir, "title"), hint: "KVS (Rikki) is preferred" },
      { key: "title_company", label: "Title company's name, as the papers print it", kind: "text" },
      { key: "closing_date", label: "Closing date", kind: "date" },
      { key: "tax_id", label: "Tax ID of the property", kind: "text" },
      { key: "legal_description", label: "Legal description (from the title commitment)", kind: "long" },
      { key: "deed_date", label: "Date of the owner's deed (from the title commitment)", kind: "date" },
      { key: "deed_reference", label: "Where the owner's deed is recorded", kind: "text", hint: "as the title commitment gives it, e.g. Liber 29133, Folio 436" },
    ] },
  ];
}

/* What the loan runs on when nothing is entered. These count as answered. */
const DEFAULTS: Partial<Record<keyof Facts, string>> = { deal: "renovation", rate: "18", points: "0", term_months: "12", cash_to_owner: "0", minimum_interest_months: "0" };

function show(field: F, v: unknown, cfg?: UwConfig): React.ReactNode {
  /* A choice nobody has made yet shows what the file runs on, in words (not the stored key). */
  if (blank(v) && field.kind === "select" && DEFAULTS[field.key] !== undefined) return <span className="text-faint font-normal">{field.options?.find((o) => o.key === DEFAULTS[field.key])?.label ?? DEFAULTS[field.key]}</span>;
  if (blank(v)) return <span className="text-faint font-normal">{DEFAULTS[field.key] !== undefined ? `${DEFAULTS[field.key]}${field.unit ? (field.kind === "percent" ? "" : " ") + field.unit : ""}` : "Not entered"}</span>;
  if (field.kind === "money") return usd(v as number, true);
  if (field.kind === "yesno") return v ? "Yes" : "No";
  if (field.kind === "select") return field.options?.find((o) => o.key === v)?.label ?? String(v);
  if (field.kind === "number") return `${num(v as number)}${field.unit ? " " + field.unit : ""}`;
  if (field.kind === "percent") return `${v}${field.unit ?? ""}`;
  if (field.key === "state") return cfg?.states.find((s) => s.code === v)?.name ?? String(v);
  return String(v);
}

const LIEN_BLANK: Lien = { holder: "", balance: "", status: "current", payoff_at_closing: false, monthly_payment: "", arrears: "" };

/* ROI Blocks' share: worked out on the server from the note and the builder's cost, never typed in.
   A quarter of the margin at closing, the same again when the house sells. */
function Commission({ c }: { c: Assessment["money"]["commission"] }) {
  const tag = <span className="text-[11px] text-info font-normal">worked out, not entered</span>;
  const wait = <span className="text-faint font-normal">Worked out once the price to the owner and the builder&apos;s cost are in</span>;
  return (
    <>
      <KV k="Paid to ROI Blocks at closing">{c.known ? <><span>{usd(c.at_closing, true)}</span>{tag}</> : wait}</KV>
      <KV k="Paid to ROI Blocks at the sale">{c.known ? <><span>{usd(c.at_sale, true)}</span>{tag}</> : wait}</KV>
      {c.known && (
        <div className="px-3.5 py-2 text-[12px] text-muted">
          A quarter of the margin each time. Margin {usd(c.margin, true)} = the note {usd(c.note, true)}
          {c.beside > 0 && <>, less {usd(c.beside, true)} in it that is not renovation (mortgage paid off, missed payments, cash to the owner)</>}
          , less the builder&apos;s cost {usd(c.builder_cost, true)}, less RKB&apos;s 2 points {usd(c.points, true)} and six months at 14% {usd(c.interest, true)}, both on 90% of the builder&apos;s cost. Money RKB pays for a mortgage at closing is not taken from this share: the owner repays it at the sale with 18% interest.
          {c.margin <= 0 && <b className="text-high"> No margin is left, so nothing is paid to ROI Blocks.</b>}
        </div>
      )}
    </>
  );
}

function FactsPage({ page, f, go, run }: PageProps & { page: 1 | 3 }) {
  const cfg = useQuery({ queryKey: ["uw", "config"], queryFn: uw.config, staleTime: Infinity }).data;
  const dir = useQuery({ queryKey: ["uw", "directory"], queryFn: () => uw.directory(), staleTime: 60_000, enabled: page === 3 }).data?.items;
  const facts = f.facts;
  const secs = (page === 1 ? first(cfg, facts) : rest(cfg, facts, dir)).map((s) => ({ ...s, fields: s.fields.filter((x) => !x.show || x.show(facts)) }));
  const lacking = (s: Section) => s.fields.some((x) => x.required && blank(facts[x.key])) || (s.key === "mortgage" && facts.has_mortgage === true && !(facts.liens || []).length);
  const [open, setOpen] = React.useState<Record<string, boolean>>({});
  const [draft, setDraft] = React.useState<Record<string, Record<string, string | boolean>>>({});
  const [liens, setLiens] = React.useState<Lien[] | null>(null);
  const [busy, setBusy] = React.useState(false);
  const edited = Object.fromEntries((f.edited || []).map((e) => [e.field, e]));
  const signed = !!f.gates.signed;
  const missing = (page === 1 ? f.gates.details_missing : f.gates.more_missing) || [];

  const isOpen = (s: Section) => open[s.key] ?? lacking(s);
  const val = (s: string, k: string) => {
    const d = draft[s]?.[k];
    if (d !== undefined) return d;
    const v = facts[k as keyof Facts];
    return blank(v) ? (DEFAULTS[k as keyof Facts] ?? "") : (v as string | boolean);
  };
  const set = (s: string, k: string, v: string | boolean) => setDraft((d) => ({ ...d, [s]: { ...(d[s] || {}), [k]: v } }));
  /* A pick from RKB's list fills its fields at once (LP: Listing Prophet, LLC, licence 118361, ROI Blocks' own licence). */
  const pick = (s: string, k: string, v: string) => { set(s, k, v); for (const [fk, fv] of Object.entries(fillFrom(dir, k, v))) set(s, fk, fv); };
  const picked = (s: string, k: keyof Facts, on: boolean) => { const by = FILLED_BY[k]; return !!by && !!String((on ? val(s, by as string) : facts[by]) ?? ""); };

  async function saveSection(s: Section) {
    const out: Record<string, unknown> = {};
    for (const x of s.fields) {
      const v = val(s.key, x.key);
      if (x.kind === "yesno") { if (typeof v === "boolean") out[x.key] = v; continue; }
      const str = String(v ?? "").trim();
      if (["money", "number", "percent"].includes(x.kind)) out[x.key] = str === "" ? null : Number(str.replace(/[$,\s]/g, ""));
      else out[x.key] = x.key === "state" ? str.toUpperCase().slice(0, 2) : str;
    }
    if (s.key === "mortgage") out.liens = out.has_mortgage ? (liens ?? facts.liens ?? []).filter((l) => String(l.holder).trim() || Number(l.balance) > 0)
      .map((l) => ({ ...l, balance: Number(String(l.balance).replace(/[$,\s]/g, "")) || 0, monthly_payment: Number(String(l.monthly_payment ?? "").replace(/[$,\s]/g, "")) || 0, arrears: Number(String(l.arrears ?? "").replace(/[$,\s]/g, "")) || 0 })) : [];
    setBusy(true);
    const wasMissing = missing.length > 0;
    const next = await run(uw.setFacts(f.file_id, out as Facts));
    setBusy(false);
    if (!next) return;
    setOpen((o) => ({ ...o, [s.key]: false })); setDraft((d) => ({ ...d, [s.key]: {} })); setLiens(null);
    settle(next, wasMissing);
  }

  /* After a save. On page 1 any change brings up the quick check, worked out again, and it celebrates
     again if RKB can fund the deal (asked for on 2026-11-21). A save that changed nothing stays here. */
  function settle(next: UwFile, wasMissing: boolean) {
    const g = next.gates;
    const changed = same(next.facts) !== same(facts);
    if (changed) celebrated.forget(f.file_id);                   // the next quick check is a fresh one
    if (page === 1) {
      if (!g.details_missing.length && (changed || wasMissing)) go(2, next);
    } else if (!g.verdict_ok) go(2, next);                       // an answer here stopped the deal: the quick check says why
    else if (wasMissing && !(g.more_missing || []).length) go(4, next);
  }
  const putBack = async (key: keyof Facts, value: number | string) => { const next = await run(uw.setFacts(f.file_id, { [key]: value } as Facts)); if (next) settle(next, missing.length > 0); };

  const lienRows = liens ?? (facts.liens?.length ? facts.liens : [LIEN_BLANK]);
  const setLien = (i: number, patch: Partial<Lien>) => setLiens(lienRows.map((l, n) => (n === i ? { ...l, ...patch } : l)));
  const nextStep = page === 1 ? 2 : 4;

  return (
    <>
      {page === 1
        ? <PageHead n={1} title="Property and cost" line="The property comes from the ARV file. Add the builder's cost and any mortgage on the house; the quick check needs nothing else."
            holds={<>Holding the quick check: <b className="text-fg">{missing.length ? `${missing.length} answer${missing.length === 1 ? "" : "s"}` : "nothing"}</b></>} />
        : <PageHead n={3} title="Remaining details" line="What the quick check did not need: the owner, the work, the loan and the closing. The file and the documents are built from these."
            holds={<>Holding the file: <b className="text-fg">{missing.length ? `${missing.length} answer${missing.length === 1 ? "" : "s"}` : "nothing"}</b></>} />}
      <div className="grid grid-cols-1 lg:grid-cols-[minmax(0,780px)_280px] gap-3 items-start">
        <div className="flex flex-col gap-3">
          {secs.map((s) => {
            const on = isOpen(s);
            return (
              <Panel key={s.key} className="overflow-hidden">
                <SectionHead title={<><Status tone={lacking(s) ? "needed" : "done"}>{""}</Status>{s.title}</>}
                  right={on ? <span className="flex gap-1.5"><Button size="sm" disabled={busy} onClick={() => { setOpen((o) => ({ ...o, [s.key]: false })); setDraft((d) => ({ ...d, [s.key]: {} })); setLiens(null); }}>Cancel</Button><Button size="sm" variant="primary" disabled={busy} onClick={() => saveSection(s)}>Save</Button></span>
                    : <button type="button" className={linkBtn} onClick={() => setOpen((o) => ({ ...o, [s.key]: true }))}>Change</button>} />
                {s.fields.map((x) => {
                  const e = edited[x.key as string];
                  const fromArv = f.from_arv && !blank(f.from_arv[x.key]) && !e;
                  const empty = blank(facts[x.key]) && DEFAULTS[x.key] === undefined;
                  const locked = picked(s.key, x.key, on);
                  const isPick = x.key === "contractor_id" || x.key === "performer_id" || x.key === "title_id";
                  const chosen = isPick ? (dir || []).find((d) => d.entry_id === String(on ? val(s.key, x.key) : facts[x.key] ?? "")) : undefined;
                  return (
                    <KV key={x.key} k={<span className="inline-flex flex-wrap items-center gap-x-2 gap-y-1">{x.label}{empty && !locked && <Tag kind={x.required ? "needed" : "optional"} />}</span>}>
                      {on && locked ? (
                        <><span>{show(x, val(s.key, x.key), cfg)}</span><span className="text-[11px] text-info font-normal">from RKB&apos;s list</span></>
                      ) : on ? (
                        x.kind === "yesno" ? (
                          <span className="inline-flex border border-line rounded-lg overflow-hidden">
                            {[["Yes", true], ["No", false]].map(([l, b]) => <button key={String(l)} type="button" onClick={() => set(s.key, x.key, b as boolean)} className={cn("px-3 h-8 text-[13px] border-r border-line last:border-r-0", val(s.key, x.key) === b ? "bg-accent-soft text-accent font-semibold" : "text-muted")}>{l}</button>)}
                          </span>
                        ) : x.kind === "select" ? (
                          <span className="flex flex-col gap-1 w-full">
                            <select className={cn(input, isPick ? "max-w-[460px]" : "max-w-[320px]")} value={String(val(s.key, x.key) ?? "")} onChange={(ev) => pick(s.key, x.key, ev.target.value)}>
                              <option value="">{x.hint && isPick ? `Choose: ${x.hint}` : "Choose"}</option>{(x.options || []).map((o) => <option key={o.key} value={o.key}>{o.label}</option>)}
                            </select>
                            {chosen && <span className="text-[11.5px] text-muted font-normal">{about(chosen)}</span>}
                          </span>
                        ) : x.kind === "long" ? (
                          <textarea className={cn(input, "h-20 py-1.5")} value={String(val(s.key, x.key) ?? "")} onChange={(ev) => set(s.key, x.key, ev.target.value)} />
                        ) : (
                          <span className="flex items-center gap-2 w-full max-w-[380px]">
                            <input className={input} type={x.kind === "date" ? "date" : "text"} inputMode={["money", "number", "percent"].includes(x.kind) ? "decimal" : undefined} list={x.list ? `dl-${x.key}` : undefined}
                              value={String(val(s.key, x.key) ?? "")} placeholder={x.hint} onChange={(ev) => set(s.key, x.key, ev.target.value)} />
                            {x.list && <datalist id={`dl-${x.key}`}>{x.list.map((o) => <option key={o} value={o} />)}</datalist>}
                            {x.unit && <span className="text-muted text-[12px] whitespace-nowrap font-normal">{x.unit}</span>}
                          </span>
                        )
                      ) : (
                        <>
                          <span>{show(x, facts[x.key], cfg)}</span>
                          {chosen && <span className="text-[11.5px] text-muted font-normal">{about(chosen)}</span>}
                          {locked && !blank(facts[x.key]) && <span className="text-[11px] text-info font-normal">from RKB&apos;s list</span>}
                          {e && <span className="text-[11.5px] text-high font-normal">Edited · the ARV file said {x.kind === "money" ? usd(e.arv_file as number) : num(e.arv_file as number) || String(e.arv_file)}
                            {" · "}<button type="button" className="underline" onClick={() => putBack(x.key, e.arv_file)}>put back</button></span>}
                          {fromArv && <span className="text-[11px] text-info font-normal">from the ARV file</span>}
                        </>
                      )}
                    </KV>
                  );
                })}
                {s.key === "loan" && !on && <Commission c={f.assessment.money.commission} />}
                {s.key === "mortgage" && (on ? val("mortgage", "has_mortgage") === true : facts.has_mortgage) && (
                  <div className="px-3.5 py-2.5 border-t border-line">
                    {on ? (
                      <div className="flex flex-col gap-2">
                        {lienRows.map((l, i) => (
                          <div key={i} className="grid grid-cols-2 md:grid-cols-[1.4fr_1fr_1fr_1fr_1.1fr_1.2fr_auto] gap-1.5 items-center">
                            <input className={input} placeholder="Lender" value={l.holder} onChange={(ev) => setLien(i, { holder: ev.target.value })} />
                            <input className={input} placeholder="Balance" inputMode="decimal" value={String(l.balance ?? "")} onChange={(ev) => setLien(i, { balance: ev.target.value })} />
                            <input className={input} placeholder="Monthly payment" inputMode="decimal" value={String(l.monthly_payment ?? "")} onChange={(ev) => setLien(i, { monthly_payment: ev.target.value })} />
                            {/* What is past due, brought up to date at closing with RKB's money (Michele Dr: four payments missed). */}
                            <input className={input} placeholder="Missed payments" title="Past due today, brought up to date at closing with RKB's money" inputMode="decimal" value={String(l.arrears ?? "")} onChange={(ev) => setLien(i, { arrears: ev.target.value })} />
                            <select className={input} value={l.status} onChange={(ev) => setLien(i, { status: ev.target.value })}>{(cfg?.lien_status || []).map((o) => <option key={o.key} value={o.key}>{o.label}</option>)}</select>
                            <select className={input} value={l.payoff_at_closing ? "paid" : "stays"} onChange={(ev) => setLien(i, { payoff_at_closing: ev.target.value === "paid" })}><option value="stays">Stays on the house</option><option value="paid">Paid off at closing</option></select>
                            <button type="button" aria-label="Remove this mortgage" className="h-8 w-8 grid place-items-center text-muted hover:text-fg" onClick={() => setLiens(lienRows.filter((_, n) => n !== i))}><X size={14} /></button>
                          </div>
                        ))}
                        <button type="button" className={cn(linkBtn, "self-start inline-flex items-center gap-1 text-[12.5px]")} onClick={() => setLiens([...lienRows, LIEN_BLANK])}><Plus size={13} /> Another mortgage</button>
                        <span className="text-[12px] text-muted">A house that would still carry two mortgages ahead of RKB is rejected.</span>
                      </div>
                    ) : (
                      <table className="w-full text-[13px]"><tbody>
                        {(facts.liens || []).map((l, i) => (
                          <tr key={i} className="border-b border-line last:border-b-0"><td className="py-1.5 font-medium">{l.holder}</td><td className="py-1.5 tnum">{usd(l.balance, true)}</td>
                            <td className="py-1.5 text-muted">{cfg?.lien_status.find((o) => o.key === l.status)?.label}{Number(l.arrears) > 0 ? ` · ${usd(l.arrears, true)} missed` : ""}{Number(l.monthly_payment) > 0 ? ` · ${usd(l.monthly_payment, true)} a month` : ""}</td><td className="py-1.5 text-muted text-right">{l.payoff_at_closing ? "Paid off at closing" : "Stays on the house"}</td></tr>
                        ))}
                      </tbody></table>
                    )}
                  </div>
                )}
              </Panel>
            );
          })}
        </div>
        <div className="flex flex-col gap-2.5 lg:sticky lg:top-3">
          <Panel className="px-3.5 py-3">
            <h3 className="font-semibold mb-1.5">{missing.length ? "Still needed on this page" : page === 1 ? "Page 1 is complete" : "This page is complete"}</h3>
            {missing.length ? <ul className="flex flex-col gap-1.5">{missing.map((m) => <li key={m} className="flex items-start gap-2"><Tag kind="needed" className="shrink-0" /><span>{m}</span></li>)}</ul>
              : secs.map((s) => <div key={s.key} className="py-0.5"><Status tone="done">{s.title}</Status></div>)}
            <p className="text-[12px] text-muted mt-2">{page === 1 ? "The quick check opens when these are in. Everything else is asked after it." : "The file opens when these are in. A line tagged Optional never holds it."}</p>
          </Panel>
          {page === 1 && (f.edited || []).length > 0 && (
            <Panel className="px-3.5 py-3"><h3 className="font-semibold mb-1">{f.edited.length} figure{f.edited.length === 1 ? "" : "s"} changed from the ARV file</h3>
              <p className="text-[12px] text-muted">The file keeps what the ARV file said, who changed it and when. Rakesh Sir sees the list at review.</p></Panel>
          )}
          {signed && <Panel className="px-3.5 py-3 text-[12px] text-high">Rakesh Sir has signed this file. A change on this page takes his signature and the document approvals away.</Panel>}
          <Button variant="primary" disabled={!f.gates.steps[nextStep - 1]?.open} onClick={() => go(nextStep)}>{page === 1 ? "Go to the quick check" : "Go to the file"}</Button>
        </div>
      </div>
    </>
  );
}

export function DetailsPage(p: PageProps) { return <FactsPage page={1} {...p} />; }
export function MorePage(p: PageProps) { return <FactsPage page={3} {...p} />; }
