"use client";

/** ARV / underwriting — types mirroring `mangotree/arv`, the API calls, and
 *  the job stream (its own event kinds: phase, partial, status, delta). */
import { api, ApiError } from "@/lib/api";

export type PropertyType = "single_family" | "townhouse" | "condo" | "multi_2_4" | "manufactured";
export type Condition = "C1" | "C2" | "C3" | "C4" | "C5" | "C6";
export type Basement = "unknown" | "none" | "unfinished" | "finished";

export type Occupancy = "vacant" | "owner" | "tenant";
export type Subject = {
  address: string; unit?: string | null; property_type: PropertyType; beds?: number | null; baths?: number | null; sqft?: number | null; lot_sqft?: number | null;
  year_built?: number | null; stories?: number | null; garage_spaces?: number | null; basement: Basement; pool?: boolean | null;
  condition_current?: Condition | null; condition_after: Condition; quality?: string | null; notes?: string | null; lat?: number | null; lon?: number | null;
  // as repaired, when the plan changes the house itself
  beds_after?: number | null; baths_after?: number | null; sqft_after?: number | null;
  // 2026-12-18: full and half baths apart (``baths`` is the total, 2.5 = 2 full + 1 half); ``sqft`` is above grade, ``sqft_below`` finished area below it
  baths_full?: number | null; baths_half?: number | null; sqft_below?: number | null; sqft_below_total?: number | null;
  baths_full_after?: number | null; baths_half_after?: number | null; sqft_below_after?: number | null;
  // structure, systems, site, situation
  roof_age_years?: number | null; heating?: string | null; cooling?: string | null; foundation?: string | null; exterior?: string | null; parking?: string | null;
  zoning?: string | null; view?: string | null; waterfront?: boolean | null; occupancy?: Occupancy | null; hoa_monthly?: number | null;
  known_issues?: string[]; planned_work?: string[]; fact_sources?: Record<string, string>;
  filled_from_records?: string[];
};

/* A document attached to the file, as read by the model. */
export type DocFinding = { title: string; severity: "critical" | "high" | "watch" | "info"; detail: string; cost_hint?: string };
export type DocExtract = {
  doc_type: string; doc_type_label?: string; title: string; summary: string; document_date?: string; prepared_by?: string; subject_address?: string;
  subject_facts: Record<string, any>; values: { label: string; amount: number; as_of?: string }[];
  rehab_items: { label: string; amount: number; category: string; note?: string }[]; rehab_total?: number; findings: DocFinding[];
  comps: { address: string; sale_price: number; sale_date?: string; beds?: number; baths?: number; sqft?: number; lot_sqft?: number; year_built?: number; distance_mi?: number; condition?: string; adjusted_price?: number; note?: string }[];
  photo_notes?: { area: string; condition?: string; note: string }[]; open_questions: string[]; legibility: "clear" | "partial" | "poor";
};
export type ArvDocument = {
  doc_id: string; analysis_id?: string | null; sha256?: string; filename: string; size: number; content_type?: string | null; hint?: string | null;
  uploaded_by?: string; uploaded_by_name?: string; uploaded_at: string; status: "reading" | "done" | "failed"; error?: string | null;
  pages?: number; vision_pages?: number; chars?: number; extract_errors?: string[]; extracted?: DocExtract | null; cost_usd?: number; read_at?: string; text_excerpt?: string;
};

export type SchoolDistrict = { name: string; id: string; kind?: string };
export type Geocode = { school_district?: SchoolDistrict | null; provider: string; formatted: string; matched_address?: string; lat: number; lon: number; line1?: string; city?: string; state?: string; state_name?: string;
  zip?: string; county?: string; tract?: string; tract_geoid?: string; precision?: string };

export type AdjLine = { key: string; label: string; amount: number; why: string; rate?: number | null };
export type Adjustment = { lines: AdjLine[]; net: number; gross: number; net_pct: number; gross_pct: number; adjusted_price: number; adjusted_ppsf?: number | null; flags: string[] };
export type Comp = {
  comp_id: string; source: "rentcast" | "web" | "manual" | "attom" | "document" | "reapi"; address?: string | null; lat?: number | null; lon?: number | null; distance_mi?: number | null;
  sale_price?: number | null; sale_date?: string | null; price_basis: "closed" | "listed" | "estimated"; listing_price?: number | null; dom?: number | null;
  property_type?: PropertyType | null; beds?: number | null; baths?: number | null; sqft?: number | null; lot_sqft?: number | null; year_built?: number | null;
  garage_spaces?: number | null; basement?: Basement; pool?: boolean | null; condition?: Condition | null; url?: string | null; note?: string | null;
  included?: boolean | null; manual_adjustments?: { label: string; amount: number; why?: string }[];
  similarity?: number; deductions?: { points: number; reason: string }[]; fails?: string[]; selected?: boolean; forced?: boolean; weight?: number;
  months_since_sale?: number | null; adjustment?: Adjustment | null;
  // 2026-10-20 feeds: analyst shortlist, RealEstateAPI evidence, HouseCanary grade
  ai_pick?: boolean | null; ai_rank?: number | null; ai_reason?: string | null;
  condition_source?: "housecanary" | "analyst" | "manual" | "document" | null; condition_hc?: Condition | null;
  arms_length?: boolean | null; price_verified?: string | null;
  baths_full?: number | null; baths_half?: number | null; sqft_below?: number | null; sqft_below_total?: number | null; school_district?: SchoolDistrict | null; neighborhood?: string | null;
  /** A home for sale the analyst reviews (days on market, price cuts). Not a comp. */
  in_review?: boolean; raw?: Record<string, any> | null;
  /** Found as a listing; the deed record showed it had since sold, so it counts at the sold price. */
  was_listing?: boolean;
  evidence?: CompEvidence | null; hc?: HcFacts | null; hc_sale?: { date?: string | null; price?: number | null; event?: string } | null;
};
export type DeedEvent = { date?: string | null; recorded?: string | null; price?: number | null; arms_length?: boolean | null; transaction_type?: string | null; document_type?: string | null;
  buyer?: string | null; seller?: string | null; purchase_method?: string | null; ltv?: number | null; prior_owner_months?: number | null };
