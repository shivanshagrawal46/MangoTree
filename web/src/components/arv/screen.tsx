"use client";

/* The ARV file as one screen (2026-12-23): the address and its details, the value with its tag, the AI's
   verdict, then where the money goes, what more work would add, why the value is what it is, and what could
   go wrong. White, hairlines, the serif for figures; colour only as thin rules, dots and chart marks.
   Nothing here shows the engine's number: the AI's value is the file's value. */
import * as React from "react";
import { MessageCircle, Pencil, X } from "lucide-react";
import { money, fmtDate } from "@/lib/utils";
import { arvApi, CHECK_LABEL, PROPERTY_TYPE_LABEL, bathParts, isAsIs, isLand, num, type AnalysisDoc, type Comp, type GridRow, type Phase, type PropertyType } from "@/lib/arv";
import { Chat } from "./analyst";

const usd = (n?: number | null) => (n == null || isNaN(n) ? "—" : (n < 0 ? "−$" : "$") + Math.abs(Math.round(n)).toLocaleString("en-US"));
const signed = (n: number) => (n > 0 ? "+" : n < 0 ? "−" : "") + "$" + Math.abs(Math.round(n)).toLocaleString("en-US");
const kk = (n: number) => "$" + Math.round(n / 1000) + "k";
const short = (a?: string | null) => String(a || "").split(",")[0];
const month = (d?: string | null) => (d ? fmtDate(d, "MMM yyyy") : "");

/* A figure that counts up to its value when it appears or changes. */
function Count({ n, className, style }: { n?: number | null; className?: string; style?: React.CSSProperties }) {
  const [v, setV] = React.useState(0);
  const from = React.useRef(0);
  React.useEffect(() => {
    if (n == null) return;
    const start = from.current, t0 = performance.now();
    let raf = 0;
    const step = (t: number) => { const p = Math.min(1, (t - t0) / 800), e = 1 - Math.pow(1 - p, 3); setV(start + (n - start) * e); if (p < 1) raf = requestAnimationFrame(step); else from.current = n; };
    raf = requestAnimationFrame(step);
    return () => { cancelAnimationFrame(raf); from.current = n; };
  }, [n]);
  return <span className={className} style={style}>{n == null ? "—" : usd(v)}</span>;
}

/* ------------------------------------------------------------------ the homes behind the value */
export type Home = { id: string; address: string; price: number; date?: string | null; mi?: number | null; sqft?: number | null; year?: number | null; cond?: string | null; hc?: string | null;
  resale?: boolean; row: GridRow; adjusted: number; weight: number; why?: string; picked?: string | null; note?: string | null; own?: boolean; lot?: number | null };
export function homesOf(doc: AnalysisDoc): Home[] {
  const an = doc.analysis, by: Record<string, Comp> = {};
  (doc.comps || []).forEach((c) => { by[c.comp_id] = c; });
  const notes: Record<string, string> = {};
  (an?.comp_notes || []).forEach((n) => { notes[n.comp_id] = n.note; });
  const out: Home[] = [];
  (an?.grid || []).forEach((r) => {
    if (!(r.weight_pct > 0) || !r.adjusted_price) return;
    if (r.comp_id === "own_sale" && an?.own_sale) { out.push({ id: r.comp_id, address: "This house's own sale", price: an.own_sale.sale_price, date: an.own_sale.sale_date, mi: 0, row: r, adjusted: r.adjusted_price, weight: r.weight_pct, why: r.why, own: true }); return; }
    const c = by[r.comp_id];
    if (!c || !c.sale_price) return;
    out.push({ id: r.comp_id, address: short(c.address), price: c.sale_price, date: c.sale_date, mi: c.distance_mi, lot: c.lot_sqft, sqft: c.sqft, year: c.year_built, cond: c.condition, hc: c.hc?.condition || c.condition_hc || null,
      resale: !!c.evidence?.resale_within_24_months, row: r, adjusted: r.adjusted_price, weight: r.weight_pct, why: r.why, picked: c.ai_reason, note: notes[r.comp_id] });
  });
  return out.sort((a, b) => b.weight - a.weight);
}

/* ------------------------------------------------------------------ the top of the file */
export function TitleBlock({ doc, onEdit }: { doc: AnalysisDoc; onEdit: () => void }) {
  const s = doc.subject, asIs = isAsIs(doc);
  const [full, half] = bathParts(s);
  const fullAfter = s.baths_full_after ?? null, bedsAfter = s.beds_after ?? null;
  const baths = `${full ?? "—"} full${half ? `, ${half} half` : ""}`;
  const land = isLand(doc), L = doc.land || {};
  const cells: [string, React.ReactNode][] = land ? [
    ["Type", "Vacant land"],
    ["Lot", s.lot_sqft ? `${num(s.lot_sqft)} sq ft` : "—"],
    ["Acres", s.lot_sqft ? (s.lot_sqft / 43560).toFixed(2) : "—"],
    ["Zoning", s.zoning || doc.records?.zoning || "—"],
    ["Homes allowed", L.homes_allowed ?? doc.analysis?.homes_allowed ?? "—"],
    ["Bought for", L.purchase_price ? usd(L.purchase_price) : doc.records?.last_sale_price ? usd(doc.records.last_sale_price) : "—"],
    ["Bought", month(L.purchase_date || doc.records?.last_sale_date) || "—"],
    ["School district", (doc.geocode?.school_district?.name || "—").replace(" Public Schools", "")],
  ] : [
    ["Type", PROPERTY_TYPE_LABEL[s.property_type as PropertyType] || "—"],
    ["Bedrooms", <>{s.beds ?? "—"}{!asIs && bedsAfter && bedsAfter !== s.beds ? <i> → {bedsAfter}</i> : null}</>],
    ["Baths", <>{baths}{!asIs && fullAfter != null && fullAfter !== full ? <i> → {fullAfter} full</i> : null}</>],
    ["Living area", <>{s.sqft ? `${num(s.sqft)} sq ft` : "—"}{!asIs && s.sqft_after && s.sqft_after !== s.sqft ? <i> → {num(s.sqft_after)}</i> : null}</>],
    ["Lot", s.lot_sqft ? `${num(s.lot_sqft)} sq ft` : "—"],
    ["Built", `${s.year_built ?? "—"}${s.stories ? ` · ${s.stories} storeys` : ""}`],
    ["Condition", asIs ? `${s.condition_current || doc.as_is?.condition || "?"} today` : <>{s.condition_current || "?"} today <i>→ {s.condition_after} after</i></>],
    ["School district", (doc.geocode?.school_district?.name || "—").replace(" Public Schools", "")],
  ];
  return (
    <div>
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div className="min-w-0">
          <div className="a2-eyebrow">{land ? "As-is value file · land" : asIs ? "As-is value file" : "After repair value file"}</div>
          <h1 className="a2-h1">{doc.geocode?.formatted || s.address}</h1>
        </div>
        <button onClick={onEdit} className="h-8 px-3 rounded-md border border-line bg-elev text-[12.5px] font-medium inline-flex items-center gap-1.5 hover:bg-hover"><Pencil size={12} /> Edit details</button>
      </div>
      <div className="a2-strip">{cells.map(([k, v]) => <button key={k} onClick={onEdit} title="Click to change"><small>{k}</small><b>{v}</b></button>)}</div>
    </div>
  );
}

const CONF_BARS: Record<string, number> = { very_low: 1, low: 2, moderate: 3, good: 4, high: 5 };
const VERDICT_SAYS = (v: string | undefined, mao?: number | null): React.ReactNode =>
  v === "fund" ? "Fund it." : v === "pass" ? "Pass on this one." : v === "renegotiate" ? <>Renegotiate: pay <em>{usd(mao)}</em> or less.</> : <>Fund it only at <em>{usd(mao)}</em> or less.</>;

