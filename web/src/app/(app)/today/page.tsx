"use client";

/* Today for Wes's and Kelly's login (2026-12-16): their own to-dos from RKB, only those added from 16 Dec on.
   They do not tick a to-do done: they answer it, and the system reads the answer like their email at the 6 am and
   11 am ET readings, closing the to-do when the answer settles it or saying in it what is still to be shown. */

import * as React from "react";
import Link from "next/link";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { IconHome as Home, IconSend as Send } from "@tabler/icons-react";
import { api } from "@/lib/api";
import { Skeleton, Textarea } from "@/components/ui";
import { Btn, PageHead } from "@/components/ds";
import { cn, fmtDay, fmtET } from "@/lib/utils";

type Answer = { text: string; at: string; by_name?: string } | null;
type Todo = {
  property_id: string; property: string; id: string; title: string; detail: string; kind: string; due: string | null; added_at: string;
  late: boolean; status: string; closed_at: string | null; closed_note: string; answer: Answer;
};
type Data = { open: Todo[]; done: Todo[]; since: string };
const KEY = ["brain", "partner-today"];
const KIND: Record<string, string> = { waiting: "RKB is waiting on you", action: "To do", decision: "Decision", reply: "Reply" };

function Row({ t }: { t: Todo }) {
  const qc = useQueryClient();
  const [editing, setEditing] = React.useState(!t.answer);
  const [text, setText] = React.useState(t.answer?.text || "");
  const send = useMutation({
    mutationFn: () => api.post("/brain/partner/today/answer", { property_id: t.property_id, item_id: t.id, text }),
    onSuccess: () => { setEditing(false); qc.invalidateQueries({ queryKey: KEY }); },
  });
  return (
    <div className="px-5 py-4 border-b border-line-soft">
      <div className="flex items-baseline gap-2 flex-wrap">
        <span className="text-[14px] font-medium text-fg">{t.title}</span>
        {t.late && <span className="text-[11px] font-medium text-critical">Late</span>}
      </div>
      <div className="text-[12px] text-muted mt-0.5">
        {t.property_id === "_general" ? t.property : <Link href={`/property/${t.property_id}`} className="hover:underline">{t.property}</Link>}
        {" · "}{KIND[t.kind] || t.kind}{t.due ? ` · due ${fmtDay(t.due, "EEE d MMM")}` : ""}{" · added "}{fmtET(t.added_at, { weekday: false })}
      </div>
      {t.detail && <div className="text-[13px] text-fg mt-2 leading-relaxed max-w-3xl">{t.detail}</div>}
      {t.status === "open" && (
        <div className="mt-3 max-w-3xl">
          {editing ? (
            <div className="flex flex-col gap-2">
              <Textarea value={text} onChange={(e) => setText(e.target.value)} rows={3} placeholder="Your answer: what was done, or the date, number or document asked for…" />
              <div className="flex items-center gap-2">
                <span className="text-[11px] text-faint">Read like your email at 6 am and 11 am ET; the to-do closes when your answer settles it.</span>
                {send.isError && <span className="text-[12px] text-critical">Not saved: {(send.error as Error).message}</span>}
                {t.answer && <Btn variant="ghost" size="sm" onClick={() => { setEditing(false); setText(t.answer?.text || ""); }}>Cancel</Btn>}
                <Btn variant="accent" size="sm" className="ml-auto" disabled={!text.trim() || send.isPending} onClick={() => send.mutate()}>
                  <Send size={13} /> {send.isPending ? "Saving…" : "Send answer"}
                </Btn>
              </div>
            </div>
          ) : t.answer && (
            <div className="rounded-md bg-sunken px-3 py-2">
              <div className="text-[11px] text-faint">Your answer · {fmtET(t.answer.at)} · waiting for the next reading</div>
              <div className="text-[13px] text-fg whitespace-pre-wrap mt-0.5">{t.answer.text}</div>
              <button type="button" className="text-[12px] text-accent hover:underline mt-1" onClick={() => setEditing(true)}>Change the answer</button>
            </div>
          )}
        </div>
      )}
      {t.status !== "open" && (
        <div className="mt-2 text-[12px] text-muted">Closed {fmtET(t.closed_at, { weekday: false })}{t.closed_note ? ` — ${t.closed_note}` : ""}</div>
      )}
    </div>
  );
}

export default function TodayPage() {
  const q = useQuery({ queryKey: KEY, queryFn: () => api.get<Data>("/brain/partner/today"), refetchInterval: 120_000 });
  return (
    <div>
      <PageHead icon={<Home size={16} strokeWidth={1.6} />} crumbs={[{ label: "Today" }]}>
        <span className="text-[12px] text-faint">Your to-dos from RKB since {q.data ? fmtDay(q.data.since, "d MMM") : "16 Dec"} · times are US Eastern</span>
      </PageHead>
      {q.isLoading ? <div className="p-6"><Skeleton className="h-40" /></div> : !q.data ? (
        <div className="p-6 text-muted">{(q.error as Error)?.message || "This page could not be opened."}</div>
      ) : (
        <div className="max-w-5xl">
          <div className="px-5 pt-5 pb-2 text-[13px] font-semibold text-fg">To do <span className="font-normal text-faint">{q.data.open.length}</span></div>
          {q.data.open.length === 0
            ? <div className={cn("px-5 py-4 text-[13px] text-faint")}>Nothing for you right now. New to-dos appear here as RKB&rsquo;s readings add them.</div>
            : q.data.open.map((t) => <Row key={`${t.property_id}|${t.id}`} t={t} />)}
          {q.data.done.length > 0 && <>
            <div className="px-5 pt-6 pb-2 text-[13px] font-semibold text-fg">Done in the last 14 days <span className="font-normal text-faint">{q.data.done.length}</span></div>
            {q.data.done.map((t) => <Row key={`${t.property_id}|${t.id}`} t={t} />)}
          </>}
        </div>
      )}
    </div>
  );
}
