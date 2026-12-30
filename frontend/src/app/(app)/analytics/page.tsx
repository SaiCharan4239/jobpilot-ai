"use client";

import Link from "next/link";
import { useState } from "react";
import useSWR from "swr";
import { Bars, Columns, DataTable, Numbers, type Datum } from "@/components/charts";
import { Button } from "@/components/ui/button";
import { Field, Select } from "@/components/ui/fields";
import { LoadError, Loading, PageHeader, Section } from "@/components/ui/page";
import { errorMessage, fetcher, type Analytics, type GroupResults } from "@/lib/api";
import { STATES } from "@/lib/applications";
import { countryName } from "@/lib/reference";
import { cn } from "@/lib/utils";

type Period = Analytics["period"];
const PERIODS: Record<Period, string> = { "3m": "Last 3 months", "12m": "Last 12 months", all: "All time" };
const APPLICATIONS: [string, string] = ["application", "applications"];
const JOBS: [string, string] = ["job", "jobs"];
const MOST_BARS = 8;
const SPONSORSHIP: [string, string][] = [
  ["confirmed", "Confirmed"],
  ["likely", "Likely"],
  ["unverified", "Not stated"],
  ["unavailable", "Not available"],
  ["not_compared", "Not checked yet"],
];

const percent = (part: number, whole: number) => (whole ? `${Math.round((part / whole) * 100)}%` : "–");
const month = (m: string) => new Intl.DateTimeFormat(undefined, { month: "short", year: "2-digit", timeZone: "UTC" }).format(new Date(`${m}-01T00:00:00Z`));

