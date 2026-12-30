"use client";

import { ArrowLeft, Check as Tick, Download, ExternalLink, X } from "lucide-react";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useState } from "react";
import { toast } from "sonner";
import useSWR from "swr";
import { LivePage } from "@/components/live-page";
import { Tracking } from "@/components/tracking";
import { Button } from "@/components/ui/button";
import { Confirm } from "@/components/ui/dialog";
import { Check, Field, Input, Select, Textarea } from "@/components/ui/fields";
import { Badge, LoadError, Loading, PageHeader, Section } from "@/components/ui/page";
import { api, errorMessage, fetcher, type ApplicationDetail, type ApplicationQuestion } from "@/lib/api";
import { badgeOf, forgetLists, refreshFor } from "@/lib/applications";
import { formatDate } from "@/lib/utils";

type Value = ApplicationQuestion["value"];
const SOURCES: Record<string, string> = {
  profile: "from your profile",
  preferences: "from your job preferences",
  resume: "your resume",
  bank: "from your answers",
  draft: "written for this job",
  rule: "from your settings",
  you: "your answer",
};
const EXPLAIN: Partial<Record<ApplicationDetail["status"], string>> = {
  queued: "JobPilot starts as soon as a browser is free, usually within a minute.",
  running: "JobPilot is filling in the form and checking the answers. You can leave this page.",
};