export type MlsEvent = { status?: string | null; date?: string | null; price?: number | null; dom?: number | null; beds?: number | null; baths?: number | null; agent?: string | null; office?: string | null; type?: string | null };
export type CompEvidence = {
  latest_sale?: DeedEvent | null; prior_sale?: DeedEvent | null;
  resale_within_24_months?: { bought: number; bought_on: string; resold: number; resold_on: string; months_between: number; gain_pct: number } | null;
  mls_closed?: MlsEvent | null; mls_listing?: MlsEvent | null; mls_events?: MlsEvent[]; mls_has_photos?: boolean | null;
  county_condition?: string | null; vacant?: boolean | null; owner_occupied?: boolean | null; flags?: Record<string, boolean>; estimated_value?: number | null; units?: number | null; basement?: string;
};
export type HcFacts = { condition?: Condition | null; county_condition?: string | null; building_quality?: string | null; sqft?: number | null; sqft_below?: number | null; sqft_total?: number | null; beds?: number | null; baths?: number | null; year_built?: number | null; units?: number | null; match?: boolean | null };
export type Mortgage = { lender?: string | null; amount?: number | null; loan_type?: string | null; position?: string | null; rate_pct?: number | null; rate_type?: string | null; term?: string | null;
  recorded?: string | null; document_date?: string | null; maturity?: string | null; open?: boolean | null; assumable?: boolean | null };
export type PropertyProfile = {
  source: string; fetched_at?: string; address?: string | null; apn?: string | null; legal_description?: string | null;
  facts?: Record<string, any>; lat?: number | null; lon?: number | null;
  owner?: { name?: string | null; second?: string | null; mail_address?: string | null; absentee?: boolean | null; corporate?: boolean | null };
  last_sale?: DeedEvent | null; sale_history?: DeedEvent[]; mortgages?: Mortgage[]; mortgage_history?: Mortgage[]; open_mortgage_balance?: number | null;
  estimated_value?: number | null; estimated_equity?: number | null; equity_pct?: number | null;
  mls?: { status?: string | null; type?: string | null; listing_price?: number | null; sold_price?: number | null; sold_date?: string | null; listing_date?: string | null; dom?: number | null; has_photos?: boolean | null; history?: MlsEvent[]; keywords?: Record<string, boolean> } | null;
  tax?: { assessed_value?: number | null; market_value?: number | null; annual?: number | null; year?: number | string | null; delinquent_year?: number | null } | null;
  flood?: { zone?: any; description?: string | null } | null; flags?: Record<string, any>; units?: number | null; neighborhood?: string | null;
  schools?: { name: string; grades?: string | null; type?: string | null; rating?: number | null; levels?: string[] }[];
};
/** One court or foreclosure filing against the property, as the public record reports it. Not a loan: a lis pendens says a lawsuit is pending. */
export type Notice = { recorded: string | null; kind: string; filed_by: string | null; original_loan: number | null; auction: string | null; judgment: number | null };

const _day = (v: any): string | null => (v ? String(v).slice(0, 10) : null);
const _amount = (v: any): number | null => { const n = Number(v); return v !== null && v !== undefined && v !== "" && !isNaN(n) && n > 0 ? n : null; };
const _proper = (v: any): string | null => (v ? String(v).toLowerCase().replace(/(^|[\s\-/.])([a-z])/g, (_m, a, b) => a + b.toUpperCase()) : null);

/** The filings the public record holds for the subject (RealEstateAPI's foreclosure list, kept on the file as it came), newest first. */
export function noticesOf(p?: PropertyProfile | null): Notice[] {
  const raw = p?.flags?.foreclosureInfo;
  if (!Array.isArray(raw)) return [];
  return raw.map((f: any): Notice => ({
    recorded: _day(f?.recordingDate), kind: f?.documentType === "LisPendens" ? "Lis pendens" : String(f?.documentType || f?.noticeType || "Notice"),
    filed_by: _proper(f?.lenderName), original_loan: _amount(f?.originalLoanAmount), auction: _day(f?.auctionDate), judgment: _amount(f?.judgmentAmount),
  })).sort((a, b) => (b.recorded || "").localeCompare(a.recorded || ""));
}

