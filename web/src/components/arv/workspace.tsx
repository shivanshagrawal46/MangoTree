"use client";

/* One analysis, one screen. While the job runs, the stages land one by one
   (geocode, records, market, comps, compute, analyst) and the page fills in
   from the partial events. Afterwards every input is editable and the
   deterministic half recomputes on the server in one round trip. */
import * as React from "react";
import Link from "next/link";
import dynamic from "next/dynamic";
import { useRouter } from "next/navigation";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertTriangle, ArrowLeft, Bot, Calculator, CheckCircle2, ChevronRight, Circle, FileDown, FileSpreadsheet, FileText, LayoutGrid, Loader2, MapPin, Pencil, RotateCcw, Trash2, TrendingUp, XCircle } from "lucide-react";
import { toast } from "sonner";
import { Alert, Dropdown, Popconfirm } from "antd";
import { Badge, Button, Card, Skeleton, Dialog, DialogContent, Input, Textarea } from "@/components/arv/ui";
import { cn, money, ago, fmtDate } from "@/lib/utils";
import { arvApi, subscribeArvJob, isAsIs, isLand, PROPERTY_TYPE_LABEL, VERDICT_LABEL, VERDICT_TONE, analystGrade, bathParts, bathsText, confidenceWord, num, type AnalysisDoc, type Phase, type PropertyType } from "@/lib/arv";
import { Gauge, GradeBadge, RangeBar, NumField, SelectField, CONDITION_OPTIONS, TabStrip, Mini } from "./bits";
import { Folds } from "./overview";
import { ChatDock, Checks, History, LandBasis, LandLots, Money, Photos, Risks, TabsBar, TitleBlock, ValueRow, WhatIf, WhatIfAsIs, WhyValue, whatIfExtra } from "./screen";

const TabLoading = () => <div className="space-y-3"><Skeleton className="h-10 w-64" /><Skeleton className="h-[48vh]" /></div>;
const CompsTab = dynamic(() => import("./comps").then((m) => m.CompsTab), { ssr: false, loading: TabLoading });
const CalculatorTab = dynamic(() => import("./calculator").then((m) => m.CalculatorTab), { ssr: false, loading: TabLoading });
const MarketTab = dynamic(() => import("./market").then((m) => m.MarketTab), { ssr: false, loading: TabLoading });
const AnalystTab = dynamic(() => import("./analyst").then((m) => m.AnalystTab), { ssr: false, loading: TabLoading });
const DocumentsTab = dynamic(() => import("./documents").then((m) => m.DocumentsTab), { ssr: false, loading: TabLoading });

