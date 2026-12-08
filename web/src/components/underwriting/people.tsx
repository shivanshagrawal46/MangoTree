"use client";

/* Underwriting · RKB's list of the people it works with again and again: contractors (licence, liability
   insurance, workers' compensation, W-9), title companies and insurance agents. Asked for on the call of
   8 Dec 2026: a file picks its contractor and its title company from this list and the details fill in,
   instead of Wes being asked for the licence on every deal. RKB keeps the list; a contractor login reads it.
   Two months and one month before a licence or a liability policy runs out, RKB's team gets a to-do. */

import * as React from "react";
import Link from "next/link";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { X } from "lucide-react";
import { Button, Skeleton } from "@/components/ui";
import { cn } from "@/lib/utils";
import { errText, uw, type Entry } from "@/lib/uw";
import { Lab, Panel, SectionHead, Status, input, linkBtn, td, th, type Tone } from "./bits";

const KINDS: [Entry["kind"], string][] = [["contractor", "Contractors"], ["title", "Title companies"], ["insurance", "Insurance agents"]];

type FieldDef = { key: keyof Entry; label: string; type?: "date" | "check" | "long"; only?: Entry["kind"] };
const FIELDS: FieldDef[] = [
  { key: "short", label: "What the team calls them (LP, David, Duwayne...)" },
  { key: "company", label: "Company" }, { key: "person", label: "Person" }, { key: "trade_name", label: "Trade name", only: "contractor" },
  { key: "own_company", label: "Wes's own company (its licence counts as ROI Blocks' own)", type: "check", only: "contractor" },
  { key: "email", label: "Email" }, { key: "phone", label: "Phone" }, { key: "address", label: "Address" },
  { key: "licence_state", label: "Licence state", only: "contractor" }, { key: "licence_number", label: "Licence number", only: "contractor" },
  { key: "licence_expires", label: "Licence expires", type: "date", only: "contractor" }, { key: "licence_checked_on", label: "Looked up on the state register on", type: "date", only: "contractor" },
  { key: "licence_checked_by", label: "Looked up by", only: "contractor" },
  { key: "liability_insurer", label: "Liability insurer", only: "contractor" }, { key: "liability_policy", label: "Liability policy number", only: "contractor" },
  { key: "liability_expires", label: "Liability insurance expires", type: "date", only: "contractor" },
  { key: "workers_comp", label: "Workers' compensation (policy, or the state's exemption)", only: "contractor" }, { key: "workers_comp_expires", label: "Workers' compensation expires", type: "date", only: "contractor" },
  { key: "w9_on_file", label: "Form W-9 on file", type: "check", only: "contractor" },
  { key: "preferred", label: "Preferred", type: "check" }, { key: "notes", label: "Notes", type: "long" },
];

/* A calendar day with its year (a licence date is read across years): 4 Jun 2027. */
const ymd = (v: string) => { const [y, m, d] = v.slice(0, 10).split("-").map(Number); return `${d} ${["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"][m - 1]} ${y}`; };

function expiry(s?: { expires: string | null; days_left: number | null; state: string }): { tone: Tone; word: string } {
  if (!s || !s.expires) return { tone: "needed", word: "Not on the list" };
  if (s.state === "expired") return { tone: "fail", word: `Ran out ${ymd(s.expires)}` };
  if (s.state === "soon") return { tone: "look", word: `Runs out ${ymd(s.expires)} · ${s.days_left} days` };
  return { tone: "pass", word: `To ${ymd(s.expires)}` };
}

