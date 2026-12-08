"use client";

/* Underwriting: the shapes the API returns and the few words every page shares.
   The rules themselves (the 65% rule, the foreclosure test, which lines a deal
   needs) live on the server; nothing here decides anything. */

import { api } from "@/lib/api";

export type Lien = { holder: string; balance: number | string; status: string; payoff_at_closing: boolean; monthly_payment?: number | string; arrears?: number | string };
export type Facts = {
  address?: string; state?: string; county?: string; arv?: number; as_is_value?: number; arv_analysis_id?: string;
  sqft_above?: number; sqft_below?: number; measured?: boolean; beds?: number; baths?: number; scope?: string;
  owner_kind?: string; owner_name?: string; owner_lives_there?: boolean; has_mortgage?: boolean; liens?: Lien[];
  builder_cost?: number; contingency?: number; contract_price?: number; closing_costs?: number; cash_to_owner?: number;
  rate?: number; points?: number; term_months?: number; interest_free_months?: number; first_six_inside_note?: boolean; minimum_interest_months?: number;
  contractor_name?: string; contractor_licence?: string; licence_holder?: "roi" | "sub" | null; title_company?: string; closing_date?: string; tax_id?: string; legal_description?: string;
  borrower_address?: string; signer_name?: string; guarantor_name?: string; completion_date?: string;
  /* Printed in the papers: the date of ROI Blocks' agreement, every member of a company (names separated by ;), the date of the owner's deed. */
  contract_date?: string; members?: string; deed_date?: string; deed_reference?: string;
  /* How interest is charged to the owner: "free_6" | "free_3" | "free_12" | "day_one" (chosen on every file). The signer's title as the company's papers give it. */
  interest?: string; signer_title?: string;
  /* The kind of deal: "renovation" (fund the renovation only) or "purchase" (buy, then renovate and sell), and the price of the house on a purchase. */
  deal?: string; purchase_price?: number;
  /* For a purchase: the agents' commission when the finished house is sold, in percent (5 when blank). */
  sale_commission_pct?: number;
  /* Picked from RKB's list of contractors and title companies (call of 8 Dec 2026); how long the work takes;
     an insurance premium RKB pays at closing for the owner (repaid at the sale with 18%, like missed mortgage payments). */
  contractor_id?: string; title_id?: string; work_duration?: string; premium_at_closing?: number;
  /* Who does the work when it is not the licensed contractor (Michele Dr: LP's licence, David's company does the work). */
  performer_id?: string; performer_name?: string;
};
/* One person on RKB's list: a contractor (licence, insurance, W-9), a title company or an insurance agent. */
export type Entry = {
  entry_id: string; kind: "contractor" | "title" | "insurance"; company?: string; person?: string; trade_name?: string; email?: string; phone?: string; address?: string; notes?: string;
  preferred?: boolean; licence_state?: string; licence_number?: string; licence_expires?: string; licence_checked_on?: string; licence_checked_by?: string;
  liability_insurer?: string; liability_policy?: string; liability_expires?: string; workers_comp?: string; workers_comp_expires?: string; w9_on_file?: boolean; label: string;
  /* What the team calls them ("LP", "David", "Duwayne", "Endy"); `own_company`: Wes's own contracting company (its licence is ROI Blocks' own). */
  short?: string; own_company?: boolean;
  status?: Record<"licence" | "liability", { expires: string | null; days_left: number | null; state: "missing" | "expired" | "soon" | "ok" }>;
};
export type Carry = { monthly: number; months: number; total: number; ratio_if: number | null; room_if: number; passes_if: boolean };
/* A purchase, from the sale down to what is left: selling costs, buying the house, the work and holding it,
   what RKB collects on its money in six months, and the rest. `estimate` marks a figure that is not on the file. */
export type FlipRow = { label: string; amount: number; note: string; estimate: boolean; more?: string | null };
export type Flip = { months: number; rate: number; points: number; loan: number; sale_price: number; net_sale: number; rkb_collects: number; rkb_back: number; left: number;
  groups: { key: "sale" | "buy" | "work" | "rkb"; title: string; total: number; rows: FlipRow[] }[] };