export function Workspace({ id }: { id: string }) {
  const qc = useQueryClient();
  const router = useRouter();
  const q = useQuery({ queryKey: ["arv", id], queryFn: () => arvApi.get(id), staleTime: 5 * 60_000, refetchOnWindowFocus: false });
  const status = useQuery({ queryKey: ["arv-status"], queryFn: arvApi.status, staleTime: 10 * 60_000 });
  const [doc, setDocState] = React.useState<AnalysisDoc | null>(q.data ?? null);
  const [log, setLog] = React.useState<string[]>([]);
  const [saving, setSaving] = React.useState(false);
  const [tab, setTabState] = React.useState("overview");
  const setTab = React.useCallback((k: string) => React.startTransition(() => setTabState(k)), []);
  const [editing, setEditing] = React.useState(false);
  const [picked, setPicked] = React.useState<string[]>([]);          // the upgrades switched on in "What if"
  const jobRef = React.useRef<string | null>(null);
  const unsubRef = React.useRef<(() => void) | null>(null);

  // The fetched document becomes the working copy (adjusted during render, not in an effect).
  const [seen, setSeen] = React.useState(q.data);
  if (q.data && q.data !== seen) { setSeen(q.data); setDocState(q.data); }
  const setDoc = (d: AnalysisDoc) => { setDocState(d); qc.setQueryData(["arv", id], d); };

  const running = !!doc && (doc.status === "running" || doc.status === "queued");
  const [slow, setSlow] = React.useState(false);
  React.useEffect(() => { if (doc) return; const t = setTimeout(() => setSlow(true), 6000); return () => clearTimeout(t); }, [doc]);

  // Follow the job that is (or was) running this analysis; reconnecting replays what landed.
  const follow = (jobId: string) => {
    if (jobRef.current === jobId) return;
    unsubRef.current?.();
    jobRef.current = jobId;
    unsubRef.current = subscribeArvJob(jobId, (e) => {
      if (e.kind === "phase") setDocState((d) => d ? { ...d, status: "running", phases: upsertPhase(d.phases || [], e.data) } : d);
      if (e.kind === "status" && e.data?.text) setLog((l) => [...l.slice(-40), e.data.text]);
      if (e.kind === "partial") setDocState((d) => d ? applyPartial(d, e.data.key, e.data.value) : d);
      if (e.kind === "error") { toast.error(e.data?.error || "The analysis failed"); }
    }, async () => {
      jobRef.current = null;
      try { const fresh = await arvApi.get(id); setDoc(fresh); } catch {}
      qc.invalidateQueries({ queryKey: ["arv-list"] });
    });
  };
  const followRef = React.useRef(follow);
  React.useEffect(() => { followRef.current = follow; });
  const jobId = doc?.job_id;
  React.useEffect(() => { if (jobId && running) followRef.current(jobId); }, [jobId, running]);
  React.useEffect(() => () => { unsubRef.current?.(); }, []);
  // Warm the other tabs' code while the person reads the overview, so a tab click is instant.
  React.useEffect(() => {
    const t = setTimeout(() => { void Promise.all([import("./comps"), import("./calculator"), import("./market"), import("./analyst"), import("./documents")]); }, 400);
    return () => clearTimeout(t);
  }, []);

  const patch = async (body: Parameters<typeof arvApi.patch>[1]) => {
    setSaving(true);
    try { setDoc(await arvApi.patch(id, body)); } catch (e: any) { toast.error(e?.message || "Could not save"); throw e; } finally { setSaving(false); }
  };

  const rerun = async (asked: string[], refresh = false) => {
    try {
      const { job_id, stages: ran, kept_comps } = await arvApi.rerun(id, asked, refresh);
      const stages = ran || asked;          // the server keeps the same sold homes when only the plan changed
      if (kept_comps) toast.info("The same sold homes are kept; the analyst reads the change on them.");
      setDocState((d) => d ? { ...d, status: "running", job_id, phases: (d.phases || []).filter((p) => !stages.includes(p.key) && !(stages.includes("comps") && ["avm", "reapi", "web", "shortlist", "housecanary"].includes(p.key)) && !(stages.includes("shortlist") && ["shortlist", "housecanary"].includes(p.key)) && !(stages.includes("records") && p.key === "profile") && p.key !== "compute" && !(stages.includes("analyst") && p.key === "analyst")) } : d);
      setLog([]);
      follow(job_id);
    } catch (e: any) { toast.error(e?.message || "Could not start"); }
  };
  const remove = async () => {
    try { await arvApi.remove(id); qc.invalidateQueries({ queryKey: ["arv-list"] }); router.push("/arv"); } catch (e: any) { toast.error(e.message); }
  };

  if (q.isError) {
    const status = (q.error as any)?.status;
    return (
      <div className="p-6 max-w-xl">
        <Card className="p-6 border-critical/40">
          <div className="text-[15px] font-semibold tracking-tight">{status === 404 ? "This file no longer exists" : "This file could not be loaded"}</div>
          <div className="text-[12.5px] text-muted mt-1">{status === 404 ? "It was deleted, or the link is wrong." : String((q.error as any)?.message || "")}</div>
          <div className="mt-3 flex gap-2"><Link href="/arv"><Button size="sm" variant="primary"><ArrowLeft size={13} /> Back to ARV</Button></Link>{status !== 404 && <Button size="sm" variant="ghost" onClick={() => q.refetch()}><RotateCcw size={13} /> Try again</Button>}</div>
        </Card>
      </div>
    );
  }
  if (q.isLoading || !doc) return <LoadingFile slow={slow} onRetry={() => q.refetch()} />;

  const s = doc.subject;
  const v = doc.valuation;
  const an = doc.analysis;
  const uw = doc.underwriting;
  // The ARV the file is underwritten on: the analyst's opinion once the review has run, else the
  // engine's. Older files carry no ``arv`` block, so the same rule is applied here.
  // An as-is file stands on its as-is value instead (the ``as_is`` block, same shape): it has no ARV, rehab or deal.
  const asIs = isAsIs(doc);
  const op = asIs ? { v: an?.as_is_opinion, lo: an?.as_is_low, hi: an?.as_is_high } : { v: an?.arv_opinion, lo: an?.arv_low, hi: an?.arv_high };
  const fa = (asIs ? doc.as_is : doc.arv) || (op.v
    ? { value: op.v, low: op.lo || op.v, high: op.hi || op.v, basis: "analyst" as const, engine: v?.arv ?? null, analyst: op.v, label: "AI analyst opinion" }
    : { value: v?.arv ?? null, low: v?.arv_low ?? null, high: v?.arv_high ?? null, basis: "engine" as const, engine: v?.arv ?? null, analyst: null, label: "sales comparison (engine)" });
  const aiArv = fa.basis === "analyst";
  const aiBand = aiArv && fa.value && fa.low != null && fa.high != null && fa.high > fa.low ? Math.round(((fa.high - fa.low) / 2 / fa.value) * 100) : null;
  const conf = aiArv && an?.confidence
    ? { ...(analystGrade(an.confidence) || { score: 50, grade: "C" }), band_pct: aiBand, reasons: an.confidence_reason ? [an.confidence_reason] : [], label: `${confidenceWord(an.confidence)} confidence · AI analyst` }
    : v?.confidence;
  const title = doc.geocode?.formatted || s.address;
  const facts = [PROPERTY_TYPE_LABEL[s.property_type as PropertyType], s.beds != null ? `${s.beds}${s.beds_after && s.beds_after !== s.beds ? `→${s.beds_after}` : ""} bd` : null,
    s.baths != null ? `${bathsText(s, true)}${s.baths_after && s.baths_after !== s.baths ? `→${bathsText(afterBaths(s), true)}` : ""} ba` : null, s.sqft ? `${num(s.sqft)}${s.sqft_after && s.sqft_after !== s.sqft ? `→${num(s.sqft_after)}` : ""} sqft above grade` : null,
    s.sqft_below || s.sqft_below_after ? `${num(s.sqft_below || 0)}${s.sqft_below_after != null && s.sqft_below_after !== (s.sqft_below || 0) ? `→${num(s.sqft_below_after)}` : ""} below` : null,
    s.lot_sqft ? `${num(s.lot_sqft)} lot` : null, s.year_built ? `built ${s.year_built}` : null, asIs ? `condition ${s.condition_current || doc.as_is?.condition || "?"}` : `${s.condition_current || "?"} → ${s.condition_after}`].filter(Boolean);
  const nDocs = (doc.documents || []).length;
  const district = doc.geocode?.school_district;

  return (
    <div className="min-h-screen a2">
      <div className="px-6 pt-4">
        <div className="flex flex-wrap items-center justify-between gap-3 mb-3">
          <div className="flex items-center gap-2 flex-wrap text-[12px]">
            <Link href="/arv" className="text-muted hover:text-fg flex items-center gap-1"><ArrowLeft size={12} /> ARV &amp; underwriting</Link>
            {doc.label && <Badge tone="accent">{doc.label}</Badge>}
            {doc.property_id && <Link href={`/property/${doc.property_id}`}><Badge tone="info">portfolio property <ChevronRight size={10} /></Badge></Link>}
            {nDocs > 0 && <button onClick={() => setTab("documents")}><Badge tone="info"><FileText size={10} /> {nDocs} document{nDocs > 1 ? "s" : ""}</Badge></button>}
            {running && <Badge tone="high"><Loader2 size={11} className="animate-spin" /> running</Badge>}
            {doc.status === "failed" && <Badge tone="critical">failed</Badge>}
            <span className="text-faint">by {doc.created_by_name || doc.created_by} {ago(doc.created_at)}</span>
          </div>
          <div className="flex items-center gap-2 shrink-0">
            <a href={arvApi.pdfUrl(id)} target="_blank" rel="noreferrer"><Button size="sm"><FileDown size={13} /> PDF report</Button></a>
            {!asIs && <a href={arvApi.xlsxUrl(id)}><Button size="sm" variant="ghost"><FileSpreadsheet size={13} /> Calculator</Button></a>}
            <Dropdown disabled={running} menu={{ items: [
              { key: "analyst", label: "Review again (same comps)", onClick: () => rerun(["analyst"]) },
              { key: "both", label: "Get fresh comps + review", onClick: () => rerun(["comps", "analyst"], true) },
              { key: "comps", label: "Search comps again", onClick: () => rerun(["comps"], true) },
              { key: "shortlist", label: "Re-pick the comps (analyst + HouseCanary)", onClick: () => rerun(["shortlist"], true) },
              { key: "market", label: "Refresh market data", onClick: () => rerun(["market"]) },
              { key: "all", label: "Run everything again", onClick: () => rerun(["geocode", "records", "market", "comps", "analyst"], true) },
            ] }}><Button size="sm" variant="primary" disabled={running}><RotateCcw size={13} /> Review again</Button></Dropdown>
            <Popconfirm title="Delete this file?" description="This cannot be undone." okText="Delete" okButtonProps={{ danger: true }} onConfirm={remove}><Button size="sm" variant="ghost" title="Delete"><Trash2 size={13} /></Button></Popconfirm>
          </div>
        </div>
        <TitleBlock doc={doc} onEdit={() => setEditing(true)} />
        {/* While a review runs no figure is shown: the value appears once, when it is final. */}
        <ValueRow doc={doc} running={running} value={running ? null : fa.value} low={fa.low} high={fa.high} setTab={setTab} />
      </div>
      {/* a child of the page itself, so it stays in sight while the page scrolls */}
      <TabsBar className="mx-6" tab={tab} setTab={setTab} arv={asIs || running ? null : fa.value} asIs={running ? null : asIs ? fa.value : an?.as_is_opinion} tabs={[
          { key: "overview", label: "Overview" },
          { key: "comps", label: "All comps", count: doc.comps?.length || 0 },
          ...(asIs ? [] : [{ key: "calculator", label: "Rehab & offer" }]),
          { key: "documents", label: "Documents", count: nDocs },
          { key: "market", label: "Market" },
          { key: "analyst", label: "Checks", count: an?.checked?.length ?? null },
          { key: "history", label: "History", count: doc.runs?.length ?? null },
        ]} />

      <div className="px-6 pt-4 pb-24 space-y-4">
        {!running && (doc.status === "failed" || (doc.phases || []).some((p) => p.status === "failed")) && <Progress phases={doc.phases || []} log={log} running={running} error={doc.error} />}
        {!asIs && <BudgetGap doc={doc} setDoc={setDoc} setTab={setTab} />}
        {tab === "overview" && (
          <>
            {!asIs && !running && fa.value ? <Money doc={doc} value={fa.value} /> : null}
            {running ? null : asIs ? <WhatIfAsIs doc={doc} picked={picked} setPicked={setPicked} /> : <WhatIf doc={doc} picked={picked} setPicked={setPicked} />}
            {!running && fa.value && aiArv ? <WhyValue doc={doc} value={fa.value} low={fa.low} high={fa.high} extra={whatIfExtra(doc, picked)} setTab={setTab} /> : null}
            {!running ? <LandBasis doc={doc} /> : null}
            {!running ? <Risks doc={doc} /> : null}
            <div className="space-y-2"><Folds doc={doc} setTab={setTab} /></div>
          </>
        )}
        {tab === "comps" && isLand(doc) && <LandLots doc={doc} />}
        {tab === "comps" && !isLand(doc) && <CompsTab doc={doc} patch={patch} setDoc={setDoc} saving={saving} running={running} onRerun={rerun} />}
        {tab === "calculator" && !asIs && <CalculatorTab doc={doc} patch={patch} setDoc={setDoc} saving={saving} running={running} status={status.data} />}
        {tab === "documents" && <><Photos doc={doc} /><DocumentsTab doc={doc} patch={patch} setDoc={setDoc} saving={saving} running={running} onRerun={rerun} /></>}
        {tab === "market" && <MarketTab doc={doc} />}
        {tab === "analyst" && <><Checks doc={doc} /><AnalystTab doc={doc} patch={patch} setDoc={setDoc} saving={saving} running={running} onRerun={rerun} /></>}
        {tab === "history" && <History doc={doc} />}
      </div>
      <ChatDock doc={doc} setDoc={setDoc} />
      <EditSubject key={editing ? "open" : "closed"} open={editing} onOpenChange={setEditing} doc={doc} patch={patch} onRerun={rerun} />
    </div>
  );
}