function EntryPanel({ entry, kind, onClose, canEdit }: { entry: Entry | null; kind: Entry["kind"]; onClose: () => void; canEdit: boolean }) {
  const qc = useQueryClient();
  const [vals, setVals] = React.useState<Partial<Entry>>(entry ?? { kind });
  const [busy, setBusy] = React.useState(false);
  const [asking, setAsking] = React.useState(false);
  const k = vals.kind ?? kind;
  const save = async () => {
    setBusy(true);
    try {
      if (entry) await uw.saveEntry(entry.entry_id, { ...vals, kind: k }); else await uw.addEntry({ ...vals, kind: k });
      toast.success("Saved. Every open file that uses it is brought up to date.");
      await qc.invalidateQueries({ queryKey: ["uw", "directory"] }); onClose();
    } catch (e) { toast.error(errText(e)); }
    setBusy(false);
  };
  const remove = async () => {
    if (!entry) return;
    setBusy(true);
    try { await uw.removeEntry(entry.entry_id); toast.success("Taken off the list."); await qc.invalidateQueries({ queryKey: ["uw", "directory"] }); onClose(); } catch (e) { toast.error(errText(e)); }
    setBusy(false);
  };
  return (
    <Panel className="p-3.5 flex flex-col gap-2.5 lg:sticky lg:top-3 max-h-[calc(100vh-1.5rem)] overflow-y-auto">
      <div className="flex items-start justify-between gap-2">
        <h3 className="text-[14px] font-semibold">{entry ? entry.label : `New ${k === "contractor" ? "contractor" : k === "title" ? "title company" : "insurance agent"}`}</h3>
        <button type="button" aria-label="Close" className="h-7 w-7 grid place-items-center rounded-lg text-muted hover:bg-sunken" onClick={onClose}><X size={15} /></button>
      </div>
      {FIELDS.filter((x) => !x.only || x.only === k).map((x) => (
        <div key={x.key}>
          {x.type === "check" ? (
            <label className="flex items-center gap-2 text-[13px]"><input type="checkbox" disabled={!canEdit} checked={!!vals[x.key]} onChange={(e) => setVals((v) => ({ ...v, [x.key]: e.target.checked }))} />{x.label}</label>
          ) : (<>
            <Lab>{x.label}</Lab>
            {!canEdit ? <div className="mt-0.5">{String(vals[x.key] ?? "") || <span className="text-faint">Not entered</span>}</div>
              : x.type === "long" ? <textarea className={cn(input, "h-auto min-h-[72px] py-1.5 mt-0.5")} value={String(vals[x.key] ?? "")} onChange={(e) => setVals((v) => ({ ...v, [x.key]: e.target.value }))} />
              : <input className={cn(input, "mt-0.5")} type={x.type === "date" ? "date" : "text"} value={String(vals[x.key] ?? "")} onChange={(e) => setVals((v) => ({ ...v, [x.key]: e.target.value }))} autoComplete="off" />}
          </>)}
        </div>
      ))}
      {canEdit && (
        <div className="flex flex-wrap items-center gap-2 pt-1">
          <Button variant="primary" size="sm" className="h-8" disabled={busy} onClick={save}>Save</Button>
          {entry && !asking && <button type="button" className={cn(linkBtn, "text-critical font-normal")} disabled={busy} onClick={() => setAsking(true)}>Take off the list</button>}
          {entry && asking && <span className="inline-flex items-center gap-1.5"><span className="text-critical text-[12.5px]">Take it off?</span>
            <Button size="sm" variant="danger" className="h-7" disabled={busy} onClick={remove}>Yes</Button><Button size="sm" className="h-7" disabled={busy} onClick={() => setAsking(false)}>No</Button></span>}
        </div>
      )}
    </Panel>
  );
}

