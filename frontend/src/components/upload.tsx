"use client";

import { Upload } from "lucide-react";
import { useRef, useState } from "react";
import { toast } from "sonner";
import { api, errorMessage, type ResumeDetail } from "@/lib/api";
import { Button } from "./ui/button";

export function UploadButton({
  path,
  label,
  variant,
  onDone,
}: {
  path: string;
  label: string;
  variant?: "outline";
  onDone: (resume: ResumeDetail) => void;
}) {
  const input = useRef<HTMLInputElement>(null);
  const [busy, setBusy] = useState(false);
  async function send(file: File) {
    // The server refuses it too, but only after a long upload.
    if (file.size > 5 * 1024 * 1024) {
      toast.error("The file is larger than 5 MB.");
      return;
    }
    const form = new FormData();
    form.append("file", file);
    setBusy(true);
    try {
      onDone(await api<ResumeDetail>("POST", path, form));
    } catch (error) {
      toast.error(errorMessage(error));
    } finally {
      setBusy(false);
    }
  }
  return (
    <>
      <input
        ref={input}
        type="file"
        hidden
        aria-label={label}
        accept=".pdf,.docx,application/pdf,application/vnd.openxmlformats-officedocument.wordprocessingml.document"
        onChange={(e) => {
          const file = e.target.files?.[0];
          e.target.value = "";
          if (file) void send(file);
        }}
      />
      <Button variant={variant} disabled={busy} onClick={() => input.current?.click()}>
        <Upload /> {busy ? "Uploading" : label}
      </Button>
    </>
  );
}
