"use client";

import { ArrowRight, Bookmark, BookmarkCheck, Download } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { toast } from "sonner";
import useSWR from "swr";
import { api, errorMessage, fetcher, type JobDetail, type JobResume, type Resume } from "@/lib/api";
import { formatDate } from "@/lib/utils";
import { Button } from "./ui/button";
import { Field, Select } from "./ui/fields";
import { LoadError } from "./ui/page";

type Choice = NonNullable<JobResume["choice"]>;
const CHOICES: { value: Choice; label: string; text: string }[] = [
  { value: "tailor", label: "Tailor my resume for this job", text: "All suggestions are applied to a draft. You check the draft, change what you like and approve it." },
  { value: "existing", label: "Use my resume as it is", text: "Nothing is changed." },
  { value: "preview", label: "Show me the suggestions first", text: "You accept or reject each one, and the draft is made from those." },
];

export function ShortlistButton({ job, refresh }: { job: JobDetail; refresh: () => void }) {
  const [busy, setBusy] = useState(false);
  const saved = job.resume_status !== null;
  async function toggle() {
    setBusy(true);
    try {
      await api(saved ? "DELETE" : "PUT", `/jobs/${job.id}/shortlist`);
      refresh();
    } catch (error) {
      toast.error(errorMessage(error));
    } finally {
      setBusy(false);
    }
  }
  return (
    <Button variant="outline" onClick={toggle} disabled={busy} aria-pressed={saved}>
      {saved ? <BookmarkCheck /> : <Bookmark />} {saved ? "On your shortlist" : "Shortlist"}
    </Button>
  );
}

/** Asks which resume to use for this job, and shows what was approved. */
export function JobResumePanel({ job, refresh }: { job: JobDetail; refresh: () => void }) {
  const url = `/jobs/${job.id}/resume`;
  const router = useRouter();
  // The key changes with the shortlist, so that removing the job also resets this panel.
  const state = useSWR<JobResume>([url, job.resume_status], ([path]: [string]) => fetcher(path), {
    refreshInterval: (s) => (s?.status === "pending" ? 1500 : 0),
    keepPreviousData: true,
    dedupingInterval: 0, // the resume may have been edited a moment ago
  });
  const resumes = useSWR<Resume[]>("/resumes", fetcher);
  const [picked, setPicked] = useState<string | null>(null);
  const [again, setAgain] = useState(false);
  const [busy, setBusy] = useState(false);
  const error = state.error ?? resumes.error;
  if (error) {
    return (
      <div className="mb-10">
        <LoadError
          message={errorMessage(error)}
          retry={() => {
            void state.mutate();
            void resumes.mutate();
          }}
        />
      </div>
    );
  }
  if (!state.data || !resumes.data) return null;
  const data = state.data;
  const own = resumes.data.filter((r) => !r.is_tailored);
  const chosen = own.find((r) => r.id === picked) ?? own.find((r) => r.is_primary) ?? own[0];

  async function send(method: "PUT" | "POST", path: string, body: object, then?: () => void) {
    setBusy(true);
    try {
      const next = await api<JobResume>(method, path, body);
      await state.mutate(next, { revalidate: false });
      setAgain(false);
      refresh();
      then?.();
    } catch (e) {
      toast.error(errorMessage(e));
    } finally {
      setBusy(false);
    }
  }
  const choose = (choice: Choice) =>
    send("PUT", url, { choice, resume_id: chosen.id }, () => choice !== "existing" && router.push(url));

  const asking = again || !data.status || data.status === "choose" || data.status === "failed";
  return (
    <section aria-labelledby="job-resume" className="mb-10 border-y py-6">
      <h2 id="job-resume" className="text-lg font-bold">
        {asking ? "How would you like to proceed with your resume?" : "Your resume for this job"}
      </h2>
      {data.status === "failed" && !again && (
        <p role="alert" className="mt-1 text-sm text-destructive">
          The draft could not be made. Choose again.
        </p>
      )}
      {asking && !own.length && (
        <div className="mt-2 grid justify-items-start gap-3">
          <p>Upload a resume first. It is the only source for anything we suggest.</p>
          <Button asChild variant="outline">
            <Link href="/resumes">Upload a resume</Link>
          </Button>
        </div>
      )}
      {asking && chosen && (
        <div className="mt-3 grid gap-4">
          {own.length > 1 && (
            <Field label="Resume to start from" className="max-w-sm">
              {(p) => (
                <Select {...p} value={chosen.id} onChange={(e) => setPicked(e.target.value)}>
                  {own.map((r) => (
                    <option key={r.id} value={r.id}>
                      {r.title}
                      {r.is_primary ? " (main)" : ""}
                    </option>
                  ))}
                </Select>
              )}
            </Field>
          )}
          <ul className="grid gap-3 md:grid-cols-3">
            {CHOICES.map((c) => (
              <li key={c.value}>
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => void choose(c.value)}
                  className="grid h-full w-full content-start gap-1 rounded-lg border border-input p-4 text-left hover:border-primary hover:bg-muted disabled:opacity-55"
                >
                  <span className="font-bold">{c.label}</span>
                  <span className="text-sm text-muted-foreground">{c.text}</span>
                </button>
              </li>
            ))}
          </ul>
          {!data.claude_available && (
            <p className="text-sm text-muted-foreground">
              Without a Claude API key on the server, suggestions only change the order of skills, points and projects.
            </p>
          )}
          {again && (
            <Button variant="ghost" size="sm" className="justify-self-start" onClick={() => setAgain(false)}>
              Keep the current choice
            </Button>
          )}
        </div>
      )}
      {!asking && data.status === "pending" && (
        <p role="status" className="mt-2">
          Comparing your resume with this job. This can take up to a minute.
        </p>
      )}
      {!asking && data.status === "review" && (
        <div className="mt-2 flex flex-wrap items-center justify-between gap-4">
          <p>A draft is waiting for your approval. It is not used before that.</p>
          <div className="flex flex-wrap gap-2">
            <Button variant="outline" onClick={() => setAgain(true)}>
              Choose again
            </Button>
            <Button asChild>
              <Link href={url}>
                Check the draft <ArrowRight />
              </Link>
            </Button>
          </div>
        </div>
      )}
      {!asking && data.status === "approved" && data.approved && (
        <div className="mt-2 grid gap-4">
          <div className="flex flex-wrap items-center justify-between gap-4">
            <p>
              <Link href={`/resumes/${data.approved.resume_id}`} className="font-semibold underline underline-offset-4">
                {data.approved.title}
              </Link>
              , version {data.approved.version_no}. {data.approved_at && `Approved ${formatDate(data.approved_at)}.`}
            </p>
            <div className="flex flex-wrap gap-2">
              {data.approved.tailored && (
                <Button asChild variant="outline">
                  <a href={`/api/resumes/${data.approved.resume_id}/versions/${data.approved.version_no}/download?format=pdf`} download>
                    <Download /> PDF
                  </a>
                </Button>
              )}
              <Button variant="outline" onClick={() => setAgain(true)}>
                Choose again
              </Button>
            </div>
          </div>
          {data.newer_version_no && (
            <div className="flex flex-wrap items-center justify-between gap-3 rounded-lg bg-muted p-4">
              <p>
                This resume has a newer version, {data.newer_version_no}. This job still uses version {data.approved.version_no}.
              </p>
              <Button
                size="sm"
                disabled={busy}
                onClick={() => void send("POST", `${url}/approve-version`, { version_no: data.newer_version_no })}
              >
                Approve version {data.newer_version_no}
              </Button>
            </div>
          )}
        </div>
      )}
    </section>
  );
}
