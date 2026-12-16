"use client";

import * as React from "react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Command } from "cmdk";
// The menu uses the same icon set as Twenty (Tabler), drawn thin, each in one of Twenty's own colours.
import { IconGavel as Gavel, IconTag as Tag, IconHome as LayoutGrid, IconBuildingSkyscraper as Building2, IconCheckbox as CheckSquare, IconInbox as Inbox, IconUsers as Users,
  IconMessageCircle as MessageSquare, IconSearch as Search, IconLogout as LogOut, IconMoon as Moon, IconSun as Sun, IconAlertTriangle as AlertTriangle, IconChevronRight as ChevronRight,
  IconHammer as HardHat, IconListCheck as ClipboardList, IconCertificate as FileBadge, IconCalculator as Calculator, IconArchive as Archive, IconChevronDown as ChevronDown,
  IconMail as Reply, IconReceipt as Receipt, IconHeartHandshake as Handshake, IconPhone as Phone, IconFileCheck as FileCheck, IconLoader2 as Spinner, IconMessages as Messages } from "@tabler/icons-react";
import { api } from "@/lib/api";
import { useUser } from "@/components/providers";
import { Kbd } from "@/components/ui";
import { PropertyMark, usePropertyColours } from "@/components/property-mark";
import { cn, initials, propertyLabel } from "@/lib/utils";
import type { PropertySummary } from "@/lib/types";

/* Follow-ups left the menu on 2026-11-26: a person's follow-ups are rows of the one "To do" list on Today
   (the page with everyone's is still at /chase, linked from that list).

   Three things: today, a chat that knows the files, and the replies waiting.
   The analysis tools follow. Everything the system used to show as its own
   screen (next steps, follow-ups, tasks, cards) now lives on the property file
   as open items; those screens stay reachable under "Older screens" — except the
   old follow-ups (reminders from before October), taken off the menu on 2026-11-18. */
/* Every place in the menu has its own colour on its icon (2026-11-26), so the eye finds it without reading.
   The colours are Twenty's own (the --t-color-* of its theme), the ones its menu uses. */
const TINT: Record<string, string> = {
  "/": "var(--t-color-blue)", "/today": "var(--t-color-blue)", "/replies": "var(--t-color-red)", "/team": "var(--t-color-purple)", "/bills": "var(--t-color-green)", "/weekly": "var(--t-color-amber)", "/chase": "var(--t-color-orange)",
  "/calls": "var(--t-color-turquoise)", "/brokers": "var(--t-color-pink)", "/ask": "var(--t-color-iris)", "/questions": "var(--t-color-blue)", "/arv": "var(--t-color-cyan)", "/underwriting": "var(--t-color-violet)",
  "/sold": "var(--t-color-bronze)", construction: "var(--t-color-orange)", market: "var(--t-color-green)", nonperforming: "var(--t-color-red)",
};
const tint = (key: string) => (TINT[key] ? { color: TINT[key] } : undefined);
/* The three lists of properties say what they are by their heading's colour (2026-11-26): the deals that are moving,
   Construction and On market, in our green; Foreclosure in red. The icon and the count take the same colour. */
const HEADING: Record<string, string> = { construction: "text-accent", market: "text-accent", nonperforming: "text-critical" };