export default function ApplicationPage() {
  const { id } = useParams<{ id: string }>();
  const { data: a, error, mutate } = useSWR<ApplicationDetail>(`/applications/${id}`, fetcher, {
    refreshInterval: (x) => refreshFor([x?.status]),
  });
  const router = useRouter();
  const [busy, setBusy] = useState(false);
  if (error && !a) return <LoadError message={errorMessage(error)} retry={() => void mutate()} />;
  if (!a) return <Loading />;

  async function act(path: string, body?: object, method: "POST" | "PUT" | "PATCH" = "POST") {
    setBusy(true);
    try {
      await mutate(await api<ApplicationDetail>(method, `/applications/${id}${path}`, body), { revalidate: false });
      void forgetLists();
      return true;
    } catch (caught) {
      toast.error(errorMessage(caught));
      return false;
    } finally {
      setBusy(false);
    }
  }
  const open = a.questions.filter((q) => q.open);
  const again = (["by_hand", "failed", "cancelled"].includes(a.status) || (a.status === "needs_info" && !open.length)) && !a.job_closed;
  const outcome = ["by_hand", "unclear"].includes(a.status);
  const answered = a.questions.filter((q) => !q.open && (q.filename || (q.value !== null && q.value !== "" && q.value !== false && !(Array.isArray(q.value) && !q.value.length))));

  return (
    <>
      <Link href="/applications" className="mb-4 inline-flex min-h-11 items-center gap-1.5 text-sm font-semibold hover:text-primary sm:min-h-0">
        <ArrowLeft className="size-4" /> Applications
      </Link>
      <PageHeader title={a.title} description={[a.company, ...a.locations.slice(0, 3)].join(", ")}>
        {a.url && (
          <Button asChild variant="outline">
            <a href={a.url} target="_blank" rel="noreferrer">
              {a.stage ? "Open the posting" : "Open the form"} <ExternalLink />
            </a>
          </Button>
        )}
        {a.manual && (
          <Confirm
            trigger={<Button variant="outline">Delete</Button>}
            title="Delete this application?"
            description="Its notes, interviews and history are deleted too. This cannot be undone."
            action="Delete the application"
            onConfirm={async () => {
              await api("DELETE", `/applications/${id}`);
              void forgetLists();
              router.push("/applications");
            }}
          />
        )}
        {["queued", "running", "needs_info", "needs_you"].includes(a.status) && (
          <Confirm
            trigger={<Button variant="outline">Cancel</Button>}
            title="Cancel this application?"
            description="JobPilot stops and nothing is sent. You can start again later."
            action="Cancel the application"
            onConfirm={async () => {
              await act("/cancel");
            }}
          />
        )}
      </PageHeader>

      <div aria-live="polite" className="mb-8 grid justify-items-start gap-2 rounded-lg bg-muted p-5">
        <Badge outlined tone={badgeOf(a).tone}>
          {badgeOf(a).label}
        </Badge>
        {(a.message ?? EXPLAIN[a.status]) && <p>{a.message ?? EXPLAIN[a.status]}</p>}
        {a.status === "submitted" && (
          <>
            <p>
              {a.confirmed_by === "website" ? "The website confirmed it" : "You sent it yourself"} on {formatDate(a.submitted_at!, a.confirmed_by === "website")}.
            </p>
            {a.confirmation?.text && <blockquote className="border-l-2 pl-3 text-sm break-words">{a.confirmation.text}</blockquote>}
            {a.confirmation?.reference && (
              <p className="text-sm">
                Reference: <strong>{a.confirmation.reference}</strong>
              </p>
            )}
          </>
        )}
        {(again || outcome) && (
          <div className="mt-2 flex flex-wrap gap-2">
            {again && (
              <Button disabled={busy} onClick={() => act("/retry")}>
                Let JobPilot try again
              </Button>
            )}
            {outcome && (
              <Button variant="outline" disabled={busy} onClick={() => act("/outcome", { sent: true })}>
                {a.status === "unclear" ? "It arrived" : "I applied myself"}
              </Button>
            )}
            {a.status === "unclear" && (
              <Button variant="outline" disabled={busy} onClick={() => act("/outcome", { sent: false })}>
                It did not arrive
              </Button>
            )}
          </div>
        )}
      </div>

      {a.status === "needs_you" && <LivePage id={a.id} company={a.company} wantsCode={a.wants_code} refresh={() => void mutate()} />}
      {open.length > 0 && <Questions key={open.map((q) => q.field.key).join()} questions={open} busy={busy} save={(answers) => act("/answers", { answers }, "PUT")} />}

      <Tracking application={a} update={(next) => void mutate(next, { revalidate: false })} />

      {a.details.length > 0 && (
        <Section title="Your details" description="Copy them into the form.">
          <dl className="divide-y border-y text-sm">
            {a.details.map(([label, value]) => (
              <div key={label} className="grid gap-1 py-2.5 sm:grid-cols-[14rem_1fr_auto] sm:gap-4">
                <dt className="text-muted-foreground">{label}</dt>
                <dd className="break-words whitespace-pre-wrap">{value}</dd>
                <Button
                  variant="ghost"
                  size="sm"
                  className="justify-self-start"
                  aria-label={`Copy ${label}`}
                  onClick={() =>
                    navigator.clipboard.writeText(value).then(
                      () => toast.success("Copied"),
                      () => toast.error("Your browser did not allow copying. Select the text instead."),
                    )
                  }
                >
                  Copy
                </Button>
              </div>
            ))}
          </dl>
        </Section>
      )}

      {a.checks.length > 0 && (
        <Section title="Checks" description={a.submitted_at ? "Made before it was sent." : "Made so far."}>
          <ul className="grid gap-2 text-sm">
            {a.checks.map((c) => (
              <li key={c.label} className="flex gap-2">
                {c.ok ? <Tick className="mt-0.5 size-4 shrink-0 text-success" /> : <X className="mt-0.5 size-4 shrink-0 text-destructive" />}
                <span>
                  {c.label}
                  {c.detail && <span className="block text-muted-foreground">{c.detail}</span>}
                </span>
              </li>
            ))}
          </ul>
        </Section>
      )}

      {(a.resume || a.resume_filename) && (
        <Section title="Resume">
          <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
            <p>
              {a.resume ? `${a.resume.title}, version ${a.resume.version_no}${a.resume.tailored ? ", made for this job" : ""}` : "The resume was deleted. The file that was sent is kept here."}
            </p>
            {a.resume_filename && (
              <Button asChild variant="outline" size="sm">
                <a href={`/api/applications/${a.id}/resume`} download>
                  <Download /> The file as it was sent
                </a>
              </Button>
            )}
            {a.resume?.resume_id && (
              <Link href={`/resumes/${a.resume.resume_id}`} className="text-sm font-semibold underline underline-offset-4">
                Open it
              </Link>
            )}
          </div>
        </Section>
      )}

      {answered.length > 0 && (
        <Section title="Answers" description={a.submitted_at && a.confirmed_by === "website" ? "As they were sent." : "As JobPilot has them now."}>
          <dl className="divide-y border-y text-sm">
            {answered.map((q) => (
              <div key={q.field.key} className="grid gap-1 py-2.5 sm:grid-cols-[14rem_1fr] sm:gap-4">
                <dt className="text-muted-foreground">{q.field.label}</dt>
                <dd className="min-w-0 break-words whitespace-pre-wrap">
                  {q.filename ?? show(q.value)}
                  {q.source && <span className="block text-xs text-muted-foreground">{SOURCES[q.source]}</span>}
                </dd>
              </div>
            ))}
          </dl>
        </Section>
      )}

      {(a.has_filled_picture || a.has_confirmation_picture) && (
        <Section title="Pictures" description="Only you can open these.">
          <ul className="flex flex-wrap gap-4 text-sm font-semibold">
            {a.has_filled_picture && (
              <li>
                <a className="underline underline-offset-4" href={`/api/applications/${a.id}/picture/filled`} target="_blank" rel="noreferrer">
                  The filled form
                </a>
              </li>
            )}
            {a.has_confirmation_picture && (
              <li>
                <a className="underline underline-offset-4" href={`/api/applications/${a.id}/picture/confirmation`} target="_blank" rel="noreferrer">
                  The page after sending
                </a>
              </li>
            )}
          </ul>
        </Section>
      )}

      {a.job_id && !a.job_closed && (
        <Link href={`/jobs/${a.job_id}`} className="text-sm font-semibold underline underline-offset-4">
          Back to the job
        </Link>
      )}
    </>
  );
}

