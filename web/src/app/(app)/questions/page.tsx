"use client";

/* Ask ROI / Ask RKB (2026-12-16) — questions between RKB and ROI Blocks, written inside the system.
   RKB's logins see "Ask ROI", Wes's and Kelly's "Ask RKB". Every question is tied to one property or to
   General. Rakesh Sir and Shivansh see every conversation; everyone else the ones they are in. Each
   message is read into the property file like an email, at the 6 am and 11 am ET readings. */

import * as React from "react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { IconMessages as Messages, IconPlus as Plus, IconSend as Send } from "@tabler/icons-react";
import { api } from "@/lib/api";
import { Select, Skeleton, Textarea, Input } from "@/components/ui";
import { Btn, PageHead, View, Views } from "@/components/ds";
import { cn, fmtET } from "@/lib/utils";

type Person = { id: string; name: string; side: string };
type Thread = {
  thread_id: string; property_id: string; property: string; property_key: string; deal: { uw_file_id: string | null; address: string } | null;
  subject: string; from: Person; to: Person; people: Person[];
  count: number; last_by: Person | null; last_text: string; created_at: string; updated_at: string; unread: boolean; answered: boolean;
};
type Full = Thread & { messages: { id: string; by: Person; at: string; text: string }[]; can_write: boolean };
type Choice = { id: string; name: string; group: string; full?: string };
type List = { me: Person; label: string; sees_all: boolean; can_ask: Person[]; properties: Choice[]; threads: Thread[]; unread: number };
const GROUPS = ["Properties", "New deals", "General"];

/** The property list, in its three groups: the properties, the new deals (not yet properties), General. */
function Choices({ list }: { list: Choice[] }) {
  return <>{GROUPS.map((g) => {
    const rows = list.filter((p) => p.group === g);
    return rows.length ? <optgroup key={g} label={g}>{rows.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}</optgroup> : null;
  })}</>;
}

const KEY = ["brain", "ask"];

function Row({ t, active, onOpen }: { t: Thread; active: boolean; onOpen: () => void }) {
  return (
    <button type="button" onClick={onOpen}
      className={cn("w-full text-left px-4 py-2.5 border-b border-line-soft flex flex-col gap-0.5", active ? "bg-hover" : "hover:bg-fg/[0.03]")}>
      <div className="flex items-center gap-2 min-w-0">
        {t.unread && <span className="h-1.5 w-1.5 rounded-full bg-accent shrink-0" aria-label="Unread" />}
        <span className={cn("truncate text-[13px]", t.unread ? "font-semibold text-fg" : "text-fg")}>{t.subject}</span>
        <span className="ml-auto shrink-0 text-[11px] text-faint">{fmtET(t.updated_at, { weekday: false })}</span>
      </div>
      <div className="text-[12px] text-muted truncate">
        {t.from.name} → {t.to.name} · {t.property}
      </div>
      <div className="text-[12px] text-faint truncate">
        {t.last_by ? `${t.last_by.name}: ` : ""}{t.last_text}
      </div>
      {!t.answered && <span className="text-[11px] text-high">Not answered yet</span>}
    </button>
  );
}

