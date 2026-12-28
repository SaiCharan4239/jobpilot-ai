"use client";

import { Building2, FileText, Mail, Plane, Sparkles, type LucideIcon } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { toast } from "sonner";
import useSWR, { useSWRConfig } from "swr";
import { Button } from "@/components/ui/button";
import { LoadError, Loading, PageHeader } from "@/components/ui/page";
import { api, errorMessage, fetcher, type NotificationPage } from "@/lib/api";
import { cn, formatDate } from "@/lib/utils";

const ICONS: Record<string, LucideIcon> = { match: Sparkles, sponsorship: Plane, resume: FileText, search: Building2, email: Mail };
const PAGE = 30;

export default function NotificationsPage() {
  const [unreadOnly, setUnreadOnly] = useState(false);
  const [limit, setLimit] = useState(PAGE);
  const { data, error, mutate } = useSWR<NotificationPage>(`/notifications?limit=${limit}&unread_only=${unreadOnly}`, fetcher, {
    keepPreviousData: true,
    refreshInterval: 60_000,
  });
  const swr = useSWRConfig();
  if (error && !data) return <LoadError message={errorMessage(error)} retry={() => void mutate()} />;
  if (!data) return <Loading />;

  async function read(ids?: string[]) {
    try {
      await api("POST", "/notifications/read", { ids: ids ?? null });
      await swr.mutate((key) => typeof key === "string" && key.startsWith("/notifications"));
    } catch (caught) {
      toast.error(errorMessage(caught));
    }
  }

  return (
    <>
      <PageHeader title="Notifications" description={data.unread ? `${data.unread} unread` : "You have read everything."}>
        <Button variant="outline" aria-pressed={unreadOnly} onClick={() => setUnreadOnly(!unreadOnly)}>
          {unreadOnly ? "Show all" : "Show unread"}
        </Button>
        {data.unread > 0 && <Button onClick={() => read()}>Mark all as read</Button>}
      </PageHeader>
      {data.items.length ? (
        <ul className="divide-y border-y">
          {data.items.map((n) => {
            const Icon = ICONS[n.kind] ?? Sparkles;
            return (
              <li key={n.id} className="flex items-start gap-3 py-4 sm:px-3">
                <Icon className={cn("mt-0.5 size-5 shrink-0", n.read_at ? "text-muted-foreground" : "text-primary")} />
                <div className="min-w-0 flex-1">
                  <Link
                    href={n.link}
                    onClick={() => !n.read_at && void read([n.id])}
                    className={cn("break-words hover:text-primary", !n.read_at && "font-bold")}
                  >
                    {n.title}
                    {!n.read_at && <span className="sr-only"> (unread)</span>}
                  </Link>
                  {n.body && <p className="text-sm break-words text-muted-foreground">{n.body}</p>}
                  <p className="text-sm text-muted-foreground">{formatDate(n.created_at, true)}</p>
                </div>
                {!n.read_at && (
                  <Button variant="ghost" size="sm" onClick={() => read([n.id])} aria-label={`Mark as read: ${n.title}`}>
                    Mark as read
                  </Button>
                )}
              </li>
            );
          })}
        </ul>
      ) : (
        <p className="rounded-lg bg-muted p-6 text-muted-foreground">
          {unreadOnly ? "Nothing unread." : "Nothing yet. New matches, sponsorship and resumes that need your approval show up here."}
        </p>
      )}
      {data.total > data.items.length && (
        <Button variant="outline" className="mt-4" onClick={() => setLimit(Math.min(100, limit + PAGE))} hidden={limit >= 100}>
          Show older ones
        </Button>
      )}
    </>
  );
}