/** The listing feed files a rental listing in the same fields as a sale, so a monthly rent can arrive as a "sold price".
 *  A figure under 3% of the house's own value is read as a rent. With no value on record nothing is assumed. Screen wording only. */
export function looksLikeRent(price?: number | null, p?: PropertyProfile | null): boolean {
  const worth = p?.estimated_value || p?.tax?.market_value || null;
  return !!price && price > 0 && !!worth && price < worth * 0.03;
}

export type Shortlist = { picks: { comp_id: string; rank?: number | null; reason?: string | null; address?: string | null }[]; rejected: { comp_id: string; reason?: string | null; address?: string | null }[];
  notes?: string | null; model?: string; effort?: string; size?: number; candidates?: number; usage?: { total_cost_usd?: number };
  evidence?: { kind: "sold" | "asking" | "none"; turned: number; other_district: number; asking_left_out: number; trouble?: string[]; alike?: number; radius_mi?: number; months?: number; nearer_first?: boolean; quadrant?: string | null; alike_on_its_side?: number | null } };
export type HouseCanaryBlock = { subject?: (HcFacts & Record<string, any>) | null; comps?: Record<string, HcFacts | null>; changed?: Record<string, string[]>; errors?: string[]; cost_usd?: number; billed_properties?: number; at?: string };

export type Rates = Record<string, any> & { gla_per_sqft: number; gla_basis: string; market_monthly_pct: number; market_basis: string; median_ppsf: number; median_sale_price: number };
export type Reconciliation = {
  indicated_value: number | null; sales_comparison?: number; weighted_mean?: number; weighted_median?: number; range_low?: number; range_high?: number; comp_low?: number; comp_high?: number;
  std_dev?: number; cv_pct?: number | null; ppsf_indication?: number | null; ppsf_used?: number | null; avm?: Avm | null; avm_note?: string | null;
  bracketing?: { size: boolean; value: boolean; unadjusted: boolean }; comps_used?: number; value_per_sqft?: number | null; error?: string;
};
export type Confidence = { score: number; grade: string; band_pct: number | null; reasons: string[]; label?: string };
export type Valuation = {
  arv: number | null; arv_low: number | null; arv_high: number | null; rates: Rates; reconciliation: Reconciliation; confidence: Confidence;
  selection: { radius_used: number; months_used: number; notes: string[]; candidates: number; qualified: number }; computed_at: string;
};
export type Avm = { source: string; value: number | null; low?: number | null; high?: number | null; as_of?: string; note?: string };

export type RehabLine = { key: string; label: string; amount: number; estimated?: boolean };
export type RehabInput = { mode?: "tier" | "lines" | "lump"; scope?: string; level?: "low" | "mid" | "high"; lines?: RehabLine[]; lump_sum?: number | null;
  source?: string | null; source_doc_id?: string | null; auto?: boolean;
  adders?: { location_multiplier?: number; permit_pct?: number; oh_and_p_pct?: number; contingency_pct?: number } };
export type RehabBudget = {
  mode: string; scope: string; level: string; basis: string; tier: { label: string; rate_per_sqft: number; state_multiplier: number; subtotal: number; range: { low: number; high: number }; covers: string };
  lines: RehabLine[]; adders: Record<string, number>; subtotal: number; location_adjustment: number; permit_cost: number; oh_and_p: number; contingency: number; total_adders: number; total: number; per_sqft?: number | null;
  source?: string | null; source_doc_id?: string | null;
};

export type Assumptions = Record<string, any>;
export type Deal = {
  purchase_price: number; fixed_costs: number; financing: { loan: number; interest: number; points: number; fees: number; total: number; ltarv_pct: number; ltc_pct: number; binding: string };
  holding_total: number; selling_total: number; total_project_cost: number; profit: number; profit_pct_of_arv: number | null; profit_per_month: number | null; cash_needed: number;
  cash_roi_pct: number | null; annualized_roi_pct: number | null; capital: { debt: number; equity: number; total: number };
};
export type Underwriting = {
  assumptions: Assumptions; arv: number; rehab_total: number; buying: Record<string, number>; holding: Record<string, any>; selling: Record<string, any>;
  mao: { rule: number; rule_pct: number; profit_target: number; target_profit: number; recommended: number; basis: string }; deal: Deal; price_basis: string;
  checks: { key: string; label: string; value: number | null; limit: number | null; ok: boolean; note: string }[];
  sensitivity: { arv_delta_pct: number; cells: { rehab_delta_pct: number; profit: number; profit_pct: number | null }[] }[]; value_per_sqft?: number | null; rehab_per_sqft?: number | null;
};

