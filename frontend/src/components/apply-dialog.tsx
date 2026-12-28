"use client";

import { useState } from "react";
import { toast } from "sonner";
import useSWR, { useSWRConfig } from "swr";
import { api, errorMessage, fetcher, type ProfileChange, type ProfileComparison, type ProfileState } from "@/lib/api";
import { SECTION_NAMES } from "@/lib/reference";
import { Button } from "./ui/button";
import { Dialog } from "./ui/dialog";
import { Check } from "./ui/fields";
import { Badge, LoadError, Loading } from "./ui/page";

function Values({ title, values }: { title: string; values: string[] }) {
  // Skills are many short values, points are few long ones.
  const short = values.every((v) => v.length < 60);
  return (
    <div className="min-w-0">
      <p className="font-semibold text-muted-foreground">{title}</p>
      {!values.length ? (
        <p className="text-muted-foreground">Nothing</p>
      ) : short || values.length === 1 ? (
        <p className="break-words">{values.join(", ")}</p>
      ) : (
        <ul className="grid list-disc gap-1 pl-4 break-words">
          {values.map((v, i) => (
            <li key={i}>{v}</li>
          ))}
        </ul>
      )}
    </div>
  );
}

function Row({ change, checked, toggle }: { change: ProfileChange; checked: boolean; toggle: (on: boolean) => void }) {
  const long = [...change.before, ...change.after].join("").length > 160;
  const values = (
    <div className="grid gap-3 text-sm sm:grid-cols-2">
      <Values title="In your profile" values={change.before} />
      <Values title={change.after.length ? "After copying" : "Not in this resume"} values={change.after} />
    </div>
  );
  return (
    <li className="grid gap-2 border-t py-3">
      <div className="flex flex-wrap items-center gap-x-3">
        <Check label={<span className="font-semibold">{change.label}</span>} checked={checked} onChange={(e) => toggle(e.target.checked)} />
        {change.yours && <Badge>You typed this</Badge>}
        {!change.after.length && change.before.length > 0 && <Badge>Would be removed</Badge>}
      </div>
      <div className="pl-7">
        {long ? (
          <details>
            <summary className="cursor-pointer text-sm underline underline-offset-4">Show the change</summary>
            <div className="mt-2">{values}</div>
          </details>
        ) : (
          values
        )}
        {change.kept.length > 0 && <p className="mt-2 text-sm">Keeps what you added: {change.kept.join(", ")}</p>}
      </div>
    </li>
  );
}

function Form({ path, close }: { path: string; close: () => void }) {
  const { mutate } = useSWRConfig();
  const { data, error, mutate: reload } = useSWR<ProfileComparison>(`${path}/profile-changes`, fetcher, {
    revalidateOnFocus: false,
    revalidateOnMount: true,
  });
  const [picked, setPicked] = useState<Record<string, boolean>>({});
  const [busy, setBusy] = useState(false);
  if (error && !data) return <LoadError message={errorMessage(error)} retry={() => void reload()} />;
  if (!data) return <Loading />;
  if (!data.changes.length) return <p>Your profile already says the same as this resume.</p>;
  const isPicked = (c: ProfileChange) => picked[c.id] ?? c.suggested;
  const chosen = data.changes.filter(isPicked).map((c) => c.id);
  const sections = [...new Set(data.changes.map((c) => c.section))];
  return (
    <form
      className="grid gap-5"
      onSubmit={async (e) => {
        e.preventDefault();
        setBusy(true);
        try {
          const next = await api<ProfileState>("POST", `${path}/apply-to-profile`, {
            profile_version: data.profile_version,
            changes: chosen,
          });
          await mutate("/profile", next, { revalidate: false });
          toast.success("Profile updated");
          close();
        } catch (error) {
          toast.error(errorMessage(error));
          setBusy(false);
          void reload();
        }
      }}
    >
      {sections.map((section) => (
        <section key={section} aria-label={SECTION_NAMES[section]}>
          <h3 className="pb-2 font-bold">{SECTION_NAMES[section]}</h3>
          <ul>
            {data.changes
              .filter((c) => c.section === section)
              .map((c) => (
                <Row key={c.id} change={c} checked={isPicked(c)} toggle={(on) => setPicked({ ...picked, [c.id]: on })} />
              ))}
          </ul>
        </section>
      ))}
      <div className="sticky -bottom-6 -mx-6 -mb-6 flex justify-end border-t bg-card px-6 py-4">
        <Button type="submit" disabled={busy || !chosen.length}>
          Copy to profile
        </Button>
      </div>
    </form>
  );
}

export function ApplyDialog({ path, disabled }: { path: string; disabled: boolean }) {
  return (
    <Dialog
      trigger={
        <Button disabled={disabled} title={disabled ? "Save or discard your changes first" : undefined}>
          Copy to profile
        </Button>
      }
      title="Copy to your profile"
      description="Only what you tick is changed. What you typed yourself stays, unless you tick it. You can undo this from the profile history."
    >
      {(close) => <Form path={path} close={close} />}
    </Dialog>
  );
}