export type MoneyLine = { key: string; label: string; amount: number; note?: string | null };
export type ForcedSale = { value: number; marked_down: number; after_selling: number; mortgage_ahead: number; mortgage_growth: number; holding: number; foreclosure_cost: number; months: number;
  left_for_rkb: number; rkb_out: number; passed: boolean | null; cover: number | null; checked?: boolean; applies?: boolean; why?: string };
export type Assessment = {
  verdict: "fits" | "exception" | "does_not_fit" | "incomplete"; headline: string; reasons: string[]; notices: string[]; missing: string[];
  kind: string; kind_label: string; lien_position: "first" | "second"; state: string | null; state_name: string | null; new_state?: boolean; rejected_second_mortgage?: boolean;
  flip?: Flip | null;
  /* `principal` is the note: the owner's number, what the documents carry. `at_risk` is RKB's own money in the deal
     (90% of the builder's cost, RKB's points and six months' interest on it, ROI Blocks at closing, and any payoff):
     the figure the 65% rule and the foreclosure test use. `commission` is ROI Blocks' share, worked out on the server. */
  money: { purchase?: number; buying?: boolean; lines: MoneyLine[]; cash_out: number; day_one: number; principal: number; principal_is_contract: boolean; staying: number; work: number; contingency: number; liens: Lien[];
    funded: number; rkb_points: number; rkb_interest: number; roi_at_closing: number; at_risk: number;
    commission: { known: boolean; note: number; beside: number; retail: number; builder_cost: number; points: number; interest: number; margin: number; at_closing: number; at_sale: number; to_roi: number } };
  rule_65: { max_purchase?: number | null; passed: boolean; ratio: number | null; limit: number; exposure:number; limit_amount: number; room: number; rkb_money: number; parts: { label: string; amount: number }[];
    rate: number; points: number; term_months: number; interest_free_months: number };
  /* One case only, at the after-repair value. The house's value today is not used. */
  foreclosure: { passed: boolean; finished: ForcedSale; state_route: string; estimate: boolean; worst_case?: boolean };
  /* `pending` = what the budget test still waits for (asked on the remaining-details page). Not a finding. */
  budget: { passed: boolean; looks: string[]; pending?: string[]; per_sqft: number | null; range: [number, number] | null; area: number; scope: string | null; contingency_share: number | null };
  /* If the owner stopped paying the mortgage that stays and RKB carried it six months. Shown, never a rule. */
  carry?: Carry | null;
};
export type Field = { key: string; label: string; type: string; optional?: boolean };
export type Answer = { at: string; by?: string; by_name?: string; side?: string; text: string };
export type Paper = { sha256: string; filename: string; size?: number; uploaded_at?: string; uploaded_by_name?: string; error?: string | null;
  reading?: { what_it_is: string; right_paper: boolean; passed: boolean; checks: { n: number; check: string; result: "met" | "not_met" | "not_shown"; quote: string; note: string }[];
    figures: { label: string; value: string }[]; also_noticed: string[]; legibility: string; cost_usd?: number } | null };