export function ValueRow({ doc, running, value, low, high, setTab }: { doc: AnalysisDoc; running: boolean; value?: number | null; low?: number | null; high?: number | null; setTab: (t: string) => void }) {
  const an = doc.analysis, uw = doc.underwriting, s = doc.subject, asIs = isAsIs(doc);
  const reviewed = !!(asIs ? an?.as_is_opinion : an?.arv_opinion);
  const bars = CONF_BARS[String(an?.confidence || "")] || 0;
  const last = asIs ? an?.as_is_opinion : an?.arv_opinion;
  const phases = (doc.phases || []).filter((p) => p.status !== "skipped");
  const asIsV = an?.as_is_opinion ?? null;
  const [more, setMore] = React.useState(false);
  const lastSale = { price: doc.records?.last_sale_price ?? doc.profile?.last_sale?.price ?? null, date: doc.records?.last_sale_date ?? doc.profile?.last_sale?.date ?? null };
  const hc = doc.housecanary?.subject?.condition || null, stated = s.condition_current || doc.as_is?.condition || null;
  const apart = hc && stated ? Math.abs(Number(hc[1]) - Number(stated[1])) : 0;
  const land = isLand(doc), L = doc.land || {};
  const paid = L.purchase_price ?? lastSale.price ?? null, homes = L.homes_allowed ?? an?.homes_allowed ?? null;
  return (
    <div className="a2-vrow">
      <div className={`a2-card ${asIs ? "asis" : "arv"}`}>
        <span className={`a2-tag ${asIs ? "asis" : ""}`}>{asIs ? "As-is value" : "After repair value"}</span>
        {running ? (
          <>
            <div className="flex items-center gap-3 mt-3">
              <svg width="34" height="34" viewBox="0 0 38 38"><circle cx="19" cy="19" r="15" fill="none" stroke="var(--line)" strokeWidth="4" /><circle className="a2-ring" cx="19" cy="19" r="15" fill="none" stroke="var(--accent)" strokeWidth="4" strokeLinecap="round" strokeDasharray="30 120" /></svg>
              <div className="a2-vt" style={{ margin: 0, fontSize: 19 }}>The AI is working</div>
            </div>
            <div className="a2-why" style={{ marginTop: 10 }}>The value appears when every check is finished. No early number.</div>
            {last ? <div className="a2-why" style={{ marginTop: 6 }}>The last final value, <b style={{ color: "var(--fg)" }}>{usd(last)}</b>, stays on the report until then.</div> : null}
          </>
        ) : (
          <>
            <div className={`a2-big ${asIs ? "asis" : ""}`}><Count n={value} /></div>
            {value && low && high ? <div className="a2-range">Most likely <b>{usd(low)} – {usd(high)}</b></div> : null}
            {reviewed ? (
              <>
                <div className="a2-conf"><span className={`a2-bars ${bars >= 4 ? "good" : bars <= 2 ? "low" : ""}`}>{[1, 2, 3, 4, 5].map((i) => <i key={i} className={i <= bars ? "on" : ""} />)}</span>{String(an?.confidence || "").replace(/_/g, " ").replace(/^\w/, (c) => c.toUpperCase())} confidence</div>
                {an?.confidence_reason ? <div className="a2-why line-clamp-3" title={an.confidence_reason}>{an.confidence_reason}</div> : null}
              </>
            ) : value ? <div className="a2-why" style={{ marginTop: 10 }}>From the sold homes. The AI has not reviewed this file yet.</div> : <div className="a2-why" style={{ marginTop: 10 }}>No value yet.</div>}
          </>
        )}
      </div>

      <div className="a2-card">
        {running ? (
          <>
            <div className="a2-lab">Step {Math.min(phases.length, phases.filter((p) => p.status === "done").length + 1)} of {Math.max(phases.length, 1)}</div>
            <ol className="a2-steps">{phases.map((p: Phase, i) => <li key={p.key} className={p.status === "done" ? "done" : p.status === "running" ? "now" : p.status === "failed" ? "bad" : ""}><b>{p.status === "done" ? "✓" : i + 1}</b><span>{p.label}</span></li>)}</ol>
          </>
        ) : an ? (
          <>
            {/* An as-is file has no verdict to fund or pass: the AI's opening sentence is long, so it is read as text, not as a heading (2026-12-23). */}
            <div className="a2-lab">{asIs ? "What the appraiser says" : "The appraiser's verdict"}</div>
            {asIs ? (
              <>
                <div className={`mt-1.5 text-[13.5px] leading-relaxed ${more ? "" : "line-clamp-3"}`} style={{ color: "var(--fg)" }}>{an.headline}</div>
                {String(an.headline || "").length > 230 ? <button className="a2-lnk" style={{ fontSize: 12.5 }} onClick={() => setMore((m) => !m)}>{more ? "Show less" : "Read all"}</button> : null}
              </>
            ) : (
              <>
                <div className="a2-vt">{VERDICT_SAYS(an.verdict, an.mao_opinion)}</div>
                {an.verdict_reason ? <div className="mt-1.5 line-clamp-3" title={an.verdict_reason}>{an.verdict_reason}</div> : null}
              </>
            )}
            {an.questions?.length ? (
              <>
                {asIs ? <div className="a2-lab" style={{ marginTop: 12 }}>It needs to know</div> : null}
                <ol className="a2-need" style={asIs ? { marginTop: 6 } : undefined}>{an.questions.slice(0, 3).map((q, i) => <li key={i}><span className="line-clamp-2" title={q.question}>{q.question}</span></li>)}</ol>
                <button className="a2-lnk mt-2" onClick={() => setTab("analyst")}>Answer {an.questions.length > 3 ? `these and ${an.questions.length - 3} more` : "them"} →</button>
              </>
            ) : null}
          </>
        ) : (
          <>
            <div className="a2-lab">The appraiser&apos;s verdict</div>
            <div className="a2-why" style={{ marginTop: 8 }}>{doc.analysis_error ? `The review failed: ${doc.analysis_error}` : "The AI has not reviewed this file yet."}</div>
            <button className="a2-lnk mt-2" onClick={() => setTab("analyst")}>Open the review →</button>
          </>
        )}
      </div>

      {running ? (
        <div className="a2-card">
          {/* the offer and the profit are worked out on the value, so they wait for it as well */}
          <div className="a2-lab">Until then</div>
          <div className="a2-why" style={{ marginTop: 8 }}>{land ? "The value per square foot and per home allowed come back with the value, when the review is final." : "The as-is value, the most we should pay and the profit come back with the value, when the review is final."}</div>
        </div>
      ) : land ? (
        <div className="a2-card a2-sf">
          <div className="a2-fg" style={{ "--c": "var(--asis-ink)" } as React.CSSProperties}><span className="a2-lab">Per square foot</span><b>{value && s.lot_sqft ? `$${(value / s.lot_sqft).toFixed(2)}` : "—"}</b><small>{s.lot_sqft ? `${num(s.lot_sqft)} sq ft of land` : "lot size not known"}</small></div>
          <div className="a2-fg"><span className="a2-lab">Per home allowed</span><b>{value && homes ? usd(value / homes) : "—"}</b><small>{homes ? `${homes} home${homes === 1 ? "" : "s"} may be built` : "homes allowed not known"}</small></div>
          <div className="a2-fg" style={value && paid ? ({ "--c": value < paid ? "var(--a2-red)" : "var(--accent)" } as React.CSSProperties) : undefined}><span className="a2-lab">Bought for</span><b>{usd(paid)}</b><small>{paid ? `${month(L.purchase_date || lastSale.date) || "date not on record"}${value ? ` · worth ${value < paid ? usd(paid - value) + " less" : usd(value - paid) + " more"} today` : ""}` : "none on record"}</small></div>
          <div className="a2-fg" style={value && L.spent_to_date && value < L.spent_to_date ? ({ "--c": "var(--a2-red)" } as React.CSSProperties) : undefined}><span className="a2-lab">Spent to date</span><b>{usd(L.spent_to_date)}</b><small>{L.spent_to_date ? "purchase, taxes, surveys, upkeep" : "not on the file"}</small></div>
        </div>
      ) : asIs ? (
        <div className="a2-card a2-sf">
          <div className="a2-fg" style={{ "--c": "var(--asis-ink)" } as React.CSSProperties}><span className="a2-lab">Condition today</span><b>{s.condition_current || doc.as_is?.condition || "—"}</b><small>{s.condition_current ? "stated on the file" : "not stated; C4 assumed"}</small></div>
          <div className="a2-fg" style={apart >= 2 ? ({ "--c": "var(--a2-amber)" } as React.CSSProperties) : undefined}><span className="a2-lab">HouseCanary grade</span><b>{hc || "—"}</b><small>{apart >= 2 ? `${apart} grades from the file: needs photos` : "a second opinion"}</small></div>
          <div className="a2-fg"><span className="a2-lab">Last sale</span><b>{usd(lastSale.price)}</b><small>{lastSale.price ? month(lastSale.date) || "date not on record" : "none on record"}</small></div>
          <div className="a2-fg"><span className="a2-lab">Typical home, this ZIP</span><b>{usd(doc.market?.zhvi?.value)}</b><small>home value index</small></div>
        </div>
      ) : (
        <div className="a2-card a2-sf">
          <div className="a2-fg" style={{ "--c": "var(--asis-ink)" } as React.CSSProperties}><span className="a2-tag asis sm">As-is value</span><b style={{ color: "var(--asis-ink)", marginTop: 4 }}><Count n={asIsV} /></b><small>as it stands today{an?.as_is_low && an?.as_is_high ? ` · ${usd(an.as_is_low)} – ${usd(an.as_is_high)}` : ""}</small></div>
          <div className="a2-fg" style={{ "--c": "var(--a2-red)" } as React.CSSProperties}><span className="a2-lab">The work adds</span><b><Count n={value && asIsV ? value - asIsV : null} /></b><small>it costs {usd(uw?.rehab_total)}</small></div>
          <div className="a2-fg" style={{ "--c": "var(--a2-amber)" } as React.CSSProperties}><span className="a2-lab">Most we should pay</span><b><Count n={uw?.mao.recommended} /></b><small>{asIsV && uw ? `${usd(asIsV - uw.mao.recommended)} under the as-is value` : `${num(uw?.mao.rule_pct, 0)}% rule and the profit target`}</small></div>
          <div className="a2-fg" style={{ "--c": "var(--accent)" } as React.CSSProperties}><span className="a2-lab">Profit at that price</span><b><Count n={uw?.deal.profit} /></b><small>{uw?.deal.profit_pct_of_arv ?? "—"}% of the sale</small></div>
        </div>
      )}
    </div>
  );
}

/* ------------------------------------------------------------------ the tabs */
export function TabsBar({ tab, setTab, tabs, arv, asIs, className }: { tab: string; setTab: (t: string) => void; tabs: { key: string; label: string; count?: number | null }[]; arv?: number | null; asIs?: number | null; className?: string }) {
  const ref = React.useRef<HTMLDivElement>(null);
  const [stuck, setStuck] = React.useState(false);
  React.useEffect(() => {
    const el = ref.current?.previousElementSibling;
    if (!el) return;
    const io = new IntersectionObserver(([e]) => setStuck(!e.isIntersecting), { threshold: 0 });
    io.observe(el);
    return () => io.disconnect();
  }, []);
  return (
    <div className={`a2-tabs ${className || ""}`} ref={ref}>
      {tabs.map((t) => <button key={t.key} className={t.key === tab ? "on" : ""} onClick={() => setTab(t.key)}>{t.label}{t.count != null ? <span className="a2-cnt">{t.count}</span> : null}</button>)}
      {stuck && (arv || asIs) ? <span className="a2-mini">{arv ? <>After repair <b style={{ color: "var(--arv-ink)" }}>{usd(arv)}</b></> : null}{asIs ? <>As-is <b style={{ color: "var(--asis-ink)" }}>{usd(asIs)}</b></> : null}</span> : null}
    </div>
  );
}

/* ------------------------------------------------------------------ where the money goes */
export function Money({ doc, value }: { doc: AnalysisDoc; value: number }) {
  const uw = doc.underwriting, an = doc.analysis;
  const [on, setOn] = React.useState(false);
  React.useEffect(() => { const t = setTimeout(() => setOn(true), 60); return () => clearTimeout(t); }, []);
  if (!uw) return null;
  const pay = uw.deal.purchase_price, work = uw.rehab_total, profit = uw.deal.profit, other = Math.max(0, uw.deal.total_project_cost - pay - work);
  const parts: [string, number, string][] = [["Buy the house", pay, "var(--a2-blue)"], ["Do the work", work, "var(--a2-red)"], ["Loan, taxes, selling costs", other, "var(--fg-faint)"], ["Profit", Math.max(0, profit), "var(--a2-green2)"]];
  const adds = an?.as_is_opinion ? value - an.as_is_opinion : null, back = adds != null && work ? Math.round((adds / work) * 100) : null;
  return (
    <section className="a2-sect a2-rv">
      <h2 className="a2-h2">Where the money goes</h2><p className="a2-sub">When the house sells for the after repair value, this is how that money is shared out.</p>
      <div className="a2-money">
        <div>
          <div className="a2-stack">{parts.map(([k, v, c]) => <i key={k} title={`${k} ${usd(v)}`} style={{ width: on ? `${(v / value) * 100}%` : 0, background: c }} />)}</div>
          <div className="a2-legend">{parts.map(([k, v, c]) => <div key={k}><span><i className="a2-sw" style={{ background: c }} />{k}</span><b>{usd(v)}</b><span>{Math.round((v / value) * 100)}% of the sale</span></div>)}</div>
          <div className={`a2-call ${profit < 0 ? "red" : ""}`}>Sell at {usd(value)}, pay {usd(pay)} for the house, and {profit < 0 ? `the deal loses ${usd(-profit)}` : `${usd(profit)} is left as profit`}.</div>
        </div>
        {adds != null && back != null ? (
          <div>
            <div className="a2-vs">
              <div><span>The work costs</span><span className="b"><i style={{ width: on ? "100%" : 0, background: "var(--a2-red)" }} /></span><span className="v">{usd(work)}</span></div>
              <div><span>The work adds</span><span className="b"><i style={{ width: on ? `${Math.max(0, Math.min(100, back))}%` : 0, background: "var(--a2-green2)" }} /></span><span className="v">{usd(adds)}</span></div>
            </div>
            {back < 100
              ? <><div className="a2-call red">Every $1 spent on the work brings back only {back} cents. The work alone loses {usd(work - adds)}.</div><div className="a2-call amber">So this deal makes money only if the house is bought at {usd(uw.mao.recommended)} or less.</div></>
              : <div className="a2-call">Every $1 spent on the work brings back ${(back / 100).toFixed(2)}. The work pays for itself.</div>}
          </div>
        ) : null}
      </div>
    </section>
  );
}