const NAV = [
  { href: "/", label: "Today", icon: LayoutGrid },
  { href: "/replies", label: "To reply", icon: Reply },
  { href: "/team", label: "Team", icon: Users },
  { href: "/bills", label: "Bills", icon: Receipt },
  { href: "/weekly", label: "Weekly update", icon: HardHat },
  { href: "/calls", label: "Calls", icon: Phone },
  { href: "/brokers", label: "Brokers", icon: Handshake },
  { href: "/ask", label: "Ask", icon: MessageSquare },
  { href: "/questions", label: "Ask ROI", icon: Messages },
  { href: "/arv", label: "ARV & underwriting", icon: Calculator },
  { href: "/underwriting", label: "Underwriting", icon: FileCheck },
  { href: "/sold", label: "Sold deals", icon: Archive },
];
const OLDER_NAV = [
  { href: "/classic", label: "Old dashboard", icon: LayoutGrid },
  { href: "/next-steps", label: "Next steps", icon: ClipboardList },
  { href: "/tasks", label: "Tasks", icon: CheckSquare },
  { href: "/permits", label: "Permits", icon: FileBadge },
  { href: "/review", label: "Review", icon: Inbox },
  { href: "/people", label: "People", icon: Users },
];
// JP Sir and Manjunath Sir see what is theirs: today, the chat, their drafts.
const TEAM_NAV = [
  { href: "/", label: "Today", icon: LayoutGrid },
  { href: "/replies", label: "To reply", icon: Reply },
  { href: "/bills", label: "Bills", icon: Receipt },
  { href: "/weekly", label: "Weekly update", icon: HardHat },
  { href: "/calls", label: "Calls", icon: Phone },
  { href: "/ask", label: "Ask", icon: MessageSquare },
  { href: "/questions", label: "Ask ROI", icon: Messages },
];
/** Who has Ask ROI / Ask RKB (2026-12-16): Rakesh Sir, Shivansh, Manjunath Sir, Wes and Kelly. Not JP Sir. */
const ASKERS = ["rakesh", "shivansh", "manjunath", "wes", "kelly"];
const TEAM_OLDER_NAV = [
  { href: "/tasks", label: "My tasks", icon: CheckSquare },
];

/** Wes's and Kelly's login (2026-12-16): the same frame as RKB's, with what is theirs. The chat on their
 *  properties and General & portfolio (their own chats only), the money sheets to read, the weekly update
 *  with their questions to answer, their ARV files; the portal (next steps, bills and logs) as before. */
type Who = { side?: string; tools?: string[] } | null | undefined;
const isPartner = (user: Who) => !!user && user.side === "contractor" && (user.tools || []).includes("workspace");
function partnerNav(user: Who) {
  const tools = user?.tools || [];
  return [
    { href: "/today", label: "Today", icon: LayoutGrid },
    { href: "/weekly", label: "Weekly update", icon: HardHat },
    { href: "/ask", label: "Ask", icon: MessageSquare },
    { href: "/questions", label: "Ask RKB", icon: Messages },
    ...(tools.includes("arv") ? [{ href: "/arv", label: "ARV & underwriting", icon: Calculator }] : []),
    ...(tools.includes("underwriting") ? [{ href: "/underwriting", label: "Underwriting", icon: FileCheck }] : []),
    { href: "/portal", label: "Next steps, bills and logs", icon: ClipboardList },
  ];
}
function partnerMayOpen(user: Who, path: string): boolean {
  return ["/property/", "/today", "/weekly", "/ask", "/questions"].some((p) => path.startsWith(p)) || contractorMayOpen(user, path);
}

/** The tools a contractor account may be let into, and the one path each opens.
 *  A contractor session anywhere else under the RKB shell is sent to /portal. */
const CONTRACTOR_TOOL_PATHS: Record<string, string> = { arv: "/arv", underwriting: "/underwriting" };

function contractorMayOpen(user: { side?: string; tools?: string[] } | null | undefined, path: string): boolean {
  if (!user || user.side !== "contractor") return false;
  return (user.tools || []).some((t) => CONTRACTOR_TOOL_PATHS[t] && path.startsWith(CONTRACTOR_TOOL_PATHS[t]));
}

/** The frame a contractor sees inside an RKB system it has been granted (today:
 *  ARV). Same header as the portal — no sidebar, no property list, no jump
 *  palette — with a tab back to the sheet. Nothing from NAV is rendered. */

/* The side panel's lists. Until the stage of each deal has loaded the properties are
   shown as one plain list, so nothing jumps between headings. */
/* Every list is in alphabetical order by street name (2026-12-01), the house number and a N/S/E/W left aside:
   E 21st St, Bayshore Dr, N Durham St, Lane Pl, Marmon Ave… A property with news keeps its green mark but no longer jumps to the top. */
const streetKey = (label: string) => label.replace(/^\s*[\d-]+[a-z]?\s+/i, "").replace(/^(north|south|east|west|n|s|e|w|ne|nw|se|sw)\.?\s+/i, "").toLowerCase();
const byStreet = <T extends { label: string }>(list: T[]) => [...list].sort((a, b) => streetKey(a.label).localeCompare(streetKey(b.label), undefined, { numeric: true }) || a.label.localeCompare(b.label));

