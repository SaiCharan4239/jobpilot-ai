"use client";

import { Download } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";
import useSWR from "swr";
import { Button } from "@/components/ui/button";
import { Dialog } from "@/components/ui/dialog";
import { Field, FieldErrorContext, Input } from "@/components/ui/fields";
import { Badge, LoadError, PageHeader, Section } from "@/components/ui/page";
import { api, ApiError, errorMessage, fetcher, type FieldErrors, type SessionInfo } from "@/lib/api";
import { formatDate } from "@/lib/utils";

function PasswordForm() {
  const [current, setCurrent] = useState("");
  const [next, setNext] = useState("");
  const [busy, setBusy] = useState(false);
  const [errors, setErrors] = useState<FieldErrors>({});
  return (
    <FieldErrorContext value={errors}>
      <form
        className="grid max-w-sm gap-4"
        onSubmit={async (e) => {
          e.preventDefault();
          setBusy(true);
          setErrors({});
          try {
            await api("POST", "/auth/change-password", { current_password: current, new_password: next });
            toast.success("Password changed. Other devices were logged out.");
            setCurrent("");
            setNext("");
          } catch (error) {
            if (error instanceof ApiError) {
              setErrors(error.code === "wrong_password" ? { current_password: error.message } : error.fields);
            }
            toast.error(errorMessage(error));
          } finally {
            setBusy(false);
          }
        }}
      >
        <Field label="Current password" path="current_password">
          {(p) => <Input {...p} type="password" required autoComplete="current-password" value={current} onChange={(e) => setCurrent(e.target.value)} />}
        </Field>
        <Field label="New password" path="new_password" hint="At least 10 characters">
          {(p) => <Input {...p} type="password" required minLength={10} maxLength={128} autoComplete="new-password" value={next} onChange={(e) => setNext(e.target.value)} />}
        </Field>
        <Button type="submit" disabled={busy} className="justify-self-start">
          Change password
        </Button>
      </form>
    </FieldErrorContext>
  );
}

function device(agent: string | null) {
  if (!agent) return "Unknown device";
  const browser = [["Edg/", "Edge"], ["Firefox/", "Firefox"], ["Chrome/", "Chrome"], ["Safari/", "Safari"]].find(([k]) => agent.includes(k));
  const system = [["iPhone", "iPhone"], ["Android", "Android"], ["Windows", "Windows"], ["Mac OS", "Mac"], ["Linux", "Linux"]].find(([k]) => agent.includes(k));
  return browser && system ? `${browser[1]} on ${system[1]}` : agent.slice(0, 60);
}

function Sessions() {
  const { data, error, mutate } = useSWR<SessionInfo[]>("/auth/sessions", fetcher);
  if (error && !data) return <LoadError message={errorMessage(error)} retry={() => void mutate()} />;
  return (
    <ul className="divide-y border-y">
      {data?.map((s) => (
        <li key={s.id} className="flex min-h-14 items-center justify-between gap-3 py-2">
          <div>
            <p className="font-semibold">{device(s.user_agent)}</p>
            <p className="text-sm text-muted-foreground">Logged in {formatDate(s.created_at, true)}</p>
          </div>
          {s.is_current ? (
            <Badge tone="good">This device</Badge>
          ) : (
            <Button
              variant="outline"
              size="sm"
              onClick={async () => {
                try {
                  await api("DELETE", `/auth/sessions/${s.id}`);
                } catch (e) {
                  toast.error(errorMessage(e));
                }
                await mutate();
              }}
            >
              Log out
            </Button>
          )}
        </li>
      ))}
    </ul>
  );
}

function DeleteForm() {
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string>();
  const [busy, setBusy] = useState(false);
  return (
    <FieldErrorContext value={error ? { password: error } : {}}>
      <form
        className="grid gap-4"
        onSubmit={async (e) => {
          e.preventDefault();
          setBusy(true);
          try {
            await api("POST", "/account/delete", { password });
            window.location.assign("/register");
          } catch (caught) {
            setError(errorMessage(caught));
            setBusy(false);
          }
        }}
      >
        <Field label="Your password" path="password">
          {(p) => <Input {...p} type="password" required autoComplete="current-password" value={password} onChange={(e) => setPassword(e.target.value)} />}
        </Field>
        <Button type="submit" variant="destructive" disabled={busy} className="justify-self-end">
          Delete account for good
        </Button>
      </form>
    </FieldErrorContext>
  );
}

export default function SettingsPage() {
  return (
    <>
      <PageHeader title="Settings" />
      <Section title="Password">
        <PasswordForm />
      </Section>
      <Section title="Devices" description="Where you are logged in.">
        <Sessions />
      </Section>
      <Section title="Your data" description="Everything we store about you, with your original files.">
        <Button asChild variant="outline">
          <a href="/api/account/export" download>
            <Download /> Download my data
          </a>
        </Button>
      </Section>
      <Section title="Delete account">
        <Dialog
          trigger={<Button variant="destructive">Delete account</Button>}
          title="Delete your account?"
          description="Your profile, resumes and history are deleted right away. This cannot be undone."
        >
          {() => <DeleteForm />}
        </Dialog>
      </Section>
    </>
  );
}