export type Market = {
  gathered_at?: string; gaps: string[];
  mortgage?: { as_of: string; rate_pct: number; year_ago_pct?: number | null; history: { date: string; rate: number }[]; source: string } | null;
  zhvi?: { zip: string; as_of: string; value: number; metro?: string | null; county?: string | null; change_12m_pct?: number | null; change_3m_pct?: number | null; change_36m_pct?: number | null; monthly_rate_pct?: number | null; history: { date: string; value: number }[]; source: string } | null;
  flood?: { zone: string; subtype?: string | null; sfha: boolean; bfe?: any; note: string; source: string } | null;
  acs?: { name?: string; vintage?: string; median_home_value?: number | null; median_household_income?: number | null; median_year_built?: number | null; owner_share_pct?: number | null; vacancy_pct?: number | null; population?: number | null; source?: string } | null;
};

/** One line of the analyst's own sales comparison: the dollars it adds to a comp's sale price, and the comp's weight. */
export type GridRow = { comp_id: string; time_adjustment: number; above_grade_adjustment: number; below_grade_adjustment: number; full_bath_adjustment: number; half_bath_adjustment: number;
  condition_adjustment: number; age_adjustment?: number; other_adjustment: number; adjusted_price: number; weight_pct: number; why?: string;
  /** A land file's grid (2026-12-23): lot size, what may be built, location and the site, in place of the house lines. */
  size_adjustment?: number; zoning_adjustment?: number; location_adjustment?: number; site_adjustment?: number };
export type Analysis = {
  /** 2026-12-18: the analyst's own grid, the check on it, and what the market and the school district did to the value. */
  listing_review?: { homes_reviewed?: number; what_they_show?: string; why_this_house_is_worth_more_than_the_unsold_ones?: string } | null;
  grid?: GridRow[]; grid_check?: { weighted_value?: number | null; ok: boolean; problems: string[]; evidence?: string; comps_used?: number; sent_back?: boolean } | null;
  /** The appraiser's checklist, every point answered. */
  checked?: { item: string; finding: string; effect: "raises" | "lowers" | "none" | "unknown" }[];
  /** The house's own earlier market sale, when it is a line of the grid (comp_id "own_sale"). */
  own_sale?: { sale_price: number; sale_date: string; price_at_todays_market: number; months_ago: number } | null;
  market_effect?: string | null; school_district_note?: string | null; confidence_before_limit?: string | null; rules?: string;
  headline: string; arv_opinion: number; arv_low: number; arv_high: number; agrees_with_engine?: boolean; confidence: string; confidence_reason: string; summary: string;
  /** The house's value today, before any work (2026-11-04). Separate from the ARV; the ARV and the underwriting never read it. */
  as_is_opinion?: number | null; as_is_low?: number | null; as_is_high?: number | null; as_is_basis?: string | null;
  /** Only on an as-is file's review (it has no ARV, verdict, rehab read or max offer). */
  buyer_pool?: string | null; condition_read?: string | null;
  summary_points?: string[]; value_drivers?: { factor: string; impact_usd: number; why: string }[];
  verdict?: "fund" | "fund_with_conditions" | "renegotiate" | "pass"; verdict_reason?: string;
  comp_notes: { comp_id: string; verdict: "keep" | "drop" | "caution" | "add"; note: string; suggested_condition?: string; suggested_adjustments?: { label: string; amount: number; why: string }[] }[];
  adjustment_critique?: { rate: string; engine_value?: string; your_view: string; why: string }[]; market_read: string; rehab_read: string; mao_opinion: number; mao_reason: string;
  risks: { title: string; severity: "critical" | "high" | "watch"; detail: string }[]; questions: { question: string; why_it_matters: string; impact: "high" | "medium" | "low" }[];
  next_steps: string[]; model?: string; effort?: string; usage?: { total_cost_usd?: number }; at?: string;
  /** 2026-12-22: what buyers here pay for one more of each feature, what moved the value since the last review, and the as-is value held. */
  rates?: { feature: string; amount: number; why: string }[]; change_since_previous?: string | null; as_is_held?: string | null;
  /** 2026-12-23: each addition to the plan priced on its own; it may add nothing. */
  upgrades?: { upgrade: string; adds_low: number; adds_high: number; why: string }[];
  /** An as-is file: what the house is worth at the conditions either side of the one stated. */
  if_condition?: { condition: string; value_low: number; value_high: number; why: string }[];
  /** A land file (2026-12-23): the value per square foot and per home allowed, what may be built, and what a builder could pay. */
  kind?: string; price_per_sqft?: number; price_per_home?: number; homes_allowed?: number; best_use?: string;
  builder_check?: { new_home_price: number; cost_to_build_per_home: number; builder_margin_per_home: number; homes: number; land_value: number; note: string };
};

/** One review of the file, kept so a change in the value can be traced. */
export type RunRow = { at?: string | null; model?: string | null; stages?: string[]; arv_opinion?: number | null; arv_low?: number | null; arv_high?: number | null;
  as_is_opinion?: number | null; confidence?: string | null; change_since_previous?: string | null; sent_back?: boolean; as_is_held?: boolean;
  inputs?: { finished?: Record<string, any>; budget?: number | null; comps?: string[] } | null };
