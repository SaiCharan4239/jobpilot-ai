"use client";

import { ArrowRight } from "lucide-react";
import Link from "next/link";
import useSWR from "swr";
import { RouteLine, type Stop } from "@/components/route-line";
import { Button } from "@/components/ui/button";
import { INTERVIEWS, STATUS } from "@/lib/applications";
import { LoadError, Loading, PageHeader } from "@/components/ui/page";
import { errorMessage, fetcher, type Automation, type EmailOverview, type JobSummary, type Resume, type ShortlistItem, type TrackerPage, type UpcomingItem } from "@/lib/api";
import { countryName } from "@/lib/reference";
import { useProfile } from "@/lib/use-profile";
import { formatDate, formatDay, formatIn, localDay } from "@/lib/utils";

const PAGES = { profile: "/profile", preferences: "/preferences", resumes: "/resumes" };

export default function DashboardPage() {
  const profile = useProfile();
  const resumes = useSWR<Resume[]>("/resumes", fetcher);
  const jobs = useSWR<JobSummary>("/jobs/summary", fetcher);
  const shortlist = useSWR<ShortlistItem[]>("/shortlist", fetcher);
  const applications = useSWR<TrackerPage>("/applications?state=needs_you&page_size=10", fetcher);
  const upcoming = useSWR<UpcomingItem[]>("/applications/upcoming", fetcher);
  const automation = useSWR<Automation>("/automation", fetcher);
  const email = useSWR<EmailOverview>("/email?limit=1", fetcher);
  const error = profile.error ?? resumes.error ?? jobs.error ?? shortlist.error ?? applications.error ?? upcoming.error ?? automation.error ?? email.error;
  if (error) {
    return (
      <LoadError
        message={errorMessage(error)}
        retry={() => {
          void profile.mutate();
          void resumes.mutate();
          void jobs.mutate();
          void shortlist.mutate();
          void applications.mutate();
          void upcoming.mutate();
          void automation.mutate();
          void email.mutate();
        }}
      />
    );
  }
  if (!profile.data || !resumes.data || !jobs.data || !shortlist.data || !applications.data || !upcoming.data || !automation.data || !email.data) return <Loading />;

  const { profile: doc, preferences: prefs, completeness, version_no, updated_at } = profile.data;
  const open = (page: string) => completeness.missing.filter((m) => m.page === page).length;
  const count = (n: number) => (n ? `${n} ${n === 1 ? "detail" : "details"} missing` : "Complete");
  const primary = resumes.data.find((r) => r.is_primary);
  const stops: Stop[] = [
    { label: "Create account", detail: "Email confirmed", done: true, href: "/settings" },
    {
      label: "Upload resume",
      detail: primary ? primary.title : "PDF or Word",
      done: !!primary,
      href: "/resumes",
    },
    { label: "Complete profile", detail: count(open("profile")), done: !open("profile"), href: "/profile" },
    { label: "Set preferences", detail: count(open("preferences")), done: !open("preferences"), href: "/preferences" },
  ];
  const waiting = shortlist.data.filter((s) => !s.closed && ["choose", "failed", "review"].includes(s.status));
  const { items: needed, counts } = applications.data;
  const reached = (...states: string[]) => states.reduce((sum, s) => sum + (counts[s] ?? 0), 0);
  const today = localDay();
  const { timezone } = automation.data;
  const nextSearch = automation.data.paused
    ? undefined
    : automation.data.schedules
        .filter((s) => s.enabled && s.next_run_at)
        .map((s) => s.next_run_at!)
        .sort()[0];
  const first = completeness.missing[0];
  const name = doc.personal.full_name;

  return (
    <>
      <PageHeader
        title={first ? "Set up your job search" : `Your profile is ready${name ? `, ${name}` : ""}`}
        description={
          first
            ? "Everything here is used to match jobs and fill in applications later."
            : "Keep it up to date. Each change is saved as a new version."
        }
      >
        {first ? (
          <Button asChild>
            <Link href={PAGES[first.page]}>
              {first.label} <ArrowRight />
            </Link>
          </Button>
        ) : (
          <Button asChild>
            <Link href={jobs.data.open_jobs ? "/jobs?preferred=true" : "/companies"}>
              {jobs.data.open_jobs ? "See matching jobs" : "Choose companies to follow"} <ArrowRight />
            </Link>
          </Button>
        )}
      </PageHeader>

      <section aria-label="Setup progress" className="rounded-lg bg-muted p-5 sm:p-7">
        <RouteLine stops={stops} />
      </section>

      {waiting.length + needed.length > 0 && (
        <section className="mt-10">
          <h2 className="text-lg font-bold">Waiting for you</h2>
          <ul className="mt-2 divide-y border-y">
            {needed.map((a) => (
              <li key={a.application_id}>
                <Link href={`/applications/${a.application_id}`} className="flex min-h-11 items-center justify-between gap-3 py-2 hover:text-primary">
                  <span className="min-w-0">
                    <span className="font-semibold">{STATUS[a.status!].label}</span>: {a.title}, {a.company}
                  </span>
                  <ArrowRight className="size-4 shrink-0" />
                </Link>
              </li>
            ))}
            {waiting.map((s) => (
              <li key={s.job_id}>
                <Link
                  href={`/jobs/${s.job_id}${s.status === "review" ? "/resume" : ""}`}
                  className="flex min-h-11 items-center justify-between gap-3 py-2 hover:text-primary"
                >
                  <span className="min-w-0">
                    <span className="font-semibold">{s.status === "review" ? "Approve a resume" : "Choose a resume"}</span> for{" "}
                    {s.title}, {s.company}
                  </span>
                  <ArrowRight className="size-4 shrink-0" />
                </Link>
              </li>
            ))}
          </ul>
        </section>
      )}

      {upcoming.data.length > 0 && (
        <section className="mt-10">
          <h2 className="text-lg font-bold">Coming up</h2>
          <ul className="mt-2 divide-y border-y">
            {upcoming.data.map((u) => (
              <li key={u.application_id + u.kind + (u.starts_at ?? "")}>
                <Link href={`/applications/${u.application_id}`} className="flex min-h-11 items-center justify-between gap-3 py-2 hover:text-primary">
                  <span className="min-w-0">
                    <span className="font-semibold">
                      {u.starts_at ? formatDate(u.starts_at, true) : u.on! < today ? `Since ${formatDay(u.on!)}` : u.on === today ? "Today" : formatDay(u.on!)}
                    </span>
                    : {u.kind === "follow_up" ? "Follow up" : INTERVIEWS[u.kind]}, {u.title}, {u.company}
                  </span>
                  <ArrowRight className="size-4 shrink-0" />
                </Link>
              </li>
            ))}
          </ul>
        </section>
      )}

      <div className="mt-10 grid gap-10 md:grid-cols-2">
        <section>
          <h2 className="text-lg font-bold">Still missing</h2>
          {completeness.missing.length ? (
            <ul className="mt-2 divide-y border-y">
              {completeness.missing.map((m) => (
                <li key={m.key}>
                  <Link href={PAGES[m.page]} className="flex min-h-11 items-center justify-between gap-3 py-2 hover:text-primary">
                    {m.label} <ArrowRight className="size-4 shrink-0" />
                  </Link>
                </li>
              ))}
            </ul>
          ) : (
            <p className="mt-2 text-muted-foreground">Nothing. Your profile has all the basics.</p>
          )}
        </section>

        <section>
          <h2 className="text-lg font-bold">At a glance</h2>
          <dl className="mt-2 divide-y border-y [&>div]:flex [&>div]:min-h-11 [&>div]:justify-between [&>div]:gap-4 [&>div]:py-2.5 [&_dd]:min-w-0 [&_dd]:text-right [&_dt]:text-muted-foreground">
            <div>
              <dt>Applications sent</dt>
              <dd className="font-semibold tabular-nums">
                <Link href="/applications" className="underline underline-offset-4 hover:text-primary">
                  {reached("applied", "assessment", "interview", "offer", "rejected", "withdrawn")}
                </Link>
              </dd>
            </div>
            <div>
              <dt>Interviews, offers, rejections</dt>
              <dd className="font-semibold tabular-nums">
                <Link href="/analytics" className="underline underline-offset-4 hover:text-primary">
                  {reached("interview")}, {reached("offer")}, {reached("rejected")}
                </Link>
              </dd>
            </div>
            <div>
              <dt>Jobs found so far</dt>
              <dd className="font-semibold tabular-nums">
                {jobs.data.found_ever.toLocaleString()}, {jobs.data.found_today.toLocaleString()} new today
              </dd>
            </div>
            <div>
              <dt>Open jobs at companies you follow</dt>
              <dd className="font-semibold tabular-nums">
                <Link href="/jobs" className="underline underline-offset-4 hover:text-primary">
                  {jobs.data.open_jobs.toLocaleString()}
                </Link>
              </dd>
            </div>
            <div>
              <dt>Jobs that fit your preferences</dt>
              <dd className="font-semibold tabular-nums">
                <Link href="/jobs?preferred=true" className="underline underline-offset-4 hover:text-primary">
                  {jobs.data.matching.toLocaleString()}
                </Link>
                {jobs.data.matching_this_week > 0 && `, ${jobs.data.matching_this_week.toLocaleString()} from this week`}
              </dd>
            </div>
            <div>
              <dt>Strong matches</dt>
              <dd className="font-semibold tabular-nums">
                <Link href="/jobs?min_score=70" className="underline underline-offset-4 hover:text-primary">
                  {jobs.data.strong_matches.toLocaleString()}
                </Link>
              </dd>
            </div>
            <div>
              <dt>Visa sponsorship</dt>
              <dd className="font-semibold tabular-nums">
                <Link href="/visa" className="underline underline-offset-4 hover:text-primary">
                  {jobs.data.confirmed_sponsorship.toLocaleString()} confirmed, {jobs.data.likely_sponsorship.toLocaleString()} likely
                </Link>
              </dd>
            </div>
            <div>
              <dt>Shortlisted jobs</dt>
              <dd className="font-semibold tabular-nums">
                <Link href="/jobs?shortlisted=true" className="underline underline-offset-4 hover:text-primary">
                  {shortlist.data.filter((s) => !s.closed).length}
                </Link>
              </dd>
            </div>
            <div>
              <dt>Next automatic search</dt>
              <dd className="font-semibold">
                <Link href="/automation" className="underline underline-offset-4 hover:text-primary">
                  {nextSearch ? formatIn(nextSearch, timezone) : "Switched off"}
                </Link>
              </dd>
            </div>
            <div>
              <dt>Next email summary</dt>
              <dd className="font-semibold">
                <Link href="/emails" className="underline underline-offset-4 hover:text-primary">
                  {email.data.next_digest_at ? formatIn(email.data.next_digest_at, timezone) : "Switched off"}
                </Link>
              </dd>
            </div>
            <div>
              <dt>Resumes</dt>
              <dd className="font-semibold tabular-nums">{resumes.data.filter((r) => !r.is_tailored).length}</dd>
            </div>
            <div>
              <dt>Target roles</dt>
              <dd className="font-semibold">{prefs.target_roles.join(", ") || "None yet"}</dd>
            </div>
            <div>
              <dt>Target countries</dt>
              <dd className="font-semibold">{prefs.target_countries.map(countryName).join(", ") || "None yet"}</dd>
            </div>
            <div>
              <dt>Profile version</dt>
              <dd className="font-semibold">
                {version_no}, {formatDate(updated_at)}
              </dd>
            </div>
          </dl>
        </section>
      </div>
    </>
  );
}