/* ------------------------------------------------------------------ what if we do more work */
type Up = NonNullable<AnalysisDoc["what_if"]>["upgrades"][number] & { mid: number; tone: [string, string] };
const toneOf = (u: { adds_high: number; back_pct?: number | null }): [string, string] =>
  u.adds_high <= 0 ? ["Adds nothing", "var(--fg-faint)"] : (u.back_pct ?? 0) >= 90 ? ["Worth it", "var(--accent)"] : (u.back_pct ?? 0) >= 50 ? ["Loses a little", "var(--a2-amber)"] : ["Not worth it", "var(--a2-red)"];
const iso = (x: number, y: number, z: number): [number, number] => { const s = 22; return [208 + (x - y) * 0.866 * s, 128 + (x + y) * 0.5 * s - z * s]; };
const pts = (p: [number, number, number][]) => p.map((q) => iso(q[0], q[1], q[2]).map((n) => n.toFixed(1)).join(",")).join(" ");
function Box({ at, size, fill, ghost, k }: { at: [number, number, number]; size: [number, number, number]; fill: [string, string, string]; ghost?: boolean; k: string }) {
  const [x, y, z] = at, [w, d, h] = size;
  const a = ghost ? { fillOpacity: 0, stroke: "var(--line-strong)", strokeWidth: 1.2, strokeDasharray: "4 3" } : { stroke: "var(--bg-elev)", strokeWidth: 1, strokeLinejoin: "round" as const };
  return (
    <g key={k}>
      <polygon points={pts([[x, y, z + h], [x + w, y, z + h], [x + w, y + d, z + h], [x, y + d, z + h]])} fill={fill[0]} {...a} />
      <polygon points={pts([[x, y + d, z], [x + w, y + d, z], [x + w, y + d, z + h], [x, y + d, z + h]])} fill={fill[1]} {...a} />
      <polygon points={pts([[x + w, y, z], [x + w, y + d, z], [x + w, y + d, z + h], [x + w, y, z + h]])} fill={fill[2]} {...a} />
    </g>
  );
}
function Flag({ at, text, color, dy = 0 }: { at: [number, number, number]; text: string; color: string; dy?: number }) {
  const q = iso(at[0], at[1], at[2]), p = [q[0], q[1] + dy], w = text.length * 6.4 + 16;
  return <g className="a2-pop"><rect x={p[0] - w / 2} y={p[1] - 11} width={w} height={21} rx={10.5} fill={color} /><text x={p[0]} y={p[1] + 4} textAnchor="middle" style={{ fill: "#fff", fontWeight: 700, fontSize: 11.5 }}>{text}</text></g>;
}

export function WhatIf({ doc, picked, setPicked }: { doc: AnalysisDoc; picked: string[]; setPicked: (k: string[]) => void }) {
  const w = doc.what_if;
  if (!w || !w.upgrades.length) return null;
  const ups: Up[] = w.upgrades.map((u) => ({ ...u, mid: (u.adds_low + u.adds_high) / 2, tone: toneOf(u) }));
  const on = (k: string) => ups.find((u) => u.key === k && picked.includes(k)) || null;
  const chosen = ups.filter((u) => picked.includes(u.key));
  const add = chosen.reduce((t, u) => t + u.mid, 0), cost = chosen.reduce((t, u) => t + (u.cost || 0), 0);
  const room = w.room ?? Infinity, capped = add > room, extra = Math.min(add, room);
  const wall: [string, string, string] = on("one_step_better_finish") ? ["#fff7e3", "#f3dfae", "#e6cc8f"] : ["#f7f3ea", "#e9e1d0", "#d9cfba"];
  const paint = (u: Up): [string, string, string] => [u.tone[1], u.tone[1], u.tone[1]];
  const base = on("finish_the_basement"), ext = on("add_300_sqft_above_grade"), gar = on("one_more_garage_space"), fin = on("one_step_better_finish"), hb = on("one_more_half_bath"), fb = on("one_more_full_bath"), bed = on("one_more_bedroom");
  const tag = (u: Up) => (u.adds_high <= 0 ? "$0" : u.adds_low === u.adds_high ? signed(u.adds_low) : `up to ${signed(u.adds_high)}`);
  const toggle = (k: string) => setPicked(picked.includes(k) ? picked.filter((x) => x !== k) : [...picked, k]);
  return (
    <section className="a2-sect a2-rv">
      <h2 className="a2-h2">What if we do more work?</h2>
      <p className="a2-sub">Switch an upgrade on. The house shows what gets built, and the value shows what buyers here would really pay for it. Some upgrades add nothing.</p>
      <div className="a2-wi">
        <div className="a2-stage">
          <svg viewBox="0 0 430 300" role="img" aria-label="The house, with each upgrade shown where it would be built">
            <polygon points={pts([[-3.6, -1.6, 0], [9.4, -1.6, 0], [9.4, 5.6, 0], [-3.6, 5.6, 0]])} fill="var(--accent-soft)" />
            <Box k="b" at={[0, 0, -1.25]} size={[6, 4, 1.2]} fill={base ? paint(base) : ["#c9d3d0", "#b4c0bc", "#a3b0ac"]} />
            <Box k="g" at={[-2.3, 1, 0]} size={[2.3, 3, 1.15]} fill={gar ? paint(gar) : ["#fff", "#fff", "#fff"]} ghost={!gar} />
            <Box k="f1" at={[0, 0, 0]} size={[6, 4, 1.3]} fill={wall} /><Box k="f2" at={[0, 0, 1.3]} size={[6, 4, 1.3]} fill={wall} />
            {[[0.7, 0.35], [2.6, 0.35], [4.5, 0.35], [0.7, 1.65], [2.6, 1.65], [4.5, 1.65]].map((q, i) => <polygon key={i} points={pts([[q[0], 4, q[1]], [q[0] + 0.9, 4, q[1]], [q[0] + 0.9, 4, q[1] + 0.6], [q[0], 4, q[1] + 0.6]])} fill="#8fb8e8" stroke="var(--bg-elev)" />)}
            <polygon points={pts([[2.3, 4, 0], [3.2, 4, 0], [3.2, 4, 0.9], [2.3, 4, 0.9]])} fill="#8a5a3c" stroke="var(--bg-elev)" />
            <polygon points={pts([[6, 0, 2.6], [6, 4, 2.6], [6, 2, 3.9]])} fill={wall[2]} stroke="var(--bg-elev)" />
            <polygon points={pts([[0, 4, 2.6], [6, 4, 2.6], [6, 2, 3.9], [0, 2, 3.9]])} fill="#56707f" stroke="var(--bg-elev)" />
            <polygon points={pts([[0, 0, 2.6], [6, 0, 2.6], [6, 2, 3.9], [0, 2, 3.9]])} fill="#465c69" stroke="var(--bg-elev)" />
            <Box k="e" at={[6, 0.5, 0]} size={[2.2, 3, 1.3]} fill={ext ? paint(ext) : ["#fff", "#fff", "#fff"]} ghost={!ext} />
            {base ? <Flag at={[3, 5.4, -0.7]} text={tag(base)} color={base.tone[1]} /> : null}
            {ext ? <Flag at={[8.6, 2, 1.9]} text={tag(ext)} color={ext.tone[1]} /> : null}
            {gar ? <Flag at={[-2.4, 2.5, 1.9]} text={tag(gar)} color={gar.tone[1]} /> : null}
            {fin ? <Flag at={[3, 2, 4.6]} text={`New finish ${tag(fin)}`} color={fin.tone[1]} /> : null}
            {hb ? <Flag at={[1.1, 4.4, 0.75]} text={`Half bath ${tag(hb)}`} color={hb.tone[1]} /> : null}
            {fb ? <Flag at={[4.9, 4.4, 2.05]} text={`Bath ${tag(fb)}`} color={fb.tone[1]} /> : null}
            {bed ? <Flag at={[1.4, 4.4, 2.05]} text={`Bedroom ${tag(bed)}`} color={bed.tone[1]} /> : null}
          </svg>
          <div className="a2-now"><span>Value with these upgrades</span><b><Count n={w.value + extra} /></b></div>
          {w.ceiling ? <div className="a2-ceil"><div className="b"><i style={{ width: `${room > 0 && isFinite(room) ? Math.min(100, (extra / room) * 100) : 100}%` }} /></div><small><span>The plan {usd(w.value)}</span><span>Ceiling {usd(w.ceiling)}</span></small></div> : null}
          {!chosen.length ? <div className="a2-call">Switch an upgrade on to see what it does.</div>
            : capped ? <div className="a2-call amber">Hit the ceiling. On paper these add {usd(add)}, but nothing like this house has sold above {usd(w.ceiling)} here. You would spend {usd(cost)} to gain {usd(extra)}.</div>
            : <div className={`a2-call ${extra - cost >= 0 ? "" : "red"}`}>Spend {usd(cost)} more, gain {usd(extra)}: {extra - cost >= 0 ? `${usd(extra - cost)} ahead` : `${usd(cost - extra)} lost`}.</div>}
        </div>
        <div className="a2-ups">
          {ups.map((u) => (
            <button key={u.key} className={`a2-up ${picked.includes(u.key) ? "on" : ""}`} style={{ "--c": u.tone[1] } as React.CSSProperties} onClick={() => toggle(u.key)}>
              <div className="h"><span className="a2-tog" /><span className="nm">{u.label}</span><span className="ver">{u.tone[0]}</span></div>
              <div className="nums">
                <div><b style={u.adds_high <= 0 ? { color: "var(--fg-faint)" } : undefined}>{u.adds_high <= 0 ? "$0" : u.adds_low === u.adds_high ? usd(u.adds_low) : `${u.adds_low ? kk(u.adds_low) : "$0"}–${kk(u.adds_high)}`}</b><span>adds</span></div>
                <div><b>{u.cost ? usd(u.cost) : "—"}</b><span>costs, about</span></div>
                <div><b>{u.back_pct != null ? `${u.back_pct}%` : "—"}</b><span>back</span></div>
              </div>
              <div className="a2-back"><i style={{ width: `${Math.min(100, u.back_pct ?? 0)}%` }} /></div>
              <p>{u.why}</p>
            </button>
          ))}
        </div>
      </div>
    </section>
  );
}
/* An as-is file has no work to add. Its "what if" is about the house itself: what it is worth in another condition,
   and what each open point would do to the number if it turns out true. The figures are the AI's own for this house. */
