"use client";

import { ExternalLink, Plus } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { toast } from "sonner";
import useSWR from "swr";
import { EvidenceList } from "@/components/match";
import { Button } from "@/components/ui/button";
import { Confirm, Dialog } from "@/components/ui/dialog";
import { Check, Field, FieldErrorContext, Input, Select, Textarea } from "@/components/ui/fields";
import { Badge, LoadError, Loading, PageHeader } from "@/components/ui/page";
import { api, ApiError, errorMessage, fetcher, type Company, type FieldErrors } from "@/lib/api";
import { parseCompanies } from "@/lib/jobs";
import { COUNTRIES, countryName } from "@/lib/reference";
import { useProfile } from "@/lib/use-profile";
import { formatDate } from "@/lib/utils";

const PLATFORMS = "Greenhouse, Lever, Ashby and SmartRecruiters";

export default function CompaniesPage() {
  const { data, error, mutate } = useSWR<Company[]>("/companies", fetcher, {
    refreshInterval: (list) => (list?.some((c) => c.status === "pending") ? 2000 : 0),
  });
  if (error && !data) return <LoadError message={errorMessage(error)} retry={() => void mutate()} />;
  if (!data) return <Loading />;
  const refresh = async () => void (await mutate());
  const waiting = data.filter((c) => c.status !== "connected" && c.status !== "pending").length;

  return (
    <>
      <PageHeader title="Companies" description={`JobPilot reads the public job boards of companies that use ${PLATFORMS}.`}>
        {data.length > 0 && <AddCompanies known={data} onDone={refresh} />}
      </PageHeader>
      {data.length === 0 ? (
        <div className="grid justify-items-start gap-4 rounded-lg bg-muted p-6 sm:p-8">
          <div>
            <h2 className="text-lg font-bold">Follow your first companies</h2>
            <p className="mt-1 max-w-prose text-muted-foreground">
              Add the companies you would like to work for. We look for their job boards and collect
              the open positions.
            </p>
          </div>
          <AddCompanies known={data} onDone={refresh} />
        </div>
      ) : (
        <>
          {waiting > 0 && (
            <p className="mb-4 rounded-md bg-muted px-4 py-3 text-sm">
              {waiting === 1 ? "1 company needs" : `${waiting} companies need`} your attention before we can read
              their jobs.
            </p>
          )}
          <ul className="divide-y border-y">
            {data.map((company) => (
              <CompanyRow key={company.id} company={company} refresh={refresh} />
            ))}
          </ul>
        </>
      )}
    </>
  );
}

