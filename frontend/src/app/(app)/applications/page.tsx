"use client";

import Link from "next/link";
import useSWR from "swr";
import { Button } from "@/components/ui/button";
import { Badge, LoadError, Loading, PageHeader } from "@/components/ui/page";
import { errorMessage, fetcher, type Application, type ApplySettings } from "@/lib/api";
import { NEEDS_YOU, refreshFor, STATUS, WORKING } from "@/lib/applications";
import { formatDate } from "@/lib/utils";

export default function ApplicationsPage() {
  const { data, error, mutate } = useSWR<Application[]>("/applications", fetcher, {
    refreshInterval: (list) => refreshFor((list ?? []).map((a) => a.status)),
  });
  const settings = useSWR<ApplySettings>("/apply-settings", fetcher);
  if (error && !data) return <LoadError message={errorMessage(error)} retry={() => void mutate()} />;
  if (!data) return <Loading />;
  const groups = [
    { title: "Needs you", list: data.filter((a) => NEEDS_YOU.includes(a.status)) },
    { title: "In progress", list: data.filter((a) => WORKING.includes(a.status)) },
    { title: "Sent", list: data.filter((a) => a.status === "submitted") },
    { title: "Cancelled", list: data.filter((a) => a.status === "cancelled") },
  ].filter((g) => g.list.length);
  const s = settings.data;

  return (
    <>
      <PageHeader title="Applications" description="JobPilot fills in the form, checks every answer and sends it. It asks only when it cannot know something.">
        <Button asChild variant="outline">
          <Link href="/applications/settings">How JobPilot applies</Link>
        </Button>
      </PageHeader>
      {s && !s.worker_running && <WorkerNote />}
      {s && (
        <p className="mb-8 rounded-md bg-muted px-4 py-3 text-sm">
          {s.automatic
            ? `Automatic applying is on: jobs with a match of ${s.min_score}% or more, up to ${s.daily_limit} in 24 hours. ${s.sent_today} so far.`
            : "Automatic applying is off. JobPilot applies when you press “Apply for me” on a job."}
        </p>
      )}
      {!data.length && (
        <div className="grid justify-items-start gap-3 rounded-lg border p-6">
          <p>No applications yet.</p>
          <Button asChild>
            <Link href="/jobs?preferred=true">See matching jobs</Link>
          </Button>
        </div>
      )}
      {groups.map(({ title, list }) => (
        <section key={title} className="mb-10">
          <h2 className="text-lg font-bold">
            {title} <span className="font-normal text-muted-foreground">{list.length}</span>
          </h2>
          <ul className="mt-2 divide-y border-y">
            {list.map((a) => (
              <li key={a.id} className="relative flex items-start justify-between gap-4 py-3.5">
                <div className="min-w-0">
                  <Link href={`/applications/${a.id}`} className="font-semibold break-words after:absolute after:inset-0 hover:text-primary">
                    {a.title}
                  </Link>
                  <p className="text-sm text-muted-foreground">
                    {a.company}, {formatDate(a.submitted_at ?? a.updated_at, true)}
                    {a.automatic && ", automatic"}
                  </p>
                  {a.message && <p className="mt-1 text-sm">{a.message}</p>}
                </div>
                <Badge tone={STATUS[a.status].tone}>{STATUS[a.status].label}</Badge>
              </li>
            ))}
          </ul>
        </section>
      ))}
    </>
  );
}

function WorkerNote() {
  return (
    <p role="alert" className="mb-4 rounded-md bg-destructive/12 px-4 py-3 text-sm text-destructive">
      The background service is not running, so no application is sent at the moment. If you just started JobPilot, wait a minute.
      Otherwise start it again with <code>docker compose up</code>.
    </p>
  );
}