const COND_WORD: Record<string, string> = { C1: "New", C2: "Fully renovated", C3: "Well kept", C4: "Dated but working", C5: "Needs repairs", C6: "Major damage" };
const COND_WALL: Record<string, [string, string, string]> = { C1: ["#fffaf0", "#f4ead6", "#e9dcc0"], C2: ["#fbf6ea", "#eee4d0", "#e0d4ba"], C3: ["#f7f3ea", "#e9e1d0", "#d9cfba"], C4: ["#ece8df", "#d9d3c5", "#c6bfae"], C5: ["#dedbd4", "#c7c3b9", "#b1ada3"], C6: ["#cbc9c4", "#b0ada7", "#98958f"] };
const SPOT: Record<string, { at: [number, number, number]; word: string }> = { size: { at: [3, 5.4, -0.7], word: "Size" }, work: { at: [7.4, 2, 2.3], word: "Work" }, bath: { at: [4.9, 4.4, 2.05], word: "Baths" }, bed: { at: [1.4, 4.4, 2.05], word: "Bedrooms" }, sale: { at: [-1.4, 4.9, 1.6], word: "Sale" }, other: { at: [8.2, 4.6, 0.5], word: "" } };
const spotOf = (factor: string): string => {
  const t = factor.toLowerCase();
  return /bath/.test(t) ? "bath" : /bed/.test(t) ? "bed" : /sq ?ft|square|area|size|above.grade|below.grade|basement/.test(t) ? "size"
    : /roof|boiler|wiring|electric|plumb|hvac|furnace|rehab|renovat|cosmetic|repair|permit|condition|inspection|updat|kitchen|foundation|system/.test(t) ? "work"
    : /listing|contract|offer|market|days|buyer|sale|sell|sold|price|asking|rate|apprais/.test(t) ? "sale" : "other";
};
export function WhatIfAsIs({ doc, picked, setPicked }: { doc: AnalysisDoc; picked: string[]; setPicked: (k: string[]) => void }) {
  const an = doc.analysis, s = doc.subject;
  if (isLand(doc)) return <WhatIfLand doc={doc} picked={picked} setPicked={setPicked} />;
  const base = an?.as_is_opinion, now = s.condition_current || doc.as_is?.condition || null;
  const drivers = (an?.value_drivers || []).map((d, i) => ({ ...d, key: `d${i}` })).filter((d) => d.impact_usd);
  const conds = an?.if_condition || [];
  if (!base || (!drivers.length && !conds.length)) return null;
  const chosenCond = conds.find((c) => picked.includes(c.condition)) || null;
  const cond = chosenCond?.condition || now || "C4";
  const start = chosenCond ? (chosenCond.value_low + chosenCond.value_high) / 2 : base;
  const on = drivers.filter((d) => picked.includes(d.key));
  const total = start + on.reduce((t, d) => t + d.impact_usd, 0);
  const wall = COND_WALL[cond] || COND_WALL.C4;
  // The house is drawn in the condition chosen, and each point switched on shows on the part of the house it is about.
  const rank = Number(cond[1]) || 4;
  const placed = on.map((d) => ({ ...d, spot: spotOf(d.factor) }));
  const flags = placed.map((d, i) => ({ d, n: placed.slice(0, i).filter((x) => x.spot === d.spot).length }));
  const toneAt = (sp: string): string | null => { const t = placed.filter((d) => d.spot === sp).reduce((a, d) => a + d.impact_usd, 0); return t > 0 ? "var(--accent)" : t < 0 ? "var(--a2-red)" : null; };
  const tSize = toneAt("size"), tWork = toneAt("work"), tBath = toneAt("bath"), tBed = toneAt("bed"), tSale = toneAt("sale");
  const boarded = rank >= 6 ? [0, 1, 3, 5] : rank === 5 ? [1, 5] : [];
  const glass = rank <= 2 ? "#9cc7f5" : rank >= 5 ? "#7f8c93" : "#8fb8e8";
  const roof = rank >= 5 ? ["#6b7478", "#596165"] : rank === 4 ? ["#5e6c74", "#4e5a61"] : ["#56707f", "#465c69"];
  const line3 = (a: [number, number, number], b: [number, number, number]) => { const p = iso(a[0], a[1], a[2]), q = iso(b[0], b[1], b[2]); return { x1: p[0], y1: p[1], x2: q[0], y2: q[1] }; };
  const pickCond = (c: string | null) => setPicked([...picked.filter((k) => !/^C[1-6]$/.test(k)), ...(c ? [c] : [])]);
  const toggle = (k: string) => setPicked(picked.includes(k) ? picked.filter((x) => x !== k) : [...picked, k]);
  const grades = [...conds.map((c) => ({ c: c.condition, v: (c.value_low + c.value_high) / 2, lo: c.value_low, hi: c.value_high, why: c.why, me: false })), ...(now ? [{ c: now, v: base, lo: an?.as_is_low || base, hi: an?.as_is_high || base, why: "The condition the file states: the value above.", me: true }] : [])].sort((a, b) => a.c.localeCompare(b.c));
  return (
    <section className="a2-sect a2-rv">
      <h2 className="a2-h2">What if the house is not as the file says?</h2>
      <p className="a2-sub">An as-is value stands on what the file states. Choose another condition, or switch a point on: the house shows it, and the value shows what it would be worth. Every figure is the AI&apos;s own for this house.</p>
      <div className="a2-wi">
        <div className="a2-stage">
          <svg viewBox="0 0 430 300" role="img" aria-label="The house, drawn in the condition chosen, with each point shown on the part it is about">
            <polygon className="fx" points={pts([[-3.6, -1.6, 0], [9.4, -1.6, 0], [9.4, 5.6, 0], [-3.6, 5.6, 0]])} style={{ fill: rank >= 5 ? "color-mix(in srgb, var(--a2-amber) 16%, var(--bg-elev))" : "var(--accent-soft)" }} />
            {[[-2.6, 2.6], [-3.0, 3.8], [8.0, 0.6], [8.8, 2.4]].map((q, i) => { const p = iso(q[0], q[1], 0); return <ellipse key={i} className="fx" cx={p[0]} cy={p[1] - 5} rx={9.5} ry={7} style={{ fill: rank >= 5 ? "#a39a78" : rank === 4 ? "#7fa58d" : "#5f9e7a", opacity: (rank >= 6 && i % 2) || (rank === 5 && i === 2) ? 0 : 1 }} />; })}
            <Box k="b" at={[0, 0, -1.25]} size={[6, 4, 1.2]} fill={tSize ? [tSize, tSize, tSize] : ["#c9d3d0", "#b4c0bc", "#a3b0ac"]} />
            <Box k="f1" at={[0, 0, 0]} size={[6, 4, 1.3]} fill={wall} /><Box k="f2" at={[0, 0, 1.3]} size={[6, 4, 1.3]} fill={wall} />
            {[[[1.9, 1.2], [2.05, 0.95], [1.93, 0.7], [2.08, 0.42]], [[4.1, 2.45], [4.0, 2.2], [4.14, 1.98]], [[5.5, 1.1], [5.38, 0.8], [5.5, 0.55]]].map((c, i) => (
              <polyline key={i} className="fx" points={pts(c.map((q) => [q[0], 4, q[1]] as [number, number, number]))} fill="none" stroke="#5d5144" strokeWidth={1.1} style={{ opacity: rank >= 6 || (rank === 5 && i < 2) ? 0.9 : 0 }} />
            ))}
            {[[0.7, 0.35], [2.6, 0.35], [4.5, 0.35], [0.7, 1.65], [2.6, 1.65], [4.5, 1.65]].map((q, i) => (
              <polygon key={i} points={pts([[q[0], 4, q[1]], [q[0] + 0.9, 4, q[1]], [q[0] + 0.9, 4, q[1] + 0.6], [q[0], 4, q[1] + 0.6]])} fill={(i === 5 && tBath) || (i === 3 && tBed) || (boarded.includes(i) ? "#a08462" : glass)} stroke="var(--bg-elev)" />
            ))}
            <polygon points={pts([[2.3, 4, 0], [3.2, 4, 0], [3.2, 4, 0.9], [2.3, 4, 0.9]])} fill={rank >= 6 ? "#7a6a58" : "#8a5a3c"} stroke="var(--bg-elev)" />
            <polygon points={pts([[6, 0, 2.6], [6, 4, 2.6], [6, 2, 3.9]])} fill={wall[2]} stroke="var(--bg-elev)" />
            <polygon points={pts([[0, 4, 2.6], [6, 4, 2.6], [6, 2, 3.9], [0, 2, 3.9]])} fill={tWork || roof[0]} stroke="var(--bg-elev)" />
            <polygon points={pts([[0, 0, 2.6], [6, 0, 2.6], [6, 2, 3.9], [0, 2, 3.9]])} fill={tWork || roof[1]} stroke="var(--bg-elev)" />
            {/* worn roof: shingles missing at C5, a hole at C6 */}
            <polygon className="fx" points={pts([[1, 3.6, 2.86], [1.9, 3.6, 2.86], [1.9, 3.0, 3.25], [1, 3.0, 3.25]])} fill="#3b4448" style={{ opacity: rank >= 5 ? 0.85 : 0 }} />
            <polygon className="fx" points={pts([[3.8, 3.2, 3.12], [4.5, 3.2, 3.12], [4.5, 2.6, 3.51], [3.8, 2.6, 3.51]])} fill="#3b4448" style={{ opacity: rank >= 5 ? 0.85 : 0 }} />
            <polygon className="fx" points={pts([[2.6, 3.75, 2.76], [3.4, 3.75, 2.76], [3.4, 3.25, 3.09], [2.6, 3.25, 3.09]])} fill="#1f2528" style={{ opacity: rank >= 6 ? 0.95 : 0 }} />
            {tSale ? (
              <g className="a2-pop">
                <line {...line3([-1.4, 4.9, 0], [-1.4, 4.9, 1.1])} stroke="#6b5d4d" strokeWidth={2} />
                <polygon points={pts([[-2.0, 4.9, 0.6], [-0.8, 4.9, 0.6], [-0.8, 4.9, 1.1], [-2.0, 4.9, 1.1]])} fill={tSale} stroke="var(--bg-elev)" />
                <line {...line3([-1.8, 4.9, 0.85], [-1.0, 4.9, 0.85])} stroke="#fff" strokeWidth={1.5} strokeOpacity={0.85} />
              </g>
            ) : null}
            <Flag key={cond} at={[3, 2, 4.75]} text={`${cond} · ${COND_WORD[cond] || ""}`} color={cond === now ? "#1d3f9a" : cond < (now || "C4") ? "#1f6f5f" : "#c8492f"} />
            {flags.map(({ d, n }) => <Flag key={d.key} at={SPOT[d.spot].at} dy={n * 23} text={`${SPOT[d.spot].word || d.factor.split(/\s+/)[0]} ${signed(d.impact_usd)}`} color={d.impact_usd > 0 ? "var(--accent)" : "var(--a2-red)"} />)}
          </svg>
          <div className="a2-now"><span>{chosenCond || on.length ? "Value if so" : "As-is value"}</span><b style={{ color: "var(--asis-ink)" }}><Count n={total} /></b></div>
          {!chosenCond && !on.length ? <div className="a2-call" style={{ marginTop: 8 }}>Choose a condition or switch a point on.</div>
            : <div className={`a2-call ${total < base ? "red" : ""}`} style={{ marginTop: 8 }}>{total === base ? "The same value." : `${usd(Math.abs(total - base))} ${total < base ? "less" : "more"} than the ${usd(base)} on the file.`}{chosenCond && on.length ? " A point about condition may already be counted in the condition chosen." : ""}</div>}
        </div>
        <div>
          {grades.length > 1 ? (
            <>
              <div className="a2-lab">If the condition is</div>
              <div className="a2-ups" style={{ gridTemplateColumns: `repeat(${Math.min(grades.length, 5)}, minmax(0, 1fr))`, marginTop: 6 }}>
                {grades.map((g) => { const sel = g.me ? !chosenCond : chosenCond?.condition === g.c, tone = g.me ? "var(--asis-ink)" : g.v > base ? "var(--accent)" : "var(--a2-red)"; return (
                  <button key={g.c} className={`a2-up ${sel ? "on" : ""}`} style={{ "--c": tone } as React.CSSProperties} onClick={() => pickCond(g.me ? null : g.c)} title={g.why}>
                    <div className="nm">{g.c}<span style={{ fontWeight: 400, color: "var(--fg-muted)" }}> · {COND_WORD[g.c]}</span></div>
                    <div className="nums" style={{ gridTemplateColumns: "minmax(0, 1fr)", marginTop: 6 }}><div><b>{usd(g.v)}</b><span>{g.me ? "on the file" : `${signed(g.v - base)}`}</span></div></div>
                  </button>
                ); })}
              </div>
              {chosenCond ? <div className="a2-say" style={{ marginTop: 10 }}><small>Why {usd(start)} at {chosenCond.condition}</small>{chosenCond.why}</div> : null}
            </>
          ) : <div className="a2-why">The value at other conditions shows here after this file&apos;s next review.</div>}
          {drivers.length ? (
            <>
              <div className="a2-lab" style={{ marginTop: 16 }}>What would move the number</div>
              <div className="a2-ups" style={{ marginTop: 6 }}>
                {drivers.map((d) => (
                  <button key={d.key} className={`a2-up ${picked.includes(d.key) ? "on" : ""}`} style={{ "--c": d.impact_usd > 0 ? "var(--accent)" : "var(--a2-red)" } as React.CSSProperties} onClick={() => toggle(d.key)}>
                    <div className="h"><span className="a2-tog" /><span className="nm">{d.factor}</span><span className="ver">{d.impact_usd > 0 ? "Raises the value" : "Lowers the value"}</span></div>
                    <div className="nums" style={{ gridTemplateColumns: "minmax(0, 1fr)" }}><div><b style={{ color: d.impact_usd > 0 ? "var(--arv-ink)" : "var(--a2-red)" }}>{signed(d.impact_usd)}</b></div></div>
                    <p>{d.why}</p>
                  </button>
                ))}
              </div>
            </>
          ) : null}
        </div>
      </div>
    </section>
  );
}
/* A land file: the lot drawn with the homes it may hold, and a switch for each open point the AI named (2026-12-23). */
export function WhatIfLand({ doc, picked, setPicked }: { doc: AnalysisDoc; picked: string[]; setPicked: (k: string[]) => void }) {
  const an = doc.analysis, s = doc.subject, base = an?.as_is_opinion;
  const drivers = (an?.value_drivers || []).map((d, i) => ({ ...d, key: `d${i}` })).filter((d) => d.impact_usd);
  if (!base || !drivers.length) return null;
  const on = drivers.filter((d) => picked.includes(d.key));
  const total = base + on.reduce((t, d) => t + d.impact_usd, 0);
  const homes = Math.max(0, Math.min(6, Math.round(Number(doc.land?.homes_allowed ?? an?.homes_allowed ?? 0))));
  const toggle = (k: string) => setPicked(picked.includes(k) ? picked.filter((x) => x !== k) : [...picked, k]);
  const w = homes ? Math.min(2.6, 9.6 / homes - 0.5) : 0, gap = homes ? (10.4 - homes * w) / (homes + 1) : 0;
  const tone = total < base ? "var(--a2-red)" : total > base ? "var(--accent)" : "var(--line-strong)";
  return (
    <section className="a2-sect a2-rv">
      <h2 className="a2-h2">What if the land is not as the file says?</h2>
      <p className="a2-sub">A land value stands on what may be built and on what the file states. Switch a point on to see what the land would be worth if it is so. Every figure is the AI&apos;s own for this land.</p>
      <div className="a2-wi">
        <div className="a2-stage">
          <svg viewBox="0 0 430 300" role="img" aria-label="The lot, with the homes it may hold drawn in outline">
            <polygon className="fx" points={pts([[-3.6, -1.6, 0], [9.4, -1.6, 0], [9.4, 5.6, 0], [-3.6, 5.6, 0]])} style={{ fill: "var(--accent-soft)" }} />
            <polygon points={pts([[-3.0, -1.0, 0], [8.8, -1.0, 0], [8.8, 5.0, 0], [-3.0, 5.0, 0]])} fill="none" stroke={tone} strokeWidth={1.6} strokeDasharray="6 4" className="fx" />
            {Array.from({ length: homes }).map((_, i) => <Box key={i} k={`h${i}`} ghost at={[-2.8 + gap + i * (w + gap), 0.6, 0]} size={[w, 2.6, 1.5]} fill={["transparent", "transparent", "transparent"]} />)}
            {[[-2.4, 4.3], [-0.6, 4.5], [1.4, 4.2], [3.6, 4.5], [5.6, 4.3], [7.6, 4.5], [8.2, -0.4], [-2.5, -0.5]].map((q, i) => { const p = iso(q[0], q[1], 0); return <g key={i}><ellipse cx={p[0]} cy={p[1] - 9} rx={8.5} ry={10} fill={i % 2 ? "#5f9e7a" : "#7fa58d"} /><line x1={p[0]} x2={p[0]} y1={p[1] - 2} y2={p[1] + 4} stroke="#6b5d4d" strokeWidth={2} /></g>; })}
            <Flag at={[3, 2, 3.4]} text={`${s.lot_sqft ? num(s.lot_sqft) + " sq ft" : "The lot"}${homes ? ` · ${homes} home${homes === 1 ? "" : "s"} allowed` : ""}`} color="#1d3f9a" />
            {on.map((d, i) => <Flag key={d.key} at={[3, 2, 2.2]} dy={i * 23} text={`${d.factor.length > 30 ? d.factor.slice(0, 28) + "…" : d.factor} ${signed(d.impact_usd)}`} color={d.impact_usd > 0 ? "var(--accent)" : "var(--a2-red)"} />)}
          </svg>
          <div className="a2-now"><span>{on.length ? "Value if so" : "As-is value"}</span><b style={{ color: "var(--asis-ink)" }}><Count n={total} /></b></div>
          {!on.length ? <div className="a2-call" style={{ marginTop: 8 }}>Switch a point on.</div>
            : <div className={`a2-call ${total < base ? "red" : ""}`} style={{ marginTop: 8 }}>{total === base ? "The same value." : `${usd(Math.abs(total - base))} ${total < base ? "less" : "more"} than the ${usd(base)} on the file.`}{on.length > 1 ? " The points are simply added up." : ""}</div>}
        </div>
        <div>
          <div className="a2-lab">What would move the number</div>
          <div className="a2-ups" style={{ marginTop: 6 }}>
            {drivers.map((d) => (
              <button key={d.key} className={`a2-up ${picked.includes(d.key) ? "on" : ""}`} style={{ "--c": d.impact_usd > 0 ? "var(--accent)" : "var(--a2-red)" } as React.CSSProperties} onClick={() => toggle(d.key)}>
                <div className="h"><span className="a2-tog" /><span className="nm">{d.factor}</span><span className="ver">{d.impact_usd > 0 ? "Raises the value" : "Lowers the value"}</span></div>
                <div className="nums" style={{ gridTemplateColumns: "minmax(0, 1fr)" }}><div><b style={{ color: d.impact_usd > 0 ? "var(--arv-ink)" : "var(--a2-red)" }}>{signed(d.impact_usd)}</b></div></div>
                <p>{d.why}</p>
              </button>
            ))}
          </div>
        </div>
      </div>
    </section>
  );
}

