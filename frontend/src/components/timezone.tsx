"use client";

import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { toast } from "sonner";
import { useSWRConfig } from "swr";
import { api, errorMessage } from "@/lib/api";
import { allTimezones, browserTimezone, timezoneName } from "@/lib/timezone";
import { Button } from "./ui/button";
import { Field, Select } from "./ui/fields";

const affected = (key: unknown) => typeof key === "string" && /^\/(automation|email)/.test(key);

/** Tells the server once where a new user is, so that 9:00 means 9:00 there. */
export function DetectTimezone() {
  const router = useRouter();
  const { mutate } = useSWRConfig();
  useEffect(() => {
    api("PUT", "/automation/timezone", { timezone: browserTimezone(), detected: true })
      .then(() => {
        router.refresh();
        return mutate(affected);
      })
      .catch(() => undefined); // UTC until the next visit; it can be set by hand as well
  }, [router, mutate]);
  return null;
}

export function TimezoneSetting({ value }: { value: string | null }) {
  const { mutate } = useSWRConfig();
  const [busy, setBusy] = useState(false);
  const here = browserTimezone();
  const chosen = value ?? "UTC";
  async function save(timezone: string) {
    setBusy(true);
    try {
      await api("PUT", "/automation/timezone", { timezone });
      await mutate(affected);
      toast.success(`Times are now in ${timezoneName(timezone)}`);
    } catch (error) {
      toast.error(errorMessage(error));
    } finally {
      setBusy(false);
    }
  }
  return (
    <div className="grid max-w-sm gap-3">
      <Field label="Time zone" hint="Used for searches and emails. Daylight saving is taken into account.">
        {(p) => (
          <Select {...p} value={chosen} disabled={busy} onChange={(e) => void save(e.target.value)}>
            {[...new Set([chosen, ...allTimezones()])].map((name) => (
              <option key={name} value={name}>
                {timezoneName(name)}
              </option>
            ))}
          </Select>
        )}
      </Field>
      {here !== chosen && (
        <Button variant="outline" size="sm" disabled={busy} className="justify-self-start" onClick={() => void save(here)}>
          Use {timezoneName(here)}, where you are now
        </Button>
      )}
    </div>
  );
}
