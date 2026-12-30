"use client";

import { ArrowLeft } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { toast } from "sonner";
import useSWR from "swr";
import { SaveBar } from "@/components/save-bar";
import { Check, Field, FieldErrorContext, Input } from "@/components/ui/fields";
import { LoadError, Loading, PageHeader, Section } from "@/components/ui/page";
import { api, ApiError, errorMessage, fetcher, type ApplySettings, type FieldErrors } from "@/lib/api";

export default function ApplySettingsPage() {
  const { data, error, mutate } = useSWR<ApplySettings>("/apply-settings", fetcher);
  const [draft, setDraft] = useState<ApplySettings | null>(null);
  const [errors, setErrors] = useState<FieldErrors>({});
  const [saving, setSaving] = useState(false);
  if (error && !data) return <LoadError message={errorMessage(error)} retry={() => void mutate()} />;
  if (!data) return <Loading />;
  const value = draft ?? data;
  const set = (change: Partial<ApplySettings>) => setDraft({ ...value, ...change });

  async function save() {
    setSaving(true);
    try {
      const { automatic, min_score, daily_limit, tailor, accept_statements, decline_personal } = value;
      const body = { automatic, min_score, daily_limit, tailor, accept_statements, decline_personal };
      await mutate(await api<ApplySettings>("PUT", "/apply-settings", body), { revalidate: false });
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
      <Link href="/applications" className="mb-4 inline-flex min-h-11 items-center gap-1.5 text-sm font-semibold hover:text-primary sm:min-h-0">
        <ArrowLeft className="size-4" /> Applications
      </Link>
      <PageHeader title="How JobPilot applies" description="These settings hold for every application, whether you ask for it or JobPilot starts it." />

      <Section title="Automatic applying" description="Only for open jobs that fit your job preferences and that you may take, or whose company is known to sponsor visas.">
        <div className="grid max-w-lg gap-5">
          <Check label="Apply for the best matches by itself" checked={value.automatic} onChange={(e) => set({ automatic: e.target.checked })} />
          <div className="grid gap-4 sm:grid-cols-2">
            <Field label="Lowest match score" path="min_score" hint="Percent, from 50 to 100.">
              {(p) => <Input {...p} type="number" min={50} max={100} value={value.min_score} onChange={(e) => set({ min_score: Math.round(Number(e.target.value)) })} />}
            </Field>
            <Field label="Most in 24 hours" path="daily_limit" hint="From 1 to 50.">
              {(p) => <Input {...p} type="number" min={1} max={50} value={value.daily_limit} onChange={(e) => set({ daily_limit: Math.round(Number(e.target.value)) })} />}
            </Field>
          </div>
          <p className="text-sm text-muted-foreground">At most three automatic applications to the same company in 30 days, and never twice for the same job.</p>
        </div>
      </Section>

      <Section title="Resume" description="A resume that you chose for a job is always used for it.">
        <Check label="Make a tailored resume for each job" checked={value.tailor} onChange={(e) => set({ tailor: e.target.checked })} />
        <p className="text-sm text-muted-foreground">
          It uses only what your main resume says. Suggestions that would add something new are left out. If this is off, your main resume is sent as it is.
        </p>
      </Section>

      <Section title="Statements" description="Many forms cannot be sent without them.">
        <Check
          label="Confirm required statements for me"
          checked={value.accept_statements}
          onChange={(e) => set({ accept_statements: e.target.checked })}
        />
        <p className="mb-4 text-sm text-muted-foreground">
          For example, that you have read the privacy notice, or that your answers are true. JobPilot never agrees to marketing, to longer storage of your
          data or to a background check. If this is off, you are asked each time.
        </p>
        <Check
          label="Answer “prefer not to say” to required personal questions"
          checked={value.decline_personal}
          onChange={(e) => set({ decline_personal: e.target.checked })}
        />
        <p className="text-sm text-muted-foreground">Such as gender, origin or health. JobPilot never answers these for you in any other way.</p>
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