function Conversation({ id, me }: { id: string; me: string }) {
  const qc = useQueryClient();
  const q = useQuery({ queryKey: [...KEY, id], queryFn: () => api.get<Full>(`/brain/ask/${id}`) });
  const [text, setText] = React.useState("");
  React.useEffect(() => { if (q.data) { qc.invalidateQueries({ queryKey: KEY, exact: true }); qc.invalidateQueries({ queryKey: ["brain", "ask-unread"] }); } }, [q.data?.thread_id]); // eslint-disable-line react-hooks/exhaustive-deps
  const send = useMutation({
    mutationFn: () => api.post<Full>(`/brain/ask/${id}/reply`, { text }),
    onSuccess: (d) => { setText(""); qc.setQueryData([...KEY, id], d); qc.invalidateQueries({ queryKey: KEY, exact: true }); },
  });
  if (q.isLoading) return <div className="p-6"><Skeleton className="h-40" /></div>;
  if (!q.data) return <div className="p-6 text-muted">This conversation could not be opened.</div>;
  const t = q.data;
  return (
    <div className="flex flex-col h-full min-h-0">
      <div className="px-6 py-3 border-b border-line-soft">
        <div className="text-[15px] font-semibold text-fg">{t.subject}</div>
        <div className="text-[12px] text-muted mt-0.5">
          {t.deal?.uw_file_id ? <Link href={`/underwriting/${t.deal.uw_file_id}`} className="hover:underline">{t.property}</Link>
            : t.property_id === "_general" ? t.property : <Link href={`/property/${t.property_id}`} className="hover:underline">{t.property}</Link>}
          {" · "}{t.people.map((p) => p.name).join(", ")}
        </div>
      </div>
      <div className="flex-1 min-h-0 overflow-y-auto px-6 py-4 flex flex-col gap-4">
        {t.messages.map((m) => (
          <div key={m.id} className="max-w-3xl">
            <div className="flex items-baseline gap-2">
              <span className={cn("text-[13px] font-medium", m.by.id === me ? "text-accent" : "text-fg")}>{m.by.name}</span>
              <span className="text-[11px] text-faint">{m.by.side === "roi" ? "ROI Blocks" : "RKB"} · {fmtET(m.at)}</span>
            </div>
            <div className="mt-1 text-[13px] text-fg whitespace-pre-wrap leading-relaxed">{m.text}</div>
          </div>
        ))}
      </div>
      {t.can_write ? (
        <div className="border-t border-line-soft px-6 py-3 flex flex-col gap-2">
          <Textarea value={text} onChange={(e) => setText(e.target.value)} rows={3} placeholder="Write a message…"
            onKeyDown={(e) => { if ((e.ctrlKey || e.metaKey) && e.key === "Enter" && text.trim()) send.mutate(); }} />
          <div className="flex items-center gap-2">
            <span className="text-[11px] text-faint">The system reads this like an email into {t.property}.</span>
            {send.isError && <span className="text-[12px] text-critical">Not sent: {(send.error as Error).message}</span>}
            <Btn variant="accent" className="ml-auto" disabled={!text.trim() || send.isPending} onClick={() => send.mutate()}>
              <Send size={14} /> {send.isPending ? "Sending…" : "Send"}
            </Btn>
          </div>
        </div>
      ) : (
        <div className="border-t border-line-soft px-6 py-3 text-[12px] text-faint">Only the people in this conversation answer in it.</div>
      )}
    </div>
  );
}

function NewQuestion({ list, onDone, initial = "" }: { list: List; onDone: (id: string) => void; initial?: string }) {
  const qc = useQueryClient();
  const [to, setTo] = React.useState(list.can_ask[0]?.id || "");
  const [pid, setPid] = React.useState(list.properties.some((p) => p.id === initial) ? initial : "");
  const [address, setAddress] = React.useState("");
  const [subject, setSubject] = React.useState("");
  const [text, setText] = React.useState("");
  const send = useMutation({
    mutationFn: () => api.post<Full>("/brain/ask", { to, property_id: pid, subject, text, address }),
    onSuccess: (d) => { qc.invalidateQueries({ queryKey: KEY, exact: true }); qc.setQueryData([...KEY, d.thread_id], d); onDone(d.thread_id); },
  });
  const ready = to && pid && text.trim() && (pid !== "new" || /\d/.test(address) && address.trim().length >= 5);
  return (
    <div className="px-6 py-5 max-w-2xl flex flex-col gap-4">
      <div className="text-[15px] font-semibold text-fg">New question</div>
      <label className="flex flex-col gap-1">
        <span className="text-[12px] text-muted">To</span>
        <Select value={to} onChange={(e) => setTo(e.target.value)}>
          {list.can_ask.map((p) => <option key={p.id} value={p.id}>{p.name}{p.side === "roi" ? " (ROI Blocks)" : " (RKB)"}</option>)}
        </Select>
      </label>
      <label className="flex flex-col gap-1">
        <span className="text-[12px] text-muted">Property</span>
        <Select value={pid} onChange={(e) => setPid(e.target.value)}>
          <option value="">Choose the property…</option>
          <Choices list={list.properties} />
        </Select>
      </label>
      {pid === "new" && (
        <label className="flex flex-col gap-1">
          <span className="text-[12px] text-muted">New property&rsquo;s address</span>
          <Input value={address} onChange={(e) => setAddress(e.target.value)} placeholder="House number, street, city" />
          <span className="text-[11px] text-faint">Not in the system yet: the conversation is kept under General with this address, until the deal becomes a property.</span>
        </label>
      )}
      <label className="flex flex-col gap-1">
        <span className="text-[12px] text-muted">Subject (optional)</span>
        <Input value={subject} onChange={(e) => setSubject(e.target.value)} placeholder="Taken from the question if left empty" />
      </label>
      <label className="flex flex-col gap-1">
        <span className="text-[12px] text-muted">Question</span>
        <Textarea value={text} onChange={(e) => setText(e.target.value)} rows={6} />
      </label>
      <div className="flex items-center gap-2">
        <span className="text-[11px] text-faint">The system reads every message like an email into the property&rsquo;s file.</span>
        {send.isError && <span className="text-[12px] text-critical">Not sent: {(send.error as Error).message}</span>}
        <Btn variant="accent" className="ml-auto" disabled={!ready || send.isPending} onClick={() => send.mutate()}>
          <Send size={14} /> {send.isPending ? "Sending…" : "Send question"}
        </Btn>
      </div>
    </div>
  );
}