/* A land file's "All comps" tab: the sold lots with what each says this land is worth, then the lots for sale (2026-12-23). */
export function LandLots({ doc }: { doc: AnalysisDoc }) {
  const grid: Record<string, GridRow> = {};
  (doc.analysis?.grid || []).forEach((r) => { grid[r.comp_id] = r; });
  const rows = (doc.comps || []).filter((c) => c.included !== false);
  const sold = rows.filter((c) => c.price_basis === "closed").sort((a, b) => (grid[b.comp_id]?.weight_pct || 0) - (grid[a.comp_id]?.weight_pct || 0) || (a.distance_mi ?? 9) - (b.distance_mi ?? 9));
  const listed = rows.filter((c) => c.price_basis !== "closed").sort((a, b) => (a.distance_mi ?? 9) - (b.distance_mi ?? 9));
  const th = "text-left font-medium text-muted text-[11px] uppercase tracking-wide px-3 py-2 border-b border-line", td = "px-3 py-2 border-b border-line-soft text-[12.5px] tnum", r = " text-right";
  const per = (p?: number | null, l?: number | null) => (p && l ? `$${(p / l).toFixed(2)}` : "—");
  const u = doc.search_used;
  return (
    <div className="space-y-4">
      <section className="a2-sect">
        <h2 className="a2-h2">Sold lots · {sold.length}</h2>
        <p className="a2-sub">Vacant lots that sold on the open market{u ? ` within ${u.radius_mi} mile${u.radius_mi === 1 ? "" : "s"} in the last ${u.months} months` : ""}. The ones the AI put weight on come first, with what each sale says this land is worth.</p>
        <div className="overflow-x-auto"><table className="w-full border-collapse">
          <thead><tr><th className={th}>Address</th><th className={th}>Sold</th><th className={th + r}>Price</th><th className={th + r}>Lot sq ft</th><th className={th + r}>A sq ft</th><th className={th + r}>Miles</th><th className={th + r}>Counts</th><th className={th + r}>As this land</th><th className={th}>Why</th></tr></thead>
          <tbody>{sold.map((c) => { const g = grid[c.comp_id]; return (
            <tr key={c.comp_id} style={g?.weight_pct ? undefined : { color: "var(--fg-muted)" }}>
              <td className={td} style={{ fontWeight: g?.weight_pct ? 600 : 400 }}>{short(c.address)}</td><td className={td}>{month(c.sale_date)}</td><td className={td + r}>{usd(c.sale_price)}</td><td className={td + r}>{c.lot_sqft ? num(c.lot_sqft) : "—"}</td>
              <td className={td + r}>{per(c.sale_price, c.lot_sqft)}</td><td className={td + r}>{c.distance_mi != null ? c.distance_mi.toFixed(2) : "—"}</td><td className={td + r}>{g?.weight_pct ? `${g.weight_pct}%` : "—"}</td>
              <td className={td + r} style={{ fontWeight: 600, color: g?.weight_pct ? "var(--asis-ink)" : undefined }}>{g?.weight_pct ? usd(g.adjusted_price) : "—"}</td><td className={td} style={{ maxWidth: 380, whiteSpace: "normal", fontSize: 12 }}>{g?.why || "Not used"}</td>
            </tr>
          ); })}</tbody>
        </table></div>
      </section>
      {listed.length ? (
        <section className="a2-sect">
          <h2 className="a2-h2">Lots for sale now · {listed.length}</h2>
          <p className="a2-sub">Asking prices, not sales: a lot standing unsold at a price is a price buyers have refused so far.</p>
          <div className="overflow-x-auto"><table className="w-full border-collapse">
            <thead><tr><th className={th}>Address</th><th className={th + r}>Asking</th><th className={th + r}>Lot sq ft</th><th className={th + r}>A sq ft</th><th className={th + r}>Days for sale</th><th className={th + r}>Miles</th></tr></thead>
            <tbody>{listed.map((c) => (
              <tr key={c.comp_id}><td className={td} style={{ fontWeight: 600 }}>{short(c.address)}</td><td className={td + r}>{usd(c.listing_price ?? c.sale_price)}</td><td className={td + r}>{c.lot_sqft ? num(c.lot_sqft) : "—"}</td><td className={td + r}>{per(c.listing_price ?? c.sale_price, c.lot_sqft)}</td>
                <td className={td + r} style={(c.dom || 0) > 120 ? { color: "var(--a2-red)" } : undefined}>{c.dom ?? "—"}</td><td className={td + r}>{c.distance_mi != null ? c.distance_mi.toFixed(2) : "—"}</td></tr>
            ))}</tbody>
          </table></div>
        </section>
      ) : null}
    </div>
  );
}

