"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Suspense, useState } from "react";
import { Button } from "@/components/ui/button";
import { api, errorMessage } from "@/lib/api";

const CHOICES = [
  { stop: "digest", label: "Stop the summaries" },
  { stop: "alerts", label: "Stop the alerts about jobs and resumes" },
  { stop: "all", label: "Stop both" },
];

function Unsubscribe() {
  const token = useSearchParams().get("token") ?? "";
  const [state, setState] = useState<"ask" | "busy" | "done">("ask");
  const [error, setError] = useState("");
  // Opening the link changes nothing, because mail programs open links to check them.
  async function stop(choice: string) {
    setState("busy");
    setError("");
    try {
      await api("POST", "/email/unsubscribe", { token, stop: choice });
      setState("done");
    } catch (caught) {
      setError(errorMessage(caught));
      setState("ask");
    }
  }
  if (state === "done") {
    return (
      <div role="status">
        <h1 className="text-3xl font-extrabold">Done</h1>
        <p className="mt-2 text-muted-foreground">
          You will not get these emails any more. You can turn them on again in your email settings.
        </p>
        <Link className="mt-6 inline-block underline underline-offset-4" href="/emails">
          Open email settings
        </Link>
      </div>
    );
  }
  return (
    <>
      <h1 className="text-3xl font-extrabold">Which emails should stop?</h1>
      <p className="mt-2 text-muted-foreground">
        Your account and your job search stay as they are. Emails about your account, such as a new password, are still sent.
      </p>
      <div className="mt-6 grid gap-3">
        {CHOICES.map((c) => (
          <Button key={c.stop} variant="outline" disabled={state === "busy" || !token} onClick={() => stop(c.stop)}>
            {c.label}
          </Button>
        ))}
      </div>
      {(error || !token) && (
        <p role="alert" className="mt-4 text-sm text-destructive">
          {error || "This link is incomplete. Open it from the email again."}
        </p>
      )}
    </>
  );
}

export default function UnsubscribePage() {
  return (
    <Suspense>
      <Unsubscribe />
    </Suspense>
  );
}
