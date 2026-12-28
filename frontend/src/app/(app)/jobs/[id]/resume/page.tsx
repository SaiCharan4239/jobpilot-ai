"use client";

import { ArrowLeft, Check, Download, Pencil, X } from "lucide-react";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useState, type ReactNode } from "react";
import { toast } from "sonner";
import useSWR from "swr";
import { Button } from "@/components/ui/button";
import { Textarea } from "@/components/ui/fields";
import { Badge, LoadError, Loading, PageHeader, Section } from "@/components/ui/page";
import { api, errorMessage, fetcher, type JobDetail, type JobResume, type ResumeChange, type ResumeContent } from "@/lib/api";
import { wordDiff } from "@/lib/diff";
import { cn } from "@/lib/utils";

type Decision = ResumeChange["decision"];

export default function JobResumePage() {
  const { id } = useParams<{ id: string }>();
  const router = useRouter();
  const url = `/jobs/${id}/resume`;
  const job = useSWR<JobDetail>(`/jobs/${id}`, fetcher);
  const state = useSWR<JobResume>(url, fetcher, {
    refreshInterval: (s) => (s?.status === "pending" ? 1500 : 0),
  });
  const [busy, setBusy] = useState(false);
  const error = job.error ?? state.error;
  if (error) {
    return (
      <LoadError
        message={errorMessage(error)}
        retry={() => {
          void job.mutate();
          void state.mutate();
        }}
      />
    );
  }
  if (!job.data || !state.data) return <Loading />;
  const data = state.data;
  const { proposal } = data;

  async function send(method: "PATCH" | "POST", path: string, body: object) {
    setBusy(true);
    try {
      const next = await api<JobResume>(method, path, body);
      await state.mutate(next, { revalidate: false });
      return true;
    } catch (e) {
      toast.error(errorMessage(e));
      await state.mutate();
      return false;
    } finally {
      setBusy(false);
    }
  }
  const decide = (changes: { id: string; decision: Decision; text?: string }[]) =>
    send("PATCH", url, { revision: data.revision, changes });
  async function approve() {
    if (await send("POST", `${url}/approve`, { revision: data.revision })) {
      toast.success("Approved. This job uses the tailored resume.");
      router.push(`/jobs/${id}`);
    }
  }

  const header = (
    <>
      <Link href={`/jobs/${id}`} className="mb-4 inline-flex min-h-11 items-center gap-1.5 text-sm font-semibold hover:text-primary sm:min-h-0">
        <ArrowLeft className="size-4" /> Back to the job
      </Link>
      <PageHeader title="Resume for this job" description={`${job.data.title}, ${job.data.company}`} />
    </>
  );
  if (data.status === "pending") {
    return (
      <>
        {header}
        <p role="status" className="mb-4 font-semibold">
          Comparing your resume with this job. This can take up to a minute.
        </p>
        <Loading />
      </>
    );
  }
  if (data.status !== "review" || !proposal || !data.preview) {
    return (
      <>
        {header}
        <div className="grid justify-items-start gap-3">
          <p>{data.status === "failed" ? "The draft could not be made." : "There is no draft to check."}</p>
          <Button asChild variant="outline">
            <Link href={`/jobs/${id}`}>Choose how to proceed</Link>
          </Button>
        </div>
      </>
    );
  }

  const { changes, keywords } = proposal;
  const open = changes.filter((c) => c.decision === "undecided");
  const accepted = changes.filter((c) => c.decision === "accepted").length;
  return (
    <>
      {header}
      {proposal.warning && (
        <p role="alert" className="mb-6 rounded-md bg-muted px-4 py-3">
          {proposal.warning}
        </p>
      )}

      <Section
        title="Suggested changes"
        description={data.base ? `Based on “${data.base.title}”, version ${data.base.version_no}, which stays as it is.` : undefined}
      >
        {changes.length === 0 ? (
          <p>No changes to suggest. Your resume already puts what this job asks for first.</p>
        ) : (
          <>
            {open.length > 1 && (
              <div className="mb-4 flex flex-wrap gap-2">
                <Button size="sm" variant="outline" disabled={busy} onClick={() => void decide(open.map((c) => ({ id: c.id, decision: "accepted" })))}>
                  Accept all {open.length}
                </Button>
                <Button size="sm" variant="outline" disabled={busy} onClick={() => void decide(open.map((c) => ({ id: c.id, decision: "rejected" })))}>
                  Reject all {open.length}
                </Button>
              </div>
            )}
            <ul className="divide-y border-y">
              {changes.map((change) => (
                <ChangeItem key={change.id} change={change} busy={busy} decide={(c) => decide([c])} />
              ))}
            </ul>
          </>
        )}
        {proposal.dropped > 0 && (
          <p className="mt-3 text-sm text-muted-foreground">
            {proposal.dropped} {proposal.dropped === 1 ? "suggestion was" : "suggestions were"} left out, because{" "}
            {proposal.dropped === 1 ? "it" : "they"} said more than your resume does.
          </p>
        )}
      </Section>

      <Section title="Skills this job asks for" description="Compared with the resume you started from.">
        <dl className="grid gap-4 text-sm [&_dt]:font-bold">
          <div>
            <dt>In your resume</dt>
            <dd>{keywords.in_resume.join(", ") || "None that we recognise."}</dd>
          </div>
          {keywords.only_in_profile.length > 0 && (
            <div>
              <dt>In your profile, but not in this resume</dt>
              <dd>{keywords.only_in_profile.join(", ")}</dd>
              <dd className="text-muted-foreground">You can add them to the resume after approving it.</dd>
            </div>
          )}
          {keywords.missing.length > 0 && (
            <div>
              <dt>In neither</dt>
              <dd>{keywords.missing.join(", ")}</dd>
              <dd className="text-muted-foreground">We never add these. Add one yourself only if you have it.</dd>
            </div>
          )}
        </dl>
      </Section>

      <Section title="Tips" description="For you to act on. Nothing here is applied.">
        <ul className="grid list-disc gap-2 pl-5 text-sm">
          {proposal.format_notes.map((n) => (
            <li key={n.text}>
              {n.level === "problem" && <span className="font-bold">Fix this: </span>}
              {n.text}
            </li>
          ))}
          {proposal.points > 0 && (
            <li>
              {proposal.points_with_result} of {proposal.points} {proposal.points === 1 ? "point states" : "points state"} a
              measurable result, such as a number or an amount.
            </li>
          )}
          {proposal.recommendations.map((r) => (
            <li key={r}>{r}</li>
          ))}
        </ul>
      </Section>

      <Section title="The draft" description={`With ${accepted} accepted ${accepted === 1 ? "change" : "changes"}.`}>
        <div className="mb-4 flex flex-wrap gap-2">
          {(["pdf", "docx"] as const).map((format) => (
            <Button key={format} asChild size="sm" variant="outline">
              <a href={`/api${url}/draft?format=${format}`} download>
                <Download /> {format === "pdf" ? "PDF" : "Word"}
              </a>
            </Button>
          ))}
        </div>
        <ResumeView content={data.preview} />
      </Section>

      <div className="sticky bottom-0 -mx-4 flex flex-wrap items-center justify-between gap-3 border-t bg-background px-4 py-4">
        <p role="status" className="text-sm">
          {open.length > 0
            ? `${open.length} ${open.length === 1 ? "suggestion needs" : "suggestions need"} your decision.`
            : "Approving saves this draft as a resume of its own. It does not send an application."}
        </p>
        <Button onClick={approve} disabled={busy || open.length > 0}>
          <Check /> Approve this resume
        </Button>
      </div>
    </>
  );
}