/* The tier estimate is $/sqft × living area: with no area it is $0, and every number
   downstream (MAO, profit, LTARV) is then wrong. Say so, and offer the bid on file. */
function BudgetGap({ doc, setDoc, setTab }: { doc: AnalysisDoc; setDoc: (d: AnalysisDoc) => void; setTab: (t: string) => void }) {
  const [busy, setBusy] = React.useState(false);
  const total = doc.rehab_budget?.total || 0;
  const mode = doc.rehab?.mode || doc.rehab_budget?.mode || "tier";
  const bids = (doc.documents || []).filter((d) => d.status === "done" && (d.extracted?.rehab_items.length || 0) > 0);
  const ignoringBid = mode === "tier" && bids.length > 0;
  if (doc.status === "running" || (total > 0 && !ignoringBid)) return null;
  const useBid = async (docId: string) => {
    setBusy(true);
    try { setDoc(await arvApi.applyDocument(doc.analysis_id, docId, "rehab")); toast.success("Budget now follows the bid; the deal recomputed"); }
    catch (e: any) { toast.error(e?.message || "Could not apply the bid"); } finally { setBusy(false); }
  };
  return (
    <Alert type="warning" showIcon title={total > 0 ? "A contractor bid is on file but the budget is a tier estimate" : "The rehab budget is $0, so the maximum offer and profit are overstated"}
      description={<div className="space-y-2">
        <div className="text-[12px] text-muted">{total > 0 ? `The tier estimate is a rate per square foot (${money(total, true)}); the bid is a priced scope for this house.` : mode === "tier" && !(doc.subject.sqft_after || doc.subject.sqft) ? "The tier estimate is a rate per square foot and the living area is unknown." : "No repair cost has been set."}</div>
        <div className="flex flex-wrap gap-2">
          {bids.map((b) => <Button key={b.doc_id} size="sm" variant="primary" disabled={busy} onClick={() => useBid(b.doc_id)}>Use the bid on file · {money(b.extracted?.rehab_total, true)} ({b.filename.length > 28 ? b.filename.slice(0, 26) + "…" : b.filename})</Button>)}
          <Button size="sm" onClick={() => setTab("calculator")}>Enter a budget</Button>
          <Button size="sm" variant="ghost" onClick={() => setTab("documents")}>Add a contractor bid</Button>
        </div>
      </div>} />
  );
}

