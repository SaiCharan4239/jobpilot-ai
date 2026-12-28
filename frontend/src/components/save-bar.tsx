"use client";

import { useEffect } from "react";
import { Button } from "./ui/button";

/** Sticks to the bottom of the page while there are unsaved changes. */
export function SaveBar({
  dirty,
  saving,
  onSave,
  onDiscard,
  label = "Save changes",
}: {
  dirty: boolean;
  saving: boolean;
  onSave: () => void;
  onDiscard: () => void;
  label?: string;
}) {
  useEffect(() => {
    if (!dirty) return;
    const warn = (e: BeforeUnloadEvent) => e.preventDefault();
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [dirty]);
  if (!dirty) return null;
  return (
    <div className="sticky bottom-4 z-10 mt-4 flex flex-wrap items-center justify-between gap-3 rounded-lg bg-rail p-3 pl-5 text-rail-foreground shadow-lg">
      <p className="text-sm font-semibold">You have unsaved changes</p>
      <div className="flex gap-2">
        <Button variant="ghost" className="hover:bg-rail-active" onClick={onDiscard} disabled={saving}>
          Discard
        </Button>
        <Button onClick={onSave} disabled={saving}>
          {saving ? "Saving" : label}
        </Button>
      </div>
    </div>
  );
}
