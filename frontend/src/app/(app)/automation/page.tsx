"use client";

import { Plus } from "lucide-react";
import Link from "next/link";
import { useState, type ReactNode } from "react";
import { toast } from "sonner";
import useSWR from "swr";
import { ScheduleForm, toInput } from "@/components/schedule-form";
import { TimezoneSetting } from "@/components/timezone";
import { Button } from "@/components/ui/button";
import { Confirm, Dialog } from "@/components/ui/dialog";
import { Badge, LoadError, Loading, PageHeader, Section } from "@/components/ui/page";
import { api, errorMessage, fetcher, type Automation, type Company, type DiscoveryRun, type Schedule } from "@/lib/api";
import { countryName } from "@/lib/reference";
import { describeTimes } from "@/lib/timezone";
import { formatDate, formatIn } from "@/lib/utils";

const MAX_SCHEDULES = 5;

export default function AutomationPage() {
  const automation = useSWR<Automation>("/automation", fetcher, { refreshInterval: 60_000 });
  const companies = useSWR<Company[]>("/companies", fetcher);
  const runs = useSWR<DiscoveryRun[]>("/discovery-runs?limit=10", fetcher, {
    refreshInterval: (list) => (list?.some((r) => r.status === "running") ? 2000 : 60_000),
  });
  const [starting, setStarting] = useState(false);
  const error = automation.error ?? companies.error ?? runs.error;
  const { data } = automation;
  if (error && !(data && companies.data && runs.data)) {
    const retry = () => {
      void automation.mutate();
      void companies.mutate();
      void runs.mutate();
    };
    return <LoadError message={errorMessage(error)} retry={retry} />;
  }
  if (!data || !companies.data || !runs.data) return <Loading />;
  const refresh = async () => void (await automation.mutate());
  const running = runs.data.some((r) => r.status === "running");

  async function searchNow() {
    setStarting(true);
    try {
      await api("POST", "/discovery-runs");
      await runs.mutate();
    } catch (caught) {
      toast.error(errorMessage(caught));
    } finally {
      setStarting(false);
    }
  }

  return (
    <>
      <PageHeader title="Automation" description="JobPilot checks your companies at these times, scores what is new and tells you about it. The website does not have to be open.">
        <Button variant="outline" onClick={searchNow} disabled={starting || running || !data.connected_companies}>
          {running ? "Searching" : "Search now"}
        </Button>
      </PageHeader>

      {!data.worker_running && (
        <Note bad>
          The background service is not running, so nothing happens by itself at the moment. If you just started
          JobPilot, wait a minute. Otherwise start it again with <code>docker compose up</code>.
        </Note>
      )}
      <p className="mb-6 text-sm text-muted-foreground">
        JobPilot can also apply for the best matches by itself.{" "}
        <Link href="/applications/settings" className="font-semibold text-foreground underline underline-offset-4">
          Automatic applying
        </Link>
      </p>
      {data.paused && (
        <Note>
          Automatic searches are paused in your <Link href="/preferences" className="underline underline-offset-4">job preferences</Link>.
        </Note>
      )}
      {data.connected_companies === 0 && (
        <Note>
          There is nothing to search yet. <Link href="/companies" className="underline underline-offset-4">Add the companies</Link> you want to work for.
        </Note>
      )}

      <Section title="Schedules" description="Each one searches on its own. You can narrow it to some companies, roles or countries.">
        <ul className="divide-y border-y">
          {data.schedules.map((s) => (
            <ScheduleRow key={s.id} schedule={s} automation={data} companies={companies.data!} refresh={refresh} />
          ))}
          {data.schedules.length === 0 && <li className="py-4 text-muted-foreground">No schedule. JobPilot searches only when you ask it to.</li>}
        </ul>
        {data.schedules.length < MAX_SCHEDULES && (
          <div className="mt-4">
            <Dialog
              trigger={
                <Button variant="outline">
                  <Plus /> Add a schedule
                </Button>
              }
              title="Add a schedule"
              description="Times are in your time zone."
            >
              {(close) => (
                <ScheduleForm
                  companies={companies.data!}
                  onDone={async () => {
                    await refresh();
                    close();
                  }}
                />
              )}
            </Dialog>
          </div>
        )}
      </Section>

      <Section title="Time zone">
        <TimezoneSetting value={data.timezone} />
      </Section>

      <Section title="Recent searches" description="Companies that could not be reached are tried again twice, about half an hour apart.">
        {runs.data.length ? (
          <ul className="divide-y border-y">
            {runs.data.map((run) => (
              <RunRow key={run.id} run={run} timezone={data.timezone} />
            ))}
          </ul>
        ) : (
          <p className="text-muted-foreground">No search yet.</p>
        )}
      </Section>
    </>
  );
}

