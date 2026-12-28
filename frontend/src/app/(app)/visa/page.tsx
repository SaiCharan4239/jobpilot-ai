"use client";

import { ExternalLink } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import useSWR from "swr";
import { JobRow } from "@/components/job-row";
import { Button } from "@/components/ui/button";
import { LoadError, Loading, PageHeader, Section } from "@/components/ui/page";
import { errorMessage, fetcher, type JobPage, type Sponsorship, type VisaOverview } from "@/lib/api";
import { countryName } from "@/lib/reference";
import { cn, formatDate } from "@/lib/utils";

const GROUPS: Record<Sponsorship, { name: string; meaning: string }> = {
  confirmed: { name: "Confirmed", meaning: "The posting itself says that it offers sponsorship." },
  likely: {
    name: "Likely",
    meaning:
      "The posting says that sponsorship is possible, or an employer with this name is on the official sponsor register. Ask the employer about this job.",
  },
  unverified: { name: "Not stated", meaning: "Neither the posting nor a register says anything about sponsorship." },
  unavailable: {
    name: "Not available",
    meaning: "The posting refuses sponsorship, or asks for citizenship or an existing right to work.",
  },
};

export default function VisaPage() {
  const [group, setGroup] = useState<Sponsorship>("confirmed");
  const [mine, setMine] = useState(true);
  const overview = useSWR<VisaOverview>("/visa", fetcher);
  const query = `sponsorship=${group}&page_size=25${mine ? "&preferred=true" : ""}`;
  const jobs = useSWR<JobPage>(`/jobs?${query}`, fetcher, { keepPreviousData: true });
  const error = overview.error ?? jobs.error;
  if (error) {
    return (
      <LoadError
        message={errorMessage(error)}
        retry={() => {
          void overview.mutate();
          void jobs.mutate();
        }}
      />
    );
  }
  if (!overview.data || !jobs.data) return <Loading />;
  const { counts, registers } = overview.data;

  return (
    <>
      <PageHeader
        title="Visa opportunities"
        description="Open jobs by what is known about sponsorship, for the countries where you would need a visa."
      />
      <div role="group" aria-label="Sponsorship" className="grid grid-cols-2 gap-2 md:grid-cols-4">
        {(Object.keys(GROUPS) as Sponsorship[]).map((key) => (
          <button
            key={key}
            type="button"
            aria-pressed={group === key}
            onClick={() => setGroup(key)}
            className={cn("rounded-lg border-2 bg-muted p-4 text-left hover:border-ring", group === key ? "border-primary" : "border-transparent")}
          >
            <span className="block text-2xl font-extrabold tabular-nums">{counts[key].toLocaleString()}</span>
            <span className="text-sm font-semibold">{GROUPS[key].name}</span>
          </button>
        ))}
      </div>
      <p className="mt-4 max-w-prose text-sm">{GROUPS[group].meaning}</p>
      <div className="mt-6 mb-2 flex flex-wrap items-center justify-between gap-3">
        <p role="status" className="text-sm text-muted-foreground">
          {jobs.data.total.toLocaleString()} {jobs.data.total === 1 ? "job" : "jobs"}
          {mine && " that fit your preferences"}
        </p>
        <Button size="sm" variant="outline" onClick={() => setMine(!mine)}>
          {mine ? "Show all jobs" : "Only jobs that fit my preferences"}
        </Button>
      </div>
      {jobs.data.total === 0 ? (
        <p className="border-y py-8">No jobs here.</p>
      ) : (
        <ul className={cn("divide-y border-y", jobs.isLoading && "opacity-60")}>
          {jobs.data.items.map((job) => (
            <JobRow key={job.id} job={job} />
          ))}
        </ul>
      )}
      {jobs.data.total > jobs.data.items.length && (
        <p className="mt-4">
          <Link href={`/jobs?${query.replace("&page_size=25", "")}`} className="font-semibold underline underline-offset-4">
            See all {jobs.data.total.toLocaleString()}
          </Link>
        </p>
      )}

      <div className="mt-12">
        <Section title="Where this comes from" description="Job postings come first. Registers only show who may sponsor.">
          <ul className="divide-y border-y">
            {registers.map((r) => (
              <li key={r.country} className="py-3 text-sm">
                <a href={r.url} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 font-semibold underline underline-offset-4">
                  {countryName(r.country)}: {r.name} <ExternalLink className="size-3.5" />
                </a>
                <p className="text-muted-foreground">
                  {r.entries > 0
                    ? `${r.entries.toLocaleString()} employers${r.published_on ? `, published ${formatDate(r.published_on)}` : ""}`
                    : "Not downloaded yet. This happens when your jobs are scored."}
                  {r.last_error && ". The last update failed, and is tried again later."}
                </p>
              </li>
            ))}
          </ul>
          <p className="mt-3 text-sm text-muted-foreground">
            Other countries have no register here yet, so their jobs depend on what the posting says. This is not legal advice.
          </p>
        </Section>
      </div>
    </>
  );
}