function CompanyRow({ company, refresh }: { company: Company; refresh: () => Promise<void> }) {
  const [busy, setBusy] = useState(false);
  // What was just clicked, until the server has confirmed it.
  const [monitoring, setMonitoring] = useState<boolean | null>(null);
  const base = `/companies/${company.id}`;
  async function act(work: () => Promise<unknown>) {
    setBusy(true);
    try {
      await work();
      await refresh();
    } catch (error) {
      toast.error(errorMessage(error));
    } finally {
      setBusy(false);
    }
  }
  const facts = [company.category, company.industry, company.country && countryName(company.country)].filter(Boolean);
  const source = company.sources[0];
  return (
    <li className="grid gap-3 py-5 sm:px-3">
      <div className="flex flex-wrap items-start justify-between gap-x-6 gap-y-3">
        <div className="min-w-0">
          <h2 className="flex flex-wrap items-center gap-2 font-bold break-words">
            {company.name}
            {company.status === "pending" && <Badge>Looking for jobs</Badge>}
            {company.status === "choose" && <Badge tone="primary">Confirm the job board</Badge>}
            {company.status === "unsupported" && <Badge tone="bad">Not supported yet</Badge>}
            {(company.status === "not_found" || company.status === "error") && <Badge tone="bad">No job board</Badge>}
          </h2>
          {facts.length > 0 && <p className="text-sm text-muted-foreground">{facts.join(", ")}</p>}
          {source && (
            <p className="mt-1 text-sm text-muted-foreground">
              <a href={source.url} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 underline underline-offset-4 hover:text-foreground">
                {source.platform} job board <ExternalLink className="size-3.5" />
              </a>
              {source.last_checked_at && `, checked ${formatDate(source.last_checked_at, true)}`}
            </p>
          )}
          {source?.last_error && (
            <p className="mt-1 text-sm text-destructive">The last check failed: {source.last_error}</p>
          )}
          {company.status_message && <p className="mt-1 max-w-prose text-sm">{company.status_message}</p>}
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {company.status === "connected" && (
            <Button asChild variant="outline" size="sm">
              <Link href={`/jobs?company=${company.id}`}>
                {company.open_jobs.toLocaleString()} open {company.open_jobs === 1 ? "job" : "jobs"}
              </Link>
            </Button>
          )}
          {company.status !== "connected" && company.status !== "pending" && (
            <Button variant="outline" size="sm" disabled={busy} onClick={() => act(() => api("POST", `${base}/retry`))}>
              Look again
            </Button>
          )}
          <EditCompany company={company} onDone={refresh} />
          <Confirm
            trigger={
              <Button variant="ghost" size="sm" aria-label={`Remove ${company.name}`}>
                Remove
              </Button>
            }
            title={`Remove ${company.name}?`}
            description="Its jobs disappear from your list. You can add the company again later."
            action="Remove"
            onConfirm={async () => {
              await api("DELETE", base);
              await refresh();
            }}
          />
        </div>
      </div>
      {company.status === "choose" && (
        <ul className="grid gap-2">
          {company.candidates.map((c) => (
            <li key={`${c.ats}/${c.token}`} className="flex flex-wrap items-center justify-between gap-3 rounded-md bg-muted px-4 py-3">
              <div className="min-w-0 text-sm">
                <a href={c.url} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 font-semibold underline underline-offset-4">
                  {c.name ?? c.token} on {c.platform} <ExternalLink className="size-3.5" />
                </a>
                <p className="mt-0.5 text-muted-foreground">
                  {c.open_jobs} open {c.open_jobs === 1 ? "job" : "jobs"}
                  {c.sample_titles.length > 0 && `, such as ${c.sample_titles.join("; ")}`}
                </p>
              </div>
              <Button size="sm" disabled={busy} onClick={() => act(() => api("POST", `${base}/choose`, { ats: c.ats, token: c.token }))}>
                This is the one
              </Button>
            </li>
          ))}
        </ul>
      )}
      {company.evidence.length > 0 && (
        <details className="text-sm">
          <summary className="cursor-pointer font-semibold">Sponsor registers: {company.evidence.length} {company.evidence.length === 1 ? "entry" : "entries"}</summary>
          <div className="mt-3">
            <EvidenceList items={company.evidence} />
          </div>
        </details>
      )}
      {company.status === "connected" && (
        <Check
          label="Include in searches"
          checked={monitoring ?? company.monitoring}
          disabled={busy}
          aria-label={`Include ${company.name} in searches`}
          onChange={(e) => {
            const wanted = e.target.checked;
            setMonitoring(wanted);
            void act(() => api("PATCH", base, { monitoring: wanted })).finally(() => setMonitoring(null));
          }}
        />
      )}
    </li>
  );
}

