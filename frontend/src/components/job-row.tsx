import Link from "next/link";
import type { Job } from "@/lib/api";
import { stateBadge } from "@/lib/applications";
import { jobFacts, placeText } from "@/lib/jobs";
import { ELIGIBILITY, RESUME_STATUS, SPONSORSHIP } from "@/lib/match";
import { formatDate } from "@/lib/utils";
import { Score } from "./match";
import { Badge } from "./ui/page";

export function JobRow({ job }: { job: Job }) {
  const { eligibility, sponsorship } = job;
  return (
    <li>
      <Link href={`/jobs/${job.id}`} className="flex gap-4 py-4 hover:bg-muted sm:px-3">
        <Score value={job.score} muted={eligibility === "not_eligible"} />
        <div className="grid min-w-0 flex-1 gap-x-6 gap-y-1 sm:grid-cols-[1fr_auto]">
          <div className="min-w-0">
            <p className="font-bold break-words">{job.title}</p>
            <p className="text-sm">
              <span className="font-semibold">{job.company}</span>
              <span className="text-muted-foreground">, {placeText(job)}</span>
            </p>
            <div className="mt-2 flex flex-wrap gap-1.5">
              {eligibility && (eligibility === "not_eligible" || eligibility === "eligible") && (
                <Badge tone={ELIGIBILITY[eligibility].tone}>{ELIGIBILITY[eligibility].label}</Badge>
              )}
              {sponsorship && eligibility !== "eligible" && sponsorship !== "unavailable" && (
                <Badge tone={SPONSORSHIP[sponsorship].tone}>{SPONSORSHIP[sponsorship].label}</Badge>
              )}
              {job.resume_status && !job.application_state && <Badge tone={RESUME_STATUS[job.resume_status].tone}>{RESUME_STATUS[job.resume_status].label}</Badge>}
              {job.application_state && <Badge tone={stateBadge(job.application_state).tone}>{stateBadge(job.application_state).label}</Badge>}
              {jobFacts(job).map((fact) => (
                <Badge key={fact}>{fact}</Badge>
              ))}
            </div>
          </div>
          <p className="text-sm text-muted-foreground sm:text-right">
            {job.closed_at
              ? `Closed ${formatDate(job.closed_at)}`
              : job.posted_at
                ? `Posted ${formatDate(job.posted_at)}`
                : `Found ${formatDate(job.first_seen_at)}`}
          </p>
        </div>
      </Link>
    </li>
  );
}
