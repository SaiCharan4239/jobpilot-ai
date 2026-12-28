"use client";

import { History } from "lucide-react";
import { toast } from "sonner";
import useSWR from "swr";
import { api, errorMessage, fetcher, type ProfileState, type ProfileVersion } from "@/lib/api";
import { SECTION_NAMES } from "@/lib/reference";
import { useProfile } from "@/lib/use-profile";
import { formatDate } from "@/lib/utils";
import { Button } from "./ui/button";
import { Confirm, Dialog } from "./ui/dialog";
import { Badge } from "./ui/page";

function Versions({ close }: { close: () => void }) {
  const { data: current, mutate } = useProfile();
  const { data, error } = useSWR<ProfileVersion[]>("/profile/versions", fetcher, {
    revalidateOnMount: true,
  });
  if (error) return <p role="alert">{errorMessage(error)}</p>;
  if (!data || !current) return <p role="status">Loading</p>;
  return (
    <ul className="divide-y">
      {data.map((v) => (
        <li key={v.version_no} className="flex items-center justify-between gap-3 py-3">
          <div className="min-w-0">
            <p className="font-semibold">Version {v.version_no}</p>
            <p className="text-sm text-muted-foreground">
              {formatDate(v.created_at, true)}. {v.changed_sections.map((s) => SECTION_NAMES[s] ?? s).join(", ")}
            </p>
          </div>
          {v.version_no === current.version_no ? (
            <Badge tone="good">Current</Badge>
          ) : (
            <Confirm
              trigger={
                <Button variant="outline" size="sm">
                  Restore
                </Button>
              }
              title={`Restore version ${v.version_no}?`}
              description="Your profile and job preferences go back to how they were then. The current version stays in the history."
              action="Restore"
              onConfirm={async () => {
                const next = await api<ProfileState>("POST", `/profile/versions/${v.version_no}/restore`, {
                  base_version: current.version_no,
                });
                await mutate(next, { revalidate: false });
                toast.success(`Version ${v.version_no} restored`);
                close();
              }}
            />
          )}
        </li>
      ))}
    </ul>
  );
}

export function ProfileHistory({ disabled }: { disabled: boolean }) {
  return (
    <Dialog
      trigger={
        <Button variant="outline" disabled={disabled} title={disabled ? "Save or discard your changes first" : undefined}>
          <History /> History
        </Button>
      }
      title="Profile history"
      description="The last 50 versions of your profile and job preferences."
    >
      {(close) => <Versions close={close} />}
    </Dialog>
  );
}
