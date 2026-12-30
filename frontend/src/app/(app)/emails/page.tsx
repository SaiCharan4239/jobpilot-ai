"use client";

import { useState } from "react";
import { toast } from "sonner";
import useSWR from "swr";
import { SaveBar } from "@/components/save-bar";
import { DayOfWeek, Weekdays } from "@/components/schedule-form";
import { TimezoneSetting } from "@/components/timezone";
import { Button } from "@/components/ui/button";
import { Check, Field, FieldErrorContext, Input, Select } from "@/components/ui/fields";
import { Badge, LoadError, Loading, PageHeader, Section } from "@/components/ui/page";
import { api, ApiError, errorMessage, fetcher, type Delivery, type EmailOverview, type EmailSettings, type FieldErrors } from "@/lib/api";
import { formatIn } from "@/lib/utils";

export default function EmailsPage() {
  const { data, error, mutate } = useSWR<EmailOverview>("/email", fetcher, {
    refreshInterval: (o) => (o?.deliveries.some((d) => d.status === "queued" || d.status === "sending") ? 2000 : 60_000),
  });
  const [draft, setDraft] = useState<EmailSettings | null>(null);
  const [saving, setSaving] = useState(false);
  const [sending, setSending] = useState(false);
  const [errors, setErrors] = useState<FieldErrors>({});
  if (error && !data) return <LoadError message={errorMessage(error)} retry={() => void mutate()} />;
  if (!data) return <Loading />;
  const value = draft ?? data.settings;
  const set = (change: Partial<EmailSettings>) => setDraft({ ...value, ...change });
  const check = (key: keyof EmailSettings, label: string, disabled = false) => (
    <Check label={label} checked={value[key] as boolean} disabled={disabled} onChange={(e) => set({ [key]: e.target.checked })} />
  );
  const at = (iso: string | null) => (iso ? formatIn(iso, data.timezone) : "None yet");

  async function act(path: string, done: string) {
    setSending(true);
    try {
      await api("POST", path);
      toast.success(done);
      await mutate();
    } catch (caught) {
      toast.error(errorMessage(caught));
    } finally {
      setSending(false);
    }
  }
  async function save() {
    setSaving(true);
    try {
      await api("PUT", "/email/settings", value);
      await mutate();
      setDraft(null);
      setErrors({});
      toast.success("Changes saved");
    } catch (caught) {
      const fields = caught instanceof ApiError ? caught.fields : {};
      setErrors(fields);
      toast.error(errorMessage(caught), { description: Object.values(fields)[0] });
    } finally {
      setSaving(false);
    }
  }

  return (
    <FieldErrorContext value={errors}>
      <PageHeader title="Email notifications" description={`A summary at the time you choose, and alerts when something is worth knowing right away. Sent to ${data.address}.`}>
        <Button variant="outline" disabled={sending || !!data.undeliverable_at} onClick={() => act("/email/send-now", "Your summary is on its way")}>
          Send me a summary now
        </Button>
      </PageHeader>

      {data.undeliverable_at && (
        <div role="alert" className="mb-4 flex flex-wrap items-center justify-between gap-3 rounded-md bg-destructive/12 px-4 py-3 text-sm text-destructive">
          <p>Your address rejected an email on {at(data.undeliverable_at)}, so nothing more is sent to it.</p>
          <Button variant="outline" size="sm" disabled={sending} onClick={() => act("/email/confirm-address", "Emails are sent again")}>
            My address works again
          </Button>
        </div>
      )}

      <dl className="mb-8 grid gap-x-8 gap-y-4 rounded-lg bg-muted p-5 sm:grid-cols-3 [&_dd]:font-bold [&_dt]:text-sm [&_dt]:text-muted-foreground">
        <div>
          <dt>Next summary</dt>
          <dd>{data.next_digest_at ? at(data.next_digest_at) : "Switched off"}</dd>
        </div>
        <div>
          <dt>Last summary</dt>
          <dd>{at(data.last_digest_at)}</dd>
        </div>
        <div>
          <dt>Last email of any kind</dt>
          <dd>{at(data.last_email_at)}</dd>
        </div>
      </dl>

      <Section title="Summary" description="Comes also when there is nothing new, so you know that the search is running.">
        <div className="grid gap-5">
          {check("digest_enabled", "Send me a summary")}
          <div className="grid max-w-lg gap-4 sm:grid-cols-2">
            <Field label="How often">
              {(p) => (
                <Select
                  {...p}
                  value={value.frequency}
                  onChange={(e) => {
                    const frequency = e.target.value as EmailSettings["frequency"];
                    set({ frequency, weekdays: frequency === "weekly" ? [0] : frequency === "custom" ? [0, 1, 2, 3, 4] : [0, 1, 2, 3, 4, 5, 6] });
                  }}
                >
                  <option value="daily">Daily</option>
                  <option value="weekly">Weekly</option>
                  <option value="custom">Certain days</option>
                </Select>
              )}
            </Field>
            {value.frequency === "weekly" && <DayOfWeek value={value.weekdays} onChange={(weekdays) => set({ weekdays })} />}
            <Field label="Time" path="time">
              {(p) => <Input {...p} type="time" required value={value.time} onChange={(e) => set({ time: e.target.value })} />}
            </Field>
            <Field label="Lowest match score" path="min_score" hint="Percent. 0 includes every job that fits your preferences.">
              {(p) => <Input {...p} type="number" min={0} max={100} value={value.min_score} onChange={(e) => set({ min_score: Math.round(Number(e.target.value)) })} />}
            </Field>
          </div>
          {value.frequency === "custom" && <Weekdays value={value.weekdays} onChange={(weekdays) => set({ weekdays })} />}
          <fieldset>
            <legend className="text-sm font-semibold">Also include</legend>
            {check("include_sponsorship", "How many jobs offer visa sponsorship")}
            {check("include_resumes", "Resumes that wait for my choice or approval")}
            {check("include_applications", "Applications that were sent, changed or wait for me")}
            {check("include_reminders", "Interviews and follow-ups of the next week")}
            {check("include_profile", "Details missing from my profile")}
          </fieldset>
        </div>
      </Section>

      <Section title="Alerts" description="Sent right after an automatic search or change. Each job is announced once.">
        {check("alert_matches", "New strong matches")}
        {check("alert_sponsorship", "New jobs that state visa sponsorship, where I need it")}
        {check("alert_resumes", "A resume waits for my approval")}
        {check("alert_applications", "An application needs me")}
        {check("alert_submissions", "An application was sent and the website confirmed it")}
        {check("alert_reminders", "Interviews, a day and an hour before, and follow-ups on their day")}
      </Section>

      <Section title="Time zone">
        <TimezoneSetting value={data.timezone} />
      </Section>

      <Section title="Pause" description="Emails about your account, such as a new password, are always sent.">
        {check("paused", "Pause all summaries and alerts")}
      </Section>

      <Section
        title="Sent emails"
        description={data.tracks_delivery ? "With what your mail provider reported." : "Sent means that the mail server accepted it. It does not report whether it arrived."}
      >
        {data.failed_last_30_days > 0 && (
          <p className="mb-3 text-sm text-destructive">
            {data.failed_last_30_days} {data.failed_last_30_days === 1 ? "email" : "emails"} failed in the last 30 days.
          </p>
        )}
        {data.deliveries.length ? (
          <ul className="divide-y border-y">
            {data.deliveries.map((d) => (
              <DeliveryRow key={d.id} delivery={d} timezone={data.timezone} />
            ))}
          </ul>
        ) : (
          <p className="text-muted-foreground">Nothing sent yet.</p>
        )}
      </Section>

      <SaveBar
        dirty={!!draft}
        saving={saving}
        onSave={save}
        onDiscard={() => {
          setDraft(null);
          setErrors({});
        }}
      />
    </FieldErrorContext>
  );
}

