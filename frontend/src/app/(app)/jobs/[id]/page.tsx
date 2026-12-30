"use client";

import { ArrowLeft, ExternalLink } from "lucide-react";
import Link from "next/link";
import { useParams } from "next/navigation";
import useSWR from "swr";
import { ApplyButton, AutomaticNote } from "@/components/apply";
import { JobResumePanel, ShortlistButton } from "@/components/job-resume";
import { MatchPanel } from "@/components/match";
import { Button } from "@/components/ui/button";
import { Badge, LoadError, Loading, PageHeader } from "@/components/ui/page";
import { errorMessage, fetcher, type JobDetail } from "@/lib/api";
import { jobFacts, placeText } from "@/lib/jobs";
import { countryName } from "@/lib/reference";
import { formatDate } from "@/lib/utils";

const EVENTS = { changed: "Changed", closed: "Closed", reopened: "Opened again" };
const FIELDS: Record<string, string> = { salary_min: "salary", salary_max: "salary" };

export default function JobPage() {
  const { id } = useParams<{ id: string }>();
  const { data: job, error, mutate } = useSWR<JobDetail>(`/jobs/${id}`, fetcher, {
    refreshInterval: (j) => (j?.review_status === "pending" || j?.match?.outdated ? 3000 : 0),
  });
  if (error) return <LoadError message={errorMessage(error)} retry={() => void mutate()} />;
  if (!job) return <Loading />;
  const facts = jobFacts(job);

  return (
    <>
      <Link href="/jobs" className="mb-4 inline-flex min-h-11 items-center gap-1.5 text-sm font-semibold hover:text-primary sm:min-h-0">
        <ArrowLeft className="size-4" /> All jobs
      </Link>
      <PageHeader title={job.title} description={`${job.company}, ${placeText(job, 10)}`}>
        <ShortlistButton job={job} refresh={() => void mutate()} />
        {!job.closed_at && (
          <Button asChild variant="outline">
            <a href={job.url} target="_blank" rel="noreferrer">
              View on {job.platform} <ExternalLink />
            </a>
          </Button>
        )}
        <ApplyButton job={job} />
      </PageHeader>
      {job.closed_at && (
        <p className="mb-6 rounded-md bg-muted px-4 py-3">
          This job is no longer on the company&apos;s job board. We noticed on {formatDate(job.closed_at)}.
        </p>
      )}
      {facts.length > 0 && (
        <div className="mb-8 flex flex-wrap gap-1.5">
          {facts.map((fact) => (
            <Badge key={fact}>{fact}</Badge>
          ))}
        </div>
      )}
      {!job.closed_at && <AutomaticNote job={job} />}
      <MatchPanel job={job} refresh={() => void mutate()} />
      {(!job.closed_at || job.resume_status) && <JobResumePanel job={job} refresh={() => void mutate()} />}
      <div className="grid gap-10 xl:grid-cols-[minmax(0,1fr)_18rem]">
        <article className="min-w-0 max-w-prose">
          {job.description ? (
            <Description text={job.description} />
          ) : (
            <p className="text-muted-foreground">
              The description has not been read yet. It is on the company&apos;s job board, and we read it at the next check.
            </p>
          )}
        </article>
        <aside className="order-first xl:order-none">
          <dl className="grid gap-4 border-y py-5 text-sm sm:grid-cols-2 xl:grid-cols-1 [&_dd]:mt-0.5 [&_dd]:font-semibold [&_dt]:text-muted-foreground">
            {job.department && (
              <div>
                <dt>Department</dt>
                <dd>{job.department}</dd>
              </div>
            )}
            <div>
              <dt>Countries</dt>
              <dd>{job.countries.map(countryName).join(", ") || "Not clear from the posting"}</dd>
            </div>
            {job.min_years !== null && (
              <div>
                <dt>Experience asked for</dt>
                <dd>
                  {job.min_years} {job.min_years === 1 ? "year" : "years"} or more
                </dd>
              </div>
            )}
            {job.education && (
              <div>
                <dt>Education</dt>
                <dd>{job.education}</dd>
              </div>
            )}
            {job.posted_at && (
              <div>
                <dt>Posted</dt>
                <dd>{formatDate(job.posted_at)}</dd>
              </div>
            )}
            <div>
              <dt>Last seen on the job board</dt>
              <dd>{formatDate(job.last_verified_at, true)}</dd>
            </div>
            {job.history.length > 0 && (
              <div>
                <dt>History</dt>
                {job.history.map((event) => (
                  <dd key={event.at + event.kind}>
                    {EVENTS[event.kind]} {formatDate(event.at)}
                    {event.fields.length > 0 && `: ${[...new Set(event.fields.map((f) => FIELDS[f] ?? f))].join(", ")}`}
                  </dd>
                ))}
              </div>
            )}
          </dl>
        </aside>
      </div>
    </>
  );
}

/** The server sends plain text with `## ` headings and `- ` items, never HTML. */
function Description({ text }: { text: string }) {
  const blocks: { kind: "heading" | "text" | "list"; lines: string[] }[] = [];
  for (const line of text.split("\n")) {
    const kind = line.startsWith("## ") ? "heading" : line.startsWith("- ") ? "list" : "text";
    const content = kind === "heading" ? line.slice(3) : kind === "list" ? line.slice(2) : line;
    const last = blocks.at(-1);
    if (kind === "list" && last?.kind === "list") last.lines.push(content);
    else blocks.push({ kind, lines: [content] });
  }
  return (
    <div className="grid gap-3 leading-relaxed break-words">
      {blocks.map((block, i) =>
        block.kind === "heading" ? (
          <h2 key={i} className="mt-4 text-lg font-bold">
            {block.lines[0]}
          </h2>
        ) : block.kind === "list" ? (
          <ul key={i} className="grid list-disc gap-1.5 pl-5">
            {block.lines.map((line, j) => (
              <li key={j}>{line}</li>
            ))}
          </ul>
        ) : (
          <p key={i}>{block.lines[0]}</p>
        ),
      )}
    </div>
  );
}