export type Item = {
  key: string; party: string; name: string; label: string; why: string; when: "file" | "closing" | "after"; needs_file: boolean; hard: boolean; foreclosure: boolean; required: boolean;
  checks: string[]; fields: Field[]; confirm?: string | null; verify: "reading" | "rkb" | "filled"; status: "open" | "received" | "ok" | "rejected"; reason?: string | null;
  values?: Record<string, string | boolean>; files?: Paper[]; updated_at?: string;
  confirmed?: { by: string; by_name: string; at: string; note?: string | null; without_paper: boolean; over_a_failed_reading: boolean } | null;
  /* `may_follow`: RKB may allow this line after closing, as an exception for one loan. `deferred`: it has. */
  may_follow?: boolean; deferred?: { by_name?: string; at: string; note?: string | null; due?: string | null } | null;
  /* Replies written on the line instead of a paper. `from_list`: settled from RKB's contractor list or the photos on the file. */
  answers?: Answer[]; from_list?: string | null;
  /* A contractor's paper decided by RKB's list (`has`: what the list holds, null = a gap RKB fills on the list), and a title
     company's paper it handles itself under RKB's closing instructions. Neither is ever asked for on the file. */
  list?: { who: string; has: string | null } | null; handled_by?: string | null;
};
/* Lines the file never asks anyone for: settled by RKB's lists or handled by the title company. */
export const notAsked = (i: Item) => !!i.handled_by || !!i.list;
export type Named = { key: string; party: string; name: string; label: string; status: string };
export type Gates = {
  step: number; steps: { n: number; name: string; done: boolean; open: boolean }[]; verdict_ok: boolean; details_missing: string[]; more_missing?: string[]; file_complete: boolean;
  documents: { total: number; approved: number }; ready_to_sign: boolean; signed: boolean; can_fund: boolean;
  waiting_file: Named[]; waiting_closing: Named[]; waiting_after: Named[]; optional_open: Named[]; counts: Record<string, number>; confirmed_on_rkbs_word: Named[]; allowed_after_closing?: Named[];
  foreclosure_file: { total: number; held: number; missing: Named[]; complete: boolean }; by_party: Record<string, { total: number; done: number; compulsory_left: number }>;
};
export type Block = { t: "title" | "terms" | "h" | "p" | "list" | "sign" | "notary" | "note" | "break"; text?: string; sub?: string | null; lead?: string | null; rows?: string[][]; items?: string[]; party?: string; lines?: string[] };
/* `missing`: what RKB's own file still owes the paper (holds the tick). `for_title`: blanks the title company fills at closing (does not).
   `audience` "not_borrower": between RKB, ROI Blocks and the contractor only; never in the Borrower's or the title company's set. */
export type DocMeta = { key: string; title: string; signers: string; early: boolean; missing: string[]; for_title?: string[]; audience?: string; basis: string; version: number; edited?: boolean; behind_the_file?: boolean; foot?: string;
  saved_by?: string; saved_at?: string; approved?: { at?: string; by_name?: string; version?: number; voided_because?: string } | null };
export type Doc = DocMeta & { blocks: Block[] };
export type Photo = { sha256: string; name?: string; source?: string; folder?: string; taken?: string | null; added_by?: string | null; added_at?: string };
type Seen = { photos?: number[] };
export type PhotoReview = {
  at: string; word: string; matches: "matches" | "look" | "does_not_match"; matches_why?: string; summary?: string; work_level?: string;
  /* One sentence, and at most four short points: what a person reads first. */
  headline?: string; key_points?: string[];
  /* The reader's own view of the house as RKB's lender, in one line. An opinion, never the rules' answer. */
  rkb_view?: string;
  occupied?: "vacant" | "signs_someone_lives_there" | "cannot_tell"; occupied_why?: string; scope_fits?: "yes" | "no" | "cannot_tell"; scope_why?: string;
  areas: (Seen & { area: string; condition: string; what_it_shows: string; work_needed?: string })[];
  red_flags: (Seen & { flag: string; severity?: "high" | "medium" | "low"; why_it_matters: string; in_the_proposal: string })[];
  proposal_lines: (Seen & { line: string; amount?: string; verdict: "needed" | "partly_needed" | "already_done" | "cannot_see"; why: string })[];
  missing_from_proposal: (Seen & { work: string; why: string })[]; not_photographed: string[]; questions: string[];
  photos_read: number; photos_on_file: number; photos_unread?: number[]; proposal?: string | null; behind?: boolean; cost_usd?: number;
  /* photo -> its number in the reading */
  numbers?: Record<string, number>;
};
export type UwEvent ={ at: string; by_name?: string; side?: string; what: string };
export type UwFile = {
  file_id: string; facts: Facts; from_arv?: Facts; assessment: Assessment; items: Item[]; gates: Gates; documents: DocMeta[]; events: UwEvent[];
  edited: { field: string; arv_file: number | string; now: number | string }[]; created_by_name?: string; created_side?: string; created_at?: string; updated_at?: string;
  signed?: { at?: string; by_name?: string; ratio?: number; principal?: number; on_rkbs_word?: string[]; voided_because?: string } | null;
  me: { user_id: string; name?: string; contractor: boolean; can_sign: boolean; can_confirm: boolean; confirm_password_set: boolean; can_chat?: boolean };
  /* The photos of the house on the file, and the system's reading of them (one reading by Opus 5.5). */
  photos?: Photo[]; photo_review?: PhotoReview | null;
};
export type UwRow = { file_id: string; facts: Facts; assessment?: Partial<Assessment> & { money?: { principal: number } }; gates?: Gates; signed?: { at?: string } | null; created_by_name?: string; created_side?: string; updated_at?: string };
export type UwConfig = {
  states: { code: string; name: string; instrument: string; foreclosure: { route: string; months: number; cost: number; estimate: boolean }; licence_register: string; notes: string[]; mechanics_lien: string }[];
  md_counties: string[]; owner_kinds: { key: string; label: string }[]; lien_status: { key: string; label: string }[]; scopes: { key: string; label: string; covers: string }[];
  interest_plans?: { key: string; label: string }[]; deals?: { key: string; label: string }[];
  limits: { arv: number; rate: number; points: number; term_months: number };
};
export type ArvChoice = { analysis_id: string; address: string; state?: string; arv: number; as_is?: number; sqft?: number; by?: string; at?: string };