/* The two right-hand hero segments of an as-is file: the condition the value is set from, and the other
   figures to hold it against. (An ARV file shows the max offer and the deal there.) */
function AsIsSegments({ doc }: { doc: AnalysisDoc }) {
  const s = doc.subject;
  const cond = s.condition_current || doc.as_is?.condition || null;
  const means = CONDITION_OPTIONS.find(([k]) => k === cond)?.[1].split(" · ")[1];
  const rec = doc.records;
  return (
    <>
      <div className="p-5 min-w-0">
        <div className="text-[11px] uppercase tracking-wide text-muted font-medium">Condition today <span className="normal-case tracking-normal text-faint font-normal">· the value is set from here</span></div>
        <div className="text-[26px] leading-none font-semibold tracking-tight tnum mt-1.5">{cond || "—"}</div>
        {means && <div className="text-[11.5px] text-muted mt-1 leading-snug">{means}</div>}
        <div className="mt-3 space-y-1">
          <Mini k="Source" v={s.condition_current ? (s.fact_sources?.condition_current || "entered") : "not stated · C4 assumed"} tone={s.condition_current ? undefined : "text-high"} />
          <Mini k="HouseCanary grade" v={doc.housecanary?.subject?.condition || "—"} />
          <Mini k="Known issues" v={s.known_issues?.length || "none ticked"} />
        </div>
      </div>
      <div className="p-5 min-w-0">
        <div className="text-[11px] uppercase tracking-wide text-muted font-medium">Other reference points</div>
        <div className="mt-3 space-y-1">
          <Mini k="Sales comparison (engine)" v={money(doc.valuation?.arv, true)} />
          <Mini k={`${doc.avm?.source?.split(" ")[0] || "AVM"} model value`} v={money(doc.avm?.value, true)} />
          <Mini k={`Last sale${rec?.last_sale_date ? ` · ${fmtDate(rec.last_sale_date, "MMM yy")}` : ""}`} v={money(rec?.last_sale_price, true)} />
          <Mini k="ZIP typical value" v={money(doc.market?.zhvi?.value, true)} />
        </div>
      </div>
    </>
  );
}

