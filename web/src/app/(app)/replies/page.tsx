"use client";

/* To reply — the emails waiting for an answer, and nothing else on the page.
   In Rakesh Sir's login the list is split in two tabs (admin, 2026-12-15): the replies that are his,
   and the ones written for Manjunath Sir. Everyone else sees their own list, as before, with no tabs. */

import * as React from "react";
import { useQuery } from "@tanstack/react-query";
import { Reply } from "lucide-react";
import { api } from "@/lib/api";
import { Skeleton } from "@/components/ui";
import { PageBody, PageHead, View, Views } from "@/components/ds";
import { useUser } from "@/components/providers";
import { ReplyList, replyState } from "@/components/brain/replies";
import type { Draft } from "@/lib/brain";

type Tab = "rakesh" | "manjunath";

/** Whose list a reply is on, as the server says it (`for`: the people it was handed to, or written for). */
const forWhom = (d: Draft) => (d.for?.length ? d.for : [d.sender || "rakesh"]);
/** Manjunath Sir's tab: every reply on his list. A weekly-update question is on both lists, so it shows in both tabs. */
const isManjunath = (d: Draft) => forWhom(d).includes("manjunath");
/** Rakesh Sir's tab: every reply that is not Manjunath Sir's alone. */
const isRakesh = (d: Draft) => !isManjunath(d) || forWhom(d).includes("rakesh");

export default function RepliesPage() {
  const { user } = useUser();
  const q = useQuery({ queryKey: ["brain", "drafts", "ready"], queryFn: () => api.get<Draft[]>("/brain/drafts?status=ready"), refetchInterval: 120_000 });
  const all = q.data || [];
  const split = user?.user_id === "rakesh";
  const [tab, setTab] = React.useState<Tab>("rakesh");
  const mine = all.filter(isRakesh);
  const manju = all.filter(isManjunath);
  const rows = !split ? all : tab === "rakesh" ? mine : manju;
  const ready = rows.filter((d) => replyState(d).rank === 2).length;
  const rewrite = rows.filter((d) => replyState(d).rank === 0).length;
  return (
    <div>
      <PageHead icon={<Reply size={16} strokeWidth={1.6} />} crumbs={[{ label: "To reply" }]}>
        <span className="text-[12px] text-faint">A reply sent from Outlook closes its line by itself</span>
      </PageHead>
      <PageBody>
      {!q.isLoading && (split || all.length > 0) && (
        <Views>
          {split ? (
            <>
              <View active={tab === "rakesh"} count={mine.length} onClick={() => setTab("rakesh")}>Rakesh Sir</View>
              <View active={tab === "manjunath"} count={manju.length} onClick={() => setTab("manjunath")}>Manjunath Sir</View>
            </>
          ) : (
            <View active count={rows.length}>Waiting</View>
          )}
          <span className="flex-1" />
          {rows.length > 0 && (
            <span className="pr-2 text-[12px] text-faint tnum">{ready} ready to send · {rows.length - ready - rewrite} with points to check{rewrite > 0 && <> · <span className="text-critical">{rewrite} to rewrite</span></>}</span>
          )}
        </Views>
      )}
      {q.isLoading ? <div className="p-4 space-y-2"><Skeleton className="h-6" /><Skeleton className="h-6" /><Skeleton className="h-6" /></div> : <ReplyList drafts={rows} />}
      </PageBody>
    </div>
  );
}