export const uw = {
  config: () => api.get<UwConfig>("/uw/config"),
  list: () => api.get<{ items: UwRow[]; can_delete?: boolean }>("/uw/files"),
  arvFiles: () => api.get<{ items: ArvChoice[] }>("/uw/arv-files"),
  create: (facts: Facts, arv_analysis_id?: string) => api.post<UwFile>("/uw/files", { facts, arv_analysis_id }),
  get: (id: string) => api.get<UwFile>(`/uw/files/${id}`),
  remove: (id: string) => api.del<{ ok: boolean }>(`/uw/files/${id}`),
  setFacts: (id: string, facts: Facts) => api.patch<UwFile>(`/uw/files/${id}`, { facts }),
  fill: (id: string, key: string, values: Record<string, string | boolean>) => api.patch<UwFile>(`/uw/files/${id}/items/${key}`, { values }),
  sendBack: (id: string, key: string, reason: string) => api.patch<UwFile>(`/uw/files/${id}/items/${key}`, { status: "rejected", reason }),
  reopen: (id: string, key: string) => api.patch<UwFile>(`/uw/files/${id}/items/${key}`, { status: "open" }),
  confirm: (id: string, key: string, password: string, note?: string) => api.post<UwFile>(`/uw/files/${id}/items/${key}/confirm`, { password, note }),
  upload: (id: string, key: string, files: File[]) => { const f = new FormData(); files.forEach((x) => f.append("files", x)); return api.upload<UwFile & { job_id: string }>(`/uw/files/${id}/items/${key}/upload`, f); },
  paperUrl: (id: string, sha: string) => `/api/uw/files/${id}/papers/${sha}`,
  makeDocuments: (id: string) => api.post<UwFile>(`/uw/files/${id}/documents`),
  document: (id: string, key: string) => api.get<Doc>(`/uw/files/${id}/documents/${key}`),
  editDocument: (id: string, key: string, blocks: Block[]) => api.patch<UwFile & { document: Doc }>(`/uw/files/${id}/documents/${key}`, { blocks }),
  restoreDocument: (id: string, key: string) => api.patch<UwFile & { document: Doc }>(`/uw/files/${id}/documents/${key}`, { restore: true }),
  approveDocument: (id: string, key: string, approved: boolean) => api.patch<UwFile & { document: Doc }>(`/uw/files/${id}/documents/${key}`, { approved }),
  wordUrl: (id: string, key: string) => `/api/uw/files/${id}/documents/${key}/word`,
  zipUrl: (id: string) => `/api/uw/files/${id}/documents.zip`,
  photoUrl: (id: string, sha: string) => `/api/uw/files/${id}/photos/${sha}`,
  addPhotos: (id: string, files: File[]) => { const f = new FormData(); files.forEach((x) => f.append("files", x)); return api.upload<UwFile>(`/uw/files/${id}/photos`, f); },
  readPhotos: (id: string) => api.post<UwFile & { job_id: string }>(`/uw/files/${id}/photos/review`),
  allowLater: (id: string, key: string, password: string, note?: string) => api.post<UwFile>(`/uw/files/${id}/items/${key}/defer`, { password, note }),
  beforeClosingAgain: (id: string, key: string) => api.post<UwFile>(`/uw/files/${id}/items/${key}/defer`, { undo: true }),
  sign: (id: string) => api.post<UwFile>(`/uw/files/${id}/sign`),
  answer: (id: string, key: string, text: string) => api.post<UwFile>(`/uw/files/${id}/items/${key}/answer`, { text }),
  directory: (kind?: string) => api.get<{ items: Entry[]; kinds: Record<string, string>; can_edit: boolean }>(`/uw/directory${kind ? `?kind=${kind}` : ""}`),
  addEntry: (entry: Partial<Entry>) => api.post<Entry>("/uw/directory", { entry }),
  saveEntry: (id: string, entry: Partial<Entry>) => api.patch<Entry>(`/uw/directory/${id}`, { entry }),
  removeEntry: (id: string) => api.del<{ ok: boolean }>(`/uw/directory/${id}`),
};

