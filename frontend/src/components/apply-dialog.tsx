"use client";

import { useState } from "react";
import { toast } from "sonner";
import { useSWRConfig } from "swr";
import { api, errorMessage, type ApplySection, type ProfileState, type ResumeContent } from "@/lib/api";
import { SECTION_NAMES } from "@/lib/reference";
import { Button } from "./ui/button";
import { Dialog } from "./ui/dialog";
import { Check } from "./ui/fields";

const LISTS = ["experience", "education", "skills", "projects", "certifications", "achievements"] as const;

function Form({ path, content, close }: { path: string; content: ResumeContent; close: () => void }) {
  const { mutate } = useSWRConfig();
  const available: ApplySection[] = ["personal", ...LISTS.filter((key) => content[key].length > 0)];
  const [chosen, setChosen] = useState(available);
  const [busy, setBusy] = useState(false);
  return (
    <form
      className="grid gap-4"
      onSubmit={async (e) => {
        e.preventDefault();
        setBusy(true);
        try {
          const next = await api<ProfileState>("POST", path, { sections: chosen });
          await mutate("/profile", next, { revalidate: false });
          toast.success("Profile updated");
          close();
        } catch (error) {
          toast.error(errorMessage(error));
          setBusy(false);
        }
      }}
    >
      <div>
        {available.map((key) => (
          <Check
            key={key}
            label={key === "personal" ? "Personal details" : `${SECTION_NAMES[key]} (${content[key].length})`}
            checked={chosen.includes(key)}
            onChange={(e) => setChosen(e.target.checked ? [...chosen, key] : chosen.filter((c) => c !== key))}
          />
        ))}
      </div>
      <Button type="submit" disabled={busy || !chosen.length} className="justify-self-end">
        Copy to profile
      </Button>
    </form>
  );
}

export function ApplyDialog({ path, content, disabled }: { path: string; content: ResumeContent; disabled: boolean }) {
  return (
    <Dialog
      trigger={
        <Button disabled={disabled} title={disabled ? "Save or discard your changes first" : undefined}>
          Copy to profile
        </Button>
      }
      title="Copy to your profile"
      description="Each section you choose replaces that section of your profile. You can undo this from the profile history."
    >
      {(close) => <Form path={path} content={content} close={close} />}
    </Dialog>
  );
}