export default function AnalyticsPage() {
  const [period, setPeriod] = useState<Period>("12m");
  const { data, error, mutate, isLoading } = useSWR<Analytics>(`/analytics?period=${period}`, fetcher, { keepPreviousData: true });
  if (error && !data) return <LoadError message={errorMessage(error)} retry={() => void mutate()} />;
  if (!data) return <Loading />;
  const { results: r, jobs } = data;
  const states = (Object.keys(STATES) as (keyof typeof STATES)[]).filter((s) => data.states[s]);

  return (
    <>
      <PageHeader title="Analytics" description="How your applications go, and what is open at the companies you follow." />

      <div className="mb-5 flex flex-wrap items-end justify-between gap-4">
        <h2 className="text-xl font-extrabold">Applications</h2>
        <Field label="Sent in" className="w-44">
          {(p) => (
            <Select {...p} value={period} onChange={(e) => setPeriod(e.target.value as Period)}>
              {Object.entries(PERIODS).map(([key, name]) => (
                <option key={key} value={key}>
                  {name}
                </option>
              ))}
            </Select>
          )}
        </Field>
      </div>
      {r.sent ? (
        <div className={cn("mb-4", isLoading && "opacity-60")}>
          <dl className="grid grid-cols-2 gap-x-6 gap-y-5 rounded-lg bg-muted p-5 md:grid-cols-3 xl:grid-cols-6">
            <Stat label="Sent" value={r.sent.toLocaleString()} />
            <Stat label="Response rate" value={percent(r.replied, r.sent)} detail={`${r.replied} of ${r.sent} answered`} />
            <Stat label="Interview rate" value={percent(r.interviewed, r.sent)} detail={`${r.interviewed} of ${r.sent}`} />
            <Stat label="Offers" value={r.offers.toLocaleString()} />
            <Stat label="Rejections" value={data.rejected.toLocaleString()} />
            <Stat
              label="Time to an answer"
              value={data.median_days_to_reply === null ? "–" : `${data.median_days_to_reply} ${data.median_days_to_reply === 1 ? "day" : "days"}`}
              detail={data.median_days_to_reply === null ? "No dates yet" : "Half were faster"}
            />
          </dl>
          <p className="mt-3 mb-6 max-w-prose text-sm text-muted-foreground">
            A rejection counts as an answer, and an offer counts as an interview. The numbers follow the stages that you enter.
            {r.sent < 20 && ` With ${r.sent} ${r.sent === 1 ? "application" : "applications"}, one answer changes the rates a lot.`}
          </p>

          <Section title="By month">
            <Columns label="Applications sent by month" unit={APPLICATIONS} data={data.months.map((m) => ({ name: month(m.month), value: m.sent }))} />
            <Numbers head={["Month", "Sent"]} rows={data.months.map((m) => [month(m.month), m.sent])} />
          </Section>
          <Group title="By company" by="Company" groups={data.companies} name={(n) => n ?? "Not stated"} />
          <Group
            title="By country"
            by="Country"
            description="A job in several countries counts in each of them."
            groups={data.countries}
            name={(n) => (n ? countryName(n) : "Not stated")}
          />
          <Group
            title="By job role"
            by="Role"
            description="Your target roles from Job preferences, found in the job titles."
            groups={data.roles}
            name={(n) => n ?? "Other roles"}
          />
        </div>
      ) : (
        <div className="mb-10 grid justify-items-start gap-3 rounded-lg border p-6">
          <p>{states.length ? "No applications were sent in this period." : "Once an application is sent, its results show here."}</p>
          <Button asChild variant="outline">
            <Link href="/applications">See applications</Link>
          </Button>
        </div>
      )}

      <h2 className="mt-6 mb-5 text-xl font-extrabold">Right now</h2>
      {states.length > 0 && (
        <Section title="Where they stand" description="Shortlisted jobs and applications of all time.">
          <Bars label="Applications by status" unit={["job", "jobs"]} data={states.map((s) => ({ name: STATES[s].label, value: data.states[s] }))} />
          <Numbers
            head={["Status", "Jobs"]}
            rows={states.map((s) => [
              <Link key={s} href={`/applications?state=${s}`} className="underline underline-offset-4">
                {STATES[s].label}
              </Link>,
              data.states[s],
            ])}
          />
        </Section>
      )}
      {jobs.open ? (
        <>
          <Section title="Match scores" description={`Of ${jobs.open.toLocaleString()} open jobs.${jobs.not_scored ? ` ${jobs.not_scored.toLocaleString()} have no score yet.` : ""}`}>
            {jobs.not_scored === jobs.open ? (
              <p>
                Scores compare a job with your profile. Add your experience and skills to{" "}
                <Link href="/profile" className="underline underline-offset-4">
                  your profile
                </Link>{" "}
                to get them.
              </p>
            ) : (
              <>
                <Columns label="Open jobs by match score" unit={JOBS} data={jobs.scores.map((b) => ({ name: `${b.lowest}–${b.highest}`, value: b.jobs }))} />
                <Numbers head={["Match score", "Jobs"]} rows={jobs.scores.map((b) => [`${b.lowest} to ${b.highest}`, b.jobs])} />
              </>
            )}
          </Section>
          <Section title="Visa sponsorship" description="Confirmed means that the posting says so. Likely can come from an official register, which does not promise it for each job.">
            <Bars
              label="Open jobs by sponsorship"
              unit={JOBS}
              data={SPONSORSHIP.filter(([key]) => jobs.sponsorship[key]).map(([key, name]) => ({ name, value: jobs.sponsorship[key] }))}
            />
            <Numbers
              title="Show by country"
              head={["Country", "Open jobs", "Confirmed", "Likely"]}
              rows={jobs.countries.map((c) => [countryName(c.name), c.open, c.confirmed, c.likely])}
            />
          </Section>
          <Section title="Companies" description="Strong matches score 70 or more and are open to you.">
            <DataTable
              head={["Company", "Open jobs", "Strong matches", "Sponsorship confirmed", "Likely"]}
              rows={jobs.companies.map((c) => [<span key="n" className="font-semibold">{c.name}</span>, c.open, c.strong, c.confirmed, c.likely])}
            />
          </Section>
        </>
      ) : (
        <p className="border-y py-8">No open jobs yet. They come from the companies you follow.</p>
      )}
    </>
  );
}

function Stat({ label, value, detail }: { label: string; value: string; detail?: string }) {
  return (
    <div>
      <dt className="text-sm text-muted-foreground">{label}</dt>
      <dd className="text-2xl font-extrabold">{value}</dd>
      {detail && <dd className="text-sm">{detail}</dd>}
    </div>
  );
}

function Group({
  title,
  by,
  description,
  groups,
  name,
}: {
  title: string;
  by: string;
  description?: string;
  groups: GroupResults[];
  name: (n: string | null) => string;
}) {
  const shown = groups.slice(0, MOST_BARS);
  const rest = groups.length - shown.length;
  const data: Datum[] = shown.map((g) => ({ name: name(g.name), value: g.sent, detail: `${g.replied} answered, ${g.interviewed} to an interview` }));
  return (
    <Section title={title} description={description}>
      <Bars label={`Applications ${title.toLowerCase()}`} unit={APPLICATIONS} data={data} />
      {rest > 0 && <p className="mt-2 text-sm text-muted-foreground">{rest} more in the numbers below.</p>}
      <Numbers
        head={[by, "Sent", "Answered", "Response rate", "Interviews", "Offers"]}
        rows={groups.map((g) => [name(g.name), g.sent, g.replied, percent(g.replied, g.sent), g.interviewed, g.offers])}
      />
    </Section>
  );
}