/* A land file: what may be built, and the builder's check beside the value from the sold lots (2026-12-23). */
export function LandBasis({ doc }: { doc: AnalysisDoc }) {
  const an = doc.analysis, b = an?.builder_check, L = doc.land || {}, v = an?.as_is_opinion;
  if (!an || !v || (!an.best_use && !b)) return null;
  const rows: [string, number, string][] = b ? [["One new home sells for", b.new_home_price, "var(--a2-blue)"], ["It costs to build and sell", -b.cost_to_build_per_home, "var(--a2-red)"], ["The builder keeps", -b.builder_margin_per_home, "var(--a2-amber)"]] : [];
  const left = b ? b.new_home_price - b.cost_to_build_per_home - b.builder_margin_per_home : 0, far = b && v ? Math.round(((b.land_value - v) / v) * 100) : 0;
  return (
    <section className="a2-sect a2-rv">
      <h2 className="a2-h2">What may be built, and what a builder could pay</h2>
      <p className="a2-sub">Land is worth what can be built on it. The value above comes from the lots that sold. This is the second opinion: the price of a new home here, less the cost to build it.</p>
      <div className="a2-money">
        <div>
          {an.best_use ? <div className="a2-say"><small>What may be built</small>{an.best_use}</div> : null}
          {L.plan ? <div className="a2-say" style={{ "--c": "var(--a2-blue)", marginTop: 10 } as React.CSSProperties}><small>On the file</small>{L.plan}</div> : null}
          {L.site ? <div className="a2-say" style={{ "--c": "var(--a2-amber)", marginTop: 10 } as React.CSSProperties}><small>The site</small>{L.site}</div> : null}
        </div>
        {b ? (
          <div>
            <div className="a2-legend" style={{ gridTemplateColumns: "minmax(0, 1fr)" }}>
              {rows.map(([k, n, c]) => <div key={k} style={{ display: "flex", justifyContent: "space-between", gap: 12 }}><span><i className="a2-sw" style={{ background: c }} />{k}</span><b>{n < 0 ? "−" : ""}{usd(Math.abs(n))}</b></div>)}
              <div style={{ display: "flex", justifyContent: "space-between", gap: 12, borderTop: "1px solid var(--line)", paddingTop: 8 }}><span><i className="a2-sw" style={{ background: "var(--a2-green2)" }} />Left for the land, per home</span><b>{usd(left)}</b></div>
              <div style={{ display: "flex", justifyContent: "space-between", gap: 12 }}><span><i className="a2-sw" style={{ background: "var(--a2-green2)" }} />For {b.homes} home{b.homes === 1 ? "" : "s"}</span><b>{usd(b.land_value)}</b></div>
            </div>
            <div className={`a2-call ${Math.abs(far) > 20 ? "amber" : ""}`}>A builder could pay about {usd(b.land_value)}: {far === 0 ? "the same as" : `${Math.abs(far)}% ${far > 0 ? "above" : "below"}`} the {usd(v)} from the sold lots.</div>
            {b.note ? <div className="a2-why" style={{ marginTop: 8 }}>{b.note}</div> : null}
          </div>
        ) : null}
      </div>
    </section>
  );
}

export const whatIfExtra = (doc: AnalysisDoc, picked: string[]): number => {
  if (isAsIs(doc)) {
    const an = doc.analysis, base = an?.as_is_opinion;
    if (!base) return 0;
    const c = (an?.if_condition || []).find((x) => picked.includes(x.condition));
    const start = c ? (c.value_low + c.value_high) / 2 : base;
    return start - base + (an?.value_drivers || []).reduce((t, d, i) => t + (picked.includes(`d${i}`) ? d.impact_usd : 0), 0);
  }
  const w = doc.what_if;
  if (!w) return 0;
  const add = w.upgrades.filter((u) => picked.includes(u.key)).reduce((t, u) => t + (u.adds_low + u.adds_high) / 2, 0);
  return Math.min(add, w.room ?? Infinity);
};

/* ------------------------------------------------------------------ why this value */
const LAB: [keyof GridRow, string][] = [["time_adjustment", "Market since it sold"], ["above_grade_adjustment", "Size above grade"], ["below_grade_adjustment", "Basement"], ["full_bath_adjustment", "Full baths"],
  ["half_bath_adjustment", "Half baths"], ["condition_adjustment", "Condition"], ["age_adjustment", "Age and systems"], ["other_adjustment", "Lot, garage, location"]];
const LAB_LAND: [keyof GridRow, string][] = [["time_adjustment", "Market since it sold"], ["size_adjustment", "Lot size"], ["zoning_adjustment", "What may be built"], ["location_adjustment", "Location"], ["site_adjustment", "The site"], ["other_adjustment", "Everything else"]];
function Waterfall({ h, land }: { h: Home; land?: boolean }) {
  const steps = (land ? LAB_LAND : LAB).filter(([k]) => Number(h.row[k]) !== 0 && h.row[k] != null);
  let run = h.price;
  const marks = [h.price, ...steps.map(([k]) => (run += Number(h.row[k])))];
  const lo = Math.min(...marks, h.adjusted) - 15000, hi = Math.max(...marks, h.adjusted) + 15000, pc = (v: number) => ((v - lo) / (hi - lo)) * 100;
  const gross = steps.reduce((t, [k]) => t + Math.abs(Number(h.row[k])), 0), pct = Math.round((gross / h.price) * 100);
  run = h.price;
  return (
    <>
      <div className="a2-wf">
        <b>It sold for</b><span className="t"><i style={{ left: `calc(${pc(h.price)}% - 2px)`, width: 4, top: 0, height: 14, background: "var(--a2-blue)" }} /></span><span className="v">{usd(h.price)}</span>
        {steps.map(([k, label]) => { const a = Number(h.row[k]), from = run; run += a; return (
          <React.Fragment key={k}><span>{label}</span><span className="t"><i style={{ left: `${pc(Math.min(from, run))}%`, width: `${Math.max(1, Math.abs(pc(run) - pc(from)))}%`, background: a > 0 ? "var(--a2-green2)" : "var(--a2-red)" }} /></span><span className="v" style={{ color: a > 0 ? "var(--arv-ink)" : "var(--a2-red)" }}>{signed(a)}</span></React.Fragment>
        ); })}
        <b>{land ? "As this land" : "As this house"}</b><span className="t"><i style={{ left: `calc(${pc(h.adjusted)}% - 2px)`, width: 4, top: 0, height: 14, background: "var(--fg)" }} /></span><b className="v">{usd(h.adjusted)}</b>
      </div>
      <div className={`a2-call ${pct > 15 ? "amber" : ""}`}>Changed by {pct}% in all: {land ? (pct > 30 ? "a weaker match, so it counts for less." : "a close match to this land.") : pct > 15 ? "a weaker match, so it counts for less." : "a close match to this house."}</div>
    </>
  );
}