function propertyGroups(props: { property_id: string; address: string }[], groups?: Record<string, string>) {
  const rows = byStreet(props.map((p) => ({ id: p.property_id, label: p.address })));
  const general = { key: "general", label: "Portfolio", icon: Building2, rows: [{ id: "_general", label: "General & portfolio" }] };
  if (!groups) return [{ key: "all", label: "Properties", icon: Building2, rows }, general];
  const of = (k: string) => rows.filter((r) => (groups[r.id] || "construction") === k);
  return [
    { key: "construction", label: "Construction", icon: HardHat, rows: of("construction") },
    { key: "market", label: "On market", icon: Tag, rows: of("market") },
    // The deals RKB is collecting through lawyers or the courts ("non-performing" in the data).
    { key: "nonperforming", label: "Foreclosure", icon: Gavel, rows: of("nonperforming") },
    { key: "sold", label: "Sold", icon: Archive, rows: of("sold") },
    general,
  ].filter((g) => g.rows.length > 0);
}

function ContractorFrame({ children, path }: { children: React.ReactNode; path: string }) {
  const { user } = useUser();
  const qc = useQueryClient();
  const tabs = [{ href: "/portal", label: "Next steps" }, ...(user?.tools || []).filter((t) => CONTRACTOR_TOOL_PATHS[t]).map((t) => ({ href: CONTRACTOR_TOOL_PATHS[t], label: t === "arv" ? "ARV & underwriting" : t === "underwriting" ? "Underwriting" : t }))];
  return (
    <div className="min-h-screen bg-bg">
      <header className="sticky top-0 z-20 border-b border-line bg-elev/90 backdrop-blur">
        <div className="mx-auto max-w-6xl px-4 h-14 flex items-center gap-3">
          <div className="h-8 w-8 rounded-xl bg-[#1F3550] text-white grid place-items-center font-bold text-sm">R</div>
          <div className="min-w-0">
            <div className="text-[13px] font-semibold tracking-tight leading-none">RKB Consulting Group</div>
            <div className="text-[11px] text-faint mt-0.5 truncate">{user?.org_name || "ROI Blocks"} · signed in as {user?.name}</div>
          </div>
          <nav className="ml-4 flex gap-1 text-xs">
            {tabs.map((t) => <Link key={t.href} href={t.href} className={cn("h-8 px-3 rounded-lg flex items-center", path.startsWith(t.href) ? "bg-[#1F3550] text-white" : "text-muted hover:bg-sunken")}>{t.label}</Link>)}
          </nav>
          <div className="flex-1" />
          <button onClick={async () => { await api.post("/auth/logout").catch(() => {}); qc.clear(); window.location.assign("/login"); }} className="h-8 px-2.5 rounded-lg text-xs text-muted hover:bg-sunken flex items-center gap-1.5" title="Sign out">
            <LogOut size={14} /> Sign out
          </button>
        </div>
      </header>
      <main className="min-w-0 min-h-screen flex flex-col">{children}</main>
    </div>
  );
}

/* The frame (2026-11-26): the grey frame fills the window; the menu sits on it at the left; the page is one
   white pane that scrolls by itself. The side panel's text is larger than the page's (2026-12-01: 14px rows, 32px tall). */
const ROW = "h-8 px-2 rounded flex items-center gap-2 text-[14px] transition-colors";
const COUNT = "ml-auto text-[12.5px] font-normal tnum";
/* The side panel can be made wider or narrower by dragging its right edge (2026-12-01); the width is kept for next time. */
const PANEL = { min: 200, max: 480, start: 264, key: "mt-side-width" };
function usePanelWidth() {
  const [w, setW] = React.useState(PANEL.start);
  React.useEffect(() => {
    try { const v = Number(localStorage.getItem(PANEL.key)); if (v >= PANEL.min && v <= PANEL.max) setW(v); } catch { /* the default width */ } // eslint-disable-line react-hooks/set-state-in-effect
  }, []);
  const drag = (e: React.PointerEvent) => {
    e.preventDefault();
    const x0 = e.clientX, w0 = w;
    let last = w0;
    const move = (ev: PointerEvent) => { last = Math.min(PANEL.max, Math.max(PANEL.min, w0 + ev.clientX - x0)); setW(last); };
    const up = () => {
      window.removeEventListener("pointermove", move); window.removeEventListener("pointerup", up);
      document.body.style.cursor = ""; document.body.style.userSelect = "";
      try { localStorage.setItem(PANEL.key, String(last)); } catch { /* kept for this visit only */ }
    };
    document.body.style.cursor = "col-resize"; document.body.style.userSelect = "none";
    window.addEventListener("pointermove", move); window.addEventListener("pointerup", up);
  };
  const reset = () => { setW(PANEL.start); try { localStorage.removeItem(PANEL.key); } catch { /* nothing kept */ } };
  return { w, drag, reset };
}
/* The place a person is in must be seen at a glance (2026-11-26: "it is not seen which is selected"): a soft green
   row with a green bar on its left edge and its name in medium weight. A 5% grey on this near-white panel could not be seen. */