/* The baths after the work: a part the plan does not change stays as it is today. */
function afterBaths(s: AnalysisDoc["subject"]) {
  const [full, half] = bathParts(s);
  return s.baths_full_after == null && s.baths_half_after == null ? { baths: s.baths_after } : { baths_full: s.baths_full_after ?? full, baths_half: s.baths_half_after ?? half };
}

function LoadingFile({ slow, onRetry }: { slow: boolean; onRetry: () => void }) {
  return (
    <div className="p-6 space-y-3">
      {slow && <Card className="p-4 !border-high/40 flex items-center justify-between gap-3"><div className="text-[12.5px]"><b>Still loading this file.</b> <span className="text-muted">The server has not answered yet.</span></div><Button size="sm" variant="primary" onClick={onRetry}><RotateCcw size={13} /> Try again</Button></Card>}
      <Skeleton className="h-28" /><Skeleton className="h-40" /><Skeleton className="h-[50vh]" />
    </div>
  );
}

function upsertPhase(list: Phase[], p: Phase): Phase[] {
  const i = list.findIndex((x) => x.key === p.key);
  if (i === -1) return [...list, p];
  const next = list.slice(); next[i] = { ...next[i], ...p }; return next;
}

function applyPartial(d: AnalysisDoc, key: string, value: any): AnalysisDoc {
  if (key.startsWith("market_")) return { ...d, market: { ...(d.market || { gaps: [] }), [key.slice(7)]: value } as any };
  if (key === "document") { const list = (d.documents || []).slice(); const i = list.findIndex((x) => x.doc_id === value.doc_id); if (i === -1) list.push(value); else list[i] = { ...list[i], ...value }; return { ...d, documents: list }; }
  if (["geocode", "subject", "records", "market", "avm", "comps", "valuation", "arv", "as_is", "rehab_budget", "underwriting", "analysis", "profile", "shortlist", "housecanary"].includes(key)) return { ...d, [key]: value } as AnalysisDoc;
  return d;
}