function ChangeItem({
  change,
  busy,
  decide,
}: {
  change: ResumeChange;
  busy: boolean;
  decide: (c: { id: string; decision: Decision; text?: string }) => Promise<boolean>;
}) {
  const [text, setText] = useState<string | null>(null);
  const isText = change.kind === "summary" || change.kind === "bullet";
  const title = { summary: "Summary", skills: "Skills", bullet: change.label, bullet_order: change.label, project_order: "Projects" }[change.kind];
  const kind = { summary: "New text", skills: "New order", bullet: "New text", bullet_order: "New order", project_order: "New order" }[change.kind];
  const { decision } = change;
  return (
    <li aria-label={`${title}, ${kind}`} className="grid gap-3 py-5">
      <div className="flex flex-wrap items-center gap-2">
        <h3 className="font-bold">{title}</h3>
        <Badge>{change.edited ? "Your text" : kind}</Badge>
        {decision === "accepted" && <Badge tone="good">Accepted</Badge>}
        {decision === "rejected" && <Badge tone="bad">Rejected</Badge>}
      </div>
      <div className={cn("grid gap-4 text-sm md:grid-cols-2", decision === "rejected" && "[&>div:last-child]:opacity-55")}>
        <div>
          <p className="mb-1 font-semibold text-muted-foreground">Now</p>
          <Side change={change} values={change.before} />
        </div>
        <div>
          <p className="mb-1 font-semibold text-muted-foreground">Suggested</p>
          {text !== null ? (
            <Textarea aria-label="Your text" autoFocus rows={4} maxLength={change.kind === "bullet" ? 1000 : 5000} value={text} onChange={(e) => setText(e.target.value)} />
          ) : isText ? (
            <p className="break-words">
              {wordDiff(change.before[0] ?? "", change.after[0]).map((part, i) => (
                <span key={i}>
                  {i > 0 && " "}
                  {part.added && change.before.length ? <mark className="rounded-sm bg-success/18 px-0.5 text-foreground">{part.text}</mark> : part.text}
                </span>
              ))}
            </p>
          ) : (
            <Side change={change} values={change.after} />
          )}
        </div>
      </div>
      {!change.edited && change.reason && <p className="text-sm text-muted-foreground">{change.reason}</p>}
      {change.not_in_resume.length > 0 && (
        <p className="text-sm">
          <span className="font-semibold">Not in your resume so far:</span> {change.not_in_resume.join(", ")}. Keep it only if it is true.
        </p>
      )}
      <div className="flex flex-wrap gap-2">
        {text !== null ? (
          <>
            <Button size="sm" disabled={busy || !text.trim()} onClick={async () => (await decide({ id: change.id, decision: "accepted", text: text.trim() })) && setText(null)}>
              Use my text
            </Button>
            <Button size="sm" variant="outline" onClick={() => setText(null)}>
              Cancel
            </Button>
          </>
        ) : (
          <>
            {decision !== "accepted" && (
              <Button size="sm" variant="outline" disabled={busy} onClick={() => void decide({ id: change.id, decision: "accepted" })}>
                <Check /> Accept
              </Button>
            )}
            {decision !== "rejected" && (
              <Button size="sm" variant="outline" disabled={busy} onClick={() => void decide({ id: change.id, decision: "rejected" })}>
                <X /> Reject
              </Button>
            )}
            {isText && (
              <Button size="sm" variant="outline" disabled={busy} onClick={() => setText(change.after[0])}>
                <Pencil /> Edit
              </Button>
            )}
          </>
        )}
      </div>
    </li>
  );
}