export type StateSheet = {
  code: string; status: "proposed" | "approved"; proposed_by_name?: string; proposed_at?: string; approved_by_name?: string; approved_at?: string; cost_usd?: number;
  sheet: { name: string; instrument: string; instrument_must_have: string[]; trustee_rule?: string; foreclosure: { route: string; months: number; months_owner_occupied: number; cost: number; steps: string[] };
    redemption?: string; licence_register: string; lender_licence: string; rate_limits: string[]; recording_tax: { basis: string; percent_of_amount: number }; mechanics_lien: string;
    contract_must_have: string[]; notes: string[]; extra_lines: { key: string; name: string; label: string; why: string; party: string; when: string; required: boolean; needs_file: boolean }[];
    sources: { rule: string; citation: string; url: string }[]; unsure: string[] };
};
export const uwStates = {
  get: (code: string) => api.get<StateSheet>(`/uw/states/${code}`),
  propose: (code: string) => api.post<{ job_id: string; code: string }>(`/uw/states/${code}/propose`),
  approve: (code: string, password: string, drop: string[] = []) => api.post<StateSheet>(`/uw/states/${code}/approve`, { password, drop }),
};

/* The title company's papers: RKB collects them from the title company directly and reads them; Wes is never asked (8 Dec 2026). */
export const PARTY: Record<string, string> = { owner: "Owner", roi: "Wes · ROI Blocks", contractor: "Contractor", title: "Title papers · RKB collects from the title company", insurance: "Insurance agent", attorney: "RKB's attorney", rkb: "RKB" };
export const PARTY_ORDER = ["owner", "roi", "contractor", "title", "insurance", "attorney", "rkb"];

/** How a line stands, in the five words the pages use. */
export type LineState = "needed" | "check" | "back" | "done" | "confirmed";
export const lineState = (i: Item): LineState => (i.status === "ok" ? (i.confirmed ? "confirmed" : "done") : i.status === "received" ? "check" : i.status === "rejected" ? "back" : "needed");
export const isDone = (i: Item) => i.status === "ok";
export const LINE_ORDER: Record<LineState, number> = { back: 0, needed: 1, check: 2, done: 3, confirmed: 3 };

export const usd = (n?: number | string | null, cents = false) =>
  n === null || n === undefined || n === "" || Number.isNaN(Number(n)) ? "" : Number(n).toLocaleString("en-US", { style: "currency", currency: "USD", minimumFractionDigits: cents ? 2 : 0, maximumFractionDigits: cents ? 2 : 0 });
export const pct = (x?: number | null, d = 1) => (x === null || x === undefined ? "" : (x * 100).toFixed(d) + "%");
export const num = (n?: number | string | null) => (n === null || n === undefined || n === "" ? "" : Number(n).toLocaleString("en-US"));
export const errText = (e: unknown) => (e instanceof Error ? e.message : "Something went wrong");
/** A day from an ISO string, in US Eastern, as "20 Nov". */
export const day = (v?: string | null) => {
  if (!v) return "";
  const d = new Date(v);
  return Number.isNaN(d.getTime()) ? v : d.toLocaleDateString("en-GB", { day: "numeric", month: "short", timeZone: "America/New_York" });
};
