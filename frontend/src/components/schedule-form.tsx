"use client";

import { Plus, X } from "lucide-react";
import { useState } from "react";
import { api, ApiError, errorMessage, type Company, type FieldErrors, type Schedule, type ScheduleInput } from "@/lib/api";
import { COUNTRIES } from "@/lib/reference";
import { WEEKDAYS } from "@/lib/timezone";
import { PickList, TagInput } from "./tag-input";
import { Button } from "./ui/button";
import { Check, Field, FieldErrorContext, Input, Select } from "./ui/fields";

type Days = { value: number[]; onChange: (value: number[]) => void };

export function Weekdays({ value, onChange }: Days) {
  return (
    <fieldset>
      <legend className="text-sm font-semibold">Days</legend>
      <div className="mt-1 flex flex-wrap gap-x-5">
        {WEEKDAYS.map((name, day) => (
          <Check
            key={name}
            label={name}
            checked={value.includes(day)}
            onChange={(e) => onChange(e.target.checked ? [...value, day].sort() : value.filter((d) => d !== day))}
          />
        ))}
      </div>
    </fieldset>
  );
}

export function DayOfWeek({ value, onChange }: Days) {
  return (
    <Field label="Day">
      {(p) => (
        <Select {...p} value={value[0]} onChange={(e) => onChange([Number(e.target.value)])}>
          {WEEKDAYS.map((name, day) => (
            <option key={name} value={day}>
              {name}
            </option>
          ))}
        </Select>
      )}
    </Field>
  );
}

const NEW: ScheduleInput = {
  frequency: "daily",
  times: ["07:00"],
  weekdays: [0, 1, 2, 3, 4, 5, 6],
  enabled: true,
  company_ids: [],
  target_roles: [],
  target_countries: [],
  min_score: 70,
};

export function toInput(s: Schedule): ScheduleInput {
  return Object.fromEntries(Object.keys(NEW).map((key) => [key, s[key as keyof ScheduleInput]])) as ScheduleInput;
}

export function ScheduleForm({ schedule, companies, onDone }: { schedule?: Schedule; companies: Company[]; onDone: () => Promise<void> }) {
  const [value, setValue] = useState<ScheduleInput>(schedule ? toInput(schedule) : NEW);
  const [errors, setErrors] = useState<FieldErrors>({});
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);
  const set = (change: Partial<ScheduleInput>) => setValue((v) => ({ ...v, ...change }));

  function setFrequency(frequency: ScheduleInput["frequency"]) {
    const [first] = value.times;
    set({
      frequency,
      times: frequency === "twice_daily" ? [first, value.times[1] ?? (first < "12:00" ? "18:00" : "07:00")] : [first],
      weekdays: frequency === "weekly" ? [0] : frequency === "custom" ? [0, 1, 2, 3, 4] : NEW.weekdays,
    });
  }

  async function save() {
    setBusy(true);
    setErrors({});
    setMessage("");
    try {
      if (schedule) await api("PUT", `/automation/schedules/${schedule.id}`, value);
      else await api("POST", "/automation/schedules", value);
      await onDone();
    } catch (error) {
      const fields = error instanceof ApiError ? error.fields : {};
      setErrors(fields);
      setMessage(Object.values(fields)[0] ?? errorMessage(error));
      setBusy(false);
    }
  }

  return (
    <FieldErrorContext value={errors}>
      <form
        className="grid gap-5"
        onSubmit={(e) => {
          e.preventDefault();
          void save();
        }}
      >
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label="How often">
            {(p) => (
              <Select {...p} value={value.frequency} onChange={(e) => setFrequency(e.target.value as ScheduleInput["frequency"])}>
                <option value="daily">Daily</option>
                <option value="twice_daily">Twice a day</option>
                <option value="weekly">Weekly</option>
                <option value="custom">Custom</option>
              </Select>
            )}
          </Field>
          {value.frequency === "weekly" && <DayOfWeek value={value.weekdays} onChange={(weekdays) => set({ weekdays })} />}
          {value.times.map((time, i) => (
            <Field key={i} label={value.times.length > 1 ? `Time ${i + 1}` : "Time"} path={`times.${i}`}>
              {(p) => (
                <div className="flex gap-1">
                  <Input {...p} type="time" required value={time} onChange={(e) => set({ times: value.times.map((t, j) => (j === i ? e.target.value : t)) })} />
                  {value.frequency === "custom" && value.times.length > 1 && (
                    <Button variant="ghost" size="icon" aria-label={`Remove time ${i + 1}`} onClick={() => set({ times: value.times.filter((_, j) => j !== i) })}>
                      <X />
                    </Button>
                  )}
                </div>
              )}
            </Field>
          ))}
        </div>
        {value.frequency === "custom" && (
          <>
            {value.times.length < 4 && (
              <Button variant="outline" size="sm" className="justify-self-start" onClick={() => set({ times: [...value.times, "18:00"] })}>
                <Plus /> Add a time
              </Button>
            )}
            <Weekdays value={value.weekdays} onChange={(weekdays) => set({ weekdays })} />
          </>
        )}
        <Field label="Tell me about matches from" path="min_score" hint="Percent. New jobs with at least this score are announced.">
          {(p) => <Input {...p} type="number" min={0} max={100} required value={value.min_score} onChange={(e) => set({ min_score: Math.round(Number(e.target.value)) })} />}
        </Field>
        <Field label="Only these companies" hint="Leave empty to search all companies you follow">
          {(p) => (
            <PickList
              {...p}
              values={value.company_ids}
              onChange={(company_ids) => set({ company_ids })}
              options={companies.filter((c) => c.status === "connected").map((c) => ({ code: c.id, name: c.name }))}
            />
          )}
        </Field>
        <Field label="Only these roles" path="target_roles" hint="Leave empty to use your job preferences">
          {(p) => <TagInput {...p} values={value.target_roles} onChange={(target_roles) => set({ target_roles })} />}
        </Field>
        <Field label="Only these countries" path="target_countries" hint="Leave empty to use your job preferences">
          {(p) => <PickList {...p} values={value.target_countries} onChange={(target_countries) => set({ target_countries })} options={COUNTRIES} />}
        </Field>
        {message && (
          <p role="alert" className="text-sm text-destructive">
            {message}
          </p>
        )}
        <Button type="submit" disabled={busy || !value.weekdays.length}>
          {schedule ? "Save schedule" : "Add schedule"}
        </Button>
      </form>
    </FieldErrorContext>
  );
}