const show = (value: Value) => (Array.isArray(value) ? value.join(", ") : value === true ? "Yes" : String(value ?? ""));

function Questions({
  questions,
  busy,
  save,
}: {
  questions: ApplicationQuestion[];
  busy: boolean;
  save: (answers: { key: string; value: Value; save: boolean }[]) => Promise<boolean>;
}) {
  const [values, setValues] = useState<Record<string, Value>>(() => Object.fromEntries(questions.map((q) => [q.field.key, q.value])));
  const [keep, setKeep] = useState<Record<string, boolean>>(() => Object.fromEntries(questions.map((q) => [q.field.key, q.can_save && !q.field.open_question])));
  const missing = questions.filter((q) => {
    const v = values[q.field.key];
    return v === null || v === "" || v === false || (Array.isArray(v) && !v.length);
  });
  return (
    <form
      className="mb-10 rounded-lg border p-5"
      onSubmit={(e) => {
        e.preventDefault();
        void save(
          questions
            .filter((q) => !missing.includes(q))
            .map((q) => ({ key: q.field.key, value: values[q.field.key], save: q.can_save && !!keep[q.field.key] })),
        );
      }}
    >
      <h2 className="text-lg font-bold">JobPilot needs your answer</h2>
      <p className="mt-1 text-sm text-muted-foreground">Everything else is ready. Once these are answered, the application is sent.</p>
      <div className="mt-5 grid max-w-2xl gap-6">
        {questions.map((q) => (
          <div key={q.field.key} className="grid gap-2">
            <Question question={q} value={values[q.field.key]} set={(v) => setValues({ ...values, [q.field.key]: v })} />
            {q.note && <p className="text-sm">{q.note}</p>}
            {q.can_save && (
              <Check
                label="Use this answer for other applications too"
                checked={!!keep[q.field.key]}
                onChange={(e) => setKeep({ ...keep, [q.field.key]: e.target.checked })}
              />
            )}
          </div>
        ))}
        <Button type="submit" className="justify-self-start" disabled={busy || missing.length === questions.length}>
          {missing.length ? "Save answers" : "Save and send the application"}
        </Button>
      </div>
    </form>
  );
}

function Question({ question: q, value, set }: { question: ApplicationQuestion; value: Value; set: (v: Value) => void }) {
  const { kind, label, options, help, max_length } = q.field;
  if (kind === "checkbox") return <Check label={label} checked={value === true} onChange={(e) => set(e.target.checked)} />;
  if (kind === "multi" && options.length) {
    const chosen = Array.isArray(value) ? value : [];
    return (
      <fieldset>
        <legend className="text-sm font-semibold">{label}</legend>
        {options.map((o) => (
          <Check key={o} label={o} checked={chosen.includes(o)} onChange={(e) => set(e.target.checked ? [...chosen, o] : chosen.filter((x) => x !== o))} />
        ))}
      </fieldset>
    );
  }
  const text = Array.isArray(value) ? value.join(", ") : typeof value === "string" ? value : "";
  return (
    <Field label={label} hint={help ?? undefined}>
      {(p) =>
        kind === "select" ? (
          <Select {...p} value={text} onChange={(e) => set(e.target.value || null)}>
            <option value="">Choose</option>
            {options.map((o) => (
              <option key={o}>{o}</option>
            ))}
          </Select>
        ) : kind === "textarea" || q.field.open_question ? (
          <Textarea {...p} className="min-h-36" value={text} maxLength={max_length ?? 20_000} onChange={(e) => set(e.target.value)} />
        ) : (
          <Input
            {...p}
            type={{ email: "email", phone: "tel", url: "url", number: "number", date: "date" }[kind as string] ?? "text"}
            step={kind === "number" ? "any" : undefined}
            maxLength={max_length ?? undefined}
            value={text}
            onChange={(e) => set(e.target.value)}
          />
        )
      }
    </Field>
  );
}
