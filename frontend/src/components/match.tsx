"use client";

import { Check, ExternalLink, Sparkles, X } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";
import { api, errorMessage, type Evidence, type JobDetail } from "@/lib/api";
import { CRITERIA, ELIGIBILITY, scoreWord, SIGNALS, SPONSORSHIP } from "@/lib/match";
import { countryName } from "@/lib/reference";
import { cn, formatDate } from "@/lib/utils";
import { Button } from "./ui/button";
import { Badge } from "./ui/page";

/** The number says how well a job fits. Whether the person may take it is shown separately. */
export function Score({ value, muted }: { value: number | null; muted?: boolean }) {
  if (value === null) {
    return (
      <span className="grid w-14 shrink-0 content-start text-center text-xs text-muted-foreground" title="The posting says too little to compare">
        No score
      </span>
    );
  }
  return (
    <span className={cn("grid w-14 shrink-0 content-start text-center", muted && "opacity-60")}>
      <span className="text-2xl leading-none font-extrabold tabular-nums">{value}</span>
      <span className="mt-1 text-xs text-muted-foreground">{scoreWord(value)}</span>
    </span>
  );
}

export function EvidenceList({ items }: { items: Evidence[] }) {
  return (
    <ul className="grid gap-4">
      {items.map((e) => (
        <li key={`${e.scope}${e.country}${e.signal}${e.quote}`} className="border-l-2 pl-4 text-sm">
          <p className="font-semibold">
            {SIGNALS[e.signal]}
            {e.country && `, ${countryName(e.country)}`}
          </p>
          <p className="mt-0.5 break-words">“{e.quote}”</p>
          <p className="mt-0.5 text-muted-foreground">
            <a href={e.source_url} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 underline underline-offset-4 hover:text-foreground">
              {e.source_name} <ExternalLink className="size-3" />
            </a>
            {e.source_date && `, dated ${formatDate(e.source_date)}`}, checked {formatDate(e.verified_at)}, {e.confidence} confidence
          </p>
        </li>
      ))}
    </ul>
  );
}

export function MatchPanel({ job, refresh }: { job: JobDetail; refresh: () => void }) {
  const { match } = job;
  if (!match) {
    return (
      <section className="mb-8 rounded-lg bg-muted p-5">
        <h2 className="text-lg font-bold">Not compared with your profile yet</h2>
        <p className="mt-1 text-sm">Open jobs are compared after each search and each profile change.</p>
      </section>
    );
  }
  const own = job.evidence.filter((e) => e.scope === "job");
  const company = job.evidence.filter((e) => e.scope === "company");
  const visaMatters = match.eligibility_status !== "eligible" || match.countries.some((c) => !c.authorized);
  return (
    <section aria-label="Match" className="mb-10 grid gap-8 rounded-lg bg-muted p-5 sm:p-6">
      <div className="flex flex-wrap items-start gap-x-6 gap-y-3">
        <Score value={match.job_match_score} />
        <div className="min-w-0 flex-1 basis-64">
          <h2 className="text-lg font-bold">{match.recommendation}</h2>
          <p className="mt-1 text-sm">{match.reasoning}</p>
          <div className="mt-2 flex flex-wrap gap-1.5">
            <Tag {...ELIGIBILITY[match.eligibility_status]} />
            {visaMatters && <Tag {...SPONSORSHIP[match.visa_status]} />}
          </div>
          {match.outdated && <p className="mt-2 text-sm font-semibold">Your profile has changed since. The score is being updated.</p>}
        </div>
      </div>

      <div>
        <h3 className="font-bold">How the score is made up</h3>
        <ul className="mt-2 grid gap-3">
          {match.parts.map((part) => (
            <li key={part.criterion} className="grid gap-x-4 gap-y-1 text-sm sm:grid-cols-[11rem_1fr]">
              <p>
                <span className="font-semibold">{CRITERIA[part.criterion]}</span>{" "}
                <span className="text-muted-foreground">{part.weight}%</span>
              </p>
              <div>
                <div className="flex items-center gap-3">
                  <div className="h-2 flex-1 overflow-hidden rounded-full bg-border" aria-hidden>
                    {part.score !== null && <div className="h-full bg-ring" style={{ width: `${part.score}%` }} />}
                  </div>
                  <span className="w-20 text-right whitespace-nowrap tabular-nums">{part.score ?? "Not counted"}</span>
                </div>
                <p className="mt-0.5 text-muted-foreground">{part.text}</p>
              </div>
            </li>
          ))}
        </ul>
        {match.known_weight < 100 && (
          <p className="mt-3 text-sm text-muted-foreground">
            {match.job_match_score === null
              ? "Too little is known to give a score."
              : `The score uses the ${match.known_weight}% of the criteria that are known.`}
          </p>
        )}
      </div>

      {(match.skills_matched.length > 0 || match.missing_skills.length > 0) && (
        <div className="grid gap-5 sm:grid-cols-2">
          <Skills title="Skills you have" items={match.skills_matched} empty="None found in the posting." icon="have" />
          <Skills title="Not in your profile" items={match.missing_skills} empty="Nothing that we recognise." icon="missing" />
        </div>
      )}

      {(visaMatters || own.length > 0) && (
        <div className="grid gap-5">
          <div>
            <h3 className="font-bold">Visa sponsorship for this job</h3>
            <ul className="mt-1 text-sm">
              {match.countries.map((c) => (
                <li key={c.country}>
                  {c.country && <span className="font-semibold">{countryName(c.country)}: </span>}
                  {c.authorized ? "You are allowed to work here." : c.reason}
                </li>
              ))}
            </ul>
          </div>
          {own.length > 0 && <EvidenceList items={own} />}
          {company.length > 0 && (
            <div>
              <h3 className="font-bold">About the employer</h3>
              <p className="mt-1 mb-3 text-sm text-muted-foreground">
                A place on a sponsor register does not mean that the employer sponsors this job.
              </p>
              <EvidenceList items={company} />
            </div>
          )}
        </div>
      )}
      <ReviewBlock job={job} refresh={refresh} />
    </section>
  );
}