function AddCompanies({ known, onDone }: { known: Company[]; onDone: () => Promise<void> }) {
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const profile = useProfile();
  const names = new Set(known.map((c) => c.name.toLowerCase()));
  const targets = (profile.data?.preferences.target_companies ?? []).filter((n) => !names.has(n.toLowerCase()));
  const companies = parseCompanies(text);

  async function submit(close: () => void) {
    setBusy(true);
    try {
      const result = await api<{ added: number; already_followed: number }>("POST", "/companies", { companies });
      const skipped = result.already_followed ? ` ${result.already_followed} were already on your list.` : "";
      toast.success(`${result.added} ${result.added === 1 ? "company" : "companies"} added.${skipped}`);
      setText("");
      await onDone();
      close();
    } catch (error) {
      const field = error instanceof ApiError && Object.entries(error.fields)[0];
      const at = field && companies[Number(field[0].match(/\d+/)?.[0])]?.name;
      toast.error(field ? `${at ? `${at}: ` : ""}${field[1]}` : errorMessage(error));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Dialog
      trigger={
        <Button>
          <Plus /> Add companies
        </Button>
      }
      title="Add companies"
      description="A careers page address finds the right job board most reliably. A name alone often works too."
    >
      {(close) => (
        <form
          className="grid gap-4"
          onSubmit={(e) => {
            e.preventDefault();
            void submit(close);
          }}
        >
          <Field label="One company per line" hint="A name, a careers page, or both separated by a comma">
            {(props) => (
              <Textarea
                {...props}
                rows={7}
                value={text}
                onChange={(e) => setText(e.target.value)}
                placeholder={"Example Company\nAnother Company, https://example.com/careers"}
              />
            )}
          </Field>
          <div className="flex flex-wrap gap-2">
            {targets.length > 0 && (
              <Button variant="outline" size="sm" onClick={() => setText((t) => [t.trim(), ...targets].filter(Boolean).join("\n"))}>
                Add my {targets.length} target {targets.length === 1 ? "company" : "companies"}
              </Button>
            )}
            <Button asChild variant="outline" size="sm">
              <label className="cursor-pointer focus-within:outline-2 focus-within:outline-offset-2">
                Read from a CSV or text file
                <input
                  type="file"
                  accept=".csv,.txt,text/csv,text/plain"
                  className="sr-only"
                  onChange={async (e) => {
                    const input = e.target;
                    const file = input.files?.[0];
                    if (!file) return;
                    if (file.size > 200_000) toast.error("This file is too large for a list of companies.");
                    else {
                      const added = await file.text();
                      setText((t) => [t.trim(), added.trim()].filter(Boolean).join("\n"));
                    }
                    input.value = "";
                  }}
                />
              </label>
            </Button>
          </div>
          {companies.length > 100 && <p className="text-sm text-destructive">Add up to 100 companies at a time.</p>}
          <Button type="submit" disabled={busy || !companies.length || companies.length > 100}>
            {companies.length > 1 ? `Add ${companies.length} companies` : "Add company"}
          </Button>
        </form>
      )}
    </Dialog>
  );
}

function EditCompany({ company, onDone }: { company: Company; onDone: () => Promise<void> }) {
  const [errors, setErrors] = useState<FieldErrors>({});
  const [busy, setBusy] = useState(false);
  async function save(form: HTMLFormElement, close: () => void) {
    setBusy(true);
    try {
      await api("PATCH", `/companies/${company.id}`, Object.fromEntries(new FormData(form)));
      setErrors({});
      await onDone();
      close();
    } catch (error) {
      if (error instanceof ApiError && Object.keys(error.fields).length) setErrors(error.fields);
      else toast.error(errorMessage(error));
    } finally {
      setBusy(false);
    }
  }
  const text = (label: string, name: "name" | "careers_url" | "category" | "industry", hint?: string) => (
    <Field label={label} path={name} hint={hint}>
      {(props) => <Input {...props} name={name} defaultValue={company[name] ?? ""} maxLength={name === "careers_url" ? 500 : 200} />}
    </Field>
  );
  return (
    <Dialog
      trigger={
        <Button variant="ghost" size="sm" aria-label={`Edit ${company.name}`}>
          Edit
        </Button>
      }
      title={`Edit ${company.name}`}
      description="These details are only for you."
    >
      {(close) => (
        <FieldErrorContext value={errors}>
          <form
            className="grid gap-4"
            onSubmit={(e) => {
              e.preventDefault();
              void save(e.currentTarget, close);
            }}
          >
            {text("Name", "name")}
            {text("Careers page", "careers_url", "If you change it, we look for the job board again.")}
            {text("Category", "category", "For example: dream job, backup")}
            {text("Industry", "industry")}
            <Field label="Country" path="country">
              {(props) => (
                <Select {...props} name="country" defaultValue={company.country ?? ""}>
                  <option value="">Not set</option>
                  {COUNTRIES.map((c) => (
                    <option key={c.code} value={c.code}>
                      {c.name}
                    </option>
                  ))}
                </Select>
              )}
            </Field>
            <Button type="submit" disabled={busy}>
              Save
            </Button>
          </form>
        </FieldErrorContext>
      )}
    </Dialog>
  );
}