/** Each upgrade as the screen shows it: what the AI says it adds here, what it costs, how much comes back. */
export type WhatIf = { value: number; ceiling?: number | null; room?: number | null;
  upgrades: { key: string; label: string; adds_low: number; adds_high: number; cost?: number | null; back_pct?: number | null; why: string }[] };

/** The one ARV the file is underwritten on: the AI analyst's opinion once the review has run, else the engine's sales comparison. */
export type ArvUsed = { value: number | null; low: number | null; high: number | null; basis: "analyst" | "engine"; label: string; engine: number | null; analyst: number | null;
  engine_low?: number | null; engine_high?: number | null; model?: string | null; at?: string | null; diff_pct?: number | null;
  /** On an as-is file's ``as_is`` block: the condition the house is valued at, and whether anyone stated it. */
  condition?: string | null; condition_stated?: boolean };

/** An as-is file (2026-11-12) values the house as it stands today: no plan, no rehab budget, no deal and no ARV. */
export const isAsIs = (d?: { mode?: string | null } | null): boolean => d?.mode === "as_is";
/** A land file (2026-12-23): an as-is file whose subject is a vacant lot. No house, no bedrooms, no condition grade. */
export const isLand = (d?: { mode?: string | null; subject?: { property_type?: string | null } | null } | null): boolean => d?.mode === "as_is" && d?.subject?.property_type === "land";
/** What the owner told us about the land: homes allowed, the plan, and what was paid. */
export type LandFacts = { homes_allowed?: number | null; purchase_price?: number | null; purchase_date?: string | null; spent_to_date?: number | null; plan?: string | null; parcels?: string | null; site?: string | null };

export type Phase = { key: string; label: string; status: "running" | "done" | "skipped" | "failed"; detail?: string; at?: string };
export type ChatMsg = { role: "user" | "assistant"; content: string; by?: string; by_name?: string; at: string; model?: string };
export type Records = Record<string, any> | null;

export type AnalysisDoc = {
  /** "as_is" = an as-is value file; absent or "arv" = an ARV file. */
  mode?: "arv" | "as_is"; as_is?: ArvUsed | null; land?: LandFacts | null; search_used?: { radius_mi: number; months: number; kind?: string } | null;
  analysis_id: string; status: "queued" | "running" | "done" | "failed"; error?: string | null; job_id?: string; created_at: string; updated_at: string;
  created_by?: string; created_by_name?: string; property_id?: string | null; label?: string | null;
  subject: Subject; subject_input?: Subject; geocode?: Geocode; records?: Records; market?: Market; avm?: Avm | null; comps: Comp[]; documents?: ArvDocument[];
  web_search?: { notes?: string; subject_facts_seen?: string | null; searches?: number; found?: number } | null;
  profile?: PropertyProfile | null; shortlist?: Shortlist | null; housecanary?: HouseCanaryBlock | null;
  reapi_comps?: { found?: number; set_aside?: { address?: string; deed_amount?: number | null; deed_date?: string | null; why?: string }[]; avm?: Avm | null; warning?: string | null; returned?: number } | null;
  data_cost_usd?: number;
  rehab: RehabInput; rehab_budget?: RehabBudget; assumptions: Assumptions; settings: Record<string, any>; valuation?: Valuation; underwriting?: Underwriting;
  runs?: RunRow[]; what_if?: WhatIf | null;
  for_sale?: { homes: { address?: string | null; asking_price?: number | null; status?: string | null; days_on_market?: number | null; what_the_market_says?: string | null; distance_mi?: number | null }[]; summary?: Record<string, any> | null } | null;
  arv?: ArvUsed | null; analysis?: Analysis; analysis_error?: string | null; answers: { question: string; answer: string }[]; chat: ChatMsg[]; phases: Phase[]; data_sources: string[]; cost_usd?: number;
};

export type AnalysisSummary = {
  mode?: "arv" | "as_is"; as_is?: Partial<ArvUsed> | null;
  analysis_id: string; created_at: string; updated_at?: string; created_by_name?: string; status: string; error?: string | null; label?: string | null; property_id?: string | null;
  /** Set when a contractor login (Wes) started the file: "contractor", with the organisation name. */
  created_side?: "contractor" | "rkb"; created_org?: string; created_org_name?: string;
  subject?: Partial<Subject>; geocode?: Partial<Geocode>; valuation?: { arv?: number | null; arv_low?: number | null; arv_high?: number | null; confidence?: Confidence };
  analysis?: { headline?: string; confidence?: string; arv_opinion?: number; arv_low?: number; arv_high?: number; as_is_opinion?: number | null; as_is_low?: number | null; as_is_high?: number | null }; underwriting?: { mao?: Underwriting["mao"] }; rehab_budget?: { total?: number }; comps_count?: number;
};