export function WhyValue({ doc, value, low, high, extra, setTab }: { doc: AnalysisDoc; value: number; low?: number | null; high?: number | null; extra: number; setTab: (t: string) => void }) {
  const an = doc.analysis, asIs = isAsIs(doc), land = isLand(doc), G = homesOf(doc);
  const [hot, setHot] = React.useState<string | null>(null);
  if (!G.length) return null;
  const sale = (doc.for_sale?.homes || []).filter((l) => l.asking_price);
  const asIsV = asIs ? null : an?.as_is_opinion, av = value + extra, lo0 = (low ?? value) + extra, hi0 = (high ?? value) + extra;
  const ceil = Math.max(...G.map((g) => g.adjusted));
  const W = 1000, L = 232, R = 28, top = 58, rowH = 40, n = G.length, y0 = top + n * rowH, H = y0 + (sale.length ? 34 : 0) + (asIsV ? 34 : 0) + 44;
  const all = [...G.map((g) => g.price), ...G.map((g) => g.adjusted), ...sale.map((l) => Number(l.asking_price)), lo0, hi0, ceil + 40000, ...(asIsV ? [an?.as_is_low || asIsV] : [])];
  // one step of room on each side, so the figures written beside the outermost dots are not cut off
  const lo = Math.floor(Math.min(...all) / 50000) * 50000 - 50000, hi = Math.ceil(Math.max(...all) / 50000) * 50000 + 50000;
  const x = (v: number) => L + ((v - lo) / (hi - lo)) * (W - L - R);
  const ticks: number[] = []; for (let t = lo + 50000; t <= hi; t += 50000) ticks.push(t);
  const step = ticks.length > 12 ? 2 : 1;
  const y1 = y0 + 24, y2 = y0 + (sale.length ? 58 : 24);
  const open = G.find((g) => g.id === hot) || null;
  const flag = `${extra ? (asIs ? "If so" : "With upgrades") : asIs ? "As-is value" : "Our value"} ${usd(av)}`, fw = flag.length * 6.6 + 24;
  // Where the sold homes were looked for: a row house is searched in the nearest streets first, and a quadrant address keeps to its own side.
  const u = land ? null : doc.search_used, ev = doc.shortlist?.evidence;
  const far = u ? (u.radius_mi === 0.33 ? "a third of a mile" : u.radius_mi === 0.5 ? "half a mile" : `${u.radius_mi} mile${u.radius_mi === 1 ? "" : "s"}`) : "";
  return (
    <section className="a2-sect a2-rv">
      <div className="a2-head"><h2 className="a2-h2">Why this value</h2><button className="a2-lnk" onClick={() => setTab("comps")}>{land ? "Every lot the AI looked at, and the map →" : "Every home the AI looked at, and the map →"}</button></div>
      <p className="a2-sub"><b style={{ color: "var(--fg)", fontWeight: 600 }}>How to read it:</b> each row is one sold {land ? "lot" : "home"}. The hollow dot is what it sold for. The solid dot is what that sale is worth for this {land ? "land" : "house"}. Our value sits where the solid dots gather. Adjusted to this {land ? "land" : "house"} they point to {usd(Math.min(...G.map((g) => g.adjusted)))} to {usd(ceil)}. Click a row or a card to see how.</p>
      {u ? <p className="a2-sub"><b style={{ color: "var(--fg)", fontWeight: 600 }}>Where we looked:</b> homes that sold within {far} in the last {u.months} months.{ev?.nearer_first ? " This is a row house or townhouse, so the nearest streets are searched first and the search goes wider only when too few homes like it sold there." : ""}{ev?.quadrant ? ` Homes in ${ev.quadrant}, the house's own side of the city, come first.` : ""}</p> : null}
      <div className="overflow-x-auto">
        <svg viewBox={`0 0 ${W} ${H}`} width="100%" style={{ minWidth: 720, display: "block" }}>
          {ticks.map((t, i) => <g key={t}><line x1={x(t)} x2={x(t)} y1={top - 8} y2={H - 26} stroke="var(--line-soft)" />{i % step === 0 ? <text x={x(t)} y={H - 10} textAnchor="middle">{kk(t)}</text> : null}</g>)}
          <rect x={x(lo0)} y={top - 8} width={Math.max(0, x(hi0) - x(lo0))} height={n * rowH + 8} fill="var(--accent-soft)" opacity={0.7} />
          <line x1={x(ceil)} x2={x(ceil)} y1={top - 8} y2={y0} stroke="var(--a2-amber)" strokeWidth={1.2} strokeDasharray="4 4" /><text x={x(ceil) + 6} y={top + 2} style={{ fill: "var(--a2-amber)", fontWeight: 600 }}>Ceiling {usd(ceil)}</text>
          <line x1={x(av)} x2={x(av)} y1={top - 14} y2={y0} stroke="var(--accent)" strokeWidth={2} /><rect x={x(av) - fw / 2} y={top - 46} width={fw} height={26} rx={13} fill="#0f4d40" /><text x={x(av)} y={top - 29} textAnchor="middle" style={{ fill: "#fff", fontWeight: 600, fontSize: 12 }}>{flag}</text><path d={`M${x(av) - 5} ${top - 20}h10l-5 6z`} fill="#0f4d40" />
          {G.map((g, i) => {
            const y = top + i * rowH + rowH / 2, on = hot === g.id, a = x(g.price), b = x(g.adjusted), left = Math.min(a, b), right = Math.max(a, b), soldLeft = a <= b;
            const strong = { fill: "var(--fg)", fontWeight: 600 };
            return (
              <g key={g.id} style={{ cursor: "pointer" }} opacity={hot && !on ? 0.35 : 1} onClick={() => setHot(on ? null : g.id)}>
                <rect x={0} y={y - rowH / 2 + 2} width={W} height={rowH - 4} rx={6} fill={on ? "var(--a2-blue-soft)" : "transparent"} />
                {i ? <line x1={0} x2={W} y1={y - rowH / 2} y2={y - rowH / 2} stroke="var(--line-soft)" /> : null}
                <circle cx={10} cy={y - 5} r={9} fill="none" stroke="var(--a2-blue)" /><text x={10} y={y - 1} textAnchor="middle" style={{ fill: "var(--a2-blue)", fontWeight: 600 }}>{i + 1}</text>
                <text x={28} y={y - 2} style={{ fill: "var(--fg)", fontWeight: 600, fontSize: 12.5 }}>{g.address}</text>
                <text x={28} y={y + 13}>sold {month(g.date)}{g.own ? "" : ` · ${(g.mi ?? 0).toFixed(2)} mi`} · counts {g.weight}%</text>
                <line x1={a} x2={b} y1={y} y2={y} stroke="var(--a2-blue)" strokeWidth={2} /><circle cx={a} cy={y} r={4.5} fill="var(--bg-elev)" stroke="var(--a2-blue)" strokeWidth={2} /><circle cx={b} cy={y} r={6} fill="var(--a2-blue)" />
                <text x={left - 10} y={y + 4} textAnchor="end" style={soldLeft ? undefined : strong}>{soldLeft ? `sold ${usd(g.price)}` : usd(g.adjusted)}</text>
                <text x={right + 11} y={y + 4} style={soldLeft ? strong : undefined}>{soldLeft ? usd(g.adjusted) : `sold ${usd(g.price)}`}</text>
              </g>
            );
          })}
          <line x1={0} x2={W} y1={y0} y2={y0} stroke="var(--line)" />
          {sale.length ? <><text x={0} y={y1 - 2} style={{ fill: "var(--fg)", fontWeight: 600, fontSize: 12.5 }}>{land ? "Lots for sale now" : "Homes for sale now"}</text><text x={0} y={y1 + 12}>red: buyers said no · green: a buyer said yes</text>
            {sale.map((l, i) => { const yes = /contract/i.test(String(l.what_the_market_says || "")), X = x(Number(l.asking_price)); return <rect key={i} x={X - 4.5} y={y1 - 6} width={9} height={9} rx={2} fill={yes ? "var(--a2-green2)" : "var(--a2-red)"}><title>{short(l.address)} asks {usd(l.asking_price)}: {l.what_the_market_says}</title></rect>; })}</> : null}
          {asIsV ? <><text x={0} y={y2 + 4} style={{ fill: "var(--fg)", fontWeight: 600, fontSize: 12.5 }}>This house today</text><rect x={x(an?.as_is_low || asIsV)} y={y2 - 5} width={Math.max(0, x(an?.as_is_high || asIsV) - x(an?.as_is_low || asIsV))} height={10} rx={5} fill="var(--a2-blue-soft)" /><circle cx={x(asIsV)} cy={y2} r={6} fill="var(--asis-ink)" stroke="var(--bg-elev)" strokeWidth={2} /><text x={x(an?.as_is_high || asIsV) + 8} y={y2 + 4} style={{ fill: "var(--asis-ink)", fontWeight: 600 }}>{usd(asIsV)} before any work</text></> : null}
        </svg>
      </div>
      {/* Up to six homes stand in one row; more than six are split into two even rows. On a narrower window the row is halved. */}
      <div className="a2-homes" style={{ "--cols": Math.min(n, 10) <= 6 ? Math.max(n, 2) : Math.ceil(Math.min(n, 10) / 2), "--cols-mid": n <= 4 ? Math.max(n, 2) : Math.ceil(Math.min(n, 10) / 2) } as React.CSSProperties}>
        {G.slice(0, 10).map((g, i) => {
          const C = 2 * Math.PI * 20;
          return (
            <button key={g.id} className={`a2-home ${hot === g.id ? "on" : ""}`} onClick={() => setHot(hot === g.id ? null : g.id)}>
              <div className="flex items-center justify-between"><span className="a2-rank">{i + 1}</span>
                <svg width="46" height="46" viewBox="0 0 50 50"><circle cx="25" cy="25" r="20" fill="none" stroke="var(--a2-blue-soft)" strokeWidth="5" /><circle cx="25" cy="25" r="20" fill="none" stroke="var(--a2-blue)" strokeWidth="5" strokeLinecap="round" strokeDasharray={`${((C * g.weight) / 100).toFixed(1)} ${C.toFixed(1)}`} transform="rotate(-90 25 25)" /><text x="25" y="29" textAnchor="middle" style={{ fontWeight: 700, fill: "var(--fg)", fontSize: 11.5 }}>{g.weight}%</text></svg>
              </div>
              <div className="a">{g.address}</div>
              {g.own ? null : <div className="s">{(g.mi ?? 0).toFixed(2)} mi away</div>}
              <div className="s">Sold <b>{month(g.date)}</b></div>
              <div className="p">Sold for {usd(g.price)}<b>{usd(g.adjusted)}</b>{land ? "as this land" : "as this house"}</div>
              {g.resale ? <span className="a2-chip g">Renovated resale</span> : null}
              {land ? (g.lot ? <><span className="a2-chip">{num(g.lot)} sq ft</span><span className="a2-chip">${(g.price / g.lot).toFixed(0)} a sq ft</span></> : null) : g.own ? null : <span className="a2-chip">{g.cond || "Condition not known"}</span>}
              {g.hc && g.cond && g.hc !== g.cond ? <span className="a2-chip a">HouseCanary says {g.hc}</span> : null}
            </button>
          );
        })}
      </div>
      {open ? (
        <div className="a2-det">
          <div><b style={{ fontWeight: 600 }}>{open.address}: from its sale price to its value as this {land ? "land" : "house"}</b><div style={{ height: 10 }} /><Waterfall h={open} land={land} /></div>
          <div>
            {open.picked ? <div className="a2-say"><small>Why the AI chose it</small>{open.picked}</div> : null}
            {open.note ? <div className="a2-say" style={{ "--c": "var(--a2-amber)" } as React.CSSProperties}><small>Its caution</small>{open.note}</div> : null}
            {open.why ? <div className="a2-say" style={{ "--c": "var(--a2-blue)" } as React.CSSProperties}><small>Why it counts for {open.weight}%</small>{open.why}</div> : null}
          </div>
        </div>
      ) : null}
    </section>
  );
}

