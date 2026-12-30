"use client";

import { RefreshCw } from "lucide-react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Suspense, useEffect, useRef, useState } from "react";
import { toast } from "sonner";
import useSWR from "swr";
import { JobRow } from "@/components/job-row";
import { Button } from "@/components/ui/button";
import { Check, Field, Input, Select } from "@/components/ui/fields";
import { LoadError, Loading, PageHeader } from "@/components/ui/page";
import { api, errorMessage, fetcher, type Company, type DiscoveryRun, type JobPage, type JobSummary } from "@/lib/api";
import { ELIGIBILITY } from "@/lib/match";
import { countryName, EMPLOYMENT_TYPES, EXPERIENCE_LEVELS, WORK_MODES } from "@/lib/reference";
import { cn, formatDate } from "@/lib/utils";

export default function JobsPage() {
  return (
    <Suspense fallback={<Loading />}>
      <Jobs />
    </Suspense>
  );
}

function Jobs() {
  const address = useSearchParams().toString();
  // The address follows a moment later, so controls read the filters from here.
  const [query, setQuery] = useState(address);
  const [seen, setSeen] = useState(address);
  if (address !== seen) {
    setSeen(address);
    setQuery(address);
  }
  const params = new URLSearchParams(query);
  const jobs = useSWR<JobPage>(`/jobs?${query}`, fetcher, { keepPreviousData: true });
  const companies = useSWR<Company[]>("/companies", fetcher);
  const countries = useSWR<string[]>("/jobs/countries", fetcher);
  const error = jobs.error ?? companies.error ?? countries.error;
  const refresh = () => {
    void jobs.mutate();
    void companies.mutate();
    void countries.mutate();
  };

  // The page loads its own data, so changing the address needs no trip to the server.
  function show(search: string) {
    setQuery(search);
    window.history.replaceState(null, "", search ? `/jobs?${search}` : "/jobs");
  }
  function set(key: string, value: string) {
    const next = new URLSearchParams(window.location.search);
    if (value) next.set(key, value);
    else next.delete(key);
    if (key !== "page") next.delete("page");
    show(next.toString());
    if (key === "page") window.scrollTo(0, 0);
  }

  if (error) return <LoadError message={errorMessage(error)} retry={() => (jobs.data ? refresh() : show(""))} />;
  if (!jobs.data || !companies.data || !countries.data) return <Loading />;
  const { items, total, page, page_size } = jobs.data;
  const pages = Math.ceil(total / page_size);
  const filtered = [...params.keys()].some((k) => k !== "page" && k !== "sort");

  if (!companies.data.length) {
    return (
      <>
        <PageHeader title="Jobs" />
        <div className="grid justify-items-start gap-4 rounded-lg bg-muted p-6 sm:p-8">
          <div>
            <h2 className="text-lg font-bold">No companies yet</h2>
            <p className="mt-1 max-w-prose text-muted-foreground">
              Jobs come from the companies you follow. Add a few to start.
            </p>
          </div>
          <Button asChild>
            <Link href="/companies">Choose companies</Link>
          </Button>
        </div>
      </>
    );
  }

  const choice = (key: string, label: string, any: string, options: [string, string][]) => (
    <Field label={label}>
      {(props) => (
        <Select {...props} value={params.get(key) ?? ""} onChange={(e) => set(key, e.target.value)}>
          <option value="">{any}</option>
          {options.map(([value, name]) => (
            <option key={value} value={value}>
              {name}
            </option>
          ))}
        </Select>
      )}
    </Field>
  );

  return (
    <>
      <PageHeader title="Jobs" description="Open positions at the companies you follow.">
        <SearchNow onDone={refresh} />
      </PageHeader>

      <search className="grid gap-4 rounded-lg bg-muted p-4 sm:p-5">
        <SearchBox key={params.get("q") ?? ""} value={params.get("q") ?? ""} onSearch={(q) => set("q", q)} />
        <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
          {choice("company", "Company", "All companies", companies.data.filter((c) => c.status === "connected").map((c) => [c.id, c.name]))}
          {choice("country", "Country", "All countries", countries.data.map((c): [string, string] => [c, countryName(c)]).sort((a, b) => a[1].localeCompare(b[1])))}
          {choice("workplace", "Workplace", "Any", Object.entries(WORK_MODES))}
          {choice("employment", "Employment type", "Any", Object.entries(EMPLOYMENT_TYPES))}
          {choice("level", "Experience level", "Any", Object.entries(EXPERIENCE_LEVELS))}
          {choice("posted_within_days", "Posted", "Any time", [["1", "Last 24 hours"], ["7", "Last 7 days"], ["30", "Last 30 days"]])}
          {choice("status", "Status", "Open", [["closed", "Closed"]])}
          {choice("min_score", "Match", "Any", [["85", "Excellent"], ["70", "Strong or better"], ["50", "Moderate or better"]])}
          {choice("eligibility", "Can I apply?", "Any", Object.entries(ELIGIBILITY).map(([key, e]): [string, string] => [key, e.label]))}
          {choice("sponsorship", "Sponsorship", "Any", [["confirmed", "Confirmed"], ["likely", "Likely"], ["unverified", "Not stated"], ["unavailable", "Not available"]])}
          {choice("application", "Application", "Any", [["not_sent", "Not applied yet"], ["sent", "Applied"]])}
          {choice("sort", "Sort by", "Best match", [["newest", "Newest first"], ["company", "Company"], ["title", "Job title"]])}
        </div>
        <div className="flex flex-wrap items-center gap-x-6">
          <Check
            label="Fits my preferences"
            checked={params.get("preferred") === "true"}
            onChange={(e) => set("preferred", e.target.checked ? "true" : "")}
          />
          <Check
            label="States a salary"
            checked={params.get("with_salary") === "true"}
            onChange={(e) => set("with_salary", e.target.checked ? "true" : "")}
          />
          <Check
            label="On my shortlist"
            checked={params.get("shortlisted") === "true"}
            onChange={(e) => set("shortlisted", e.target.checked ? "true" : "")}
          />
          {filtered && (
            <Button variant="ghost" size="sm" onClick={() => show("")}>
              Clear filters
            </Button>
          )}
        </div>
        {params.get("preferred") === "true" && (
          <p className="text-sm text-muted-foreground">
            Compares target roles, countries, workplace, employment type, level and minimum salary from your{" "}
            <Link href="/preferences" className="underline underline-offset-4">
              job preferences
            </Link>
            . Jobs that leave one of these out are still shown.
          </p>
        )}
      </search>

      <div className="mt-6 mb-2 flex min-h-8 flex-wrap items-center justify-between gap-3 text-sm text-muted-foreground">
        <p role="status">
          {total.toLocaleString()} {total === 1 ? "job" : "jobs"}
        </p>
        <Scoring onDone={refresh} />
      </div>
      {total === 0 ? (
        <p className="border-y py-8">
          {filtered ? "No jobs match these filters." : "No open jobs were found at your companies yet."}
        </p>
      ) : (
        <ul className={cn("divide-y border-y", jobs.isLoading && "opacity-60")}>
          {items.map((job) => (
            <JobRow key={job.id} job={job} />
          ))}
        </ul>
      )}
      {pages > 1 && (
        <nav aria-label="Pages" className="mt-5 flex items-center justify-between gap-3">
          <Button variant="outline" disabled={page <= 1} onClick={() => set("page", String(page - 1))}>
            Previous
          </Button>
          <span className="text-sm tabular-nums">
            Page {page} of {pages}
          </span>
          <Button variant="outline" disabled={page >= pages} onClick={() => set("page", String(page + 1))}>
            Next
          </Button>
        </nav>
      )}
    </>
  );
}