export type ArvStatus = {
  providers: { census_geocoder: boolean; web_search: boolean; rentcast: boolean; attom: boolean; realestateapi?: boolean; housecanary?: boolean; google_maps: boolean; model: string; effort: string }; doc_types?: Record<string, string>;
  defaults: { assumptions: Assumptions; adders: Record<string, number>; radius_mi: number; months: number; target: number };
  scopes: Record<string, { label: string; low: number; mid: number; high: number; covers: string }>; line_items: { key: string; label: string }[];
  conditions: Record<string, string>; property_types: PropertyType[]; state_cost_index: Record<string, number>; properties: { property_id: string; address: string }[];
  viewer?: { side: "rkb" | "contractor"; name?: string; org_name?: string };
};

export const arvApi = {
  status: () => api.get<ArvStatus>("/arv/status"),
  geocode: (q: string) => api.get<Geocode>(`/arv/geocode?q=${encodeURIComponent(q)}`),
  list: (limit = 50) => api.get<{ items: AnalysisSummary[] }>(`/arv/analyses?limit=${limit}`),
  create: (body: { subject: Partial<Subject>; assumptions?: Assumptions; rehab?: RehabInput; settings?: Record<string, any>; property_id?: string | null; label?: string | null; document_ids?: string[]; mode?: "arv" | "as_is" }) =>
    api.post<{ analysis_id: string; job_id: string }>("/arv/analyses", body),
  /** Upload documents. Without an analysis id they are staged for the wizard; the job reads each one. */
  uploadDocuments: (files: File[], opts: { analysisId?: string; hint?: string; address?: string } = {}) => {
    const form = new FormData();
    files.forEach((f) => form.append("files", f, f.name));
    if (opts.analysisId) form.append("analysis_id", opts.analysisId);
    if (opts.hint) form.append("hint", opts.hint);
    if (opts.address) form.append("address", opts.address);
    return api.upload<{ job_id: string; documents: ArvDocument[] }>("/arv/documents", form);
  },
  document: (docId: string) => api.get<ArvDocument>(`/arv/documents/${docId}`),
  docFileUrl: (docId: string) => `/api/arv/documents/${docId}/file`,
  detachDocument: (id: string, docId: string) => api.del<AnalysisDoc>(`/arv/analyses/${id}/documents/${docId}`),
  applyDocument: (id: string, docId: string, what: "facts" | "rehab" | "comps", keys?: string[]) => api.post<AnalysisDoc>(`/arv/analyses/${id}/documents/${docId}/apply`, { what, keys }),
  get: (id: string) => api.get<AnalysisDoc>(`/arv/analyses/${id}`),
  patch: (id: string, body: { subject?: Partial<Subject>; assumptions?: Assumptions; rehab?: RehabInput; settings?: Record<string, any>; comps?: Partial<Comp>[]; answers?: { question: string; answer: string }[]; label?: string }) =>
    api.patch<AnalysisDoc>(`/arv/analyses/${id}`, body),
  addComp: (id: string, comp: Partial<Comp>) => api.post<AnalysisDoc>(`/arv/analyses/${id}/comps`, { comp }),
  deleteComp: (id: string, compId: string) => api.del<AnalysisDoc>(`/arv/analyses/${id}/comps/${compId}`),
  // refresh: the person asked for fresh comps. Without it the server keeps the same sold homes while the house itself is unchanged.
  rerun: (id: string, stages: string[], refresh = false) => api.post<{ job_id: string; stages?: string[]; kept_comps?: boolean; why?: string | null }>(`/arv/analyses/${id}/rerun`, { stages, refresh }),
  chat: (id: string, question: string) => api.post<{ job_id: string }>(`/arv/analyses/${id}/chat`, { question }),
  remove: (id: string) => api.del<{ ok: boolean }>(`/arv/analyses/${id}`),
  pdfUrl: (id: string) => `/api/arv/analyses/${id}/report.pdf`,
  xlsxUrl: (id: string) => `/api/arv/analyses/${id}/calculator.xlsx`,
};

export type ArvEvent = { seq: number; t: number; kind: string; data: any };

/** Subscribe to an ARV job. The ARV pipeline emits `phase`, `partial`, `status`
 *  and (for chat) `delta`, which the generic subscriber does not listen for. */
export function subscribeArvJob(jobId: string, onEvent: (e: ArvEvent) => void, onEnd?: () => void): () => void {
  const es = new EventSource(`/api/jobs/${jobId}/stream`, { withCredentials: true });
  const handler = (ev: MessageEvent) => { try { onEvent(JSON.parse(ev.data)); } catch {} };
  ["job", "phase", "partial", "status", "delta", "result", "error", "end"].forEach((k) => es.addEventListener(k, handler as EventListener));
  es.addEventListener("end", () => { es.close(); onEnd?.(); });
  es.onerror = () => {
    if (es.readyState === EventSource.CLOSED) {
      onEvent({ seq: -1, t: 0, kind: "error", data: { error: "The server restarted before this finished. Re-run the stage." } });
      onEnd?.();
    }
  };
  return () => es.close();
}

export { ApiError };