export function PeopleList() {
  const q = useQuery({ queryKey: ["uw", "directory"], queryFn: () => uw.directory(), staleTime: 30_000 });
  const [tab, setTab] = React.useState<Entry["kind"]>("contractor");
  const [sel, setSel] = React.useState<string | "new" | null>(null);
  const rows = (q.data?.items || []).filter((e) => e.kind === tab);
  const canEdit = !!q.data?.can_edit;
  const entry = sel && sel !== "new" ? (q.data?.items || []).find((e) => e.entry_id === sel) ?? null : null;
  const warn = (q.data?.items || []).filter((e) => e.kind === "contractor" && (["expired", "soon"].includes(e.status?.licence.state ?? "") || ["expired", "soon"].includes(e.status?.liability.state ?? ""))).length;
  return (
    <div className="max-w-[1240px] mx-auto px-4 pt-4 pb-14 text-[13px]">
      <div className="flex flex-wrap items-end justify-between gap-3 mb-3">
        <div><div className="text-[12px] text-muted"><Link href="/underwriting" className="hover:underline">Underwriting</Link> /</div>
          <h1 className="text-[19px] font-bold tracking-tight">Contractors and title companies</h1>
          <p className="text-muted mt-0.5">Kept by RKB. A file picks from this list and the licence, insurance and W-9 fill in. A to-do comes two months and one month before a licence or a liability policy runs out.</p></div>
        {canEdit && <Button variant="primary" onClick={() => setSel("new")}>Add</Button>}
      </div>
      <Panel className="px-3.5 py-2 flex flex-wrap items-center gap-2 mb-3">
        <span className="inline-flex border border-line rounded-lg overflow-hidden">
          {KINDS.map(([k, l]) => <button key={k} type="button" onClick={() => { setTab(k); setSel(null); }} className={cn("px-3 py-1 border-r border-line last:border-r-0", tab === k ? "bg-accent-soft text-accent font-semibold" : "text-muted")}>
            {l} <span className="tnum">{(q.data?.items || []).filter((e) => e.kind === k).length}</span></button>)}
        </span>
        {warn > 0 && <span className="text-high text-[12.5px]">{warn} contractor{warn === 1 ? "" : "s"} with a licence or insurance running out or out</span>}
      </Panel>
      <div className={cn("grid gap-3 items-start", sel ? "grid-cols-1 lg:grid-cols-[minmax(0,1fr)_380px]" : "grid-cols-1")}>
        <Panel className="overflow-x-auto">
          <SectionHead title={KINDS.find(([k]) => k === tab)?.[1] ?? ""} />
          <table className="w-full border-collapse min-w-[760px]">
            <thead><tr><th className={th}>Name</th><th className={th}>Contact</th>{tab === "contractor" && <><th className={th}>Licence</th><th className={th}>Liability insurance</th><th className={th}>W-9</th></>}<th className={th}>Notes</th></tr></thead>
            <tbody>
              {q.isLoading && <tr><td colSpan={6} className="p-3"><Skeleton className="h-20" /></td></tr>}
              {q.isError && <tr><td colSpan={6} className="px-3 py-6 text-critical">The list could not be loaded: {errText(q.error)}</td></tr>}
              {!q.isLoading && !q.isError && !rows.length && <tr><td colSpan={6} className="px-3 py-6 text-muted">Nobody on this list yet.</td></tr>}
              {rows.map((e) => {
                const lic = expiry(e.status?.licence), liab = expiry(e.status?.liability);
                return (
                  <tr key={e.entry_id} onClick={() => setSel(sel === e.entry_id ? null : e.entry_id)} className={cn("cursor-pointer", sel === e.entry_id ? "bg-accent-soft" : "hover:bg-sunken")}>
                    <td className={cn(td, "py-1.5")}><span className="flex flex-col leading-tight"><span className="font-medium whitespace-nowrap">{e.short && <span className="inline-block min-w-[58px] font-bold">{e.short}</span>}{e.company || e.person}{e.preferred && <span className="ml-2 text-[11px] text-good font-semibold">Preferred</span>}</span>
                      {e.company && e.person && <span className={cn("text-[12px] text-muted whitespace-nowrap", e.short && "pl-[58px]")}>{e.person}</span>}</span></td>
                    <td className={cn(td, "text-muted text-[12px]")}>{[e.email, e.phone].filter(Boolean).join(" · ")}</td>
                    {tab === "contractor" && <>
                      <td className={td}>{e.licence_number ? <span className="flex flex-col"><span className="tnum">{e.licence_state} {e.licence_number}</span><Status tone={lic.tone}>{lic.word}</Status></span> : <Status tone="needed">None on the list</Status>}</td>
                      <td className={td}><Status tone={liab.tone}>{liab.word}</Status></td>
                      <td className={td}>{e.w9_on_file ? <Status tone="done">On file</Status> : <span className="text-faint">Not yet</span>}</td>
                    </>}
                    <td className={cn(td, "text-muted text-[12px]")}><span className="block max-w-[46ch] truncate" title={e.notes}>{e.notes}</span></td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </Panel>
        {sel && <EntryPanel key={sel} entry={entry} kind={tab} canEdit={canEdit} onClose={() => setSel(null)} />}
      </div>
    </div>
  );
}