const STATUS: Record<Delivery["status"], { label: string; tone?: "good" | "bad" | "primary" }> = {
  queued: { label: "Waiting", tone: "primary" },
  sending: { label: "Sending", tone: "primary" },
  sent: { label: "Sent", tone: "good" },
  delivered: { label: "Delivered", tone: "good" },
  bounced: { label: "Rejected", tone: "bad" },
  failed: { label: "Failed", tone: "bad" },
  cancelled: { label: "Not sent" },
};
const KIND: Record<Delivery["kind"], string> = { digest: "Summary", preview: "Summary on request", alert: "Alert" };

function DeliveryRow({ delivery: d, timezone }: { delivery: Delivery; timezone: string | null }) {
  const { label, tone } = STATUS[d.status];
  return (
    <li className="flex items-start justify-between gap-4 py-3">
      <div className="min-w-0">
        <p className="font-semibold break-words">{d.subject}</p>
        <p className="text-sm text-muted-foreground">
          {KIND[d.kind]}, {formatIn(d.sent_at ?? d.created_at, timezone)}
        </p>
        {d.error && (
          <p className="text-sm">
            {d.error}
            {d.next_attempt_at && ` Next try ${formatIn(d.next_attempt_at, timezone)}.`}
          </p>
        )}
      </div>
      <Badge tone={tone}>{label}</Badge>
    </li>
  );
}
