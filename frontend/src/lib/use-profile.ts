"use client";

import { useState } from "react";
import { toast } from "sonner";
import useSWR from "swr";
import { api, ApiError, errorMessage, fetcher, type FieldErrors, type ProfileState } from "./api";

export const useProfile = () => useSWR<ProfileState>("/profile", fetcher);

/** Edit part of the saved profile locally, then save it as a new version. */
export function useProfileDraft<T extends object>(
  pick: (state: ProfileState) => T,
  toBody: (draft: T) => object,
) {
  const { data, error, mutate } = useProfile();
  // The version a draft started from, so a change made elsewhere is noticed when saving.
  const [draft, setDraft] = useState<{ base: number; value: T } | null>(null);
  const [saving, setSaving] = useState(false);
  const [errors, setErrors] = useState<FieldErrors>({});
  const value = draft?.value ?? (data && pick(data));

  function set(change: Partial<T>) {
    if (!data) return;
    setDraft((d) => ({
      base: d?.base ?? data.version_no,
      value: { ...(d?.value ?? pick(data)), ...change },
    }));
  }
  function discard() {
    setDraft(null);
    setErrors({});
    void mutate();
  }
  async function save() {
    if (!draft) return;
    setSaving(true);
    try {
      const next = await api<ProfileState>("PATCH", "/profile", {
        base_version: draft.base,
        ...toBody(draft.value),
      });
      await mutate(next, { revalidate: false });
      setDraft(null);
      setErrors({});
      toast.success("Changes saved");
    } catch (e) {
      const fields = e instanceof ApiError ? e.fields : {};
      setErrors(fields);
      toast.error(errorMessage(e), { description: Object.values(fields)[0] });
    } finally {
      setSaving(false);
    }
  }
  return { state: data, error, mutate, value, set, discard, save, saving, errors, dirty: !!draft };
}