/* ------------------------------------------------------------------ what could go wrong */
const SEV: Record<string, [string, string]> = { critical: ["Serious", "var(--a2-red)"], high: ["Important", "var(--a2-amber)"], watch: ["Keep an eye on", "var(--a2-blue)"] };
export function Risks({ doc }: { doc: AnalysisDoc }) {
  const risks = doc.analysis?.risks || [];
  if (!risks.length) return null;
  return (
    <section className="a2-sect a2-rv">
      <h2 className="a2-h2">What could go wrong</h2><p className="a2-sub">The AI appraiser&apos;s own warnings on this file, the most serious first.</p>
      <div className="a2-risks" style={risks.length === 1 ? { gridTemplateColumns: "minmax(0, 1fr)" } : risks.length === 2 || risks.length === 4 ? { gridTemplateColumns: "repeat(2, minmax(0, 1fr))" } : undefined}>{risks.map((r, i) => { const s = SEV[r.severity] || SEV.watch; return <div key={i} className="a2-risk" style={{ "--c": s[1] } as React.CSSProperties}><small>{s[0]}</small><b>{r.title}</b><span>{r.detail}</span></div>; })}</div>
    </section>
  );
}

/* ------------------------------------------------------------------ the 18 checks */
const EFF: Record<string, [string, string]> = { unknown: ["var(--a2-amber)", "Still open: not in the file"], lowers: ["var(--a2-red)", "Lowers the value"], raises: ["var(--a2-green2)", "Raises the value"], none: ["var(--line-strong)", "Checked, no effect"] };
const ORD = ["unknown", "lowers", "raises", "none"];
export function Checks({ doc }: { doc: AnalysisDoc }) {
  const list = doc.analysis?.checked || [];
  const [all, setAll] = React.useState(false);
  if (!list.length) return null;
  const cnt: Record<string, number> = {};
  list.forEach((c) => { cnt[c.effect] = (cnt[c.effect] || 0) + 1; });
  const shown = list.slice().sort((a, b) => ORD.indexOf(a.effect) - ORD.indexOf(b.effect)).filter((c) => all || c.effect !== "none");
  return (
    <section className="a2-sect a2-rv">
      <h2 className="a2-h2">The {list.length} checks an appraiser makes</h2>
      <p className="a2-sub">All {list.length} were answered.{cnt.unknown ? ` ${cnt.unknown} ${cnt.unknown === 1 ? "is" : "are"} still open because the file does not hold the answer. Those come first.` : ""}</p>
      <div className="a2-seg">{ORD.map((e) => (cnt[e] ? <i key={e} style={{ flex: cnt[e], background: EFF[e][0] }} /> : null))}</div>
      <div className="a2-key">{ORD.map((e) => (cnt[e] ? <span key={e}><i style={{ background: EFF[e][0] }} /><b style={{ color: "var(--fg)" }}>{cnt[e]}</b> {EFF[e][1].toLowerCase()}</span> : null))}</div>
      <div className="a2-chk">{shown.map((c, i) => { const e = EFF[c.effect] || EFF.none; return <div key={i} className="a2-ck"><i style={{ background: e[0] }} /><div><b>{CHECK_LABEL[c.item] || c.item.replace(/_/g, " ")}</b> <span style={{ display: "inline", color: c.effect === "none" ? "var(--fg-muted)" : e[0], fontWeight: 600, fontSize: 12 }}>{e[1]}</span><span>{c.finding}</span></div></div>; })}</div>
      {cnt.none ? <button className="mt-3 h-8 px-3 rounded-md border border-line bg-elev text-[12.5px] font-medium hover:bg-hover" onClick={() => setAll((a) => !a)}>{all ? "Show only the ones that matter" : `Show all ${list.length} checks`}</button> : null}
    </section>
  );
}

/* ------------------------------------------------------------------ the history of the file */
export function History({ doc }: { doc: AnalysisDoc }) {
  const asIs = isAsIs(doc), an = doc.analysis;
  const val = (r: { arv_opinion?: number | null; as_is_opinion?: number | null }) => (asIs ? r.as_is_opinion : r.arv_opinion) ?? null;
  const runs = (doc.runs || []).filter((r) => val(r));
  const rows = runs.length ? runs : an && val(an) ? [{ at: an.at, arv_opinion: an.arv_opinion, as_is_opinion: an.as_is_opinion, change_since_previous: null as string | null }] : [];
  if (!rows.length) return <section className="a2-sect"><h2 className="a2-h2">History of this file</h2><p className="a2-sub" style={{ margin: 0 }}>No review has run yet.</p></section>;
  return (
    <section className="a2-sect a2-rv">
      <h2 className="a2-h2">History of this file</h2><p className="a2-sub">The value moves only for a reason, and the reason is written down.{runs.length ? "" : " Reviews made before 22 Dec 2026 were not kept; from now on every one is."}</p>
      <div className="a2-tl">
        {rows.map((r, i) => {
          const v = val(r) as number, mv = i ? v - (val(rows[i - 1]) as number) : 0;
          return (
            <div key={i} className="a2-st" style={{ "--c": mv > 0 ? "var(--a2-green2)" : mv < 0 ? "var(--a2-red)" : "var(--fg-faint)" } as React.CSSProperties}>
              <div className="o">{i + 1}</div>
              <b>{usd(v)}{i ? <span className={`a2-mv ${mv > 0 ? "up" : mv < 0 ? "dn" : ""}`}>{mv ? signed(mv) : "no change"}</span> : null}</b>
              <div className="w">{i === 0 ? "First review" : mv > 0 ? "Value raised" : mv < 0 ? "Value lowered" : "Reviewed again"}{r.at ? <span style={{ fontWeight: 400, color: "var(--fg-muted)" }}> · {fmtDate(r.at, "MMM d, h:mm a")}</span> : null}</div>
              {r.change_since_previous ? <p>{r.change_since_previous}</p> : null}
            </div>
          );
        })}
      </div>
    </section>
  );
}

/* ------------------------------------------------------------------ ask the AI: always one click away */
export function ChatDock({ doc, setDoc }: { doc: AnalysisDoc; setDoc: (d: AnalysisDoc) => void }) {
  const [open, setOpen] = React.useState(false);
  return (
    <>
      <button className="a2-ask" onClick={() => setOpen((o) => !o)}>{open ? <X size={16} /> : <MessageCircle size={16} />} Ask the AI</button>
      {open ? <aside className="a2-chat a2"><Chat doc={doc} setDoc={setDoc} /></aside> : null}
    </>
  );
}

/* ------------------------------------------------------------------ the photos on the file */
export function Photos({ doc }: { doc: AnalysisDoc }) {
  const pics = (doc.documents || []).filter((d) => String(d.content_type || "").startsWith("image/"));
  const [at, setAt] = React.useState<number | null>(null);
  if (!pics.length) return null;
  const p = at == null ? null : pics[(at + pics.length) % pics.length];
  const notes = p?.extracted?.photo_notes || [];
  return (
    <section className="a2-sect">
      <h2 className="a2-h2">Photos</h2><p className="a2-sub">Every uploaded image appears here. Click one to see it large with what the AI noted about it.</p>
      <div className="a2-gal">{pics.map((d, i) => <button key={d.doc_id} onClick={() => setAt(i)}><img src={arvApi.docFileUrl(d.doc_id)} alt={d.extracted?.title || d.filename} loading="lazy" /><span>{d.extracted?.photo_notes?.[0]?.area || d.extracted?.title || d.filename}</span></button>)}</div>
      {p && at != null ? (
        <div className="a2-lb" onClick={(e) => { if (e.target === e.currentTarget) setAt(null); }}>
          <img src={arvApi.docFileUrl(p.doc_id)} alt={p.filename} />
          <div className="side a2">
            <span className="a2-lab">Photo {((at + pics.length) % pics.length) + 1} of {pics.length}</span>
            <b className="a2-h2" style={{ display: "block", marginTop: 2 }}>{notes[0]?.area || p.extracted?.title || p.filename}</b>
            {notes.length ? notes.map((n, i) => <div key={i} className="a2-say" style={{ marginTop: 12 }}><small>{n.area}{n.condition ? ` · looks ${n.condition}` : ""}</small>{n.note}</div>) : <div className="a2-why" style={{ marginTop: 10 }}>{p.status === "reading" ? "The AI is still reading this photo." : p.extracted?.summary || "No note on this photo."}</div>}
            <div className="flex gap-2 mt-4"><button className="h-8 px-3 rounded-md border border-line text-[12.5px]" onClick={() => setAt(at - 1)}>← Previous</button><button className="h-8 px-3 rounded-md border border-line text-[12.5px]" onClick={() => setAt(at + 1)}>Next →</button><button className="h-8 px-3 rounded-md border border-line text-[12.5px] ml-auto" onClick={() => setAt(null)}>Close</button></div>
          </div>
        </div>
      ) : null}
    </section>
  );
}
