"use client";

import { ArrowRight, Send } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { toast } from "sonner";
import useSWR from "swr";
import { api, errorMessage, fetcher, type Application, type AutomaticState, type JobDetail } from "@/lib/api";
import { badgeOf, forgetLists, refreshFor } from "@/lib/applications";
import { localDay } from "@/lib/utils";
import { Button } from "./ui/button";
import { Dialog } from "./ui/dialog";
import { Field, Input } from "./ui/fields";

/** Starts an application, or leads to the one that exists. */
export function ApplyButton({ job }: { job: JobDetail }) {
  const router = useRouter();
  const { data, isLoading } = useSWR<Application | null>(`/jobs/${job.id}/application`, fetcher, {
    refreshInterval: (a) => refreshFor([a?.status]),
  });
  const [busy, setBusy] = useState(false);
  const [day, setDay] = useState(localDay);
  if (isLoading) return null;
  if (data && data.status !== "cancelled") {
    return (
      <Button asChild variant={data.status === "submitted" ? "outline" : "default"}>
        <Link href={`/applications/${data.id}`}>
          Application: {badgeOf(data).label} <ArrowRight />
        </Link>
      </Button>
    );
  }
  if (job.closed_at) return null;
  async function start(path: string, body?: object) {
    setBusy(true);
    try {
      const made = await api<Application>("POST", `/jobs/${job.id}/application${path}`, body);
      void forgetLists();
      router.push(`/applications/${made.id}`);
    } catch (error) {
      toast.error(errorMessage(error));
      setBusy(false);
    }
  }
  return (
    <>
      <Dialog
        trigger={<Button variant="outline">I already applied</Button>}
        title="You applied on your own?"
        description="JobPilot keeps track of it and does not apply again."
      >
        {(close) => (
          <form
            className="grid gap-4"
            onSubmit={(e) => {
              e.preventDefault();
              void start("/applied", { applied_on: day });
            }}
          >
            <Field label="Sent on">
              {(p) => <Input {...p} type="date" required max={localDay()} value={day} onChange={(e) => setDay(e.target.value)} />}
            </Field>
            <div className="flex flex-wrap justify-end gap-2">
              <Button type="button" variant="outline" onClick={close}>
                Not now
              </Button>
              <Button type="submit" disabled={busy}>
                Keep track of it
              </Button>
            </div>
          </form>
        )}
      </Dialog>
      <Dialog
        trigger={
          <Button>
            <Send /> Apply for me
          </Button>
        }
        title="Apply for this job?"
        description={`${job.title} at ${job.company}`}
      >
        {(close) => (
          <>
            {job.eligibility === "not_eligible" && (
              <p className="rounded-md bg-destructive/12 px-3 py-2 text-sm text-destructive">
                This posting says that it is not open to you. See the match for the reason.
              </p>
            )}
            <p className="text-sm">
              JobPilot picks the resume, fills in the company&apos;s form from your profile, checks every answer and sends it. You are not
              asked again, unless an answer is missing or the website wants to see a person.
            </p>
            <div className="flex flex-wrap justify-end gap-2">
              <Button variant="outline" onClick={close}>
                Not now
              </Button>
              <Button onClick={() => start("")} disabled={busy}>
                {busy ? "Starting" : "Check and send"}
              </Button>
            </div>
          </>
        )}
      </Dialog>
    </>
  );
}

/** Says whether automatic applying takes this job, and if not, every reason. */
export function AutomaticNote({ job }: { job: JobDetail }) {
  const { data } = useSWR<AutomaticState>(`/jobs/${job.id}/automatic`, fetcher);
  if (!data || data.state === "done") return null;
  const title = {
    off: "Automatic applying is off",
    blocked: "Automatic applying cannot start",
    skipped: "Automatic applying skips this job",
    waiting: "Automatic applying takes this job once the 24-hour limit allows it",
    next: "Automatic applying takes this job at its next look, within half an hour",
  }[data.state];
  return (
    <section aria-label="Automatic applying" className="mb-6 rounded-lg border p-5 text-sm">
      <h2 className="font-semibold">{title}</h2>
      {data.reasons.length > 0 && (
        <ul className="mt-1 list-disc pl-5">
          {data.reasons.map((reason) => (
            <li key={reason}>{reason}</li>
          ))}
        </ul>
      )}
      <Link href="/applications/settings" className="mt-2 inline-block font-semibold underline underline-offset-4">
        {data.visa ? "Choose how visas count" : "How JobPilot applies"}
      </Link>
    </section>
  );
}