const PHASE_ORDER = ["geocode", "records", "profile", "market", "avm", "reapi", "web", "shortlist", "housecanary", "compute", "analyst"];

function Progress({ phases, log, running, error }: { phases: Phase[]; log: string[]; running: boolean; error?: string | null }) {
  const sorted = [...phases].sort((a, b) => PHASE_ORDER.indexOf(a.key) - PHASE_ORDER.indexOf(b.key));
  const icon = (p: Phase) => p.status === "running" ? <Loader2 size={14} className="animate-spin text-accent" /> : p.status === "done" ? <CheckCircle2 size={14} className="text-good" /> : p.status === "failed" ? <XCircle size={14} className="text-critical" /> : <Circle size={14} className="text-faint" />;
  return (
    <Card className={cn("p-4", running && "!border-accent/40")}>
      <div className="flex items-center justify-between mb-3">
        <div className="text-[11px] uppercase tracking-wide text-muted font-medium flex items-center gap-2">{running && <Loader2 size={12} className="animate-spin text-accent" />} {running ? "Working" : error ? "Stopped" : "Last run"}</div>
        {log.length > 0 && <div className="text-[11px] text-muted truncate max-w-[60%]">{log[log.length - 1]}</div>}
      </div>
      <ol className="grid gap-x-6 gap-y-2 md:grid-cols-2 xl:grid-cols-3">
        {sorted.map((p) => (
          <li key={p.key} className="flex items-start gap-2 min-w-0">
            <span className="mt-[2px] shrink-0">{icon(p)}</span>
            <div className="min-w-0">
              <div className={cn("text-[12.5px] font-medium leading-snug", p.status === "failed" && "text-critical", p.status === "skipped" && "text-muted")}>{p.label}{p.status === "skipped" && <span className="text-faint font-normal"> · skipped</span>}</div>
              {p.detail && <div className="text-[11px] text-muted truncate" title={p.detail}>{p.detail}</div>}
            </div>
          </li>
        ))}
      </ol>
      {error && <div className="mt-3 text-[12px] text-critical flex items-center gap-1.5"><AlertTriangle size={13} /> {error}</div>}
    </Card>
  );
}