function Questions() {
  const sp = useSearchParams();
  const router = useRouter();
  const open = sp.get("t") || "";
  const writing = sp.get("new") === "1";
  const [view, setView] = React.useState<"all" | "mine" | "unread" | "open">("all");
  const [pid, setPid] = React.useState(sp.get("deal") ? `uw:${sp.get("deal")}` : "");
  const q = useQuery({ queryKey: KEY, queryFn: () => api.get<List>("/brain/ask"), refetchInterval: 60_000 });
  const go = (params: string) => router.replace(`/questions${params}${sp.get("deal") && !params.includes("deal=") ? `&deal=${sp.get("deal")}` : ""}`);
  const label = q.data?.label || "Ask";
  const me = q.data?.me.id || "";
  const rows = (q.data?.threads || []).filter((t) =>
    (!pid || t.property_key === pid) &&
    (view === "all" || (view === "mine" && t.people.some((p) => p.id === me)) || (view === "unread" && t.unread) || (view === "open" && !t.answered)));
  return (
    <div className="h-screen flex flex-col">
      <PageHead icon={<Messages size={16} strokeWidth={1.6} />} crumbs={[{ label }]}>
        <Select value={pid} onChange={(e) => setPid(e.target.value)} className="w-60">
          <option value="">Every property</option>
          <Choices list={[...(q.data?.properties || []).filter((p) => p.id !== "new"),
            ...(q.data?.threads || []).filter((t) => t.property_key?.startsWith("new:")).map((t) => ({ id: t.property_key, name: t.deal?.address || "", group: "New deals" }))]
            .filter((p, i, all) => all.findIndex((x) => x.id === p.id) === i)} />
        </Select>
        <Btn variant="accent" onClick={() => go("?new=1")}><Plus size={14} /> New question</Btn>
      </PageHead>
      {q.isLoading ? <div className="p-6"><Skeleton className="h-40" /></div> : q.isError || !q.data ? (
        <div className="p-6 text-muted">{(q.error as Error)?.message || "Not open to this login."}</div>
      ) : (
        <div className="flex-1 min-h-0 flex">
          <div className="w-[380px] shrink-0 border-r border-line-soft flex flex-col min-h-0">
            <Views>
              <View active={view === "all"} count={q.data.threads.length} onClick={() => setView("all")}>{q.data.sees_all ? "Everyone" : "All"}</View>
              {q.data.sees_all && <View active={view === "mine"} onClick={() => setView("mine")}>Mine</View>}
              <View active={view === "unread"} count={q.data.unread || undefined} onClick={() => setView("unread")}>Unread</View>
              <View active={view === "open"} onClick={() => setView("open")}>Not answered</View>
            </Views>
            <div className="flex-1 min-h-0 overflow-y-auto">
              {rows.length === 0 ? <div className="px-4 py-6 text-[13px] text-faint">No conversations here yet.</div>
                : rows.map((t) => <Row key={t.thread_id} t={t} active={t.thread_id === open && !writing} onOpen={() => go(`?t=${t.thread_id}`)} />)}
            </div>
          </div>
          <div className="flex-1 min-w-0 min-h-0">
            {writing ? <NewQuestion list={q.data} initial={pid} onDone={(id) => go(`?t=${id}`)} />
              : open ? <Conversation key={open} id={open} me={me} />
              : <div className="p-8 text-[13px] text-faint max-w-md">
                  Choose a conversation, or press New question. {q.data.label === "Ask ROI" ? "Questions go to Wes and Kelly (and within RKB) here instead of by email" : "Questions go to RKB here instead of by email"};
                  each one is tied to a property and read into its file like an email.
                </div>}
          </div>
        </div>
      )}
    </div>
  );
}

export default function QuestionsPage() {
  return <React.Suspense fallback={<div className="p-8"><Skeleton className="h-40" /></div>}><Questions /></React.Suspense>;
}