const Tag = ({ label, tone }: { label: string; tone: "neutral" | "good" | "bad" | "primary" }) => (
  <Badge tone={tone} outlined>
    {label}
  </Badge>
);

function Skills({ title, items, empty, icon }: { title: string; items: string[]; empty: string; icon: "have" | "missing" }) {
  const Icon = icon === "have" ? Check : X;
  return (
    <div>
      <h3 className="font-bold">{title}</h3>
      {items.length ? (
        <ul className="mt-2 flex flex-wrap gap-x-4 gap-y-1 text-sm">
          {items.map((s) => (
            <li key={s} className="flex items-center gap-1">
              <Icon className={cn("size-3.5 shrink-0", icon === "have" ? "text-success" : "text-muted-foreground")} aria-hidden /> {s}
            </li>
          ))}
        </ul>
      ) : (
        <p className="mt-1 text-sm text-muted-foreground">{empty}</p>
      )}
    </div>
  );
}

function ReviewBlock({ job, refresh }: { job: JobDetail; refresh: () => void }) {
  const [busy, setBusy] = useState(false);
  const { review } = job;
  const pending = job.review_status === "pending";
  async function ask() {
    setBusy(true);
    try {
      await api("POST", `/jobs/${job.id}/review`);
      refresh();
    } catch (error) {
      toast.error(errorMessage(error));
    } finally {
      setBusy(false);
    }
  }
  if (!review && !job.review_available) return null;
  return (
    <div className="border-t pt-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h3 className="font-bold">Detailed review by Claude</h3>
        {job.review_available && (!review || review.outdated || job.review_status === "failed") && (
          <Button size="sm" variant="outline" onClick={ask} disabled={busy || pending}>
            <Sparkles /> {pending ? "Reading the posting" : review ? "Review again" : "Review this job"}
          </Button>
        )}
      </div>
      {job.review_status === "failed" && <p className="mt-2 text-sm text-destructive">The review did not work. Try again.</p>}
      {!review && !pending && job.review_status !== "failed" && (
        <p className="mt-1 max-w-prose text-sm text-muted-foreground">
          Claude compares the posting with your experience, education, skills and projects. Your name, contact details,
          nationality and visa situation are not sent.
        </p>
      )}
      {review && (
        <div className="mt-3 grid gap-4 text-sm">
          {review.outdated && <p className="font-semibold">Your profile or the posting has changed since this review.</p>}
          <p className="max-w-prose text-base">{review.summary}</p>
          {review.matches.length > 0 && (
            <dl className="grid gap-2">
              {review.matches.map((m) => (
                <div key={m.requirement + m.evidence}>
                  <dt className="font-semibold">{m.requirement}</dt>
                  <dd className="text-muted-foreground">From your profile: “{m.evidence}”</dd>
                </div>
              ))}
            </dl>
          )}
          <Points title="What your profile does not show" items={review.gaps} />
          <Points title="Ask the employer" items={review.questions} />
        </div>
      )}
    </div>
  );
}

function Points({ title, items }: { title: string; items: string[] }) {
  if (!items.length) return null;
  return (
    <div>
      <h4 className="font-semibold">{title}</h4>
      <ul className="mt-1 list-disc pl-5">
        {items.map((i) => (
          <li key={i}>{i}</li>
        ))}
      </ul>
    </div>
  );
}
