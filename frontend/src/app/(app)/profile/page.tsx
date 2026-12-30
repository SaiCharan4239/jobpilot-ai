"use client";

import {
  CertificationsEditor,
  EducationEditor,
  ExperienceEditor,
  LinesField,
  ProjectsEditor,
} from "@/components/entry-editors";
import { ProfileHistory } from "@/components/profile-history";
import { SaveBar } from "@/components/save-bar";
import { PickList, TagInput } from "@/components/tag-input";
import { Field, FieldErrorContext, Input, Select, Textarea } from "@/components/ui/fields";
import { LoadError, Loading, PageHeader, Section } from "@/components/ui/page";
import { errorMessage, type ProfileDocument } from "@/lib/api";
import { COUNTRIES } from "@/lib/reference";
import { useProfileDraft } from "@/lib/use-profile";

type TextKey =
  | "full_name"
  | "first_name"
  | "last_name"
  | "headline"
  | "phone"
  | "location"
  | "linkedin_url"
  | "github_url"
  | "portfolio_url";

const PERSONAL: { key: TextKey; label: string; autoComplete?: string; hint?: string }[] = [
  { key: "full_name", label: "Full name", autoComplete: "name" },
  { key: "first_name", label: "First name", autoComplete: "given-name", hint: "As you write it on application forms" },
  { key: "last_name", label: "Last name", autoComplete: "family-name", hint: "As you write it on application forms" },
  { key: "headline", label: "Current job title" },
  { key: "phone", label: "Phone number", autoComplete: "tel" },
  { key: "location", label: "Current location" },
  { key: "linkedin_url", label: "LinkedIn" },
  { key: "github_url", label: "GitHub" },
  { key: "portfolio_url", label: "Portfolio website" },
];

function CountrySelect(props: React.ComponentProps<"select">) {
  return (
    <Select {...props}>
      <option value="">Not set</option>
      {COUNTRIES.map((c) => (
        <option key={c.code} value={c.code}>
          {c.name}
        </option>
      ))}
    </Select>
  );
}

export default function ProfilePage() {
  const form = useProfileDraft<ProfileDocument>(
    (state) => state.profile,
    (draft) => draft,
  );
  if (form.error && !form.value) {
    return <LoadError message={errorMessage(form.error)} retry={() => void form.mutate()} />;
  }
  if (!form.value) return <Loading />;
  const { value, set } = form;
  const { personal, skills, work_authorization: visa } = value;
  const setPersonal = (change: Partial<typeof personal>) => set({ personal: { ...personal, ...change } });
  const setVisa = (change: Partial<typeof visa>) => set({ work_authorization: { ...visa, ...change } });

  return (
    <FieldErrorContext value={form.errors}>
      <PageHeader title="My profile" description="Used to match jobs and fill in applications. Only you can see it.">
        <ProfileHistory disabled={form.dirty} />
      </PageHeader>

      <Section title="Personal details">
        <div className="grid gap-4 sm:grid-cols-2">
          {PERSONAL.map(({ key, label, autoComplete, hint }) => (
            <Field key={key} label={label} path={`personal.${key}`} hint={hint}>
              {(p) => (
                <Input {...p} autoComplete={autoComplete ?? "off"} maxLength={key.endsWith("url") ? 500 : 200} value={personal[key] ?? ""} onChange={(e) => setPersonal({ [key]: e.target.value })} />
              )}
            </Field>
          ))}
          <Field label="Years of experience" path="personal.total_experience_years">
            {(p) => (
              <Input {...p} type="number" min={0} max={70} step={0.5} value={personal.total_experience_years ?? ""} onChange={(e) => setPersonal({ total_experience_years: e.target.value === "" ? null : Number(e.target.value) })} />
            )}
          </Field>
          <Field label="Nationality" path="personal.nationality" hint="Optional">
            {(p) => <CountrySelect {...p} value={personal.nationality ?? ""} onChange={(e) => setPersonal({ nationality: e.target.value || null })} />}
          </Field>
          <Field label="Summary" path="personal.summary" className="sm:col-span-2">
            {(p) => <Textarea {...p} maxLength={5000} value={personal.summary ?? ""} onChange={(e) => setPersonal({ summary: e.target.value })} />}
          </Field>
        </div>
      </Section>

      <Section title="Experience" description="Most recent first.">
        <ExperienceEditor items={value.experience} onChange={(experience) => set({ experience })} />
      </Section>

      <Section title="Skills">
        <div className="grid gap-5">
          <Field label="Technical skills" path="skills.technical" hint="Press Enter after each one, or paste a list">
            {(p) => <TagInput {...p} values={skills.technical} onChange={(technical) => set({ skills: { ...skills, technical } })} />}
          </Field>
          <Field label="Functional skills" path="skills.functional" hint="Such as negotiation, budgeting or team leadership">
            {(p) => <TagInput {...p} values={skills.functional} onChange={(functional) => set({ skills: { ...skills, functional } })} />}
          </Field>
        </div>
      </Section>

      <Section title="Education">
        <EducationEditor items={value.education} onChange={(education) => set({ education })} />
      </Section>
      <Section title="Projects">
        <ProjectsEditor items={value.projects} onChange={(projects) => set({ projects })} />
      </Section>
      <Section title="Certifications">
        <CertificationsEditor items={value.certifications} onChange={(certifications) => set({ certifications })} />
      </Section>
      <Section title="Achievements" description="Awards, publications and honours.">
        <LinesField label="Achievements" path="achievements" items={value.achievements} onChange={(achievements) => set({ achievements })} />
      </Section>

      <Section title="Work authorization" description="Decides which jobs you are eligible for and where you need sponsorship.">
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label="Country of residence" path="work_authorization.country_of_residence">
            {(p) => <CountrySelect {...p} value={visa.country_of_residence ?? ""} onChange={(e) => setVisa({ country_of_residence: e.target.value || null })} />}
          </Field>
          <Field label="Status there" path="work_authorization.current_authorization" hint="Such as citizen, permanent resident or student visa">
            {(p) => <Input {...p} maxLength={200} value={visa.current_authorization ?? ""} onChange={(e) => setVisa({ current_authorization: e.target.value })} />}
          </Field>
          <Field label="Countries where you may work without a new visa" path="work_authorization.authorized_countries" hint="Type a country and press Enter" className="sm:col-span-2">
            {(p) => <PickList {...p} options={COUNTRIES} values={visa.authorized_countries} onChange={(authorized_countries) => setVisa({ authorized_countries })} />}
          </Field>
          <Field label="Do you need visa sponsorship?" path="work_authorization.requires_sponsorship">
            {(p) => (
              <Select {...p} value={visa.requires_sponsorship ?? ""} onChange={(e) => setVisa({ requires_sponsorship: (e.target.value || null) as typeof visa.requires_sponsorship })}>
                <option value="">Not set</option>
                <option value="yes">Yes</option>
                <option value="no">No</option>
                <option value="depends">Depends on the country</option>
              </Select>
            )}
          </Field>
          <Field label="Other visa details" path="work_authorization.visa_notes" className="sm:col-span-2">
            {(p) => <Textarea {...p} maxLength={5000} value={visa.visa_notes ?? ""} onChange={(e) => setVisa({ visa_notes: e.target.value })} />}
          </Field>
        </div>
      </Section>

      <SaveBar dirty={form.dirty} saving={form.saving} onSave={form.save} onDiscard={form.discard} />
    </FieldErrorContext>
  );
}
