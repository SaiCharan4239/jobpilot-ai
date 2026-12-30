"use client";

import { ArrowLeft } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { toast } from "sonner";
import useSWR, { mutate as forget } from "swr";
import { SaveBar } from "@/components/save-bar";
import { Button } from "@/components/ui/button";
import { Field, FieldErrorContext, Input, Select } from "@/components/ui/fields";
import { LoadError, Loading, PageHeader, Section } from "@/components/ui/page";
import { api, ApiError, errorMessage, fetcher, type ApplySetup, type FieldErrors } from "@/lib/api";
import { COUNTRIES, countryName } from "@/lib/reference";

type TextKey = "first_name" | "last_name" | "phone" | "location" | "linkedin_url" | "notice_period" | "start_date" | "how_heard";
const ABOUT: [TextKey, string, string?][] = [
  ["first_name", "First name"],
  ["last_name", "Last name"],
  ["phone", "Phone number", "With the country code, such as +91"],
  ["location", "City you live in"],
  ["linkedin_url", "LinkedIn", "Optional"],
];
const USUAL: [TextKey, string, string?][] = [
  ["notice_period", "Notice period", "Such as 60 days"],
  ["start_date", "Earliest start date"],
  ["how_heard", "How did you hear about the job?", "Such as company website"],
];

export default function SetupPage() {
  const { data, error, mutate } = useSWR<ApplySetup>("/apply-setup", fetcher, { revalidateOnFocus: false });
  const [draft, setDraft] = useState<ApplySetup | null>(null);
  const [errors, setErrors] = useState<FieldErrors>({});
  const [saving, setSaving] = useState(false);
  if (error && !data) return <LoadError message={errorMessage(error)} retry={() => void mutate()} />;
  if (!data) return <Loading />;
  const value = draft ?? data;
  const set = (change: Partial<ApplySetup>) => setDraft({ ...value, ...change });
  const setCountry = (code: string, change: Partial<ApplySetup["countries"][number]>) =>
    set({ countries: value.countries.map((c) => (c.country === code ? { ...c, ...change } : c)) });

  async function save() {
    setSaving(true);
    try {
      const body: Partial<ApplySetup> = { ...value };
      delete body.missing;
      const saved = await api<ApplySetup>("PUT", "/apply-setup", body);
      await mutate(saved, { revalidate: false });
      void forget((key) => key === "/profile" || key === "/answers", undefined);
      setDraft(null);
      setErrors({});
      toast.success(saved.missing ? `Saved. ${saved.missing} still open` : "Saved. Everything here is answered");
    } catch (caught) {
      const fields = caught instanceof ApiError ? caught.fields : {};
      setErrors(fields);
      toast.error(errorMessage(caught), { description: Object.values(fields)[0] });
    } finally {
      setSaving(false);
    }
  }
  const text = ([key, label, hint]: [TextKey, string, string?]) => (
    <Field key={key} label={label} path={key} hint={hint}>
      {(p) => <Input {...p} maxLength={key === "linkedin_url" ? 500 : 200} value={value[key] ?? ""} onChange={(e) => set({ [key]: e.target.value || null })} />}
    </Field>
  );

  return (
    <FieldErrorContext value={errors}>
      <Link href="/applications/settings" className="mb-4 inline-flex min-h-11 items-center gap-1.5 text-sm font-semibold hover:text-primary sm:min-h-0">
        <ArrowLeft className="size-4" /> How JobPilot applies
      </Link>
      <PageHeader title="Common answers" description="Most forms ask for these. JobPilot sends them as you write them here, and asks you about anything you leave empty." />

      <Section title="About you">
        <div className="grid gap-4 sm:grid-cols-2">
          {ABOUT.map(text)}
          <Field label="Country you live in" path="country_of_residence">
            {(p) => (
              <Select {...p} value={value.country_of_residence ?? ""} onChange={(e) => set({ country_of_residence: e.target.value || null })}>
                <option value="">Not set</option>
                {COUNTRIES.map((c) => (
                  <option key={c.code} value={c.code}>
                    {c.name}
                  </option>
                ))}
              </Select>
            )}
          </Field>
        </div>
      </Section>

      <Section title="Usual questions">
        <div className="grid gap-4 sm:grid-cols-2">
          {USUAL.map(text)}
          <Field label="Would you move for a job?" path="relocation">
            {(p) => (
              <Select {...p} value={value.relocation == null ? "" : String(value.relocation)} onChange={(e) => set({ relocation: e.target.value ? e.target.value === "true" : null })}>
                <option value="">Ask me each time</option>
                <option value="true">Yes</option>
                <option value="false">No</option>
              </Select>
            )}
          </Field>
        </div>
      </Section>

      <Section title="Your target countries" description="The right to work and the salary differ by country. The salary is sent exactly as you write it, so include the currency.">
        {value.countries.length ? (
          <ul className="grid gap-6">
            {value.countries.map((c, i) => {
              const name = countryName(c.country);
              return (
                <li key={c.country} className="grid gap-4 sm:grid-cols-2">
                  <Field label={`May you work in ${name}?`} path={`countries.${i}.permission`}>
                    {(p) => (
                      <Select {...p} value={c.permission ?? ""} onChange={(e) => setCountry(c.country, { permission: (e.target.value || null) as typeof c.permission })}>
                        <option value="">Ask me each time</option>
                        <option value="free">Yes, without sponsorship now or later</option>
                        <option value="sponsor">Only with visa sponsorship</option>
                      </Select>
                    )}
                  </Field>
                  <Field label={`Expected salary in ${name}`} path={`countries.${i}.salary`}>
                    {(p) => <Input {...p} maxLength={200} value={c.salary ?? ""} onChange={(e) => setCountry(c.country, { salary: e.target.value || null })} />}
                  </Field>
                </li>
              );
            })}
          </ul>
        ) : (
          <div className="grid justify-items-start gap-3">
            <p>You have no target countries yet.</p>
            <Button asChild variant="outline">
              <Link href="/preferences">Choose countries</Link>
            </Button>
          </div>
        )}
      </Section>

      <Section title="Statements" description="Many forms need you to confirm that you have read the privacy notice. JobPilot asks each time, unless you allow it.">
        <Button asChild variant="outline">
          <Link href="/applications/settings">Choose what JobPilot may confirm</Link>
        </Button>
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