function Side({ change, values }: { change: ResumeChange; values: string[] }) {
  if (!values.length) return <p className="text-muted-foreground">Nothing</p>;
  if (change.kind === "skills" && !change.groups) return <p>{values.join(", ")}</p>;
  if (values.length === 1) return <p className="break-words">{values[0]}</p>;
  return (
    <ol className="grid list-decimal gap-1 pl-5">
      {values.map((v, i) => (
        <li key={i} className="break-words">
          {v}
        </li>
      ))}
    </ol>
  );
}

const join = (values: (string | null)[], by = ", ") => values.filter(Boolean).join(by);

const TITLES = {
  summary: "Summary",
  skills: "Skills",
  experience: "Experience",
  projects: "Projects",
  education: "Education",
  certifications: "Certifications",
  achievements: "Achievements",
  languages: "Languages",
};

/** The text of a resume, with the headings and their order from the uploaded file. */
function ResumeView({ content: c }: { content: ResumeContent }) {
  const points = (items: string[]) =>
    items.length > 0 && (
      <ul className="list-disc pl-5">
        {items.map((h, i) => (
          <li key={i}>{h}</li>
        ))}
      </ul>
    );
  const dates = (start: string | null, end: string | null) => join([start, end], " – ");
  const parts: Record<keyof typeof TITLES, ReactNode> = {
    summary: c.summary && <p>{c.summary}</p>,
    skills: c.skill_groups.length
      ? c.skill_groups.map((g, i) => (
          <p key={i}>
            {g.name && <strong>{g.name}: </strong>}
            {g.skills.join(", ")}
          </p>
        ))
      : c.skills.join(", "),
    experience: c.experience.length > 0 &&
      c.experience.map((e, i) => (
        <div key={i}>
          <p className="font-semibold">{join(c.style?.company_first ? [e.company, e.title] : [e.title, e.company])}</p>
          <p className="text-muted-foreground">{join([e.location, dates(e.start_date, e.end_date ?? (e.is_current ? "Present" : null))], " | ")}</p>
          {e.team && <p className="italic">{e.team}</p>}
          {points(e.highlights)}
        </div>
      )),
    projects: c.projects.length > 0 &&
      c.projects.map((p, i) => (
        <div key={i}>
          <p className="font-semibold">{p.name}</p>
          {p.description && <p>{p.description}</p>}
          {p.technologies.length > 0 && <p className="text-muted-foreground">Technologies: {p.technologies.join(", ")}</p>}
        </div>
      )),
    education: c.education.length > 0 &&
      c.education.map((e, i) => (
        <div key={i}>
          <p className="font-semibold">{join([e.degree, e.specialization])}</p>
          <p className="text-muted-foreground">{join([e.institution, dates(e.start_date, e.end_date), e.grade], " | ")}</p>
          {points(e.achievements)}
        </div>
      )),
    certifications: points(c.certifications.map((x) => join([x.name, x.issuer, x.date]))),
    achievements: points(c.achievements),
    languages: c.languages.join(", "),
  };
  const own = c.style?.sections ?? [];
  const keys = Object.keys(TITLES) as (keyof typeof TITLES)[];
  const sections = [
    ...own.map((s) => ({
      title: s.title,
      body: s.key === "extra" ? points(c.extra_sections.find((x) => x.title === s.title)?.items ?? []) : parts[s.key],
    })),
    ...keys.filter((key) => !own.some((s) => s.key === key)).map((key) => ({ title: TITLES[key], body: parts[key] })),
    ...c.extra_sections
      .filter((x) => !own.some((s) => s.key === "extra" && s.title === x.title))
      .map((x) => ({ title: x.title, body: points(x.items) })),
  ];
  return (
    <div className="grid gap-2 rounded-lg border p-5 text-sm break-words sm:p-8">
      <div className={cn("grid gap-1", c.style?.centered && "text-center")}>
        <p className="text-xl font-extrabold">{c.full_name}</p>
        {c.headline && <p className="font-semibold">{c.headline}</p>}
        <p className="text-muted-foreground">{join([c.location, c.email, c.phone, ...c.links], " | ")}</p>
      </div>
      {sections.map(
        ({ title, body }) =>
          body && (
            <section key={title} className="grid gap-2">
              <h4 className="mt-4 border-b pb-1 font-bold">{title}</h4>
              {body}
            </section>
          ),
      )}
    </div>
  );
}
