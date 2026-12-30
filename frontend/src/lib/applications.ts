import type { Application } from "./api";

type Status = Application["status"];

export const STATUS: Record<Status, { label: string; tone?: "good" | "bad" | "primary" }> = {
  queued: { label: "Waiting for its turn", tone: "primary" },
  running: { label: "Applying now", tone: "primary" },
  needs_info: { label: "Answer questions", tone: "bad" },
  needs_you: { label: "Solve a check", tone: "bad" },
  by_hand: { label: "Apply yourself", tone: "bad" },
  unclear: { label: "Did it arrive?", tone: "bad" },
  submitted: { label: "Sent", tone: "good" },
  failed: { label: "Not sent", tone: "bad" },
  cancelled: { label: "Cancelled" },
};

export const NEEDS_YOU: Status[] = ["needs_you", "needs_info", "by_hand", "unclear", "failed"];
export const WORKING: Status[] = ["queued", "running"];

/** How often to look again, in milliseconds. */
export const refreshFor = (statuses: (Status | undefined)[]) =>
  statuses.some((s) => s && (WORKING.includes(s) || s === "needs_you")) ? 2000 : 30_000;