function EditSubject({ open, onOpenChange, doc, patch, onRerun }: { open: boolean; onOpenChange: (v: boolean) => void; doc: AnalysisDoc; patch: (b: any) => Promise<void>; onRerun: (s: string[]) => void }) {
  const s = doc.subject;
  const asIs = isAsIs(doc);   // no "after the work" fields on an as-is file
  // Remounted by the parent (key) each time it opens, so the draft starts empty.
  const [f, setF] = React.useState<Record<string, unknown>>({});
  // A file made before full and half baths were kept apart shows its one total split: 2.5 is 2 full and 1 half.
  const [bFull, bHalf] = bathParts(s);
  const was: Record<string, unknown> = { ...(s as unknown as Record<string, unknown>), baths_full: bFull, baths_half: bHalf };
  const val = (k: string) => (k in f ? f[k] : was[k]) as any;
  const set = (k: string, v: unknown) => setF((x) => ({ ...x, [k]: v }));
  const save = async (rerun: boolean) => {
    const send = { ...f };
    // The two parts are saved together, so the one left alone is not read as "none".
    if ("baths_full" in f || "baths_half" in f) { send.baths_full = val("baths_full"); send.baths_half = val("baths_half"); }
    if (Object.keys(send).length) await patch({ subject: send });
    onOpenChange(false);
    if (rerun) onRerun(["comps", "analyst"]);
  };
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent title="Edit the subject" description="Facts about the house. Save and review asks the analyst to read the change on the same sold homes. New homes are searched for only when the house as it stands today changed (its size, rooms or condition today)." wide>
        <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
          <SelectField label="Type" value={val("property_type")} onChange={(v) => set("property_type", v)} options={Object.entries(PROPERTY_TYPE_LABEL) as [string, string][]} className="col-span-2" />
          <NumField label="Bedrooms" value={val("beds")} onCommit={(v) => set("beds", v)} />
          <NumField label="Full baths" value={val("baths_full")} onCommit={(v) => set("baths_full", v)} />
          <NumField label="Half baths" value={val("baths_half")} onCommit={(v) => set("baths_half", v)} />
          <NumField label="Above grade" value={val("sqft")} onCommit={(v) => set("sqft", v)} suffix="sqft" />
          <NumField label="Below grade, finished" value={val("sqft_below")} onCommit={(v) => set("sqft_below", v)} suffix="sqft" />
          <NumField label="Below grade, total" value={val("sqft_below_total")} onCommit={(v) => set("sqft_below_total", v)} suffix="sqft" />
          <NumField label="Lot" value={val("lot_sqft")} onCommit={(v) => set("lot_sqft", v)} suffix="sqft" />
          <NumField label="Year built" value={val("year_built")} onCommit={(v) => set("year_built", v)} />
          <NumField label="Garage" value={val("garage_spaces")} onCommit={(v) => set("garage_spaces", v)} suffix="cars" />
          <SelectField label="Basement" value={val("basement") || "unknown"} onChange={(v) => set("basement", v)} options={[["unknown", "Unknown"], ["none", "None"], ["unfinished", "Unfinished"], ["finished", "Finished"]]} />
          <SelectField label="Pool" value={val("pool") === true ? "yes" : val("pool") === false ? "no" : "unknown"} onChange={(v) => set("pool", v === "unknown" ? null : v === "yes")} options={[["unknown", "Unknown"], ["no", "No"], ["yes", "Yes"]]} />
          <SelectField label="Condition today" value={val("condition_current") || ""} onChange={(v) => set("condition_current", v || null)} options={[["", "Not sure"], ...CONDITION_OPTIONS]} />
          {!asIs && <><SelectField label="Condition after" value={val("condition_after")} onChange={(v) => set("condition_after", v)} options={CONDITION_OPTIONS.slice(0, 4)} />
          <NumField label="Bedrooms after" value={val("beds_after")} onCommit={(v) => set("beds_after", v)} placeholder="same" />
          <NumField label="Full baths after" value={val("baths_full_after")} onCommit={(v) => set("baths_full_after", v)} placeholder="same" />
          <NumField label="Half baths after" value={val("baths_half_after")} onCommit={(v) => set("baths_half_after", v)} placeholder="same" />
          <NumField label="Above grade after" value={val("sqft_after")} onCommit={(v) => set("sqft_after", v)} suffix="sqft" placeholder="same" />
          <NumField label="Below grade, finished after" value={val("sqft_below_after")} onCommit={(v) => set("sqft_below_after", v)} suffix="sqft" placeholder="same" /></>}
          <SelectField label="Occupancy" value={val("occupancy") || ""} onChange={(v) => set("occupancy", v || null)} options={[["", "Unknown"], ["vacant", "Vacant"], ["owner", "Owner occupied"], ["tenant", "Tenant in place"]]} />
          <NumField label="Roof age" value={val("roof_age_years")} onCommit={(v) => set("roof_age_years", v)} suffix="yrs" />
          <NumField label="HOA" value={val("hoa_monthly")} onCommit={(v) => set("hoa_monthly", v)} prefix="$" suffix="/mo" />
          <label className="col-span-2 md:col-span-4 block"><span className="block text-xs text-muted mb-1">Notes for the analyst</span><Textarea rows={3} value={val("notes") || ""} onChange={(e) => set("notes", e.target.value)} /></label>
          <label className="col-span-2 block"><span className="block text-xs text-muted mb-1">Label</span><Input value={"label" in f ? String(f.label ?? "") : (doc.label || "")} onChange={(e) => set("label", e.target.value)} placeholder="e.g. Offer round 2" /></label>
        </div>
        <div className="mt-4 flex justify-end gap-2">
          <Button variant="ghost" onClick={() => onOpenChange(false)}>Cancel</Button>
          <Button onClick={() => save(false)}>Save and recompute</Button>
          <Button variant="primary" onClick={() => save(true)}>Save and review</Button>
        </div>
      </DialogContent>
    </Dialog>
  );
}