export const CHECK_LABEL: Record<string, string> = { own_purchase: "What the owner paid", sold_lots: "Sold lots", lots_for_sale: "Lots for sale", zoning_and_plan: "Zoning and the plan", homes_allowed: "Homes allowed", site: "The site",
  utilities_and_access: "Utilities and access", flood: "Flood zone", taxes_liens_violations: "Taxes, liens, violations", market_direction: "Market direction", builder_check: "What a builder could pay", documents: "Documents", records: "Public record",
  own_past_sales: "Its own past sales", own_listing: "Its own listing", sold_homes: "Sold homes", unsold_homes: "Homes standing unsold", under_contract: "Homes under contract",
  market_trend: "Market trend", school_district: "School district", size: "Size above and below grade", beds_and_baths: "Beds and baths", condition: "Condition", age_and_systems: "Age and systems", lot_and_zoning: "Lot and zoning",
  street_and_location: "Street and location", occupancy_and_title: "Occupancy and title", flood_taxes_hoa: "Flood, taxes, HOA", conflicting_facts: "Facts that disagree", who_buys_it: "Who buys it", worst_case: "Worst case" };

/* ------------------------------------------------- baths and confidence */
/** 2.5 -> [2, 1]. */
export function splitBaths(total?: number | null): [number | null, number | null] {
  if (total === null || total === undefined || isNaN(total)) return [null, null];
  const full = Math.trunc(total);
  return [full, total - full >= 0.4 ? 1 : 0];
}
type HasBaths = { baths?: number | null; baths_full?: number | null; baths_half?: number | null };
export function bathParts(x: HasBaths): [number | null, number | null] {
  if (x.baths_full == null && x.baths_half == null) return splitBaths(x.baths);
  return [x.baths_full ?? splitBaths(x.baths)[0], x.baths_half ?? (splitBaths(x.baths)[1] || null)];
}
/** "2 full · 1 half"; short = "2+1" for a table cell. */
export function bathsText(x: HasBaths, short = false): string {
  const [full, half] = bathParts(x);
  if (full === null && half === null) return "—";
  return short ? `${full ?? 0}${half ? `+${half}` : ""}` : `${full ?? 0} full${half ? ` · ${half} half` : ""}`;
}

/** The analyst states its confidence in words on a fixed scale; the dial and the list want a grade. Each word has its own grade,
 *  inside the engine's bands (A 85+, B 70, C 55, D 40), so "good" is never shown as C and "very low" never as C. */
const ANALYST_CONF: Record<string, { score: number; grade: string }> = { high: { score: 90, grade: "A" }, good: { score: 77, grade: "B" }, moderate: { score: 62, grade: "C" }, medium: { score: 62, grade: "C" },
  low: { score: 47, grade: "D" }, very_low: { score: 30, grade: "E" } };
export const confidenceWord = (c?: string | null): string => (c || "").toLowerCase().replace(/_/g, " ");
export function analystGrade(c?: string | null): { score: number; grade: string } | null {
  return c ? ANALYST_CONF[c.toLowerCase().replace(/ /g, "_")] || null : null;
}

/* ---------------------------------------------------------------- labels */
/** The type as a person reads it. Land is not one of the house types a person picks in the wizard, so it is named here. */
export const typeLabel = (t?: string | null): string => (t === "land" ? "Land" : PROPERTY_TYPE_LABEL[t as PropertyType] || "");
export const PROPERTY_TYPE_LABEL: Record<PropertyType, string> = { single_family: "Single family", townhouse: "Townhouse / rowhouse", condo: "Condo", multi_2_4: "2–4 units", manufactured: "Manufactured" };
export const SOURCE_LABEL: Record<string, string> = { rentcast: "RentCast (MLS-derived)", reapi: "Recorded sale (RealEstateAPI)", web: "Web search", manual: "Entered by hand", attom: "ATTOM", document: "From a document" };

/* Structured intake vocab. Short labels; the value is what is stored. */
export const KNOWN_ISSUES: [string, string][] = [["foundation", "Foundation cracks / settlement"], ["water", "Water intrusion / flooding"], ["roof_leak", "Roof leaks"], ["mold", "Mold"],
  ["termite", "Termite / pest damage"], ["knob_tube", "Knob-and-tube or aluminum wiring"], ["galvanized", "Galvanized or polybutylene plumbing"], ["sewer", "Sewer line / septic"],
  ["asbestos_lead", "Asbestos / lead paint"], ["fire", "Fire or smoke damage"], ["unpermitted", "Unpermitted work"], ["violations", "Code violations / liens"], ["hoarder", "Hoarder / heavy cleanout"], ["structural", "Sagging floors / structural"]];