const ACTIVE = "bg-accent-soft font-medium shadow-[inset_3px_0_0_var(--accent)]";

export function AppShell({ children }: { children: React.ReactNode }) {
  const { user, loading } = useUser();
  const router = useRouter();
  const path = usePathname();
  const qc = useQueryClient();
  const [palette, setPalette] = React.useState(false);
  const rkb = !!user && user.side !== "contractor";
  const partner = isPartner(user);
  const inside = rkb || partner;           // the RKB frame: RKB, or Wes's and Kelly's login
  const contractorHere = !partner && contractorMayOpen(user, path);
  const props = useQuery({ queryKey: ["properties"], queryFn: () => api.get<PropertySummary[]>("/properties"), enabled: inside, staleTime: 5 * 60_000 });
  // What happened lately: puts those properties first in their list, with a green mark until this person opens them.
  // And this person's own questions in a property's chat: running (a spinner), or answered and not yet opened (bold).
  const recent = useQuery({ queryKey: ["brain", "recent"], queryFn: () => api.get<{ recent: Record<string, string>; unseen: string[]; asking?: string[]; answered?: string[] }>("/brain/recent"), enabled: inside, staleTime: 3_000,
    refetchInterval: (query) => ((query.state.data?.asking?.length ?? 0) > 0 ? 4_000 : 60_000) });
  const panel = usePanelWidth();
  // The frame only needs the review badge and the degrade banner — a 200-byte call, not the whole dashboard.
  const dash = useQuery({ queryKey: ["shell"], queryFn: () => api.get<{ unplaced: number; degrades: string[]; answering?: { property_id: string | null; question: string; job_id: string }[] }>("/shell"), enabled: rkb, staleTime: 5 * 60_000,
    // Poll while any answer is running so the sidebar spinner clears on its own.
    refetchInterval: (query) => ((query.state.data?.answering?.length ?? 0) > 0 ? 15_000 : false) });
  const counts = useQuery({ queryKey: ["brain", "counts"], queryFn: () => api.get<{ drafts: number; bills?: number; open: Record<string, number>; groups?: Record<string, string>; market_days?: Record<string, number | null>; followups?: number | null; followups_high?: number | null }>("/brain/counts"), enabled: inside, staleTime: 60_000, refetchInterval: 120_000 });
  const askUnread = useQuery({ queryKey: ["brain", "ask-unread"], queryFn: () => api.get<{ unread: number }>("/brain/ask/unread"), enabled: inside && ASKERS.includes(user?.user_id || ""), staleTime: 30_000, refetchInterval: 60_000 });
  const [older, setOlder] = React.useState(false);
  const colourOf = usePropertyColours();

  React.useEffect(() => { if (!loading && !user) router.replace("/login"); }, [loading, user, router]);
  // A contractor session has nothing here (the server refuses every RKB route
  // anyway) — except a system it has been granted (ARV for Wes, 2026-10-27),
  // which it gets inside its own frame. Everything else sends it home.
  React.useEffect(() => {
    if (user?.side !== "contractor") return;
    if (isPartner(user)) { if (!partnerMayOpen(user, path)) router.replace("/today"); }        // Wes and Kelly: their screens; home is Today (since 16 Dec)
    else if (!contractorMayOpen(user, path)) router.replace("/portal");
  }, [user, path, router]);
  React.useEffect(() => {
    if (!rkb) return;
    const onKey = (e: KeyboardEvent) => { if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") { e.preventDefault(); setPalette((v) => !v); } };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [rkb]);

  if (!loading && user && contractorHere) return <ContractorFrame path={path}>{children}</ContractorFrame>;
  if (loading || !user || !inside || (partner && !partnerMayOpen(user, path))) return <div className="min-h-screen grid place-items-center text-muted text-sm">Loading…</div>;
  const unplaced = dash.data?.unplaced || 0;
  const ceo = user.role === "ceo";
  const nav = (partner ? partnerNav(user) : ceo ? NAV : TEAM_NAV).filter((n) => n.href !== "/questions" || ASKERS.includes(user.user_id));
  const olderNav = partner ? [] : ceo ? OLDER_NAV : TEAM_OLDER_NAV;
  const olderActive = olderNav.some((n) => path.startsWith(n.href));
  const toggleTheme = () => { const d = !document.documentElement.classList.contains("dark"); document.documentElement.classList.toggle("dark", d); localStorage.setItem("mt-theme", d ? "dark" : "light"); };

  return (
    <div className="h-screen flex overflow-hidden bg-elev text-[13px]">
      <aside style={{ width: panel.w }} className="relative shrink-0 flex flex-col bg-bg border-r border-line-soft">
        {/* Drag to make the panel wider or narrower; a double-click puts it back. */}
        <div role="separator" aria-orientation="vertical" aria-label="Side panel width" title="Drag to resize · double-click to reset" onPointerDown={panel.drag} onDoubleClick={panel.reset}
          className="absolute inset-y-0 -right-1 z-10 w-2 cursor-col-resize hover:bg-accent/30 active:bg-accent/40 transition-colors" />
        <div className="h-12 shrink-0 px-3 flex items-center gap-2">
          <div className="h-5 w-5 rounded bg-accent text-white grid place-items-center text-[11px] font-semibold">M</div>
          <span className="text-[14px] font-semibold">MangoTree</span>
          <span className="ml-auto text-[11px] text-faint">{partner ? "ROI Blocks" : "RKB"}</span>
        </div>
        {/* One scrolling body for the menu and the property lists (2026-10-27): with eighteen
            properties a fixed menu left the lists a few rows tall. The name on top and the
            person at the bottom stay in place; everything between scrolls together. */}
        <div className="flex-1 min-h-0 overflow-y-auto overscroll-contain px-2 pb-2">
          <nav className="flex flex-col gap-0.5">
            {rkb && (
              <button type="button" onClick={() => setPalette(true)} className={cn(ROW, "w-full text-fg hover:bg-fg/[0.04]")}>
                <Search size={16} strokeWidth={1.6} /> <span>Jump to</span> <span className="ml-auto text-[11px] font-normal text-faint/80">Ctrl K</span>
              </button>
            )}
            {nav.map(({ href, label, icon: Icon }) => {
              const active = href === "/" ? path === "/" : path.startsWith(href);
              const n = href === "/replies" ? counts.data?.drafts : href === "/chase" ? counts.data?.followups : href === "/bills" ? counts.data?.bills : href === "/questions" ? askUnread.data?.unread : 0;
              return (
                <Link key={href} href={href} className={cn(ROW, "text-fg", active ? ACTIVE : "hover:bg-fg/[0.04]")}>
                  <Icon size={18} strokeWidth={1.6} style={tint(href)} /> <span className="truncate">{label}</span>
                  {(n || 0) > 0 && <span title={href === "/chase" ? "Follow-ups waiting for you" : undefined} className={cn(COUNT, href === "/chase" && (counts.data?.followups_high || 0) > 0 ? "text-critical font-medium" : "text-faint")}>{n}</span>}
                </Link>
              );
            })}
          </nav>
          {/* The properties, sorted by where each deal stands (2026-11-13): under construction,
              on the market (with the days since it was listed), and in foreclosure — the ones
              RKB is collecting through lawyers or the courts. The sorting comes from the same
              reading that draws the progress bar on the property's page. */}
          {inside && propertyGroups(props.data || [], counts.data?.groups).map((g) => (
            <React.Fragment key={g.key}>
              <div className={cn("mt-3 h-8 px-2 flex items-center gap-1.5 text-[13px] font-medium", HEADING[g.key] || "text-faint")}>
                <g.icon size={16} strokeWidth={1.6} style={HEADING[g.key] ? undefined : tint(g.key)} /> <span>{g.label}</span> <span className={cn(COUNT, "text-[12px]")}>{g.rows.length}</span>
              </div>
              <nav className="flex flex-col gap-0.5">
                {g.rows.map((p) => {
                  const active = path === `/property/${p.id}` || path.startsWith(`/property/${p.id}/`);
                  const days = g.key === "market" ? counts.data?.market_days?.[p.id] : undefined;
                  // Something happened here in the last two days and this person has not opened the property since: a green mark until they do.
                  const fresh = (g.key === "construction" || g.key === "market") && !!recent.data?.unseen?.includes(p.id);
                  // A question of this person's is being answered here (spinner), or was answered since they last had it open (bold, as Claude does).
                  const asking = !!recent.data?.asking?.includes(p.id);
                  const answered = !active && !asking && !!recent.data?.answered?.includes(p.id);
                  return (
                    <Link key={p.id} href={`/property/${p.id}`} className={cn(ROW, "text-fg", active ? ACTIVE : "hover:bg-fg/[0.04]")}>
                      <PropertyMark label={p.label} colour={colourOf(p.id)} />
                      <span className={cn("truncate flex-1", answered && "font-semibold")} title={answered ? "Your question here has been answered" : undefined}>{p.label}</span>
                      {asking && <Spinner size={14} strokeWidth={1.8} className="shrink-0 animate-spin text-accent" aria-label="Answering your question" />}
                      {fresh && <span title="New since you last opened it" className="h-1.5 w-1.5 shrink-0 rounded-full bg-good" />}
                      {days != null && <span title={`${days} day${days === 1 ? "" : "s"} on the market`} className="text-[12px] font-normal text-faint tnum shrink-0">{days}d</span>}
                    </Link>
                  );
                })}
              </nav>
            </React.Fragment>
          ))}
          {olderNav.length > 0 && (
            <button type="button" onClick={() => setOlder((v) => !v)} className="mt-3 h-7 w-full px-2 flex items-center gap-1.5 text-[11px] font-semibold text-faint hover:text-muted">
              <ChevronDown size={14} strokeWidth={1.6} className={cn("transition", !(older || olderActive) && "-rotate-90")} /> Older screens
            </button>
          )}
          {(older || olderActive) && (
            <nav className="flex flex-col gap-0.5">
              {olderNav.map(({ href, label, icon: Icon }) => (
                <Link key={href} href={href} className={cn(ROW, path.startsWith(href) ? cn(ACTIVE, "text-fg") : "text-faint hover:bg-fg/[0.04] hover:text-fg")}>
                  <Icon size={16} strokeWidth={1.6} /> <span className="truncate">{label}</span>
                  {href === "/review" && unplaced > 0 && <span className={cn(COUNT, "text-high font-medium")}>{unplaced}</span>}
                </Link>
              ))}
            </nav>
          )}
        </div>
        <div className="h-12 shrink-0 px-3 flex items-center gap-2">
          <div className="h-6 w-6 shrink-0 rounded-full bg-accent-soft text-accent grid place-items-center text-[10px] font-semibold">{initials(user.full_name || user.name)}</div>
          <div className="min-w-0 flex-1 text-[14px] font-medium truncate" title={user.role}>{user.name}</div>
          <button onClick={toggleTheme} className="h-6 w-6 grid place-items-center rounded text-faint hover:bg-fg/[0.06] hover:text-fg" title="Light or dark"><Sun size={16} strokeWidth={1.6} className="dark:hidden" /><Moon size={16} strokeWidth={1.6} className="hidden dark:block" /></button>
          <button onClick={async () => { await api.post("/auth/logout").catch(() => {}); qc.clear(); window.location.assign("/login"); }} className="h-6 w-6 grid place-items-center rounded text-faint hover:bg-fg/[0.06] hover:text-fg" title="Sign out"><LogOut size={16} strokeWidth={1.6} /></button>
        </div>
      </aside>

      {/* The page area: plain white beside the menu, and it scrolls by itself. */}
      <main className="flex-1 min-w-0">
        <div className="h-full overflow-auto">
          {(dash.data?.degrades?.length ?? 0) > 0 && (
            <div className="bg-high-soft text-high text-[12px] px-4 py-2 flex items-center gap-2"><AlertTriangle size={14} /> {(dash.data?.degrades || []).join(" · ")}</div>
          )}
          <div key={path} className="page-area min-h-full">{children}</div>
        </div>
      </main>
      {rkb && <Palette open={palette} onOpenChange={setPalette} properties={props.data || []} nav={nav} />}
    </div>
  );
}

function Palette({ open, onOpenChange, properties, nav }: { open: boolean; onOpenChange: (v: boolean) => void; properties: PropertySummary[]; nav: typeof NAV }) {
  const router = useRouter();
  const [q, setQ] = React.useState("");
  const remote = useQuery({ queryKey: ["quick", q], queryFn: () => api.get<any>(`/search/quick?q=${encodeURIComponent(q)}`), enabled: open && q.length >= 2 });
  const go = (href: string) => { onOpenChange(false); setQ(""); router.push(href); };
  return (
    <Command.Dialog open={open} onOpenChange={onOpenChange} label="Jump to" className="fixed inset-0 z-50" overlayClassName="fixed inset-0 bg-black/30 backdrop-blur-[2px]"
      contentClassName="fixed left-1/2 top-[18%] -translate-x-1/2 w-[calc(100vw-2rem)] max-w-xl bg-elev border border-line rounded-lg shadow-[var(--shadow)] overflow-hidden">
      <div className="flex items-center gap-2 px-4 border-b border-line"><Search size={16} strokeWidth={1.6} className="text-faint" /><Command.Input value={q} onValueChange={setQ} placeholder="Property, person, document, or a question…" className="h-12 flex-1 bg-transparent text-[13px] outline-none placeholder:text-faint" /><Kbd>esc</Kbd></div>
      <Command.List className="max-h-[380px] overflow-y-auto p-2">
        <Command.Empty className="px-3 py-6 text-center text-[13px] text-muted">Nothing yet — keep typing.</Command.Empty>
        {q.length > 6 && <Command.Group heading="Ask" className="text-[11px] font-semibold text-faint px-2 pt-2 pb-1"><Item onSelect={() => go(`/ask?q=${encodeURIComponent(q)}`)} icon={MessageSquare} label={`Ask: “${q}”`} sub="Ask across every property" /></Command.Group>}
        <Command.Group heading="Go to" className="text-[11px] font-semibold text-faint px-2 pt-2 pb-1">
          {nav.map((n) => <Item key={n.href} onSelect={() => go(n.href)} icon={n.icon} label={n.label} />)}
        </Command.Group>
        <Command.Group heading="Properties" className="text-[11px] font-semibold text-faint px-2 pt-2 pb-1">
          {properties.map((p) => <Item key={p.property_id} value={`${p.address} ${p.property_id}`} onSelect={() => go(`/property/${p.property_id}`)} icon={Building2} label={p.address} sub={propertyLabel(p.property_id)} />)}
        </Command.Group>
        {remote.data?.results?.filter((r: any) => r.kind !== "property").length > 0 && (
          <Command.Group heading="People & documents" className="text-[11px] font-semibold text-faint px-2 pt-2 pb-1">
            {remote.data.results.filter((r: any) => r.kind !== "property").map((r: any) => (
              <Item key={r.kind + r.id} value={r.label} onSelect={() => go(r.kind === "person" ? `/people/${r.id}` : `/document/${r.id}`)} icon={r.kind === "person" ? Users : Search} label={r.label} sub={r.sub} />
            ))}
          </Command.Group>
        )}
      </Command.List>
    </Command.Dialog>
  );
}

function Item({ onSelect, icon: Icon, label, sub, value }: { onSelect: () => void; icon: any; label: string; sub?: string; value?: string }) {
  return (
    <Command.Item value={value || label} onSelect={onSelect} className="flex items-center gap-2 px-2 h-8 rounded text-[13px] font-normal text-fg cursor-pointer data-[selected=true]:bg-hover">
      <Icon size={16} strokeWidth={1.6} className="text-faint" /><span className="flex-1 truncate">{label}</span>{sub && <span className="text-[12px] text-faint truncate max-w-[40%]">{sub}</span>}<ChevronRight size={14} className="text-faint" />
    </Command.Item>
  );
}