function Note({ bad, children }: { bad?: boolean; children: ReactNode }) {
  return (
    <p role={bad ? "alert" : undefined} className={`mb-4 rounded-md px-4 py-3 text-sm ${bad ? "bg-destructive/12 text-destructive" : "bg-muted"}`}>
      {children}
    </p>
  );
}

function ScheduleRow({ schedule: s, automation, companies, refresh }: { schedule: Schedule; automation: Automation; companies: Company[]; refresh: () => Promise<void> }) {
  const [busy, setBusy] = useState(false);
  const name = describeTimes(s.weekdays, s.times);
  const names = s.company_ids.map((id) => companies.find((c) => c.id === id)?.name).filter(Boolean);
  const limits = [
    names.length ? names.join(", ") : "All companies you follow",
    s.target_roles.join(", "),
    s.target_countries.map(countryName).join(", "),
    `matches from ${s.min_score}%`,
  ].filter(Boolean);
  async function toggle() {
    setBusy(true);
    try {
      await api("PUT", `/automation/schedules/${s.id}`, { ...toInput(s), enabled: !s.enabled });
      await refresh();
    } catch (error) {
      toast.error(errorMessage(error));
    } finally {
      setBusy(false);
    }
  }
  return (
    <li className="flex flex-wrap items-start justify-between gap-x-6 gap-y-3 py-4">
      <div className="min-w-0">
        <h3 className="flex flex-wrap items-center gap-2 font-bold">
          {name} {!s.enabled && <Badge>Paused</Badge>}
        </h3>
        <p className="text-sm text-muted-foreground">{limits.join("; ")}</p>
        <p className="mt-1 text-sm">
          {s.enabled && !automation.paused && s.next_run_at
            ? `Next search ${formatIn(s.next_run_at, automation.timezone)}`
            : "No next search"}
          {s.last_run_at && `, last one ${formatIn(s.last_run_at, automation.timezone)}`}
        </p>
      </div>
      <div className="flex flex-wrap gap-2">
        <Button variant="outline" size="sm" onClick={toggle} disabled={busy} aria-label={`${s.enabled ? "Pause" : "Resume"}: ${name}`}>
          {s.enabled ? "Pause" : "Resume"}
        </Button>
        <Dialog
          trigger={
            <Button variant="outline" size="sm" aria-label={`Edit: ${name}`}>
              Edit
            </Button>
          }
          title="Edit schedule"
          description="Times are in your time zone."
        >
          {(close) => (
            <ScheduleForm
              schedule={s}
              companies={companies}
              onDone={async () => {
                await refresh();
                close();
              }}
            />
          )}
        </Dialog>
        <Confirm
          trigger={
            <Button variant="ghost" size="sm" aria-label={`Delete: ${name}`}>
              Delete
            </Button>
          }
          title="Delete this schedule?"
          description={`JobPilot stops searching ${name.charAt(0).toLowerCase()}${name.slice(1)}. The jobs you have stay.`}
          action="Delete"
          onConfirm={async () => {
            await api("DELETE", `/automation/schedules/${s.id}`);
            await refresh();
          }}
        />
      </div>
    </li>
  );
}

function RunRow({ run, timezone }: { run: DiscoveryRun; timezone: string | null }) {
  const sum = (key: "new" | "closed") => run.companies.reduce((n, c) => n + c[key], 0);
  const failed = run.companies.filter((c) => c.error);
  const recent = run.companies.filter((c) => c.skipped).length;
  return (
    <li className="py-3">
      <p className="flex flex-wrap items-center gap-2">
        <span className="font-semibold">{formatIn(run.started_at, timezone)}</span>
        <Badge>{run.trigger === "schedule" ? "Automatic" : "By hand"}</Badge>
        {run.status === "running" && <Badge tone="primary">Searching</Badge>}
        {run.status === "failed" && <Badge tone="bad">Failed</Badge>}
      </p>
      <p className="text-sm text-muted-foreground">
        {run.companies.length} {run.companies.length === 1 ? "company" : "companies"}, {sum("new")} new and {sum("closed")} closed jobs
        {recent > 0 && `; ${recent} checked shortly before, so not asked again`}
      </p>
      {failed.length > 0 && (
        <p className="text-sm text-destructive">
          Could not check {failed.map((c) => c.name).join(", ")}.{run.retry_at && ` Next try ${formatDate(run.retry_at, true)}.`}
        </p>
      )}
    </li>
  );
}