export const PLANNED_WORK: [string, string][] = [["kitchen", "Kitchen"], ["baths", "Bathrooms"], ["roof", "Roof"], ["hvac", "HVAC"], ["electrical", "Electrical"], ["plumbing", "Plumbing"], ["windows", "Windows & doors"],
  ["flooring", "Flooring"], ["paint", "Paint (in & out)"], ["exterior", "Siding / exterior"], ["landscaping", "Landscaping / hardscape"], ["basement", "Finish basement"], ["layout", "Open the layout"],
  ["add_bath", "Add a bathroom"], ["add_bed", "Add a bedroom"], ["addition", "Addition / pop-up"], ["adu", "ADU / garage conversion"], ["foundation_repair", "Foundation repair"]];
export const HEATING: [string, string][] = [["", "Unknown"], ["forced_air_gas", "Forced air (gas)"], ["forced_air_electric", "Forced air (electric)"], ["heat_pump", "Heat pump"], ["boiler_radiators", "Boiler / radiators"], ["baseboard", "Electric baseboard"], ["mini_split", "Mini-split"], ["none", "None"]];
export const COOLING: [string, string][] = [["", "Unknown"], ["central", "Central air"], ["heat_pump", "Heat pump"], ["mini_split", "Mini-split"], ["window", "Window units"], ["none", "None"]];
export const FOUNDATION: [string, string][] = [["", "Unknown"], ["basement", "Full basement"], ["crawl", "Crawl space"], ["slab", "Slab"], ["pier", "Pier & beam"], ["mixed", "Mixed"]];
export const EXTERIOR: [string, string][] = [["", "Unknown"], ["brick", "Brick"], ["vinyl", "Vinyl"], ["wood", "Wood / clapboard"], ["stucco", "Stucco"], ["fiber_cement", "Fiber cement"], ["stone", "Stone"], ["block", "Block"], ["mixed", "Mixed"]];
export const PARKING: [string, string][] = [["", "Unknown"], ["street", "Street only"], ["driveway", "Driveway"], ["carport", "Carport"], ["garage_attached", "Attached garage"], ["garage_detached", "Detached garage"], ["none", "None"]];
export const OCCUPANCY: [string, string][] = [["", "Unknown"], ["vacant", "Vacant"], ["owner", "Owner occupied"], ["tenant", "Tenant in place"]];
export const EXIT: [string, string][] = [["flip", "Fix and flip"], ["brrrr", "Fix and refinance (BRRRR)"], ["wholetail", "Wholetail"], ["rental", "Hold as rental"]];
export const ACQUISITION: [string, string][] = [["mls", "MLS listing"], ["off_market", "Off market / direct"], ["wholesale", "Wholesaler assignment"], ["auction", "Auction / REO"], ["owned", "Already owned"]];
export const VERDICT_LABEL: Record<string, string> = { fund: "Fund", fund_with_conditions: "Fund with conditions", renegotiate: "Renegotiate", pass: "Pass" };
export const VERDICT_TONE: Record<string, "good" | "high" | "critical" | "neutral"> = { fund: "good", fund_with_conditions: "high", renegotiate: "high", pass: "critical" };
export const FACT_LABEL: Record<string, string> = { property_type: "Type", beds: "Bedrooms", baths: "Bathrooms", baths_full: "Full baths", baths_half: "Half baths", sqft: "Above grade", sqft_below: "Below grade, finished", sqft_below_total: "Below grade, total", lot_sqft: "Lot", year_built: "Year built", stories: "Stories", garage_spaces: "Garage",
  basement: "Basement", pool: "Pool", condition_current: "Condition today", roof_age_years: "Roof age", heating: "Heating", cooling: "Cooling", foundation: "Foundation", exterior: "Exterior",
  occupancy: "Occupancy", hoa_monthly: "HOA / month", property_taxes_annual: "Taxes / year", zoning: "Zoning", waterfront: "Waterfront" };
export function fmtFact(k: string, v: any): string {
  if (v === null || v === undefined || v === "") return "—";
  if (typeof v === "boolean") return v ? "yes" : "no";
  if (k.startsWith("sqft") || k === "lot_sqft") return `${Number(v).toLocaleString()} sqft`;
  if (k === "hoa_monthly" || k === "property_taxes_annual") return `$${Number(v).toLocaleString()}`;
  if (k === "roof_age_years") return `${v} yrs`;
  if (k === "property_type") return PROPERTY_TYPE_LABEL[v as PropertyType] || String(v);
  return String(v).replace(/_/g, " ");
}
export const GRADE_TONE: Record<string, "good" | "accent" | "high" | "critical" | "neutral"> = { A: "good", B: "accent", C: "high", D: "critical", E: "critical", F: "critical" };

export function pct(v?: number | null, nd = 1) { return v === null || v === undefined || isNaN(v) ? "—" : `${v.toFixed(nd)}%`; }
export function num(v?: number | null, nd = 0) { return v === null || v === undefined || isNaN(v) ? "—" : v.toLocaleString("en-US", { maximumFractionDigits: nd, minimumFractionDigits: nd }); }
export function signed(v?: number | null) { if (v === null || v === undefined || isNaN(v)) return "—"; const s = Math.abs(v).toLocaleString("en-US", { maximumFractionDigits: 0 }); return v < 0 ? `−$${s}` : v > 0 ? `+$${s}` : "$0"; }
