"use client";

import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useState } from "react";
import useSWR from "swr";
import { Button } from "@/components/ui/button";
import { Dialog } from "@/components/ui/dialog";
import { Field, FieldErrorContext, Input, Select, Textarea } from "@/components/ui/fields";
import { Badge, LoadError, Loading, PageHeader } from "@/components/ui/page";
import { api, ApiError, errorMessage, fetcher, type ApplicationDetail, type ApplySettings, type ApplySetup, type FieldErrors, type TrackerPage, type TrackerRow } from "@/lib/api";
import { forgetLists, refreshFor, STAGES, STATES, STATUS } from "@/lib/applications";
import { COUNTRIES, countryName } from "@/lib/reference";
import { cn, formatDate, formatDay, localDay } from "@/lib/utils";

const PAGE_SIZE = 25;
const SORTS = [
  ["", "What matters now"],
  ["newest", "Last changed"],
  ["applied", "Last applied"],
  ["company", "Company"],
  ["title", "Job title"],
];

export default function ApplicationsPage() {
  return (
    <Suspense fallback={<Loading />}>
      <Applications />
    </Suspense>
  );
}

function Applications() {
  const address = useSearchParams().toString();
  const [query, setQuery] = useState(address);
  const [seen, setSeen] = useState(address);
  if (address !== seen) {
    setSeen(address);
    setQuery(address);
  }
  const params = new URLSearchParams(query);
  const { data, error, mutate, isLoading } = useSWR<TrackerPage>(`/applications?${query}`, fetcher, {
    keepPreviousData: true,
    refreshInterval: (page) => refreshFor((page?.items ?? []).map((a) => a.status ?? undefined)),
  });
  const settings = useSWR<ApplySettings>("/apply-settings", fetcher);
  const setup = useSWR<ApplySetup>("/apply-setup", fetcher);

  function show(search: string) {
    setQuery(search);
    window.history.replaceState(null, "", search ? `/applications?${search}` : "/applications");
  }
  function set(key: string, value: string) {
    const next = new URLSearchParams(window.location.search);
    if (value) next.set(key, value);
    else next.delete(key);
    if (key !== "page") next.delete("page");
    show(next.toString());
    if (key === "page") window.scrollTo(0, 0);
  }

  if (error && !data) return <LoadError message={errorMessage(error)} retry={() => (query ? show("") : void mutate())} />;
  if (!data) return <Loading />;
  const s = settings.data;
  const page = Number(params.get("page") ?? 1);
  const pages = Math.ceil(data.total / PAGE_SIZE);
  const filtered = ["q", "state", "country"].some((k) => params.get(k));
  const state = params.get("state");
  const all = Object.values(data.counts).reduce((sum, n) => sum + n, 0);

  return (
    <>
      <PageHeader title="Applications" description="Every job from your shortlist to the offer, whether JobPilot applied or you did.">
        <Button asChild variant="outline">
          <Link href="/applications/settings">How JobPilot applies</Link>
        </Button>
        <Dialog trigger={<Button>Add application</Button>} title="Add an application" description="One that you sent without JobPilot.">
          {(close) => <AddForm close={close} />}
        </Dialog>
      </PageHeader>
      {s && !s.worker_running && <WorkerNote />}
      {s && (
        <p className="mb-6 rounded-md bg-muted px-4 py-3 text-sm">
          {s.automatic
            ? `Automatic applying is on: jobs with a match of ${s.min_score}% or more, up to ${s.daily_limit} in 24 hours. ${s.sent_today} so far.`
            : "Automatic applying is off. JobPilot applies when you press “Apply for me” on a job."}
        </p>
      )}
      {!!setup.data?.missing && (
        <p className="mb-6 rounded-md bg-muted px-4 py-3 text-sm">
          {setup.data.missing === 1 ? "One answer that forms often ask for is" : `${setup.data.missing} answers that forms often ask for are`} missing.{" "}
          <Link href="/applications/setup" className="font-semibold underline underline-offset-4">
            Answer them once
          </Link>
          , and fewer applications stop.
        </p>
      )}
      {state === "needs_you" && !!data.total && (
        <p className="mb-6 text-sm">
          JobPilot set these aside and goes on with other jobs. Do them in one sitting, or leave them.
        </p>
      )}
      {!all && !filtered ? (
        <div className="grid justify-items-start gap-3 rounded-lg border p-6">
          <p>No applications yet.</p>
          <Button asChild>
            <Link href="/jobs?preferred=true">See matching jobs</Link>
          </Button>
        </div>
      ) : (
        <>
          <search className="grid gap-3 sm:grid-cols-[1fr_12rem_12rem]">
            <SearchBox key={params.get("q") ?? ""} value={params.get("q") ?? ""} onSearch={(q) => set("q", q)} />
            <Field label="Country">
              {(p) => (
                <Select {...p} value={params.get("country") ?? ""} onChange={(e) => set("country", e.target.value)}>
                  <option value="">All countries</option>
                  {data.countries.map((c) => (
                    <option key={c} value={c}>
                      {countryName(c)}
                    </option>
                  ))}
                </Select>
              )}
            </Field>
            <Field label="Sort by">
              {(p) => (
                <Select {...p} value={params.get("sort") ?? ""} onChange={(e) => set("sort", e.target.value)}>
                  {SORTS.map(([value, name]) => (
                    <option key={value} value={value}>
                      {name}
                    </option>
                  ))}
                </Select>
              )}
            </Field>
          </search>
          <div role="group" aria-label="Status" className="mt-4 mb-5 flex flex-wrap gap-2">
            <Chip label="All" count={all} on={!state} choose={() => set("state", "")} />
            {(Object.keys(STATES) as TrackerRow["state"][])
              .filter((key) => data.counts[key] || key === state)
              .map((key) => (
                <Chip key={key} label={STATES[key].label} count={data.counts[key] ?? 0} on={state === key} choose={() => set("state", key)} />
              ))}
          </div>
          {data.items.length ? (
            <ul className={cn("divide-y border-y", isLoading && "opacity-60")}>
              {data.items.map((a) => (
                <Row key={a.application_id ?? a.job_id} row={a} />
              ))}
            </ul>
          ) : (
            <div className="flex flex-wrap items-center justify-between gap-3 border-y py-8">
              <p>Nothing matches these filters.</p>
              <Button variant="outline" onClick={() => show("")}>
                Clear filters
              </Button>
            </div>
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
      )}
    </>
  );
}

function Chip({ label, count, on, choose }: { label: string; count: number; on: boolean; choose: () => void }) {
  return (
    <button
      type="button"
      aria-pressed={on}
      onClick={choose}
      className={cn("min-h-11 rounded-md border px-3 text-sm font-semibold sm:min-h-8", on ? "border-primary bg-primary/12 text-primary" : "border-input hover:bg-muted")}
    >
      {label} <span className="font-normal tabular-nums">{count}</span>
    </button>
  );
}

function Row({ row: a }: { row: TrackerRow }) {
  // While the agent works on it, its own words say more than the state of the list.
  const badge = a.status && a.status !== "submitted" ? STATUS[a.status] : STATES[a.state];
  const when = a.submitted_at ? `applied ${formatDate(a.submitted_at)}` : formatDate(a.updated_at);
  return (
    <li className="relative flex items-start justify-between gap-4 py-3.5">
      <div className="min-w-0">
        <Link
          href={a.application_id ? `/applications/${a.application_id}` : `/jobs/${a.job_id}`}
          className="font-semibold break-words after:absolute after:inset-0 hover:text-primary"
        >
          {a.title}
        </Link>
        <p className="text-sm text-muted-foreground">
          {a.company}, {when}
          {a.automatic && ", automatic"}
          {a.manual && ", by you"}
        </p>
        {a.message && a.status !== "submitted" && <p className="mt-1 text-sm">{a.message}</p>}
        {a.next_interview_at && <p className="mt-1 text-sm font-semibold">Next appointment {formatDate(a.next_interview_at, true)}</p>}
        {a.follow_up_on && <p className="mt-1 text-sm">Follow up on {formatDay(a.follow_up_on)}</p>}
      </div>
      <Badge tone={badge.tone}>{badge.label}</Badge>
    </li>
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
      <Field label="Job title or company" className="flex-1">
        {(p) => <Input {...p} type="search" value={text} maxLength={200} onChange={(e) => setText(e.target.value)} />}
      </Field>
      <Button type="submit" variant="outline">
        Search
      </Button>
    </form>
  );
}

function AddForm({ close }: { close: () => void }) {
  const router = useRouter();
  const [v, setV] = useState({ title: "", company: "", location: "", country: "", url: "", applied_on: localDay(), stage: "applied", reference: "", notes: "" });
  const [errors, setErrors] = useState<FieldErrors>({});
  const [busy, setBusy] = useState(false);
  const input = (key: "title" | "company" | "location" | "url" | "applied_on" | "reference", label: string, more: React.ComponentProps<"input"> = {}) => (
    <Field label={label} path={key}>
      {(p) => <Input {...p} {...more} value={v[key]} onChange={(e) => setV({ ...v, [key]: e.target.value })} />}
    </Field>
  );
  async function save(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setErrors({});
    try {
      const { country, ...rest } = v;
      const made = await api<ApplicationDetail>("POST", "/applications", {
        ...rest,
        countries: country ? [country] : [],
        location: v.location.trim() || null,
        url: v.url.trim() || null,
        reference: v.reference.trim() || null,
        notes: v.notes.trim() || null,
      });
      void forgetLists();
      router.push(`/applications/${made.id}`);
    } catch (error) {
      const fields = error instanceof ApiError ? error.fields : {};
      setErrors(Object.keys(fields).length ? fields : { title: errorMessage(error) });
      setBusy(false);
    }
  }
  return (
    <FieldErrorContext value={errors}>
      <form className="grid gap-4 sm:grid-cols-2" onSubmit={save}>
        {input("title", "Job title", { required: true, maxLength: 300 })}
        {input("company", "Company", { required: true, maxLength: 200 })}
        {input("location", "City", { maxLength: 200 })}
        <Field label="Country">
          {(p) => (
            <Select {...p} value={v.country} onChange={(e) => setV({ ...v, country: e.target.value })}>
              <option value="">Not stated</option>
              {COUNTRIES.map((c) => (
                <option key={c.code} value={c.code}>
                  {c.name}
                </option>
              ))}
            </Select>
          )}
        </Field>
        {input("applied_on", "Applied on", { type: "date", required: true, max: localDay() })}
        <Field label="Stage">
          {(p) => (
            <Select {...p} value={v.stage} onChange={(e) => setV({ ...v, stage: e.target.value })}>
              {Object.entries(STAGES).map(([key, s]) => (
                <option key={key} value={key}>
                  {s.label}
                </option>
              ))}
            </Select>
          )}
        </Field>
        {input("url", "Link to the posting", { type: "url", placeholder: "https://" })}
        {input("reference", "Application reference", { maxLength: 200 })}
        <Field label="Notes" className="sm:col-span-2">
          {(p) => <Textarea {...p} value={v.notes} maxLength={5000} onChange={(e) => setV({ ...v, notes: e.target.value })} />}
        </Field>
        <div className="flex flex-wrap justify-end gap-2 sm:col-span-2">
          <Button type="button" variant="outline" onClick={close}>
            Cancel
          </Button>
          <Button type="submit" disabled={busy}>
            Save application
          </Button>
        </div>
      </form>
    </FieldErrorContext>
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