function SearchBox({ value, onSearch }: { value: string; onSearch: (q: string) => void }) {
  const [text, setText] = useState(value);
  return (
    <form
      className="flex items-end gap-2"
      onSubmit={(e) => {
        e.preventDefault();
        onSearch(text.trim());
      }}
    >
      <Field label="Title, city or department" className="flex-1">
        {(props) => <Input {...props} type="search" value={text} maxLength={200} onChange={(e) => setText(e.target.value)} />}
      </Field>
      <Button type="submit" variant="outline">
        Search
      </Button>
    </form>
  );
}

function SearchNow({ onDone }: { onDone: () => void }) {
  const { data, mutate } = useSWR<DiscoveryRun[]>("/discovery-runs?limit=1", fetcher, {
    refreshInterval: (runs) => (runs?.[0]?.status === "running" ? 1500 : 0),
  });
  const [starting, setStarting] = useState(false);
  const watching = useRef<string | null>(null);
  const run = data?.[0];

  useEffect(() => {
    if (!run) return;
    if (run.status === "running") watching.current = run.id;
    else if (watching.current === run.id) {
      watching.current = null;
      const found = run.companies.reduce((sum, c) => sum + c.new, 0);
      const failed = run.companies.filter((c) => c.error).map((c) => c.name);
      if (failed.length) toast.error(`Could not check ${failed.join(", ")}. We kept the jobs we had.`);
      if (run.status === "done") {
        toast.success(
          run.companies.every((c) => c.skipped)
            ? "Everything was checked less than 30 minutes ago."
            : `Search finished. ${found} new ${found === 1 ? "job" : "jobs"}.`,
        );
      }
      onDone();
    }
  }, [run, onDone]);

  async function start() {
    setStarting(true);
    try {
      const started = await api<DiscoveryRun>("POST", "/discovery-runs");
      watching.current = started.id;
      await mutate();
    } catch (error) {
      toast.error(errorMessage(error));
    } finally {
      setStarting(false);
    }
  }

  const running = run?.status === "running";
  return (
    <div className="grid gap-1 sm:justify-items-end">
      <Button onClick={start} disabled={starting || running}>
        <RefreshCw className={cn(running && "motion-safe:animate-spin")} />
        {running ? "Checking companies" : "Check for new jobs"}
      </Button>
      {run?.finished_at && <p className="text-sm text-muted-foreground">Last search {formatDate(run.finished_at, true)}</p>}
    </div>
  );
}

/** Shows when some jobs are not compared with the current profile, and offers to do it. */
function Scoring({ onDone }: { onDone: () => void }) {
  const { data, mutate } = useSWR<JobSummary>("/jobs/summary", fetcher, {
    refreshInterval: (s) => (s?.unscored ? 3000 : 0),
  });
  const [asked, setAsked] = useState(false);
  const waiting = useRef(false);
  const unscored = data?.unscored ?? 0;
  useEffect(() => {
    if (unscored) waiting.current = true;
    else if (waiting.current) {
      waiting.current = false;
      onDone();
    }
  }, [unscored, onDone]);
  if (!unscored) return null;
  return (
    <p className="flex items-center gap-2">
      {unscored.toLocaleString()} {unscored === 1 ? "job is" : "jobs are"} waiting to be compared with your profile.
      {!asked && (
        <Button
          variant="outline"
          size="sm"
          onClick={async () => {
            setAsked(true);
            try {
              await api("POST", "/jobs/score");
              await mutate();
            } catch (error) {
              setAsked(false);
              toast.error(errorMessage(error));
            }
          }}
        >
          Compare now
        </Button>
      )}
    </p>
  );
}
