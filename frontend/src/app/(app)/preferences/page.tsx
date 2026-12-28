"use client";

import { SaveBar } from "@/components/save-bar";
import { PickList, TagInput } from "@/components/tag-input";
import { Check, Field, FieldErrorContext, Input, Select } from "@/components/ui/fields";
import { Button } from "@/components/ui/button";
import { LoadError, Loading, PageHeader, Section } from "@/components/ui/page";
import { errorMessage, type Preferences } from "@/lib/api";
import { CRITERIA, STANDARD_WEIGHTS } from "@/lib/match";
import { COUNTRIES, CURRENCIES, EMPLOYMENT_TYPES, EXPERIENCE_LEVELS, WORK_MODES } from "@/lib/reference";
import { useProfileDraft } from "@/lib/use-profile";

function Choices<T extends string>({
  label,
  options,
  values,
  onChange,
}: {
  label: string;
  options: Record<T, string>;
  values: T[];
  onChange: (values: T[]) => void;
}) {
  return (
    <fieldset>
      <legend className="text-sm font-semibold">{label}</legend>
      <div className="mt-1 flex flex-wrap gap-x-6">
        {(Object.keys(options) as T[]).map((key) => (
          <Check
            key={key}
            label={options[key]}
            checked={values.includes(key)}
            onChange={(e) => onChange(e.target.checked ? [...values, key] : values.filter((v) => v !== key))}
          />
        ))}
      </div>
    </fieldset>
  );
}

function Weights({ value, onChange }: { value: Preferences["match_weights"]; onChange: (v: Preferences["match_weights"]) => void }) {
  const weights = value ?? STANDARD_WEIGHTS;
  const keys = Object.keys(STANDARD_WEIGHTS) as (keyof typeof STANDARD_WEIGHTS)[];
  const total = keys.reduce((sum, key) => sum + weights[key], 0);
  return (
    <div className="grid gap-4">
      <div className="grid grid-cols-2 gap-4 sm:grid-cols-3">
        {keys.map((key) => (
          <Field key={key} label={CRITERIA[key]} path={`preferences.match_weights.${key}`}>
            {(p) => (
              <Input {...p} type="number" min={0} max={100} value={weights[key]} onChange={(e) => onChange({ ...weights, [key]: Math.round(Number(e.target.value)) })} />
            )}
          </Field>
        ))}
      </div>
      <div className="flex flex-wrap items-center gap-4 text-sm">
        <p role="status" className={total === 100 ? "text-muted-foreground" : "font-semibold text-destructive"}>
          {total === 100 ? "Total: 100" : `Total: ${total}. It has to be 100.`}
        </p>
        {value && (
          <Button variant="outline" size="sm" onClick={() => onChange(null)}>
            Use standard shares
          </Button>
        )}
      </div>
    </div>
  );
}

export default function PreferencesPage() {
  const form = useProfileDraft<Preferences>(
    (state) => state.preferences,
    (preferences) => ({ preferences }),
  );
  if (form.error && !form.value) {
    return <LoadError message={errorMessage(form.error)} retry={() => void form.mutate()} />;
  }
  if (!form.value) return <Loading />;
  const { value, set } = form;
  const tags = (key: "target_roles" | "target_companies" | "target_industries" | "target_cities", label: string, hint = "Press Enter after each one") => (
    <Field label={label} path={`preferences.${key}`} hint={hint}>
      {(p) => <TagInput {...p} values={value[key]} onChange={(v) => set({ [key]: v })} />}
    </Field>
  );

  return (
    <FieldErrorContext value={form.errors}>
      <PageHeader title="Job preferences" description="What to look for, and where." />

      <Section title="Roles and companies">
        <div className="grid gap-5">
          {tags("target_roles", "Target roles")}
          {tags("target_companies", "Target companies", "Press Enter after each one, or paste a list separated by commas")}
          {tags("target_industries", "Industries")}
          <Field label="Experience level" path="preferences.experience_level" className="max-w-xs">
            {(p) => (
              <Select {...p} value={value.experience_level ?? ""} onChange={(e) => set({ experience_level: (e.target.value || null) as Preferences["experience_level"] })}>
                <option value="">Any</option>
                {Object.entries(EXPERIENCE_LEVELS).map(([key, label]) => (
                  <option key={key} value={key}>
                    {label}
                  </option>
                ))}
              </Select>
            )}
          </Field>
        </div>
      </Section>

      <Section title="Location">
        <div className="grid gap-5">
          <Field label="Target countries" path="preferences.target_countries" hint="Type a country and press Enter">
            {(p) => <PickList {...p} options={COUNTRIES} values={value.target_countries} onChange={(target_countries) => set({ target_countries })} />}
          </Field>
          {tags("target_cities", "Cities")}
          <Choices label="Workplace" options={WORK_MODES} values={value.work_modes} onChange={(work_modes) => set({ work_modes })} />
          <Field label="Would you relocate?" path="preferences.open_to_relocation" className="max-w-xs">
            {(p) => (
              <Select {...p} value={value.open_to_relocation === null ? "" : String(value.open_to_relocation)} onChange={(e) => set({ open_to_relocation: e.target.value === "" ? null : e.target.value === "true" })}>
                <option value="">Not set</option>
                <option value="true">Yes</option>
                <option value="false">No</option>
              </Select>
            )}
          </Field>
        </div>
      </Section>

      <Section title="Terms">
        <div className="grid gap-5">
          <Choices label="Employment type" options={EMPLOYMENT_TYPES} values={value.employment_types} onChange={(employment_types) => set({ employment_types })} />
          <div className="grid gap-4 sm:grid-cols-3">
            <Field label="Minimum salary" path="preferences.min_salary">
              {(p) => (
                <Input {...p} type="number" min={0} inputMode="decimal" value={value.min_salary === null ? "" : Number(value.min_salary)} onChange={(e) => set({ min_salary: e.target.value === "" ? null : e.target.value })} />
              )}
            </Field>
            <Field label="Currency" path="preferences.salary_currency">
              {(p) => (
                <Select {...p} value={value.salary_currency ?? ""} onChange={(e) => set({ salary_currency: e.target.value || null })}>
                  <option value="">Choose</option>
                  {CURRENCIES.map((c) => (
                    <option key={c.code} value={c.code}>
                      {c.name}
                    </option>
                  ))}
                </Select>
              )}
            </Field>
            <Field label="Per" path="preferences.salary_period">
              {(p) => (
                <Select {...p} value={value.salary_period} onChange={(e) => set({ salary_period: e.target.value as Preferences["salary_period"] })}>
                  <option value="year">Year</option>
                  <option value="month">Month</option>
                  <option value="day">Day</option>
                  <option value="hour">Hour</option>
                </Select>
              )}
            </Field>
          </div>
        </div>
      </Section>

      <Section title="Match score" description="How much each criterion counts. The shares add up to 100.">
        <Weights value={value.match_weights} onChange={(match_weights) => set({ match_weights })} />
      </Section>

      <Section title="Job search" description="Stops all automatic searches until you turn this off. The times are set under Automation.">
        <Check label="Pause my job search" checked={value.search_paused} onChange={(e) => set({ search_paused: e.target.checked })} />
      </Section>

      <SaveBar dirty={form.dirty} saving={form.saving} onSave={form.save} onDiscard={form.discard} />
    </FieldErrorContext>
  );
}
